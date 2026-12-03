"""One ACP v1 stdio client shared by locally registered Agent profiles."""

import asyncio
import json
import os
import signal
import subprocess
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Literal

from .models import AgentOptions, AgentSetting, AgentSettings, AgentSettingValue

LINE_LIMIT = 1_048_576
OUTPUT_LIMIT = 640_000
STARTUP_TIMEOUT = 18


class ACPError(Exception):
    pass


class ACPAuthRequired(ACPError):
    pass


def config_options(payload: dict) -> AgentOptions:
    """Read the Agent's model and effort select values without interpreting their IDs."""
    result = AgentOptions()
    entries = payload.get("configOptions")
    if not isinstance(entries, list):
        return result
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("type") != "select":
            continue
        identifier, category = entry.get("id"), entry.get("category")
        if not isinstance(identifier, str) or not identifier:
            continue
        if category == "model" or not category and identifier == "model":
            field = "model"
        elif (
            category == "thought_level"
            or not category
            and identifier in {"thought_level", "reasoning_effort"}
        ):
            field = "reasoning_effort"
        else:
            continue
        if getattr(result, field) is not None:
            continue
        choices = select_values(entry.get("options"))
        if choices:
            current = entry.get("currentValue")
            setattr(
                result,
                field,
                AgentSetting(
                    id=identifier,
                    current_value=current if isinstance(current, str) else None,
                    options=choices,
                ),
            )
    return result


def select_values(raw: object) -> list[AgentSettingValue]:
    if not isinstance(raw, list):
        return []
    values: dict[str, AgentSettingValue] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        children = item.get("options")
        group = item.get("name") if isinstance(children, list) else None
        for choice in children if isinstance(children, list) else [item]:
            if not isinstance(choice, dict):
                continue
            value = choice.get("value")
            if not isinstance(value, str) or not value or len(value) > 512:
                continue
            label, description = choice.get("name"), choice.get("description")
            values.setdefault(
                value,
                AgentSettingValue(
                    value=value,
                    name=label if isinstance(label, str) and label else value,
                    description=description if isinstance(description, str) else None,
                    group=group if isinstance(group, str) else None,
                ),
            )
    return list(values.values())


def launch_environment() -> dict[str, str]:
    allowed = {
        "PATH",
        "PATHEXT",
        "SYSTEMDRIVE",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "USERPROFILE",
        "USERNAME",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROGRAMW6432",
        "HOMEDRIVE",
        "HOMEPATH",
        "TEMP",
        "TMP",
        "TMPDIR",
        "HOME",
        "LANG",
        "LC_ALL",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "DSH_HOME",
    }
    return {key: value for key, value in os.environ.items() if key.upper() in allowed}


