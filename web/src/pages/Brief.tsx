import { useEffect, useState } from "react";
import { Link, useLocation } from "wouter";
import { type Brief, api } from "../api";
import {
  ClaimNote,
  Problem,
  Waiting,
  useAbout,
  useAction,
  useLoad,
  useTitle,
} from "../parts/common";
import { needsFixing, plural, worstFirst } from "../text";

export function BriefPage({ id }: { id: string }) {
  const { data, error, reload } = useLoad(() => api.brief(id), id);
  useTitle(data?.title ?? "Your document");
  const working = data?.status === "working";
  useEffect(() => {
    if (!working) return;
    const t = setInterval(reload, 2000);
    return () => clearInterval(t);
  }, [working, reload]);
  if (!data) return <Waiting error={error} what="your document" />;
  if (data.status === "ready") return <Ready brief={data} />;
  return <Unready brief={data} reload={reload} />;
}

function Unready({ brief, reload }: { brief: Brief; reload: () => void }) {
  const { busy, error, run } = useAction();
  if (brief.status === "working")
    return (
      <div className="stack">
        <h1>Getting your questions ready</h1>
        <p className="lead" aria-live="polite">
          {brief.stage || "Starting"}…
        </p>
        <div className="working" aria-hidden="true" />
        <p className="quiet">
          This usually takes a minute or two. You can close this page and come
          back to the same link.
        </p>
      </div>
    );
  return (
    <div className="stack">
      <h1>That did not work</h1>
      <Problem>{brief.stage}</Problem>
      <div className="row">
        <button
          type="button"
          className="button main"
          disabled={busy}
          onClick={() =>
            run(async () => {
              await api.retry(brief.id);
              reload();
            })
          }
        >
          Try again
        </button>
        <Link className="button" href="/">
          Start with another document
        </Link>
      </div>
      <Problem>{error}</Problem>
    </div>
  );
}

function Ready({ brief }: { brief: Brief }) {
  const [, go] = useLocation();
  const about = useAbout().data;
  const { busy, error, run } = useAction();
  const [all, setAll] = useState(false);
  const checked = brief.files.length > 0;
  const claims = checked ? worstFirst(brief.claims) : brief.claims;
  const fix = claims.filter(needsFixing);
  const fine = claims.filter((c) => !needsFixing(c));
  const start = (count: number) =>
    run(async () => go(`/r/${(await api.rehearse(brief.id, { count })).id}`));
  const last = brief.rehearsals.at(-1);
  const short = Math.min(5, brief.questions);

  return (
    <div className="stack wide gap-l">
      <header className="stack">
        {brief.example && (
          <p className="notice">
            This is an example, prepared in advance. The company, the pilot and
            the numbers are made up.
          </p>
        )}
        <h1>{brief.title}</h1>
        <p className="lead">{brief.summary}</p>
      </header>
      <section className="panel">
        <div className="stack">
          <h2>{plural(brief.questions, "question")} to expect</h2>
          <p>
            From: {brief.reader_name}. Answer out loud or in writing. After each
            one you see what a good answer covers and where the proof is.
          </p>
        </div>
        <div className="stack">
          {about && !about.model ? (
            <p className="quiet">
              Practising needs an AI model, and this copy has none connected.
            </p>
          ) : (
            <div className="row">
              <button
                type="button"
                className="button main"
                disabled={busy}
                onClick={() => start(short)}
              >
                {brief.questions > short
                  ? `Practise the ${short} hardest`
                  : `Practise all ${short}`}
              </button>
              {brief.questions > short && (
                <button
                  type="button"
                  className="button"
                  disabled={busy}
                  onClick={() => start(brief.questions)}
                >
                  All {brief.questions}
                </button>
              )}
            </div>
          )}
          {last && (
            <Link href={last.done ? `/r/${last.id}/sheet` : `/r/${last.id}`}>
              {last.done
                ? brief.example
                  ? "See the finished prep sheet"
                  : "Open your last prep sheet"
                : "Carry on where you left off"}
            </Link>
          )}
          <Problem>{error}</Problem>
        </div>
      </section>
      <section className="stack wide">
        <h2>
          {!checked
            ? "What your document claims"
            : fix.length
              ? `${plural(fix.length, "claim")} to look at first`
              : "Every main claim is backed up"}
        </h2>
        {!checked && (
          <p>
            You did not add the files behind it, so none of this has been
            checked. Be ready to say where each one comes from.
          </p>
        )}
        <div>
          {(checked ? fix : claims).map((c) => (
            <ClaimNote key={c.text} claim={c} />
          ))}
        </div>
        {checked && fine.length > 0 && (
          <>
            <button
              type="button"
              className="link"
              aria-expanded={all}
              onClick={() => setAll(!all)}
            >
              {all ? "Hide" : "Show"} the {plural(fine.length, "claim")} your
              files back up
            </button>
            {all && (
              <div>
                {fine.map((c) => (
                  <ClaimNote key={c.text} claim={c} />
                ))}
              </div>
            )}
          </>
        )}
      </section>
      {!brief.example && <Remove id={brief.id} />}
    </div>
  );
}

function Remove({ id }: { id: string }) {
  const [, go] = useLocation();
  const { busy, error, run } = useAction();
  const [sure, setSure] = useState(false);
  return (
    <section className="stack">
      {sure ? (
        <div className="row">
          <span>Delete your files, the questions and every practice run?</span>
          <button
            type="button"
            className="button"
            disabled={busy}
            onClick={() =>
              run(async () => {
                await api.remove(id);
                go("/");
              })
            }
          >
            Delete everything
          </button>
          <button type="button" className="link" onClick={() => setSure(false)}>
            Keep it
          </button>
        </div>
      ) : (
        <button
          type="button"
          className="link quiet"
          onClick={() => setSure(true)}
        >
          Delete this document
        </button>
      )}
      <Problem>{error}</Problem>
    </section>
  );
}
