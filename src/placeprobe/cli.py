"""Command line entry point: `placeprobe serve` and `placeprobe analyze`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="placeprobe",
        description="Ask a vision model where a photo was likely taken.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="run the web UI and API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)

    analyze = sub.add_parser("analyze", help="analyse one image and print JSON")
    analyze.add_argument("image", type=Path)
    analyze.add_argument("--hint", default=None, help="optional context for the model")

    args = parser.parse_args(argv)

    if args.command == "serve":
        import uvicorn

        from .app import create_app

        uvicorn.run(create_app(), host=args.host, port=args.port)
        return 0

    from .analyzer import AnalysisError, analyze_image
    from .config import get_settings
    from .storage import InvalidImageError, sanitize_image

    settings = get_settings()
    try:
        clean, _, _ = sanitize_image(args.image.read_bytes(), settings.max_image_side)
        result = analyze_image(clean, settings, hint=args.hint)
    except (OSError, InvalidImageError, AnalysisError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result.model_dump(exclude={"web_matches"}), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
