# micro-viva

**An adaptive AI interviewer that examines you on your own project — and notices when you describe
something your artifact doesn't contain.**

Built as the Gurukul Code take-home engineering challenge. **Selected track: Option 2 — VERIFY
(Micro-Viva Verification Engine).** The reasoning behind that choice is in
[PROJECT-CHOICE.md](PROJECT-CHOICE.md).

You give it a project artifact. It works out what can actually be tested in it, asks up to five
questions that adapt to how you answer, checks every claim you make against the artifact, and
produces a structured verification record — not a pass/fail.

---

## Run it

Needs Python 3.11+ and Node 20+. **No API key required** — it ships with a scripted provider so
every test and the whole UI work offline.

```bash
python -m venv .venv && .venv/Scripts/activate    # Windows; use source .venv/bin/activate on macOS/Linux
pip install -r requirements.txt
cp .env.example .env
uvicorn backend.app.main:app --reload --port 8000
```

In a second terminal:

```bash
npm install --prefix frontend && npm run dev --prefix frontend
```

Check it came up healthy:

```bash
curl http://localhost:8000/api/health
```

`"status": "ok"` means the provider answered a test call at startup. `"status": "degraded"` means
the API is up but every LLM call will fall back to a template — `provider_detail` says why.

Open <http://localhost:5173>. Three ways to give it something to examine — upload or paste a CV (PDF, .txt
or .md) and let it pull the projects out, describe a project in a form, or run one of the prepared
samples. Then answer — or use the **demo answer** buttons
(Strong / Vague / Unsupported claim / No answer) to see the engine adapt without having to invent
technical answers first.

**To run against a real model** — get a free key at <https://aistudio.google.com/apikey>, then in
`.env`:

```
LLM_PROVIDER=gemini
GEMINI_API_KEY=your-key
```

### Troubleshooting

| Symptom | Cause |
|---|---|
| `/api/health` says `degraded`, questions look generic | Read `provider_detail`. The provider is unreachable and every role is on its fallback. |
| `provider_detail` mentions credit or billing | The API key is valid but the account has no credit. Gemini keys created against a project on prepay billing do not use the free tier. Add credit, or set `LLM_PROVIDER=fake`. |
| `provider_detail` mentions the model id | `MODEL_FAST` / `MODEL_STRONG` in `.env` name a model this account cannot see. `python -c "from backend.app import settings; from google import genai; print([m.name for m in genai.Client(api_key=settings.GEMINI_API_KEY).models.list()])"` lists what is available. |
| Everything scores 0.00 with `insufficient_evidence` | Working as designed: the evaluator could not grade any turn, so no score was invented. Fix the provider. |

**Docker, as an alternative** (the venv path above is the two-minute route; this exists if you
prefer one command):

```bash
docker compose up --build
```

**Tests and evaluation:**

```bash
pytest                    # 171 tests, offline, ~21s
python eval/run.py        # the five evaluation scenarios
```

---

## What to look at first

If you have fifteen minutes, these four files are the submission:

| File | Why |
|---|---|
| [`backend/app/policy.py`](backend/app/policy.py) | Every adaptive decision, as a pure function. The transition table is the design. |
| [`backend/app/alignment.py`](backend/app/alignment.py) | Claim → artifact matching. The model extracts; this decides. |
| [`backend/app/scoring.py`](backend/app/scoring.py) | Why `score` and `confidence` are computed from different inputs. |
| [`evaluation.md`](evaluation.md) | Including the scenario that fails, and why I left it failing. |

Then [architecture.md](architecture.md) for the full design and the trade-offs.

---

## The idea

> **The model does language. The code makes decisions.**

The brief asks *"how do you prevent the LLM from becoming the entire decision engine?"* — so the
separation is structural rather than aspirational:

- `policy.py`, `scoring.py` and `alignment.py` are pure functions with no I/O and **no import of
  the LLM layer, LangGraph or the database**. `tests/test_boundaries.py` parses their ASTs and
  fails the build if that ever changes.
