"""Task 8.2 tests for `combobite --test-optimizer`: running the hand-calculated
optimizer cases through the C++ engine (use case 8)."""

import json

import pytest

from combobite import engine
from combobite.cli import main


def test_without_engine_exits_2_and_says_where_it_looked(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(engine.ENGINE_ENV_VAR, str(tmp_path / "missing-engine"))
    assert main(["--test-optimizer"]) == 2
    assert "missing-engine" in capsys.readouterr().err


def test_case_needs_test_optimizer(capsys):
    with pytest.raises(SystemExit):
        main(["--case", "sample_double_cheese"])
    assert "--case only works with --test-optimizer" in capsys.readouterr().err


def _built_engine():
    try:
        return engine.find_engine()
    except engine.EngineNotFound:
        return None


needs_engine = pytest.mark.skipif(_built_engine() is None, reason="the C++ engine isn't built")


@needs_engine
def test_every_case_passes(monkeypatch, capfd):
    monkeypatch.delenv(engine.ENGINE_ENV_VAR, raising=False)
    assert main(["--test-optimizer"]) == 0
    out = capfd.readouterr().out
    cases = json.loads(engine.DEFAULT_CASES_FILE.read_text(encoding="utf-8"))["cases"]
    assert f"{len(cases)} passed, 0 failed ({len(cases)} cases)" in out


@needs_engine
def test_one_case(monkeypatch, capfd):
    monkeypatch.delenv(engine.ENGINE_ENV_VAR, raising=False)
    assert main(["--test-optimizer", "--case", "mcd_big_mac_meal"]) == 0
    out = capfd.readouterr().out
    assert "pass   mcd_big_mac_meal" in out
    assert "1 passed, 0 failed (1 case)" in out


@needs_engine
def test_unknown_case_exits_2(monkeypatch, capfd):
    monkeypatch.delenv(engine.ENGINE_ENV_VAR, raising=False)
    assert main(["--test-optimizer", "--case", "no_such_case"]) == 2
    assert "no case 'no_such_case'" in capfd.readouterr().err


@needs_engine
def test_a_wrong_case_fails_with_exit_1(tmp_path, monkeypatch, capfd):
    # A copy of one real case with the hand total off by a cent.
    monkeypatch.delenv(engine.ENGINE_ENV_VAR, raising=False)
    doc = json.loads(engine.DEFAULT_CASES_FILE.read_text(encoding="utf-8"))
    case = next(c for c in doc["cases"] if c["id"] == "wendys_daves_single_and_fries")
    case["expected"]["total_cents"] += 1
    doc["cases"] = [case]
    broken = tmp_path / "cases.json"
    broken.write_text(json.dumps(doc), encoding="utf-8")
    assert engine.run_test_optimizer(cases_file=broken) == 1
    out = capfd.readouterr().out
    assert "FAIL   wendys_daves_single_and_fries" in out
    assert "0 passed, 1 failed" in out
