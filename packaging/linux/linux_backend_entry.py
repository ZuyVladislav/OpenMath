"""Frozen standalone Linux entrypoint (`openmath-backend`) supporting both web server and CLI."""

from __future__ import annotations

import argparse
import sys

from openmath import __version__

_CLI_SUBCOMMANDS = frozenset({"eval", "inspect-mcdx", "export", "batch", "cad", "sbom"})


def _run_server(argv: list[str]) -> int:
    import uvicorn
    from openmath.server import app

    parser = argparse.ArgumentParser(prog="openmath-backend serve")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--log-level", default="warning")
    args = parser.parse_args(argv)
    uvicorn.run(app, host=args.host, port=args.port, reload=False, log_level=args.log_level)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    if "--internal-eval-worker" in args:
        from openmath.server_worker import run_worker_stdio_loop

        return int(run_worker_stdio_loop())

    if args and args[0] in ("-V", "--version"):
        print(f"OpenMath {__version__}")
        return 0

    if args and args[0] in _CLI_SUBCOMMANDS:
        from openmath.cli import main as cli_main

        return int(cli_main(args))

    if args and args[0] == "serve":
        return _run_server(args[1:])

    if args and args[0] in ("-h", "--help"):
        print(
            f"OpenMath {__version__} standalone Linux runtime\n"
            "Usage:\n"
            "  openmath-backend serve [--host 127.0.0.1] [--port 8000]\n"
            "  openmath-backend eval|export|inspect-mcdx|batch|cad [args...]\n"
            "  openmath-backend --version\n"
        )
        return 0

    return _run_server(args)


if __name__ == "__main__":
    raise SystemExit(main())
