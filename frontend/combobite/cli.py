"""Entry point for the `combobite` command.

Working so far:
  combobite --version
  combobite --check-data [--data <folder>]   (task 6.4, runs the C++ engine's checks)
  combobite --test-optimizer [--case <id>]   (task 8.2, runs the hand-calculated optimizer cases)
  combobite --refresh-prices --near <ZIP or address>   (pulls one store's prices per chain)
The real command loop and chain selection come in tasks 1.2 and 1.3.
"""

import argparse
import sys
from pathlib import Path

from combobite import __version__
from combobite.engine import (
    DEFAULT_DATA_FOLDER,
    EngineNotFound,
    StartupProblem,
    run_check_data,
    run_test_optimizer,
    start_up,
)
from combobite.prices import run_refresh


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="combobite",
        description="Find the cheapest fast food order for what you want to eat.",
    )
    parser.add_argument("--version", action="version", version=f"combobite {__version__}")
    parser.add_argument(
        "--check-data",
        action="store_true",
        help="check every chain data file and list errors and warnings by chain and entry",
    )
    parser.add_argument(
        "--data",
        type=Path,
        default=DEFAULT_DATA_FOLDER,
        metavar="FOLDER",
        help=f"folder holding the chain data files (default: {DEFAULT_DATA_FOLDER})",
    )
    tests = parser.add_argument_group("developer tests (see tests/README.md)")
    tests.add_argument(
        "--test-optimizer",
        action="store_true",
        help="run the hand-calculated optimizer cases in tests/optimizer_cases.json through the engine",
    )
    tests.add_argument("--case", metavar="ID", help="with --test-optimizer, run only this case")
    refresh = parser.add_argument_group("refreshing prices (see docs/price-refresh.md)")
    refresh.add_argument(
        "--refresh-prices",
        action="store_true",
        help="pull current prices from one store per chain and save them after they pass the data check",
    )
    refresh.add_argument("--near", metavar="PLACE", help="ZIP code, city or street address to find the nearest store")
    refresh.add_argument("--chain", action="append", metavar="ID", help="only refresh this chain (can be repeated)")
    refresh.add_argument("--dry-run", action="store_true", help="show what would change without saving")
    refresh.add_argument("--allow-big-changes", action="store_true", help="apply prices that moved by more than 50%%")
    refresh.add_argument("--save-raw", type=Path, metavar="FOLDER", help="also save each store's menu as it was received")
    refresh.add_argument("--from-raw", type=Path, metavar="FOLDER", help="use menus saved by --save-raw instead of the internet")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.case and not args.test_optimizer:
        parser.error("--case only works with --test-optimizer")
    if args.test_optimizer:
        return run_test_optimizer(args.case)
    if args.check_data:
        return run_check_data(args.data)
    if args.refresh_prices:
        return run_refresh(
            near=args.near,
            data_folder=args.data,
            chains=args.chain,
            dry_run=args.dry_run,
            allow_big=args.allow_big_changes,
            save_raw=args.save_raw,
            from_raw=args.from_raw,
        )
    return start(args.data)


def _names(names: list[str]) -> str:
    """"A", "A and B", "A, B and C"."""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def start(data_folder) -> int:
    """What `combobite` does when it starts (task 7.1, use case 7): load and check
    every chain through the engine, list them, and say which were skipped.
    Exits with 2 when there's nothing to start with."""
    try:
        report = start_up(data_folder)
    except (EngineNotFound, StartupProblem) as problem:
        print(problem, file=sys.stderr)
        return 2
    print(f"ComboBite {__version__}")
    print(f"Loaded {len(report.chains)} chain{'s' if len(report.chains) != 1 else ''}: "
          f"{_names([c.name for c in report.chains])}.")
    for notice in report.notices:
        print(notice)
    print("The ordering prompt isn't built yet (task 1.2).")
    return 0
