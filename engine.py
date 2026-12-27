from __future__ import annotations

import copy
import threading
from pathlib import Path
from typing import Any

from config import (
    CONFIG_FILE,
    PRESETS_DIR,
    apply_preset_to_config,
    delete_preset,
    list_presets,
    load_config,
    merge_into,
    read_preset,
    save_config,
    save_preset,
)
from models import Source, empty_view, utc_now_iso
from parser_engine import smart_format_lyrics


def build_view(source: Source, config: dict[str, Any]) -> dict[str, Any]:
    if source.kind == "music":
        parsed = smart_format_lyrics(
            source.lines,
            merge_mode=config.get("merge_mode", "smart_2"),
            header_mode=config.get("header_mode", "top_line"),
            repeat_mode=config.get("repeat_mode", "text"),
            dots_mode=config.get("dots_mode", "hide"),
        )
        return {
            "type": "music",
            "badge": parsed.get("badge") or "",
            "top_header": parsed.get("top_header") or "",
            "header": "",
            "lines": parsed.get("lines", []),
            "bible_text": "",
        }
    if source.kind == "bible":
        header = source.header
        if config.get("bible_version_mode", "hide") == "keep" and source.version:
            header = f"{header} ({source.version})".strip()
        return {
            "type": "bible",
            "badge": "",
            "top_header": "",
            "header": header,
            "lines": [],
            "bible_text": source.text,
        }
    return empty_view()


class Engine:
    """Single owner of config, live/preview sources, and derived views.

    The live and preview slots are deliberately separate. A test slide only
    changes ``preview``; the operator decides when to take it to air.
    """

    def __init__(
        self,
        config_file: Path | str = CONFIG_FILE,
        presets_dir: Path | str = PRESETS_DIR,
    ) -> None:
        self.config_file = Path(config_file)
        self.presets_dir = Path(presets_dir)
        self._lock = threading.RLock()

        self.config: dict[str, Any] = load_config(self.config_file)
        self.live_source = Source()
        self.preview_source = Source()
        self.holyrics_source = Source()
        self.live_view = empty_view()
        self.preview_view = empty_view()
        self.hold = False
        self.source_status: dict[str, Any] = {
            "state": "disabled",
            "last_seen": None,
            "last_error": None,
            "url": None,
        }

    # ------------------------------------------------------------------
    # Serialization
    # ------------------------------------------------------------------
    def payload(self) -> dict[str, Any]:
        with self._lock:
            live = copy.deepcopy(self.live_view)
            return {
                "live": live,
                "preview": copy.deepcopy(self.preview_view),
                "state": live,  # compatibility for older clients
                "config": copy.deepcopy(self.config),
                "hold": self.hold,
                "source_status": copy.deepcopy(self.source_status),
                "version": 2,
            }

    def health(self) -> dict[str, Any]:
        with self._lock:
            return {
                "status": "ok",
                "hold": self.hold,
                "source": copy.deepcopy(self.source_status),
                "live_type": self.live_view.get("type"),
                "preview_type": self.preview_view.get("type"),
            }

    # ------------------------------------------------------------------
    # Sources
    # ------------------------------------------------------------------
    def _rebuild_views(self) -> None:
        self.live_view = build_view(self.live_source, self.config)
        self.preview_view = build_view(self.preview_source, self.config)

    def set_holyrics_source(self, source: Source) -> bool:
        """Update the source observed in Holyrics.

        The live slot follows it only when the operator has not taken a test
        slide to air (``hold``). The latest Holyrics source is always stored so
        "Resume live" can return to it.
        """
        with self._lock:
            self.holyrics_source = copy.deepcopy(source)
            changed = False
            if not self.hold:
                self.live_source = copy.deepcopy(source)
                self.live_view = build_view(self.live_source, self.config)
                changed = True
            self.source_status["last_seen"] = utc_now_iso()
            self.source_status["last_error"] = None
            return changed

    def set_preview_source(self, source: Source) -> None:
        with self._lock:
            self.preview_source = copy.deepcopy(source)
            self.preview_view = build_view(self.preview_source, self.config)

    def take_preview_to_live(self) -> None:
        with self._lock:
            self.live_source = copy.deepcopy(self.preview_source)
            self.live_view = build_view(self.live_source, self.config)
            self.hold = True

    def resume_live(self) -> None:
        with self._lock:
            self.hold = False
            self.live_source = copy.deepcopy(self.holyrics_source)
            self.live_view = build_view(self.live_source, self.config)

    def clear_air(self) -> None:
        with self._lock:
            self.live_source = Source()
            self.live_view = empty_view()
            self.hold = True

    def hold_air(self) -> None:
        with self._lock:
            self.hold = True

    def release_hold(self) -> None:
        self.resume_live()

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------
    def update_config(self, partial: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self.config = merge_into(self.config, partial)
            save_config(self.config, self.config_file)
            self._rebuild_views()
            return copy.deepcopy(self.config)

    def apply_preset(self, preset_id: str) -> dict[str, Any]:
        with self._lock:
            data = read_preset(self.presets_dir, preset_id)
            self.config = apply_preset_to_config(self.config, data)
            save_config(self.config, self.config_file)
            self._rebuild_views()
            return copy.deepcopy(self.config)

    def save_preset(
        self, name: str, desc: str, category: str, scope: str = "both"
    ) -> dict[str, Any]:
        with self._lock:
            return save_preset(self.presets_dir, name, desc, category, self.config, scope=scope)

    def delete_preset(self, preset_id: str) -> None:
        with self._lock:
            delete_preset(self.presets_dir, preset_id)

    def presets(self) -> list[dict[str, Any]]:
        with self._lock:
            return list_presets(self.presets_dir)

    # ------------------------------------------------------------------
    # Health
    # ------------------------------------------------------------------
    def set_source_status(self, state: str, error: str | None = None, url: str | None = None) -> bool:
        with self._lock:
            previous = (self.source_status.get("state"), self.source_status.get("last_error"))
            self.source_status["state"] = state
            self.source_status["last_error"] = error
            if url is not None:
                self.source_status["url"] = url
            if state == "connected":
                self.source_status["last_seen"] = utc_now_iso()
            return previous != (state, error)
