"""The pytest plugin micro-viva loads into the target project's own test run.

    record   watch the real suite: which tests reach which functions, who calls whom, and the
             arguments and results of actual calls
    check    run the suite against one edited function, and report which tests notice

Runs inside the target project's interpreter: standard library plus pytest, Python 3.9+.
"""

import base64
import importlib.machinery
import json
import os
import pickle
import sys
import threading

import mv_guard
import pytest
from mv_show import Unshowable, show

with open(os.environ["MICROVIVA_CONFIG"], encoding="utf-8") as _f:
    CONFIG = json.load(_f)

ROOT = os.path.realpath(CONFIG["root"])
MAX_KEPT = 30          # distinct calls remembered per function
MAX_WATCHED = 250      # calls examined per function before we stop looking
MAX_LINES = 5_000
OUTCOMES = {}
DURATIONS = {}
APPLIED = []


class Recorder:
    def __init__(self, targets):
        # A code object is identified by where it was defined.
        self.targets = {(os.path.join(ROOT, *t["path"].split("/")), t["first_line"], t["name"]): t
                        for t in targets}
        self.known = {}         # code object -> target or None
        self.test = None
        self.tests = {}         # key -> tests that execute it
        self.modules = {}       # key -> import name
        self.callers = {}       # key -> {ancestor key: chain of keys down to it}
        self.stacks_seen = {}
        self.calls = {}         # key -> {shown args: call}
        self.watched = {}
        self.shared = 0         # inside a fixture whose result several tests reuse
        self.unowned = set()    # ran at import or in such a fixture: tests cannot be tied to it

    def target(self, code):
        try:
            return self.known[code]
        except KeyError:
            where = (os.path.realpath(code.co_filename), code.co_firstlineno, code.co_name)
            found = self.known[code] = self.targets.get(where)
            return found

    def __call__(self, frame, event, arg):
        if event != "call":
            return None
        target = self.target(frame.f_code)
        if target is None:
            return None
        key = target["key"]
        self.modules.setdefault(key, frame.f_globals.get("__name__"))
        if self.test is None or self.shared:
            self.unowned.add(key)
        if self.test is None:
            return None
        self.tests.setdefault(key, set()).add(self.test)
        self.note_callers(key, frame)
        if not target["replayable"]:
            return None
        watched = self.watched.get(key, 0)
        kept = self.calls.setdefault(key, {})
        if watched >= MAX_WATCHED or len(kept) >= MAX_KEPT:
            return None
        self.watched[key] = watched + 1
        return self.watch_call(kept, frame)

    def note_callers(self, key, frame):
        caller = frame.f_back
        site = (key, caller.f_code if caller else None)
        count = self.stacks_seen.get(site, 0)
        if count > 20:
            return
        self.stacks_seen[site] = count + 1
        chain, ancestors, up, depth = [key], self.callers.setdefault(key, {}), caller, 0
        while up is not None and depth < 60:
            above = self.target(up.f_code)
            if above is not None and above["key"] not in chain:
                chain.insert(0, above["key"])
                ancestors.setdefault(above["key"], list(chain))
            up, depth = up.f_back, depth + 1

    def watch_call(self, kept, frame):
        code = frame.f_code
        count = code.co_argcount + code.co_kwonlyargcount
        count += bool(code.co_flags & 0x04) + bool(code.co_flags & 0x08)
        try:
            values = {n: frame.f_locals[n] for n in code.co_varnames[:count]}
            shown = ", ".join("%s=%s" % (n, show(v, ROOT)) for n, v in values.items())
            if shown in kept or len(shown) > 400:
                return None
            args = base64.b64encode(pickle.dumps(values, protocol=4)).decode()
        except Exception:   # a user's __reduce__ or property can raise anything
            return None
        lines, raising = [], [None]

        def local(frame, event, arg):
            if event == "line":
                raising[0] = None
                lines.append(frame.f_lineno)
                if len(lines) > MAX_LINES:
                    return None
            elif event == "exception":
                raising[0] = arg[0].__name__
            elif event == "return":
                try:
                    outcome = "raise " + raising[0] if raising[0] else show(arg, ROOT)
                except (Unshowable, Exception):
                    return None
                kept.setdefault(shown, {"args": args, "outcome": outcome, "test": self.test})
            return local

        return local

    def dump(self):
        return {
            "tests": {k: sorted(v) for k, v in self.tests.items()},
            "modules": self.modules,
            "callers": self.callers,
            "unowned": sorted(self.unowned),
            "calls": {k: list(v.values()) for k, v in self.calls.items() if v},
        }


RECORDER = None

if CONFIG["mode"] == "record":
    RECORDER = Recorder(CONFIG["targets"])
else:
    mutant = CONFIG.get("mutant")
    if mutant:
        _path = os.path.join(ROOT, *mutant["path"].split("/"))
        _original = importlib.machinery.SourceFileLoader.get_code

        def get_code(self, fullname):
            # Substitute in memory. The user's file is never touched, and neither is its .pyc.
            if os.path.realpath(self.path) == _path:
                APPLIED.append(fullname)
                return compile(mutant["text"], self.path, "exec", dont_inherit=True)
            return _original(self, fullname)

        importlib.machinery.SourceFileLoader.get_code = get_code
    mv_guard.install(CONFIG["scratch"])


def pytest_sessionstart(session):
    if RECORDER:   # before collection, so that calls made while importing are noticed too
        sys.settrace(RECORDER)
        threading.settrace(RECORDER)


def pytest_runtest_logstart(nodeid, location):
    if RECORDER:
        RECORDER.test = nodeid
        sys.settrace(RECORDER)   # again: a test may have replaced the tracer


def pytest_runtest_logfinish(nodeid, location):
    if RECORDER:
        RECORDER.test = None


@pytest.hookimpl(hookwrapper=True)
def pytest_fixture_setup(fixturedef, request):
    wide = RECORDER is not None and fixturedef.scope != "function"
    if wide:
        RECORDER.shared += 1
    yield
    if wide:
        RECORDER.shared -= 1


def pytest_runtest_logreport(report):
    DURATIONS[report.nodeid] = DURATIONS.get(report.nodeid, 0.0) + report.duration
    if report.failed:
        OUTCOMES[report.nodeid] = "failed"
    elif report.skipped:
        OUTCOMES.setdefault(report.nodeid, "skipped")
    elif report.when == "call":
        OUTCOMES.setdefault(report.nodeid, "passed")


def edit_missed():
    """Was the original code used in place of the edited one?

    pytest imports a few packages itself, so when one of those is the project under test, it is
    already loaded before we can substitute anything. A test that passes then proves nothing.
    """
    if not CONFIG.get("mutant") or APPLIED:
        return False
    return any(os.path.realpath(getattr(m, "__file__", None) or "") == _path
               for m in list(sys.modules.values()))


def pytest_sessionfinish(session, exitstatus):
    sys.settrace(None)
    threading.settrace(None)
    out = {"outcomes": OUTCOMES, "durations": DURATIONS, "exit": int(exitstatus),
           "edit_missed": edit_missed(),
           "sys_path": [p for p in sys.path if p != os.path.dirname(__file__)]}
    if RECORDER:
        out.update(RECORDER.dump())
    with open(CONFIG["out"], "w", encoding="utf-8") as f:
        json.dump(out, f)
