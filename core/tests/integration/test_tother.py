"""Exercise Tother's HTTP API with real loopback A2A endpoints and an offline model."""

import asyncio
import json
import os
import sqlite3
import sys
import threading
import time
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.api import create_app
from app.config import CheckpointSettings
from app.tother import workspace as review_workspace
from app.tother.profiles import PROFILES, LocalProfiles, Profile

PREFIX = "/api/v1/tother"
TOKEN = "fixture-only-agent-token"


def model_content(data):
    if "agents" in data:
        return json.dumps(
            {
                "tasks": [
                    {
                        "agent_id": agent["id"],
                        "title": agent["name"],
                        "instruction": f"Read-only review by {agent['name']}.",
                    }
                    for agent in data["agents"]
                ]
            }
        )
    return "# Slothy report\n\n" + "\n".join(
        result["result"] or result["status"] for result in data["results"]
    )


def model_settings(base):
    return {
        "id": "fixture",
        "name": "Model fixture",
        "template": "deepseek",
        "protocol": "openai",
        "api_key": "fixture-only-model-key",
        "base_url": base + "/llm",
        "models": [{"id": "deepseek-flash"}, {"id": "deepseek-v4-pro"}],
    }


@contextmanager
def agents_server(*, release_async=None):
    requests = []

    class Peer(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send_json(self, data, status=200):
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            name = self.path.split("/")[1]
            origin = f"http://127.0.0.1:{self.server.server_port}"
            self.send_json(
                {
                    "name": name,
                    "description": "Test agent",
                    "supportedInterfaces": [
                        {
                            "url": (
                                origin + f"/{name}/rpc"
                                if name != "cross-origin"
                                else "https://another-agent.invalid/rpc"
                            ),
                            "protocolBinding": "JSONRPC",
                            "protocolVersion": "1.0",
                        }
                    ],
                    "skills": [{"name": "Text review"}],
                }
            )

        def do_POST(self):
            name = self.path.split("/")[1]
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/llm/chat/completions":
                requests.append(("llm", "completion", payload, None))
                content = model_content(json.loads(payload["messages"][-1]["content"]))
                self.send_json(
                    {
                        "id": "chatcmpl-fixture",
                        "object": "chat.completion",
                        "created": 1,
                        "model": payload["model"],
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": content},
                                "finish_reason": "stop",
                            }
                        ],
                    }
                )
                return
            method = payload["method"]
            requests.append((name, method, payload["params"], self.headers.get("Authorization")))
            if self.headers.get("A2A-Version") != "1.0" or (
                name == "async" and self.headers.get("Authorization") != "Bearer " + TOKEN
            ):
                self.send_json({}, 401)
                return
            if name == "lost":
                self.send_json({}, 503)
                return
            if name in {"direct", "files", "observer"}:
                part = {"text": "Direct evidence"}
                if name == "files":
                    part = {
                        "data": {
                            "kind": "slothy.workspace-changes.v1",
                            "summary": "Candidate patch",
                            "changes": [
                                {"path": "note.txt", "content": "  reviewed\n"},
                                {"path": "added.txt", "content": "new file\n"},
                            ],
                        }
                    }
                elif name == "observer":
                    part = {"text": "Downstream observation"}
                result = {
                    "message": {
                        "role": "ROLE_AGENT",
                        "messageId": "answer-1",
                        "contextId": "direct-context",
                        "parts": [part],
                    }
                }
            else:
                result = {
                    "id": f"{name}-task",
                    "contextId": f"{name}-context",
                    "status": {"state": "TASK_STATE_WORKING"},
                }
                if method == "SendMessage":
                    if name == "failure":
                        result["status"]["state"] = "TASK_STATE_FAILED"
                    result = {"task": result}
                elif method == "CancelTask":
                    result["status"]["state"] = "TASK_STATE_CANCELED"
                elif name == "async" and (release_async is None or release_async.is_set()):
                    result["status"]["state"] = "TASK_STATE_COMPLETED"
                    result["artifacts"] = [
                        {
                            "artifactId": "evidence",
                            "parts": [{"data": {"finding": "Async evidence"}}],
                        }
                    ]
            self.send_json({"jsonrpc": "2.0", "id": payload["id"], "result": result})

    with ThreadingHTTPServer(("127.0.0.1", 0), Peer) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            server.shutdown()
            worker.join()


def make_app(path, model_inputs, planner=model_content):
    def answer(messages):
        data = json.loads(messages[-1].content)
        model_inputs.append(data)
        return AIMessage(content=planner(data))

    return create_app(
        checkpoint_settings=CheckpointSettings(sqlite_path=path),
        model_provider=SimpleNamespace(get_chat_model=lambda: RunnableLambda(answer)),
        memory_processing="rules",
    )


def register(client, base, name, *, token=None):
    form = {"name": name, "card_url": f"{base}/{name}/agent-card", "bearer_token": token}
    response = client.post(PREFIX + "/agents", json=form)
    assert response.status_code == 201, response.text
    return response.json()


def publish(client, agent_ids, *, workspace_id="personal", **options):
    session = client.post(
        PREFIX + "/sessions", json={"title": "Tother checks", "workspace_id": workspace_id}
    )
    assert session.status_code == 201, session.text
    path = PREFIX + "/sessions/" + session.json()["id"]
    data = {"objective": "Compare two notes", "agent_ids": agent_ids, **options}
    response = client.post(path + "/runs", json=data)
    assert response.status_code == 202, response.text
    return path, path + "/runs/" + response.json()["id"], data


def wait_for(client, path, accept):
    until = time.monotonic() + 8
    while True:
        response = client.get(path)
        assert response.status_code == 200, response.text
        run = response.json()
        if accept(run):
            return run
        assert time.monotonic() < until, run
        time.sleep(0.03)


