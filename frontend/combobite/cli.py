"""Entry point for the `combobite` command.

Working so far:
  combobite --version
  combobite --check-data [--data <folder>]   (task 6.4, runs the C++ engine's checks)
  combobite --test-optimizer [--case <id>]   (task 8.2, runs the hand-calculated optimizer cases)
  combobite --test-parser [--sample <id>]    (task 9.2, runs the parser samples through the LLM 3 times)
  combobite --combine-results <files>        (task 9.3, one pass rate from results saved with --save)
  combobite --refresh-prices --near <ZIP or address>   (pulls one store's prices per chain)
  combobite --check-llm                      (task 2.2, checks Groq and the Claude backup)
  combobite --show-prompt "<request>"        (task 2.3, prints what would be sent to the LLM)
  combobite --try-prompt "<request>"         (task 2.3, sends it and prints the LLM's reply)
  combobite --parse "<request>"              (task 2.4, the checked target, asking again if needed)
  combobite --questions                      (task 2.6, the step-by-step questions used without the LLM)
The real command loop and chain selection come in tasks 1.2 and 1.3.
"""

import argparse
import json
import os
import sys
from pathlib import Path

from combobite import __version__
from combobite import ignored, llm
from combobite import parser_tests
from combobite import prompt as request_prompt
from combobite import questions, session
from combobite.summary import looking_for
from combobite import reply as reply_checks
from combobite.engine import (
    DEFAULT_DATA_FOLDER,
    EngineNotFound,
    StartupProblem,
    run_check_data,
    run_test_optimizer,
    start_up,
)
from combobite.prices import run_refresh
from combobite.target import Target, TargetFormatError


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
    parser.add_argument(
        "--check-llm",
        action="store_true",
        help="check that the LLM answers: Groq (GROQ_API_KEY) and the Claude backup (ANTHROPIC_API_KEY); see docs/llm.md",
    )
    prompts = parser.add_argument_group("the request prompt (see docs/request-prompt.md)")
    prompts.add_argument("--show-prompt", metavar="REQUEST",
                         help="print the prompt for this request without sending it (no internet needed)")
    prompts.add_argument("--try-prompt", metavar="REQUEST",
                         help="send this request's prompt to the LLM and print its reply as-is")
    prompts.add_argument("--parse", metavar="REQUEST",
                         help="turn this request into a checked target: send it, check the reply against the menu, "
                              "and ask again if it's wrong")
    prompts.add_argument("--questions", action="store_true",
                         help="build a target from step-by-step questions, as ComboBite does when the LLM can't be "
                              "used (no internet needed)")
    prompts.add_argument("--session-chain", metavar="ID",
                         help="with --show-prompt, --try-prompt, --parse or --questions, the chain already picked "
                              "(e.g. mcdonalds)")
    tests = parser.add_argument_group("developer tests (see tests/README.md)")
    tests.add_argument(
        "--test-optimizer",
        action="store_true",
        help="run the hand-calculated optimizer cases in tests/optimizer_cases.json through the engine",
    )
    tests.add_argument("--case", metavar="ID", help="with --test-optimizer, run only this case")
    tests.add_argument(
        "--test-parser",
        action="store_true",
        help="run the sample requests in tests/parser_samples.json through the LLM and the reply checks, "
             "3 times each, and compare the results field by field",
    )
    tests.add_argument("--sample", metavar="ID", action="append", default=[],
                       help="with --test-parser, run only this sample (can be given more than once)")
    tests.add_argument("--kind", metavar="KIND", action="append", default=[],
                       help="with --test-parser, run only samples of this kind (plain, slang, typo, quantity, "
                            "calories, flag, error)")
    tests.add_argument("--runs", metavar="N", type=int, default=parser_tests.RUNS,
                       help="with --test-parser, runs per sample (default 3)")
    tests.add_argument("--model", metavar="NAME",
                       help="with --test-parser, the Groq model to test (default: the one ComboBite uses)")
    tests.add_argument("--save", metavar="FILE",
                       help="with --test-parser, also save the results as JSON (for recording prompt changes)")
    tests.add_argument("--combine-results", metavar="FILE", nargs="+",
                       help="add up parser results saved with --save (e.g. a suite split over two days) into one "
                            "pass rate (task 9.3)")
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
    parser_options = args.sample or args.kind or args.model or args.save or args.runs != parser_tests.RUNS
    if parser_options and not args.test_parser:
        parser.error("--sample, --kind, --runs, --model and --save only work with --test-parser")
    if args.runs < 1:
        parser.error("--runs must be 1 or more")
    if args.session_chain and not (args.show_prompt or args.try_prompt or args.parse or args.questions):
        parser.error("--session-chain only works with --show-prompt, --try-prompt, --parse or --questions")
    if args.check_llm:
        return check_llm()
    if args.test_parser:
        return test_parser(args.data, args.sample, args.kind, args.runs, args.model, args.save)
    if args.combine_results:
        return combine_results(args.combine_results)
    if args.show_prompt is not None:
        return show_prompt(args.show_prompt, args.data, args.session_chain)
    if args.try_prompt is not None:
        return try_prompt(args.try_prompt, args.data, args.session_chain)
    if args.parse is not None:
        return parse_request(args.parse, args.data, args.session_chain)
    if args.questions:
        return ask_questions(args.data, args.session_chain)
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


