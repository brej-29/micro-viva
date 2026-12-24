# How it works

```
 your tests ──▶ record ──▶ replay ──▶ mutate ──▶ check ──▶ question bank ──▶ exam ──▶ report
              what ran?   does it    what if    who would                  what to
                          repeat?    misread?   notice?                    ask next?
```

| Step | Code |
|---|---|
| Find functions, fingerprints, who mentions whom | `source.py` |
| One-token edits | `mutate.py` |
| Run things in the target project's interpreter | `engine.py`, `payload/` |
| Turn evidence into questions | `bank.py` |
| Estimate understanding | `ability.py` |
| Run a sitting, remember it | `exam.py`, `history.py` |
| Show it | `server.py`, `cli.py`, `web/` |

micro-viva itself needs Python 3.11. The files in `payload/` run inside *your* project's
interpreter, so they use only the standard library and pytest, and work from Python 3.9.

## 1. Record

A pytest plugin installs a trace function and runs your suite once. For every function in the project
it notes which tests reach it, which functions were above it on the call stack, and the arguments and
result of real calls.

A call is only kept if it can be shown *completely*. `payload/mv_show.py` turns a value into text or
refuses: no `<object at 0x7f...>`, no truncation. A question is unfair if something the function saw
is not on the screen.

## 2. Replay

Recording is not proof. The function may read a clock, iterate a set, or depend on an earlier call. So
each kept call runs again, on its own, in two processes with different hash seeds, and once more after
everything else has run. It survives only if every run gives the same result, takes the same path, and
matches the recording.

This needs no list of things that are nondeterministic. It only needs them to disagree.

## 3. Mutate

`mutate.py` makes edits a reader could plausibly make in their head: a comparison off by one, `and`
for `or`, `min` for `max`, a statement skipped. Edits are textual rather than regenerated from the
syntax tree, so you see your own formatting with one thing changed.

Each edited version runs on the same inputs. Whatever it does differently is a wrong answer that comes
with an explanation. Results for slightly nudged inputs (`90` becomes `91`) fill the remaining places.

The unedited function is run again afterwards. If its result has changed, an edit left something
behind, and nothing learned about that function is trusted.

## 4. Check

For edits known to change a result, the covering tests run against the edited function. The edit is
substituted in memory as the module is imported, so your files are never touched.

"No test fails" is a strong claim, so it has to survive more: a control run without the edit, a second
run of the entire suite when that takes under ten seconds, and exclusion of any function that also
runs at import time, in a shared fixture or behind a cache, because then a test can depend on it without
having been seen calling it.

## 5. Choose the wrong answers

The first version of this leaked. Wrong answers made by mutating the truth all resemble the truth, so
the right one tends to be the option most like the others. You could score well above chance without
reading any code.

The fix is a ledger (`Ledger` in `bank.py`). Every guessing strategy, such as "pick the longest" or
"pick the one most like the rest", has an account of how far ahead of chance it is so far. For each
question, wrong answers are chosen to pull all the accounts back to zero. Questions with little choice
are paid for by questions with more.

For "which of these ends up running X", a wrong option must not be secretly right. Candidates are
excluded if they were ever seen above X on the stack, or if X can be reached from them by following
names. That search over-approximates on purpose: `a + b` may reach any `__add__`, a lookup in
`HANDLERS` may reach everything listed there, and a computed `getattr` may reach anything.

## 6. Estimate

Each area (usually a file) has a hidden level of understanding. Areas share a common part, so doing
well in one says a little about the others:

```
g ~ N(0, 1)          overall
d ~ N(0, 0.8)        what is particular to this area
P(knows)  = sigmoid(1.4 * (g + d - difficulty))
P(right)  = P(knows) + P(does not know) / number of options
```

Two consequences are worth knowing. A right answer moves the estimate less than a wrong one, because
it might have been luck. And "I'm not sure" counts exactly the same as a wrong answer, so saying so
costs nothing and saves you a guess.

The posterior is computed exactly on a grid. The next question is the one with the largest expected
drop in variance, weighted by how much rests on that code (callers and branches), with a penalty for
repeating a function or a kind of question.

Difficulty comes from the number of branches and steps. It is a guess with a formula, not a
measurement. Calibrating it needs answers from real people.

## Running other people's code

Before any edited function runs, the worker installs a [PEP 578](https://peps.python.org/pep-0578/)
audit hook that refuses writes outside a scratch folder, new processes and connections to other
machines. A mutant that computes the wrong path cannot delete it. An audit hook can be bypassed by
code that tries, so this is a guard rail and not a sandbox.

Your ordinary tests run unguarded in the record step, exactly as they do when you run pytest.

The web server binds to loopback, checks the `Host` header (against DNS rebinding) and the `Origin` of
every post, and never sends an answer before you have given yours.
