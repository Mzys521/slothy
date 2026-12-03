"""Production configuration and a real SDK call against an isolated HTTP provider."""

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import HumanMessage
from PIL import Image, ImageColor

from app.api import ChatInput
from app.config import CheckpointSettings
from app.infrastructure.llm.vision import image_block
from app.providers import ProviderInput, ProviderStore
from tests.support.legacy_app import create_app


def image_urls(messages):
    return [
        part["image_url"]["url"]
        for message in messages
        if isinstance(message.get("content"), list)
        for part in message["content"]
        if part.get("type") == "image_url"
    ]


@pytest.fixture
def upstream():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_args):
            pass

        def reply(self, body, status=200, mime="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", mime)
            # Explicit framing avoids depending on EOF after the test server closes
            # a Windows socket. Keep the real HTTP + provider SDK path under test.
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)
            self.wfile.flush()
            self.close_connection = True

        def do_GET(self):
            assert self.headers.get("Authorization") == "Bearer private-config-key"
            self.reply({"data": [
                {"id": "connected-model"},
                {"id": "image-capable", "input_modalities": ["text", "image"]},
                {"id": "text-only", "input_modalities": ["text"]},
            ]})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append({"body": body, "key": self.headers.get("Authorization")})
            urls = image_urls(body["messages"])
            if urls and body["model"] == "text-only":
                self.reply({"error": {"message": "This model does not support image inputs."}}, 400)
                return
            answer = "Connected."
            if (
                urls
                and body["model"] != "image-ignored"
                and "Name the three vertical color bands" in str(body["messages"])
            ):
                raw = base64.b64decode(urls[0].split(",", 1)[-1])
                with Image.open(BytesIO(raw)) as picture:
                    pixels = [picture.getpixel((x, 0)) for x in (48, 144, 240)]
                colors = ("red", "green", "blue", "yellow", "white", "black")
                names = {ImageColor.getrgb(color): color for color in colors}
                answer = " ".join(names[pixel] for pixel in pixels)
            if body.get("stream"):
                chunks = [
                    {"delta": {"role": "assistant", "content": answer}, "finish_reason": None},
                    {"delta": {}, "finish_reason": "stop"},
                ]
                frames = b"".join(
                    ("data: " + json.dumps({
                        "id": "chatcmpl-configured", "object": "chat.completion.chunk",
                        "created": 1, "model": body["model"],
                        "choices": [{"index": 0, **chunk}],
                    }) + "\n\n").encode()
                    for chunk in chunks
                )
                self.reply(frames + b"data: [DONE]\n\n", mime="text/event-stream")
                return
            response = {
                "id": "chatcmpl-configured",
                "object": "chat.completion",
                "created": 1,
                "model": "connected-model",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": answer},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 11, "completion_tokens": 2, "total_tokens": 13},
            }
            self.reply(response)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/v1", requests
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


def config(url="https://api.example.com/v1"):
    return {
        "id": "my-model",
        "name": "My provider",
        "template": None,
        "protocol": "openai",
        "base_url": url,
        "api_key": "private-config-key",
        "models": [{"id": "connected-model"}],
    }


def test_namespaced_model_identifier_fits_the_public_chat_contract():
    identifier = "p" * 48 + "/" + "m" * 128
    assert ChatInput(message="Hello", model=identifier).model == identifier


