"""Standalone backend server entrypoint for TTDBOT-AI.

Binds strictly to 127.0.0.1 and prints the pairing token once on startup so the
desktop launcher or web companion can authenticate explicitly.
"""

from __future__ import annotations

import argparse
import socket
import sys
from pathlib import Path

import uvicorn

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from backend.api import create_app
    from backend.config import APP_NAME, DEFAULT_HOST, DEFAULT_PORT, get_paths
else:
    from .api import create_app
    from .config import APP_NAME, DEFAULT_HOST, DEFAULT_PORT, get_paths


def find_free_port(host: str, preferred: int, max_tries: int = 15) -> int:
    for offset in range(max_tries):
        port = preferred + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    raise RuntimeError(f"No free localhost port found starting at {preferred}.")


def main() -> int:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} local API server")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Local port (default {DEFAULT_PORT})")
    parser.add_argument("--strict-port", action="store_true", help="Fail instead of picking the next free port")
    args = parser.parse_args()

    # Enforce loopback-only binding.
    host = DEFAULT_HOST
    if args.strict_port:
        port = args.port
    else:
        port = find_free_port(host, args.port)

    paths = get_paths()
    app = create_app(paths=paths)
    token = app.state.ctx.pairing_token

    print(f"=== {APP_NAME} Local Service ===")
    print(f"URL:           http://{host}:{port}/")
    print(f"Data dir:      {paths.data_dir}")
    print(f"Pairing token: {token}")
    print(f"Desktop link:  http://{host}:{port}/#pair={token}")
    print("Bound strictly to localhost (127.0.0.1). Press Ctrl+C to stop.")
    sys.stdout.flush()

    uvicorn.run(app, host=host, port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
