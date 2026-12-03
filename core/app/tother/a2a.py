"""Bounded A2A 1.0 JSON-RPC client for explicitly configured Agent Cards."""

import asyncio
import ipaddress
import json
from typing import Literal
from uuid import uuid4

import httpx
from pydantic import BaseModel, Field, JsonValue, ValidationError

from .models import Agent, AgentInput, AgentSettings, DispatchContext
from .planning import context_parts

OUTPUT_LIMIT = 8000
RESPONSE_LIMIT = 1_048_576
HTTP_TIMEOUT = 15
ACP_SETTINGS_METADATA = "slothy.acp.session-settings"
ACP_WORKSPACE_METADATA = "slothy.acp.workspace-inputs"
ACP_RESUME_METADATA = "slothy.acp.resume"
ACTIVE_STATES = {"TASK_STATE_SUBMITTED", "TASK_STATE_WORKING", "TASK_STATE_UNSPECIFIED"}
WAITING_STATES = {"TASK_STATE_INPUT_REQUIRED", "TASK_STATE_AUTH_REQUIRED"}
TERMINAL_STATES = {
    "TASK_STATE_COMPLETED",
    "TASK_STATE_FAILED",
    "TASK_STATE_CANCELED",
    "TASK_STATE_REJECTED",
}


class A2AError(Exception):
    def __init__(self, message: str, *, uncertain: bool = False):
        super().__init__(message)
        self.uncertain = uncertain


class Part(BaseModel):
    text: str | None = None
    data: JsonValue = None


class Message(BaseModel):
    parts: list[Part]


class Artifact(BaseModel):
    parts: list[Part]


class Status(BaseModel):
    state: str
    message: Message | None = None


class RemoteTask(BaseModel):
    id: str = Field(min_length=1, max_length=512)
    contextId: str | None = Field(default=None, max_length=512)
    status: Status
    artifacts: list[Artifact] = Field(default_factory=list)


class Interface(BaseModel):
    url: str
    protocolBinding: str
    protocolVersion: str
    tenant: str | None = Field(default=None, max_length=512)


class Skill(BaseModel):
    name: str


class Card(BaseModel):
    name: str = Field(min_length=1)
    description: str = ""
    supportedInterfaces: list[Interface]
    skills: list[Skill] = Field(default_factory=list)


def redact(text: str, token: str | None) -> str:
    return text.replace(token, "[redacted]") if token else text


def text_from_parts(parts: list[Part], token: str | None) -> str:
    text = "\n\n".join(
        part.text if part.text is not None else json.dumps(part.data, ensure_ascii=False)
        for part in parts
        if part.text is not None or part.data is not None
    ).strip()
    text = redact(text, token)
    return text if len(text) <= OUTPUT_LIMIT else text[:OUTPUT_LIMIT] + "\n[…]"


def checked_url(value: str) -> httpx.URL:
    """Permit HTTPS and explicit loopback HTTP without embedded credentials."""
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL:
        raise A2AError("Enter a valid Agent Card URL.") from None
    if not url.host or url.userinfo or url.query or url.fragment:
        raise A2AError("Use an Agent URL without credentials, a query string, or a fragment.")
    try:
        loopback = ipaddress.ip_address(url.host).is_loopback
    except ValueError:
        loopback = url.host == "localhost"
    if url.scheme != "https" and not (url.scheme == "http" and loopback):
        raise A2AError("Use HTTPS for remote agents. HTTP is allowed on loopback only.")
    return url


def origin(url: httpx.URL) -> tuple:
    return url.scheme, url.host, url.port


