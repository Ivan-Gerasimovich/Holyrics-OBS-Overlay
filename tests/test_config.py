from __future__ import annotations

import json
from pathlib import Path

import pytest

from config import (
    DEFAULT_CONFIG,
    ConfigError,
    apply_preset_to_config,
    delete_preset,
    list_presets,
    load_config,
    merge_config,
    merge_into,
    read_preset,
    save_config,
    save_preset,
    validate_config,
)


def test_merge_config_keeps_defaults() -> None:
    config = merge_config({"music": {"font_size": 48}})
    assert config["music"]["font_size"] == 48
    assert config["music"]["font_family"] == DEFAULT_CONFIG["music"]["font_family"]
    assert config["bible"]["font_size"] == DEFAULT_CONFIG["bible"]["font_size"]


def test_merge_into_preserves_current_values() -> None:
    current = merge_config({"music": {"font_size": 48}, "bible": {"font_size": 40}})
    changed = merge_into(current, {"music": {"font_size": 52}})
    assert changed["music"]["font_size"] == 52
    assert changed["bible"]["font_size"] == 40


def test_invalid_values_are_rejected() -> None:
    with pytest.raises(ConfigError):
        validate_config({"music": {"bg_opacity": 500}})
    with pytest.raises(ConfigError):
        validate_config({"music": {"font_family": "Comic Sans"}})
    with pytest.raises(ConfigError):
        validate_config({"music": {"text_color": "red"}})
    with pytest.raises(ConfigError):
        validate_config({"merge_mode": "nope"})


def test_apply_music_preset_does_not_reset_bible_or_parser() -> None:
    current = merge_config(
        {
            "header_mode": "badge",
            "bible": {"font_size": 44},
            "music": {"font_size": 40},
        }
    )
    preset = {
        "config": {
            "header_mode": "top_line",
            "music": {"font_size": 52},
        }
    }
    applied = apply_preset_to_config(current, preset)
    assert applied["header_mode"] == "top_line"
    assert applied["music"]["font_size"] == 52
    assert applied["bible"]["font_size"] == 44
    assert applied["repeat_mode"] == current["repeat_mode"]