- The model is asked to do four narrow language tasks: read an artifact, word a question, grade an
  answer, write a summary paragraph. It never chooses the next question, never decides whether a
  claim is supported, and never authors a number.
- The evaluator's output schema has no `artifact_support` field, so it cannot volunteer one even if
  the prompt drifts.

### How the adaptivity works

`policy.next_action(state, last_evaluation, last_alignment)` returns a `QuestionSpec` — topic,
difficulty, mode, and an `anchor` quoting the candidate's own words. The LLM turns that into a
sentence; it does not get to change the subject.

| Last answer | What happens next |
|---|---|
| strong | escalate difficulty, or move on if that area is done |
| correct but shallow | probe a specific phrase they used |
| weak | drop a level and clarify — once, then move on |
| "I don't know" | recorded as absent, not wrong; move on rather than interrogate |
| **names something not in the artifact** | **challenge it** — outranks everything else |

The UI shows the `QuestionSpec.reason` next to every question, because adaptivity a reviewer can't
see is indistinguishable from five pre-generated questions.

### Score and confidence are different numbers

```
score      = how well they demonstrated the capability
confidence = how sure we are that we actually measured it
```

They share no inputs, and answer quality never enters confidence. A candidate who gives three
excellent answers and then abandons the session gets a **high score with low confidence** — and the
system says so. Every reliability degradation (a templated fallback question, an ungradeable
answer) reduces confidence rather than inventing a number.

**The system is allowed to know less. It is never allowed to make things up.**

---

## API

```http
POST /api/artifacts/extract       { "text": "<a CV or project write-up>" }
POST /api/artifacts/upload        multipart: a PDF, .txt or .md CV
POST /api/viva/start              { "artifact_id": "expense_tracker" }   // or { "artifact": {...} }
POST /api/viva/{session_id}/answer { "answer": "..." }
GET  /api/viva/{session_id}/result
GET  /api/artifacts
```

`/answer` returns the evaluation of the answer just given **and** the next question in one round
trip, so the UI can show cause and effect together.

`/artifacts/extract` is the intake path: a CV goes in, candidate projects come out as **drafts**
the user confirms and edits before anything is verified against them. It is the one role with no
fallback — inventing projects would seed a viva with work the candidate never did, which is the
failure the whole system exists to prevent, so a failure returns nothing and the UI offers the
manual form instead.

