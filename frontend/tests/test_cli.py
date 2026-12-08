import pytest

from combobite import __version__
from combobite.cli import main


def test_main_runs(capsys):
    # Plain `combobite` starts the engine (task 7.1): 0 when the chains load,
    # 2 with a message when the engine isn't built. See test_startup.py.
    code = main([])
    out, err = capsys.readouterr()
    assert (code == 0 and "ComboBite" in out) or (code == 2 and "engine" in err)


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert __version__ in capsys.readouterr().out
