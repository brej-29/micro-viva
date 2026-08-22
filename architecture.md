# Architecture

**micro-viva** — an artifact-grounded adaptive verification engine.
Gurukul Code take-home, VERIFY track. See [PROJECT-CHOICE.md](PROJECT-CHOICE.md) for why this
track was chosen.

---

## 1. The one idea

> **The model does language. The code makes decisions.**

Everything below is a consequence of that sentence. The brief asks, in its discussion list, *"How
do you prevent the LLM from becoming the entire decision engine?"* — so rather than answering it
in prose, the separation is enforced structurally and checked by a test.

| Job | Who does it | Why |
|---|---|---|
| Read a CV and pull out the examinable projects | LLM | Reading intent out of prose is a language task |
| Read an artifact and name its technical areas | LLM | Ditto |
| Decide which area to ask about next, and how hard | **`policy.py`** | Must be reproducible, testable and explainable |
| Turn that decision into an English question | LLM | Wording is a language task |
| Judge how good an answer was | LLM | Judging prose against a rubric is a language task |
| Extract the discrete claims an answer makes | LLM | Ditto |
| Decide whether the artifact supports those claims | **`alignment.py`** | A matching decision, not a language one |
| Compute score, confidence and recommendation | **`scoring.py`** | Numbers that affect a person must be auditable |
| Write the narrative explanation | LLM | The only prose in the output |

The three bolded modules are pure functions: no I/O, no clock, no network, and **no import of the
LLM layer, LangGraph or the database**. `tests/test_boundaries.py` parses their ASTs and fails the
build if that ever stops being true. The boundary is a test, not a convention, because the easiest
way for a system like this to rot is for one `if` that wants a model's opinion to drift into the
policy.

---

## 2. System diagram

```
                         React (Vite + TypeScript)
              ArtifactPicker  →  VivaSession  →  ResultReport
                                   │
                     3 REST calls  │  session id in the path
                                   ▼
┌──────────────────────────────────────────────────────────────────────────┐
│ FastAPI  (main.py — thin: HTTP ↔ Engine, no business logic)              │
│    POST /api/viva/start                                                  │
│    POST /api/viva/{session_id}/answer                                    │
│    GET  /api/viva/{session_id}/result                                    │
│                            │                                             │
│                    orchestrator.py                                       │
│         invoke / resume the graph, persist domain records                │
│                            │                                             │
│  ┌─────────────────────────▼──────────────────────────┐                  │
│  │ graph.py — LangGraph StateGraph                    │                  │
│  │                                                    │                  │
│  │  START → analyze → decide ─┬─► ask → wait ─► evaluate ─┐              │
│  │                            │                           │              │
│  │                            │   ◄───────────────────────┘              │
│  │                            └─► finalize → END                         │
│  └───┬───────────────────┬──────────────────┬───────────┘                │
│      │                   │                  │                            │
│      ▼                   ▼                  ▼                            │
│  ┌─────────────┐   ┌──────────────┐   ┌──────────────────┐               │
│  │ PURE        │   │ llm/roles.py │   │ store.py         │               │
│  │ policy.py   │   │ 4 roles      │   │ SQLite           │               │
│  │ scoring.py  │   │              │   │ artifacts,       │               │
│  │ alignment.py│   └──────┬───────┘   │ sessions,        │               │
│  │             │          │           │ results          │               │
│  │ no I/O      │          ▼           └──────────────────┘               │
│  │ no LLM      │   ┌──────────────────────────────┐                      │
│  └─────────────┘   │ llm/client.py                │                      │
│                    │ prompt → parse → Pydantic    │                      │
│                    │ → repair retry → degrade     │                      │
│                    └──────┬───────────────────────┘                      │
└───────────────────────────┼──────────────────────────────────────────────┘
                            ▼
        Gemini · Groq · Anthropic · FakeLLM (offline)
        one Protocol, selected by env var, with an ordered fallback chain
```

---

## 3. Why LangGraph — and what deliberately stays outside it

I want to be direct about this, because "used an agent framework" is easy to do for the wrong
reasons.

**It is load-bearing here.** A micro-viva is a *human-in-the-loop workflow*. The graph generates a
question, then has to stop mid-execution and wait an unbounded amount of wall-clock time for an
answer that arrives on a **different HTTP request** — possibly after a server restart — and then
resume with its full state intact. That is exactly `interrupt()` plus a checkpointer. Building it
by hand means building resumable continuations and a state store, which is real work to get right
and nothing to do with the problem being solved.