def test_two_agent_dispatch_and_persisted_report(tmp_path):
    path = tmp_path / "app.sqlite"
    model_inputs = []
    app = make_app(path, model_inputs)
    with agents_server() as (base, calls), TestClient(app) as client:
        local = register(client, base, "direct")
        remote = register(client, base, "async", token=TOKEN)
        assert remote["requires_token"] and remote["credential_ready"]
        assert TOKEN not in json.dumps(remote)
        session, run, form = publish(client, [local["id"], remote["id"]])
        options = client.post(f"{PREFIX}/agents/{local['id']}/options", json={})
        assert options.json() == {"model": None, "reasoning_effort": None}

        draft = wait_for(client, run, lambda item: item["status"] == "draft")
        assert len(draft["tasks"]) == 2 and calls == []
        assert client.post(session + "/runs", json=form).status_code == 409
        assert client.post(run + "/approve").status_code == 202
        assert client.post(run + "/approve").status_code == 409
        result = wait_for(client, run, lambda item: item["status"] == "completed")

        assert "Direct evidence" in result["result"] and "Async evidence" in result["result"]
        assert [task["status"] for task in result["tasks"]] == ["completed", "completed"]
        assert result["tasks"][1]["remote_task_id"] == "async-task"
        sends = {name: params for name, method, params, _ in calls if method == "SendMessage"}
        assert sum(method == "SendMessage" for _, method, _, _ in calls) == 2
        for task in draft["tasks"]:
            message = sends[task["agent_name"]]["message"]
            assert message["messageId"] == task["id"]
            global_info, subtask_info = [
                json.loads(part["text"].split("\n", 1)[1]) for part in message["parts"]
            ]
            assert global_info["objective"] == "Compare two notes"
            assert len(global_info["tasks"]) == 2
            assert subtask_info["objective"] == task["instruction"]
            assert subtask_info["upstream"] == []
        assert any(name == "async" and method == "GetTask" for name, method, _, _ in calls)
        assert TOKEN not in json.dumps(model_inputs)
        assert client.get("/api/v1/threads/" + result["session_id"]).status_code == 404
        assert client.get(session).json()["runs"][0]["result"] == result["result"]

    assert TOKEN.encode() not in path.with_suffix(".tother.sqlite").read_bytes()
    with TestClient(make_app(path, [])) as reopened:
        assert reopened.get(run).json()["result"] == result["result"]
        saved_agents = reopened.get(PREFIX + "/agents").json()
        assert saved_agents[1]["requires_token"] and not saved_agents[1]["credential_ready"]


def test_unconfirmed_dispatch_is_never_retried(tmp_path):
    app = make_app(tmp_path / "app.sqlite", [])
    with agents_server() as (base, calls), TestClient(app) as client:
        available = register(client, base, "direct")
        lost = register(client, base, "lost")
        _, run, _ = publish(client, [available["id"], lost["id"]])
        wait_for(client, run, lambda item: item["status"] == "draft")
        assert client.post(run + "/approve").status_code == 202
        result = wait_for(client, run, lambda item: item["status"] == "partial")
        assert result["tasks"][1]["status"] == "unknown"
        assert "Direct evidence" in result["result"]
        assert sum(name == "lost" for name, _, _, _ in calls) == 1


def test_resume_run_retains_completed_tasks_and_queries_the_original_remote_task(tmp_path):
    path = tmp_path / "app.sqlite"
    release = threading.Event()

    def planner(data):
        if "agents" not in data:
            return model_content(data)
        plan = json.loads(model_content(data))
        plan["tasks"][0]["key"] = "upstream"
        plan["tasks"][1]["depends_on"] = ["upstream"]
        return json.dumps(plan)

    with agents_server(release_async=release) as (base, calls):
        with TestClient(make_app(path, [], planner)) as client:
            remote = register(client, base, "async", token=TOKEN)
            ids = [remote["id"]]
            ids.extend(
                register(client, base, name)["id"] for name in ("observer", "direct", "lost")
            )
            _, run, _ = publish(client, ids)
            wait_for(client, run, lambda item: item["status"] == "draft")
            assert client.post(run + "/approve").status_code == 202
            before = wait_for(
                client,
                run,
                lambda item: (
                    [task["status"] for task in item["tasks"]]
                    == ["working", "blocked", "completed", "unknown"]
                ),
            )

        with TestClient(make_app(path, [], planner)) as client:
            assert client.get(run).json()["status"] == "interrupted"
            assert client.post(run + "/resume").status_code == 202
            needs_token = wait_for(client, run, lambda item: item["status"] == "partial")
            assert needs_token["tasks"][0]["status"] == "interrupted"
            assert "bearer token" in needs_token["tasks"][0]["error"]
            restored = client.put(
                PREFIX + "/agents/" + remote["id"],
                json={
                    "name": remote["name"],
                    "card_url": remote["card_url"],
                    "bearer_token": TOKEN,
                },
            )
            assert restored.status_code == 200 and restored.json()["revision"] == remote["revision"]
            assert client.post(run + "/resume").status_code == 202
            assert client.post(run + "/resume").status_code == 409
            release.set()
            after = wait_for(client, run, lambda item: item["status"] == "partial")

    upstream, dependent, completed, unknown = after["tasks"]
    assert upstream["id"] == before["tasks"][0]["id"]
    assert upstream["remote_task_id"] == "async-task" and upstream["status"] == "completed"
    assert dependent["status"] == "completed"
    assert completed == before["tasks"][2]
    assert unknown == before["tasks"][3]
    sends = [name for name, method, *_ in calls if method == "SendMessage"]
    assert sorted(sends) == ["async", "direct", "lost", "observer"]
    assert any(name == "async" and method == "GetTask" for name, method, *_ in calls)


