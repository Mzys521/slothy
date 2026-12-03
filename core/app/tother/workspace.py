"""Stage Agent proposals and journal explicit changes to a Tother workspace."""

import difflib
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from pathlib import Path, PurePosixPath

from app.tools.artifacts import ArtifactStore

from .models import (
    ChangedFile,
    ChangePreview,
    FilePreview,
    FileProposal,
    Task,
    TotherError,
    WorkspaceInput,
)

CONTEXT_BYTES = 96_000
FILE_BYTES = 128_000
RESERVED = re.compile(r"(?i)^(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)")
IDENTITY = re.compile(r"^[0-9a-f]{32}$")


def relative_file(value: str) -> str:
    path = PurePosixPath(value)
    if (
        len(value) > 260
        or path.is_absolute()
        or not path.parts
        or path.as_posix() != value
        or any(
            part in {".", ".."}
            or part.casefold() == ".git"
            or part.endswith((" ", "."))
            or RESERVED.match(part)
            or any(ord(char) < 32 or char in '\\:<>"|?*' for char in part)
            for part in path.parts
        )
    ):
        raise TotherError(422, "FILE_PATH", f"Invalid workspace-relative file: {value[:120]}")
    return value


def unique_paths(values: list[str]) -> list[str]:
    paths = [relative_file(path) for path in values]
    if len({path.casefold() for path in paths}) != len(paths):
        raise TotherError(422, "FILE_PATH", "Workspace file paths must be unique.")
    return paths


def checked_file(root: Path, relative: str) -> Path:
    path = root
    if root.resolve() != root:
        raise TotherError(409, "FILE_PATH", "The workspace or staging directory has moved.")
    parts = PurePosixPath(relative_file(relative)).parts
    for index, part in enumerate(parts):
        path = path / part
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode))
            or (index == len(parts) - 1 and not stat.S_ISREG(info.st_mode))
        ):
            raise TotherError(409, "FILE_PATH", f"Unsafe or unavailable file path: {relative}")
    return path


def read_file(path: Path) -> bytes | None:
    try:
        with path.open("rb") as stream:
            data = stream.read(FILE_BYTES + 1)
    except FileNotFoundError:
        return None
    if len(data) > FILE_BYTES:
        raise TotherError(422, "FILE_SIZE", f"File exceeds the Tother limit: {path.name}")
    return data


def digest(data: bytes | None) -> str | None:
    return hashlib.sha256(data).hexdigest() if data is not None else None


def utf8(data: bytes, name: str) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise TotherError(422, "FILE_ENCODING", f"Tother requires UTF-8 text: {name}") from None


