import { useEffect } from "react";
import { Link, Route, Switch, useLocation } from "wouter";
import { useAbout } from "./parts/common";
import { ExamJoin, ExamNew, ExamResult, ExamResults } from "./pages/Exam";
import { Home } from "./pages/Home";
import { Prepare } from "./pages/Prepare";
import { ReportPage } from "./pages/Report";
import { Sitting } from "./pages/Sitting";

function NotFound() {
  return (
    <div className="stack">
      <h1>There is no page here</h1>
      <p>The link may be cut short. Check you copied all of it.</p>
      <Link className="button" href="/">
        Go to the start page
      </Link>
    </div>
  );
}

export function App() {
  const [path] = useLocation();
  const days = useAbout().data?.retention_days;
  // Braces matter: newer browsers return a promise here, which React would take for a cleanup.
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [path]);
  return (
    <>
      <header className="bar-top">
        <div>
          <Link className="brand" href="/">
            micro-viva
          </Link>
          <nav>
            <Link href="/exams/new">Set an exam</Link>
          </nav>
        </div>
      </header>
      <main>
        <Switch>
          <Route path="/" component={Home} />
          <Route path="/prepare/:id">{(p) => <Prepare key={p.id} id={p.id} />}</Route>
          <Route path="/viva/:id">{(p) => <Sitting key={p.id} id={p.id} />}</Route>
          <Route path="/viva/:id/report">{(p) => <ReportPage key={p.id} id={p.id} />}</Route>
          <Route path="/exams/new" component={ExamNew} />
          <Route path="/exams/:code">{(p) => <ExamJoin key={p.code} code={p.code} />}</Route>
          <Route path="/exams/:code/results">{(p) => <ExamResults code={p.code} />}</Route>
          <Route path="/exams/:code/results/:id">
            {(p) => <ExamResult code={p.code} id={p.id} />}
          </Route>
          <Route component={NotFound} />
        </Switch>
      </main>
      <footer className="foot">
        <div>
          <span>Your code is read, never run{days ? `, and deleted after ${days} days` : ""}.</span>
          <a href="https://github.com/brej-29/micro-viva">Source and self-hosting</a>
        </div>
      </footer>
    </>
  );
}
