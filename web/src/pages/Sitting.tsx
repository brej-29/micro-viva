import { useEffect, useRef, useState } from "react";
import { useLocation } from "wouter";
import { type Marked, type Question, type Viva, type WrittenQuestion, api } from "../api";
import { Choices } from "../parts/Choices";
import { Listing } from "../parts/Listing";
import { Problem, Waiting, useAction, useLoad, useTitle } from "../parts/common";
import { clock } from "../text";

/** Counts down from what the server says is left. The server is the one that enforces it. */
function useCountdown(question: Question | null, onEnd: () => void) {
  const [left, setLeft] = useState(question?.seconds_left ?? question?.seconds ?? 0);
  const end = useRef(onEnd);
  useEffect(() => {
    end.current = onEnd;
  });
  useEffect(() => {
    if (!question?.seconds) return;
    const deadline = performance.now() + (question.seconds_left ?? question.seconds) * 1000;
    const tick = () => {
      const s = (deadline - performance.now()) / 1000;
      setLeft(Math.max(0, s));
      if (s <= 0) {
        clearInterval(timer);
        end.current();
      }
    };
    const timer = setInterval(tick, 250);
    tick();
    return () => clearInterval(timer);
  }, [question]);
  return question?.seconds ? left : null;
}

export function Sitting({ id }: { id: string }) {
  const first = useLoad(() => api.viva(id), id);
  const [now, setNow] = useState<Viva | null>(null);
  const [, go] = useLocation();
  const { busy, error, run } = useAction();
  const viva = now ?? first.data ?? null;
  const label = first.data?.label;
  useTitle(label ?? "");

  const done = viva?.status === "done" && !viva.marked;
  useEffect(() => {
    if (done && viva && !viva.exam) go(`/viva/${id}/report`, { replace: true });
  }, [done, viva, id, go]);

  if (!viva) return <Waiting error={first.error} what="your questions" />;

  const next = () => run(async () => setNow(await api.next(id)));

  if (viva.status === "done") return viva.exam ? <Finished id={id} code={viva.exam} /> : null;
  if (viva.status === "written" && viva.written) {
    return (
      <WrittenStep
        question={viva.written}
        busy={busy}
        error={error}
        onSend={(text) => run(async () => setNow(await api.write(id, text)))}
      />
    );
  }
  if (!viva.question) {
    return (
      <div className="stack">
        <h1>
          {viva.answered ? "Carry on where you left off" : `Ready to be asked about ${label}?`}
        </h1>
        <p>
          {viva.answered
            ? `You have answered ${viva.answered} so far.`
            : `There are up to ${viva.limit} questions. If you don’t know one, say so: it costs no more than a wrong guess.`}
        </p>
        <button className="button main" onClick={next} disabled={busy}>
          {viva.answered ? "Next question" : "Show the first question"}
        </button>
        <Problem>{error}</Problem>
      </div>
    );
  }
  return (
    <Ask
      key={viva.question.number}
      question={viva.question}
      busy={busy}
      error={error}
      onAnswer={async (choice) => {
        let marked: Marked | null = null;
        await run(async () => {
          const after = await api.answer(id, viva.question!.number, choice);
          marked = after.marked;
          // An exam moves straight on. Practice stops to show the answer first.
          if (!marked) setNow(await api.next(id));
        });
        return marked;
      }}
      onNext={next}
    />
  );
}

