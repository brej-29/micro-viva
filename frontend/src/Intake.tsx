import { useRef, useState } from "react";
import { api, type Artifact, type DraftArtifact, type ExtractedProject } from "./api";
import { ARTIFACT_NOTES, FALLBACK_NOTE } from "./copy";
import { ArrowRight, Layers, Target, Warning } from "./icons";
import { EXTRACT_STAGES, StagedProgress } from "./Progress";

/**
 * How a real deployment would get an artifact.
 *
 * The four seeded projects were the only way in, which is fine for a demo and wrong for a
 * product: in an actual hiring flow the artifact comes from the candidate — parsed out of a CV
 * they upload, or typed into a form. Both paths are here; the samples are demoted to a third tab
 * and labelled as samples.
 *
 * The extractor is deliberately not trusted to be the last word. It produces *drafts* which land
 * in the same review form as the manual path, because a viva conducted against text a model
 * invented would be examining the model, not the candidate.
 */

type Tab = "resume" | "manual" | "samples";

const TABS: { id: Tab; label: string; sub: string }[] = [
  { id: "resume", label: "Paste a CV", sub: "we pull the projects out" },
  { id: "manual", label: "Describe a project", sub: "type it yourself" },
  { id: "samples", label: "Try a sample", sub: "prepared demo artifacts" },
];

const AI_MODES: { value: DraftArtifact["ai_usage_mode"]; label: string }[] = [
  { value: "not_specified", label: "Not specified" },
  { value: "ai_assisted", label: "AI-assisted" },
  { value: "ai_generated", label: "AI-generated" },
  { value: "ai_dependent", label: "AI-dependent" },
];

const EMPTY: DraftArtifact = {
  id: "",
  title: "",
  description: "",
  skills: [],
  ai_usage_mode: "not_specified",
};

function slug(title: string) {
  return (
    "custom_" +
    (title.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 32) || "artifact")
  );
}

const field =
  "mt-1.5 w-full rounded-sm border border-[var(--color-hairline)] bg-[var(--color-surface)] " +
  "px-3 py-2.5 text-[16px] text-[var(--color-fg)] placeholder:text-[var(--color-fg-faint)] " +
  "outline-none transition-colors duration-200 focus:border-[var(--color-accent-dim)] sm:text-[14px]";

/* ── Review form: the single confirm-and-start surface for both real paths ─────────── */

function ReviewForm({
  draft,
  setDraft,
  busy,
  onStart,
  onBack,
}: {
  draft: DraftArtifact;
  setDraft: (d: DraftArtifact) => void;
  busy: boolean;
  onStart: (d: DraftArtifact) => void;
  onBack?: () => void;
}) {
  const words = draft.description.trim().split(/\s+/).filter(Boolean).length;
  // Mirrors backend/app/policy.py::artifact_substance_ceiling — the engine refuses below this,
  // so telling the user here beats letting them submit into a refusal.
  const tooThin = words < 25 || draft.skills.length === 0;
  const canStart = draft.title.trim().length > 1 && !busy;

  return (
    <div className="space-y-5">
      <div>
        <label htmlFor="title" className="eyebrow">
          Project name
        </label>
        <input
          id="title"
          value={draft.title}
          onChange={(e) => setDraft({ ...draft, title: e.target.value })}
          placeholder="Expense Tracker API"
          className={field}
        />
      </div>

      <div>
        <label htmlFor="desc" className="eyebrow">
          What you built, and the decisions you made
        </label>
        <textarea
          id="desc"
          value={draft.description}
          onChange={(e) => setDraft({ ...draft, description: e.target.value })}
          rows={7}
          placeholder="The stack, what it does, and anything you had to decide — an index you added, a trade-off you made, something that broke and how you fixed it."
          className={`${field} resize-y leading-relaxed`}
        />
        <p className="mt-1.5 text-[12px] text-[var(--color-fg-faint)]">
          {words} words.{" "}
          {tooThin ? (
            <span className="text-[var(--color-warn)]">
              Likely too thin — the engine will decline rather than ask generic questions. Add the
              stack and at least one decision.
            </span>
          ) : (
            <span>Enough to examine. The questions come from what you write here.</span>
          )}
        </p>
      </div>

      <div className="grid gap-5 sm:grid-cols-2">
        <div>
          <label htmlFor="skills" className="eyebrow">
            Stack — comma separated
          </label>
          <input
            id="skills"
            value={draft.skills.join(", ")}
            onChange={(e) =>
              setDraft({
                ...draft,
                skills: e.target.value.split(",").map((x) => x.trim()).filter(Boolean),
              })
            }
            placeholder="Python, FastAPI, PostgreSQL, Docker"
            className={field}
          />
        </div>
        <div>
          <label htmlFor="ai" className="eyebrow">
            AI usage
          </label>
          <select
            id="ai"
            value={draft.ai_usage_mode}
            onChange={(e) =>
              setDraft({ ...draft, ai_usage_mode: e.target.value as DraftArtifact["ai_usage_mode"] })
            }
            className={field}
          >
            {AI_MODES.map((m) => (
              <option key={m.value} value={m.value}>
                {m.label}
              </option>
            ))}
          </select>
          <p className="mt-1.5 text-[12px] text-[var(--color-fg-faint)]">
            Recorded as provenance. It never reduces your score.
          </p>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3 pt-1">
        <button
          onClick={() => onStart({ ...draft, id: draft.id || slug(draft.title) })}
          disabled={!canStart}
          className="mono inline-flex min-h-11 items-center gap-2 rounded-sm bg-[var(--color-accent)]
                     px-4 text-[12px] tracking-wide text-[var(--color-accent-ink)] uppercase
                     transition-all duration-200 hover:brightness-110 active:scale-[0.98]
                     disabled:cursor-not-allowed disabled:opacity-40"
        >
          Start viva
          <ArrowRight size={14} />
        </button>
        {onBack && (
          <button
            onClick={onBack}
            className="mono min-h-11 text-[12px] tracking-wide text-[var(--color-fg-muted)] uppercase
                       transition-colors duration-200 hover:text-[var(--color-fg)]"
          >
            Back
          </button>
        )}
      </div>
    </div>
  );
}

