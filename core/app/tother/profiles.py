"""Declarative local Agent profiles and the opt-in Codex ACP installation."""

import asyncio
import base64
import hashlib
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import httpx

from .acp import launch_environment
from .models import CustomAdapterInput, TotherError

CODEX_VERSION = "2.12.1"
CODEX_PACKAGE = "@agentclientprotocol/codex-acp"
CODEX_TARBALL = "https://registry.npmjs.org/@agentclientprotocol/codex-acp/-/codex-acp-2.12.1.tgz"
CODEX_SHA512 = (
    "4RGVK+bI2T7kkcfzj4hkmCtX1bVmoXB1nR2IXmzX9KVCXUY6cj9clHkyuGQBuIs2swr9Tf0AdWcY+5fQaYHpZQ=="
)
BLOCKED_RUNNERS = {
    "cmd.exe",
    "powershell.exe",
    "pwsh.exe",
    "wscript.exe",
    "cscript.exe",
    "mshta.exe",
    "rundll32.exe",
    "regsvr32.exe",
    "bash.exe",
    "sh.exe",
    "wsl.exe",
}
UNSUPPORTED_HINTS = {
    "claude": "Claude Code",
    "gemini": "Gemini CLI",
    "qwen": "Qwen Code",
    "aider": "Aider",
    "cursor-agent": "Cursor Agent",
    "goose": "Goose",
    "crush": "Crush",
    "amp": "Amp",
}


@dataclass(frozen=True)
class Profile:
    id: str
    name: str
    executable: str
    package: str
    bin_name: str
    arguments: tuple[str, ...] = ()
    native_cards: tuple[str, ...] = ()
    can_install: bool = False
    runner: Literal["exe", "node"] = "node"
    custom: bool = False


PROFILES = {
    profile.id: profile
    for profile in (
        Profile(
            "opencode", "OpenCode", "opencode", "opencode-ai", "opencode", ("acp",), runner="exe"
        ),
        Profile(
            "dsh",
            "DeepSeek Harness",
            "dsh",
            "@deepseek-ai/dsh",
            "dsh",
            ("--profile", "acp"),
            ("http://127.0.0.1:3080/.well-known/agent-card.json",),
        ),
        Profile("codex", "Codex", "codex", CODEX_PACKAGE, "codex-acp", can_install=True),
    )
}


def executable_paths(name: str, *, wrappers: bool = False) -> list[Path]:
    if os.name == "nt":
        names = [name + ".exe"] + ([name + ".cmd"] if wrappers else [])
    else:
        names = [name]
    found = []
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        directory = Path(folder.strip('"'))
        if directory.is_absolute():
            for candidate in names:
                path = directory / candidate
                if path.is_file() and os.access(path, os.X_OK):
                    found.append(path)
    return found


def input_executable(name: str) -> Path | None:
    return next(iter(executable_paths(name)), None)


def _checked_entry(path: Path, runner: Literal["exe", "node"]) -> Path:
    if not path.is_absolute():
        raise TotherError(422, "CUSTOM_PATH", "Enter an absolute path to the Agent executable.")
    try:
        resolved = path.resolve(strict=True)
        regular_file = resolved.is_file()
    except (OSError, RuntimeError, ValueError):
        raise TotherError(422, "CUSTOM_PATH", "The Agent executable does not exist.") from None
    if not regular_file:
        raise TotherError(422, "CUSTOM_PATH", "The Agent executable is not a file.")
    if resolved.name.casefold() in BLOCKED_RUNNERS or (
        os.name != "nt" and resolved.name.casefold() + ".exe" in BLOCKED_RUNNERS
    ):
        raise TotherError(
            422, "CUSTOM_RUNNER", "Shells and script hosts cannot be used as an Agent."
        )
    if runner == "exe" and os.name == "nt" and resolved.suffix.casefold() != ".exe":
        raise TotherError(
            422, "CUSTOM_RUNNER", "Select a Windows .exe or use the Node script type."
        )
    return resolved


def checked_custom_path(form: CustomAdapterInput) -> Path:
    """Validate the actual launch file and each independent argv entry."""
    resolved = _checked_entry(Path(form.executable), form.runner)
    for argument in form.arguments:
        if not argument or len(argument) > 256 or any(char in argument for char in "\x00\r\n"):
            raise TotherError(
                422, "CUSTOM_ARGUMENT", "One argument is empty, too long, or has a line break."
            )
    return resolved


def unsupported_executables(covered: set[str]) -> list[tuple[str, str]]:
    covered_entries = {Path(executable) for executable in covered}
    found = []
    for name, label in UNSUPPORTED_HINTS.items():
        if Path(name) in covered_entries:
            continue
        paths = executable_paths(name, wrappers=True)
        if not paths:
            continue
        # Custom profiles store a resolved path, including when installed through a link.
        entry = paths[0]
        try:
            entry = entry.resolve()
        except (OSError, RuntimeError):
            pass
        if entry not in covered_entries:
            found.append((name, label))
    return found[:6]


