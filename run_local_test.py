"""One-command isolated local test bench for a laptop without Holyrics.

Starts:
  1. ``mock_holyrics.py`` on http://127.0.0.1:8090
  2. ``app.py`` on http://127.0.0.1:8080 pointed at the mock server and using
     an isolated copy of config/presets inside ``.local-test/`` so the real
     production ``config.json`` and ``presets/`` are never modified.

Usage:
    uv run python run_local_test.py
    uv run python run_local_test.py --open
    uv run python run_local_test.py --reset
"""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import httpx

BASE_DIR = Path(__file__).resolve().parent
LOCAL_DIR = BASE_DIR / ".local-test"
LOCAL_CONFIG = LOCAL_DIR / "config.json"
LOCAL_PRESETS = LOCAL_DIR / "presets"


def prepare_isolated_state(reset: bool) -> None:
    if reset and LOCAL_DIR.exists():
        shutil.rmtree(LOCAL_DIR)
    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    if not LOCAL_CONFIG.exists():
        src_cfg = BASE_DIR / "config.json"
        if src_cfg.exists():
            shutil.copy2(src_cfg, LOCAL_CONFIG)
    if not LOCAL_PRESETS.exists():
        src_presets = BASE_DIR / "presets"
        if src_presets.exists():
            shutil.copytree(src_presets, LOCAL_PRESETS)
        else:
            LOCAL_PRESETS.mkdir(parents=True, exist_ok=True)


def wait_for(url: str, proc: subprocess.Popen[bytes], timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        code = proc.poll()
        if code is not None:
            raise RuntimeError(f"Процесс завершился до старта (код {code}): {url}")
        try:
            r = httpx.get(url, timeout=0.5)
            if r.status_code == 200:
                return
        except Exception:
            time.sleep(0.15)
    raise RuntimeError(f"Сервис не ответил вовремя: {url}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Локальный тестовый стенд Holyrics Studio")
    parser.add_argument("--open", action="store_true", help="Открыть вкладки в браузере")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Сбросить .local-test/ и заново скопировать config.json и presets/",
    )
    parser.add_argument("--app-port", type=int, default=int(os.environ.get("APP_PORT", "8080")))
    parser.add_argument(
        "--mock-port", type=int, default=int(os.environ.get("MOCK_HOLYRICS_PORT", "8090"))
    )
    args = parser.parse_args()

    prepare_isolated_state(reset=args.reset)

    mock_env = {
        **os.environ,
        "MOCK_HOLYRICS_HOST": "127.0.0.1",
        "MOCK_HOLYRICS_PORT": str(args.mock_port),
    }
    app_env = {
        **os.environ,
        "APP_HOST": "127.0.0.1",
        "APP_PORT": str(args.app_port),
        "HOLYRICS_URL": f"http://127.0.0.1:{args.mock_port}/view/text",
        "APP_CONFIG_FILE": str(LOCAL_CONFIG),
        "APP_PRESETS_DIR": str(LOCAL_PRESETS),
        "DISABLE_WORKER": "0",
    }

    procs: list[subprocess.Popen[bytes]] = []
    try:
        mock_proc = subprocess.Popen([sys.executable, str(BASE_DIR / "mock_holyrics.py")], env=mock_env)
        procs.append(mock_proc)
        wait_for(f"http://127.0.0.1:{args.mock_port}/api/current", mock_proc)

        app_proc = subprocess.Popen([sys.executable, str(BASE_DIR / "app.py")], env=app_env)
        procs.append(app_proc)
        wait_for(f"http://127.0.0.1:{args.app_port}/api/health", app_proc)

        mock_url = f"http://127.0.0.1:{args.mock_port}/"
        cockpit_url = f"http://127.0.0.1:{args.app_port}/cockpit"
        overlay_url = f"http://127.0.0.1:{args.app_port}/"

        print("")
        print("Локальный стенд запущен (продакшн config.json и presets/ НЕ трогаются):")
        print(f"  Mock Holyrics : {mock_url}")
        print(f"  Cockpit       : {cockpit_url}")
        print(f"  OBS Overlay   : {overlay_url}")
        print(f"  Песочница     : {LOCAL_DIR}")
        print("")
        print("Нажмите Ctrl+C для остановки обоих серверов.")

        if args.open:
            webbrowser.open(mock_url)
            webbrowser.open(cockpit_url)
            webbrowser.open(overlay_url)

        while True:
            for proc in procs:
                code = proc.poll()
                if code is not None:
                    print(f"Один из процессов завершился с кодом {code}, останавливаю стенд.")
                    return code
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nОстановка локального стенда...")
        return 0
    finally:
        for proc in reversed(procs):
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
        for proc in reversed(procs):
            try:
                proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
