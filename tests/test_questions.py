"""Every answer key is worked out again here, by a different route from the generator's."""

import re
from collections import Counter

import pytest

from microviva import codemap, questions
from microviva.ingest import Source
from microviva.questions import KINDS, Item, NotEnoughCode, generate


def of(pool, kind):
    return [i for i in pool if i.kind == kind]


def rows(own_source, item):
    return own_source.files[item.path].split("\n")


def test_every_kind_is_produced(pool):
    assert set(Counter(i.kind for i in pool)) == set(KINDS)
    assert len({i.id for i in pool}) == len(pool)


def test_altered_line_differs_on_exactly_the_keyed_line(pool, own_source):
    for i in of(pool, "altered_line"):
        original = rows(own_source, i)[i.start - 1 : i.end]
        different = [
            i.start + n
            for n, (a, b) in enumerate(zip(original, i.code, strict=True))
            if a.strip() != b.strip()
        ]
        assert different == [i.answer]
        assert i.answer in i.selectable
        assert 0 < i.guess <= 1 / 3


def test_missing_line_has_one_true_option(pool, own_source):
    for i in of(pool, "missing_line"):
        source = rows(own_source, i)
        assert i.choices[i.answer] == source[i.blank - 1].strip()
        inside = {r.strip() for r in source[i.start - 1 : i.end]}
        assert [c for c in i.choices if c in inside] == [i.choices[i.answer]]
        assert i.code[i.blank - i.code_start] == ""


def tokens(line):
    return re.findall(r"\w+|[^\w\s]+", line)


def test_missing_line_cannot_be_guessed_by_comparing_options(own_code):
    """The option most like the other three must not be a tell."""
    hits = total = 0.0
    for seed in range(6):
        for i in of(generate(own_code, seed), "missing_line"):
            likeness = [
                sum(len(set(tokens(c)) ^ set(tokens(o))) for o in i.choices) for c in i.choices
            ]
            best = [n for n, v in enumerate(likeness) if v == min(likeness)]
            hits += (i.answer in best) / len(best)
            total += 1
    assert total > 60
    assert hits / total < 0.36


def test_position_of_the_right_choice_is_even(own_code):
    seen = Counter(
        i.answer for seed in range(6) for i in generate(own_code, seed) if i.kind != "altered_line"
    )
    share = [seen[n] / sum(seen.values()) for n in range(4)]
    assert all(0.18 < s < 0.32 for s in share)


def test_who_calls_has_one_true_option(pool, own_code):
    by_name = {}
    for u in own_code.units:
        by_name.setdefault(u.qualname, u)
    for i in of(pool, "who_calls"):
        name = i.subject.split(".")[-1]
        calls = [
            bool(re.search(rf"\b{re.escape(name)}\(", "\n".join(own_code.code(by_name[c]))))
            for c in i.choices
        ]
        assert calls == [n == i.answer for n in range(4)]


def test_name_it_hides_the_name(pool):
    for i in of(pool, "name_it"):
        name = i.choices[i.answer]
        assert not any(re.search(rf"\b{re.escape(name)}\b", r) for r in i.code)
        assert any("▒" in r for r in i.code)


def test_where_defined_and_who_imports(pool, own_source):
    for i in of(pool, "where_defined"):
        name = i.subject.split(".")[-1]
        found = [bool(re.search(rf"\bdef {name}\b", own_source.files[c])) for c in i.choices]
        assert found == [n == i.answer for n in range(len(found))]
    for i in of(pool, "who_imports"):
        found = [
            bool(re.search(rf"^\s*(import|from) {i.subject}\b", own_source.files[c], re.M))
            for c in i.choices
        ]
        assert found == [n == i.answer for n in range(len(found))]


def test_choices_are_distinct(pool):
    assert all(len(set(i.choices)) == len(i.choices) for i in pool)


def test_seeds(own_code):
    def keys(seed):
        return [(i.kind, i.subject, i.answer, i.choices) for i in generate(own_code, seed)]

    assert keys(1) == keys(1)
    assert keys(1) != keys(2)


