"""Visual screenshot gallery for the overlay and Cockpit.

This is not a regression test. The pytest suite is in ``tests/``. This script
requires a running server and an installed Playwright browser; it applies
presets, takes screenshots, and restores the original config afterwards.
"""

from __future__ import annotations

import asyncio
import atexit
import json
import time
from pathlib import Path

import httpx
from playwright.async_api import async_playwright

BASE_URL = "http://127.0.0.1:8080"
OUTPUT_DIR = Path("test_results")
SCREENSHOTS_DIR = OUTPUT_DIR / "screenshots"

SAMPLE_CHORUS = {
    "type": "music",
    "lines": [
        "Припев:",
        "ДА, ЛЮБИТ ОН! ДА, ЛЮБИТ ОН!",
        "Я ЗНАЮ, ЛЮБИТ ОН!",
        "ОН ЛЮБИТ МАЛЕНЬКИХ ДЕТЕЙ:",
        "ОН ЛЮБИТ И МЕНЯ. Х2",
    ],
}
SAMPLE_DOTS_AND_REPEAT = {
    "type": "music",
    "lines": ["Куплет 2", "В тишине склоняюсь пред Тобой...", "Ты моя защита и скала...", "(х2)"],
}
SAMPLE_BIBLE = {
    "type": "bible",
    "header": "ИОАННА 3:16",
    "text": "Ибо так возлюбил Бог мир, что отдал Сына Своего Единородного, "
            "дабы всякий верующий в Него не погиб, но имел жизнь вечную.",
}


def _restore_sync(config: dict) -> None:
    """Restore the operator config even if the gallery crashes mid-run."""
    try:
        with httpx.Client(timeout=10.0) as client:
            client.post(f"{BASE_URL}/api/config", json=config)
            client.post(f"{BASE_URL}/api/test-slide", json={"type": "resume_live"})
    except Exception as exc:
        print(f"Не удалось восстановить конфиг: {exc}")


async def _post(client: httpx.AsyncClient, path: str, **kwargs) -> httpx.Response:
    response = await client.post(f"{BASE_URL}{path}", **kwargs)
    response.raise_for_status()
    return response


async def _take_and_screenshot(client: httpx.AsyncClient, page, name: str) -> str:
    await _post(client, "/api/test-slide", json={"type": "take"})
    await asyncio.sleep(0.45)
    await page.screenshot(path=str(SCREENSHOTS_DIR / name))
    await _post(client, "/api/test-slide", json={"type": "resume_live"})
    return name