```python
def wait(state):                       # this node's entire body
    answer = interrupt({...})          # graph suspends here; checkpoint written
    return {"_answer": answer}         # resumes here on Command(resume=text)
```

`ask` and `wait` are separate nodes on purpose: a node containing an `interrupt` re-executes from
the top when resumed, so putting question generation in the same node would fire a second LLM call
on every resume.

**What stays outside it:**

- **The decisions.** The conditional edge out of `decide` is one line that reads a verdict
  `policy.next_action()` already produced. No branching logic lives in an edge function.
- **The model calls.** Nodes call our own `llm/client.py`. Nothing goes through a LangChain chat
  model, so `with_structured_output` and friends are not in the picture and swapping provider
  touches one adapter and zero graph code.
- **The numbers.** `finalize` calls `scoring.py`. The graph moves data; it does not judge.

**What I would use it for that I did not:** streaming, parallel fan-out across several evaluator
roles, and time-travel debugging of a session. All out of scope here.

---

## 4. The adaptive policy

`policy.next_action(state, last_evaluation, last_alignment) → QuestionSpec | Terminate`

A pure function. One test per row below, in `tests/test_policy.py`.

| Condition | Mode | Difficulty |
|---|---|---|
| a stopping condition is met | `Terminate` | — |
| first question of the session | `PIVOT` | 2 |
| a claim was not found in the artifact | `CHALLENGE` | unchanged |
| no answer / "I don't know" | `CLARIFY` | −1 |
| … already clarified on this topic | `PIVOT` | −1 |
| topic budget spent, untested areas remain | `PIVOT` | ±1 by last answer |
| strong answer (≥ 0.66) | `ESCALATE` | +1 |
| strong answer already at L5 | `PIVOT` | unchanged |
| partial answer (0.40–0.65) | `PROBE` their own phrase | unchanged |
| weak answer (< 0.40) | `CLARIFY` | −1 |
| … already clarified on this topic | `PIVOT` | −1 |

Design notes worth defending:

- **The opening question is L2, not L1.** The brief opens by contrasting *"What is FastAPI?"* with
  a real question. L1 is reachable only by dropping down to it after a weak answer — it is not an
  entry point.
- **`CHALLENGE` outranks answer quality.** A fluent, well-reasoned answer describing something
  that is not in the artifact is precisely the case worth interrupting the flow for.
- **The topic budget exists because of a bug I hit.** Without it, a run of mediocre answers kept
  the viva `PROBE`-ing one area for all five questions. Coverage never grew, which silently capped
  confidence, and the "capability verified" was one corner of the artifact. Two turns per topic,
  then move on regardless of how they did.
- **One clarifier, then move on.** Interrogating someone who has said they don't know is neither
  humane nor informative.
- **Every `QuestionSpec` carries a `reason` string**, and the UI shows it. Adaptivity nobody can
  see is indistinguishable from five pre-generated questions.

`QuestionSpec` also carries an `anchor` — a verbatim span from the candidate's previous answer —
which is the mechanism behind the brief's requirement that at least one question depend on the
previous answer.

---

## 5. Evidence alignment

The brief calls this *"a central part of the challenge."* The split:

```
model  →  "here are the discrete claims this answer makes, and the technologies each one names"
code   →  "here is which of those the artifact actually contains"
```

Asking the model *"is this claim supported?"* would be a vibe check — non-reproducible, and it
hands the graded decision to the thing being graded.

**The cascade** (`alignment.py`):

```
entity → 1. exact match against the artifact index      → direct    (method: exact)
         2. alias table (postgres ≈ postgresql ≈ pg)    → direct    (method: alias)
         3. embedding similarity ≥ threshold [optional] → indirect  (method: semantic + score)
         4. nothing matched                             → not_found → discrepancy
```

Three properties keep it honest:

1. **Every match records which tier matched it and at what score.** "Why did it accept that?"
   always has an answer.
2. **A semantic match is `indirect`, never `direct`.** Weaker evidence stays visible rather than
   being laundered into a confident match. Tier 3 can only ever *rescue* a would-be false
   positive; it can never create a discrepancy. It is off by default (`ALIGNMENT_SEMANTIC`) and
   degrades to tiers 1–2 on any failure.