def package_entry(root: Path, package: str, bin_name: str) -> Path | None:
    directory = root / package
    try:
        config = json.loads((directory / "package.json").read_text(encoding="utf-8"))
        if config["name"] != package:
            return None
        entry = config["bin"]
        entry = entry if isinstance(entry, str) else entry[bin_name]
        path = (directory / entry).resolve()
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None
    if path.is_relative_to(directory.resolve()) and path.is_file():
        return path
    return None


class LocalProfiles:
    def __init__(self, root: Path, http: httpx.AsyncClient):
        self.root = root
        self.http = http
        self.install_root = root / f"codex-acp-{CODEX_VERSION}"

    def installed(self, profile: Profile) -> bool:
        return bool(self.command(profile) or executable_paths(profile.executable, wrappers=True))

    def command(self, profile: Profile) -> tuple[str, ...] | None:
        if profile.custom:
            return self._custom_command(profile)
        node = input_executable("node")
        if profile.can_install:
            entry = package_entry(
                self.install_root / "node_modules", profile.package, profile.bin_name
            )
            if entry and (command := self._entry_command(profile, entry, node)):
                return command
        wrappers = executable_paths(profile.bin_name, wrappers=True)
        for executable in wrappers:
            if os.name != "nt" or executable.suffix.lower() == ".exe":
                return str(executable), *profile.arguments
            entry = package_entry(
                executable.parent / "node_modules", profile.package, profile.bin_name
            )
            if entry and (command := self._entry_command(profile, entry, node)):
                return command
        return None

    @staticmethod
    def _entry_command(profile: Profile, entry: Path, node: Path | None) -> tuple[str, ...] | None:
        if entry.suffix.lower() == ".exe":
            return str(entry), *profile.arguments
        if profile.runner == "exe":
            return (str(entry), *profile.arguments) if os.name != "nt" else None
        return (str(node), str(entry), *profile.arguments) if node else None

    @staticmethod
    def _custom_command(profile: Profile) -> tuple[str, ...] | None:
        path = Path(profile.executable)
        try:
            resolved = _checked_entry(path, profile.runner)
        except TotherError:
            return None
        if resolved != path:
            return None
        if profile.runner == "node":
            node = input_executable("node")
            return (str(node), str(path), *profile.arguments) if node else None
        return str(path), *profile.arguments

    def npm_command(self) -> tuple[str, ...] | None:
        node = input_executable("node")
        if node is None:
            return None
        if os.name != "nt":
            npm = input_executable("npm")
            return (str(npm),) if npm else None
        for candidate in [node, *executable_paths("npm", wrappers=True)]:
            for root in (
                candidate.parent / "node_modules",
                candidate.parent.parent / "node_modules",
            ):
                npm_cli = package_entry(root, "npm", "npm")
                if npm_cli:
                    return str(node), str(npm_cli)
        return None

    async def install_codex(self) -> None:
        command = self.npm_command()
        if command is None:
            raise TotherError(409, "NPM_REQUIRED", "Install Node.js with npm to connect Codex.")
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            with TemporaryDirectory(prefix="adapter-", dir=self.root) as name:
                temporary = Path(name)
                tarball = temporary / "codex-acp.tgz"
                async with asyncio.timeout(45):
                    await self.download(tarball)
                install = temporary / "package"
                install.mkdir()
                flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
                child = await asyncio.create_subprocess_exec(
                    *command,
                    "install",
                    str(tarball),
                    "--prefix",
                    str(install),
                    "--registry",
                    "https://registry.npmjs.org",
                    "--ignore-scripts",
                    "--no-audit",
                    "--no-fund",
                    "--no-update-notifier",
                    "--cache",
                    str(temporary / "cache"),
                    "--userconfig",
                    str(temporary / "empty-user.npmrc"),
                    "--globalconfig",
                    str(temporary / "empty-global.npmrc"),
                    cwd=temporary,
                    env=launch_environment(),
                    **flags,
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                try:
                    async with asyncio.timeout(240):
                        status = await child.wait()
                finally:
                    if child.returncode is None:
                        child.kill()
                        await child.wait()
                entry = package_entry(install / "node_modules", CODEX_PACKAGE, "codex-acp")
                if status != 0 or entry is None:
                    raise TotherError(
                        422, "ADAPTER_INSTALL_FAILED", "npm could not install Codex ACP."
                    )
                install.replace(self.install_root)
        except (OSError, httpx.RequestError, TimeoutError):
            raise TotherError(
                422, "ADAPTER_INSTALL_FAILED", "Could not install Codex ACP."
            ) from None

    async def download(self, tarball: Path) -> None:
        total = 0
        checksum = hashlib.sha512()
        async with self.http.stream("GET", CODEX_TARBALL, timeout=15) as response:
            if not response.is_success:
                raise TotherError(422, "ADAPTER_DOWNLOAD", "The Codex ACP download failed.")
            with tarball.open("wb") as target:
                async for data in response.aiter_bytes(chunk_size=65536):
                    total += len(data)
                    if total > 8 * 1024 * 1024:
                        raise TotherError(422, "ADAPTER_DOWNLOAD", "The ACP package is too large.")
                    checksum.update(data)
                    target.write(data)
        if base64.b64encode(checksum.digest()).decode("ascii") != CODEX_SHA512:
            raise TotherError(
                422, "ADAPTER_INTEGRITY", "The downloaded adapter failed verification."
            )
