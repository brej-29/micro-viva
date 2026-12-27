import { useCallback, useEffect, useState, type ReactNode } from "react";
import {
  ApiError,
  type About,
  type Claim,
  type Evidence,
  type Outcome,
  api,
} from "../api";
import { OUTCOME, VERDICT, list } from "../text";

export function useTitle(title: string) {
  useEffect(() => {
    document.title = title
      ? `${title} · micro-viva`
      : "micro-viva: be ready for the questions";
  }, [title]);
}

/** Load something when `key` changes. */
export function useLoad<T>(load: () => Promise<T>, key: string) {
  const [state, setState] = useState<{ data?: T; error?: string }>({});
  const [round, setRound] = useState(0);
  // `load` is a fresh closure on every render; `key` says when it really differs.
  // oxlint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(load, [key]);
  useEffect(() => {
    let live = true;
    setState((s) => (round ? s : {}));
    run().then(
      (data) => live && setState({ data }),
      (e: Error) => live && setState((s) => ({ ...s, error: e.message })),
    );
    return () => {
      live = false;
    };
  }, [run, round]);
  const reload = useCallback(() => setRound((r) => r + 1), []);
  return { ...state, reload };
}

/** Run one request at a time, keeping its error to show. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      if (!(e instanceof ApiError)) console.error(e);
      setError(
        e instanceof ApiError
          ? e.message
          : "Something went wrong on this page. Reload and try again.",
      );
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run, setError };
}

let aboutOnce: Promise<About> | undefined;
export const useAbout = () =>
  useLoad(() => {
    aboutOnce ??= api.about().catch((e) => {
      aboutOnce = undefined;
      throw e;
    });
    return aboutOnce;
  }, "about");

export const Problem = ({ children }: { children: ReactNode }) =>
  children ? (
    <p className="problem" role="alert">
      {children}
    </p>
  ) : null;

export function Waiting({ error, what }: { error?: string; what: string }) {
  if (!error) return <p className="quiet">Loading {what}…</p>;
  return (
    <div className="stack">
      <h1>That did not load</h1>
      <Problem>{error}</Problem>
      <a className="button" href="/">
        Go to the start page
      </a>
    </div>
  );
}

/** Words from the person's own files, always with where they came from. */
export const Source = ({ e }: { e: Evidence }) => (
  <figure className="source">
    <blockquote>{e.quote}</blockquote>
    <figcaption>
      {e.file}, {e.where}
    </figcaption>
  </figure>
);

/** A sentence from the document, highlighted by what checking it showed. */
export function ClaimNote({ claim, short }: { claim: Claim; short?: boolean }) {
  return (
    <article className="claim">
      <div>
        <p className="said">
          <mark className={claim.verdict}>{claim.text}</mark>
        </p>
        <p className="quiet small">{claim.where}</p>
      </div>
      <div className="margin">
        <h3>{VERDICT[claim.verdict]}</h3>
        {claim.verdict === "absent" && (
          <p>
            None of the files you added mention this. Find the source, or be
            ready to say how you know.
          </p>
        )}
        {claim.reason && <p>{claim.reason}</p>}
        {claim.numbers?.map((n) => (
          <p key={n} className="quiet">
            {n}.
          </p>
        ))}
        {short
          ? claim.evidence.length > 0 && (
              <p className="quiet small">
                See{" "}
                {list([
                  ...new Set(
                    claim.evidence.map((e) => `${e.file}, ${e.where}`),
                  ),
                ])}
                .
              </p>
            )
          : claim.evidence.map((e) => <Source key={e.file + e.quote} e={e} />)}
      </div>
    </article>
  );
}

export const Result = ({ value }: { value: Outcome }) => (
  <span className={`result ${value}`}>{OUTCOME[value]}</span>
);

/** One mark per question, so progress and results read at a glance. */
export function Dots({
  results,
  at,
}: {
  results: (Outcome | null)[];
  at: number;
}) {
  const done = results.filter(Boolean).length;
  return (
    <div
      className="dots"
      role="img"
      aria-label={`${done} of ${results.length} questions finished`}
    >
      {results.map((r, i) => (
        // oxlint-disable-next-line react/no-array-index-key
        <i key={i} className={r ?? (i === at ? "now" : "")} />
      ))}
    </div>
  );
}