def test_items_survive_storage(pool):
    assert [Item.from_dict(i.to_dict()) for i in pool] == pool


def test_too_little_code_is_refused():
    with pytest.raises(NotEnoughCode, match="not enough here"):
        generate(codemap.build(Source("t", {"a.py": "def f(a):\n    return a\n"})))


def test_a_pull_request_only_asks_about_what_it_changed(own_source):
    touched = own_source.files["measure.py"].count("\n")
    source = Source("t", own_source.files, changed={"measure.py": set(range(1, touched))})
    pool = generate(codemap.build(source), seed=1)
    assert {i.path for i in pool} == {"measure.py"}

    small = Source("t", own_source.files, changed={"measure.py": {1}})
    with pytest.raises(NotEnoughCode, match="This change supports 0 questions"):
        generate(codemap.build(small), seed=1)


OTHER = {
    "ts": "export function pick{n}(items: Map<string, number>, key: string): number {{\n"
    "  let total = 0;\n  for (const v of items.values()) {{\n"
    "    if (v > 0 && v < {n}0) {{\n      total += v;\n    }}\n  }}\n"
    "  if (key === 'none' || !total) {{\n    return 0;\n  }}\n  return total;\n}}\n",
    "go": "package a\n\nfunc Pick{n}(items []int, limit int) int {{\n\ttotal := 0\n"
    "\tfor i, v := range items {{\n\t\tif v > 0 && i <= limit {{\n\t\t\ttotal += v\n\t\t}}\n"
    "\t}}\n\tif total == 0 || limit < {n} {{\n\t\treturn 1\n\t}}\n\treturn total\n}}\n",
    "java": "class C{n} {{\n  int pick{n}(int[] items, int limit) {{\n    int total = 0;\n"
    "    for (int v : items) {{\n      if (v > 0 && v <= limit) {{\n        total += v;\n      }}\n"
    "    }}\n    if (total == 0 || !(limit > {n})) {{\n      return 1;\n    }}\n"
    "    return total;\n  }}\n}}\n",
    "rs": "fn pick_{n}(items: &[i32], limit: i32) -> i32 {{\n    let mut total = 0;\n"
    "    for v in items {{\n        if *v > 0 && *v <= limit {{\n            total += *v;\n"
    "        }}\n    }}\n    if total == 0 || limit < {n} {{\n        return 1;\n    }}\n"
    "    total\n}}\n",
}


@pytest.mark.parametrize("ext", OTHER)
def test_other_languages(ext):
    files = {f"m{n}.{ext}": OTHER[ext].format(n=n) for n in range(1, 6)}
    code = codemap.build(Source("t", files))
    pool = generate(code, seed=3)
    assert {"altered_line", "missing_line", "where_defined"} <= {i.kind for i in pool}
    for i in of(pool, "altered_line"):
        original = files[i.path].split("\n")[i.start - 1 : i.end]
        assert sum(a.strip() != b.strip() for a, b in zip(original, i.code, strict=True)) == 1


def test_type_arguments_are_never_edited():
    files = {f"m{n}.ts": OTHER["ts"].format(n=n) for n in range(1, 6)}
    code = codemap.build(Source("t", files))
    for unit in code.units:
        for e in questions.mutate.edits(code, unit):
            assert e.line != unit.start


def test_name_it_hides_comments_and_docstrings():
    tangled = '''
def alpha_step(x):
    """Alpha step, obviously."""
    # alpha step again
    total = x + 1  # step
    label = "kept"
    if total > 3:
        return label
    return total
'''
    others = "\n".join(
        f"def other_{w}(x):\n    return x\n" for w in ("one", "two", "three", "four")
    )
    code = codemap.build(Source("t", {"a.py": tangled + others}))
    unit = next(u for u in code.units if u.name == "alpha_step")
    shown = "\n".join(questions._without_comments(code, unit))
    assert "obviously" not in shown and "again" not in shown and "# step" not in shown
    assert '"kept"' in shown and "total = x + 1" in shown
    assert len(shown.split("\n")) == unit.lines
