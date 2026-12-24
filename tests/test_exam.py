import dataclasses

import pytest

from microviva import history, report, source
from microviva.exam import Exam


def sit(project, made, choose, **kw):
    exam = Exam(project, made, remember=False, **kw)
    while exam.current:
        exam.answer(exam.current.id, choose(exam.current))
    return exam


def test_knowing_everything_beats_knowing_nothing(demo):
    good = sit(*demo, lambda i: i.answer).report()
    none = sit(*demo, lambda i: None).report()
    assert good["correct"] == good["asked"] == 10 and good["read_next"] == []
    assert none["unsure"] == 10 and none["read_next"]
    assert good["overall"] > 0.6 > 0.3 > none["overall"]


def test_not_sure_costs_the_same_as_wrong(demo):
    first = Exam(*demo, remember=False).current
    unsure, wrong = Exam(*demo, remember=False), Exam(*demo, remember=False)
    a = unsure.answer(first.id, None)
    b = wrong.answer(first.id, (first.answer + 1) % len(first.options))
    assert a["after"] == b["after"]


def test_questions_vary(demo):
    exam = sit(*demo, lambda i: i.answer)
    assert len({r.item.kind for r in exam.responses}) == 4
    assert len({r.item.area for r in exam.responses}) >= 3
    assert len({r.item.id for r in exam.responses}) == 10


def test_question_gives_nothing_away(demo):
    exam = Exam(*demo, remember=False)
    while exam.current:
        shown = exam.question()
        assert not {"answer", "path", "chain", "why", "correct"} & shown.keys()
        assert all(isinstance(o, str) for o in shown["options"])
        if exam.current.kind == "connect":
            assert shown["context"] == {"constants": [], "helpers": []}
        exam.answer(exam.current.id, 0)


def test_rejects_the_wrong_question_or_option(demo):
    exam = Exam(*demo, remember=False)
    with pytest.raises(ValueError):
        exam.answer("nope", 0)
    with pytest.raises(ValueError):
        exam.answer(exam.current.id, 99)
    assert exam.responses == []


def test_markdown_report(demo):
    exam = sit(*demo, lambda i: None if i.kind == "break" else 0, )
    text = report.markdown("parking", exam.report(), "changes since main")
    assert "changes since main" in text and "## Read these next" in text
    assert "## Changes no test would notice" in text


def test_answers_last_until_the_code_changes(demo, tmp_path):
    project, made = demo
    here = dataclasses.replace(project, root=tmp_path)
    exam = Exam(here, made)
    asked = exam.current
    exam.answer(asked.id, asked.answer)

    records = history.load(tmp_path)
    assert history.split(records, project) == (records, [])
    assert asked.id not in {i.id for i in Exam(here, made, records).unseen}

    old = project.functions[asked.function]
    changed = source.Project(tmp_path, {
        **project.functions, asked.function: dataclasses.replace(old, fingerprint="new")})
    assert history.split(records, changed) == ([], records)


def test_history_folder_stays_out_of_git_and_survives_damage(tmp_path):
    record = history.Record("now", "i", "predict", "m.py::f", "abc", 0.0, 0.25, True)
    history.append(tmp_path, record)
    with (tmp_path / ".microviva/history.jsonl").open("a") as f:
        f.write('{"at": "trunc')
    assert history.load(tmp_path) == [record]
    assert (tmp_path / ".microviva/.gitignore").read_text() == "*\n"
