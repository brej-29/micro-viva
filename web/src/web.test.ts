import { describe, expect, it } from "vitest";
import type { Claim, Sheet } from "./api";
import { markdown, needsFixing, plural, worstFirst } from "./text";
import { joinHeard } from "./voice";

const claim = (text: string, verdict: Claim["verdict"], weight = 2): Claim => ({
  text,
  verdict,
  weight,
  where: "page 1",
  reason: "",
  evidence: [],
});

describe("claims", () => {
  it("puts what needs attention first, heavier claims before lighter ones", () => {
    const got = worstFirst([
      claim("fine", "backed", 3),
      claim("light gap", "absent", 1),
      claim("heavy gap", "absent", 3),
      claim("wrong", "conflict", 1),
    ]);
    expect(got.map((c) => c.text)).toEqual([
      "wrong",
      "heavy gap",
      "light gap",
      "fine",
    ]);
  });
  it("does not call an unchecked claim a problem", () => {
    expect(needsFixing(claim("x", "unchecked"))).toBe(false);
    expect(needsFixing(claim("x", "partly"))).toBe(true);
  });
});

describe("words", () => {
  it("counts", () => {
    expect(plural(1, "claim")).toBe("1 claim");
    expect(plural(1200, "claim")).toBe("1,200 claims");
  });
  it("joins what the recogniser heard", () => {
    expect(joinHeard([" we ran it ", "", "for eight weeks"])).toBe(
      "we ran it for eight weeks",
    );
  });
});

describe("the sheet as text", () => {
  const evidence = { file: "a.csv", where: "row 2", quote: "9.4\n5.8" };
  const sheet: Sheet = {
    id: "1",
    brief: "2",
    example: false,
    title: "Proposal",
    reader: "Your manager",
    files: ["a.csv"],
    summary: "",
    done: true,
    tally: { strong: 0, shaky: 1, stuck: 0 },
    claims: [
      { ...claim("Cut by 62%.", "conflict"), evidence: [evidence] },
      claim("ok", "backed"),
    ],
    turns: [
      {
        index: 0,
        question: "Where does 62% come from?",
        why: "",
        claim: null,
        result: "shaky",
        rounds: [],
        points: [
          { text: "It is 38%", evidence, said: "missed" },
          { text: "Say who checked it", evidence: null, said: "missed" },
        ],
        answer: "It should say 38%.",
      },
    ],
    unasked: [{ question: "What if it fails?", why: "" }],
  };
  it("holds the fixes, the answers, the evidence and the gaps", () => {
    const text = markdown(sheet);
    expect(text).toContain(
      "**Your files say otherwise** (page 1): “Cut by 62%.”",
    );
    expect(text).toContain("a.csv, row 2: “9.4 5.8”");
    expect(text).toContain("Say who checked it (not in your files: find out)");
    expect(text).toContain("You could say: It should say 38%.");
    expect(text).toContain("- What if it fails?");
    expect(text).not.toContain("“ok”");
  });
});