def check_llm(environ=None, **options) -> int:
    """`combobite --check-llm` (task 2.2): sends each set-up service (Groq, then
    the Claude backup) a tiny request that has no menu or customer data, and
    says which answered. 0 = at least one did, 2 = none can be used (with the
    reasons and what to do)."""
    env = os.environ if environ is None else environ
    clients = llm.clients_from_env(env, **options)
    if not clients:
        try:
            llm.client_from_env(env)
        except llm.LLMUnavailable as problem:
            print(f"The LLM can't be used: {problem}", file=sys.stderr)
        print("Without it, ComboBite will ask step-by-step questions instead (task 2.6).", file=sys.stderr)
        return 2

    working = 0
    for i, client in enumerate(clients):
        role = "main" if i == 0 else "backup"
        try:
            reply = llm.check_connection(client)
        except llm.LLMUnavailable as problem:
            print(f"{client.name} ({role}, {client.model}): can't be used. {problem}")
            continue
        working += 1
        print(f"{client.name} ({role}): {reply.model} answered in {reply.seconds:.2f} seconds "
              f"({reply.input_tokens} + {reply.output_tokens} tokens).")

    names = [client.name for client in clients]
    if "Groq" not in names:
        print(f"Groq: not set up. It's free: get a key at console.groq.com and set {llm.GROQ_KEY_ENV_VAR}.")
    if "Claude" not in names:
        print(f"Claude: not set up (optional backup; set {llm.KEY_ENV_VAR} to add it).")

    if working == 0:
        print("The LLM can't be used right now.", file=sys.stderr)
        print("Without it, ComboBite will ask step-by-step questions instead (task 2.6).", file=sys.stderr)
        return 2
    if len(clients) > 1:
        print(f"ComboBite tries {names[0]} first and uses {names[1]} if {names[0]} can't answer.")
    return 0


def _build_prompt(request: str, data_folder, session_chain):
    """The prompt for a request, from the chains the engine loads. Prints the
    problem and returns None when it can't be built."""
    try:
        report = start_up(data_folder)
        return request_prompt.build_prompt(request, report.chains, session_chain)
    except (EngineNotFound, StartupProblem, ValueError) as problem:
        print(problem, file=sys.stderr)
        return None


def show_prompt(request: str, data_folder=DEFAULT_DATA_FOLDER, session_chain=None) -> int:
    """`combobite --show-prompt "<request>"` (task 2.3): prints exactly what would
    be sent to the LLM, without sending it."""
    built = _build_prompt(request, data_folder, session_chain)
    if built is None:
        return 2
    print("=== Instructions (system) ===")
    print(built.system)
    print()
    print("=== Message ===")
    print(built.messages[0]["content"])
    print()
    print(f"Prompt version {built.version}; menus included: {', '.join(built.menus)}; "
          f"about {built.approx_tokens} tokens. No prices are sent.")
    return 0


