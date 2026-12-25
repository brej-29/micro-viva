import microviva.__main__ as cli

from .conftest import ROOT


def test_inspect(capsys):
    assert cli.main(["inspect", str(ROOT / "microviva"), "--answers"]) == 0
    out = capsys.readouterr().out
    assert "By area" in out and "[altered_line]" in out


def test_quiz_runs_to_a_score(capsys, monkeypatch):
    replies = iter(["not a number"] + [""] * 30)
    monkeypatch.setattr("builtins.input", lambda _: next(replies))
    assert cli.main(["quiz", str(ROOT / "microviva"), "-n", "6"]) == 0
    out = capsys.readouterr().out
    assert "not one of the options" in out and "0 of 6 right" in out


def test_an_empty_folder_is_explained(tmp_path, capsys):
    assert cli.main(["quiz", str(tmp_path)]) == 1
    assert "No supported source files" in capsys.readouterr().err