/* ── CV path ──────────────────────────────────────────────────────────────────────── */

function ResumePath({
  busy,
  onStart,
  setBusy,
}: {
  busy: boolean;
  onStart: (d: DraftArtifact) => void;
  setBusy: (b: boolean) => void;
}) {
  const [text, setText] = useState("");
  const [found, setFound] = useState<ExtractedProject[] | null>(null);
  const [note, setNote] = useState("");
  const [draft, setDraft] = useState<DraftArtifact | null>(null);
  const [extracting, setExtracting] = useState(false);
  const file = useRef<HTMLInputElement>(null);

  async function handleFile(f: File) {
    // Text files fill the box so the user can see and edit what will be read. A PDF cannot be
    // shown that way, so it goes straight to the server, which owns the format handling.
    if (/\.(txt|md|markdown|rst)$/i.test(f.name)) {
      setText(await f.text());
      return;
    }
    setExtracting(true);
    setBusy(true);
    setNote("");
    try {
      const r = await api.upload(f);
      setFound(r.projects);
      setNote(r.note);
    } catch (e) {
      setNote((e as Error).message);
      setFound([]);
    } finally {
      setExtracting(false);
      setBusy(false);
    }
  }

  async function extract() {
    setExtracting(true);
    setBusy(true);
    setNote("");
    try {
      const r = await api.extract(text);
      setFound(r.projects);
      setNote(r.note);
    } catch (e) {
      setNote((e as Error).message);
      setFound([]);
    } finally {
      setExtracting(false);
      setBusy(false);
    }
  }

  if (draft) {
    return (
      <div>
        <p className="mb-5 max-w-[70ch] text-[13.5px] text-[var(--color-fg-muted)]">
          Check this before starting. It was pulled out of your document by a model, and a viva run
          against invented detail would be examining the model rather than you — so nothing is
          verified until you confirm it is right.
        </p>
        <ReviewForm
          draft={draft}
          setDraft={setDraft}
          busy={busy}
          onStart={onStart}
          onBack={() => setDraft(null)}
        />
      </div>
    );
  }

  return (
    <div>
      <label htmlFor="cv" className="eyebrow">
        Paste your CV, portfolio text or project notes
      </label>
      <textarea
        id="cv"
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={9}
        placeholder="Paste the whole thing — we only keep the projects with enough detail to ask about."
        className={`${field} resize-y leading-relaxed`}
      />

      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button
          onClick={extract}
          disabled={text.trim().length < 40 || busy}
          className="mono inline-flex min-h-11 items-center gap-2 rounded-sm bg-[var(--color-accent)]
                     px-4 text-[12px] tracking-wide text-[var(--color-accent-ink)] uppercase
                     transition-all duration-200 hover:brightness-110 active:scale-[0.98]
                     disabled:cursor-not-allowed disabled:opacity-40"
        >
          {extracting ? "Reading…" : "Find my projects"}
          {!extracting && <ArrowRight size={14} />}
        </button>

        <input
          ref={file}
          type="file"
          accept=".pdf,.txt,.md,.markdown"
          className="sr-only"
          onChange={(e) => e.target.files?.[0] && handleFile(e.target.files[0])}
        />
        <button
          onClick={() => file.current?.click()}
          className="mono min-h-11 rounded-sm border border-[var(--color-hairline-strong)] px-3.5
                     text-[11.5px] tracking-wide text-[var(--color-fg-muted)] uppercase
                     transition-colors duration-200 hover:border-[var(--color-accent-dim)]
                     hover:text-[var(--color-accent)]"
        >
          Upload PDF / .txt / .md
        </button>
        <span className="text-[12px] text-[var(--color-fg-faint)]">
          A scanned PDF has no text layer — OCR is the production step; paste it instead.
        </span>
      </div>

      {extracting && (
        <div className="mt-6 border-l-2 border-[var(--color-accent-dim)] pl-4">
          <StagedProgress stages={EXTRACT_STAGES} />
        </div>
      )}

      {note && !extracting && (
        <p className="mt-5 flex items-start gap-2 text-[13px] text-[var(--color-warn)]">
          <Warning size={14} className="mt-0.5 shrink-0" />
          {note}
        </p>
      )}

      {found && found.length > 0 && !extracting && (
        <div className="mt-8">
          <p className="eyebrow">
            {found.length} project{found.length > 1 ? "s" : ""} worth examining
          </p>
          <p className="mt-1.5 max-w-[68ch] text-[13px] text-[var(--color-fg-muted)]">
            Job titles, skill lists and education were skipped — there is nothing in them to ask
            about.
          </p>
          <ul className="mt-4 space-y-3">
            {found.map((p) => (
              <li key={p.title}>
                <button
                  onClick={() =>
                    setDraft({
                      id: slug(p.title),
                      title: p.title,
                      description: p.description,
                      skills: p.skills,
                      ai_usage_mode: "not_specified",
                    })
                  }
                  className="group w-full rounded-sm border border-[var(--color-hairline)]
                             bg-[var(--color-surface)] p-4 text-left transition-colors duration-200
                             hover:border-[var(--color-accent-dim)]"
                >
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="text-[15px] font-medium text-[var(--color-fg)] group-hover:text-[var(--color-accent)]">
                      {p.title}
                    </span>
                    <span
                      className="mono shrink-0 text-[10.5px] text-[var(--color-fg-faint)]"
                      title="How much examinable substance the document gave for this project"
                    >
                      substance {p.confidence.toFixed(2)}
                    </span>
                  </div>
                  <p className="mt-1.5 line-clamp-2 text-[13px] text-[var(--color-fg-muted)]">
                    {p.description}
                  </p>
                  <p className="mono mt-2 text-[11px] text-[var(--color-fg-faint)]">
                    {p.skills.join(" · ") || "no stack detected"}
                  </p>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/* ── Samples ──────────────────────────────────────────────────────────────────────── */

const TONE_RING: Record<string, string> = {
  accent: "text-[var(--color-accent)] border-[var(--color-accent-dim)]",
  warn: "text-[var(--color-warn)] border-[color-mix(in_srgb,var(--color-warn)_35%,transparent)]",
  neutral: "text-[var(--color-fg-faint)] border-[var(--color-hairline-strong)]",
};

function SampleCard({
  artifact,
  busy,
  onStart,
}: {
  artifact: Artifact;
  busy: boolean;
  onStart: (a: Artifact) => void;
}) {
  const note = ARTIFACT_NOTES[artifact.id] ?? FALLBACK_NOTE;
  return (
    <article className="border-t border-[var(--color-hairline)] pt-5">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h3 className="display text-[24px] text-[var(--color-fg)]">{artifact.title}</h3>
        <span
          className={`mono rounded-sm border px-1.5 py-0.5 text-[10px] tracking-wider uppercase ${
            TONE_RING[note.tone]
          }`}
        >
          {note.tag}
        </span>
      </div>
      <p className="mt-2 max-w-[62ch] text-[14.5px] text-[var(--color-fg-muted)]">{note.gist}</p>

      <dl className="mt-4 grid gap-x-8 gap-y-4 sm:grid-cols-2">
        <div>
          <dt className="eyebrow flex items-center gap-1.5">
            <Target size={12} /> Why it is here
          </dt>
          <dd className="mt-1.5 text-[13px] leading-relaxed text-[var(--color-fg-muted)]">
            {note.purpose}
          </dd>
        </div>
        <div>
          <dt className="eyebrow flex items-center gap-1.5">
            <Layers size={12} /> What to watch
          </dt>
          <dd className="mt-1.5 text-[13px] leading-relaxed text-[var(--color-fg-muted)]">
            {note.watchFor}
          </dd>
        </div>
      </dl>

      <div className="mt-4 flex flex-wrap items-center justify-between gap-4">
        <ul className="flex flex-wrap gap-1.5">
          {artifact.skills.map((s) => (
            <li
              key={s}
              className="mono rounded-sm bg-[var(--color-raised)] px-2 py-0.5 text-[11px] text-[var(--color-fg-muted)]"
            >
              {s}
            </li>
          ))}
        </ul>
        <button
          onClick={() => onStart(artifact)}
          disabled={busy}
          className="mono inline-flex min-h-11 shrink-0 items-center gap-2 rounded-sm border
                     border-[var(--color-hairline-strong)] px-4 text-[12px] tracking-wide
                     text-[var(--color-fg)] uppercase transition-colors duration-200
                     hover:border-[var(--color-accent-dim)] hover:bg-[var(--color-raised)]
                     hover:text-[var(--color-accent)] disabled:opacity-40"
        >
          Start viva
          <ArrowRight size={14} />
        </button>
      </div>
    </article>
  );
}

/* ── Shell ────────────────────────────────────────────────────────────────────────── */

export function Intake({
  artifacts,
  busy,
  setBusy,
  onStartArtifact,
  onStartDraft,
}: {
  artifacts: Artifact[];
  busy: boolean;
  setBusy: (b: boolean) => void;
  onStartArtifact: (a: Artifact) => void;
  onStartDraft: (d: DraftArtifact) => void;
}) {
  const [tab, setTab] = useState<Tab>("resume");
  const [draft, setDraft] = useState<DraftArtifact>(EMPTY);

  return (
    <section id="start" className="pb-16">
      <h2 className="display text-[clamp(1.6rem,3vw,2.1rem)] text-[var(--color-fg)]">
        Give it something to examine
      </h2>
      <p className="mt-2 max-w-[64ch] text-[14.5px] text-[var(--color-fg-muted)]">
        In a real deployment the artifact comes from the candidate — parsed out of the CV they
        uploaded, or typed in. Both paths are below. The prepared samples are there so you can see
        the engine work without writing anything first.
      </p>

      <div
        role="tablist"
        aria-label="How to provide a project"
        className="mt-7 flex flex-wrap gap-1 border-b border-[var(--color-hairline)]"
      >
        {TABS.map((t) => {
          const active = tab === t.id;
          return (
            <button
              key={t.id}
              role="tab"
              aria-selected={active}
              onClick={() => setTab(t.id)}
              className={`mono -mb-px min-h-11 border-b-2 px-3.5 text-[11.5px] tracking-wide uppercase
                          transition-colors duration-200 ${
                            active
                              ? "border-[var(--color-accent)] text-[var(--color-accent)]"
                              : "border-transparent text-[var(--color-fg-faint)] hover:text-[var(--color-fg-muted)]"
                          }`}
            >
              {t.label}
              <span className="ml-2 hidden normal-case opacity-60 sm:inline">{t.sub}</span>
            </button>
          );
        })}
      </div>

      <div className="mt-8">
        {tab === "resume" && (
          <ResumePath busy={busy} setBusy={setBusy} onStart={onStartDraft} />
        )}

        {tab === "manual" && (
          <ReviewForm draft={draft} setDraft={setDraft} busy={busy} onStart={onStartDraft} />
        )}

        {tab === "samples" && (
          <div className="space-y-8">
            {artifacts.map((a) => (
              <SampleCard key={a.id} artifact={a} busy={busy} onStart={onStartArtifact} />
            ))}
            {artifacts.length === 0 && (
              <p className="flex items-start gap-2 text-[13.5px] text-[var(--color-warn)]">
                <Warning size={14} className="mt-0.5 shrink-0" />
                No samples loaded — is the API running on :8000?
              </p>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
