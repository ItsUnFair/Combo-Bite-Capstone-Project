"""Finding and running the C++ engine program, combobite-engine.

This starts the engine when ComboBite starts (task 7.1: load and check every
chain), passes `combobite --check-data` and `combobite --test-optimizer`
through to it, lets the price refresh check a file before saving it, and
asks it for the best order for a checked target (solve, task 1.2).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_FOLDER = PROJECT_ROOT / "data" / "chains"
DEFAULT_CASES_FILE = PROJECT_ROOT / "tests" / "optimizer_cases.json"
ENGINE_ENV_VAR = "COMBOBITE_ENGINE"

_EXE = "combobite-engine.exe" if sys.platform == "win32" else "combobite-engine"
# Where CMake puts the program for each preset, including Visual Studio's
# Debug/Release subfolders.
_BUILD_FOLDERS = [
    Path("build", "default", "engine"),
    Path("build", "default", "engine", "Debug"),
    Path("build", "release", "engine"),
    Path("build", "release", "engine", "Release"),
]


class EngineNotFound(Exception):
    """The engine program isn't built, or COMBOBITE_ENGINE points nowhere."""


def engine_candidates(root: Path = PROJECT_ROOT) -> list[Path]:
    return [root / folder / _EXE for folder in _BUILD_FOLDERS]


def find_engine(root: Path = PROJECT_ROOT) -> Path:
    """Returns the engine program's path, or raises EngineNotFound saying where it looked."""
    override = os.environ.get(ENGINE_ENV_VAR)
    if override:
        path = Path(override)
        if path.is_file():
            return path
        raise EngineNotFound(f"{ENGINE_ENV_VAR} is set to {path}, but there's no file there.")

    candidates = engine_candidates(root)
    for path in candidates:
        if path.is_file():
            return path
    looked = "\n".join(f"  {path}" for path in candidates)
    raise EngineNotFound(
        "The ComboBite engine hasn't been built yet. Looked for it in:\n"
        f"{looked}\n"
        "Build it in Visual Studio (Build > Build All), or from the project folder with:\n"
        "  cmake --preset default\n"
        "  cmake --build --preset default"
    )


def run_check_data(data_folder: Path = DEFAULT_DATA_FOLDER, root: Path = PROJECT_ROOT) -> int:
    """Runs the engine's data checks, printing its report. Returns its exit code:
    0 = no errors, 1 = errors, 2 = nothing to check (or the engine is missing)."""
    try:
        engine = find_engine(root)
    except EngineNotFound as problem:
        print(problem, file=sys.stderr)
        return 2
    completed = subprocess.run([str(engine), "check-data", "--data", str(data_folder)], check=False)
    return completed.returncode


def check_data_quiet(data_folder: Path, root: Path = PROJECT_ROOT) -> tuple[int, str]:
    """Runs the engine's data checks on a folder and returns (exit code, report)
    without printing. Raises EngineNotFound if the engine isn't built."""
    completed = subprocess.run(
        [str(find_engine(root)), "check-data", "--data", str(data_folder)],
        check=False, capture_output=True, text=True,
    )
    return completed.returncode, completed.stdout


def run_test_optimizer(
    case: str | None = None, cases_file: Path = DEFAULT_CASES_FILE, root: Path = PROJECT_ROOT
) -> int:
    """Runs the hand-calculated optimizer cases in the engine (task 8.2, use
    case 8), printing its report. The engine runs from the project folder,
    since the case file's data folders are relative to it. Returns its exit
    code: 0 = no failures, 1 = a case failed, 2 = couldn't run (or the engine
    is missing)."""
    try:
        engine = find_engine(root)
    except EngineNotFound as problem:
        print(problem, file=sys.stderr)
        return 2
    cases_path = Path(cases_file).resolve()
    try:  # shown in the report, so keep it short when it's inside the project
        cases_path = cases_path.relative_to(Path(root).resolve())
    except ValueError:
        pass
    command = [str(engine), "test-optimizer", "--cases", str(cases_path)]
    if case:
        command += ["--case", case]
    completed = subprocess.run(command, cwd=root, check=False)
    return completed.returncode


# --------------------------------------------------------------- startup ---


class StartupProblem(Exception):
    """There's nothing to start with: the data folder is missing, has no chain
    files, no chain loaded, or the engine didn't answer properly. The message
    says where it looked."""


