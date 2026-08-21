/**
 * Editorial copy, kept out of the components.
 *
 * The per-artifact notes live here rather than on the backend `Artifact` model on purpose: they
 * are commentary about *this demo* — why a reviewer is being shown this particular project and
 * what to watch the engine do — not properties of an artifact. Putting them in the domain model
 * would mean every user-submitted artifact was expected to carry marketing copy.
 */

export interface ArtifactNote {
  /** One line under the title: what this project is, in plain language. */
  gist: string;
  /** Why this artifact is in the demo set at all. */
  purpose: string;
  /** What the reviewer should watch the engine do. */
  watchFor: string;
  /** Short tag for the card corner. */
  tag: string;
  tone: "neutral" | "accent" | "warn";
}

export const ARTIFACT_NOTES: Record<string, ArtifactNote> = {
  expense_tracker: {
    gist: "A personal finance API with auth, a relational schema and a deployment story.",
    purpose:
      "The straightforward case. It is dense enough to question in five different areas, so the " +
      "engine has real choices to make about what to test and how hard to push.",
    watchFor:
      "Answer well and the difficulty climbs. Answer vaguely and it drops back and asks something " +
      "concrete instead. It never asks the same area more than twice before moving on.",
    tag: "Rich artifact",
    tone: "accent",
  },
  data_pipeline: {
    gist: "A nightly ETL job across 40 stores, with validation, quarantine and a star schema.",
    purpose:
      "A completely different domain from the others. If the questions here are as specific as " +
      "the ones about the API, the engine is reading the artifact rather than pattern-matching a " +
      "web-app template.",
    watchFor:
      "The topics it derives — orchestration, data quality, late-arriving records — appear " +
      "nowhere in the prompts. They come from this description.",
    tag: "Different domain",
    tone: "neutral",
  },
  ai_built_dashboard: {
    gist: "A ticket-clustering dashboard, declared as largely AI-generated and then reworked.",
    purpose:
      "AI use is recorded as provenance, never as a penalty. Declared AI work plus a viva you can " +
      "defend is read as fluency — the ability to direct a tool and still understand the result.",
    watchFor:
      "The final report carries an AI-provenance section. The score is computed by a function that " +
      "does not take an AI-usage argument at all, so the penalty is not merely absent — it is " +
      "unrepresentable.",
    tag: "Provenance case",
    tone: "neutral",
  },
  thin_portfolio: {
    gist: "Two sentences. No stack, no decisions, nothing to examine.",
    purpose:
      "The one that should not work. A demo set where everything succeeds proves nothing, so this " +
      "exists to show the engine declining rather than improvising.",
    watchFor:
      "No questions at all. It returns insufficient_artifact_detail and stops. Asking generic " +
      "questions here would produce a number that means nothing.",
    tag: "Too thin — declines",
    tone: "warn",
  },
};

export const FALLBACK_NOTE: ArtifactNote = {
  gist: "A custom artifact.",
  purpose: "Submitted directly rather than picked from the demo set.",
  watchFor: "Whether the questions are specific to what you actually wrote.",
  tag: "Custom",
  tone: "neutral",
};

export const HOW_IT_WORKS = [
  {
    step: "01",
    label: "Read",
    title: "It reads the artifact first",
    body:
      "Before anything else the engine works out what is actually testable here — which technical " +
      "areas the description supports, and how much substance each one has. If the answer is " +
      "“not much”, it says so and stops.",
  },
  {
    step: "02",
    label: "Decide",
    title: "Code picks the question. The model only words it.",
    body:
      "A pure function maps the session state and your last answer to a topic, a difficulty and a " +
      "mode. The model is handed that decision and asked to turn it into a sentence — it never " +
      "chooses the subject, and it never decides whether you were right.",
  },
  {
    step: "03",
    label: "Check",
    title: "Every claim is matched against the artifact",
    body:
      "The model pulls the technical claims out of your answer. Separate code decides whether the " +
      "artifact supports them. Name something that is not in your own project and it gets flagged " +
      "for review — as a question, not an accusation.",
  },
  {
    step: "04",
    label: "Report",
    title: "Two numbers, not one verdict",
    body:
      "Score is how well you demonstrated the capability. Confidence is how sure we are we " +
      "measured it. They are computed from different inputs, so a short viva can be honest about " +
      "being short instead of calling you weak.",
  },
];

export const MODE_COPY: Record<string, { label: string; blurb: string }> = {
  PIVOT: {
    label: "Opening a new area",
    blurb: "Moving to a part of the artifact that has not been examined yet.",
  },
  PROBE: {
    label: "Drilling into your own words",
    blurb: "The answer was correct but shallow, so the next question quotes it back.",
  },
  ESCALATE: {
    label: "Going harder",
    blurb: "That answer held up, so the difficulty goes up a level.",
  },
  CLARIFY: {
    label: "Easing off",
    blurb: "Dropping a level to find the floor rather than keep pushing.",
  },
  CHALLENGE: {
    label: "Checking a claim",
    blurb: "Something in the answer does not appear in the artifact.",
  },
};

export const RECOMMENDATION_COPY: Record<
  string,
  { label: string; blurb: string; tone: "ok" | "warn" | "risk" | "neutral" }
> = {
  V3_candidate: {
    label: "V3 candidate",
    tone: "ok",
    blurb:
      "Ownership demonstrated at depth, with enough coverage to be confident about it.",
  },
  V2_candidate: {
    label: "V2 candidate",
    tone: "ok",
    blurb:
      "Solid understanding shown, but not yet at the depth or breadth for the top band.",
  },
  needs_review: {
    label: "Needs review",
    tone: "warn",
    blurb:
      "A human should look at this: either the depth was not shown, or a claim did not match the " +
      "artifact.",
  },
  insufficient_evidence: {
    label: "Insufficient evidence",
    tone: "neutral",
    blurb:
      "Not enough was measured to say anything. This is a statement about the viva, not about the " +
      "candidate.",
  },
};

export const DIFFICULTY_COPY: Record<number, string> = {
  1: "Recall",
  2: "Application",
  3: "Design reasoning",
  4: "Trade-offs & failure",
  5: "Edge cases",
};
