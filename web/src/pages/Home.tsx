import { useState } from "react";
import { Link, useLocation } from "wouter";
import { ImportProject } from "../parts/ImportProject";
import { Listing } from "../parts/Listing";
import { useAbout, useTitle } from "../parts/common";

/* A real function from this project (Limiter.allow in microviva/api.py), slightly shortened, with
   one comparison turned round. */
const CODE = [
  "def allow(self, who, limit, window):",
  '    """Has this visitor any requests left?"""',
  "    now = self.clock()",
  "    hits = self.hits[who]",
  "    while hits and now - hits[0] < window:",
  "        hits.popleft()",
  "    if len(hits) >= limit:",
  "        return False",
  "    hits.append(now)",
  "    return True",
];
const CHANGED = 5;

function TryOne() {
  const [picked, setPicked] = useState<number | null>(null);
  const [marked, setMarked] = useState(false);
  return (
    <section className="stack wide" aria-labelledby="try">
      <h2 id="try">Try one. One line of this function has been changed. Which one?</h2>
      <Listing
        code={CODE}
        start={1}
        language="python"
        selectable={[3, 4, 5, 6, 7, 8, 9, 10]}
        selected={picked}
        onSelect={marked ? undefined : setPicked}
        circle={marked ? CHANGED : null}
        original={marked ? "while hits and now - hits[0] >= window:" : null}
        wrong={marked && picked !== CHANGED ? picked : null}
      />
      <div aria-live="polite">
        {marked ? (
          <div className="stack">
            <p>
              <strong>{picked === CHANGED ? "Right. " : `Not line ${picked}. `}</strong>
              This limits how often someone can call a server. As shown, it throws away recent
              visits and keeps the old ones, so a burst of calls is never stopped.
            </p>
            <p>With your own code, the original line is the one you shipped.</p>
          </div>
        ) : (
          <button className="button" disabled={picked === null} onClick={() => setMarked(true)}>
            {picked === null ? "Pick a line" : `Check line ${picked}`}
          </button>
        )}
      </div>
    </section>
  );
}

const ASKS = [
  [
    "Spot the changed line",
    "One line of your function is altered: a flipped comparison, an off-by-one, a dropped “not”. Find it.",
  ],
  [
    "Fill in the missing line",
    "A line is blanked out. Four versions are offered, and only one is yours.",
  ],
  ["What calls this", "You are about to change what a function returns. Which code depends on it?"],
  ["Name the function", "The body is shown and the name is hidden."],
  ["Which file it lives in", "Do you know your way around the project?"],
  ["Which file uses a package", "Where does that dependency actually get used?"],
];

export function Home() {
  const [, go] = useLocation();
  const about = useAbout().data;
  useTitle("");
  return (
    <div className="stack wide" style={{ gap: "4.5rem" }}>
      <div className="hero">
        <div className="stack" style={{ gap: "1.4rem" }}>
          <h1>Prove you understand the code you ship.</h1>
          <p className="lead">
            Point this at a repository or a pull request. It writes a short exam about that exact
            code and tells you how well you know it. The answers come from the code itself, so no AI
            decides your mark.
          </p>
          <ImportProject onDone={(s) => go(`/prepare/${s.id}`)} />
          {about && (
            <p className="small">
              No project to hand?{" "}
              <Link href={`/prepare/${about.sample.id}`}>Use the code behind this site</Link>. You
              have not read it, so expect to do badly.
            </p>
          )}
        </div>
        <TryOne />
      </div>

      <section className="stack wide">
        <h2>What it asks</h2>
        <dl className="kinds">
          {ASKS.map(([name, what]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd>{what}</dd>
            </div>
          ))}
        </dl>
        <p className="quiet small">Reads Python, JavaScript, TypeScript, Go, Java and Rust.</p>
      </section>

      <div className="two">
        <section className="stack">
          <h2>A score that admits what it doesn’t know</h2>
          <p>
            Ten questions cannot measure anyone exactly. The result is a range, such as 51% to 89%,
            and it narrows as you answer more. Lucky guesses are allowed for. If the answers don’t
            settle it, the report says so.
          </p>
        </section>
        <section className="stack">
          <h2>For a class, a team or a hire</h2>
          <p>
            Set an exam and share one link. Each person is asked about their own project, or
            everyone about the same one. You see every answer next to the code it was about.
          </p>
          <Link className="button" href="/exams/new">
            Set an exam
          </Link>
        </section>
      </div>
    </div>
  );
}
