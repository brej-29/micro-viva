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

I'll be direct about this, since the brief asks for engineering judgement rather than a polished
pitch.

**It's the work I'm deliberately moving toward.**
I currently work as a Java full-stack developer at Accenture, and my machine-learning background
is from formal training — the AWS Machine Learning Engineer Nanodegree and the Oracle Cloud
Infrastructure Data Science Professional certification — rather than from shipping LLM systems in
production. The gap between where I am and the AI engineering roles I'm aiming at isn't
modelling knowledge; it's demonstrated experience designing a *system* around a model:
orchestration, structured outputs, failure handling, and evaluation.

PROVE would have been the safer submission for me. Its shape — form in, pipeline, structured
output, rendered result — is close to backend work I already do every day, and I could have
delivered it with high confidence. VERIFY is further from my current comfort zone in exactly the
directions I want to grow: multi-turn state, adaptive control policy, LLM-as-evaluator, and
evaluating a system whose output isn't deterministic.

Given that this exercise is explicitly about how I approach an ambiguous AI product problem, it
seemed more honest — and more useful to both of us — to pick the one that would actually show
that, rather than the one I could complete most comfortably.

**It's the problem I found interesting enough to over-invest in.**
The brief targets 4–6 hours. I spent longer, and the extra time went almost entirely into two
places: the deterministic adaptive policy and the evaluation harness. Both are documented in
`architecture.md` and `evaluation.md`, including the scenarios where the engine's behaviour
doesn't yet match what I expected it to do.

**What I'd want to be judged on.**
Not the volume of features. The parts I'd point at are: the separation between what the model
decides and what the code decides; the fact that `score` and `confidence` are computed from
different inputs, so the system can be right without being sure; and the evaluation harness,
which is the only reason I can make any claim about whether this works at all.

---

## 3. What I chose not to do, and why

Choosing VERIFY also meant explicitly declining several things that would have been easy to add
and would have made the submission look larger without making it better. These are listed with
reasoning in the "Known limitations" section of the README — most notably the decision to build
the orchestration directly on FastAPI rather than adopting an agent framework, which is argued
in full in `architecture.md`.

---

*Detailed architecture: `architecture.md` · Evaluation methodology and results: `evaluation.md`
· Setup: `README.md`*