def try_prompt(request: str, data_folder=DEFAULT_DATA_FOLDER, session_chain=None, environ=None, **options) -> int:
    """`combobite --try-prompt "<request>"` (task 2.3): sends the prompt to the LLM
    and prints the reply as it came back, with a first look at its shape. The
    full checks against the menu, and asking again, are task 2.4."""
    built = _build_prompt(request, data_folder, session_chain)
    if built is None:
        return 2
    try:
        client = llm.client_from_env(**({"environ": environ} if environ is not None else {}), **options)
        reply = client.complete(built.system, built.messages, request_prompt.REPLY_MAX_TOKENS)
    except llm.LLMUnavailable as problem:
        print(f"The LLM can't be used: {problem}", file=sys.stderr)
        return 2
    print(f"{reply.service or 'LLM'} ({reply.model}) answered in {reply.seconds:.2f} seconds "
          f"({reply.input_tokens} + {reply.output_tokens} tokens); menus sent: {', '.join(built.menus)}.")
    try:
        data = json.loads(reply.text)
    except json.JSONDecodeError:
        print(reply.text)
        print("The reply isn't JSON. Task 2.4 will ask again in this case.")
        return 1
    print(json.dumps(data, indent=2))
    if isinstance(data, dict) and isinstance(data.get("target"), dict):
        try:
            Target.from_dict(data["target"])
        except TargetFormatError as problem:
            print(f"The reply is a target, but its shape is wrong: {problem}")
            return 1
        print("The reply is a target with the right shape. --parse also checks it against the menu (task 2.4).")
        return 0
    if isinstance(data, dict) and data.get("error") in request_prompt.ERROR_KINDS:
        print(f"The reply is an error: {data['error']}.")
        return 0
    print("The reply is JSON, but neither a target nor a known error.")
    return 1


def _print_attempts(attempts) -> None:
    for n, attempt in enumerate(attempts, 1):
        print(f"Call {n}: {attempt.service or 'LLM'} answered in {attempt.seconds:.2f} seconds "
              f"({attempt.input_tokens} + {attempt.output_tokens} tokens); menus sent: {', '.join(attempt.menus_sent)}.")
        if attempt.need_menu:
            print(f"  It answered for {attempt.need_menu}, whose menu wasn't sent, so it was asked again with it.")
        elif attempt.problems:
            print("  The reply had problems:")
            for problem in attempt.problems:
                print(f"  - {problem}")
        for fix in attempt.fixes:
            print(f"  Fixed here: {fix}.")


def _print_checked(target, how: str, chains) -> None:
    """What the customer sees (the "Looking for" line, task 1.5, and what was
    ignored, task 2.5), then the checked target for developers."""
    print(looking_for(target, chains))
    notes = ignored.notes(target.unsupported)
    if notes:
        print("What the customer is told was ignored (task 2.5):")
        for note in notes:
            print(f"  {note}")
    print(f"Checked target{how}:")
    print(json.dumps(target.to_dict(), indent=2))


def _questions_instead(problem, chains, request, session_chain, io) -> int:
    """Task 2.6: the step-by-step questions after the LLM couldn't be used."""
    print("Switching to step-by-step questions (task 2.6).", file=sys.stderr)
    io = io or questions.ConsoleIO()
    io.tell(f"{questions.why_not_llm(problem)} Let's do it step by step instead (type \"cancel\" to stop).")
    mentioned = request_prompt.chains_mentioned(request, chains)
    try:
        target = questions.ask_questions(chains, io, session_chain, mentioned[0] if len(mentioned) == 1 else None)
    except questions.Cancelled:
        io.tell("Stopped.")
        return 2
    _print_checked(target, " (from the step-by-step questions)", chains)
    return 0


def parse_request(request: str, data_folder=DEFAULT_DATA_FOLDER, session_chain=None, environ=None, io=None,
                  **options) -> int:
    """`combobite --parse "<request>"` (task 2.4): the prompt, the LLM's reply,
    the reply checks and one more try if needed, then the checked target or
    request error. If the LLM can't be used, the step-by-step questions
    (task 2.6). 0 = an answer, 2 = none (stopped, or nothing loaded)."""
    try:
        report = start_up(data_folder)
        request_prompt.clean_request(request)
    except (EngineNotFound, StartupProblem, ValueError) as problem:  # includes RequestTooLong
        print(problem, file=sys.stderr)
        return 2
    try:
        client = llm.client_from_env(**({"environ": environ} if environ is not None else {}), **options)
        result = reply_checks.interpret(request, report.chains, client, session_chain)
    except ValueError as problem:  # an unknown session chain
        print(problem, file=sys.stderr)
        return 2
    except llm.LLMUnavailable as problem:
        print(f"The LLM can't be used: {problem}", file=sys.stderr)
        return _questions_instead(problem, report.chains, request, session_chain, io)
    except reply_checks.CouldNotInterpret as problem:
        _print_attempts(problem.attempts)
        print(problem, file=sys.stderr)
        return _questions_instead(problem, report.chains, request, session_chain, io)
    _print_attempts(result.attempts)
    if result.target is not None:
        _print_checked(result.target, "", report.chains)
    else:
        print(f"The request can't become a target ({result.error.kind}):")
        print(json.dumps(result.error.to_dict(), indent=2))
    return 0


