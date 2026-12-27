from __future__ import annotations

import json
from pathlib import Path

from config import CONFIG_FILE, DEFAULT_CONFIG, PRESETS_DIR, save_config
from presets_data import DEFAULT_PRESETS

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"


def setup(verbose: bool = True) -> None:
    """Create missing project files without overwriting user data."""
    TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
    PRESETS_DIR.mkdir(parents=True, exist_ok=True)

    if not CONFIG_FILE.exists():
        save_config(DEFAULT_CONFIG, CONFIG_FILE)
        if verbose:
            print("Создан config.json")
    elif verbose:
        print("config.json уже существует — не изменяю")

    created = 0
    for preset_id, data in DEFAULT_PRESETS.items():
        path = PRESETS_DIR / f"{preset_id}.json"
        if path.exists():
            continue
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        created += 1
        if verbose:
            print(f"Создан пресет: presets/{path.name}")

    if verbose:
        if created:
            print(f"Готово: создано пресетов — {created}.")
        else:
            print("Все пресеты уже на месте — ничего не перезаписано.")
        print("Запуск: uv run python app.py")
        print("Cockpit: http://127.0.0.1:8080/cockpit")
        print("OBS:     http://127.0.0.1:8080/")


if __name__ == "__main__":
    setup()