@dataclass(frozen=True)
class ChainMenu:
    """One chain that loaded: names only, never prices (task 7.1)."""

    id: str
    name: str
    aliases: list[str]
    categories: list[str]
    items: list[dict]  # {"id", "name", "category", "sizes": [...]}
    combos: list[dict]  # {"id", "name"}
    bundles: list[dict]
    add_ons: list[dict]
    prices_checked: dict  # {"date", "store"}
    price_age_days: int | None
    prices_stale: bool  # over 90 days old: warn when the chain is picked (task 7.2)
    no_calorie_data: list[str]
    warnings: list[dict]  # {"entry", "message"}


@dataclass(frozen=True)
class StartupReport:
    folder: str
    chains: list[ChainMenu]
    skipped: list[dict] = field(default_factory=list)  # {"file", "chain_name", "errors", "first_error", "notice"}

    @property
    def notices(self) -> list[str]:
        """One line per chain that was left out, e.g. "Skipping Wendy's: 1 data
        error. Run `combobite --check-data` for details." """
        return [s["notice"] for s in self.skipped]

    def chain(self, chain_id: str) -> ChainMenu | None:
        return next((c for c in self.chains if c.id == chain_id), None)


def start_up(
    data_folder: Path = DEFAULT_DATA_FOLDER, root: Path = PROJECT_ROOT, today: str | None = None
) -> StartupReport:
    """Starts the engine, which loads every chain file in the data folder and runs
    the same checks as --check-data (use case 7). Chains with errors are skipped,
    with a notice in the report. Works offline.

    Raises EngineNotFound if the engine isn't built, and StartupProblem when
    there's nothing to start with. `today` (YYYY-MM-DD) is for tests."""
    command = [str(find_engine(root)), "startup", "--data", str(data_folder), "--json"]
    if today:
        command += ["--today", today]
    completed = subprocess.run(command, check=False, capture_output=True, text=True)
    try:
        report = json.loads(completed.stdout)
    except json.JSONDecodeError:
        detail = (completed.stderr or completed.stdout).strip() or f"exit code {completed.returncode}"
        raise StartupProblem(f"The ComboBite engine didn't start properly: {detail}") from None
    if not report.get("ok"):
        raise StartupProblem(report.get("problem") or "The ComboBite engine couldn't load any chains.")
    chains = [
        ChainMenu(
            id=c["id"], name=c["name"], aliases=c["aliases"], categories=c["categories"], items=c["items"],
            combos=c["combos"], bundles=c["bundles"], add_ons=c["add_ons"], prices_checked=c["prices_checked"],
            price_age_days=c["price_age_days"], prices_stale=c["prices_stale"],
            no_calorie_data=c["no_calorie_data"], warnings=c["warnings"],
        )
        for c in report["chains"]
    ]
    return StartupReport(folder=report["folder"], chains=chains, skipped=report["skipped"])


# ----------------------------------------------------------------- solving ---


SOLVE_TIME_LIMIT_SECONDS = 60  # the speed check keeps big requests under 5 seconds; this is only a safety net
# The most partial orders one search may look at (the engine's --limit; its
# own default is 50 million, about a minute). About five seconds on a laptop.
# A search that reaches it still answers, with "gave_up": true, and the order
# display says the order may not be the very best (task 4.3).
SOLVE_WORK_LIMIT = 5_000_000


class SolveProblem(Exception):
    """The engine couldn't search for this target. The message says why."""


def solve(target, data_folder: Path = DEFAULT_DATA_FOLDER, root: Path = PROJECT_ROOT) -> dict:
    """The engine's answer for a checked target (task 3.3-3.6): its
    `solve --json` result, with "result" set to "order", "no_valid_order" or
    "too_many_items". The target goes to the engine in a temporary file that's
    removed afterwards. Raises EngineNotFound or SolveProblem."""
    engine = find_engine(root)
    handle, path = tempfile.mkstemp(prefix="combobite-target-", suffix=".json")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:  # closed before the engine reads it (Windows)
            json.dump(target.to_dict(), file)
        try:
            completed = subprocess.run(
                [str(engine), "solve", path, "--data", str(data_folder), "--json", "--limit", str(SOLVE_WORK_LIMIT)],
                check=False, capture_output=True, text=True, timeout=SOLVE_TIME_LIMIT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            raise SolveProblem(f"The search took over {SOLVE_TIME_LIMIT_SECONDS} seconds and was stopped.") from None
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    try:
        result = json.loads(completed.stdout)
    except json.JSONDecodeError:
        detail = (completed.stderr or completed.stdout).strip() or f"exit code {completed.returncode}"
        raise SolveProblem(f"The ComboBite engine couldn't search: {detail}") from None
    if result.get("result") not in ("order", "no_valid_order", "too_many_items"):
        raise SolveProblem("The ComboBite engine gave an answer ComboBite doesn't understand.")
    return result
