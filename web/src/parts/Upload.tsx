import { useId, useRef, useState } from "react";

/** A place to drop or choose files, listing what has been added. */
export function Upload(p: {
  label: string;
  hint: string;
  files: File[];
  onChange: (files: File[]) => void;
  accept: string[];
  many?: boolean;
}) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);

  function add(list: FileList | null) {
    const picked = Array.from(list ?? []);
    if (!picked.length) return;
    const fresh = picked.filter(
      (f) => !p.files.some((g) => g.name === f.name && g.size === f.size),
    );
    p.onChange(p.many ? [...p.files, ...fresh] : picked.slice(0, 1));
  }
  const empty = p.files.length === 0;
  return (
    <div className="field">
      <label htmlFor={id}>{p.label}</label>
      <p className="quiet small">{p.hint}</p>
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
          add(e.dataTransfer.files);
        }}
      >
        {p.files.map((f) => (
          <div className="file" key={f.name + f.size}>
            <span>{f.name}</span>
            <button
              type="button"
              className="link"
              aria-label={`Remove ${f.name}`}
              onClick={() => p.onChange(p.files.filter((g) => g !== f))}
            >
              Remove
            </button>
          </div>
        ))}
        <button
          type="button"
          className="button"
          onClick={() => input.current?.click()}
        >
          {empty
            ? p.many
              ? "Choose files"
              : "Choose a file"
            : p.many
              ? "Add more"
              : "Change"}
        </button>
        {empty && (
          <span className="quiet">or drop {p.many ? "them" : "it"} here</span>
        )}
        <input
          ref={input}
          id={id}
          type="file"
          className="hidden"
          tabIndex={-1}
          multiple={p.many}
          accept={p.accept.join(",")}
          onChange={(e) => {
            add(e.target.files);
            e.target.value = "";
          }}
        />
      </div>
    </div>
  );
}
