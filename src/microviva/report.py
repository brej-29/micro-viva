"""The written record of a sitting, for a pull request or for yourself."""

from __future__ import annotations

from typing import Any


def bar(low: float, mean: float, high: float, width: int = 20) -> str:
    cells = ["·"] * width
    for i in range(round(low * (width - 1)), round(high * (width - 1)) + 1):
        cells[i] = "─"
    cells[round(mean * (width - 1))] = "●"
    return "".join(cells)


def percent(x: float) -> str:
    return f"{x:.0%}"


def markdown(project: str, report: dict[str, Any], scope: str = "") -> str:
    lines = [f"# micro-viva: {project}", ""]
    if scope:
        lines += [f"Scope: {scope}", ""]
    carried = f", plus {report['carried_over']} still valid from earlier sittings" \
        if report["carried_over"] else ""
    lines += [f"{report['correct']} of {report['asked']} correct"
              f" ({report['unsure']} marked not sure){carried}.", "",
              "| Area | Understanding | 80% interval | Answers |", "|---|---|---|---|"]
    for a in report["areas"]:
        shown = percent(a["mean"]) if a["answers"] else "not examined"
        spread = f"{percent(a['low'])} to {percent(a['high'])}" if a["answers"] else ""
        lines.append(f"| `{a['area']}` | {shown} | {spread} | {a['answers']} |")
    if report["read_next"]:
        lines += ["", "## Read these next", ""]
        for r in report["read_next"]:
            lines += [f"- `{r['name']}` ({r['path']}:{r['first_line']})", f"  - {r['asked']}",
                      f"  - It is `{r['truth']}`."
                      + (f" The answer given was `{r['said']}`." if r["said"] else "")]
    if report["gaps"]:
        lines += ["", "## Changes no test would notice", ""]
        for g in report["gaps"]:
            lines += [f"**{g['function'].replace('::', ' ')}**, line {g['line']}", "", "```diff",
                      f"- {g['before'].strip()}", f"+ {g['after'].strip()}", "```", "",
                      f"`{g['call']}` would give `{g['now']}` instead of `{g['was']}`, and all "
                      f"{g['tests']} tests run against it still pass.", ""]
    lines += ["", "Understanding is the estimated share of this area's questions the person knows "
              "the answer to, after allowing for guessing. Every answer key was confirmed by "
              "running the code.", ""]
    return "\n".join(lines)
