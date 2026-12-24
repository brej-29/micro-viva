# micro-viva

**An oral exam on your own code, with the answer key proven by running it.**

![A question about Garage.leave. The chosen wrong answer is shown to be right for a version of the function where one comparison is flipped.](docs/images/answer.png)

You can now ship code you have never really read. The tests pass, the review is approved, and six
weeks later nobody can say what happens when the plate is not found.

micro-viva finds out what you actually know. Point it at a Python project and it watches your tests
run, then asks you ten questions about what your own functions do. It needs no model, no API key and
no network, and nothing leaves your machine.

```bash
pip install git+https://github.com/brej-29/micro-viva
```

```bash
micro-viva demo
```

Then, in a project of your own:

```bash
micro-viva
```

```bash
micro-viva --since main
```

The second form only asks about functions you changed on this branch, which is the useful moment to
ask: before you open the pull request.

## What makes it different

Quiz tools for code exist. The ones I found send your diff to a language model and ask it to write
both the questions and the answers, so when the model misreads the code, you are marked wrong for
being right. Here nothing is written by a model.

**The right answer was observed.** Your tests make real calls. micro-viva records them, replays each
one in separate processes with different hash seeds, and drops anything that does not come out the
same every time. What is left is a fact about your code.

**The wrong answers are real misreadings.** To get them it edits one token of your function (`<=`
becomes `<`, `is` becomes `is not`) and runs the edited version on the same input. If you pick
one, it can show you the exact line you misread, as in the picture above.

**It asks what it does not know yet.** Every answer updates an estimate for each part of the code,
with an honest range around it. The next question is the one expected to narrow that range most, in
the code that most depends on.

**What you knew goes stale when the code changes.** Answers are tied to a fingerprint of each
function's logic. Change the logic and those answers stop counting. Reformat it and they do not.

## The four questions

| Question | What it tests |
|---|---|
| What does `leave('AA11', 90)` return? | the data |
| Which line does this call finish on? How often does this line run? | the control flow |
| Someone changes `<=` to `<`. Which test fails? | the safety net |
| Which of these ends up running `same_plate`? | the structure |

## Test gaps, as a by-product

Trying every edit against your tests also shows which edits they would let through. micro-viva only
reports an edit that changes the result of a call your tests *already make*, and shows you the call:

```
$ micro-viva gaps

parking/tariff.py:19  hourly_rate
    - if limit is None or minutes <= limit:
    + if limit is None or minutes < limit:
    hourly_rate(180)
      now    250
      after  200
```

## Is the exam any good?

A quiz can look clever and measure nothing, so this one is tested on 15 open source
projects that were not written for it. [Full method and results](docs/evaluation.md).

| Claim | Result |
|---|---|
| The answer keys are right | 242 predicted values and 141 test pass/fail claims checked by a separate route, none wrong |
| You cannot pass without reading the code | A guesser trained on other projects' answers, using every surface cue at once, scores 29% to 36%, where chance is 25% to 28% |
| The ranges are honest | 80% ranges contained the truth 76% to 79% of the time for simulated people |

**Not yet tested on people.** Question difficulty is estimated from the shape of the code, not from
how real developers answered. Treat the percentages as a way to compare parts of your own code, not
as a grade.

## Commands

| | |
|---|---|
| `micro-viva [PATH]` | sit an exam in the browser, or with `--terminal` |
| `micro-viva --since main` | only functions changed since a commit or branch |
| `micro-viva gaps` | changes to your code no test would notice |
| `micro-viva status` | what you have shown you understand, and what has changed since |
| `micro-viva demo` | try it on a small bundled project |

Useful options: `--tests "tests/unit"` to learn from a faster subset, `--python` to name the
interpreter that runs your tests (it looks for `.venv` first), `--effort` for how many seconds to
spend preparing.

## Limits

- Python projects tested with pytest. It learns from calls your tests make, so code without tests
  is invisible to it.
- It skips functions it cannot be fair about: async code, generators, and anything working on
  objects that cannot be shown in full on screen.
- Watching every call is slow. A suite that takes minutes needs `--tests`.
- It runs modified copies of your functions. A guard blocks them from writing outside a scratch
  folder, starting processes or reaching the network. That prevents accidents; it is not a sandbox,
  so only use it on code you would run anyway.
- It is open book and trusts you. It is a mirror, not a way to police other people.

## How it works

[docs/how-it-works.md](docs/how-it-works.md) follows a question from your test suite to the screen,
and explains the decisions along the way.

## Development

```bash
pip install -e . httpx ruff mypy
```

```bash
pytest && ruff check . && mypy
```

The interface is in `web/` (React and TypeScript). `npm run build` there writes it into the Python
package, so installing micro-viva never needs Node.
