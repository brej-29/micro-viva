import type { Artifact } from "./api";

const AI_LABEL: Record<string, string> = {
  ai_assisted: "AI-assisted",
  ai_generated: "AI-generated",
  ai_dependent: "AI-dependent",
  not_specified: "",
};

export function ArtifactPicker({
  artifacts, busy, onStart,
}: {
  artifacts: Artifact[];
  busy: boolean;
  onStart: (a: Artifact) => void;
}) {
  return (
    <div>
      <h2 className="text-sm font-medium uppercase tracking-wider text-muted">
        Choose an artifact to verify
      </h2>
      <p className="mt-2 max-w-2xl text-sm text-muted">
        The engine reads the artifact, works out what can actually be tested in it, and asks up to
        five questions that adapt to how you answer. The last one below is deliberately too thin
        to question — the engine should decline rather than improvise.
      </p>

      <div className="mt-6 grid gap-3">
        {artifacts.map((a) => (
          <button
            key={a.id}
            disabled={busy}
            onClick={() => onStart(a)}
            className="group rounded-lg border border-edge bg-panel p-4 text-left transition
                       hover:border-accent/60 disabled:opacity-50"
          >
            <div className="flex items-baseline justify-between gap-4">
              <h3 className="font-medium group-hover:text-accent">{a.title}</h3>
              {AI_LABEL[a.ai_usage_mode] && (
                <span className="shrink-0 rounded border border-edge px-2 py-0.5 text-[10px]
                                 uppercase tracking-wide text-muted">
                  {AI_LABEL[a.ai_usage_mode]}
                </span>
              )}
            </div>
            <p className="mt-1.5 line-clamp-2 text-sm text-muted">{a.description}</p>
            <div className="mt-3 flex flex-wrap gap-1.5">
              {a.skills.map((s) => (
                <span key={s} className="rounded bg-edge/60 px-2 py-0.5 text-[11px] text-muted">
                  {s}
                </span>
              ))}
            </div>
          </button>
        ))}
      </div>

      {busy && <p className="mt-4 text-sm text-muted">Analysing the artifact…</p>}

      {artifacts.length === 0 && !busy && (
        <p className="mt-6 rounded border border-edge bg-panel p-4 text-sm text-muted">
          No artifacts loaded. Is the backend running on port 8000?
        </p>
      )}
    </div>
  );
}
