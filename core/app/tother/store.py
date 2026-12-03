"""SQLite storage owned exclusively by Tother."""

from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import aiosqlite

from .models import Agent, CustomAdapter, Run, Session, SessionDetail, Task, TotherError, now

SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS adapters (
    id TEXT PRIMARY KEY,
    data TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS remove_adapter_agents AFTER DELETE ON adapters
BEGIN
    DELETE FROM agents WHERE json_extract(data, '$.candidate_id') = OLD.id;
END;
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    workspace_id TEXT NOT NULL DEFAULT 'personal'
);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    status TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS runs_by_session ON runs(session_id);
CREATE TABLE IF NOT EXISTS task_attempts (
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    task_id TEXT NOT NULL,
    attempt_id TEXT NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (run_id, task_id, attempt_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS active_run_per_session ON runs(session_id)
    WHERE status IN ('planning', 'draft', 'running');
CREATE TRIGGER IF NOT EXISTS remove_session_runs AFTER DELETE ON sessions
BEGIN
    DELETE FROM runs WHERE session_id = OLD.id;
END;
"""
SESSION_FIELDS = (
    "id, title, workspace_id, created_at, "
    "(SELECT status FROM runs WHERE session_id = sessions.id ORDER BY rowid DESC LIMIT 1) AS status"
)


class Store:
    def __init__(self, db: aiosqlite.Connection):
        self.db = db

    @classmethod
    @asynccontextmanager
    async def open(cls, path: Path):
        async with aiosqlite.connect(path, isolation_level=None) as db:
            db.row_factory = aiosqlite.Row
            await db.executescript(SCHEMA)
            store = cls(db)
            columns = await store._rows("PRAGMA table_info(sessions)")
            if not any(row["name"] == "workspace_id" for row in columns):
                await db.execute(
                    "ALTER TABLE sessions ADD COLUMN workspace_id TEXT NOT NULL DEFAULT 'personal'"
                )
            await db.execute(
                "CREATE INDEX IF NOT EXISTS sessions_by_workspace ON sessions(workspace_id)"
            )
            yield store

    async def _rows(self, query: str, params: tuple = ()) -> list[aiosqlite.Row]:
        async with self.db.execute(query, params) as cursor:
            return list(await cursor.fetchall())

    async def agents(self) -> list[Agent]:
        rows = await self._rows("SELECT data FROM agents ORDER BY rowid")
        return [Agent.model_validate_json(row["data"]) for row in rows]

    async def agent(self, agent_id: str) -> Agent:
        rows = await self._rows("SELECT data FROM agents WHERE id = ?", (agent_id,))
        if not rows:
            raise TotherError(404, "AGENT_NOT_FOUND", "Agent configuration not found.")
        return Agent.model_validate_json(rows[0]["data"])

    async def save_agent(self, agent: Agent) -> None:
        await self.db.execute(
            "INSERT INTO agents (id, data) VALUES (?, ?) "
            "ON CONFLICT(id) DO UPDATE SET data = excluded.data",
            (agent.id, agent.model_dump_json()),
        )

    async def delete_agent(self, agent_id: str) -> None:
        async with self.db.execute("DELETE FROM agents WHERE id = ?", (agent_id,)) as cursor:
            if not cursor.rowcount:
                raise TotherError(404, "AGENT_NOT_FOUND", "Agent configuration not found.")

    async def adapters(self) -> list[CustomAdapter]:
        rows = await self._rows("SELECT data FROM adapters ORDER BY rowid")
        return [CustomAdapter.model_validate_json(row["data"]) for row in rows]

    async def save_adapter(self, adapter: CustomAdapter) -> None:
        await self.db.execute(
            "INSERT INTO adapters (id, data) VALUES (?, ?) "
            "ON CONFLICT(id) DO UPDATE SET data = excluded.data",
            (adapter.id, adapter.model_dump_json()),
        )

    async def delete_adapter(self, adapter_id: str) -> None:
        await self.db.execute("DELETE FROM adapters WHERE id = ?", (adapter_id,))

    async def sessions(self, workspace_id: str | None = None) -> list[Session]:
        where = "WHERE workspace_id = ? " if workspace_id is not None else ""
        params = (workspace_id,) if workspace_id is not None else ()
        rows = await self._rows(
            f"SELECT {SESSION_FIELDS} FROM sessions {where}ORDER BY coalesce("
            "(SELECT max(updated_at) FROM runs WHERE session_id = sessions.id), created_at) DESC",
            params,
        )
        return [Session(**dict(row)) for row in rows]

    async def create_session(self, title: str, workspace_id: str) -> Session:
        session = Session(id=uuid4().hex, title=title, workspace_id=workspace_id, created_at=now())
        await self.db.execute(
            "INSERT INTO sessions (id, title, created_at, workspace_id) VALUES (?, ?, ?, ?)",
            (session.id, title, session.created_at, workspace_id),
        )
        return session

    async def session_summary(self, session_id: str) -> Session:
        rows = await self._rows(
            f"SELECT {SESSION_FIELDS} FROM sessions WHERE id = ?", (session_id,)
        )
        if not rows:
            raise TotherError(404, "SESSION_NOT_FOUND", "Tother session not found.")
        return Session(**dict(rows[0]))

    async def session(self, session: Session) -> SessionDetail:
        rows = await self._rows(
            "SELECT data FROM runs WHERE session_id = ? ORDER BY rowid DESC LIMIT 20",
            (session.id,),
        )
        runs = [Run.model_validate_json(row["data"]) for row in reversed(rows)]
        return SessionDetail(
            **session.model_dump(exclude={"status"}),
            status=runs[-1].status if runs else None,
            runs=runs,
        )

    async def workspace_running(self, workspace_id: str) -> bool:
        return bool(
            await self._rows(
                "SELECT 1 FROM runs JOIN sessions ON sessions.id = runs.session_id "
                "WHERE sessions.workspace_id = ? "
                "AND runs.status IN ('planning', 'running') LIMIT 1",
                (workspace_id,),
            )
        )

    async def active_session(self, session_id: str, *, except_id: str) -> bool:
        return bool(
            await self._rows(
                "SELECT 1 FROM runs WHERE session_id = ? AND id != ? "
                "AND status IN ('planning', 'draft', 'running') LIMIT 1",
                (session_id, except_id),
            )
        )

    async def archive_attempt(self, run_id: str, task: Task) -> None:
        await self.db.execute(
            "INSERT OR IGNORE INTO task_attempts VALUES (?, ?, ?, ?)",
            (run_id, task.id, task.attempt, task.model_dump_json()),
        )

    async def attempts(self, run_id: str, task_id: str) -> list[Task]:
        rows = await self._rows(
            "SELECT data FROM task_attempts WHERE run_id = ? AND task_id = ? ORDER BY rowid DESC",
            (run_id, task_id),
        )
        return [Task.model_validate_json(row["data"]) for row in rows]

    async def delete_workspace(self, workspace_id: str) -> None:
        await self.db.execute("DELETE FROM sessions WHERE workspace_id = ?", (workspace_id,))

    async def workspace_run_ids(self, workspace_id: str) -> list[str]:
        rows = await self._rows(
            "SELECT runs.id FROM runs JOIN sessions ON sessions.id = runs.session_id "
            "WHERE sessions.workspace_id = ?",
            (workspace_id,),
        )
        return [row["id"] for row in rows]

    async def run(self, session_id: str, run_id: str) -> Run:
        rows = await self._rows(
            "SELECT data FROM runs WHERE session_id = ? AND id = ?", (session_id, run_id)
        )
        if not rows:
            raise TotherError(404, "RUN_NOT_FOUND", "Tother run not found in this session.")
        return Run.model_validate_json(rows[0]["data"])

    async def create_run(self, run: Run) -> None:
        try:
            await self.db.execute(
                "INSERT INTO runs VALUES (?, ?, ?, ?, ?)",
                (run.id, run.session_id, run.status, now(), run.model_dump_json()),
            )
        except aiosqlite.IntegrityError:
            sessions = await self._rows("SELECT id FROM sessions WHERE id = ?", (run.session_id,))
            if not sessions:
                raise TotherError(404, "SESSION_NOT_FOUND", "Tother session not found.") from None
            raise TotherError(
                409, "SESSION_BUSY", "Finish or discard the current plan first."
            ) from None

    async def save_run(self, run: Run, *, previous: str | None = None) -> None:
        where = "id = ?" if previous is None else "id = ? AND status = ?"
        keys = (run.id,) if previous is None else (run.id, previous)
        async with self.db.execute(
            f"UPDATE runs SET status = ?, updated_at = ?, data = ? WHERE {where}",
            (run.status, now(), run.model_dump_json(), *keys),
        ) as cursor:
            if not cursor.rowcount:
                raise TotherError(409, "RUN_CHANGED", "The task state changed. Refresh and retry.")

    async def interrupt_active(self) -> None:
        rows = await self._rows("SELECT data FROM runs WHERE status IN ('planning', 'running')")
        for row in rows:
            run = Run.model_validate_json(row["data"])
            run.status = "interrupted"
            run.finished_at = now()
            run.error = "Slothy restarted or shut down while this run was active."
            for task in run.tasks:
                if task.status in {"queued", "sending", "working"}:
                    task.status = "unknown" if task.status == "sending" else "interrupted"
                    task.finished_at = run.finished_at
            await self.save_run(run)
