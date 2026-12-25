import pytest

from microviva import codemap
from microviva.ingest import Source

SAMPLES = {
    "a.py": (
        "import requests\nimport os\nfrom .x import y\nfrom app.db import z\n\n"
        "class Cart:\n    def total_price(self):\n        return self.apply_tax(1)\n\n"
        "    def apply_tax(self, n):\n        if n > 1 and n < 5:\n            return n\n"
        "        return x.get(n)\n",
        {"Cart.total_price", "Cart.apply_tax"},
        {"requests"},
        ("apply_tax", "Cart.total_price"),
    ),
    "a.ts": (
        'import { z } from "zod";\nimport a from "./local";\nimport s from "@scope/pkg/deep";\n'
        "export const applyTax = (n: number): number => {\n  return n + 1;\n};\n"
        "export class Cart {\n  totalPrice(): number {\n    return applyTax(2);\n  }\n}\n"
        "interface Shape { area(): number }\n",
        {"applyTax", "Cart.totalPrice"},
        {"zod", "@scope/pkg"},
        ("applyTax", "Cart.totalPrice"),
    ),
    "a.js": (
        "const e = require('express');\nView.prototype.lookupPath = function lookupPath(n) {\n"
        "  return resolveIt(n);\n};\nfunction resolveIt(n) {\n  return n;\n}\n",
        {"lookupPath", "resolveIt"},
        {"express"},
        ("resolveIt", "lookupPath"),
    ),
    "a.go": (
        'package a\n\nimport (\n\t"fmt"\n\t"github.com/x/y"\n)\n\n'
        "func (c *Cart) TotalPrice() int {\n\treturn applyTax(2)\n}\n\n"
        "func applyTax(n int) int {\n\treturn n + 1\n}\n",
        {"Cart.TotalPrice", "applyTax"},
        {"github.com/x/y"},
        ("applyTax", "Cart.TotalPrice"),
    ),
    "A.java": (
        "import java.util.List;\nimport com.google.gson.Gson;\n\nclass Cart {\n"
        "  int totalPrice() {\n    return applyTax(2);\n  }\n"
        "  int applyTax(int n) {\n    return n + 1;\n  }\n}\n",
        {"Cart.totalPrice", "Cart.applyTax"},
        {"com.google.gson"},
        ("applyTax", "Cart.totalPrice"),
    ),
    "a.rs": (
        "use std::fmt;\nuse serde::Serialize;\n\nimpl Cart {\n    fn total_price(&self) -> i32 {\n"
        "        apply_tax(2)\n    }\n}\n\nfn apply_tax(n: i32) -> i32 {\n    n + 1\n}\n",
        {"Cart.total_price", "apply_tax"},
        {"serde"},
        ("apply_tax", "Cart.total_price"),
    ),
}


@pytest.mark.parametrize("path", SAMPLES)
def test_reads_functions_calls_and_imports(path):
    content, names, packages, (callee, caller) = SAMPLES[path]
    code = codemap.build(Source("t", {path: content, "app/db.py": "z = 1\n"}))
    assert {u.qualname for u in code.units} == names
    assert code.imports[path] == packages
    assert [u.qualname for u in code.callers[callee]] == [caller]


def test_ambiguous_method_names_are_not_treated_as_calls():
    code = codemap.build(Source("t", {"a.py": SAMPLES["a.py"][0]}))
    assert "get" not in code.callers


def test_functions_with_syntax_errors_are_left_out():
    code = codemap.build(
        Source("t", {"a.py": "def ok():\n    return 1\n\ndef bad(:\n    retur 1 1\n"})
    )
    assert "bad" not in {u.name for u in code.units}


def test_deep_nesting_does_not_crash():
    code = codemap.build(Source("t", {"a.py": "x = " + "(" * 5000 + ")" * 5000 + "\n"}))
    assert code.units == []


def test_areas_split_large_folders_and_cover_every_file(own_code):
    fn = "def f{0}():\n    return {0}\n"
    files = {f"app/{d}/m{i}.py": fn.format(i) for d in "abcdef" for i in range(4)}
    areas = codemap.build(Source("t", files)).areas
    assert set(areas) == set(files)
    assert set(areas.values()) == {f"app/{d}" for d in "abcdef"}
    assert 4 <= len(set(own_code.areas.values())) <= 12
