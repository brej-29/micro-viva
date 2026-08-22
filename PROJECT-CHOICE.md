# Project Selection — VERIFY (Micro-Viva Verification Engine)

**Selected track:** Option 2 — VERIFY
**Not selected:** Option 1 — PROVE

I read both briefs in full before choosing. This note explains the reasoning, because the choice
itself was an engineering decision and I'd rather show the working than just state the outcome.

---

## 1. Why VERIFY — the product reasoning

**VERIFY is the harder half of the problem, and the half that carries the trust.**

PROVE and VERIFY solve two different questions:

- PROVE asks *"what evidence can this person show?"*
- VERIFY asks *"how much should we believe it?"*

Everything downstream of a career-evidence platform — an employer trusting a profile, a
recommendation being worth acting on — rests on the second question. PROVE's output is only as
valuable as VERIFY's ability to stand behind it. A structured evidence record that nobody has
tested is a nicely formatted claim.

That's also why VERIFY is technically harder, and I chose it partly for that reason:

**PROVE is a pipeline. VERIFY is a control loop.**
PROVE runs input → extract → score → render, statelessly. Every stage is a pure function of the
one before it. VERIFY has to hold state across turns, decide what to do next based on what just
happened, and be defensible about *why* it made each decision. The engineering surface —
statefulness, adaptive control, uncertainty representation, evaluation of a non-deterministic
system — is substantially larger, and those are the problems I wanted to spend the time on.

**VERIFY forces the LLM into its proper place.**
In a pipeline, it's possible to let the model do most of the work and still produce something
that looks correct. In an adaptive verification loop, that approach collapses immediately: if
the model decides what to ask next, the system's behaviour can't be reproduced, tested, or
explained, and the scores it emits can't be justified to anyone. Building VERIFY meant I had to
draw a hard line between *language tasks* (which go to the model) and *decisions* (which stay in
code). That line is the main architectural idea in this repository, and it's the thing I'd want
to be asked about.

**Evidence alignment is the most interesting problem in either brief.**
Detecting that a candidate has described a technology that appears nowhere in their own artifact
— and treating that as a signal that needs review, not an accusation — is a genuinely subtle
piece of product design as well as engineering. It's the mechanism that makes a micro-viva
different from a chatbot asking interview questions, and it's what I built the deterministic
core around.

**Verification is where an evidence platform is most exposed.**
A weak PROVE implementation produces a mediocre summary. A weak VERIFY implementation produces
*false confidence* about a real person's capability — which is worse than no signal at all. That
asymmetry is why this system is built to be able to say "insufficient evidence" and to lower its
own confidence whenever anything degrades, rather than always producing a clean number.

**On the relationship between the two:** VERIFY consumes an artifact, and PROVE produces one. I
deliberately shaped this system's artifact input to match the proof-artifact structure described
in Option 1 (title, context, contribution, tools, skills demonstrated, evidence, AI usage), so
the two tracks compose rather than sit side by side.

---

## 2. Why VERIFY — the personal reasoning

**It is continuous with the problem I have already spent the most time on.**

The system I would most want to walk through is a production RAG backend: an 8-node LangGraph
pipeline with conditional routing, a *bounded* corrective-retrieval loop, and a faithfulness check
that runs before a generated answer reaches the user. Its job, stated plainly, is to decide whether
a claim is supported by the evidence actually retrieved — and to abstain rather than answer when it
is not.

VERIFY is the same problem pointed at a person instead of a document. Evidence alignment here is
faithfulness checking there. The refusal to run on a too-thin artifact is the deterministic
abstention I already built once. The separation between `score` and `confidence` comes from the
same instinct as making the retrieval gate two-threshold rather than one. I did not pick the
unfamiliar option; I picked the one where I had opinions worth defending.

**The habit I brought across matters more than the overlap.**
On that RAG project I built a deterministic eval harness — recall@k, MRR, nDCG@k as pure functions
over a hand-labelled golden set — and used it to A/B-test a reranker I had already added and wanted
to keep. It measured net-negative (nDCG@3 −0.057), so I removed it. Deciding on the data rather
than on the assumption is the part I would want to be judged on, and it is why `evaluation.md` in
this repository reports two scenarios that still fail rather than bands widened until they passed.

**Where I am genuinely weaker, stated plainly.**
I flagged this in my application and it has not changed: my full-stack work has been backend-heavy,
and I do not have production React/TypeScript experience. The frontend here is real, tested by hand
across breakpoints, and deliberately unambitious — the engineering weight of this submission is in
`policy.py`, `alignment.py`, `scoring.py` and the evaluation harness, and I would rather say so than
have you discover it.

**Why not PROVE.**
PROVE is a stateless pipeline: input, extract, score, render. I could have delivered it with high
confidence and it would have demonstrated less. VERIFY forced the decisions I actually wanted to
make — multi-turn state, an adaptive control policy that has to be explainable, and the problem of
evaluating a system whose output is not deterministic.

**It is the problem I found interesting enough to over-invest in.**
The brief targets 4–6 hours; I spent longer. The extra time went almost entirely into the
deterministic adaptive policy and the evaluation harness — and into the nine defects that only
surfaced once I ran the thing against real models rather than against my own test double. Those are
written up in full, including the one where my *harness* was wrong and the engine was right.

**What I would want to be judged on.**
Not feature count. Three things: the enforced separation between what the model decides and what the
code decides; that `score` and `confidence` are computed from different inputs, so the system can be
right without being sure; and the evaluation harness, which is the only reason I can make any claim
about whether this works at all.

---

## 3. What I chose not to do, and why

Choosing VERIFY also meant explicitly declining several things that would have been easy to add
and would have made the submission look larger without making it better — streaming, RAG over
documentation, AST analysis of real source files, repository fetching. They are listed with
reasoning under "Known limitations" in the README.

The one choice I would most expect to be challenged on is LangGraph. I used it, and
`architecture.md` argues both halves: why it is load-bearing here rather than decorative (a viva
pauses mid-execution and resumes on a later HTTP request, which is a checkpointed interrupt), and
what deliberately stays outside it — every branching decision, every model call and every number.

---

*Detailed architecture: `architecture.md` · Evaluation methodology and results: `evaluation.md`
· Setup: `README.md`*
