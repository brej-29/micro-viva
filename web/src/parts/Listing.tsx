import { useId, type ReactNode } from "react";
import { highlight, type Token } from "../highlight";

/** A loop drawn round something by hand. The end overshoots the start, as a real one does. */
export function Pencil() {
  return (
    <svg className="pencil" viewBox="0 0 100 40" preserveAspectRatio="none" aria-hidden="true">
      <path d="M12 7C32 1 72 1 90 7c12 5 11 19-2 25-18 7-62 8-80 1C-4 28 0 11 14 5c10-3 26-4 38-3" />
    </svg>
  );
}

function Code({ tokens }: { tokens: Token[] }) {
  return tokens.map((t, i) =>
    t.as ? (
      <span key={i} className={t.as}>
        {t.text}
      </span>
    ) : (
      t.text
    ),
  );
}

interface Props {
  code: string[];
  start: number;
  language: string;
  path?: string | null;
  /** The hidden line, shown as a gap. */
  blank?: number | null;
  /** Lines that can be picked. Only while answering. */
  selectable?: number[];
  selected?: number | null;
  onSelect?: (line: number) => void;
  /** After marking: the line to circle, and what it said originally. */
  circle?: number | null;
  original?: string | null;
  /** After marking: the line picked by mistake. */
  wrong?: number | null;
}

/** Code as line-printer paper: three plain lines, three green, numbered as in the file. */
export function Listing(p: Props) {
  const name = useId();
  const tokens = highlight(p.code, p.language);
  const pick = p.onSelect && p.selectable ? new Set(p.selectable) : null;

  return (
    <div className="listing">
      {p.path && <div className="listing-path">{p.path}</div>}
      <div className="scroll" tabIndex={pick ? undefined : 0} role="group" aria-label="Code">
        <div className="lines">
          {p.code.map((raw, i) => {
            const n = p.start + i;
            const band = Math.floor(i / 3) % 2 ? " band" : "";
            const indent = raw.length - raw.trimStart().length;
            let body: ReactNode = <Code tokens={tokens[i]} />;

            if (n === p.blank && !raw) {
              body = <span className="gap" role="img" aria-label="missing line" />;
            } else if (n === p.circle) {
              const trimmed = highlight([raw.trimStart()], p.language)[0];
              body = (
                <>
                  {" ".repeat(indent)}
                  <span className="loop">
                    <Code tokens={trimmed} />
                    <Pencil />
                  </span>
                  {p.original && (
                    <span className="fix">
                      <span className="hidden">Originally: </span>
                      {`\n${" ".repeat(indent)}${p.original}`}
                    </span>
                  )}
                </>
              );
            } else if (n === p.wrong) {
              body = (
                <>
                  {" ".repeat(indent)}
                  <span className="struck">{raw.trimStart()}</span>
                </>
              );
            }

            const cells = (
              <>
                <span className="n">{n}</span>
                <span className="t">{body}</span>
              </>
            );
            return pick?.has(n) ? (
              <label key={n} className={`line${band}`}>
                <input
                  className="hidden"
                  type="radio"
                  name={name}
                  checked={p.selected === n}
                  onChange={() => p.onSelect!(n)}
                  aria-label={`Line ${n}: ${raw.trim()}`}
                />
                {cells}
              </label>
            ) : (
              <div key={n} className={`line${band}`}>
                {cells}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
