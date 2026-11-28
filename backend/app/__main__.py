"""Local entry points: `python -m app serve` or `python -m app sweep`."""

from __future__ import annotations

import sys


def main(argv: list[str]) -> int:
    from .config import Settings

    command = argv[1] if len(argv) > 1 else "serve"
    settings = Settings.from_env()
    settings.validate()
    if command == "serve":
        import uvicorn

        uvicorn.run("app.main:create_app", factory=True, host="127.0.0.1", port=8000, log_level="info")
        return 0
    if command == "sweep":
        import json

        from .retention import sweep

        print(json.dumps(sweep(settings)))
        return 0
    print(f"unknown command: {command}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
