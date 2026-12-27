from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from playwright.async_api import async_playwright

from engine import Engine
from source_parser import parse_source_html

logger = logging.getLogger("holyrics.worker")

READ_SOURCE_JS = """
() => {
    const visible = document.querySelector('#visible');
    if (!visible) return null;
    const music = visible.querySelector('.music_slide');
    if (music) return {kind: 'music', html: music.innerHTML};
    const bible = visible.querySelector('.bible_slide');
    if (bible) return {kind: 'bible', html: bible.innerHTML};
    return {kind: 'empty', html: ''};
}
"""


async def _read_source(page) -> tuple[str, str] | None:
    try:
        result = await page.evaluate(READ_SOURCE_JS)
    except Exception:
        return None
    if not isinstance(result, dict):
        return None
    return str(result.get("kind", "empty")), str(result.get("html", ""))


BLOCKED_RESOURCE_TYPES = {"image", "media", "font"}


async def _block_heavy_resources(route) -> None:
    if route.request.resource_type in BLOCKED_RESOURCE_TYPES:
        await route.abort()
    else:
        await route.continue_()


async def run_worker(
    engine: Engine,
    broadcast: Callable[[], Awaitable[None]],
    url: str = "http://localhost:8090/view/text",
    interval: float = 0.35,
    reconnect_delay: float = 3.0,
    heartbeat_interval: float = 5.0,
) -> None:
    """Watch Holyrics and keep the engine's live source in sync.

    The worker owns the Playwright lifecycle. If the page crashes, Holyrics
    restarts, or the DOM changes so the selectors stop matching, the loop
    reports the error, waits, and reconnects instead of dying silently.
    """
    interval = max(0.1, float(interval))
    while True:
        try:
            engine.set_source_status("connecting", url=url)
            await broadcast()

            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(headless=True)
                try:
                    page = await browser.new_page(viewport={"width": 1920, "height": 1080})
                    await page.route("**/*", _block_heavy_resources)
                    await page.goto(url, wait_until="domcontentloaded", timeout=15000)
                    await page.wait_for_selector("#visible", timeout=10000)
                    engine.set_source_status("connected", url=url)
                    logger.info("Holyrics connected: %s", url)
                    await broadcast()

                    last_key: tuple[str, str] | None = None
                    last_seen_update = time.monotonic()

                    while True:
                        result = await _read_source(page)
                        if result is None:
                            raise RuntimeError("Holyrics page is not readable")

                        kind, html = result
                        key = (kind, html)
                        now = time.monotonic()

                        if key != last_key:
                            source = parse_source_html(kind, html)
                            engine.set_holyrics_source(source)
                            last_key = key
                            last_seen_update = now
                            await broadcast()
                        elif now - last_seen_update >= heartbeat_interval:
                            # Refresh last_seen without duplicating the server's
                            # own WebSocket heartbeat broadcast.
                            engine.set_source_status("connected", url=url)
                            last_seen_update = now

                        await asyncio.sleep(interval)
                finally:
                    await browser.close()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Holyrics worker error: %s", exc)
            engine.set_source_status("error", str(exc), url=url)
            try:
                await broadcast()
            except Exception:
                logger.debug("broadcast after worker error failed", exc_info=True)
            await asyncio.sleep(reconnect_delay)
