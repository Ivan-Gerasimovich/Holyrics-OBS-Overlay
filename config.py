from __future__ import annotations

import copy
import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "config.json"
PRESETS_DIR = BASE_DIR / "presets"

CONFIG_VERSION = 2

MERGE_MODES = {"smart_2", "smart_4", "pair", "none"}
HEADER_MODES = {"top_line", "inline", "badge", "hide"}
REPEAT_MODES = {"text", "hide", "badge"}
DOTS_MODES = {"hide", "keep"}
BIBLE_VERSION_MODES = {"hide", "keep"}
BIBLE_VERSE_MODES = {"sup", "newline", "hide"}
TRANSITION_MODES = {"fade", "slide_up", "slide_side", "scale", "wipe", "blur", "none"}
HEIGHT_MODES = {"auto", "fixed"}
TEXT_TRANSFORMS = {"none", "uppercase", "lowercase", "capitalize"}
TEXT_ALIGNS = {"left", "center", "right"}
FONT_FAMILIES = {
    "Montserrat",
    "Inter",
    "Rubik",
    "Manrope",
    "Segoe UI",
    "system-ui",
    "Arial",
    "sans-serif",
}

HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
RGBA_COLOR_RE = re.compile(
    r"^rgba?\(\s*(?P<r>\d{1,3})\s*,\s*(?P<g>\d{1,3})\s*,\s*(?P<b>\d{1,3})"
    r"(?:\s*,\s*(?:0(?:\.\d+)?|1(?:\.0+)?|\.\d+))?\s*\)$"
)
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": CONFIG_VERSION,
    "merge_mode": "smart_2",
    "header_mode": "top_line",
    "repeat_mode": "text",
    "dots_mode": "hide",
    "bible_version_mode": "hide",
    "bible_verse_mode": "sup",
    "transition_mode": "slide_up",
    "transition_ms": 280,
    "music": {
        "font_family": "Montserrat",
        "font_size": 36,
        "font_weight": 800,
        "letter_spacing": 1.2,
        "line_height": 1.3,
        "text_transform": "uppercase",
        "text_color": "#FFFFFF",
        "text_align": "center",
        "stroke_width": 0,
        "stroke_color": "#000000",
        "shadow_blur": 8,
        "shadow_color": "#000000",
        "bg_color": "#000000",
        "bg_opacity": 80,
        "width_percent": 96,
        "max_width_px": 1920,
        "height_mode": "auto",
        "height_px": 160,
        "bottom_offset": 35,
        "border_radius": 10,
        "padding_x": 40,
        "padding_y": 18,
        "header_color": "#FFC72C",
        "header_size": 22,
        "badge_bg": "#FFB800",
        "badge_color": "#000000",
        "auto_fit": True,
    },
    "bible": {
        "font_family": "Montserrat",
        "font_size": 36,
        "font_weight": 700,
        "letter_spacing": 0.5,
        "line_height": 1.35,
        "text_transform": "none",
        "text_color": "#FFFFFF",
        "text_align": "center",
        "stroke_width": 0,
        "stroke_color": "#000000",
        "shadow_blur": 8,
        "shadow_color": "#000000",
        "bg_color": "#0a0d14",
        "bg_opacity": 85,
        "width_percent": 94,
        "max_width_px": 1800,
        "height_mode": "auto",
        "height_px": 200,
        "bottom_offset": 35,
        "border_radius": 10,
        "padding_x": 45,
        "padding_y": 22,
        "header_color": "#FFC72C",
        "header_size": 24,
        "verse_num_scale": 54,
        "auto_fit": True,
    },
}

NUMERIC_RANGES: dict[str, tuple[float, float]] = {
    "font_size": (12, 120),
    "font_weight": (100, 900),
    "letter_spacing": (0, 10),
    "line_height": (0.8, 3),
    "stroke_width": (0, 20),
    "shadow_blur": (0, 50),
    "bg_opacity": (0, 100),
    "width_percent": (10, 100),
    "max_width_px": (100, 3840),
    "height_px": (40, 1080),
    "bottom_offset": (0, 1080),
    "border_radius": (0, 100),
    "padding_x": (0, 200),
    "padding_y": (0, 200),
    "header_size": (8, 120),
    "verse_num_scale": (30, 100),
}

STRING_CHOICES: dict[str, set[str]] = {
    "text_transform": TEXT_TRANSFORMS,
    "text_align": TEXT_ALIGNS,
    "height_mode": HEIGHT_MODES,
}

COLOR_KEYS = {
    "text_color",
    "stroke_color",
    "bg_color",
    "header_color",
    "badge_bg",
    "badge_color",
}
RGBA_KEYS = {"shadow_color"}
BOOL_KEYS = {"auto_fit"}


class ConfigError(ValueError):
    pass


