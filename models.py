from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class Source:
    """Raw source for the live or preview slot.

    ``kind`` is one of ``music``, ``bible`` or ``empty``. The engine keeps the
    source next to the derived view so parser/style settings can rebuild the
    current slide without waiting for Holyrics to change slides.
    """

    kind: str = "empty"
    lines: list[str] = field(default_factory=list)
    header: str = ""
    text: str = ""
    version: str = ""
    raw_html: str = ""
    updated_at: str = ""

    def __post_init__(self) -> None:
        if not self.updated_at:
            self.updated_at = utc_now_iso()


def empty_view() -> dict:
    return {
        "type": "empty",
        "badge": "",
        "top_header": "",
        "header": "",
        "lines": [],
        "bible_text": "",
    }
