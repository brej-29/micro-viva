import { describe, expect, it } from "vitest";
import type { ExamRow } from "./api";
import { highlight } from "./highlight";
import { clock, duration, examCsv, plural } from "./text";

const flat = (lines: string[], lang: string) =>
  highlight(lines, lang).map((l) => l.map((t) => (t.as ? `${t.as}:${t.text}` : t.text)));

describe("highlight", () => {
  it("never loses or changes a character", () => {
    const samples: [string, string[]][] = [
      [
        "python",
        [
          "def f(a):  # hi",
          '    """Doc',
          "    more # not a comment",
          '    """',
          "    return a // 2 'x",
        ],
      ],
      [
        "typescript",
        ["const a = `x ${b}", "more`; /* c", "d */ foo('it\\'s') // end", "#private = 1 / 2"],
      ],
      ["rust", ["#[derive(Debug)]", "fn f<'a>(x: &'a str) {}", ""]],
    ];
    for (const [lang, lines] of samples) {
      expect(highlight(lines, lang).map((l) => l.map((t) => t.text).join(""))).toEqual(lines);
    }
  });
  it("knows which comments belong to which language", () => {
    expect(flat(["a // b"], "python")[0]).not.toContain("comment:// b");
    expect(flat(["a // b"], "go")[0]).toContain("comment:// b");
    expect(flat(["# b"], "python")[0]).toEqual(["comment:# b"]);
  });
  it("carries strings across lines", () => {
    expect(flat(['x = """a', "if b", 'c""" if'], "python").slice(1)).toEqual([
      ["string:if b"],
      ['string:c"""', " ", "keyword:if"],
    ]);
  });
});

describe("text", () => {
  it("formats", () => {
    expect([duration(8.4), duration(60), duration(125)]).toEqual(["8s", "1m", "2m 5s"]);
    expect([clock(61.2), clock(-3)]).toEqual(["1:02", "0:00"]);
    expect([plural(1, "file"), plural(1200, "file")]).toEqual(["1 file", "1,200 files"]);
  });
  it("defuses spreadsheet formulas and quotes commas", () => {
    const row = {
      candidate: '=HYPERLINK("x")',
      label: "a,b",
      created: 0,
      score: 0.5,
      low: 0,
      high: 1,
    };
    const csv = examCsv([row as ExamRow]).split("\r\n")[1];
    expect(csv.startsWith(`"'=HYPERLINK(""x"")","a,b"`)).toBe(true);
  });
});
