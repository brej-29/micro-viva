import { useState, useSyncExternalStore } from "react";
import { Link, useLocation } from "wouter";
import { type Snapshot, api } from "../api";
import {
  COUNTS,
  CopyLink,
  Problem,
  Segments,
  TIMES,
  Waiting,
  useAction,
  useLoad,
  useTitle,
} from "../parts/common";
import { ImportProject } from "../parts/ImportProject";
import { allowance, examCsv, percent, plural } from "../text";
import { ProjectSummary } from "./Prepare";
import { ReportBody } from "./Report";

export function ExamNew() {
  const [title, setTitle] = useState("");
  const [same, setSame] = useState(0);
  const [project, setProject] = useState<Snapshot | null>(null);
  const [questions, setQuestions] = useState(15);
  const [seconds, setSeconds] = useState(120);
  const [written, setWritten] = useState(true);
  const [showReport, setShowReport] = useState(false);
  const { busy, error, run } = useAction();
  const [, go] = useLocation();
  useTitle("Set an exam");
  const ready = title.trim() && (!same || project);

  return (
    <div className="stack" style={{ gap: "2rem" }}>
      <div className="stack">
        <h1>Set an exam</h1>
        <p>
          You get two links: one to share, and a private one for the results. No accounts, for you
          or for them.
        </p>
      </div>
      <div className="field">
        <label htmlFor="title">Title</label>
        <input
          id="title"
          type="text"
          maxLength={120}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
      </div>
      <Segments
        legend="What are they asked about?"
        options={[
          { value: 0, label: "Their own project" },
          { value: 1, label: "One shared project" },
        ]}
        value={same}
        onChange={setSame}
      />
      {same === 1 &&
        (project ? (
          <div className="stack">
            <h2>{project.label}</h2>
            <ProjectSummary project={project} />
            <button className="button" onClick={() => setProject(null)}>
              Use a different project
            </button>
          </div>
        ) : (
          <ImportProject onDone={setProject} />
        ))}
      <Segments
        legend="Questions, at most"
        hint="15 gives a noticeably narrower range than 10."
        options={COUNTS}
        value={questions}
        onChange={setQuestions}
      />
      <Segments
        legend="Time for each"
        hint="A limit makes it harder to look things up. The server enforces it."
        options={TIMES}
        value={seconds}
        onChange={setSeconds}
      />
      <div className="stack">
        <label className="check">
          <input type="checkbox" checked={written} onChange={(e) => setWritten(e.target.checked)} />
          End with one written answer for you to read (not scored)
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={showReport}
            onChange={(e) => setShowReport(e.target.checked)}
          />
          Let each person see their own report, with the answers
        </label>
      </div>
      <button
        className="button main"
        disabled={busy || !ready}
        onClick={() =>
          run(async () => {
            const e = await api.createExam({
              title,
              questions,
              seconds,
              written,
              show_report: showReport,
              snapshot_id: same ? project!.id : null,
            });
            go(`/exams/${e.code}/results#${e.key}`);
          })
        }
      >
        Create the exam
      </button>
      <Problem>{error}</Problem>
    </div>
  );
}

export function ExamJoin({ code }: { code: string }) {
  const { data: exam, error } = useLoad(() => api.exam(code), code);
  const [name, setName] = useState("");
  const [project, setProject] = useState<Snapshot | null>(null);
  const action = useAction();
  const [, go] = useLocation();
  useTitle(exam?.title ?? "");
  if (!exam) return <Waiting error={error} what="the exam" />;
  const needsProject = !exam.project;

  return (
    <div className="stack" style={{ gap: "2rem" }}>
      <div className="stack">
        <h1>{exam.title}</h1>
        <p>
          Up to {exam.limit} questions about{" "}
          {exam.project ? <strong>{exam.project}</strong> : "your own project"}
          {exam.seconds
            ? `, with ${allowance(exam.seconds)} for each. The clock starts when a question appears`
            : ", with no time limit"}
          .{exam.written && " Then one answer in your own words."}
        </p>
        <p>
          Your examiner sees every answer and how long it took.{" "}
          {exam.show_report ? "You get the report too." : "Only they get the report."} If you don’t
          know something, say so: it costs no more than a wrong guess.
        </p>
      </div>
      <div className="field">
        <label htmlFor="name">Your name</label>
        <input
          id="name"
          type="text"
          autoComplete="name"
          maxLength={120}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
      </div>
      {needsProject &&
        (project ? (
          <div className="stack">
            <h2>{project.label}</h2>
            <ProjectSummary project={project} />
          </div>
        ) : (
          <ImportProject onDone={setProject} />
        ))}
      <button
        className="button main"
        disabled={action.busy || !name.trim() || (needsProject && !project)}
        onClick={() =>
          action.run(async () =>
            go(`/viva/${(await api.join(code, name, project?.id ?? null)).id}`),
          )
        }
      >
        Start the exam
      </button>
      <Problem>{action.error}</Problem>
    </div>
  );
}