@asynccontextmanager
async def open_acp(command: tuple[str, ...], cwd: Path) -> AsyncIterator["ACP"]:
    platform_options = (
        {"creationflags": subprocess.CREATE_NO_WINDOW}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    loop = asyncio.get_running_loop()
    try:
        transport, protocol = await loop.subprocess_exec(
            lambda: asyncio.subprocess.SubprocessStreamProtocol(limit=LINE_LIMIT, loop=loop),
            *command,
            cwd=cwd,
            env=launch_environment(),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            **platform_options,
        )
    except (ValueError, OSError):
        raise ACPError("Could not start the installed ACP Agent.") from None
    child = asyncio.subprocess.Process(transport, protocol, loop)
    assert child.stdout is not None and child.stdin is not None
    client = ACP(child.stdout, child.stdin)
    try:
        yield client
    finally:
        try:
            if client.prompt_session is not None and child.returncode is None:
                with suppress(ACPError, OSError, TimeoutError):
                    async with asyncio.timeout(0.4):
                        await client.write(
                            {
                                "method": "session/cancel",
                                "params": {"sessionId": client.prompt_session},
                            }
                        )
            child.stdin.close()
            with suppress(TimeoutError):
                async with asyncio.timeout(0.9):
                    await child.wait()
        finally:
            if os.name != "nt":
                with suppress(ProcessLookupError):
                    os.killpg(child.pid, signal.SIGKILL)
            # Waiting for the process exit on Windows can finish before the pipes are closed.
            transport.close()
            await child.wait()
            with suppress(OSError):
                await child.stdin.wait_closed()


class ACP:
    def __init__(self, stdout: asyncio.StreamReader, stdin: asyncio.StreamWriter):
        self.stdout = stdout
        self.stdin = stdin
        self.sequence = 0
        self.prompt_session: str | None = None
        self.can_close_session = False

    async def write(self, message: dict) -> None:
        try:
            payload = json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False).encode("utf-8")
            if len(payload) > LINE_LIMIT:
                raise ACPError("ACP request exceeds the message limit.")
            self.stdin.write(payload + b"\n")
            await self.stdin.drain()
        except OSError:
            raise ACPError("The ACP Agent disconnected.") from None

    async def read(self) -> dict:
        try:
            line = await self.stdout.readline()
            if not line:
                raise ACPError("The ACP Agent ended before replying.")
            message = json.loads(line)
        except (ValueError, OSError, RecursionError):
            raise ACPError("The ACP Agent returned an invalid or oversized message.") from None
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            raise ACPError("The ACP Agent returned a non-protocol message.")
        return message

    async def request(self, method: str, params: dict, *, chunks: list[str] | None = None) -> dict:
        self.sequence += 1
        identifier = self.sequence
        await self.write({"id": identifier, "method": method, "params": params})
        size = 0
        while True:
            message = await self.read()
            if message.get("method"):
                chunk = await self.handle_message(message)
                if chunk and chunks is not None:
                    size += len(chunk.encode("utf-8"))
                    if size > OUTPUT_LIMIT:
                        raise ACPError("The ACP result exceeds the size limit.")
                    chunks.append(chunk)
                continue
            if message.get("id") != identifier:
                raise ACPError("The ACP Agent returned an unmatched reply.")
            if isinstance(message.get("error"), dict):
                code = message["error"].get("code")
                if code == -32000:
                    raise ACPAuthRequired("The ACP Agent requires sign-in in its own application.")
                details = f" (code {code})" if type(code) is int else ""
                raise ACPError(f"The ACP Agent rejected {method}{details}.")
            result = message.get("result")
            if not isinstance(result, dict):
                raise ACPError(f"The ACP Agent returned an invalid {method} result.")
            return result

    async def handle_message(self, message: dict) -> str | None:
        method = message["method"]
        params = message.get("params")
        if "id" in message:
            if method == "session/request_permission":
                options = params.get("options", []) if isinstance(params, dict) else []
                rejection = (
                    next(
                        (
                            option["optionId"]
                            for option in options
                            if isinstance(option, dict)
                            and option.get("kind") == "reject_once"
                            and isinstance(option.get("optionId"), str)
                        ),
                        None,
                    )
                    if isinstance(options, list)
                    else None
                )
                outcome = (
                    {"outcome": "selected", "optionId": rejection}
                    if rejection
                    else {"outcome": "cancelled"}
                )
                await self.write(
                    {
                        "id": message["id"],
                        "result": {"outcome": outcome},
                    }
                )
            else:
                await self.write(
                    {
                        "id": message["id"],
                        "error": {"code": -32601, "message": "Client capability is unavailable"},
                    }
                )
            return None
        if method == "session/update" and isinstance(params, dict):
            update = params.get("update")
            if params.get("sessionId") == self.prompt_session and isinstance(update, dict):
                content = update.get("content")
                if (
                    update.get("sessionUpdate") == "agent_message_chunk"
                    and isinstance(content, dict)
                    and content.get("type") == "text"
                    and isinstance(content.get("text"), str)
                ):
                    return content["text"]
        return None

    async def initialize(self) -> dict:
        async with asyncio.timeout(STARTUP_TIMEOUT):
            result = await self.request(
                "initialize",
                {
                    "protocolVersion": 1,
                    "clientInfo": {"name": "slothy", "title": "Slothy Tother", "version": "1.0.0"},
                    "clientCapabilities": {},
                },
            )
        if result.get("protocolVersion") != 1:
            raise ACPError("The installed Agent does not support ACP v1.")
        capabilities = result.get("agentCapabilities")
        if isinstance(capabilities, dict):
            session = capabilities.get("sessionCapabilities")
            self.can_close_session = isinstance(session, dict) and isinstance(
                session.get("close"), dict
            )
        return result

    @asynccontextmanager
    async def session(self, cwd: Path) -> AsyncIterator[tuple[str, dict]]:
        async with asyncio.timeout(STARTUP_TIMEOUT):
            data = await self.request("session/new", {"cwd": str(cwd), "mcpServers": []})
        session_id = data.get("sessionId")
        if not isinstance(session_id, str) or not session_id:
            raise ACPError("The ACP Agent returned an invalid session ID.")
        try:
            yield session_id, data
        finally:
            if self.can_close_session and self.prompt_session is None:
                with suppress(ACPError, TimeoutError):
                    async with asyncio.timeout(1):
                        await self.request("session/close", {"sessionId": session_id})

    async def set_option(
        self,
        session_id: str,
        options: AgentOptions,
        field: Literal["model", "reasoning_effort"],
        value: str,
    ) -> AgentOptions:
        option = getattr(options, field)
        label = "model" if field == "model" else "thinking level"
        if option is None or all(item.value != value for item in option.options):
            raise ACPError(f"The selected {label} is unavailable. Refresh the Agent options.")
        if option.current_value == value:
            return options
        result = await self.request(
            "session/set_config_option",
            {"sessionId": session_id, "configId": option.id, "value": value},
        )
        updated = config_options(result)
        selected = getattr(updated, field)
        if selected is None or selected.current_value != value:
            raise ACPError(f"The ACP Agent did not confirm the selected {label}.")
        return updated

    async def configure(
        self,
        session_id: str,
        data: dict,
        settings: AgentSettings | None,
    ) -> AgentOptions:
        options = config_options(data)
        if settings and settings.model is not None:
            options = await self.set_option(session_id, options, "model", settings.model)
        if settings and settings.reasoning_effort is not None:
            options = await self.set_option(
                session_id, options, "reasoning_effort", settings.reasoning_effort
            )
            if settings.model is not None and (
                options.model is None or options.model.current_value != settings.model
            ):
                raise ACPError("The ACP Agent changed the model while setting the thinking level.")
        return options

    async def read_options(self, cwd: Path, settings: AgentSettings) -> AgentOptions:
        async with self.session(cwd) as (session_id, data):
            async with asyncio.timeout(STARTUP_TIMEOUT):
                return await self.configure(session_id, data, settings)

    async def prompt(
        self,
        cwd: Path,
        texts: list[str],
        settings: AgentSettings | None = None,
    ) -> str:
        async with self.session(cwd) as (session_id, data):
            async with asyncio.timeout(STARTUP_TIMEOUT):
                modes = data.get("modes")
                if isinstance(modes, dict) and modes.get("currentModeId") != "read-only":
                    available = modes.get("availableModes")
                    if isinstance(available, list) and any(
                        isinstance(mode, dict) and mode.get("id") == "read-only"
                        for mode in available
                    ):
                        await self.request(
                            "session/set_mode", {"sessionId": session_id, "modeId": "read-only"}
                        )
                if settings:
                    await self.configure(session_id, data, settings)
            self.prompt_session = session_id
            chunks: list[str] = []
            result = await self.request(
                "session/prompt",
                {
                    "sessionId": session_id,
                    "prompt": [{"type": "text", "text": text} for text in texts],
                },
                chunks=chunks,
            )
            self.prompt_session = None
            if result.get("stopReason") != "end_turn":
                raise ACPError("The ACP Agent stopped before delivering its result.")
            return "".join(chunks).strip()
