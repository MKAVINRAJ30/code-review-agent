"""
run.py

Launches the Code Review Agent FastAPI service with Uvicorn.

Usage
-----
    python run.py                  # default: http://0.0.0.0:8000
    python run.py --port 9000
    python run.py --reload         # auto-reload on code changes (dev mode)
    python run.py --host 127.0.0.1 --port 8080

Then open http://localhost:8000/docs for the interactive Swagger UI.
"""

import argparse
import sys
import uvicorn


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Run the Code Review Agent API server",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--host",   default="0.0.0.0", help="Bind host (default: 0.0.0.0)")
    parser.add_argument("--port",   default=8000, type=int, help="Port (default: 8000)")
    parser.add_argument("--reload", action="store_true", help="Enable auto-reload (dev mode)")
    parser.add_argument("--workers", default=1, type=int, help="Number of worker processes")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    print(f"\n[*] Starting Code Review Agent API on http://{args.host}:{args.port}")
    print(f"    Swagger UI -> http://localhost:{args.port}/docs")
    print(f"    Health     -> http://localhost:{args.port}/health\n")
    uvicorn.run(
        "api:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        workers=args.workers if not args.reload else 1,
        log_level="info",
    )


if __name__ == "__main__":
    sys.exit(main())