def _as_number(value: Any, key: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{key}: ожидается число")
    return float(value)


def validate_section(section: str, data: dict[str, Any]) -> dict[str, Any]:
    """Validate one style section and return a normalized copy."""
    if not isinstance(data, dict):
        raise ConfigError(f"{section}: ожидается объект")

    normalized = copy.deepcopy(DEFAULT_CONFIG[section])
    for key, value in data.items():
        if key not in normalized:
            continue

        if key in BOOL_KEYS:
            if not isinstance(value, bool):
                raise ConfigError(f"{section}.{key}: ожидается true или false")
            normalized[key] = value
        elif key in NUMERIC_RANGES:
            number = _as_number(value, f"{section}.{key}")
            low, high = NUMERIC_RANGES[key]
            if not low <= number <= high:
                raise ConfigError(f"{section}.{key}: допустимо {low:g}..{high:g}")
            normalized[key] = int(number) if key not in {"line_height", "letter_spacing"} else number
        elif key in STRING_CHOICES:
            if not isinstance(value, str):
                raise ConfigError(f"{section}.{key}: ожидается строка")
            # Reject unknown choices, but keep the key forgiving for old configs.
            if value not in STRING_CHOICES[key]:
                raise ConfigError(f"{section}.{key}: недопустимое значение {value!r}")
            normalized[key] = value
        elif key == "font_family":
            if not isinstance(value, str) or value not in FONT_FAMILIES:
                raise ConfigError(f"{section}.font_family: недопустимый шрифт")
            normalized[key] = value
        elif key in COLOR_KEYS:
            if not isinstance(value, str) or not HEX_COLOR_RE.match(value):
                raise ConfigError(f"{section}.{key}: ожидается цвет #RGB или #RRGGBB")
            normalized[key] = value
        elif key in RGBA_KEYS:
            if not isinstance(value, str):
                raise ConfigError(f"{section}.{key}: ожидается hex или rgba(...)")
            if not HEX_COLOR_RE.match(value):
                rgba_match = RGBA_COLOR_RE.match(value)
                if not rgba_match or any(
                    int(rgba_match.group(ch)) > 255 for ch in ("r", "g", "b")
                ):
                    raise ConfigError(f"{section}.{key}: ожидается hex или rgba(...)")
            normalized[key] = value

    return normalized


def validate_config(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ConfigError("config: ожидается объект")

    normalized = copy.deepcopy(DEFAULT_CONFIG)

    for key in (
        "merge_mode",
        "header_mode",
        "repeat_mode",
        "dots_mode",
        "bible_version_mode",
        "bible_verse_mode",
        "transition_mode",
    ):
        if key in data:
            value = data[key]
            choices = {
                "merge_mode": MERGE_MODES,
                "header_mode": HEADER_MODES,
                "repeat_mode": REPEAT_MODES,
                "dots_mode": DOTS_MODES,
                "bible_version_mode": BIBLE_VERSION_MODES,
                "bible_verse_mode": BIBLE_VERSE_MODES,
                "transition_mode": TRANSITION_MODES,
            }[key]
            if value not in choices:
                raise ConfigError(f"{key}: недопустимое значение {value!r}")
            normalized[key] = value

    if "transition_ms" in data:
        ms = _as_number(data["transition_ms"], "transition_ms")
        if not 0 <= ms <= 1200:
            raise ConfigError("transition_ms: допустимо 0..1200")
        normalized["transition_ms"] = int(ms)

    for section in ("music", "bible"):
        if section in data:
            normalized[section] = validate_section(section, data[section])

    normalized["schema_version"] = CONFIG_VERSION
    return normalized


def _deep_merge_into(target: dict[str, Any], override: dict[str, Any]) -> None:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            _deep_merge_into(target[key], value)
        else:
            target[key] = value


def merge_config(partial: dict[str, Any] | None) -> dict[str, Any]:
    """Merge a partial config into the defaults and validate it."""
    if partial is None:
        return copy.deepcopy(DEFAULT_CONFIG)
    if not isinstance(partial, dict):
        raise ConfigError("config: ожидается объект")
    merged = copy.deepcopy(DEFAULT_CONFIG)
    _deep_merge_into(merged, partial)
    return validate_config(merged)


def merge_into(base: dict[str, Any], partial: dict[str, Any] | None) -> dict[str, Any]:
    """Merge a partial config into an existing config and validate it."""
    if partial is None:
        return validate_config(base)
    if not isinstance(partial, dict):
        raise ConfigError("config: ожидается объект")
    merged = copy.deepcopy(base)
    _deep_merge_into(merged, partial)
    return validate_config(merged)


def load_config(path: Path | str = CONFIG_FILE) -> dict[str, Any]:
    path = Path(path)
    if not path.exists():
        return copy.deepcopy(DEFAULT_CONFIG)
    try:
        with open(path, "r", encoding="utf-8") as f:
            saved = json.load(f)
        return merge_config(saved)
    except Exception as exc:
        print(f"[config] Не удалось прочитать {path}: {exc}. Используются значения по умолчанию.")
        return copy.deepcopy(DEFAULT_CONFIG)


def save_config(config: dict[str, Any], path: Path | str = CONFIG_FILE) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = validate_config(config)

    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(normalized, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def apply_preset_to_config(current: dict[str, Any], preset_data: dict[str, Any]) -> dict[str, Any]:
    """Merge a preset into the current config without wiping unspecified sections.

    A music-only preset must not reset Bible settings or parser modes. This is
    why the preset is applied section by section instead of replacing the whole
    config with DEFAULT_CONFIG + preset.
    """
    partial = preset_data.get("config", {})
    if not isinstance(partial, dict):
        raise ConfigError("preset.config: ожидается объект")

    merged = copy.deepcopy(current)
    for key, value in partial.items():
        if key in ("music", "bible"):
            if not isinstance(value, dict):
                raise ConfigError(f"preset.config.{key}: ожидается объект")
            section = copy.deepcopy(merged[key])
            _deep_merge_into(section, value)
            merged[key] = section
        elif key in {
            "merge_mode",
            "header_mode",
            "repeat_mode",
            "dots_mode",
            "bible_version_mode",
            "bible_verse_mode",
            "transition_mode",
            "transition_ms",
        }:
            merged[key] = value
    return validate_config(merged)


def read_preset(presets_dir: Path | str, preset_id: str) -> dict[str, Any]:
    presets_dir = Path(presets_dir)
    if not SAFE_ID_RE.match(preset_id):
        raise ConfigError("Недопустимый идентификатор пресета")
    path = presets_dir / f"{preset_id}.json"
    if not path.exists():
        raise FileNotFoundError(preset_id)
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ConfigError("preset: ожидается объект")
    if "config" not in data or not isinstance(data["config"], dict):
        raise ConfigError("preset.config: ожидается объект")
    return data


def _detect_preset_scope(config_obj: dict[str, Any]) -> str:
    has_music = isinstance(config_obj.get("music"), dict)
    has_bible = isinstance(config_obj.get("bible"), dict)
    if has_music and has_bible:
        return "both"
    if has_bible:
        return "bible"
    return "music"


def list_presets(presets_dir: Path | str) -> list[dict[str, Any]]:
    presets_dir = Path(presets_dir)
    result: list[dict[str, Any]] = []
    if not presets_dir.exists():
        return result
    for path in sorted(presets_dir.glob("*.json")):
        try:
            data = read_preset(presets_dir, path.stem)
        except Exception as exc:
            print(f"[presets] Пропущен {path.name}: {exc}")
            continue
        cfg_obj = data.get("config", {})
        result.append(
            {
                "id": path.stem,
                "category": data.get("category", "Мои пресеты"),
                "name": data.get("name", path.stem),
                "desc": data.get("desc", ""),
                "scope": _detect_preset_scope(cfg_obj),
                "config": cfg_obj,
                "is_custom": bool(data.get("is_custom", False)),
            }
        )
    return result


_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "",
    "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def slugify(value: str) -> str:
    value = value.strip().lower()
    value = "".join(_TRANSLIT.get(ch, ch) for ch in value)
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value[:48]


def save_preset(
    presets_dir: Path | str,
    name: str,
    desc: str,
    category: str,
    config: dict[str, Any],
    scope: str = "both",
) -> dict[str, Any]:
    presets_dir = Path(presets_dir)
    name = name.strip()
    desc = desc.strip()
    if scope not in {"music", "bible", "both"}:
        raise ConfigError(f"scope: недопустимое значение {scope!r}")
    default_cat = "Библия" if scope == "bible" else "Мои пресеты"
    category = (category or "").strip() or default_cat
    if not name:
        raise ConfigError("Название пресета не может быть пустым")
    if len(name) > 80 or len(desc) > 240 or len(category) > 60:
        raise ConfigError("Слишком длинное название, описание или категория")

    validated = validate_config(config)
    if scope == "music":
        preset_config: dict[str, Any] = {
            "merge_mode": validated["merge_mode"],
            "header_mode": validated["header_mode"],
            "repeat_mode": validated["repeat_mode"],
            "dots_mode": validated["dots_mode"],
            "music": validated["music"],
        }
    elif scope == "bible":
        preset_config = {
            "bible_version_mode": validated["bible_version_mode"],
            "bible_verse_mode": validated["bible_verse_mode"],
            "bible": validated["bible"],
        }
    else:
        preset_config = validated

    presets_dir.mkdir(parents=True, exist_ok=True)
    base = slugify(name) or f"preset-{int(time.time())}"
    preset_id = base
    counter = 2
    while (presets_dir / f"{preset_id}.json").exists():
        preset_id = f"{base}-{counter}"
        counter += 1

    data = {
        "name": name,
        "desc": desc,
        "category": category,
        "is_custom": True,
        "config": preset_config,
    }
    save_json_atomic(presets_dir / f"{preset_id}.json", data)
    return {"id": preset_id, **data}


def delete_preset(presets_dir: Path | str, preset_id: str) -> None:
    presets_dir = Path(presets_dir)
    data = read_preset(presets_dir, preset_id)
    if not data.get("is_custom", False):
        raise PermissionError("Можно удалять только пользовательские пресеты")
    (presets_dir / f"{preset_id}.json").unlink()


def save_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