function Ask(p: {
  question: Question;
  busy: boolean;
  error: string | null;
  onAnswer: (choice: number | null) => Promise<Marked | null>;
  onNext: () => void;
}) {
  const q = p.question;
  const [picked, setPicked] = useState<number | null>(null);
  const [marked, setMarked] = useState<Marked | null>(null);
  const form = useRef<HTMLFormElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const outcome = useRef<HTMLHeadingElement>(null);
  const lines = q.kind === "altered_line";

  const send = async (choice: number | null) => {
    const m = await p.onAnswer(choice);
    if (m) setMarked(m);
  };
  const left = useCountdown(marked ? null : q, () => send(picked));

  useEffect(() => {
    heading.current?.focus();
  }, []);
  useEffect(() => {
    if (marked) outcome.current?.focus();
  }, [marked]);

  // Number keys pick a choice and Enter moves on, wherever the focus happens to be.
  useEffect(() => {
    const press = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
      const n = Number(e.key) - 1;
      if (!lines && !marked && n >= 0 && n < q.choices.length) setPicked(n);
      const onControl = (e.target as Element).closest?.("button, a, input");
      if (e.key === "Enter" && !onControl) form.current?.requestSubmit();
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, [lines, marked, q]);

  const wrongLine = marked && !marked.correct && lines ? marked.choice : null;
  const code = q.code && marked && q.blank !== null ? fill(q, marked) : q.code;

  return (
    <form
      ref={form}
      className="ask stack wide"
      style={{ gap: "1.4rem" }}
      onSubmit={(e) => {
        e.preventDefault();
        if (marked) p.onNext();
        else if (picked !== null) send(picked);
      }}
    >
      <div className="stack wide" style={{ gap: "0.5rem" }}>
        <div className="where-you-are">
          <span>
            Question {q.number} <span className="quiet">of up to {q.limit}</span>
          </span>
          {left !== null && (
            <span className={`timer${left < 15 ? " late" : ""}`} role="timer">
              {clock(left)}
            </span>
          )}
        </div>
        <div className="progress" aria-hidden="true">
          {Array.from({ length: q.limit }, (_, i) => (
            <i key={i} className={i < q.number ? "on" : undefined} />
          ))}
        </div>
      </div>

      <h1
        ref={heading}
        tabIndex={-1}
        style={{ outline: "none", fontSize: "clamp(1.4rem, 3.4vw, 1.9rem)" }}
      >
        <Prompt text={q.prompt} />
      </h1>

      <div className={code && !lines ? "beside" : "stack wide"}>
        {code && (
          <Listing
            code={code}
            start={q.code_start}
            language={q.language}
            path={q.path}
            blank={q.blank}
            selectable={q.selectable}
            selected={picked}
            onSelect={lines && !marked ? setPicked : undefined}
            circle={marked ? (lines ? marked.answer : q.blank) : null}
            original={marked && lines ? marked.original_line : null}
            wrong={wrongLine}
          />
        )}
        {!lines && (
          <Choices
            choices={q.choices}
            selected={marked ? marked.choice : picked}
            onSelect={setPicked}
            answer={marked?.answer}
          />
        )}
      </div>

      {marked && (
        <div className="outcome stack" style={{ gap: "0.4rem" }}>
          <h2
            ref={outcome}
            tabIndex={-1}
            style={{ outline: "none" }}
            className={marked.correct ? "yes" : "no"}
          >
            {marked.correct
              ? "Right"
              : marked.timed_out
                ? "Out of time"
                : marked.choice === null
                  ? "Here is the answer"
                  : "Not that one"}
          </h2>
          <p>
            <Prompt text={marked.explanation} />
          </p>
        </div>
      )}
      <div className="sticky row">
        {marked ? (
          <button className="button main" disabled={p.busy}>
            {q.number >= q.limit ? "Finish" : "Next question"}
          </button>
        ) : (
          <>
            <button className="button main" disabled={p.busy || picked === null}>
              {picked === null
                ? lines
                  ? "Pick a line"
                  : "Pick an answer"
                : lines
                  ? `Answer: line ${picked}`
                  : "Answer"}
            </button>
            <button
              type="button"
              className="button plain"
              disabled={p.busy}
              onClick={() => send(null)}
            >
              I don’t know
            </button>
          </>
        )}
        <Problem>{p.error}</Problem>
      </div>
    </form>
  );
}

/** Put the missing line back so it can be circled in place. */
export function fill(
  q: { code: string[] | null; code_start: number; blank: number | null },
  m: { original_line: string | null },
) {
  const at = q.blank! - q.code_start;
  const code = [...q.code!];
  const near = code.slice(at + 1).find((r) => r.trim()) ?? code[at - 1] ?? "";
  code[at] = " ".repeat(near.length - near.trimStart().length) + (m.original_line ?? "");
  return code;
}

/** Text with `code` in backticks. */
export function Prompt({ text }: { text: string }) {
  return text
    .split(/(`[^`]+`)/)
    .map((part, i) =>
      part.length > 2 && part.startsWith("`") ? <code key={i}>{part.slice(1, -1)}</code> : part,
    );
}

function WrittenStep(p: {
  question: WrittenQuestion;
  busy: boolean;
  error: string | null;
  onSend: (text: string | null) => void;
}) {
  const q = p.question;
  const [text, setText] = useState("");
  return (
    <form
      className="stack wide"
      style={{ gap: "1.4rem" }}
      onSubmit={(e) => {
        e.preventDefault();
        p.onSend(text);
      }}
    >
      <div className="stack">
        <p className="quiet">Last one, in your own words. It does not change your score.</p>
        <h1 style={{ fontSize: "clamp(1.4rem, 3.4vw, 1.9rem)" }}>
          <Prompt text={q.prompt} />
        </h1>
        <p>
          Line {q.line} goes from <code>{q.before}</code> to <code>{q.after}</code>
        </p>
      </div>
      <Listing
        code={q.code}
        start={q.code_start}
        language={q.language}
        path={q.path}
        circle={q.line}
      />
      <div className="field" style={{ maxWidth: "none" }}>
        <label htmlFor="answer">Your answer</label>
        <textarea
          id="answer"
          maxLength={4000}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </div>
      <div className="row">
        <button className="button main" disabled={p.busy || !text.trim()}>
          {p.busy ? "Sending…" : "Send answer"}
        </button>
        <button
          type="button"
          className="button plain"
          disabled={p.busy}
          onClick={() => p.onSend(null)}
        >
          Skip this
        </button>
      </div>
      <Problem>{p.error}</Problem>
    </form>
  );
}

function Finished({ id, code }: { id: string; code: string }) {
  const { data: exam } = useLoad(() => api.exam(code), code);
  return (
    <div className="stack">
      <h1>You’re done</h1>
      <p>Your answers are saved and your examiner can see them. You can close this page.</p>
      {exam?.show_report && (
        <a className="button" href={`/viva/${id}/report`}>
          See your report
        </a>
      )}
    </div>
  );
}
