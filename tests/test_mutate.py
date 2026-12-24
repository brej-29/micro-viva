import pytest

from microviva import mutate, source


def edits(text):
    fns = source.functions_in("m.py", text)
    return mutate.for_functions(fns, text)[fns[0].key]


@pytest.mark.parametrize("body,expected", [
    ("return a < b", "return a <= b"),
    ("return a is not b", "return a is b"),
    ("return a not in b", "return a in b"),
    ("return a // b", "return a / b"),
    ("return a and b", "return a or b"),
    ("return not a", "return a"),
    ("return a[1:]", "return a[2:]"),
    ("return max(a, b)", "return min(a, b)"),
    ("return a.lower()", "return a.upper()"),
    ("a += b; return a", "a -= b; return a"),
    ("return True", "return False"),
])
def test_one_token_edits(body, expected):
    assert f"    {expected}" in [m.after for m in edits(f"def f(a, b):\n    {body}\n")]


def test_every_mutant_changes_one_line_and_compiles():
    text = ("def f(items, limit=3):\n    total = 0\n    for i in items:\n"
            "        if i > limit and not i % 2:\n            continue\n        total += i\n"
            "    return total\n")
    found = edits(text)
    assert len(found) > 8
    for m in found:
        old, new = text.split("\n"), m.text.split("\n")
        assert [i + 1 for i, (a, b) in enumerate(zip(old, new)) if a != b] == [m.line]
        assert len(old) == len(new)
        compile(m.text, "m.py", "exec")
    assert len({m.id for m in found}) == len(found)


def test_columns_are_right_after_non_ascii_text():
    assert '    return "é" == a or a < 9' in [
        m.after for m in edits('def f(a):\n    return "é" == a or a < 8\n')]


def test_error_messages_and_format_strings_are_left_alone():
    found = edits('def f(a):\n    raise ValueError("no %d" % 3)\n')
    assert found == []
    assert edits('def f(a):\n    return "%d" % a\n') == []
