import { useEffect } from "react";
import { Link, Route, Switch, useLocation } from "wouter";
import { BriefPage } from "./pages/Brief";
import { Home } from "./pages/Home";
import { RehearsePage } from "./pages/Rehearse";
import { SheetPage } from "./pages/Sheet";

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
  // Braces matter: newer browsers return a promise here, which React would take for a cleanup.
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [path]);
  return (
    <>
      <header className="top">
        <Link className="brand" href="/">
          micro-viva
        </Link>
      </header>
      <main>
        <Switch>
          <Route path="/" component={Home} />
          <Route path="/d/:id">
            {(p) => <BriefPage key={p.id} id={p.id} />}
          </Route>
          <Route path="/r/:id">
            {(p) => <RehearsePage key={p.id} id={p.id} />}
          </Route>
          <Route path="/r/:id/sheet">
            {(p) => <SheetPage key={p.id} id={p.id} />}
          </Route>
          <Route component={NotFound} />
        </Switch>
      </main>
      <footer className="foot">
        <span>
          Anyone with the link to a document can open it, so share links with
          care.
        </span>
        <a href="https://github.com/brej-29/micro-viva">
          Source and self-hosting
        </a>
      </footer>
    </>
  );
}
