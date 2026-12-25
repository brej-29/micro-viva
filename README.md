# micro-viva

**Prove you understand the code you ship.**

Point micro-viva at a repository, a pull request or a zip. It writes a short exam about that exact
code and tells you how well you know it.

Every scored question has an answer worked out from the code itself. No language model writes the
questions, holds the answers or gives the marks.

![A question about a rate limiter. One line has been changed, and it is circled in red with the original written underneath.](docs/img/home.png)

## Why

Code now arrives faster than people read it. In a
[randomised trial](https://www.anthropic.com/research/AI-assistance-coding-skills), 52 mostly junior
engineers learned a new library. Those with an AI assistant scored 50% on a quiz about it afterwards,
and those without scored 67%. A [smaller study](https://arxiv.org/html/2511.02922v1) of 15 students
found no significant difference in understanding. So it depends, and it's better to check your own
case than to assume.

Working code is no evidence of understanding, either. When teachers ask students about programs
the students wrote themselves,
[many cannot explain them](https://arxiv.org/html/2306.16267v1). An oral exam finds this out, but
one examiner can only sit so many.

Most tools that quiz you on a change ask a language model for both the question and its answer key.
If the model misreads the code, you are marked wrong for being right. micro-viva parses the code and
computes the key, so marking is a comparison.

## What it asks

| Question | Where the answer comes from |
|---|---|
| **One line of this function has been changed. Which one?** A flipped comparison, an off-by-one, a dropped `not`. | micro-viva made the change |
| **This line is missing. Which of these four is yours?** The options are one edit apart. | Your source |
| **Which of these functions calls `f`?** | The syntax tree |
| **The name of this function is hidden. Which is it?** Comments are hidden too. | Your source |
| **Which file defines `f`?** | The syntax tree |
| **Which file uses this package?** | The import statements |

It reads Python, JavaScript, TypeScript, Go, Java and Rust. Your code is parsed and never run.

## Try it

In the terminal, with nothing leaving your machine:

```bash
pip install git+https://github.com/brej-29/micro-viva
```

```bash
microviva quiz path/to/your/project
```

As a web app:

```bash
git clone https://github.com/brej-29/micro-viva && cd micro-viva && docker compose up --build
```

Then open http://localhost:8000. No keys or accounts are needed. [docs/deploy.md](docs/deploy.md)
covers putting it on the internet.

## Three ways to use it

**Practise.** Import your project and answer 6 to 20 questions. After each one you see the answer in
place. Ten minutes before a demo or an interview is a good time.

**Check a pull request.** Paste its link and the questions stay on the functions it touches. To make
this a habit, put a link in your pull request template. It opens with the address filled in:

```
https://your-server/?repo=https://github.com/you/project/pull/123
```

**Set an exam.** Share one link with a class, a team or a candidate. Each person is asked about
their own project, or everyone about the same one. The server enforces the time limits. You get a
private results page with every answer beside the code it was about.

![A report headed "Knows parts of this code", with a score of 45% and a likely range of 20% to 67%, and ticks and crosses for each part of the project.](docs/img/report.png)

## What the score means

The score is the share of the questions your code supports that you would probably know the answer
to. It allows for lucky guesses and for some questions being harder than others. It always comes
with a range, because ten answers cannot pin anyone down, and the verdict is read from the range and
not from the score.

In simulation, the 90% range held the true value 88% to 92% of the time, and of 4,000 simulated people
who guessed every answer, none was told they know the code. [docs/measurement.md](docs/measurement.md) has the
method, the numbers and what they do not show.

## What it cannot do

- **It does not stop cheating.** It does not watch anyone. Someone with the code open beside them, or
  an AI that has read it, will do well. Time limits help a little. When the result matters, sit in the
  same room.
- **It has not been tested on people.** The simulation shows the arithmetic works. It does not show
  that a high score goes with being good at maintaining the code.
- **It measures knowing the code, not judging it.** It won't tell you whether a design is good. The
  optional written question at the end is there for a person to read, and it is never scored.
- **It matches calls by name.** It works from syntax without resolving types, so it leaves out any
  function whose name is shared or too common to match safely.
- **Small projects are refused.** A project needs at least four functions and six questions.

## How it fits together

```
repository ─► ingest ─► code map ─► questions ─► viva ─► report
              zip in     functions,   six kinds,   what to    score, range,
              memory,    calls and    each with    ask next,  every answer
              capped     imports      its answer   and when   beside the code
                                                   to stop
```

| | |
|---|---|
| `microviva/ingest.py` | Reads a zip, folder, repository or pull request, with limits on size and count |
| `microviva/codemap.py` | Functions, calls and imports, from [tree-sitter](https://tree-sitter.github.io) syntax trees |
| `microviva/mutate.py`, `questions.py` | One-line edits, and the six question kinds |
| `microviva/measure.py`, `viva.py` | The score, the next question, and the rules of a sitting. No I/O |
| `microviva/service.py`, `store.py`, `api.py` | Exams, SQLite storage and the HTTP API |
| `web/` | The React app |
| `bench/simulate.py` | The simulation behind the numbers above |

A language model is optional. If you connect one, it comments on written answers for the examiner,
its quotes are checked against what was actually written, and its comments are labelled as such.

## Working on it

```bash
pip install -e ".[dev]" && pytest -n auto
```

```bash
microviva serve
```

```bash
cd web && npm install && npm run dev
```

The last two run together: the web app's dev server passes API calls to the Python one. The tests
work out every answer key a second time by a different route, and `microviva inspect --answers` prints
every question a project would produce, which is the quickest way to judge a change to the generator.
