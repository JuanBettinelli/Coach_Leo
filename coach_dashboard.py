#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path

from coach_analytics.engine import write_cache
from coach_analytics.server import serve


ROOT = Path(__file__).resolve().parent


def main() -> int:
    parser = argparse.ArgumentParser(description="Coach Leo offline training analytics")
    sub = parser.add_subparsers(dest="command")
    dashboard = sub.add_parser("dashboard", help="Open the local interactive dashboard")
    dashboard.add_argument("--port", type=int, default=8765)
    dashboard.add_argument("--no-browser", action="store_true")
    sub.add_parser("rebuild", help="Rebuild the private analytics cache")
    args = parser.parse_args()
    command = args.command or "dashboard"
    if command == "rebuild":
        print(f"Analytics cache written: {write_cache(ROOT)}")
    else:
        serve(ROOT, port=args.port, open_browser=not args.no_browser)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