def test_first_run_configuration_routes_to_real_sdk_and_persists(tmp_path, monkeypatch, upstream):
    monkeypatch.setenv("SLOTHY_DESKTOP", "1")
    settings = CheckpointSettings(sqlite_path=tmp_path / "checkpoints.sqlite")
    url, requests = upstream
    with TestClient(create_app(checkpoint_settings=settings)) as client:
        base = "/api/v1/settings/providers"
        assert client.get(base).json()["setup_required"]
        assert client.get("/api/v1/models").json() == {"items": [], "default": None}
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404
        discovered = client.post(base + "/discover", json=config(url))
        assert discovered.status_code == 200, discovered.text
        assert discovered.json()["items"][0]["id"] == "connected-model"
        assert [item["image_input"] for item in discovered.json()["items"]] == [None, True, False]
        saved = client.post(base, json=config(url))
        assert saved.status_code == 201, saved.text
        assert saved.json()["has_api_key"] and "api_key" not in saved.json()
        assert "private-config-key" not in client.get(base).text
        assert not client.get(base).json()["setup_required"]
        catalog = client.get("/api/v1/models").json()
        assert catalog["default"] == "my-model/connected-model"
        assert catalog["items"][0]["display_name"] == "connected-model"
        reply = client.post("/api/v1/chat", json={"message": "Hello", "model": catalog["default"]})
        assert reply.status_code == 200, reply.text
        assert reply.json()["response"] == "Connected."
        assert requests[0]["key"] == "Bearer private-config-key"
        assert requests[0]["body"]["model"] == "connected-model"
        assert requests[0]["body"]["tools"]
        stored = (tmp_path / "providers.json").read_text(encoding="utf-8")
        assert "private-config-key" not in stored
    with TestClient(create_app(checkpoint_settings=settings)) as client:
        assert client.get(base).json()["items"][0]["has_api_key"]
        assert not client.get(base).json()["setup_required"]
        patch = {**config(url), "name": "Renamed"}
        del patch["api_key"]
        assert client.put(base + "/my-model", json=patch).json()["name"] == "Renamed"
        assert client.get(base).json()["items"][0]["has_api_key"]
        assert client.delete(base + "/my-model").status_code == 204
        assert client.get(base).json()["setup_required"]
        assert client.get("/api/v1/threads").json()[
            "items"
        ]  # Configuration deletion keeps user data.


@pytest.mark.parametrize(
    ("model_id", "declared", "stream", "vision", "calls", "warning"),
    [
        ("image-capable", True, False, True, 1, None),
        ("image-capable", None, True, True, 2, None),
        ("text-only", False, False, False, 1, "unsupported"),
        ("text-only", True, False, False, 2, "unsupported"),
        ("text-only", None, False, False, 2, "unsupported"),
        ("image-ignored", None, False, False, 2, "unverified"),
    ],
)
def test_uploaded_image_uses_capability_and_preserves_text(
    tmp_path, monkeypatch, upstream, model_id, declared, stream, vision, calls, warning,
):
    monkeypatch.setenv("SLOTHY_DESKTOP", "1")
    settings = CheckpointSettings(sqlite_path=tmp_path / "images.sqlite", _env_file=None)
    url, requests = upstream
    picture = BytesIO()
    Image.new("RGB", (8, 8), "purple").save(picture, "PNG")
    image = picture.getvalue()
    data_url = "data:image/png;base64," + base64.b64encode(image).decode()
    provider = {**config(url), "models": [{"id": model_id, "image_input": declared}]}
    with TestClient(create_app(checkpoint_settings=settings)) as client:
        assert client.post("/api/v1/settings/providers", json=provider).status_code == 201
        assert client.get("/api/v1/models").json()["items"][0]["image_input"] == declared
        thread = client.post("/api/v1/threads", json={"mode": "work"}).json()["thread_id"]
        base = f"/api/v1/threads/{thread}"
        uploaded = client.post(
            base + "/attachments", params={"filename": "photo.PNG", "file_request_id": "photo"},
            content=image,
        )
        assert uploaded.status_code == 201, uploaded.text
        assert uploaded.json()["media_type"] == "image/png"
        retry = client.post(
            base + "/attachments", params={"filename": "photo.PNG", "file_request_id": "photo"},
            content=image,
        )
        assert retry.json() == uploaded.json()
        document = client.post(
            base + "/attachments",
            params={"filename": "notes.txt"},
            content=b"document test marker",
        )
        assert document.status_code == 201
        reply = client.post("/api/v1/chat", json={
            "thread_id": thread, "message": "Describe the inputs.", "stream": stream,
            "attachment_ids": [uploaded.json()["id"], document.json()["id"]],
            "personalization_enabled": False,
        })
        assert reply.status_code == 200, reply.text
        if stream:
            frames = reply.text.strip().split("\n\n")
            events = [frame.split("\ndata: ", 1) for frame in frames]
            deltas = [json.loads(data)["text"] for kind, data in events if kind == "event: delta"]
            assert deltas == ["Connected."]
            result = json.loads(next(data for kind, data in events if kind == "event: done"))
        else:
            result = reply.json()
        assert result["response"] == "Connected."
        assert len(requests) == calls
        picture_input = image_urls(requests[-1]["body"]["messages"])
        assert picture_input == ([data_url] if vision else [])
        if declared is None:
            probe = image_urls(requests[0]["body"]["messages"])
            assert probe and probe != [data_url]
        final_input = str(requests[-1]["body"]["messages"])
        assert "Describe the inputs." in final_input and "document test marker" in final_input
        assert result["memory_trace"].get("image_input_warning") == warning
        advertised = client.get("/api/v1/models").json()["items"][0]["image_input"]
        assert advertised is (None if warning == "unverified" else vision)
        history = client.get(base + "/messages").json()["items"][0]
        assert history["attachments"][0]["media_type"] == "image/png"
        assert history["memory_trace"].get("image_input_warning") == warning
        assert data_url not in json.dumps(history)
        follow_up = client.post("/api/v1/chat", json={
            "thread_id": thread, "message": "Follow up in text.", "personalization_enabled": False,
        })
        assert follow_up.status_code == 200, follow_up.text
        assert not image_urls(requests[-1]["body"]["messages"])


