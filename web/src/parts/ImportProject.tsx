import { useRef, useState } from "react";
import { type Snapshot, api } from "../api";
import { Problem, useAbout, useAction } from "./common";

/** Bring in a project by link or by file. Hands back what the server made of it. */
export function ImportProject({ onDone }: { onDone: (s: Snapshot) => void }) {
  const about = useAbout().data;
  const { busy, error, run, setError } = useAction();
  // A link such as /?repo=https://github.com/you/project/pull/7 arrives filled in, which is what
  // makes it useful in a pull request template. It is never sent without a click.
  const [url, setUrl] = useState(() => new URLSearchParams(location.search).get("repo") ?? "");
  const [over, setOver] = useState(false);
  const file = useRef<HTMLInputElement>(null);

  function upload(f: File | undefined) {
    if (!f) return;
    const cap = about?.max_archive_mb ?? 30;
    if (f.size > cap * 1024 * 1024) {
      setError(
        `That zip is over ${cap} MB. Leave out folders such as node_modules and .git and try again.`,
      );
      return;
    }
    run(async () => onDone(await api.importZip(f)));
  }

  return (
    <div className="stack wide" style={{ width: "100%" }}>
      <form
        className="field"
        onSubmit={(e) => {
          e.preventDefault();
          if (url.trim()) run(async () => onDone(await api.importGitHub(url)));
        }}
      >
        <label htmlFor="repo">Public GitHub repository or pull request</label>
        <div className="with-button">
          <input
            id="repo"
            type="text"
            inputMode="url"
            autoComplete="off"
            autoCapitalize="off"
            spellCheck={false}
            placeholder="https://github.com/you/project"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
          />
          <button className="button main" disabled={busy || !url.trim()}>
            Read it
          </button>
        </div>
      </form>
      <div
        className={`drop${over ? " over" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          upload(e.dataTransfer.files[0]);
        }}
      >
        <span>Or drop a zip of the project here</span>
        <button
          type="button"
          className="button"
          disabled={busy}
          onClick={() => file.current?.click()}
        >
          Choose a zip
        </button>
        <input
          ref={file}
          type="file"
          accept=".zip,application/zip"
          hidden
          onChange={(e) => {
            upload(e.target.files?.[0]);
            e.target.value = "";
          }}
        />
      </div>
      <div aria-live="polite">{busy && <p>Reading the code and working out what to ask…</p>}</div>
      <Problem>{error}</Problem>
    </div>
  );
}
