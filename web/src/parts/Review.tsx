import type { Review } from "../api";
import { SAID } from "../text";
import { Result, Source } from "./common";

/** How one question went: what was covered, what was wrong, and what to say instead. */
export function ReviewNotes({ turn }: { turn: Review }) {
  const last = turn.rounds.at(-1);
  const mistakes = turn.rounds.flatMap((r) => r.mistakes);
  return (
    <div className="stack wide notes">
      {last?.comment && <p>{last.comment}</p>}
      {mistakes.map((m) => (
        <div className="stack wide mistake" key={m.said + m.evidence.quote}>
          <h3>This was not right</h3>
          <p>
            You said <q>{m.said}</q>. {m.why}
          </p>
          <Source e={m.evidence} />
        </div>
      ))}
      <div className="stack wide">
        <h3>What a good answer covers</h3>
        <ul className="points">
          {turn.points.map((p) => (
            <li key={p.text} className={p.said}>
              <p>{p.text}</p>
              <span className="tag">{SAID[p.said]}</span>
              {p.evidence && <Source e={p.evidence} />}
              {!p.evidence && (p.said === "missed" || p.said === "hinted") && (
                <p className="quiet small">
                  Your files do not settle this. Find out before the day, or say
                  openly that you do not know yet.
                </p>
              )}
            </li>
          ))}
        </ul>
      </div>
      {turn.answer && (
        <div className="stack wide">
          <h3>You could say</h3>
          <p className="speech">{turn.answer}</p>
        </div>
      )}
    </div>
  );
}

export function ReviewFold({ turn, open }: { turn: Review; open?: boolean }) {
  return (
    <details className="turn" open={open}>
      <summary>
        <span className="q">{turn.question}</span>
        <Result value={turn.result} />
      </summary>
      <div className="stack wide">
        {turn.rounds.map((r) => (
          <div className="exchange" key={r.asked}>
            {r.asked !== turn.question && <p className="asked">{r.asked}</p>}
            <p className="mine">{r.said || "I don’t know."}</p>
          </div>
        ))}
        <ReviewNotes turn={turn} />
      </div>
    </details>
  );
}