def test_save_config_is_atomic_and_readable(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    save_config(DEFAULT_CONFIG, path)
    assert path.exists()
    loaded = load_config(path)
    assert loaded["music"]["font_size"] == DEFAULT_CONFIG["music"]["font_size"]


def test_broken_config_falls_back_to_defaults(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text("{broken", encoding="utf-8")
    loaded = load_config(path)
    assert loaded["music"]["font_size"] == DEFAULT_CONFIG["music"]["font_size"]


def test_preset_crud_and_traversal_guard(tmp_path: Path) -> None:
    presets_dir = tmp_path / "presets"
    presets_dir.mkdir()

    saved = save_preset(presets_dir, "Мой стиль", "Тест", "Мои пресеты", DEFAULT_CONFIG)
    preset_id = saved["id"]
    assert (presets_dir / f"{preset_id}.json").exists()
    assert read_preset(presets_dir, preset_id)["name"] == "Мой стиль"

    items = list_presets(presets_dir)
    assert any(item["id"] == preset_id and item["is_custom"] for item in items)

    with pytest.raises(ConfigError):
        read_preset(presets_dir, "../config")

    delete_preset(presets_dir, preset_id)
    assert not (presets_dir / f"{preset_id}.json").exists()


def test_builtin_preset_cannot_be_deleted(tmp_path: Path) -> None:
    presets_dir = tmp_path / "presets"
    presets_dir.mkdir()
    (presets_dir / "builtin.json").write_text(
        json.dumps({"name": "Builtin", "config": {}, "is_custom": False}),
        encoding="utf-8",
    )
    with pytest.raises(PermissionError):
        delete_preset(presets_dir, "builtin")


def test_rgba_validation_bounds_and_one_point_zero() -> None:
    cfg = validate_config({"music": {"shadow_color": "rgba(0, 0, 0, 1.0)"}})
    assert cfg["music"]["shadow_color"] == "rgba(0, 0, 0, 1.0)"
    with pytest.raises(ConfigError):
        validate_config({"music": {"shadow_color": "rgb(999, 0, 0)"}})


def test_whitespace_category_falls_back_to_default(tmp_path: Path) -> None:
    presets_dir = tmp_path / "presets"
    presets_dir.mkdir()
    saved = save_preset(presets_dir, "Тест", "", "   ", DEFAULT_CONFIG)
    assert saved["category"] == "Мои пресеты"


def test_presets_data_matches_disk_presets() -> None:
    from config import PRESETS_DIR
    from presets_data import DEFAULT_PRESETS

    for preset_id, expected in DEFAULT_PRESETS.items():
        on_disk = read_preset(PRESETS_DIR, preset_id)
        assert on_disk["name"] == expected["name"]
        assert on_disk["category"] == expected["category"]
        # Validate every preset merges cleanly without raising ConfigError.
        apply_preset_to_config(DEFAULT_CONFIG, on_disk)
        assert on_disk["config"] == expected["config"]


def test_builtin_presets_use_dark_translucent_backing_and_white_text() -> None:
    from presets_data import DEFAULT_PRESETS

    for preset_id, preset in DEFAULT_PRESETS.items():
        cfg = preset["config"]
        for section in ("music", "bible"):
            if section not in cfg:
                continue
            style = cfg[section]
            assert style["text_color"].upper() == "#FFFFFF", f"{preset_id}.{section} text must be white"
            assert 50 <= style["bg_opacity"] <= 85, f"{preset_id}.{section} needs translucent backing"
            hex_bg = style["bg_color"].lstrip("#")
            r, g, b = (int(hex_bg[i : i + 2], 16) for i in (0, 2, 4))
            assert max(r, g, b) <= 20, f"{preset_id}.{section} backing must be dark neutral, got {style['bg_color']}"


def test_auto_fit_and_bible_version_mode_validation() -> None:
    cfg = validate_config(
        {
            "bible_version_mode": "keep",
            "bible_verse_mode": "newline",
            "music": {"auto_fit": False},
            "bible": {"auto_fit": True, "verse_num_scale": 68},
        }
    )
    assert cfg["bible_version_mode"] == "keep"
    assert cfg["bible_verse_mode"] == "newline"
    assert cfg["music"]["auto_fit"] is False
    assert cfg["bible"]["auto_fit"] is True
    assert cfg["bible"]["verse_num_scale"] == 68
    with pytest.raises(ConfigError):
        validate_config({"bible_version_mode": "strip_all"})
    with pytest.raises(ConfigError):
        validate_config({"bible_verse_mode": "invalid"})
    with pytest.raises(ConfigError):
        validate_config({"bible": {"verse_num_scale": 15}})
    with pytest.raises(ConfigError):
        validate_config({"bible": {"verse_num_scale": 150}})
    with pytest.raises(ConfigError):
        validate_config({"music": {"auto_fit": "yes"}})


def test_scoped_preset_save_music_and_bible_independent(tmp_path: Path) -> None:
    presets_dir = tmp_path / "presets"
    presets_dir.mkdir()

    music_preset = save_preset(
        presets_dir, "Песни", "", "Мои", DEFAULT_CONFIG, scope="music"
    )
    assert "music" in music_preset["config"]
    assert "bible" not in music_preset["config"]

    bible_preset = save_preset(
        presets_dir, "Библия", "", "", DEFAULT_CONFIG, scope="bible"
    )
    assert "bible" in bible_preset["config"]
    assert "music" not in bible_preset["config"]
    assert bible_preset["category"] == "Библия"

    items = {item["id"]: item for item in list_presets(presets_dir)}
    assert items[music_preset["id"]]["scope"] == "music"
    assert items[bible_preset["id"]]["scope"] == "bible"

    with pytest.raises(ConfigError):
        save_preset(presets_dir, "Bad", "", "Cat", DEFAULT_CONFIG, scope="unknown")


def test_transition_mode_and_duration_validation() -> None:
    for mode in ("fade", "slide_up", "slide_side", "scale", "wipe", "blur", "none"):
        cfg = validate_config({"transition_mode": mode, "transition_ms": 360})
        assert cfg["transition_mode"] == mode
        assert cfg["transition_ms"] == 360

    with pytest.raises(ConfigError):
        validate_config({"transition_mode": "bounce_crazy"})
    with pytest.raises(ConfigError):
        validate_config({"transition_ms": 5000})
    with pytest.raises(ConfigError):
        validate_config({"transition_ms": -10})