def ask_questions(data_folder=DEFAULT_DATA_FOLDER, session_chain=None, io=None) -> int:
    """`combobite --questions` (task 2.6): the step-by-step questions on their
    own, as ComboBite asks them when the LLM can't be used. No internet needed."""
    try:
        report = start_up(data_folder)
        if session_chain is not None and not any(c.id == session_chain for c in report.chains):
            raise ValueError(f"the session chain '{session_chain}' isn't loaded")
    except (EngineNotFound, StartupProblem, ValueError) as problem:
        print(problem, file=sys.stderr)
        return 2
    io = io or questions.ConsoleIO()
    try:
        target = questions.ask_questions(report.chains, io, session_chain)
    except questions.Cancelled:
        io.tell("Stopped.")
        return 2
    _print_checked(target, " (from the step-by-step questions)", report.chains)
    return 0


def test_parser(data_folder=DEFAULT_DATA_FOLDER, samples=(), kinds=(), runs=parser_tests.RUNS, model=None,
                save=None, environ=None, samples_file=parser_tests.DEFAULT_SAMPLES, **options) -> int:
    """`combobite --test-parser` (task 9.2): every parser sample through the LLM
    and the reply checks, `runs` times each. 0 = every sample that ran matched
    every time (skipped ones don't count), 1 = some didn't, 2 = couldn't start."""
    try:
        chosen = parser_tests.choose(parser_tests.load_samples(samples_file), samples, kinds)
        report = start_up(data_folder)
    except (EngineNotFound, StartupProblem, ValueError, OSError) as problem:
        print(problem, file=sys.stderr)
        return 2

    env = dict(os.environ if environ is None else environ)
    if model:
        env[llm.GROQ_MODEL_ENV_VAR] = model
    try:
        client = llm.client_from_env(env, **{k: v for k, v in options.items() if k == "transport"})
    except llm.LLMUnavailable as problem:
        client = _Unavailable(problem)

    print(f"Parser tests (task 9.2): prompt version {request_prompt.PROMPT_VERSION}, model {client.model or 'none'}.")
    print(parser_tests.estimate_line(len(chosen), runs))
    print("Each sample: how many runs matched its expected answer.")
    result = parser_tests.run_parser_tests(
        chosen, report.chains, client, runs,
        progress=lambda r: print("\n".join(parser_tests.sample_lines(r, runs)), flush=True),
        **{k: v for k, v in options.items() if k in ("clock", "sleep", "tokens_per_minute")})
    print()
    print("\n".join(parser_tests.summary_lines(result)))
    if save:
        Path(save).write_text(json.dumps(result.to_dict(), indent=2) + "\n", encoding="utf-8")
        print(f"Saved the results to {save}.")
    return 0 if result.ok else 1


def combine_results(files) -> int:
    """`combobite --combine-results A.json B.json` (task 9.3): one pass rate for
    a prompt version from results saved on different days."""
    try:
        total = parser_tests.combine([json.loads(Path(f).read_text(encoding="utf-8")) for f in files])
    except (OSError, ValueError, KeyError) as problem:
        print(f"Couldn't combine those results: {problem}", file=sys.stderr)
        return 2
    print("\n".join(parser_tests.combined_lines(total)))
    return 0


class _Unavailable:
    """Stands in for the LLM client when none can be made (no key), so every
    sample is reported as skipped."""

    model = ""

    def __init__(self, problem):
        self.problem = problem

    def complete(self, *args, **kwargs):
        raise self.problem


def _names(names: list[str]) -> str:
    """"A", "A and B", "A, B and C"."""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def start(data_folder, io=None) -> int:
    """What `combobite` does when it starts (task 7.1, use case 7): load and check
    every chain through the engine, list them, and say which were skipped. Then
    the ordering prompt (task 1.2). Exits with 2 when there's nothing to start with."""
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
    print()
    return session.run(report, data_folder, io)