async def main() -> None:
    OUTPUT_DIR.mkdir(exist_ok=True)
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)

    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            health = await client.get(f"{BASE_URL}/api/health")
            health.raise_for_status()
        except Exception as exc:
            print(f"Сервер недоступен: {exc}")
            print("Сначала запустите: uv run python app.py")
            return

        original = (await client.get(f"{BASE_URL}/api/state")).json()
        original_config = original["config"]
        atexit.register(_restore_sync, original_config)
        presets = (await client.get(f"{BASE_URL}/api/presets")).json()
        report = {"timestamp": time.strftime("%Y-%m-%d %H:%M:%S"), "tests": []}
        step = 1

        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            overlay = await browser.new_page(viewport={"width": 1920, "height": 1080})
            cockpit = await browser.new_page(viewport={"width": 1440, "height": 1000})
            await overlay.goto(f"{BASE_URL}/", wait_until="domcontentloaded")
            await overlay.evaluate(
                "() => { document.documentElement.style.background = "
                "'linear-gradient(135deg, #2b3a4a 0%, #17202a 100%)'; }"
            )
            await cockpit.goto(f"{BASE_URL}/cockpit", wait_until="domcontentloaded")
            await asyncio.sleep(1.0)

            for preset in presets:
                await _post(client, f"/api/presets/{preset['id']}/apply")
                await _post(client, "/api/test-slide", json=SAMPLE_CHORUS)
                name = f"{step:02d}_preset_{preset['id']}.png"
                await _take_and_screenshot(client, overlay, name)
                report["tests"].append(
                    {
                        "step": step,
                        "category": "Пресеты оформления",
                        "name": preset["name"],
                        "screenshot": name,
                        "desc": preset.get("desc", ""),
                    }
                )
                step += 1

            await _post(client, "/api/presets/wol_wide_2/apply")
            for mode, label in [
                ("top_line", "Отдельная строка сверху"),
                ("inline", "В тексте"),
                ("badge", "Бейдж"),
                ("hide", "Скрыть"),
            ]:
                config = (await client.get(f"{BASE_URL}/api/state")).json()["config"]
                config["header_mode"] = mode
                await _post(client, "/api/config", json=config)
                await _post(client, "/api/test-slide", json=SAMPLE_CHORUS)
                name = f"{step:02d}_header_{mode}.png"
                await _take_and_screenshot(client, overlay, name)
                report["tests"].append(
                    {
                        "step": step,
                        "category": "Режимы заголовка",
                        "name": label,
                        "screenshot": name,
                        "desc": f"header_mode = {mode}",
                    }
                )
                step += 1

            for mode, label in [
                ("text", "Повтор как текст (x2)"),
                ("hide", "Повтор скрыт"),
                ("badge", "Повтор как бейдж ×2"),
            ]:
                config = (await client.get(f"{BASE_URL}/api/state")).json()["config"]
                config["repeat_mode"] = mode
                config["dots_mode"] = "hide"
                config["header_mode"] = "top_line"
                await _post(client, "/api/config", json=config)
                await _post(client, "/api/test-slide", json=SAMPLE_DOTS_AND_REPEAT)
                name = f"{step:02d}_repeat_{mode}.png"
                await _take_and_screenshot(client, overlay, name)
                report["tests"].append(
                    {
                        "step": step,
                        "category": "Повторы и знаки",
                        "name": label,
                        "screenshot": name,
                        "desc": f"repeat_mode = {mode}",
                    }
                )
                step += 1

            await _post(client, "/api/presets/wol_wide_2/apply")
            for opacity in [0, 40, 75, 100]:
                config = (await client.get(f"{BASE_URL}/api/state")).json()["config"]
                config["music"]["bg_opacity"] = opacity
                await _post(client, "/api/config", json=config)
                await _post(client, "/api/test-slide", json=SAMPLE_CHORUS)
                name = f"{step:02d}_opacity_{opacity}pct.png"
                await _take_and_screenshot(client, overlay, name)
                report["tests"].append(
                    {
                        "step": step,
                        "category": "Прозрачность плашки",
                        "name": f"Фон {opacity}%",
                        "screenshot": name,
                        "desc": f"bg_opacity = {opacity}%",
                    }
                )
                step += 1

            await _post(client, "/api/test-slide", json=SAMPLE_BIBLE)
            name = f"{step:02d}_bible_slide.png"
            await _take_and_screenshot(client, overlay, name)
            report["tests"].append(
                {
                    "step": step,
                    "category": "Библия",
                    "name": "Библейский стих",
                    "screenshot": name,
                    "desc": "Рендеринг цитаты",
                }
            )
            step += 1

            name = f"{step:02d}_cockpit_ui.png"
            await cockpit.screenshot(path=str(SCREENSHOTS_DIR / name))
            report["tests"].append(
                {
                    "step": step,
                    "category": "Интерфейс",
                    "name": "Cockpit UI",
                    "screenshot": name,
                    "desc": "Панель оператора",
                }
            )

            await browser.close()

        # Restore the operator's configuration and live source.
        await _post(client, "/api/config", json=original_config)
        await _post(client, "/api/test-slide", json={"type": "resume_live"})

    (OUTPUT_DIR / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# Визуальная галерея стилей",
        "",
        f"**Дата:** {report['timestamp']}",
        "",
        "Это галерея скриншотов, а не регрессионный тест. Тесты — `uv run pytest`.",
        "",
        "| № | Категория | Вариант | Скриншот | Описание |",
        "|---|---|---|---|---|",
    ]
    for item in report["tests"]:
        lines.append(
            f"| {item['step']} | {item['category']} | **{item['name']}** | "
            f"`screenshots/{item['screenshot']}` | {item['desc']} |"
        )
    (OUTPUT_DIR / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Готово: {SCREENSHOTS_DIR.resolve()}")
    print(f"Отчёт: {(OUTPUT_DIR / 'REPORT.md').resolve()}")


if __name__ == "__main__":
    asyncio.run(main())