@pytest.mark.parametrize("mode", ["review", "quick"])
def test_resume_interrupted_planning_keeps_the_approval_boundary(tmp_path, monkeypatch, mode):
    path = tmp_path / "app.sqlite"

    async def pending(*_):
        await asyncio.Event().wait()

    with agents_server() as (base, calls):
        with monkeypatch.context() as scoped:
            scoped.setattr("app.tother.service.model_text", pending)
            with TestClient(make_app(path, [])) as client:
                agent = register(client, base, "direct")
                _, run, _ = publish(client, [agent["id"]], mode=mode)
                if mode == "quick":
                    assert client.post(run + "/approve", json={"revision": 1}).status_code == 202
                assert client.get(run).json()["tasks"] == []

        with TestClient(make_app(path, [])) as client:
            interrupted = client.get(run).json()
            assert interrupted["status"] == "interrupted"
            assert client.post(run + "/resume").status_code == 202
            if mode == "review":
                draft = wait_for(client, run, lambda item: item["status"] == "draft")
                assert draft["approved_at"] is None and calls == []
                assert client.post(run + "/approve").status_code == 202
            complete = wait_for(client, run, lambda item: item["status"] == "completed")
            if mode == "quick":
                assert complete["approved_at"] == interrupted["approved_at"]
            assert sum(method == "SendMessage" for _, method, *_ in calls) == 1


def test_selected_model_and_effort_are_used_for_plan_and_summary(tmp_path):
    app = create_app(
        checkpoint_settings=CheckpointSettings(sqlite_path=tmp_path / "app.sqlite"),
        work_tools=[],
        memory_processing="rules",
    )
    with agents_server() as (base, calls), TestClient(app) as client:
        configured = client.post("/api/v1/settings/providers", json=model_settings(base))
        assert configured.status_code == 201, configured.text
        catalog = client.get("/api/v1/models").json()
        assert catalog["default"] == "fixture/deepseek-flash"

        agent = register(client, base, "direct")
        session = client.post(PREFIX + "/sessions", json={"title": "Selected model"}).json()
        runs = PREFIX + "/sessions/" + session["id"] + "/runs"
        data = {
            "objective": "Review a note",
            "agent_ids": [agent["id"]],
            "model": "fixture/deepseek-v4-pro",
            "reasoning_effort": "high",
        }
        assert client.post(runs, json={**data, "model": "unknown"}).json()["code"] == (
            "MODEL_UNAVAILABLE"
        )
        assert client.post(runs, json={**data, "reasoning_effort": "unsupported"}).json()[
            "code"
        ] == ("REASONING_UNAVAILABLE")
        published = client.post(runs, json=data)
        assert published.status_code == 202, published.text
        run = runs + "/" + published.json()["id"]
        draft = wait_for(client, run, lambda item: item["status"] in {"draft", "failed"})
        assert draft["status"] == "draft", draft
        assert draft["model"] == data["model"]
        assert draft["reasoning_effort"] == "high"
        assert client.post(run + "/approve").status_code == 202
        complete = wait_for(client, run, lambda item: item["status"] in {"completed", "partial"})
        assert complete["status"] == "completed", complete
        completions = [params for name, _, params, _ in calls if name == "llm"]
        assert [(item["model"], item["reasoning_effort"]) for item in completions] == [
            ("deepseek-v4-pro", "high"),
            ("deepseek-v4-pro", "high"),
        ]


def test_agent_changes_invalidate_draft_and_shutdown_retains_remote_id(tmp_path):
    path = tmp_path / "app.sqlite"
    with agents_server() as (base, calls), TestClient(make_app(path, [])) as client:
        agent = register(client, base, "waiting")
        session, run, form = publish(client, [agent["id"]])
        wait_for(client, run, lambda item: item["status"] == "draft")
        updated = client.put(
            PREFIX + "/agents/" + agent["id"],
            json={
                "name": "Updated",
                "card_url": agent["card_url"],
            },
        )
        assert updated.status_code == 200
        assert client.post(run + "/approve").json()["code"] == "AGENT_CHANGED"
        assert calls == []
        assert client.post(run + "/discard").json()["status"] == "discarded"
        next_run = client.post(session + "/runs", json=form).json()
        active = session + "/runs/" + next_run["id"]
        wait_for(client, active, lambda item: item["status"] == "draft")
        assert client.post(active + "/approve").status_code == 202
        wait_for(client, active, lambda item: item["tasks"][0]["status"] == "working")

    with TestClient(make_app(path, [])) as reopened:
        interrupted = reopened.get(active).json()
        assert interrupted["status"] == "interrupted"
        assert interrupted["tasks"][0]["remote_task_id"] == "waiting-task"
        assert sum(method == "SendMessage" for _, method, _, _ in calls) == 1


def test_agent_origin_and_storage_are_isolated(tmp_path):
    path = tmp_path / "app.sqlite"
    with agents_server() as (base, calls), TestClient(make_app(path, [])) as client:
        bad = client.post(
            PREFIX + "/agents",
            json={
                "name": "Cross origin",
                "card_url": base + "/cross-origin/agent-card",
            },
        )
        assert bad.status_code == 422 and bad.json()["code"] == "AGENT_DISCOVERY_FAILED"
        assert client.get(PREFIX + "/agents").json() == []
        assert calls == []
    with closing(sqlite3.connect(path.with_suffix(".tother.sqlite"))) as db:
        table = db.execute("SELECT name FROM sqlite_master WHERE name = 'runs'").fetchone()
        assert table == ("runs",)
    path.with_suffix(".tother.sqlite").write_bytes(b"corrupt Tother storage")
    with TestClient(make_app(path, [])) as reopened:
        assert reopened.get(PREFIX + "/sessions").status_code == 503
        assert reopened.get("/api/v1/threads").status_code == 200


