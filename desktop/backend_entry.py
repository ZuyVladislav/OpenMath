"""Frozen standalone entrypoint for the OpenMath desktop sidecar (`openmath-backend`)."""

from __future__ import annotations

import argparse
import uvicorn

from openmath.server import app


def main() -> None:
    parser = argparse.ArgumentParser(prog="openmath-backend")
    parser.add_argument("command", nargs="?", default="serve")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port, reload=False, log_level="warning")


if __name__ == "__main__":
    main()
