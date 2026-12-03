"""Exercise Windows entry resolution and custom ACP launch validation."""

from types import SimpleNamespace

import pytest

from app.tother import profiles
from app.tother.models import CustomAdapterInput, TotherError
from app.tother.profiles import (
    PROFILES,
    LocalProfiles,
    checked_custom_path,
    unsupported_executables,
)


@pytest.mark.parametrize("node_available", [True, False])
def test_native_exe_entry_is_not_wrapped_in_node(tmp_path, monkeypatch, node_available):
    shim = tmp_path / "opencode.cmd"
    entry = tmp_path / "node_modules" / "opencode-ai" / "bin" / "opencode.exe"
    node = tmp_path / "node.exe"
    monkeypatch.setattr(profiles, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(profiles, "executable_paths", lambda *args, **kwargs: [shim])
    monkeypatch.setattr(profiles, "input_executable", lambda name: node if node_available else None)
    monkeypatch.setattr(profiles, "package_entry", lambda *args: entry)

    command = LocalProfiles(tmp_path, None).command(PROFILES["opencode"])
    assert command == (str(entry), "acp")


def test_node_entry_still_uses_node(tmp_path, monkeypatch):
    shim = tmp_path / "dsh.cmd"
    entry = tmp_path / "node_modules" / "@deepseek-ai" / "dsh" / "bin.js"
    node = tmp_path / "node.exe"
    monkeypatch.setattr(profiles, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(profiles, "executable_paths", lambda *args, **kwargs: [shim])
    monkeypatch.setattr(profiles, "input_executable", lambda name: node)
    monkeypatch.setattr(profiles, "package_entry", lambda *args: entry)

    assert LocalProfiles(tmp_path, None).command(PROFILES["dsh"]) == (
        str(node),
        str(entry),
        "--profile",
        "acp",
    )


def test_opencode_profile_uses_acp():
    assert next(iter(PROFILES)) == "opencode"
    assert PROFILES["opencode"].arguments == ("acp",)
    assert PROFILES["opencode"].runner == "exe"


def test_custom_path_rules(tmp_path, monkeypatch):
    monkeypatch.setattr(profiles, "os", SimpleNamespace(name="nt"))
    shell = tmp_path / "cmd.exe"
    batch = tmp_path / "agent.cmd"
    entry = tmp_path / "agent.exe"
    for path in (shell, batch, entry):
        path.touch()

    for executable, expected in (
        ("relative.exe", "CUSTOM_PATH"),
        (str(tmp_path / "absent.exe"), "CUSTOM_PATH"),
        (str(tmp_path), "CUSTOM_PATH"),
        (str(shell), "CUSTOM_RUNNER"),
        (str(batch), "CUSTOM_RUNNER"),
    ):
        with pytest.raises(TotherError) as error:
            checked_custom_path(CustomAdapterInput(name="Fixture", executable=executable))
        assert error.value.code == expected

    for value in ("", "two\nlines", "null\x00", "x" * 257):
        with pytest.raises(TotherError) as error:
            checked_custom_path(
                CustomAdapterInput(name="Fixture", executable=str(entry), arguments=[value])
            )
        assert error.value.code == "CUSTOM_ARGUMENT"
    form = CustomAdapterInput(name="Fixture", executable=str(entry), arguments=["  two words  "])
    assert checked_custom_path(form) == entry.resolve()
    assert form.arguments == ["  two words  "]


def test_unsupported_executables_skips_covered(tmp_path, monkeypatch):
    def paths(name, *, wrappers=False):
        assert wrappers
        detected = {"claude", "gemini", "opencode", "qwen"}
        return [tmp_path / f"{name}.exe"] if name in detected else []

    monkeypatch.setattr(profiles, "executable_paths", paths)
    covered = {
        "opencode",
        "qwen",
        str(tmp_path / "gemini.exe"),
        str(tmp_path / "custom" / "claude.exe"),
    }
    assert unsupported_executables(covered) == [("claude", "Claude Code")]
