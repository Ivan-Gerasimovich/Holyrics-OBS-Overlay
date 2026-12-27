from __future__ import annotations

import asyncio
import hashlib
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import uvicorn
from fastapi import (
    Body,
    FastAPI,
    HTTPException,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, JSONResponse

from config import CONFIG_FILE, PRESETS_DIR, ConfigError
from engine import Engine
from models import Source
from source_parser import extract_bible_meta

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"


class ConnectionManager:
    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._clients.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._clients.discard(websocket)

    @property
    def count(self) -> int:
        return len(self._clients)

    async def broadcast(self, payload: dict[str, Any]) -> None:
        if not self._clients:
            return
        message = json.dumps(payload, ensure_ascii=False)
        async with self._lock:
            clients = list(self._clients)
            if not clients:
                return
            results = await asyncio.gather(
                *(asyncio.wait_for(ws.send_text(message), timeout=1.0) for ws in clients),
                return_exceptions=True,
            )
            for websocket, result in zip(clients, results, strict=False):
                if isinstance(result, Exception):
                    self.disconnect(websocket)


def _origin_allowed(origin: str | None) -> bool:
    if not origin:
        return True
    parsed = urlparse(origin)
    if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password:
        return False
    try:
        # Accessing parsed.port rejects malformed netlocs like "127.0.0.1:8080.evil.com".
        _ = parsed.port
    except ValueError:
        return False
    return parsed.hostname in {"localhost", "127.0.0.1", "testserver"}


def _parse_poll_interval(raw: str | None, default: float = 0.35) -> float:
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return max(0.1, value)


def _overlay_version() -> str:
    path = TEMPLATES_DIR / "overlay.html"
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    except OSError:
        return "0"


def create_app(
    start_worker: bool = True,
    config_file: Path | str = CONFIG_FILE,
    presets_dir: Path | str = PRESETS_DIR,
) -> FastAPI:
    engine = Engine(config_file=config_file, presets_dir=presets_dir)
    manager = ConnectionManager()
    ui_version = _overlay_version()

    def build_payload() -> dict[str, Any]:
        return {**engine.payload(), "clients": manager.count, "ui_version": ui_version}

    async def broadcast_state() -> None:
        await manager.broadcast(build_payload())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task: asyncio.Task[None] | None = None
        if start_worker and os.environ.get("DISABLE_WORKER") != "1":
            from holyrics_worker import run_worker

            url = os.environ.get("HOLYRICS_URL", "http://localhost:8090/view/text")
            interval = _parse_poll_interval(os.environ.get("HOLYRICS_POLL_INTERVAL"))
            task = asyncio.create_task(
                run_worker(
                    engine,
                    broadcast_state,
                    url=url,
                    interval=interval,
                )
            )
        else:
            engine.set_source_status("disabled")

        async def heartbeat() -> None:
            # Single server-side heartbeat keeps the overlay watchdog alive
            # even when the Holyrics worker is disabled or no slide changes.
            while True:
                await asyncio.sleep(4.0)
                await broadcast_state()

        heartbeat_task = asyncio.create_task(heartbeat())

        yield

        heartbeat_task.cancel()
        await asyncio.gather(heartbeat_task, return_exceptions=True)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    app = FastAPI(title="Holyrics Studio", lifespan=lifespan)
    app.state.engine = engine
    app.state.manager = manager

    # ------------------------------------------------------------------
    # Pages
    # ------------------------------------------------------------------
    @app.get("/")
    async def overlay_page():
        return FileResponse(TEMPLATES_DIR / "overlay.html", headers={"Cache-Control": "no-store"})

    @app.get("/cockpit")
    async def cockpit_page():
        return FileResponse(TEMPLATES_DIR / "cockpit.html", headers={"Cache-Control": "no-store"})

    @app.get("/favicon.ico")
    async def favicon():
        return Response(status_code=204)

    # ------------------------------------------------------------------
    # State and health
    # ------------------------------------------------------------------
    @app.get("/api/state")
    async def get_state():
        return JSONResponse(build_payload())

    @app.get("/api/health")
    async def get_health():
        return JSONResponse({**engine.health(), "clients": manager.count})

    # ------------------------------------------------------------------
    # Config
    # ------------------------------------------------------------------
    @app.post("/api/config")
    async def update_config(config_data: dict = Body(...)):
        try:
            config = engine.update_config(config_data)
        except ConfigError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        await broadcast_state()
        return {"status": "ok", "config": config}

    # ------------------------------------------------------------------
    # Presets
    # ------------------------------------------------------------------
    @app.get("/api/presets")
    async def get_presets():
        return JSONResponse(engine.presets())

    @app.post("/api/presets")
    async def create_preset(data: dict = Body(...)):
        try:
            preset = engine.save_preset(
                name=str(data.get("name", "")),
                desc=str(data.get("desc", "")),
                category=str(data.get("category", "Мои пресеты")),
                scope=str(data.get("scope", "both")),
            )
        except ConfigError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"status": "ok", "preset": preset}

    @app.post("/api/presets/{preset_id}/apply")
    async def apply_preset(preset_id: str):
        try:
            engine.apply_preset(preset_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Пресет не найден") from exc
        except ConfigError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        payload = build_payload()
        await manager.broadcast(payload)
        return {"status": "ok", **payload}

    @app.delete("/api/presets/{preset_id}")
    async def remove_preset(preset_id: str):
        try:
            engine.delete_preset(preset_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Пресет не найден") from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ConfigError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"status": "ok"}

    # ------------------------------------------------------------------
    # Preview / live transport
    # ------------------------------------------------------------------
    @app.post("/api/test-slide")
    async def test_slide(data: dict = Body(...)):
        action = str(data.get("type", "music"))

        try:
            if action == "music":
                raw_lines = data.get(
                    "lines",
                    [
                        "Припев:",
                        "ДА, ЛЮБИТ ОН! ДА, ЛЮБИТ ОН!",
                        "Я ЗНАЮ, ЛЮБИТ ОН!",
                        "ОН ЛЮБИТ МАЛЕНЬКИХ ДЕТЕЙ:",
                        "ОН ЛЮБИТ И МЕНЯ. Х2",
                    ],
                )
                if not isinstance(raw_lines, list) or not all(isinstance(line, str) for line in raw_lines):
                    raise ConfigError("lines: ожидается массив строк")
                engine.set_preview_source(Source(kind="music", lines=raw_lines))
            elif action == "bible":
                header = data.get("header", "ИОАННА 3:16")
                text = data.get(
                    "text",
                    "Ибо так возлюбил Бог мир, что отдал Сына Своего Единородного, "
                    "дабы всякий верующий в Него не погиб, но имел жизнь вечную.",
                )
                if not isinstance(header, str) or not isinstance(text, str):
                    raise ConfigError("header/text: ожидаются строки")
                clean_header, clean_text, version = extract_bible_meta(header, text)
                engine.set_preview_source(
                    Source(kind="bible", header=clean_header, text=clean_text, version=version)
                )
            elif action == "empty":
                engine.set_preview_source(Source())
            elif action == "take":
                engine.take_preview_to_live()
            elif action == "resume_live":
                engine.resume_live()
            elif action == "clear":
                engine.clear_air()
            elif action == "hold":
                engine.hold_air()
            elif action == "release":
                engine.release_hold()
            else:
                raise ConfigError(f"Неизвестное действие: {action}")
        except ConfigError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        payload = build_payload()
        await manager.broadcast(payload)
        return {"status": "ok", **payload}

    # ------------------------------------------------------------------
    # WebSocket
    # ------------------------------------------------------------------
    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket):
        if not _origin_allowed(websocket.headers.get("origin")):
            await websocket.close(code=1008)
            return
        await manager.connect(websocket)
        await websocket.send_text(json.dumps(build_payload(), ensure_ascii=False))
        try:
            while True:
                # Commands go through REST. Reading keeps the socket alive and
                # lets the server notice disconnects; incoming messages are ignored.
                await websocket.receive_text()
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            manager.disconnect(websocket)

    return app


app = create_app(
    start_worker=True,
    config_file=os.environ.get("APP_CONFIG_FILE", CONFIG_FILE),
    presets_dir=os.environ.get("APP_PRESETS_DIR", PRESETS_DIR),
)


if __name__ == "__main__":
    uvicorn.run(
        app,
        host=os.environ.get("APP_HOST", "127.0.0.1"),
        port=int(os.environ.get("APP_PORT", "8080")),
        log_level="info",
    )