def write_file(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".slothy-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if path.is_file():
            os.chmod(temporary, stat.S_IMODE(path.stat().st_mode))
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def materialize_inputs(root: Path, inputs: list[WorkspaceInput]) -> None:
    unique_paths([item.path for item in inputs])
    size = 0
    for item in inputs:
        data = item.content.encode("utf-8")
        size += len(data)
        if size > CONTEXT_BYTES or digest(data) != item.sha256:
            raise TotherError(409, "FILE_STATE", "The approved task inputs could not be verified.")
        write_file(checked_file(root, item.path), data)


class WorkspaceReview:
    def __init__(self, root: Path):
        self.root = root.absolute()

    def directory(self, run_id: str, attempt: str | None = None) -> Path:
        if not IDENTITY.fullmatch(run_id) or (attempt and not IDENTITY.fullmatch(attempt)):
            raise TotherError(409, "FILE_STATE", "Invalid staging identity.")
        folder = self.root / run_id
        if attempt:
            folder = folder / attempt
        if folder.resolve() != folder:
            raise TotherError(409, "FILE_PATH", "The staging directory is linked.")
        return folder

    def snapshot(self, run_id: str, root: Path, references: list[str]) -> None:
        folder = self.directory(run_id)
        contents = {}
        size = 0
        for name in unique_paths(references):
            data = read_file(checked_file(root, name))
            if data is None:
                raise TotherError(422, "FILE_MISSING", f"Reference file is missing: {name}")
            utf8(data, name)
            size += len(data)
            if size > CONTEXT_BYTES:
                raise TotherError(422, "FILE_SIZE", "Reference files exceed the 96 KB limit.")
            contents[name] = self.store_blob(folder, data)
        folder.mkdir(parents=True, exist_ok=True)
        ArtifactStore.write(folder / "baseline.json", {"root": str(root), "files": contents})

    def remove_run(self, run_id: str) -> None:
        folder = self.directory(run_id)
        if folder.is_dir():
            shutil.rmtree(folder)

    @staticmethod
    def store_blob(folder: Path, data: bytes) -> str:
        identity = hashlib.sha256(data).hexdigest()
        target = checked_file(folder, f"blobs/{identity}")
        if not target.exists():
            write_file(target, data)
        elif digest(read_file(target)) != identity:
            raise TotherError(409, "FILE_STATE", "A staged file did not match its recorded hash.")
        return identity

    @staticmethod
    def load_blob(folder: Path, identity: str | None) -> bytes | None:
        if identity is None:
            return None
        data = read_file(checked_file(folder, f"blobs/{identity}"))
        if digest(data) != identity:
            raise TotherError(409, "FILE_STATE", "A staged file is missing or changed.")
        return data

    def baseline(self, folder: Path) -> dict:
        path = checked_file(folder, "baseline.json")
        if not path.is_file():
            raise TotherError(409, "FILE_STATE", "The approved workspace snapshot is unavailable.")
        return json.loads(path.read_text(encoding="utf-8"))

    def inputs(self, run_id: str, ancestors: list[Task]) -> dict[str, str]:
        folder = self.directory(run_id)
        inputs = dict(self.baseline(folder)["files"])
        for ancestor in ancestors:
            for change in ancestor.files:
                if inputs.get(change.path) not in (change.before, change.after):
                    raise TotherError(
                        409, "UPSTREAM_CONFLICT", f"Upstream file versions conflict: {change.path}"
                    )
                if change.after is None:
                    inputs.pop(change.path, None)
                else:
                    inputs[change.path] = change.after
        unique_paths(list(inputs))
        return inputs

    def contents(self, run_id: str, inputs: dict[str, str]) -> list[dict[str, str]]:
        folder = self.directory(run_id)
        size = 0
        result = []
        for name, identity in inputs.items():
            data = self.load_blob(folder, identity)
            assert data is not None
            size += len(data)
            if size > CONTEXT_BYTES:
                raise TotherError(422, "FILE_SIZE", "Task input files exceed the 96 KB limit.")
            result.append({"path": name, "sha256": identity, "content": utf8(data, name)})
        return result

    def stage(
        self, run_id: str, attempt: str, inputs: dict[str, str], proposal: FileProposal
    ) -> list[ChangedFile]:
        folder = self.directory(run_id)
        staging = self.directory(run_id, attempt) / "workspace"
        unique_paths([change.path for change in proposal.changes])
        for change in proposal.changes:
            if change.path not in inputs and (
                change.content is None
                or any(name.casefold() == change.path.casefold() for name in inputs)
            ):
                raise TotherError(
                    422, "FILE_SCOPE", f"File is outside the approved inputs: {change.path}"
                )
        files = []
        candidates = dict(inputs)
        for change in proposal.changes:
            before = inputs.get(change.path)
            if change.content is None:
                after = None
            else:
                data = change.content.encode("utf-8")
                if len(data) > FILE_BYTES:
                    raise TotherError(422, "FILE_SIZE", f"File exceeds the limit: {change.path}")
                after = self.store_blob(folder, data)
            if before == after:
                continue
            if after is None:
                candidates.pop(change.path, None)
            else:
                candidates[change.path] = after
            files.append(
                ChangedFile(
                    path=change.path,
                    action="added"
                    if before is None
                    else "deleted"
                    if after is None
                    else "modified",
                    before=before,
                    after=after,
                )
            )
        if not files:
            raise TotherError(422, "NO_FILE_CHANGES", "The Agent proposed no file changes.")
        for name, identity in candidates.items():
            data = self.load_blob(folder, identity)
            assert data is not None
            write_file(checked_file(staging, name), data)
        return files

    def state(self, run_id: str, attempt: str) -> str:
        path = checked_file(self.directory(run_id, attempt), "application.json")
        return (
            json.loads(path.read_text(encoding="utf-8"))["state"] if path.is_file() else "pending"
        )

    def preview(self, run_id: str, task: Task) -> ChangePreview:
        folder = self.directory(run_id)
        previews = []
        for item in task.files:
            before = self.load_blob(folder, item.before)
            after = self.load_blob(folder, item.after)
            lines = difflib.unified_diff(
                utf8(before or b"", item.path).splitlines(keepends=True),
                utf8(after or b"", item.path).splitlines(keepends=True),
                fromfile=item.path if before is not None else "/dev/null",
                tofile=item.path if after is not None else "/dev/null",
            )
            diff = "".join(lines)
            previews.append(
                FilePreview(
                    **item.model_dump(),
                    diff=diff[:16_000] + ("\n[…]" if len(diff) > 16_000 else ""),
                )
            )
        return ChangePreview(state=self.state(run_id, task.attempt), files=previews)

    def change_workspace(self, run_id: str, root: Path, task: Task, *, restore: bool) -> None:
        folder = self.directory(run_id)
        if Path(self.baseline(folder)["root"]) != root:
            raise TotherError(
                409, "WORKSPACE_MOVED", "The workspace directory changed after approval."
            )
        prior = self.state(run_id, task.attempt)
        permitted = (
            {"applied", "applying", "restoring", "restored"}
            if restore
            else {"pending", "applying", "applied", "restored"}
        )
        if prior not in permitted or not task.files:
            raise TotherError(409, "FILE_STATE", "This file operation is unavailable.")
        in_progress = prior in {"applying", "restoring"}
        complete = "restored" if restore else "applied"
        if prior == complete:
            return

        operations = []
        for item in task.files:
            expected, target = (item.after, item.before) if restore else (item.before, item.after)
            permitted_content = {expected, target} if in_progress else {expected}
            path = checked_file(root, item.path)
            current = digest(read_file(path))
            if current not in permitted_content:
                raise TotherError(
                    409, "FILE_CONFLICT", f"Workspace file changed since review: {item.path}"
                )
            operations.append((item.path, current, target, self.load_blob(folder, target)))

        journal = checked_file(self.directory(run_id, task.attempt), "application.json")
        journal.parent.mkdir(parents=True, exist_ok=True)
        ArtifactStore.write(journal, {"state": "restoring" if restore else "applying"})
        for name, current, target, data in operations:
            path = checked_file(root, name)
            if digest(read_file(path)) != current:
                raise TotherError(
                    409, "FILE_CONFLICT", f"Workspace file changed during review: {name}"
                )
            if current != target:
                if data is None:
                    path.unlink()
                else:
                    write_file(path, data)
        ArtifactStore.write(journal, {"state": complete})
