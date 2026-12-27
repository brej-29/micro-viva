import { useEffect, useState } from "react";
import { Link, useLocation } from "wouter";
import { api } from "../api";
import { Upload } from "../parts/Upload";
import { Problem, useAbout, useAction, useTitle } from "../parts/common";

export function Home() {
  useTitle("");
  const about = useAbout().data;
  return (
    <div className="stack wide gap-xl">
      <section className="hero">
        <div className="stack">
          <h1>Be ready for the questions</h1>
          <p className="lead">
            Upload the report, proposal or deck you have to stand behind.
            micro-viva checks what it claims against your own files, then asks
            you what your reader will ask, before they do.
          </p>
          <div className="row">
            <a className="button main" href="#start">
              Add your document
            </a>
            {about?.example && (
              <Link className="button" href="/d/example">
                See a finished example
              </Link>
            )}
          </div>
        </div>
        <Excerpt />
      </section>
      <Start />
    </div>
  );
}

/** Taken from the example that ships with the app. */
const Excerpt = () => (
  <figure className="excerpt" aria-label="An example of a checked claim">
    <p className="said">
      We ran AutoReply on the billing queue for eight weeks.{" "}
      <mark className="conflict">
        It cut the average first reply time by 62%.
      </mark>{" "}
      The share of tickets passed to a second agent{" "}
      <mark className="backed">fell from 18% to 11%.</mark>
    </p>
    <div className="slip">
      <strong>Your files say otherwise</strong>
      <span>9.4 hours before, 5.8 during the pilot. That is 38%.</span>
    </div>
    <blockquote className="ask">Where does the 62% come from?</blockquote>
  </figure>
);

function Start() {
  const about = useAbout().data;
  const [, go] = useLocation();
  const { busy, error, run, setError } = useAction();
  const [paste, setPaste] = useState(false);
  const [doc, setDoc] = useState<File[]>([]);
  const [text, setText] = useState("");
  const [sources, setSources] = useState<File[]>([]);
  const [reader, setReader] = useState("manager");
  const [other, setOther] = useState("");
  const [note, setNote] = useState("");

  useEffect(
    () => setError(null),
    [setError, doc, text, sources, reader, other],
  );

  if (about && !about.model)
    return (
      <section id="start" className="stack">
        <h2>This copy is not connected to an AI model yet</h2>
        <p>
          The example works, but new documents need one. The{" "}
          <a href="https://github.com/brej-29/micro-viva/blob/HEAD/docs/setup.md">
            setup guide
          </a>{" "}
          covers a free Gemini key, and running a model on your own computer.
        </p>
      </section>
    );

  function submit() {
    if (!about) return;
    if (paste ? !text.trim() : !doc.length)
      return setError("Add the document you will be asked about.");
    if (reader === "other" && !other.trim())
      return setError("Say who will be asking.");
    const heavy = [...doc, ...sources].find(
      (f) => f.size > about.max_file_mb * 1024 * 1024,
    );
    if (heavy)
      return setError(`${heavy.name} is over ${about.max_file_mb} MB.`);
    if (sources.length > about.max_files)
      return setError(`Add at most ${about.max_files} files.`);
    const form = new FormData();
    form.set("reader", reader);
    form.set("other_reader", other);
    form.set("note", note);
    if (paste) form.set("text", text);
    else form.set("document", doc[0]!);
    for (const f of sources) form.append("sources", f);
    void run(async () => go(`/d/${(await api.create(form)).id}`));
  }

  const accept = about?.file_types ?? [];
  return (
    <section id="start">
      <form
        className="stack gap-l"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <h2>Start with your document</h2>
        <div className="stack wide">
          {paste ? (
            <div className="field">
              <label htmlFor="text">The document you will be asked about</label>
              <textarea
                id="text"
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
            </div>
          ) : (
            <Upload
              label="The document you will be asked about"
              hint="PDF, Word, PowerPoint, Excel, CSV, Markdown or plain text."
              files={doc}
              onChange={setDoc}
              accept={accept}
            />
          )}
          <button
            type="button"
            className="link"
            onClick={() => setPaste(!paste)}
          >
            {paste ? "Upload a file instead" : "Paste text instead"}
          </button>
        </div>
        <Upload
          many
          label="The files it is based on (optional)"
          hint="Data, notes, earlier reports, quotes. Without them you still get questions, but nothing can be checked."
          files={sources}
          onChange={setSources}
          accept={accept}
        />
        <fieldset className="field">
          <legend>Who will be asking?</legend>
          <div className="options">
            {[
              ...(about?.readers ?? []),
              { id: "other", name: "Someone else" },
            ].map((r) => (
              <label key={r.id}>
                <input
                  type="radio"
                  name="reader"
                  checked={reader === r.id}
                  onChange={() => setReader(r.id)}
                />
                <span>{r.name}</span>
              </label>
            ))}
          </div>
        </fieldset>
        {reader === "other" && (
          <div className="field">
            <label htmlFor="other">Who are they?</label>
            <input
              id="other"
              type="text"
              maxLength={300}
              placeholder="A city council planning committee"
              value={other}
              onChange={(e) => setOther(e.target.value)}
            />
          </div>
        )}
        <div className="field">
          <label htmlFor="note">What do you know about them? (optional)</label>
          <input
            id="note"
            type="text"
            maxLength={1000}
            placeholder="She always asks about cost first"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </div>
        <Problem>{error}</Problem>
        <div className="stack">
          <button className="button main" disabled={busy || !about}>
            {busy ? "Uploading…" : "Check it and write the questions"}
          </button>
          {about && (
            <p className="quiet small">
              {about.model_is_local
                ? "Your files stay with this server and are read by a model running beside it. "
                : `The text of your files is sent to ${about.model_host} to be read. `}
              {about.retention_days > 0 &&
                `They are deleted from here after ${about.retention_days} days, or whenever you ask.`}
            </p>
          )}
        </div>
      </form>
    </section>
  );
}
