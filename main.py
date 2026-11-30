from __future__ import annotations

import argparse
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import cli
import database


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="CyberIntern-Agent",
        description="Human-in-the-Loop Cybersecurity Internship Agent for Egypt (Cairo & Assiut).",
    )
    parser.add_argument(
        "--collect",
        action="store_true",
        help="Open the collection workflow directly.",
    )
    parser.add_argument(
        "--draft",
        action="store_true",
        help="Run email drafting for pending HR-email targets directly.",
    )
    parser.add_argument(
        "--review",
        action="store_true",
        help="Enter the Human-in-the-Loop review queue directly.",
    )
    return parser.parse_args()


def main() -> int:
    database.init_db()
    args = parse_args()

    try:
        if args.collect:
            cli.run_collect_flow()
        elif args.draft:
            cli.run_draft_flow()
        elif args.review:
            cli.run_review_loop()
        else:
            cli.run_cli()
    except KeyboardInterrupt:
        cli.console.print("\n[yellow]Interrupted by user. Exiting safely.[/yellow]")
        return 130

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
