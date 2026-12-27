# micro-viva

**Be ready for the questions.**

Upload the report, proposal or deck you have to stand behind, and the files it is based on. micro-viva
checks what your document claims against those files. Then it questions you the way a manager, client,
investor or examiner would, before they do.

![A checked proposal. One claim, a 62% cut in reply time, is highlighted in pink because the pilot results show 38%.](docs/img/claims.png)

## Why

More and more documents are written with AI, or by someone else, or in a hurry. They read well. Then
somebody asks "where does this number come from?" and the person presenting does not know.

There are tools that predict questions, tools that rehearse a talk, and tools that check citations.
Being ready takes all three at once: the hardest questions are about the claims your own files do not
support, and a good answer has to point at the evidence.

It is private practice for the person in the hot seat. It is not a test for somebody else to catch
them with, so there are no accounts, no scores to share and no way to watch someone else's practice.

## What you get

1. **Your main claims, checked.** Each one is backed up, partly backed up, contradicted by your files,
   or not in them at all, with the exact words from the file next to it.
2. **The questions to expect**, up to ten, aimed at the weakest claims first.
3. **Practice.** Answer by typing or by speaking. If the answer is vague, you are asked again. Then you
   see what a good answer covers and where the proof is.
4. **A prep sheet** to print or copy: what to fix, what to work on, and what else might come up.

It reads PDF, Word, PowerPoint, Excel, CSV, Markdown and plain text.

![Practising. A question at the top, an answer below, and what a good answer would cover.](docs/img/practice.png)

## Try it

```bash
git clone https://github.com/brej-29/micro-viva && cd micro-viva && docker compose up --build
```

Open [localhost:8000](http://localhost:8000). The example works straight away. For your own documents
it needs an AI model: a free Gemini key, any OpenAI-compatible service, or a model on your own computer
if the documents must not leave it. [docs/setup.md](docs/setup.md) covers all three, and putting it
online.

There is a command line too:

```bash
pip install git+https://github.com/brej-29/micro-viva
```

```bash
microviva check report.docx --source data/ --reader client
```

With `--strict` it exits with 1 if a source contradicts a claim, so a build can catch a stale number.

## How it works

```
document ──► main claims ──► checked against ──► questions ──► key points and ──► practice ──► prep sheet
                             your files          as the reader  a good answer      and follow-up
```

A language model reads and writes. It does not get the last word on anything that can be settled
without it:

| Decision | Who makes it |
|---|---|
| Is this quote really in the file? | [text.py](microviva/text.py) looks it up. What you see is cut from your file, not from the model's reply. No quote found, no credit and no accusation. |
| Do the numbers match? | [numbers.py](microviva/numbers.py), by arithmetic: rounding, units, percentages, and figures that can be worked out from two others. |
| Is the claim backed up? | [rules.py](microviva/rules.py), from the two answers above and the model's reading. |
| Which questions are asked? | [rules.py](microviva/rules.py): weakest claims first, no angle or claim repeated too often. |
| Did you make the point? | The model, but only if it can quote your own words back. |
| Was that a good answer? | [rules.py](microviva/rules.py). Admitting that something is not known yet earns full marks when your files do not settle it. |

`rules.py`, `numbers.py` and `text.py` cannot import the model, the network or a clock, and
[a test](tests/test_boundaries.py) fails if they ever do.

## Does it work?

Measured with a deliberately small model, Gemma 4 E4B, running on four processor cores without a
graphics card. A stronger model should do better, but that has not been measured.

**Does it notice when a claim no longer matches its source?** 79 sentences from the abstracts of 27
published papers, checked against the body of the paper. Some had a number changed or their direction
turned round ("higher" to "lower") by a script. The table shows how many were called into question.

| | Claims | Model alone | With micro-viva's checks |
|---|---|---|---|
| A number was changed | 27 | 48% | **96%** |
| The direction was turned round | 12 | 67% | 67% |
| Checked against a different paper | 13 | 100% | 100% |
| Nothing was changed, so this should be 0% | 27 | 11% | 11% |

The arithmetic is what catches wrong numbers. It cannot help with a reversed meaning, so a third of those
still get through. These papers were set aside until the checks were finished: an earlier set of 114
claims was used to improve them.

**Does it ask what real reviewers asked?** There is no sign that it does so better than a plain prompt.
Ten questions from micro-viva were compared with the points real reviewers made about the same published
papers. The same model was also simply asked for ten hard questions. A second model did the matching
without knowing which questions came from where.

| Points raised | First 12 papers (134 points) | 12 other papers (131 points), after changing how questions are chosen |
| --- | --- | --- |
| micro-viva | 22% | 15% |
| Plain prompt | 28% | 30% |
| Plain prompt, asked to keep questions short | not tested | 15% |
| micro-viva's questions about a different paper | 1% | 2% |

The plain prompt was ahead both times, by more than chance would explain. Its questions were also more
than twice as long. Asked for short ones, it did no better than micro-viva. The change to how questions
are chosen did not show a gain.

Take the percentages as rough upper limits. Of 24 matches from the second test picked at random and read
by hand, only about 4 clearly raised the reviewer's point. The rest were about the same topic. In both
tests micro-viva had only the paper, without the files behind it, so questions about claims its files
contradict were not part of this.

**Does it tell a good answer from a bad one?** Sixteen answers to questions from the example, written for
this test: good, vague, wrong, or just the claim again. 15 of 16 got the result they should. The
exception was a good answer marked too low. This is a small check, not a benchmark.

[bench](bench) has the scripts. The papers and their reviews are open access (CC BY) and come from the
PubMed Central Open Access Subset of the US National Library of Medicine, which has no part in this
project.

## Limits

- It checks a document against the files you give it, not against the world. If the source is wrong,
  the claim will still come back as backed up.
- It can miss a contradiction, and "not in your files" can mean it did not find the right passage.
  Treat both as somewhere to look.
- It does not read text inside images, scanned pages or charts pasted in as pictures.
- Speaking uses the browser's own speech recognition. Firefox does not have one, and Chrome and Safari
  may send the sound to Google or Apple. The app says so next to the button.
- It judges what you say, not how you say it.

## Development

```bash
pip install -e ".[dev]" && pytest -q && ruff check . && mypy
```

```bash
cd web && npm install && npm run dev
```

The web app runs on port 5173 and passes `/api` to a server started with `microviva serve`.

The company, the pilot and every number in [examples/help-desk](examples/help-desk) are made up. The
finished example in the app was prepared by hand to show every kind of result, and a test holds each of
its quotes and verdicts to the same rules as a real run.