3. **A claim naming no technology is `indirect`, not `not_found`.** Otherwise every piece of
   ordinary reasoning would be flagged as a discrepancy.

And the framing matters as much as the mechanism: an unmatched entity produces **`needs_review`**,
not an accusation. A real candidate can legitimately mention something a one-paragraph artifact
summary omitted. The system flags it for a human; it does not call anyone a liar.

---

## 6. Score and confidence are different numbers

This is the design decision I would most want to be asked about.

```
score      = Σ(answer_quality × difficulty_weight) / Σ(difficulty_weight)

confidence = f(answers given / questions planned,
               topic coverage,
               artifact detail sufficiency,
               answer substance)
             − penalties for degraded turns and failed evaluations
```

**They share no inputs except the turn list, and answer quality never enters confidence.**

Why it matters: a candidate who gives three excellent answers and then abandons the session should
get a **high score with low confidence**. A system that cannot express that has only one way to
describe a thin viva — as a bad one — which is how you manufacture certainty from weak evidence,
the thing the brief explicitly forbids. `tests/test_scoring.py` pins exactly this case.

Two more consequences:

- **Unanswered and ungradeable turns are excluded from the score, not scored zero.** Not answering
  is different from answering badly. The cost lands on confidence, which is where it belongs.
- **`recommendation` reads both numbers.** A 0.9 score at 0.3 confidence is
  `insufficient_evidence`, not a pass. Discrepancies force `needs_review` regardless of score.

**Honest limitation:** these constants are a reasoned heuristic calibrated against five
hand-written scenarios. They are *not* validated against human raters. Before anyone's career
depended on this number, that is the first thing I would fix — see §10.

---

## 7. Reliability

We prompt-and-parse rather than using a provider's native JSON-schema mode (a portability choice —
see §9). The consequence is that malformed output is a **real, observed failure mode**, so the
repair path is live code rather than a contrived test case.

```
LLM call → extract JSON (fences, prose) → Pydantic
                                            │ invalid
                                            ▼
                        repair retry, once, with the validation error fed back
                                            │ still invalid
                                            ▼
                              the calling role degrades (below)
```

One repair retry, not three: a second retry on a 6-second call is a 20-second hang and almost
never succeeds when the first didn't.

Each role degrades differently, because "handled" has to mean more than "returned a 500":

| Role fails | What happens |
|---|---|
| Analyzer | Areas derived from the declared skill list. Marked degraded, `detail_sufficiency` set conservatively. |
| Question generator | A templated question built from the topic and difficulty. Still artifact-scoped, just not artifact-worded. The viva continues; the turn is flagged in the UI. |
| Answer evaluator | Turn marked `failed`. **Excluded from the score** — no number is invented for a turn we could not grade. |
| Reporter | The explanation is templated from the numbers that were already computed. |

**Transient vs permanent.** Degrading is right; degrading *silently* is not. A timeout or a 503
is transient and quiet fallback is correct. A bad key, an unknown model id or an exhausted billing
account is an operator problem, and hiding it behind the same fallback means a broken deployment
looks healthy while serving nothing but templates. Those raise `LLMUnavailable` instead of
`LLMTimeout`, are logged with their cause, and are checked once at startup so `/api/health` reports
`degraded` with the reason rather than `ok`.

(This distinction exists because the first real-key run hit it: a valid key on an account with no
credit produced a perfectly plausible-looking viva built entirely from fallbacks.)

**The through-line: the system is allowed to know less; it is never allowed to make things up.**
Every degradation reduces `confidence`, and `confidence` is a first-class output — so reliability
failures surface in the result rather than hiding in it.

Empty answers and "I don't know" are caught *before* the model call: they are a `no_answer` state,
not a grading problem, and they save a round trip.

**Prompt injection.** The candidate's answer is untrusted input that goes into a prompt. It is
wrapped in explicit delimiters with an instruction that its contents are data to be graded, never
commands — and an attempt to instruct the grader is recorded in `vague_spans` rather than obeyed.
Tested in `tests/test_llm_client.py`.

---

## 8. Data model and persistence

**Two stores, one file, different jobs:**

- **LangGraph's `SqliteSaver`** owns *in-flight* state — the paused continuation of a viva waiting
  for an answer, keyed by `thread_id == session_id`.
