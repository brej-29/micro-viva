import { useEffect, useState } from "react";

/**
 * Staged progress for the long calls.
 *
 * A viva turn is two sequential model calls plus a matching pass, which is five to fifteen
 * seconds — long enough that a static spinner reads as "hung". The stages below are the actual
 * pipeline, in order, so the text is informative rather than decorative theatre.
 *
 * They advance on a timer because the backend returns one response for the whole turn rather
 * than streaming progress. That is an honest limitation, not a pretence: the stages are real and
 * in the right order, but the timing is indicative. Streaming per-stage events is the fix, and it
 * is on the production list.
 */
export function StagedProgress({
  stages,
  intervalMs = 2600,
}: {
  stages: string[];
  intervalMs?: number;
}) {
  const [i, setI] = useState(0);

  useEffect(() => {
    setI(0);
    // Hold on the last stage rather than looping: looping suggests it restarted.
    const t = setInterval(
      () => setI((n) => (n < stages.length - 1 ? n + 1 : n)),
      intervalMs,
    );
    return () => clearInterval(t);
  }, [stages, intervalMs]);

  return (
    <ol className="space-y-2" aria-live="polite">
      {stages.map((label, n) => {
        const state = n < i ? "done" : n === i ? "active" : "pending";
        return (
          <li
            key={label}
            className={`flex items-center gap-2.5 text-[13px] transition-opacity duration-300 ${
              state === "pending"
                ? "text-[var(--color-fg-faint)] opacity-45"
                : state === "active"
                  ? "text-[var(--color-accent)]"
                  : "text-[var(--color-fg-muted)]"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                state === "done"
                  ? "bg-[var(--color-fg-muted)]"
                  : state === "active"
                    ? "pulse-soft bg-[var(--color-accent)]"
                    : "bg-[var(--color-hairline-strong)]"
              }`}
            />
            {label}
          </li>
        );
      })}
    </ol>
  );
}

/** Stage lists, matching what the backend actually does in each call. */
export const START_STAGES = [
  "Reading the artifact",
  "Working out what can be tested",
  "Choosing where to open",
  "Writing the first question",
];

export const ANSWER_STAGES = [
  "Grading your answer against the rubric",
  "Checking your claims against the artifact",
  "Deciding what to test next",
  "Writing the next question",
];

export const EXTRACT_STAGES = [
  "Reading the document",
  "Finding projects with real substance",
  "Pulling out the stack for each one",
];

/** Content-shaped placeholder. Reserves the space the question will occupy, so the layout does
 *  not jump when it arrives (CLS). */
export function QuestionSkeleton() {
  return (
    <div className="space-y-3" aria-hidden>
      {["92%", "78%", "45%"].map((w, i) => (
        <div
          key={i}
          className="pulse-soft h-6 rounded-sm bg-[var(--color-raised)]"
          style={{ width: w, animationDelay: `${i * 140}ms` }}
        />
      ))}
    </div>
  );
}
