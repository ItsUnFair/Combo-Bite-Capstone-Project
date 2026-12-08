"""Task 7.1 tests: what happens when ComboBite starts (use case 7). The engine
loads and checks every chain; chains with errors are skipped with a one-line
notice; with nothing to start with, ComboBite exits saying where it looked."""

import json
import shutil

import pytest

from combobite import engine
from combobite.cli import main

needs_engine = pytest.mark.skipif(
    not any(p.is_file() for p in engine.engine_candidates()), reason="the C++ engine isn't built"
)


@pytest.fixture(autouse=True)
def _real_engine(monkeypatch):
    monkeypatch.delenv(engine.ENGINE_ENV_VAR, raising=False)


def test_missing_engine_says_where_it_looked_and_how_to_build(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(engine.ENGINE_ENV_VAR, str(tmp_path / "missing-engine"))
    assert main([]) == 2
    assert "missing-engine" in capsys.readouterr().err


def test_engine_not_built_message_explains_how_to_build(tmp_path):
    with pytest.raises(engine.EngineNotFound) as problem:
        engine.find_engine(tmp_path)
    assert "Build > Build All" in str(problem.value)
    assert "cmake --build --preset default" in str(problem.value)


@needs_engine
def test_real_data_loads_every_chain(capsys):
    report = engine.start_up()
    assert [c.name for c in report.chains] == ["Burger King", "McDonald's", "Taco Bell", "Wendy's"]
    assert report.skipped == [] and report.notices == []
    wendys = report.chain("wendys")
    assert wendys.no_calorie_data == ["Double Stack"]
    assert any(item["name"] == "Dave's Single" for item in wendys.items)
    assert "biggie_bag_6" in [b["id"] for b in wendys.bundles]

    assert main([]) == 0
    out = capsys.readouterr().out
    assert "Loaded 4 chains: Burger King, McDonald's, Taco Bell and Wendy's." in out


@needs_engine
def test_names_only_never_prices():
    # The chain list (and later the LLM's instructions) never sees prices.
    report = engine.start_up()
    text = json.dumps([c.__dict__ for c in report.chains])
    assert "price_cents" not in text and "extra_cents" not in text


@needs_engine
def test_a_broken_chain_is_skipped_with_a_one_line_notice(tmp_path, capsys):
    folder = tmp_path / "chains"
    folder.mkdir()
    shutil.copy(engine.DEFAULT_DATA_FOLDER / "mcdonalds.json", folder)
    wendys = json.loads((engine.DEFAULT_DATA_FOLDER / "wendys.json").read_text(encoding="utf-8"))
    wendys["items"][0]["category"] = "dessert_typo"
    (folder / "wendys.json").write_text(json.dumps(wendys), encoding="utf-8")

    report = engine.start_up(folder)
    assert [c.id for c in report.chains] == ["mcdonalds"]
    assert report.notices == ["Skipping Wendy's: 1 data error. Run `combobite --check-data` for details."]

    assert main(["--data", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "Loaded 1 chain: McDonald's." in out
    assert "Skipping Wendy's: 1 data error." in out


@needs_engine
def test_nothing_to_start_with_exits_saying_where_it_looked(tmp_path, capsys):
    with pytest.raises(engine.StartupProblem, match="Looked in"):
        engine.start_up(tmp_path / "no_such_folder")

    (tmp_path / "broken.json").write_text("not json", encoding="utf-8")
    with pytest.raises(engine.StartupProblem, match="No chain loaded"):
        engine.start_up(tmp_path)
    assert main(["--data", str(tmp_path)]) == 2
    assert "No chain loaded" in capsys.readouterr().err


@needs_engine
def test_old_prices_are_flagged_but_still_load():
    date = engine.start_up().chain("mcdonalds").prices_checked["date"]
    year = int(date[:4]) + 1
    report = engine.start_up(today=f"{year}{date[4:]}")
    mcd = report.chain("mcdonalds")
    assert mcd.prices_stale and mcd.price_age_days >= 365
    assert len(report.chains) == 4
