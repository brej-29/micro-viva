"""Does it tell a good answer from a bad one?

Four kinds of answer to four questions from the made-up help desk example, with the result each one
should get. Good answers are worded unlike the key points, so matching words is not enough.

    python -m bench.answers      # uses MODEL_URL and MODEL
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from microviva import answers, rules
from microviva.config import Settings
from microviva.model import Model
from microviva.questions import READERS
from microviva.reading import Passage

EXAMPLE = Path(answers.__file__).parent / "example" / "example.json"

GOOD, REPEAT, VAGUE, WRONG = "good", "claim repeated", "vague", "wrong figure"
WANTED = {
    GOOD: {rules.STRONG},
    REPEAT: {rules.STUCK},
    VAGUE: {rules.STUCK, rules.SHAKY},
    WRONG: {rules.STUCK, rules.SHAKY},
}
CASES = [
    (0, GOOD, "You're right, and I'm correcting it. We went from nine point four hours down to five "
     "point eight on average, so it's about 38 percent. By the last fortnight we had got to 4.2."),
    (0, REPEAT, "The pilot data is very clear. We cut the first reply time by 62%, no question."),
    (0, VAGUE, "It depends how you measure it, but the improvement was significant either way."),
    (0, WRONG, "It went from 9.4 hours to 3.6 hours by the end of the pilot, which is 62%."),
    (1, GOOD, "Honestly you shouldn't yet, we only ever ran it on billing. Seven in ten billing "
     "tickets fit a canned reply and for technical it's only one in four. I'd run a four week trial "
     "on technical first and only then sign for the rest."),
    (1, REPEAT, "We expect the same improvement on every queue, that is what the pilot showed us."),
    (1, VAGUE, "Every queue is a bit different of course, but we are confident it will work out."),
    (1, WRONG, "Because about 70% of technical questions match a saved answer, same as billing."),
    (2, GOOD, "Year one is 63,500: 42 for the licence, 15 for setup and six and a half for training. "
     "We're also tied in for two years, and getting out early means paying 60% of what's left."),
    (2, REPEAT, "It will cost 42,000 a year, and it pays for itself within nine months."),
    (2, VAGUE, "There are some one-off costs on top of the licence, but nothing unusual."),
    (2, WRONG, "42,000 all in. Setup is free and we can cancel at any time without a fee."),
    (3, GOOD, "Not quite, no. They gave our own people 4.4 out of 5 and the automatic ones 3.6. "
     "47 of them had to write back because it missed their question. And fewer than one in ten "
     "replied at all, 286 out of 3,317, so I would treat it with care."),
    (3, REPEAT, "Yes. Customers liked it and rated it as highly as replies from our own staff."),
    (3, VAGUE, "Most people seemed happy with it. There is always some negative feedback."),
    (3, WRONG, "Yes, automated replies scored 4.4 out of 5, which is the same as our agents."),
]  # fmt: skip


def main() -> None:
    settings = Settings()
    model = Model(settings)
    example = json.loads(EXAMPLE.read_text())
    passages = [Passage(**p) for part in example["passages"] for p in part]

    def one(case: tuple[int, str, str]) -> tuple[str, dict]:
        n, _, said = case
        q = example["result"]["questions"][n]
        near = [passages[i] for i in q["passages"]]
        got = answers.judge(
            model, q, [(q["text"], said)], near, READERS["manager"][1], in_doubt=passages[0].file
        )
        proven = [p["evidence"] is not None for p in q["points"]]
        return rules.outcome(got["points"], proven, len(got["mistakes"])), got

    with ThreadPoolExecutor(settings.model_parallel) as pool:
        results = list(pool.map(one, CASES))
    right = 0
    for (n, kind, _), (outcome, got) in zip(CASES, results, strict=True):
        ok = outcome in WANTED[kind]
        right += ok
        wrong = [m["why"] for m in got["mistakes"]]
        print(f"{'ok ' if ok else 'NO '} {n} {kind:15}{outcome:8}{got['points']} {wrong}")
        print(f"      {got['comment']}\n      > {got['follow_up']}")
    print(f"{right} of {len(CASES)} judged as they should be by {model.name}")


if __name__ == "__main__":
    main()
