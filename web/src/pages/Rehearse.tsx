import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "wouter";
import { type Answered, type Rehearsal, type Review, api } from "../api";
import { ReviewNotes } from "../parts/Review";
import {
  Dots,
  Problem,
  Result,
  Waiting,
  useAction,
  useLoad,
  useTitle,
} from "../parts/common";
import { useDictation, useReadAloud } from "../voice";

export function RehearsePage({ id }: { id: string }) {
  const { data, error, reload } = useLoad(() => api.rehearsal(id), id);
  const [, go] = useLocation();
  const [review, setReview] = useState<Review | null>(null);
  useTitle(data ? `Practice: ${data.title}` : "Practice");
  const over = data?.done && !review;
  useEffect(() => {
    if (over) go(`/r/${id}/sheet`, { replace: true });
  }, [over, go, id]);
  if (!data || over) return <Waiting error={error} what="your questions" />;

  const q = data.question;
  return (
    <div className="stack wide gap-l rehearse">
      <div className="where">
        <span>
          Question {Math.min(review ? data.at : data.at + 1, data.total)} of{" "}
          {data.total}
        </span>
        <Dots results={data.results} at={data.at} />
        <Link href={`/d/${data.brief}`}>Stop</Link>
      </div>
      {review ? (
        <After
          turn={review}
          last={data.done}
          onNext={() => (data.done ? go(`/r/${id}/sheet`) : setReview(null))}
        />
      ) : (
        q && (
          <Question
            key={`${data.at}.${q.round}`}
            data={data}
            q={q}
            onAnswered={(a) => {
              if (a.turn) setReview(a.turn);
              reload();
            }}
          />
        )
      )}
    </div>
  );
}

function Question(p: {
  data: Rehearsal;
  q: NonNullable<Rehearsal["question"]>;
  onAnswered: (a: Answered) => void;
}) {
  const { data, q } = p;
  const { busy, error, run } = useAction();
  const [text, setText] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const mic = useDictation(setText);
  const aloud = useReadAloud(q.ask);
  useEffect(() => heading.current?.focus(), []);

  const submit = (answer: string | null) => {
    mic.stop();
    void run(async () =>
      p.onAnswered(await api.answer(data.id, data.at, q.round, answer)),
    );
  };
  return (
    <form
      className="stack wide gap-l"
      onSubmit={(e) => {
        e.preventDefault();
        if (text.trim()) submit(text);
        else box.current?.focus();
      }}
    >
      {q.earlier.map((x) => (
        <div className="exchange" key={x.asked}>
          <p className="asked">{x.asked}</p>
          <p className="mine">{x.said}</p>
        </div>
      ))}
      <div className="stack">
        <p className="quiet">
          {q.round > 1 ? `${data.reader} asks back:` : `${data.reader} asks:`}
        </p>
        <h1 className="question" ref={heading} tabIndex={-1}>
          {q.ask}
        </h1>
        {aloud.supported && (
          <label className="check">
            <input
              type="checkbox"
              checked={aloud.on}
              onChange={(e) => aloud.set(e.target.checked)}
            />
            Read questions aloud
          </label>
        )}
      </div>
      <div className="stack wide">
        <label htmlFor="answer">Your answer</label>
        <textarea
          id="answer"
          ref={box}
          value={text}
          maxLength={4000}
          readOnly={busy || mic.listening}
          placeholder={
            mic.listening
              ? "Listening…"
              : "Say it the way you would in the room"
          }
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && text.trim())
              submit(text);
          }}
        />
        <div className="row">
          {mic.supported && (
            <button
              type="button"
              className={`button${mic.listening ? " live" : ""}`}
              aria-pressed={mic.listening}
              disabled={busy}
              onClick={() => (mic.listening ? mic.stop() : mic.start(text))}
            >
              {mic.listening ? "Stop listening" : "Speak your answer"}
            </button>
          )}
          <button className="button main" disabled={busy || !text.trim()}>
            {busy ? "Reading your answer…" : "Send answer"}
          </button>
          <button
            type="button"
            className="link"
            disabled={busy}
            onClick={() => submit(null)}
          >
            I don’t know
          </button>
        </div>
        {mic.supported && (
          <p className="quiet small">
            Your browser turns speech into text. Chrome and Safari may send the
            sound to Google or Apple to do it.
          </p>
        )}
        <Problem>{mic.problem}</Problem>
        <Problem>{error}</Problem>
      </div>
    </form>
  );
}

function After({
  turn,
  last,
  onNext,
}: {
  turn: Review;
  last: boolean;
  onNext: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus();
    window.scrollTo(0, 0);
  }, []);
  return (
    <div className="stack wide">
      <p className="asked">{turn.question}</p>
      <h1 ref={heading} tabIndex={-1}>
        <Result value={turn.result} />
      </h1>
      <ReviewNotes turn={turn} />
      <div className="sticky">
        <button type="button" className="button main" onClick={onNext}>
          {last ? "Finish and see your prep sheet" : "Next question"}
        </button>
      </div>
    </div>
  );
}