def test_workspace_sessions_are_scoped_and_follow_workspace_lifecycle(tmp_path):
    path = tmp_path / "app.sqlite"
    endpoint = PREFIX + "/sessions"
    with agents_server() as (base, _), TestClient(make_app(path, [])) as client:
        workspace = client.post("/api/v1/workspaces", json={"name": "Research"})
        assert workspace.status_code == 201, workspace.text
        workspace_id = workspace.json()["id"]
        workspace_path = "/api/v1/workspaces/" + workspace_id

        personal = client.post(endpoint, json={"title": "Personal"}).json()
        project = client.post(endpoint, json={"title": "Project", "workspace_id": workspace_id})
        assert project.status_code == 201, project.text
        session = project.json()
        assert session["workspace_id"] == workspace_id
        assert session["created_at"] and session["status"] is None
        assert personal["workspace_id"] == "personal"
        assert client.get(endpoint, params={"workspace_id": workspace_id}).json() == [session]
        assert client.get(endpoint, params={"workspace_id": "personal"}).json() == [personal]
        assert {item["id"] for item in client.get(endpoint).json()} == {
            session["id"],
            personal["id"],
        }
        invalid = client.post(endpoint, json={"title": "Missing", "workspace_id": "missing"})
        assert invalid.status_code == 404 and invalid.json()["code"] == "WORKSPACE_NOT_FOUND"

        agent = register(client, base, "waiting")
        session_path = endpoint + "/" + session["id"]
        result = client.post(
            session_path + "/runs", json={"objective": "Review a note", "agent_ids": [agent["id"]]}
        )
        assert result.status_code == 202, result.text
        run = session_path + "/runs/" + result.json()["id"]
        wait_for(client, run, lambda item: item["status"] == "draft")
        assert client.post(run + "/approve").status_code == 202
        wait_for(client, run, lambda item: item["tasks"][0]["status"] == "working")
        blocked = client.delete(workspace_path)
        assert blocked.status_code == 409 and blocked.json()["code"] == "WORKSPACE_BUSY"

    with TestClient(make_app(path, [])) as client:
        saved = client.get(endpoint, params={"workspace_id": workspace_id}).json()
        assert len(saved) == 1 and saved[0]["id"] == session["id"]
        assert saved[0]["status"] == "interrupted"
        assert client.delete(workspace_path).status_code == 204
        assert client.get(endpoint, params={"workspace_id": workspace_id}).status_code == 404
        assert client.get(session_path).status_code == 404
        assert client.get(endpoint).json() == [personal]

    with closing(sqlite3.connect(path.with_suffix(".tother.sqlite"))) as db:
        assert db.execute(
            "SELECT count(*) FROM runs WHERE session_id = ?", (session["id"],)
        ).fetchone() == (0,)


def test_legacy_tother_sessions_are_restored_in_personal_workspace(tmp_path):
    path = tmp_path / "app.sqlite"
    with closing(sqlite3.connect(path.with_suffix(".tother.sqlite"))) as db, db:
        db.execute(
            "CREATE TABLE sessions "
            "(id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO sessions VALUES ('legacy', 'Older session', '2026-01-01T00:00:00+00:00')"
        )

    with TestClient(make_app(path, [])) as client:
        legacy = client.get(PREFIX + "/sessions?workspace_id=personal").json()
        assert len(legacy) == 1 and legacy[0]["workspace_id"] == "personal"
        assert legacy[0]["id"] == "legacy" and legacy[0]["title"] == "Older session"
        assert client.get(PREFIX + "/sessions/legacy").json() == {**legacy[0], "runs": []}


def test_invalid_plan_falls_back_but_requires_current_approval(tmp_path):
    def planner(data):
        if "agents" in data and not data["confirmed"]:
            return json.dumps(
                {
                    "tasks": [
                        {
                            "key": "self",
                            "agent_id": data["agents"][0]["id"],
                            "title": "Invalid",
                            "instruction": "Cannot precede itself",
                            "depends_on": ["self"],
                        }
                    ]
                }
            )
        return model_content(data)

    with (
        agents_server() as (base, calls),
        TestClient(make_app(tmp_path / "app.sqlite", [], planner)) as client,
    ):
        agent = register(client, base, "direct")
        _, path, _ = publish(client, [agent["id"]], acceptance="Use two examples")
        draft = wait_for(client, path, lambda run: run["status"] == "draft")
        assert draft["mode"] == "quick" and draft["planning_error"]
        assert draft["acceptance"] == "Use two examples" and calls == []
        assert (
            client.post(path + "/approve", json={"revision": draft["revision"] - 1}).status_code
            == 409
        )
        assert calls == []
        approved = client.post(path + "/approve", json={"revision": draft["revision"]})
        assert approved.status_code == 202, approved.text
        assert wait_for(client, path, lambda run: run["status"] == "completed")["result"]


def test_manual_plan_edit_and_switch_keep_confirmation_required(tmp_path):
    with (
        agents_server() as (base, calls),
        TestClient(make_app(tmp_path / "app.sqlite", [])) as client,
    ):
        agent = register(client, base, "direct")
        _, path, _ = publish(client, [agent["id"]])
        original = wait_for(client, path, lambda run: run["status"] == "draft")
        form = {
            "revision": original["revision"],
            "mode": "quick",
            "objective": "Revised goal",
            "acceptance": "Use the revised scope",
            "agent_ids": [agent["id"]],
        }
        updated = client.put(path + "/draft", json=form)
        assert updated.status_code == 200, updated.text
        draft = updated.json()
        assert draft["mode"] == "quick" and draft["tasks"] == [] and calls == []
        assert (
            client.post(path + "/approve", json={"revision": original["revision"]}).status_code
            == 409
        )
        assert (
            client.post(path + "/approve", json={"revision": draft["revision"]}).status_code == 202
        )
        result = wait_for(client, path, lambda run: run["status"] == "completed")
        assert result["tasks"][0]["dispatch"]["global_info"]["objective"] == "Revised goal"


