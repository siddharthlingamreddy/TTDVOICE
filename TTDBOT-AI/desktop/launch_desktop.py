"""Windows desktop companion launcher for TTDBOT-AI.

Starts the secure localhost FastAPI service on 127.0.0.1 and opens a dedicated,
resizable desktop app window (via Edge/Chrome --app mode) with an isolated window
profile and Win32 always-on-top support.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import uvicorn

from backend.api import create_app
from backend.config import APP_NAME, DEFAULT_HOST, DEFAULT_PORT, get_paths
from backend.run_server import find_free_port
from desktop.window_control import set_window_topmost


def find_app_browser() -> str | None:
    """Locate Microsoft Edge or Google Chrome for native-style --app window mode."""
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    for name in ("msedge", "chrome", "google-chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def wait_for_server(url: str, timeout_sec: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.15)
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} Desktop Companion Launcher")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--compact", action="store_true", help="Open in compact side-by-side size (440x760)")
    parser.add_argument("--web-only", action="store_true", help="Run server and open in default browser tab")
    parser.add_argument("--no-window", action="store_true", help="Run backend only without opening a window")
    args = parser.parse_args()

    paths = get_paths()
    port = find_free_port(DEFAULT_HOST, args.port)
    base_url = f"http://{DEFAULT_HOST}:{port}"

    app = create_app(paths=paths)
    token = app.state.ctx.pairing_token
    app.state.ctx.topmost_callback = lambda enabled: set_window_topmost("TTDBOT-AI", enabled)

    if args.compact:
        app.state.ctx.db.save_settings({"compact_mode": True})

    config = uvicorn.Config(app, host=DEFAULT_HOST, port=port, log_level="warning")
    server = uvicorn.Server(config)

    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()

    if not wait_for_server(base_url, timeout_sec=10.0):
        print("ERROR: TTDBOT-AI backend failed to start within 10 seconds.", file=sys.stderr)
        return 1

    launch_url = f"{base_url}/#pair={token}"

    print(f"=== {APP_NAME} Desktop Companion ===")
    print(f"Local URL:     {base_url}/")
    print(f"Data dir:      {paths.data_dir}")
    print(f"Pairing token: {token}")
    print("Note: Bound strictly to 127.0.0.1. Close this window or press Ctrl+C to stop.")
    sys.stdout.flush()

    proc = None
    if not args.no_window:
        browser = None if args.web_only else find_app_browser()
        if browser:
            width, height = (440, 760) if args.compact else (1180, 780)
            profile_dir = paths.data_dir / "window-profile"
            profile_dir.mkdir(parents=True, exist_ok=True)
            cmd = [
                browser,
                f"--app={launch_url}",
                f"--window-size={width},{height}",
                f"--user-data-dir={profile_dir}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-features=TranslateUI",
            ]
            try:
                proc = subprocess.Popen(cmd)
            except Exception as exc:
                print(f"Warning: could not open app window ({exc}); falling back to default browser.")
                webbrowser.open(launch_url)
        else:
            webbrowser.open(launch_url)

    try:
        while server_thread.is_alive():
            if proc is not None and proc.poll() is not None:
                # App window closed -> stop server cleanly
                break
            time.sleep(0.4)
    except KeyboardInterrupt:
        print("\nShutting down TTDBOT-AI...")
    finally:
        server.should_exit = True
        server_thread.join(timeout=4.0)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