A thin artifact makes `/start` return `terminated_early` with `insufficient_artifact_detail` and no
question — the engine declines rather than improvising. Full contracts in
[architecture.md](architecture.md#3-why-langgraph--and-what-deliberately-stays-outside-it).

## Data model

Two stores sharing one SQLite file, with different jobs: LangGraph's checkpointer owns the
*in-flight* paused session; `store.py` owns the durable `artifacts`, `sessions` and `results`
tables. Every stored result carries `model_version` and `prompt_versions`, so a verification record
traces back to the exact prompt and model that produced it.

## LLM integration

- **Providers:** four adapters behind one `Protocol` — Gemini, Groq, Anthropic and a scripted
  fake — selected by a single env var (`LLM_PROVIDER`), with an optional ordered fallback chain
  (`LLM_PROVIDER_FALLBACK=anthropic,groq`). Only *permanent* failures fail over and retire a
  provider; a transient blip must not silently move a live viva onto a different model. This
  exists because a provider account ran out of credit mid-session and, since every role degrades
  gracefully, the app kept serving templates and looked perfectly healthy. Adding one is a file implementing
  `complete()` plus a line in `build_client`; no SDKs beyond Gemini's, since the others are one
  `httpx.post`. The point is not breadth: it is that "swapping providers touches one adapter" is
  demonstrated rather than claimed, and the same five scenarios have been run on three of them.
- **Default:** Gemini. In production I would put the evaluator role on Claude or GPT —
  they judge nuanced technical answers better and the cost is trivial next to the consequence of a
  wrong verification. Gemini is the default because it is the cheapest way for a reviewer to run
  this — but note that free-tier eligibility depends on how the key's project is billed, so the
  system is built to be fully demonstrable without any key at all.
- **Structured output:** prompt-and-parse plus Pydantic, deliberately *not* a provider's native
  JSON-schema mode. Costs a higher malformed rate, buys portability — and means the repair-retry
  path is live code rather than a contrived test.
- **Per-role routing:** cheap tier for wording questions, stronger tier for grading answers. Same
  provider, one key, table in `settings.py`.
- **Prompt strategy:** each prompt states what the model is *not* allowed to decide. The
  evaluator's rubric is anchored with explicit 0.0–1.0 descriptors and a "fluent but empty is a
  0.3" instruction, because LLM judges are lenient and verbosity-biased by default. The candidate's
  answer is wrapped in delimiters and marked as data, so an answer containing "ignore previous
  instructions" is graded rather than obeyed.

---

## Known limitations

Named because I would rather say them than have them found.

- **The scoring constants are not validated.** They are a reasoned heuristic calibrated against
  five hand-written scenarios — no human-rater baseline, no inter-rater agreement. Before anyone's
  career depended on this number, that is the first thing I would fix.
- **Single LLM judge**, with that pattern's known leniency and verbosity bias. Rubric anchoring is
  a mitigation, not a fix.
- **Five scenarios is a smoke test, not a validation set** — and they were written by the same
  person who wrote the engine, which is the weakest form of evaluation independence.
- **Two scenarios fail their score bands** (A and C) against a real evaluator, which grades good
  answers around 0.4 where the bands expect 0.55–0.6. I have not widened the bands, because
  tuning expectations until my own scenarios pass measures nothing. Analysis in
  [evaluation.md](evaluation.md).
- **The scenarios produce materially different numbers on different providers**, which means any
  absolute threshold in `scoring.py` is entangled with the evaluator model. Constants should be
  calibrated per model, not shipped once.
- **Question *quality* is barely measured.** Schema validation and human review. It should be
  discriminative power: do strong and weak candidates score differently on this question?
- **No frontend tests.** The UI is thin by design and the contract is covered on the backend, but
  it is a real gap. A Vitest smoke test on the reducer would close most of it.
- **No streaming**, so there is a visible wait per answer. Streaming the question text is the
  cheapest improvement available.
- **Not built:** authentication, RAG over documentation, AST analysis of real source files,
  repository fetching, anti-cheating / answer-provenance detection, difficulty calibration against
  a real population, i18n.

**Before production:** validate scoring against humans · sessions to Redis, records to Postgres ·
async LLM calls behind a queue · run each eval scenario N times and assert on the median · cost
budgets per session using the per-role telemetry already collected. Detail in
[architecture.md](architecture.md#10-what-i-would-change-before-production).

---

## If this were a real product

Everything above was built to a take-home's constraints, so it's worth saying what I would
actually do differently with real users and real traffic on it.

The code is the smaller half. What changes is everything around the number. `scoring.py` is
currently a set of constants I tuned against five scenarios I wrote myself, which is fine for a
demo and not fine when the output affects whether someone gets hired. I would want a labelled set
graded by people, agreement measured between those grades and the engine before any of it ships,
and that check re-run on a schedule, because providers update models underneath you and a score
that quietly moved by 0.1 is worse than one that broke loudly. Per-model calibration as well,
since the same five scenarios already produce noticeably different numbers on Gemini, Groq and
Claude.

Cost and latency stop being annoyances and become product constraints. Two model calls per answer
at five to fifteen seconds is tolerable for one person trying a demo and is both a bill and a bad
experience at volume. The analyzer output is identical for the same artifact every time, so that
caches. The rest goes behind a queue with streaming, and I would put a cost ceiling per session on
the per-role telemetry that is already being collected. Sessions move to Redis with a TTL and the
completed records to Postgres, which is a connection-string change rather than a rewrite.

The part I would think hardest about is not technical. A `needs_review` has to reach an actual
person, and anyone this thing judges needs a way to contest the result and be re-examined by a
human, because a wrong verification about someone's capability follows them around. CVs are
personal data, so retention, deletion and where it is stored matter from the first request rather
than after someone asks. And at real stakes people will try to game it, so I would expect to spend
serious time on answer provenance and on what the system should do when it suspects an answer was
written somewhere else, which is a harder problem than any of the ones I solved here.

---

## How I used AI on this

The brief asks, and it seemed inconsistent to be evasive about it while building a system whose
whole purpose is to make AI-assisted work legible.

**Tool:** Claude (Claude Code) as a pair-programming assistant throughout.

**How I used it:** turning the brief into a requirement checklist and tracing every clause to a
file; generating and stress-testing three candidate architectures before committing to one;
drafting boilerplate — Pydantic schemas, the SQLite store, the React components; reviewing my
evaluator prompt for leniency bias; and drafting documentation from my own decision notes.

**What I decided and validated myself:** the decision to keep adaptive control deterministic rather
than delegating it to the model, which is the architectural spine of the whole thing; the
transition table in `policy.py`; separating `score` from `confidence`; the
extract-with-the-model, decide-in-code design for evidence alignment; the scope boundaries in
"Known limitations". I wrote the evaluation scenarios and their expectations by hand, and tuned
every scoring constant against them myself.

**Where it was wrong, and I caught it:**

1. **The first working version never changed topic.** A run of mediocre answers kept the viva
   probing one area for all five questions, because only a *strong* answer triggered a pivot.
   Coverage never grew, which silently capped confidence, and "capability verified" meant one
   corner of the artifact. I found it reading a real transcript, not from a failing test — the
   tests passed, because they tested the transitions I had thought of. Fixed with an explicit
   topic budget, and there is now a test for it.
2. **The first confidence formula averaged answer substance over answered turns only.** Two wordy
   answers could hide three silences, so abandoning a session barely moved the number — which
   defeats the entire point of having a separate confidence. Now averaged over all turns.
3. **An early draft let the model return `artifact_support` on each claim.** Convenient, and
   completely wrong: it handed the central graded decision straight back to the model. The field is
   now absent from the schema the model fills in.
4. **Every provider error was mapped to "timeout".** Found the first time I ran with a real API
   key: the key was valid but the account had no credit, so every call 429'd, every role fell back
   to a template, and the app looked completely healthy while producing generic questions. A
   billing failure is not a transient failure — it is an operator problem that silence hides. Now
   classified (`LLMUnavailable` vs `LLMTimeout`), logged with its cause, checked once at startup,
   and surfaced as `status: degraded` on `/api/health`. Six tests cover the classification.
5. **Running against real models found six more, and one of them was in my own test harness.**
   The offline suite passed 138 tests while the evaluator was extracting `endpoint`, `rows`,
   `user_id`, `401` and `12ms` as "technologies" — producing 32 false discrepancies for a
   completely truthful candidate, which is the worst thing this system can do. The thin-artifact
   refusal turned out to be bypassed whenever the analyzer degraded, so a guarantee I had written
   about held only on the happy path. And a real grader scored a *perfect* answer 0.00 —
   correctly, because my harness fed scripted answers in list order to an interviewer that adapts,
   so it was answering a question it had not been asked. The engine was right and my test was
   wrong. Full write-up in [evaluation.md](evaluation.md); all seven have regression tests now.

The pattern across all of them: AI-assisted code was fast and structurally plausible, and the
errors it introduced were the ones that look right and are wrong in a way only a real transcript
or a deliberate test exposes. The offline tests I wrote with it passed the whole time. The parts
I would not delegate are the ones where a subtle error produces a confident wrong answer about a
person.