def test_running_subtask_stops_only_after_remote_confirmation(tmp_path):
    with (
        agents_server() as (base, calls),
        TestClient(make_app(tmp_path / "app.sqlite", [])) as client,
    ):
        agent = register(client, base, "waiting")
        _, path, _ = publish(client, [agent["id"]])
        draft = wait_for(client, path, lambda run: run["status"] == "draft")
        assert (
            client.post(path + "/approve", json={"revision": draft["revision"]}).status_code == 202
        )
        active = wait_for(client, path, lambda run: run["tasks"][0]["status"] == "working")
        response = decision(client, path, active["tasks"][0], "cancel")
        assert response.status_code == 200, response.text
        assert response.json()["tasks"][0]["status"] == "canceled"
        assert any(method == "CancelTask" for _, method, *_ in calls)


def test_native_local_card_takes_priority_over_installation(tmp_path, monkeypatch):
    with (
        agents_server() as (base, _),
        TestClient(make_app(tmp_path / "app.sqlite", [])) as client,
    ):
        profile = Profile(
            "native-priority",
            "Native candidate",
            "unused",
            "@fixture/acp",
            "unused",
            native_cards=(f"{base}/direct/agent-card",),
            can_install=True,
        )
        monkeypatch.setitem(PROFILES, profile.id, profile)
        found = next(
            item for item in client.get(PREFIX + "/agents/local").json() if item["id"] == profile.id
        )
        assert found["source"] == "a2a" and not found["install_required"]
        agent = client.post(f"{PREFIX}/agents/local/{profile.id}/connect", json={})
        assert agent.status_code == 200, agent.text
        assert agent.json()["local_profile"] is None


def test_local_adapter_is_never_downloaded_without_consent(tmp_path, monkeypatch):
    profile = Profile(
        "confirm", "Consent check", "unused", "@fixture/acp", "unused", can_install=True
    )
    monkeypatch.setitem(PROFILES, profile.id, profile)
    command, installed = LocalProfiles.command, LocalProfiles.installed
    monkeypatch.setattr(
        LocalProfiles,
        "command",
        lambda self, item: None if item.id == profile.id else command(self, item),
    )
    monkeypatch.setattr(
        LocalProfiles,
        "installed",
        lambda self, item: item.id == profile.id or installed(self, item),
    )
    downloads = []

    async def download(_):
        downloads.append("started")

    monkeypatch.setattr(LocalProfiles, "install_codex", download)
    with TestClient(make_app(tmp_path / "app.sqlite", [])) as client:
        path = PREFIX + "/agents/local/confirm/connect"
        result = client.post(path, json={"install_adapter": False})
        assert result.status_code == 409 and result.json()["code"] == "ADAPTER_CONSENT"
        assert downloads == []
        client.post(path, json={"install_adapter": True})
        assert downloads == ["started"]


def decision(client, run_path, task, action, **options):
    return client.post(
        f"{run_path}/tasks/{task['id']}/action",
        json={
            "action": action,
            "attempt": task["attempt_id"] or task["id"],
            **options,
        },
    )


def task_plan(data, *, file_proposal=False):
    if "agents" not in data:
        return model_content(data)
    agents = {agent["name"]: agent["id"] for agent in data["agents"]}
    return json.dumps(
        {
            "tasks": [
                {
                    "key": "upstream",
                    "title": "Upstream",
                    "instruction": "Prepare the material",
                    "agent_id": agents["files" if file_proposal else "failure"],
                    "deliverable": "files" if file_proposal else "text",
                },
                {
                    "key": "downstream",
                    "title": "Dependent",
                    "instruction": "Use upstream material",
                    "agent_id": agents["observer"],
                    "depends_on": ["upstream"],
                },
                {
                    "key": "parallel",
                    "title": "Independent",
                    "instruction": "Check separately",
                    "agent_id": agents["direct"],
                },
            ]
        }
    )


def test_failed_dependency_isolated_and_user_can_reassign(tmp_path):
    with (
        agents_server() as (base, calls),
        TestClient(make_app(tmp_path / "app.sqlite", [], task_plan)) as client,
    ):
        ids = [register(client, base, agent)["id"] for agent in ("failure", "observer", "direct")]
        _, path, _ = publish(client, ids)
        draft = wait_for(client, path, lambda run: run["status"] == "draft")
        assert (
            client.post(path + "/approve", json={"revision": draft["revision"]}).status_code == 202
        )
        partial = wait_for(client, path, lambda run: run["status"] == "partial")
        upstream, downstream, independent = partial["tasks"]
        assert [task["status"] for task in partial["tasks"]] == ["failed", "blocked", "completed"]
        assert all(name != "observer" for name, method, *_ in calls if method == "SendMessage")
        retry = decision(client, path, upstream, "retry", agent_id=ids[2])
        assert retry.status_code == 200, retry.text
        complete = wait_for(client, path, lambda run: run["status"] == "completed")
        new_upstream, new_downstream, new_independent = complete["tasks"]
        assert independent["result"] == new_independent["result"]
        assert new_upstream["attempt_id"] and new_upstream["agent_id"] == ids[2]
        assert new_downstream["dispatch"]["upstream"] == [
            {"task_id": upstream["id"], "attempt": new_upstream["attempt_id"]}
        ]
        archived = client.get(f"{path}/tasks/{upstream['id']}/attempts").json()
        assert [item["status"] for item in archived] == ["failed"]
        assert downstream["id"] == new_downstream["id"]


