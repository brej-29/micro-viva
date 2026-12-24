# Evaluation

A question generator is easy to demo and hard to trust. Four things could make the exam worthless:
wrong answer keys, answers that can be guessed, dishonest uncertainty, and questions that do not
separate people who know the code from people who do not. The first three are measured here. The
fourth needs people, and has not been done.

Everything below comes from `eval/run.py`. The corpus is 15 open source Python packages, pinned by
hash in `eval/corpus.json`.

```bash
pip install -e . -r eval/requirements.txt
```

```bash
python eval/run.py build && python eval/run.py guess && python eval/run.py audit && python eval/run.py simulate
```

`build` depends on how much gets done in a fixed time, so counts vary a little between machines.

## What it could ask

1,533 questions. Of 3,322 recorded calls, 2,961 (89%) gave the same result when replayed. The rest were
dropped.

| Kind | Questions |
|---|---|
| connect | 896 |
| predict | 371 |
| trace | 188 |
| break | 78 |

"Break" is the smallest because each one needs several test runs and the time budget here was 20
seconds per project.

Four candidates were left out. more-itertools and click have suites that take more than 90 seconds
while being watched, wcwidth's tests needed something this environment did not have, and roman's
package has no tests pytest can collect. For packaging, only three of its test files were used, for
speed.

## Are the answer keys right?

Checked by code that shares nothing with the engine:

- **Values.** The call is pasted into Python exactly as it was shown on screen, and the result compared
  with the key. 242 matched, none were wrong. 42 could not be typed as a plain call.
- **Tests.** The edit is made to a file in a copy of the project, and plain pytest runs each test the
  question names. Up to 5 questions per project: 141 pass or fail claims matched, none were wrong.

The zeros are after fixing what the audit found. It caught a wrong key twice in the same question. The
first explanation, tests that only pass because an earlier test filled a cache, led to every named test being
run alone as well. That was a real weakness, but not the cause. The cause was that pytest imports
packaging itself, so the original was already loaded before the edited version could be substituted,
and every edit to packaging looked harmless. A run now counts only if the edit was really loaded. That
removed eight false test gaps.

"Trace" and "connect" keys come straight from the execution trace and have no second check.

## Can you pass without reading the code?

Simple strategies, and the strongest one I could think of: a model trained on the questions *and
answers* of other projects, using eleven surface cues at once, tested on projects it has not seen.

| Kind | Chance | Trained guesser | Best simple strategy |
|---|---|---|---|
| break | 25% | 29% (±10) | 31%, never say "no test fails" |
| predict | 25% | 35% (±5) | 29%, the option that appears in the call |
| trace | 28% | 31% (±7) | 33%, the option least like the others |
| connect | 25% | 36% (±3) | 35%, an option from the same file |

Before the ledger described in [how it works](how-it-works.md#5-choose-the-wrong-answers), the trained
guesser reached 43% on predict and 39% on connect.

An edge remains on predict and connect. Some of it is unavoidable: functions really are called by
their neighbours, and a small file offers few wrong neighbours to choose from. The model of
understanding assumes blind guessing, so a determined guesser would look slightly better than they
are.

## Are the ranges honest?

Simulated people sit real exams on the corpus questions, 200 per row, 10 questions each. In the second
half they break the model's assumptions: every difficulty is off by a random amount, they
misclick 8% of the time, and they guess better than chance. The model is not told.

| People | Questions | 80% range holds | Error, overall | Error, per area |
|---|---|---|---|---|
| as assumed | chosen | 79% | 0.104 | 0.148 |
| as assumed | random | 79% | 0.112 | 0.158 |
| not as assumed | chosen | 76% | 0.126 | 0.165 |
| not as assumed | random | 79% | 0.119 | 0.165 |

The ranges hold up. Choosing questions adaptively does **not** show a clear benefit in accuracy at ten
questions: slightly ahead when the assumptions hold, level or behind when they do not, and all within noise.
It is kept because it spreads the questions over the code that matters and avoids repeating itself,
not because it measures better.

An average error of 0.15 per area after ten questions is large. That is why the interface shows the
range and not just a number.

## What the test gaps look like

Nine were found in the corpus. One, in humanize:

```
Unit.__lt__      - return self.value < other.value
                 + return self.value <= other.value
Unit.MICROSECONDS < Unit.MICROSECONDS becomes True, and all 54 tests still pass
```

Not every gap matters. In semver, an internal sort key can change from `(1, 0, 'rc')` to `(2, 0, 'rc')`
without affecting any comparison. A gap means no test noticed. Whether one should is for you to
decide.

## What is not known

- Whether scores track how well real developers understand their code. This is the claim that matters
  most, and nothing here supports it. A first study would have authors and newcomers sit the same exam
  and check that authors score higher.
- Whether the difficulty formula is right. It uses branches and steps. Real answers could replace it.
- Whether sitting an exam makes anyone understand their code better.
