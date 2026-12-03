"""Authenticated loopback A2A service for ACP Agents."""

import asyncio
import json
import secrets
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import TypeAdapter, ValidationError

from app.tools.artifacts import ArtifactStore

from .a2a import (
    ACP_RESUME_METADATA,
    ACP_SETTINGS_METADATA,
    ACP_WORKSPACE_METADATA,
    ACTIVE_STATES,
    RESPONSE_LIMIT,
    A2AClient,
    A2AError,
)
from .acp import ACPAuthRequired, ACPError, open_acp
from .models import (
    Agent,
    AgentCandidate,
    AgentInput,
    AgentOptions,
    AgentSettings,
    ConnectInput,
    CustomAdapter,
    CustomAdapterInput,
    TotherError,
    WorkspaceInput,
)
from .profiles import PROFILES, LocalProfiles, Profile, executable_paths, unsupported_executables
from .store import Store
from .workspace import IDENTITY, checked_file, materialize_inputs

WORKSPACE_INPUTS = TypeAdapter(list[WorkspaceInput])


class LoopbackServer(uvicorn.Server):
    @contextmanager
    def capture_signals(self):
        yield


class AcpBridge:
    def __init__(self, root: Path, http: httpx.AsyncClient, store: Store):
        self.root = root.absolute()
        self.store = store
        self.profiles = LocalProfiles(self.root, http)
        self.adapters: dict[str, Profile] = {}
        self.token = secrets.token_urlsafe(32)
        self.base = ""
        self.jobs: dict[tuple[str, str], asyncio.Task] = {}
        self.option_probes = asyncio.Semaphore(2)
        self.app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
        self.app.add_api_route("/{profile}/.well-known/agent-card.json", self.card, methods=["GET"])
        self.app.add_api_route("/{profile}/rpc", self.rpc, methods=["POST"])

    async def load_adapters(self) -> None:
        self.adapters = {
            adapter.id: self.custom_profile(adapter.id, adapter, Path(adapter.executable))
            for adapter in await self.store.adapters()
        }

    def all_profiles(self) -> dict[str, Profile]:
        return {**PROFILES, **self.adapters}

    @staticmethod
    def custom_profile(
        adapter_id: str, form: CustomAdapter | CustomAdapterInput, executable: Path
    ) -> Profile:
        return Profile(
            id=adapter_id,
            name=form.name,
            executable=str(executable),
            package="",
            bin_name="",
            arguments=tuple(form.arguments),
            runner=form.runner,
            custom=True,
        )

    async def probe(self, profile: Profile) -> None:
        command = self.profiles.command(profile)
        if command is None:
            raise TotherError(409, "AGENT_UNAVAILABLE", "The custom Agent command is unavailable.")
        await self._handshake(command, check_session=True)

    async def _handshake(self, command: tuple[str, ...], *, check_session: bool) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix="probe-", dir=self.root) as name:
                directory = Path(name)
                async with asyncio.timeout(25), open_acp(command, directory) as acp:
                    await acp.initialize()
                    if check_session:
                        async with acp.session(directory):
                            pass
        except ACPError as error:
            raise TotherError(422, "ACP_HANDSHAKE", str(error)) from None
        except (OSError, TimeoutError):
            raise TotherError(
                422, "ACP_HANDSHAKE", "The ACP handshake could not complete."
            ) from None

    @asynccontextmanager
    async def listen(self) -> AsyncIterator["AcpBridge"]:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.setblocking(False)
            self.base = f"http://127.0.0.1:{listener.getsockname()[1]}"
            server = LoopbackServer(
                uvicorn.Config(
                    self.app,
                    lifespan="off",
                    loop="asyncio",
                    http="h11",
                    log_config=None,
                    access_log=False,
                    timeout_graceful_shutdown=2,
                    ws="none",
                )
            )
            job = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                async with asyncio.timeout(5):
                    while not server.started:
                        if job.done():
                            raise OSError("Could not start the ACP loopback bridge.")
                        await asyncio.sleep(0.01)
                yield self
            finally:
                jobs = tuple(self.jobs.values())
                for task in jobs:
                    task.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)
                server.should_exit = True
                await job

    def address(self, profile: str, *, card: bool) -> str:
        return f"{self.base}/{profile}/" + (".well-known/agent-card.json" if card else "rpc")

    def connection(self, agent: Agent) -> Agent:
        if agent.local_profile not in self.all_profiles():
            return agent
        return agent.model_copy(
            update={
                "card_url": self.address(agent.local_profile, card=True),
                "rpc_url": self.address(agent.local_profile, card=False),
            }
        )

    def available(self, agent: Agent) -> bool:
        profile = self.all_profiles().get(agent.local_profile or "")
        return profile is not None and self.profiles.command(profile) is not None

    async def agent_options(self, agent: Agent, settings: AgentSettings) -> AgentOptions:
        profile = self.all_profiles().get(agent.local_profile or "")
        command = self.profiles.command(profile) if profile else None
        if command is None:
            raise TotherError(409, "AGENT_UNAVAILABLE", "Reconnect the local Agent.")
        try:
            async with self.option_probes:
                self.root.mkdir(parents=True, exist_ok=True)
                with TemporaryDirectory(prefix="options-", dir=self.root) as name:
                    directory = Path(name)
                    async with asyncio.timeout(45), open_acp(command, directory) as acp:
                        await acp.initialize()
                        return await acp.read_options(directory, settings)
        except ACPAuthRequired as error:
            raise TotherError(409, "AGENT_AUTH_REQUIRED", str(error)) from None
        except ACPError as error:
            raise TotherError(422, "AGENT_OPTIONS", str(error)) from None
        except (OSError, TimeoutError):
            raise TotherError(
                422, "AGENT_OPTIONS", "Could not read the ACP Agent options."
            ) from None

    async def candidates(self, client: A2AClient, registered: list[Agent]) -> list[AgentCandidate]:
        profiles = self.all_profiles()

        async def candidate(profile: Profile) -> AgentCandidate | None:
            saved = next((item for item in registered if item.candidate_id == profile.id), None)
            command = self.profiles.command(profile)
            detail = self.profile_detail(profile, command)
            origin = "custom" if profile.custom else "builtin"
            try:
                async with asyncio.timeout(1.8):
                    native = await self.native(client, profile)
            except TimeoutError:
                native = None
            if native:
                return AgentCandidate(
                    id=profile.id,
                    name=profile.name,
                    source="a2a",
                    origin=origin,
                    card_url=native.card_url,
                    detail=detail,
                    connected_id=saved.id if saved and not saved.local_profile else None,
                )
            if not (saved or profile.custom or detail):
                return None
            unavailable = (
                "A supported ACP executable is unavailable."
                if not command and not profile.can_install
                else "Node.js and npm are required for the adapter."
                if not command and not self.profiles.npm_command()
                else None
            )
            return AgentCandidate(
                id=profile.id,
                name=profile.name,
                source="acp",
                origin=origin,
                detail=detail,
                install_required=not command and profile.can_install,
                connected_id=saved.id if saved and saved.local_profile and command else None,
                unavailable_reason=unavailable,
            )

        found = [
            item
            for item in await asyncio.gather(*(candidate(profile) for profile in profiles.values()))
            if item is not None
        ]
        covered = {profile.executable for profile in profiles.values()}
        for name, label in unsupported_executables(covered):
            paths = executable_paths(name, wrappers=True)
            if paths:
                found.append(
                    AgentCandidate(
                        id=f"unsupported:{name}",
                        name=label,
                        source="unsupported",
                        detail=str(paths[0]),
                        unavailable_reason=(
                            "Detected on PATH. Add it as a custom ACP Agent if it supports ACP."
                        ),
                    )
                )
        return found

    @staticmethod
    def profile_detail(profile: Profile, command: tuple[str, ...] | None) -> str | None:
        if profile.custom:
            return profile.executable
        if command:
            launcher = Path(command[0]).stem.casefold()
            return command[1] if launcher == "node" and len(command) > 1 else command[0]
        paths = executable_paths(profile.executable, wrappers=True)
        return str(paths[0]) if paths else None

    async def native(self, client: A2AClient, profile: Profile) -> Agent | None:
        for url in profile.native_cards:
            try:
                return await client.discover(
                    AgentInput(name=profile.name, card_url=url), "", 1, None
                )
            except A2AError:
                continue
        return None

    async def connect(
        self, client: A2AClient, candidate_id: str, form: ConnectInput, previous: Agent | None
    ) -> Agent:
        profile = self.all_profiles().get(candidate_id)
        if profile is None:
            raise TotherError(404, "CANDIDATE_UNKNOWN", "Local Agent candidate not found.")
        try:
            async with asyncio.timeout(2):
                native = await self.native(client, profile)
        except TimeoutError:
            native = None
        identifier, revision = (
            (previous.id, previous.revision + 1) if previous else (uuid4().hex, 1)
        )
        if native:
            return native.model_copy(
                update={
                    "id": identifier,
                    "revision": revision,
                    "candidate_id": profile.id,
                }
            )
        command = self.profiles.command(profile)
        if not command and profile.can_install and self.profiles.installed(profile):
            if not form.install_adapter:
                raise TotherError(
                    409, "ADAPTER_CONSENT", "Confirm installing the Codex ACP adapter."
                )
            await self.profiles.install_codex()
            command = self.profiles.command(profile)
        if not command:
            raise TotherError(409, "AGENT_UNAVAILABLE", "The local ACP Agent is unavailable.")
        await self._handshake(command, check_session=profile.custom)
        try:
            agent = await client.discover(
                AgentInput(name=profile.name, card_url=self.address(profile.id, card=True)),
                identifier,
                revision,
                self.token,
            )
        except A2AError as error:
            raise TotherError(422, "ACP_HANDSHAKE", str(error)) from None
        return agent.model_copy(update={"local_profile": profile.id, "candidate_id": profile.id})

    async def card(self, profile: str) -> JSONResponse:
        entry = self.all_profiles().get(profile)
        if entry is None or self.profiles.command(entry) is None:
            return JSONResponse({}, status_code=404)
        return JSONResponse(
            {
                "name": entry.name,
                "description": f"{entry.name} through the Slothy ACP bridge.",
                "version": "1.0.0",
                "supportedInterfaces": [
                    {
                        "url": self.address(profile, card=False),
                        "protocolBinding": "JSONRPC",
                        "protocolVersion": "1.0",
                    }
                ],
                "capabilities": {},
                "defaultInputModes": ["text/plain"],
                "defaultOutputModes": ["text/plain", "application/json"],
                "securitySchemes": {"local": {"httpAuthSecurityScheme": {"scheme": "bearer"}}},
                "security": [{"local": []}],
                "skills": [
                    {
                        "id": "tother-task",
                        "name": "Tother task",
                        "description": "Complete a Tother task.",
                        "tags": ["acp"],
                    }
                ],
            }
        )

    @staticmethod
    def response(identifier, *, result: dict | None = None, code: int = -32602) -> JSONResponse:
        reply = {"jsonrpc": "2.0", "id": identifier}
        if result is None:
            reply["error"] = {"code": code, "message": "A2A bridge request unavailable"}
        else:
            reply["result"] = result
        return JSONResponse(reply)

    async def rpc(self, profile: str, request: Request) -> JSONResponse:
        if not secrets.compare_digest(
            request.headers.get("authorization", ""), f"Bearer {self.token}"
        ):
            return JSONResponse({}, status_code=401)
        if request.headers.get("a2a-version") != "1.0" or profile not in self.all_profiles():
            return JSONResponse({}, status_code=400)
        data = bytearray()
        try:
            async for chunk in request.stream():
                if len(data) + len(chunk) > RESPONSE_LIMIT:
                    return self.response(None)
                data.extend(chunk)
            body = json.loads(data)
        except (ValueError, RecursionError):
            return self.response(None, code=-32700)
        if not isinstance(body, dict) or body.get("jsonrpc") != "2.0":
            return self.response(None, code=-32600)
        identifier = body.get("id")
        params = body.get("params")
        if not isinstance(params, dict):
            return self.response(identifier)
        method = body.get("method")
        if method == "SendMessage":
            return self.submit(profile, identifier, params.get("message"))
        if method not in {"GetTask", "CancelTask"}:
            return self.response(identifier, code=-32601)
        task_id = params.get("id")
        if not isinstance(task_id, str) or not IDENTITY.fullmatch(task_id):
            return self.response(identifier)
        task = self.load(profile, task_id)
        if task is None:
            return self.response(identifier, code=-32001)
        if task["status"]["state"] in ACTIVE_STATES:
            job = self.jobs.get((profile, task_id))
            if method == "CancelTask":
                if job:
                    job.cancel()
                    await asyncio.gather(job, return_exceptions=True)
                task["status"] = {"state": "TASK_STATE_CANCELED"}
                self.save(profile, task)
            elif not job:
                task["status"] = self.status_message(
                    task,
                    "TASK_STATE_INPUT_REQUIRED",
                    "The local ACP process was interrupted. Resume the run to continue.",
                )
        return self.response(identifier, result=task)

    def submit(self, profile: str, identifier, message) -> JSONResponse:
        if not isinstance(message, dict) or message.get("role") != "ROLE_USER":
            return self.response(identifier)
        task_id, parts = message.get("messageId"), message.get("parts")
        if (
            not isinstance(task_id, str)
            or not IDENTITY.fullmatch(task_id)
            or not isinstance(parts, list)
            or not parts
            or not all(
                isinstance(part, dict) and isinstance(part.get("text"), str) for part in parts
            )
        ):
            return self.response(identifier)
        metadata = message.get("metadata", {})
        if not isinstance(metadata, dict):
            return self.response(identifier)
        key = (profile, task_id)
        previous = self.load(profile, task_id)
        if previous and (
            metadata.get(ACP_RESUME_METADATA) is not True
            or previous["status"]["state"] not in ACTIVE_STATES
            or key in self.jobs
        ):
            return self.response(identifier, result={"task": previous})
        settings = None
        try:
            if ACP_SETTINGS_METADATA in metadata:
                settings = AgentSettings.model_validate(metadata[ACP_SETTINGS_METADATA])
            inputs = WORKSPACE_INPUTS.validate_python(metadata.get(ACP_WORKSPACE_METADATA, []))
        except ValidationError:
            return self.response(identifier)
        entry = self.all_profiles().get(profile)
        command = self.profiles.command(entry) if entry else None
        if command is None:
            return self.response(identifier, code=-32002)
        task = {
            "id": task_id,
            "contextId": previous["contextId"] if previous else uuid4().hex,
            "status": {"state": "TASK_STATE_SUBMITTED"},
        }
        self.save(profile, task)
        job = asyncio.create_task(
            self.run(profile, command, task, [part["text"] for part in parts], settings, inputs)
        )
        self.jobs[key] = job
        job.add_done_callback(lambda _: self.jobs.pop(key, None))
        return self.response(identifier, result={"task": task})

    def load(self, profile: str, task_id: str) -> dict | None:
        path = self.task_file(profile, task_id)
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def save(self, profile: str, task: dict) -> None:
        path = self.task_file(profile, task["id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        ArtifactStore.write(path, task)

    def task_file(self, profile: str, task_id: str) -> Path:
        folder = (
            "custom/" + profile.removeprefix("custom:")
            if profile.startswith("custom:")
            else profile
        )
        return checked_file(self.root, f"jobs/{folder}/{task_id}.json")

    @staticmethod
    def status_message(task: dict, state: str, reason: str) -> dict:
        return {
            "state": state,
            "message": {
                "messageId": uuid4().hex,
                "role": "ROLE_AGENT",
                "contextId": task["contextId"],
                "taskId": task["id"],
                "parts": [{"text": reason}],
            },
        }

    def fail(self, profile: str, task: dict, reason: str) -> None:
        task["status"] = self.status_message(task, "TASK_STATE_FAILED", reason)
        self.save(profile, task)

    async def run(
        self,
        profile: str,
        command: tuple[str, ...],
        task: dict,
        messages: list[str],
        settings: AgentSettings | None,
        inputs: list[WorkspaceInput],
    ) -> None:
        try:
            task["status"] = {"state": "TASK_STATE_WORKING"}
            self.save(profile, task)
            with TemporaryDirectory(prefix="task-", dir=self.root) as name:
                draft = Path(name)
                materialize_inputs(draft, inputs)
                async with asyncio.timeout(112), open_acp(command, draft) as acp:
                    await acp.initialize()
                    answer = await acp.prompt(draft, messages, settings)
            if not answer:
                raise ACPError("The ACP Agent returned an empty result.")
            task["status"] = {"state": "TASK_STATE_COMPLETED"}
            task["artifacts"] = [{"artifactId": uuid4().hex, "parts": [{"text": answer}]}]
            self.save(profile, task)
        except (ACPError, TotherError) as error:
            self.fail(profile, task, str(error))
        except (OSError, TimeoutError, ValueError):
            self.fail(profile, task, "The ACP process could not complete the task.")