def test_files_pass_to_downstream_and_apply_restore_is_persistent(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    note = workspace / "note.txt"
    note.write_bytes(b"original\n")
    added = workspace / "added.txt"
    app_path = tmp_path / "app.sqlite"

    def planner(data):
        return task_plan(data, file_proposal=True)

    with agents_server() as (base, _), TestClient(make_app(app_path, [], planner)) as client:
        created = client.post(
            "/api/v1/workspaces", json={"name": "Files", "directory": str(workspace)}
        )
        assert created.status_code == 201, created.text
        ids = [register(client, base, agent)["id"] for agent in ("files", "observer", "direct")]
        _, path, _ = publish(
            client,
            ids,
            workspace_id=created.json()["id"],
            file_changes=True,
            reference_files=["note.txt"],
        )
        draft = wait_for(client, path, lambda run: run["status"] == "draft")
        assert (
            client.post(path + "/approve", json={"revision": draft["revision"]}).status_code == 202
        )
        complete = wait_for(client, path, lambda run: run["status"] == "completed")
        upstream, downstream, independent = complete["tasks"]
        assert upstream["review"] == downstream["review"] == "pending"
        inputs = {
            item["path"]: item["content"]
            for item in downstream["dispatch"]["subtask_info"]["workspace"]["inputs"]
        }
        assert inputs == {"note.txt": "  reviewed\n", "added.txt": "new file\n"}
        assert (
            independent["dispatch"]["subtask_info"]["workspace"]["inputs"][0]["content"]
            == "original\n"
        )
        assert note.read_bytes() == b"original\n"
        assert not added.exists()
        changes = f"{path}/tasks/{upstream['id']}/changes"
        preview = client.get(changes).json()
        assert preview["state"] == "pending" and "+  reviewed" in preview["files"][0]["diff"]
        original_writer = review_workspace.write_file

        def interrupted_writer(target, data):
            if target == added:
                raise OSError("simulated second-file write failure")
            original_writer(target, data)

        with monkeypatch.context() as scoped:
            scoped.setattr(review_workspace, "write_file", interrupted_writer)
            assert decision(client, path, upstream, "apply").status_code == 409
        assert client.get(changes).json()["state"] == "applying"
        assert note.read_bytes() == b"  reviewed\n" and not added.exists()
        assert decision(client, path, upstream, "restore").status_code == 200
        assert note.read_bytes() == b"original\n" and not added.exists()
        applied = decision(client, path, upstream, "apply")
        assert applied.status_code == 200, applied.text
        assert note.read_bytes() == b"  reviewed\n" and added.read_bytes() == b"new file\n"

    with TestClient(make_app(app_path, [], planner)) as client:
        assert client.get(changes).json()["state"] == "applied"
        note.write_bytes(b"external modification\n")
        assert decision(client, path, upstream, "restore").status_code == 409
        assert note.read_bytes() == b"external modification\n" and added.exists()
        note.write_bytes(b"  reviewed\n")
        restored = decision(client, path, upstream, "restore")
        assert restored.status_code == 200, restored.text
        assert note.read_bytes() == b"original\n" and not added.exists()
        invalidated = decision(client, path, upstream, "reject").json()
        assert invalidated["tasks"][1]["stale"]
        assert not invalidated["tasks"][2]["stale"]
        assert invalidated["result"] is None


def write_acp_fixture(tmp_path):
    agent_script = tmp_path / "agent.py"
    agent_script.write_text(
        """
import json
import sys
import time
from pathlib import Path

model, effort = "compact", "low"

def send(item):
    print(json.dumps({"jsonrpc": "2.0", **item}), flush=True)

def config():
    return [
        {"id": "backend-model", "category": "model", "type": "select",
         "currentValue": model, "options": [
             {"group": "available", "name": "Agent catalog", "options": [
                 {"value": "compact", "name": "Compact"},
                 {"value": "large", "name": "Large"},
             ]},
         ]},
        {"id": "reasoning", "category": "thought_level", "type": "select",
         "currentValue": effort, "options": [
             {"value": value, "name": value.capitalize()}
             for value in (["high", "max"] if model == "large" else ["low"])
         ]},
    ]

for line in sys.stdin:
    item = json.loads(line)
    method = item.get("method")
    params = item.get("params", {})
    if method == "initialize":
        result = {"protocolVersion": 1, "agentCapabilities": {"sessionCapabilities": {"close": {}}}}
    elif method == "session/new":
        assert Path(params["cwd"]).resolve() == Path.cwd().resolve()
        model, effort = "compact", "low"
        result = {"sessionId": "stdio-client", "configOptions": config(),
                  "modes": {"currentModeId": "normal", "availableModes": [{"id": "read-only"}]}}
    elif method == "session/set_mode":
        assert params["modeId"] == "read-only"
        result = {}
    elif method == "session/set_config_option":
        if params["configId"] == "backend-model":
            model = params["value"]
            effort = "high" if model == "large" else "low"
        else:
            assert params["configId"] == "reasoning"
            effort = params["value"]
        result = {"configOptions": config()}
    elif method == "session/close":
        result = {}
    elif method == "session/prompt":
        assert len(params["prompt"]) == 2
        workspace = json.loads(params["prompt"][1]["text"].split("\\n", 1)[1])["workspace"]
        answer = f"ACP over real pipes: {model} / {effort}"
        if workspace["inputs"]:
            files = {
                item["path"]: Path(item["path"]).read_bytes().decode("utf-8")
                for item in workspace["inputs"]
            }
            assert all("content" not in item for item in workspace["inputs"])
            visible = sorted(path.as_posix() for path in Path(".").rglob("*") if path.is_file())
            answer += "\\n" + json.dumps({"workspace": workspace["name"], "files": files,
                                           "visible": visible})
            Path("local-output.txt").touch()
        log = Path(sys.argv[1])
        with log.open("a", encoding="utf-8") as prompts:
            prompts.write(f"{model} / {effort}\\n")
        while log.with_suffix(".hold").exists():
            time.sleep(0.03)
        send({"id": "permission", "method": "session/request_permission",
              "params": {"options": [{"kind": "allow_once", "optionId": "yes"},
                                     {"kind": "reject_once", "optionId": "no"}]}})
        assert json.loads(next(sys.stdin))["result"]["outcome"]["optionId"] == "no"
        send({"method": "session/update", "params": {"sessionId": "stdio-client",
              "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text",
                         "text": answer}}}})
        result = {"stopReason": "end_turn"}
    else:
        continue
    send({"id": item["id"], "result": result})
""",
        encoding="utf-8",
    )
    return agent_script


def test_loopback_bridge_runs_real_stdio_and_prompts_only_after_confirmation(tmp_path, monkeypatch):
    agent_script = write_acp_fixture(tmp_path)
    prompts = tmp_path / "prompt-settings.txt"
    profile = Profile("stdio", "Fixture ACP", "fixture", "@fixture/acp", "fixture")
    monkeypatch.setitem(PROFILES, profile.id, profile)
    command = LocalProfiles.command
    monkeypatch.setattr(
        LocalProfiles,
        "command",
        lambda self, item: (
            (sys.executable, str(agent_script), str(prompts))
            if item.id == "stdio"
            else command(self, item)
        ),
    )
    with TestClient(make_app(tmp_path / "app.sqlite", [])) as client:
        found = next(
            item for item in client.get(PREFIX + "/agents/local").json() if item["id"] == "stdio"
        )
        assert found["source"] == "acp" and found["connected_id"] is None
        result = client.post(PREFIX + "/agents/local/stdio/connect", json={})
        assert result.status_code == 200, result.text
        agent = result.json()
        assert agent["local_profile"] == "stdio" and agent["credential_ready"]
        route = f"{PREFIX}/agents/{agent['id']}/options"
        original = client.post(route, json={}).json()
        assert original["model"]["options"][0]["group"] == "Agent catalog"
        assert [level["value"] for level in original["reasoning_effort"]["options"]] == ["low"]
        changed = client.post(route, json={"model": "large"}).json()
        assert changed["model"]["current_value"] == "large"
        assert [level["value"] for level in changed["reasoning_effort"]["options"]] == [
            "high",
            "max",
        ]
        assert not prompts.exists()

        requested = {"model": "large", "reasoning_effort": "max"}
        _, path, _ = publish(
            client,
            [agent["id"]],
            mode="quick",
            agent_settings={agent["id"]: {"model": "compact", "reasoning_effort": "low"}},
        )
        draft = wait_for(client, path, lambda run: run["status"] == "draft")
        assert draft["tasks"] == []
        assert not (tmp_path / "app.tother.adapters" / "jobs").exists()
        assert (
            client.post(
                path + "/approve",
                json={
                    "revision": draft["revision"],
                    "agent_settings": {agent["id"]: requested},
                },
            ).status_code
            == 202
        )
        result = wait_for(client, path, lambda run: run["status"] == "completed")
        assert result["tasks"][0]["result"] == "ACP over real pipes: large / max"
        assert result["tasks"][0]["agent_settings"] == requested
        assert result["agent_settings"] == {agent["id"]: requested}

        _, rejected, _ = publish(
            client,
            [agent["id"]],
            mode="quick",
            agent_settings={agent["id"]: {"model": "compact", "reasoning_effort": "max"}},
        )
        draft = wait_for(client, rejected, lambda run: run["status"] == "draft")
        assert (
            client.post(rejected + "/approve", json={"revision": draft["revision"]}).status_code
            == 202
        )
        failed = wait_for(client, rejected, lambda run: run["status"] == "failed")
        assert "selected thinking level is unavailable" in failed["tasks"][0]["error"]
        assert prompts.read_text(encoding="utf-8") == "large / max\n"


def stored_adapters(client):
    assert client.portal is not None
    return client.portal.call(client.app.state.tother.store.adapters)


@pytest.mark.parametrize("initializes", [False, True], ids=["early-exit", "session-exit"])
def test_custom_agent_requires_handshake(tmp_path, initializes):
    script = tmp_path / "exits.py"
    source = "raise SystemExit(0)\n"
    if initializes:
        source = """
import json

request = json.loads(input())
assert request["method"] == "initialize"
print(json.dumps({"jsonrpc": "2.0", "id": request["id"],
                  "result": {"protocolVersion": 1}}), flush=True)
assert json.loads(input())["method"] == "session/new"
"""
    script.write_text(source, encoding="utf-8")
    with TestClient(make_app(tmp_path / "app.sqlite", [])) as client:
        response = client.post(
            PREFIX + "/agents/custom",
            json={
                "name": "Exits during handshake",
                "runner": "exe",
                "executable": sys.executable,
                "arguments": [str(script)],
            },
        )
        assert response.status_code == 422 and response.json()["code"] == "ACP_HANDSHAKE"
        assert all(
            item["name"] != "Exits during handshake"
            for item in client.get(PREFIX + "/agents/local").json()
        )
        assert stored_adapters(client) == []


def test_custom_agent_roundtrip(tmp_path):
    script = write_acp_fixture(tmp_path)
    app_path = tmp_path / "app.sqlite"
    form = {
        "name": "Filesystem ACP fixture",
        "runner": "exe",
        "executable": sys.executable,
        "arguments": [str(script), str(tmp_path / "prompt-settings.txt")],
    }
    custom_path = PREFIX + "/agents/custom"
    with TestClient(make_app(app_path, [])) as client:
        response = client.post(custom_path, json=form)
        assert response.status_code == 201, response.text
        candidate = response.json()
        assert candidate["source"] == "acp" and candidate["origin"] == "custom"
        assert candidate["id"].startswith("custom:") and candidate["connected_id"] is None
        assert candidate in client.get(PREFIX + "/agents/local").json()
        duplicate = client.post(custom_path, json=form)
        assert duplicate.status_code == 409 and duplicate.json()["code"] == "CUSTOM_DUPLICATE"
        assert [entry.id for entry in stored_adapters(client)] == [candidate["id"]]

    with TestClient(make_app(app_path, [])) as client:
        assert candidate in client.get(PREFIX + "/agents/local").json()
        response = client.post(f"{PREFIX}/agents/local/{candidate['id']}/connect", json={})
        assert response.status_code == 200, response.text
        agent = response.json()
        assert agent["credential_ready"] and agent["local_profile"] == candidate["id"]
        options = client.post(f"{PREFIX}/agents/{agent['id']}/options", json={})
        assert options.status_code == 200
        assert options.json()["model"]["current_value"] == "compact"
        _, run, _ = publish(client, [agent["id"]], mode="quick")
        draft = wait_for(client, run, lambda item: item["status"] == "draft")
        assert (
            client.post(run + "/approve", json={"revision": draft["revision"]}).status_code == 202
        )
        result = wait_for(client, run, lambda item: item["status"] == "completed")
        assert result["tasks"][0]["result"] == "ACP over real pipes: compact / low"

        assert client.delete(f"{PREFIX}/agents/{agent['id']}").status_code == 204
        assert all(
            item["id"] != candidate["id"] for item in client.get(PREFIX + "/agents/local").json()
        )
        assert [item["id"] for item in client.get(PREFIX + "/agents").json()] == []
        assert stored_adapters(client) == []

        pending = client.post(custom_path, json=form)
        assert pending.status_code == 201
        assert client.delete(f"{custom_path}/{pending.json()['id']}").status_code == 204
        assert stored_adapters(client) == []


def test_local_resume_restages_the_approved_files_from_the_selected_workspace(tmp_path):
    app_path = tmp_path / "app.sqlite"
    workspace = tmp_path / "selected project"
    reference = workspace / "docs" / "note.txt"
    reference.parent.mkdir(parents=True)
    original = "  approved input\r\n"
    reference.write_bytes(original.encode("utf-8"))
    (workspace / "unshared.txt").write_text("private", encoding="utf-8")
    prompt_log = tmp_path / "prompts.txt"
    hold = prompt_log.with_suffix(".hold")
    hold.touch()
    form = {
        "name": "Workspace ACP fixture",
        "runner": "exe",
        "executable": sys.executable,
        "arguments": [str(write_acp_fixture(tmp_path)), str(prompt_log)],
    }

    with TestClient(make_app(app_path, [])) as client:
        created = client.post(
            "/api/v1/workspaces", json={"name": "Selected project", "directory": str(workspace)}
        )
        assert created.status_code == 201, created.text
        candidate = client.post(PREFIX + "/agents/custom", json=form).json()
        connected = client.post(f"{PREFIX}/agents/local/{candidate['id']}/connect", json={})
        assert connected.status_code == 200, connected.text
        _, run, _ = publish(
            client,
            [connected.json()["id"]],
            workspace_id=created.json()["id"],
            reference_files=[r"docs\note.txt"],
        )
        wait_for(client, run, lambda item: item["status"] == "draft")
        assert client.post(run + "/approve").status_code == 202
        before = wait_for(
            client,
            run,
            lambda item: item["tasks"][0]["status"] == "working" and prompt_log.is_file(),
        )["tasks"][0]

    hold.unlink()
    reference.write_text("edited after approval", encoding="utf-8")
    with TestClient(make_app(app_path, [])) as client:
        assert client.get(run).json()["status"] == "interrupted"
        assert client.post(run + "/resume").status_code == 202
        complete = wait_for(client, run, lambda item: item["status"] == "completed")["tasks"][0]

    assert complete["remote_task_id"] == before["remote_task_id"]
    assert complete["remote_context_id"] == before["remote_context_id"]
    assert complete["dispatch"] == before["dispatch"]
    assert json.loads(complete["result"].split("\n", 1)[1]) == {
        "workspace": "Selected project",
        "files": {"docs/note.txt": original},
        "visible": ["docs/note.txt"],
    }
    assert prompt_log.read_text(encoding="utf-8").splitlines() == ["compact / low"] * 2
    assert reference.read_text(encoding="utf-8") == "edited after approval"
    assert not (workspace / "local-output.txt").exists()


def test_unsupported_candidate_cannot_connect(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    detected = bin_dir / ("claude.exe" if os.name == "nt" else "claude")
    detected.touch()
    detected.chmod(0o700)
    monkeypatch.setenv("PATH", str(bin_dir), prepend=os.pathsep)
    with TestClient(make_app(tmp_path / "app.sqlite", [])) as client:
        candidates = client.get(PREFIX + "/agents/local").json()
        candidate = next(item for item in candidates if item["id"] == "unsupported:claude")
        assert candidate["source"] == "unsupported" and candidate["detail"] == str(detected)
        assert candidate["connected_id"] is None and candidate["unavailable_reason"]
        response = client.post(f"{PREFIX}/agents/local/{candidate['id']}/connect", json={})
        assert response.status_code == 404 and response.json()["code"] == "CANDIDATE_UNKNOWN"
