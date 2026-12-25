import { useId } from "react";
import { Pencil } from "./Listing";

interface Props {
  choices: string[];
  selected: number | null;
  onSelect?: (n: number) => void;
  /** Set once the question has been marked. */
  answer?: number;
}

export function Choices({ choices, selected, onSelect, answer }: Props) {
  const name = useId();
  const marked = answer !== undefined;
  return (
    <div className="choices" role={marked ? undefined : "radiogroup"} aria-label="Answers">
      {choices.map((c, n) => {
        const key = <span className="key">{n + 1}</span>;
        if (marked) {
          const right = n === answer;
          return (
            <div key={n} className="choice">
              {key}
              <span className="loop">
                <code className={n === selected && !right ? "struck" : undefined}>{c}</code>
                {right && <Pencil />}
                {right && <span className="hidden"> (right answer)</span>}
                {n === selected && !right && <span className="hidden"> (your answer)</span>}
              </span>
            </div>
          );
        }
        return (
          <label key={n} className="choice">
            <input
              type="radio"
              name={name}
              checked={selected === n}
              onChange={() => onSelect?.(n)}
            />
            {key}
            <code>{c}</code>
          </label>
        );
      })}
    </div>
  );
}