def test_provider_validation_conflicts_and_empty_models(tmp_path):
    with TestClient(
        create_app(checkpoint_settings=CheckpointSettings(sqlite_path=tmp_path / "api.sqlite"))
    ) as client:
        base = "/api/v1/settings/providers"
        no_key = config()
        del no_key["api_key"]
        assert client.post(base, json=no_key).status_code == 422
        assert client.post(base, json={**config(), "id": "INVALID ID"}).status_code == 422
        assert (
            client.post(
                base, json={**config(), "base_url": "https://secret:password@example.com"}
            ).status_code
            == 422
        )
        assert client.post(base, json={**config(), "models": []}).status_code == 201
        assert client.get(base).json()["setup_required"]
        assert client.post(base, json=config()).status_code == 409
        assert client.put(base + "/missing", json=config()).status_code == 404
        assert client.delete(base + "/missing").status_code == 404


def test_desktop_token_and_no_environment_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("SLOTHY_DESKTOP", "1")
    monkeypatch.setenv("SLOTHY_API_TOKEN", "local-service-token")
    monkeypatch.setenv("LLM_API_KEY", "do-not-use-environment-key")
    monkeypatch.setenv("LLM_MODEL", "do-not-use-environment-model")
    app = create_app(checkpoint_settings=CheckpointSettings(sqlite_path=tmp_path / "api.sqlite"))
    with TestClient(app) as client:
        response = client.get("/api/v1/settings/providers")
        assert response.status_code == 401 and response.json()["code"] == "UNAUTHORIZED"
        assert set(response.json()) == {"code", "message", "request_id"}
        client.headers["X-Slothy-Token"] = "local-service-token"
        assert client.get("/api/v1/settings/providers").json()["setup_required"]
        assert client.get("/api/v1/threads").json()["items"] == []
        assert client.get("/api/v1/memories").json()["items"] == []
        assert client.get("/api/v1/models").json()["items"] == []


def test_anthropic_configuration_builds_native_protocol(tmp_path):
    store = ProviderStore(tmp_path / "providers.json")
    store.save(ProviderInput(**{**config("https://api.anthropic.com"), "protocol": "anthropic"}))
    _item, connection = next(iter(store.catalog().values()))
    model = connection.build_provider(None).get_chat_model()
    assert model.__class__.__name__ == "ChatAnthropic"
    assert model.model == "connected-model"
    assert model.anthropic_api_key.get_secret_value() == "private-config-key"
    payload = model._get_request_payload([
        HumanMessage(content=[{"type": "text", "text": "Describe this."},
                              image_block(b"test image bytes", "image/png")])
    ])
    assert payload["messages"][0]["content"][1]["source"] == {
        "type": "base64", "media_type": "image/png",
        "data": base64.b64encode(b"test image bytes").decode(),
    }