- **`store.py`** owns *durable domain records* — artifacts, session metadata, completed results.
  Those need to be queryable by something other than a thread id.

```sql
artifacts(id, title, description, skills, repository_url, files, ai_usage_mode)
sessions (id, artifact_id, status, created_at, completed_at,
          questions_asked, difficulty, model_version, transcript)
results  (session_id, score, confidence, alignment, max_difficulty,
          recommendation, payload, created_at)
```

Graph state is stored as **plain JSON-able dicts, not Pydantic instances**, and domain models are
rehydrated at node boundaries. Pydantic objects do round-trip through the checkpointer, but doing
so couples every persisted session to the import path of a class that might later move, and the
library warns that unregistered types will eventually be rejected. Making the serialisation
boundary explicit costs a few `model_validate` calls and removes both problems.

**Every stored result carries `model_version` and `prompt_versions`**, so any verification record
traces back to the exact prompt and model that produced it.

---

## 9. Choices, with their costs

| Choice | Why | What it costs |
|---|---|---|
| Gemini as default provider | Free tier covers a take-home; fast, which matters at two calls per answer | Judge quality below the frontier models — in production I would put the evaluator role on Claude or GPT and keep the cheap tier for wording |
| Prompt-and-parse, not native schema mode | Provider portability: swapping models touches one adapter | Higher malformed rate — which is why the repair path is real code (§7) |
| Per-role model routing within one provider | The evaluator needs a stronger model than the question-wordsmith | Cross-provider routing would need a second key; deferred to config |
| SQLite | Zero setup for a reviewer; a real schema to document | Single-writer. Production: Redis for sessions, Postgres for records — a connection-string change |
| Four narrow roles, not one prompt | Different failure modes, schemas and quality needs; one failing degrades one thing | Two model calls per submitted answer (~3–6s) |
| No streaming | Adds real complexity to the answer-submit path for a UX gain | The wait is visible; streaming the question text is the cheap win I would add first |
| Hand-written TS types | Three endpoints do not justify codegen in the build | They can drift from the Pydantic models; codegen once the surface grows |

**Not built, deliberately:** authentication, RAG over documentation, AST analysis of real source
files, repository fetching, anti-cheating / answer-provenance detection, question-difficulty
calibration against a population, i18n, frontend tests.

---

## 10. What I would change before production

1. **Validate the scoring model against humans.** Everything else here is engineering; this is the
   only part that is currently an assertion. A labelled set, inter-rater agreement, per-difficulty
   calibration curves. Until that exists, `confidence` is doing a lot of load-bearing work.
2. **Address LLM-judge bias.** Single-judge scoring is known to be lenient and verbosity-biased.
   Rubric anchoring and negative examples are a mitigation, not a fix. Next steps: an ensemble or
   a second judge on disagreement, and tracking score distribution drift over time.
3. **Sessions to Redis with a TTL, records to Postgres.** Ephemeral and durable data have
   different lifecycles and are in one file today for setup convenience.
4. **Async LLM calls behind a queue**, so a slow provider does not hold an HTTP connection open.
5. **Question-quality measurement.** Right now it is schema validation plus human review of five
   scenarios. What it should be: discriminative power — do strong and weak candidates actually
   score differently on this question? A question everyone answers identically is testing nothing.
6. **Run each eval scenario N times and assert on the median**, rather than a single run against
   bands. The current approach is the honest cheap version; it is not the correct one.
7. **Rate limiting and cost budgets per session**, with the per-role telemetry already collected in
   `CallLog` wired to a real meter.

---

## 11. Where things live

```
backend/app/
  main.py          FastAPI routes — thin
  orchestrator.py  graph invoke/resume ↔ SQLite
  graph.py         LangGraph state machine
  policy.py        ★ adaptive decisions   (pure)
  scoring.py       ★ score & confidence   (pure)
  alignment.py     ★ claim → artifact     (pure)
  models.py        Pydantic domain + API schemas (the trust boundary)
  prompts.py       versioned templates
  store.py         SQLite persistence
  settings.py      env config, per-role model routing
  seed.py          four demo artifacts
  llm/
    client.py      parse → validate → repair → raise
    roles.py       the four roles and how each one degrades
    gemini.py      provider adapter
    fake.py        scripted + heuristic offline double
    semantic.py    optional alignment tier 3
tests/             171 tests, all offline
eval/              five scenarios + the runner that checks them
```
