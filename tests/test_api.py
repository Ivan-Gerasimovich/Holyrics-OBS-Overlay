from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import create_app


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    app = create_app(
        start_worker=False,
        config_file=tmp_path / "config.json",
        presets_dir=tmp_path / "presets",
    )
    with TestClient(app) as test_client:
        yield test_client


def test_initial_state(client: TestClient) -> None:
    response = client.get("/api/state")
    assert response.status_code == 200
    data = response.json()
    assert data["live"]["type"] == "empty"
    assert data["preview"]["type"] == "empty"
    assert data["hold"] is False
    assert data["source_status"]["state"] == "disabled"
    assert isinstance(data.get("ui_version"), str) and len(data["ui_version"]) >= 8


def test_preview_does_not_change_live(client: TestClient) -> None:
    response = client.post(
        "/api/test-slide",
        json={"type": "music", "lines": ["Припев:", "ДА, ЛЮБИТ ОН!", "Я ЗНАЮ, ЛЮБИТ ОН!"]},
    )
    assert response.status_code == 200

    data = client.get("/api/state").json()
    assert data["preview"]["type"] == "music"
    assert data["preview"]["top_header"] == "Припев"
    assert data["preview"]["badge"] == ""
    assert data["live"]["type"] == "empty"


def test_take_and_resume_live(client: TestClient) -> None:
    client.post(
        "/api/test-slide",
        json={"type": "music", "lines": ["Припев:", "ДА, ЛЮБИТ ОН!", "Я ЗНАЮ, ЛЮБИТ ОН!"]},
    )
    client.post("/api/test-slide", json={"type": "take"})
    taken = client.get("/api/state").json()
    assert taken["hold"] is True
    assert taken["live"]["top_header"] == "Припев"
    assert taken["live"] == taken["preview"]

    client.post("/api/test-slide", json={"type": "resume_live"})
    resumed = client.get("/api/state").json()
    assert resumed["hold"] is False
    assert resumed["live"]["type"] == "empty"


def test_clear_and_release(client: TestClient) -> None:
    client.post(
        "/api/test-slide",
        json={"type": "music", "lines": ["Припев:", "ДА, ЛЮБИТ ОН!", "Я ЗНАЮ, ЛЮБИТ ОН!"]},
    )
    client.post("/api/test-slide", json={"type": "take"})
    client.post("/api/test-slide", json={"type": "clear"})
    cleared = client.get("/api/state").json()
    assert cleared["hold"] is True
    assert cleared["live"]["type"] == "empty"

    client.post("/api/test-slide", json={"type": "release"})
    released = client.get("/api/state").json()
    assert released["hold"] is False


def test_config_change_rebuilds_preview(client: TestClient) -> None:
    client.post(
        "/api/test-slide",
        json={"type": "music", "lines": ["Припев:", "ДА, ЛЮБИТ ОН!", "Я ЗНАЮ, ЛЮБИТ ОН!"]},
    )
    before = client.get("/api/state").json()["preview"]
    assert before["top_header"] == "Припев"

    response = client.post("/api/config", json={"header_mode": "badge"})
    assert response.status_code == 200
    after = client.get("/api/state").json()["preview"]
    assert after["badge"] == "Припев"
    assert after["top_header"] == ""


def test_partial_config_does_not_remove_bible(client: TestClient) -> None:
    response = client.post("/api/config", json={"music": {"font_size": 44}})
    assert response.status_code == 200
    config = client.get("/api/state").json()["config"]
    assert config["music"]["font_size"] == 44
    assert "bible" in config
    assert config["bible"]["font_size"] > 0


def test_invalid_config_is_rejected(client: TestClient) -> None:
    response = client.post("/api/config", json={"music": {"bg_opacity": 500}})
    assert response.status_code == 422


def test_bible_preview(client: TestClient) -> None:
    response = client.post(
        "/api/test-slide",
        json={"type": "bible", "header": "Ин 3:16", "text": "Ибо так возлюбил Бог мир"},
    )
    assert response.status_code == 200
    preview = client.get("/api/state").json()["preview"]
    assert preview["type"] == "bible"
    assert preview["header"] == "Ин 3:16"
    assert preview["bible_text"] == "Ибо так возлюбил Бог мир"


def test_unknown_test_slide_action(client: TestClient) -> None:
    response = client.post("/api/test-slide", json={"type": "does-not-exist"})
    assert response.status_code == 422


def test_preset_crud(client: TestClient) -> None:
    created = client.post(
        "/api/presets",
        json={"name": "Мой стиль", "desc": "Тест", "category": "Мои пресеты"},
    )
    assert created.status_code == 200
    preset = created.json()["preset"]
    preset_id = preset["id"]

    listed = client.get("/api/presets").json()
    assert any(item["id"] == preset_id and item["is_custom"] for item in listed)

    applied = client.post(f"/api/presets/{preset_id}/apply")
    assert applied.status_code == 200

    deleted = client.delete(f"/api/presets/{preset_id}")
    assert deleted.status_code == 200
    assert not any(item["id"] == preset_id for item in client.get("/api/presets").json())


def test_health(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["source"]["state"] == "disabled"


def test_websocket_initial_payload(client: TestClient) -> None:
    with client.websocket_connect("/ws") as websocket:
        data = websocket.receive_json()
    assert "live" in data
    assert "preview" in data
    assert "config" in data
    assert data["clients"] >= 1


def test_origin_allowed_and_poll_interval() -> None:
    from app import _origin_allowed, _parse_poll_interval

    assert _origin_allowed(None) is True
    assert _origin_allowed("http://localhost:8080") is True
    assert _origin_allowed("http://127.0.0.1:8080") is True
    assert _origin_allowed("http://localhost") is True
    assert _origin_allowed("http://127.0.0.1:8080.evil.com") is False
    assert _origin_allowed("https://evil.example") is False

    assert _parse_poll_interval("0") == 0.1
    assert _parse_poll_interval("-5") == 0.1
    assert _parse_poll_interval("bad") == 0.35
    assert _parse_poll_interval("0.5") == 0.5


def test_apply_preset_returns_full_payload(client: TestClient) -> None:
    created = client.post(
        "/api/presets",
        json={"name": "Full", "desc": "Desc", "category": "Cat"},
    ).json()["preset"]
    applied = client.post(f"/api/presets/{created['id']}/apply")
    assert applied.status_code == 200
    body = applied.json()
    assert body["status"] == "ok"
    assert "live" in body
    assert "preview" in body
    assert "config" in body
    assert "clients" in body


def test_bible_version_mode_rebuilds_live_and_preview(client: TestClient) -> None:
    client.post(
        "/api/test-slide",
        json={
            "type": "bible",
            "header": "",
            "text": "Ибо младенец родился нам. Ис 9:6 (RST95)",
        },
    )
    preview = client.get("/api/state").json()["preview"]
    assert preview["header"] == "Ис 9:6"
    assert preview["bible_text"] == "Ибо младенец родился нам."

    client.post("/api/config", json={"bible_version_mode": "keep"})
    preview_keep = client.get("/api/state").json()["preview"]
    assert preview_keep["header"] == "Ис 9:6 (RST95)"
    assert preview_keep["bible_text"] == "Ибо младенец родился нам."

    client.post("/api/config", json={"bible_version_mode": "hide"})
    preview_hide = client.get("/api/state").json()["preview"]
    assert preview_hide["header"] == "Ис 9:6"
