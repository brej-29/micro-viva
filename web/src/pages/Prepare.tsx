import { useState } from "react";
import { useLocation } from "wouter";
import { type Snapshot, api } from "../api";
import {
  COUNTS,
  Problem,
  Segments,
  TIMES,
  Waiting,
  useAction,
  useLoad,
  useTitle,
} from "../parts/common";
import { plural } from "../text";

export function ProjectSummary({ project }: { project: Snapshot }) {
  const p = project.profile;
  return (
    <p>
      Found {plural(p.functions, "function")} in {plural(p.files, "file")}
      {p.pull_request ? ", and kept to the ones this pull request changes" : ""}. That supports{" "}
      {plural(p.questions, "question")}.
      {p.skipped > 0 &&
        ` ${plural(p.skipped, "file")} left out as too large, generated or unreadable.`}
    </p>
  );
}

export function Prepare({ id }: { id: string }) {
  const { data: project, error } = useLoad(() => api.snapshot(id), id);
  const [questions, setQuestions] = useState(10);
  const [seconds, setSeconds] = useState(0);
  const action = useAction();
  const [, go] = useLocation();
  useTitle(project?.label ?? "");
  if (!project) return <Waiting error={error} what="your project" />;

  return (
    <div className="stack gap-l">
      <div className="stack">
        <h1>{project.label}</h1>
        <ProjectSummary project={project} />
      </div>
      <div className="two">
        <form
          className="stack"
          style={{ gap: "1.6rem" }}
          onSubmit={(e) => {
            e.preventDefault();
            action.run(async () => go(`/viva/${(await api.start(id, questions, seconds)).id}`));
          }}
        >
          <Segments
            legend="Questions, at most"
            hint="It stops early once the result is clear."
            options={COUNTS}
            value={questions}
            onChange={setQuestions}
          />
          <Segments legend="Time for each" options={TIMES} value={seconds} onChange={setSeconds} />
          <p className="quiet small">
            Answer without the code open. Looking things up only spoils the result for you.
          </p>
          <button className="button main" disabled={action.busy}>
            Start
          </button>
          <Problem>{action.error}</Problem>
        </form>
        <section>
          <table>
            <thead>
              <tr>
                <th>Part of the project</th>
                <th className="num">Questions</th>
              </tr>
            </thead>
            <tbody>
              {project.profile.areas.map((a) => (
                <tr key={a.name}>
                  <td>
                    <code>{a.name}</code>
                  </td>
                  <td className="num">{a.questions}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </div>
  );
}
