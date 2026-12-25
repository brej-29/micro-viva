import { useCallback, useEffect, useState, type ReactNode } from "react";
import { ApiError, type About, api } from "../api";
import { percent } from "../text";

export function useTitle(title: string) {
  useEffect(() => {
    document.title = title
      ? `${title} · micro-viva`
      : "micro-viva: prove you understand the code you ship";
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
      (e: Error) => live && setState({ error: e.message }),
    );
    return () => {
      live = false;
    };
  }, [run, round]);
  return { ...state, reload: () => setRound((r) => r + 1) };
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

export function Segments<T extends number>(p: {
  legend: string;
  options: { value: T; label: string }[];
  value: T;
  onChange: (v: T) => void;
  hint?: string;
}) {
  return (
    <fieldset>
      <legend>{p.legend}</legend>
      {p.hint && <p className="quiet small">{p.hint}</p>}
      <div className="segments">
        {p.options.map((o) => (
          <label key={o.value}>
            <input
              type="radio"
              name={p.legend}
              checked={p.value === o.value}
              onChange={() => p.onChange(o.value)}
            />
            <span>{o.label}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export const COUNTS = [6, 10, 15, 20].map((n) => ({ value: n, label: String(n) }));
export const TIMES = [
  { value: 0, label: "No limit" },
  { value: 60, label: "1 minute" },
  { value: 120, label: "2 minutes" },
  { value: 180, label: "3 minutes" },
];

export function CopyLink({ label, url }: { label: string; url: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="stack" style={{ gap: "0.35rem", width: "100%" }}>
      <label htmlFor={label}>{label}</label>
      <div className="share">
        <input id={label} type="text" readOnly value={url} onFocus={(e) => e.target.select()} />
        <button
          type="button"
          className="button"
          onClick={() =>
            navigator.clipboard.writeText(url).then(
              () => setCopied(true),
              () => document.getElementById(label)?.focus(),
            )
          }
        >
          <span aria-live="polite">{copied ? "Copied" : "Copy link"}</span>
        </button>
      </div>
    </div>
  );
}

/** The estimate and how sure it is, on a 0 to 100 scale. */
export function Range({ score, low, high }: { score: number; low: number; high: number }) {
  return (
    <div
      className="range"
      role="img"
      aria-label={`Estimated ${percent(score)}, likely between ${percent(low)} and ${percent(high)}`}
    >
      <div>
        <span className="span" style={{ left: percent(low), right: percent(1 - high) }} />
        <span className="at" style={{ left: percent(score) }} />
        <span className="label" style={{ left: percent(score) }}>
          {percent(score)}
        </span>
        <span className="end" style={{ left: 0 }}>
          0%
        </span>
        <span className="end half">Half</span>
        <span className="end" style={{ right: 0 }}>
          100%
        </span>
      </div>
    </div>
  );
}