class A2AClient:
    def __init__(self, http: httpx.AsyncClient):
        self.http = http

    async def _request(
        self,
        method: Literal["GET", "POST"],
        url: str,
        token: str | None,
        *,
        body: dict | None = None,
    ) -> dict:
        headers = {"Accept": "application/json", "A2A-Version": "1.0"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            async with (
                asyncio.timeout(HTTP_TIMEOUT),
                self.http.stream(method, url, headers=headers, json=body) as response,
            ):
                if not response.is_success:
                    raise A2AError(
                        f"Agent returned HTTP {response.status_code}.",
                        uncertain=response.status_code >= 500,
                    )
                data = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=65536):
                    if len(data) + len(chunk) > RESPONSE_LIMIT:
                        raise A2AError("Agent response exceeded 1 MiB.", uncertain=True)
                    data.extend(chunk)
                payload = json.loads(data)
        except (TimeoutError, httpx.RequestError):
            raise A2AError("Agent did not return a response.", uncertain=True) from None
        except (ValueError, RecursionError):
            raise A2AError("Agent returned invalid JSON.", uncertain=True) from None
        if not isinstance(payload, dict):
            raise A2AError("Agent returned an invalid response.", uncertain=True)
        return payload

    async def discover(
        self, form: AgentInput, agent_id: str, revision: int, token: str | None
    ) -> Agent:
        url = checked_url(form.card_url)
        if url.path == "/":
            url = url.copy_with(path="/.well-known/agent-card.json")
        payload = await self._request("GET", str(url), token)
        try:
            card = Card.model_validate(payload)
        except ValidationError:
            raise A2AError("The URL did not return a valid A2A Agent Card.") from None
        for item in card.supportedInterfaces:
            if item.protocolBinding != "JSONRPC" or item.protocolVersion != "1.0":
                continue
            rpc = checked_url(item.url)
            if origin(rpc) == origin(url):
                return Agent(
                    id=agent_id,
                    name=form.name,
                    card_url=str(url),
                    rpc_url=str(rpc),
                    tenant=item.tenant,
                    description=redact(card.description, token)[:800],
                    skills=[redact(skill.name, token)[:100] for skill in card.skills[:12]],
                    revision=revision,
                    requires_token=token is not None,
                )
        raise A2AError("The Agent Card needs a same-origin A2A 1.0 JSON-RPC interface.")

    async def _rpc(self, agent: Agent, token: str | None, method: str, params: dict) -> dict:
        request_id = uuid4().hex
        if agent.tenant:
            params = {**params, "tenant": agent.tenant}
        response = await self._request(
            "POST",
            agent.rpc_url,
            token,
            body={"jsonrpc": "2.0", "id": request_id, "method": method, "params": params},
        )
        if response.get("jsonrpc") != "2.0" or response.get("id") != request_id:
            raise A2AError("Agent returned an unmatched JSON-RPC reply.", uncertain=True)
        if isinstance(response.get("error"), dict):
            code = response["error"].get("code")
            suffix = f" ({code})" if type(code) is int else ""
            raise A2AError(f"Agent returned a JSON-RPC error{suffix}.")
        result = response.get("result")
        if not isinstance(result, dict):
            raise A2AError("Agent returned no JSON-RPC result.", uncertain=True)
        return result

    @staticmethod
    def _task(data: object) -> RemoteTask:
        try:
            task = RemoteTask.model_validate(data)
        except ValidationError:
            raise A2AError("Agent returned an invalid Task.", uncertain=True) from None
        if task.status.state not in ACTIVE_STATES | WAITING_STATES | TERMINAL_STATES:
            raise A2AError("Agent returned an unknown task state.", uncertain=True)
        return task

    async def send(
        self,
        agent: Agent,
        token: str | None,
        context: DispatchContext,
        message_id: str,
        settings: AgentSettings | None = None,
        *,
        resume_local: bool = False,
    ) -> RemoteTask | Message:
        local = agent.local_profile is not None
        message = {
            "messageId": message_id,
            "role": "ROLE_USER",
            "parts": context_parts(context, local=local),
        }
        if local:
            metadata = {}
            inputs = (context.subtask_info.get("workspace") or {}).get("inputs", [])
            if inputs:
                metadata[ACP_WORKSPACE_METADATA] = inputs
            if settings is not None:
                metadata[ACP_SETTINGS_METADATA] = settings.model_dump(exclude_none=True)
            if resume_local:
                metadata[ACP_RESUME_METADATA] = True
            if metadata:
                message["metadata"] = metadata
        elif settings is not None or resume_local:
            raise A2AError("The Agent no longer accepts ACP requests.")
        result = await self._rpc(
            agent,
            token,
            "SendMessage",
            {
                "message": message,
                "configuration": {"returnImmediately": True},
            },
        )
        if result.get("task") is not None and result.get("message") is None:
            return self._task(result["task"])
        if result.get("message") is not None and result.get("task") is None:
            try:
                return Message.model_validate(result["message"])
            except ValidationError:
                raise A2AError("Agent returned an invalid Message.", uncertain=True) from None
        raise A2AError("Agent must return a Task or a Message.", uncertain=True)

    async def get_task(self, agent: Agent, token: str | None, task_id: str) -> RemoteTask:
        result = await self._rpc(agent, token, "GetTask", {"id": task_id})
        task = self._task(result)
        if task.id != task_id:
            raise A2AError("Agent replied with a different task ID.", uncertain=True)
        return task

    async def cancel_task(self, agent: Agent, token: str | None, task_id: str) -> RemoteTask:
        result = self._task(await self._rpc(agent, token, "CancelTask", {"id": task_id}))
        if result.id != task_id:
            raise A2AError("Agent returned a different canceled task ID.", uncertain=True)
        return result