/** The examiner's key travels after the #, which browsers never send to a server. */
function useKey() {
  return useSyncExternalStore(
    (f) => {
      window.addEventListener("hashchange", f);
      return () => window.removeEventListener("hashchange", f);
    },
    () => location.hash.slice(1),
  );
}

export function ExamResults({ code }: { code: string }) {
  const key = useKey();
  const { data: exam, error, reload } = useLoad(() => api.results(code, key), code + key);
  const action = useAction();
  const [, go] = useLocation();
  const [sure, setSure] = useState(false);
  useTitle(exam ? `${exam.title} results` : "");
  if (!exam) return <Waiting error={error} what="the results" />;

  function download() {
    const url = URL.createObjectURL(
      new Blob(["\ufeff" + examCsv(exam!.vivas)], { type: "text/csv" }),
    );
    const a = Object.assign(document.createElement("a"), {
      href: url,
      download: `${exam!.title}.csv`,
    });
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="stack gap-l wide">
      <div className="stack">
        <h1>{exam.title}</h1>
        <CopyLink
          label="Share this with the people taking it"
          url={`${location.origin}/exams/${exam.code}`}
        />
        <CopyLink label="Keep this one to yourself" url={location.href} />
        <p className="quiet small">
          Bookmark this page. The private link is the only way back to the results, and it cannot be
          recovered.
        </p>
      </div>
      <section className="stack wide">
        <h2>
          {exam.vivas.length ? plural(exam.vivas.length, "sitting") : "Nobody has started yet"}
        </h2>
        {exam.vivas.length > 0 && (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Project</th>
                  <th>Result</th>
                  <th className="num">Score</th>
                  <th className="num">Likely range</th>
                  <th className="num">Right</th>
                </tr>
              </thead>
              <tbody>
                {exam.vivas.map((v) => (
                  <tr key={v.id}>
                    <td>
                      <Link href={`/exams/${exam.code}/results/${v.id}#${key}`}>{v.candidate}</Link>
                    </td>
                    <td>{v.url ? <a href={v.url}>{v.label}</a> : v.label}</td>
                    <td>{v.status === "done" ? v.headline : "In progress"}</td>
                    <td className="num">{v.asked ? percent(v.score) : ""}</td>
                    <td className="num">
                      {v.asked ? `${percent(v.low)} to ${percent(v.high)}` : ""}
                    </td>
                    <td className="num">
                      {v.right} of {v.asked}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="row">
          <button className="button" onClick={reload}>
            Refresh
          </button>
          {exam.vivas.length > 0 && (
            <button className="button" onClick={download}>
              Download as a spreadsheet
            </button>
          )}
          {sure ? (
            <button
              className="button"
              disabled={action.busy}
              onClick={() =>
                action.run(async () => {
                  await api.deleteExam(code, key);
                  go("/", { replace: true });
                })
              }
            >
              Yes, delete the exam and every result
            </button>
          ) : (
            <button className="button" onClick={() => setSure(true)}>
              Delete this exam
            </button>
          )}
        </div>
        <Problem>{action.error}</Problem>
        <p className="quiet small">
          Nothing here watches the person or detects AI. For anything that matters, have them sit it
          in the room with you, and talk through the report afterwards.
        </p>
      </section>
    </div>
  );
}

export function ExamResult({ code, id }: { code: string; id: string }) {
  const key = useKey();
  const { data, error } = useLoad(() => api.result(code, key, id), code + key + id);
  useTitle(data ? `${data.candidate} report` : "");
  if (!data) return <Waiting error={error} what="the report" />;
  return (
    <div className="stack gap-l wide">
      <p className="no-print">
        <Link href={`/exams/${code}/results#${key}`}>All results</Link>
      </p>
      <ReportBody report={data} />
    </div>
  );
}
