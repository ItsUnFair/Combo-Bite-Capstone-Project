"""Task 7.2 tests: warning about old prices when a chain is picked.

The workbook's test: "set one file's date back 100 days and pick that
chain". The data folder is copied, one chain's date is moved back, and the
real engine (when it's built) flags it at startup; the ordering prompt must
warn once per session, however the chain is picked, and carry on."""

import json
import shutil
from dataclasses import replace
from datetime import date, timedelta

import pytest

from combobite import engine, llm
from combobite.cli import main
from combobite.engine import StartupReport
from combobite.questions import ScriptedIO
from combobite.session import Session, stale_warning

from chain_menus import CHAINS, ROOT

needs_engine = pytest.mark.skipif(not any(p.is_file() for p in engine.engine_candidates()),
                                  reason="the C++ engine isn't built")
ORDER = {"result": "order", "total_cents": 649, "calories": 600, "calories_complete": True, "all_single_items": True,
         "savings_cents": 0, "separately_cents": 649, "order": [{"item": "frosty", "quantity": 1, "size": "small"}]}


def stale_copy(tmp_path, chain_file="wendys.json", days=100):
    """The chain data, with one file's prices checked `days` days ago."""
    folder = tmp_path / "chains"
    shutil.copytree(ROOT / "data" / "chains", folder)
    path = folder / chain_file
    data = json.loads(path.read_text(encoding="utf-8"))
    data["prices_checked"]["date"] = (date.today() - timedelta(days=days)).isoformat()
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return folder


def reply(chain, items=()):
    return json.dumps({"target": {"format_version": 1, "chain": chain, "goal": "cheapest", "max_price_cents": None,
                                  "min_calories": None, "max_calories": None, "items": list(items),
                                  "unsupported": []}})


def item(item_id):
    return {"item": item_id, "quantity": 1, "size": None, "add_ons": []}


def run(report, lines, replies=()):
    io = ScriptedIO(list(lines))
    client = llm.ScriptedClient(list(replies))
    Session(report, io, solver=lambda target, data: ORDER, make_client=lambda: client).run()
    return io


WARNING = "Heads up: Wendy's prices were last checked on"


# ------------------------------------------------- the workbook's test ----

@needs_engine
def test_a_file_100_days_old_warns_once_when_picked(tmp_path):
    report = engine.start_up(stale_copy(tmp_path))
    assert [c.id for c in report.chains if c.prices_stale] == ["wendys"]
    io = run(report, ["a baconator at wendys", "a frosty", "two cheeseburgers at mcdonalds", "a frosty at wendys"],
             [reply("wendys", [item("baconator")]), reply(None, [item("frosty")]),
              reply("mcdonalds", [item("cheeseburger")]), reply("wendys", [item("frosty")])])
    told = io.transcript
    assert told.count(WARNING) == 1  # once per session, not every request
    assert "(100 days ago), so they may be out of date." in " ".join(told.split())
    assert told.count("Order this:") == 4  # and it carries on
    first = io.told.index(next(l for l in io.told if l.startswith(WARNING)))
    assert first < io.told.index("Looking for: Wendy's, Baconator")


@needs_engine
def test_the_other_chains_dont_warn(tmp_path):
    report = engine.start_up(stale_copy(tmp_path))
    io = run(report, ["two cheeseburgers at mcdonalds"], [reply("mcdonalds", [item("cheeseburger")])])
    assert "Heads up" not in io.transcript


@needs_engine
@pytest.mark.parametrize("days, stale", [(90, False), (91, True), (100, True), (30, False)])
def test_over_90_days_is_old(tmp_path, days, stale):
    report = engine.start_up(stale_copy(tmp_path, days=days))
    assert report.chain("wendys").prices_stale is stale


@needs_engine
def test_the_whole_program_warns_with_no_llm(tmp_path, monkeypatch, capsys):
    folder = stale_copy(tmp_path)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    answers = iter(["a frosty at wendys", "", "frosty", "", "", "quit"])  # the step-by-step questions
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert main(["--data", str(folder)]) == 0
    out = capsys.readouterr().out
    assert out.count(WARNING) == 1 and "Order this:" in out


# ---------------------------------------- every way of picking a chain ----

STALE = StartupReport(folder="x", chains=[replace(c, prices_stale=True, price_age_days=120)
                                          if c.id == "wendys" else c for c in CHAINS])


def test_picked_from_the_numbered_list():
    io = run(STALE, ["a burger", "4"], [reply(None, [{"category": "burger", "quantity": 1, "size": None,
                                                         "add_ons": []}])])
    assert io.transcript.count(WARNING) == 1


def test_picked_with_the_chains_command():
    io = run(STALE, ["chains", "wendys", "chains", "1", "chains", "4"])
    assert io.transcript.count(WARNING) == 1


def test_naming_only_the_chain():
    io = run(STALE, ["wendys", "wendys"], [reply("wendys"), reply("wendys")])
    assert io.transcript.count(WARNING) == 1 and "OK, Wendy's. What would you like?" in io.transcript


def test_a_new_session_warns_again():
    assert run(STALE, ["wendys"], [reply("wendys")]).transcript.count(WARNING) == 1
    assert run(STALE, ["wendys"], [reply("wendys")]).transcript.count(WARNING) == 1


def test_the_warning_reads_well_and_fits():
    wendys = STALE.chain("wendys")
    lines = stale_warning(wendys)
    assert all(len(line) <= 80 for line in lines)
    assert " ".join(lines) == ("Heads up: Wendy's prices were last checked on October 25, 2026 (120 days ago), so "
                               "they may be out of date. I'll still use them, but the total at the register may be "
                               "different.")
