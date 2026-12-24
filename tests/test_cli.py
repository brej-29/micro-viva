import builtins

import pytest

from microviva import cli

FILES = {
    "m.py": ("def grade(x):\n    if x < 0:\n        raise ValueError\n    if x >= 50:\n"
             "        return 'pass'\n    return 'fail'\n"),
    "test_m.py": ("import pytest\nfrom m import grade\ndef test_grade():\n"
                  "    assert grade(90) == 'pass'\n    assert grade(10) == 'fail'\n"
                  "    grade(50)\n    with pytest.raises(ValueError):\n        grade(-1)\n"),
}


def test_gaps_then_sit_then_status(write, capsys, monkeypatch):
    root = str(write(FILES))
    assert cli.main(["status", root]) == 0
    assert "No answers recorded" in capsys.readouterr().out

    assert cli.main(["gaps", root]) == 0
    out = capsys.readouterr().out
    assert "m.py:4  grade" in out and "+ if x > 50:" in out and "grade(50)" in out

    # Cached: same code, so no engine run is needed.
    monkeypatch.setattr(cli.engine, "Engine", None)
    monkeypatch.setattr(builtins, "input", lambda _: "1")
    assert cli.main([root, "--terminal"]) == 0
    assert "# micro-viva" in capsys.readouterr().out

    assert cli.main(["status", root]) == 0
    assert "m.py" in capsys.readouterr().out

    write({"m.py": FILES["m.py"].replace("50", "60")})
    cli.main(["status", root])
    assert "Changed since you were asked" in capsys.readouterr().out


@pytest.mark.parametrize("args,message", [
    (["/no/such/folder"], "is not a folder"), (["."], "No Python functions"),
])
def test_bad_paths(args, message, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert cli.main(args) == 1
    assert message in capsys.readouterr().err


def test_since_needs_changes(write, capsys):
    from test_source import git
    root = write(FILES)
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "commit", "-qm", "one")
    assert cli.main([str(root), "--since", "HEAD"]) == 1
    assert "No functions have changed" in capsys.readouterr().err
