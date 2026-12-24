"""Run one function again, in isolation, on arguments it really received.

Reads a job file and writes one JSON line per finished job. The same worker replays the original
code (to prove an answer) and edited code (to find out what a misreading would have produced).

Runs inside the target project's interpreter: standard library only, Python 3.9+.
"""

import base64
import contextlib
import functools
import importlib
import inspect
import io
import itertools
import json
import os
import pickle
import sys
import time

import mv_guard
from mv_show import show

LINE_BUDGET = 20_000


class OutOfBudget(BaseException):
    """BaseException so that a broad `except Exception` in the user's code cannot swallow it."""


def resolve(module, qualname):
    """The plain function behind a name, whatever staticmethod/property/cache is around it."""
    owner = module
    *parents, name = qualname.split(".")
    for part in parents:
        owner = getattr(owner, part)
    found = inspect.getattr_static(owner, name)
    bound = "self" if parents else ""
    while not inspect.isfunction(found):
        if isinstance(found, staticmethod):
            found, bound = found.__func__, "static"
        elif isinstance(found, classmethod):
            found, bound = found.__func__, "class"
        elif isinstance(found, property):
            found, bound = found.fget, "property"
        elif isinstance(found, functools.cached_property):
            found, bound = found.func, "property"
        elif hasattr(found, "__wrapped__"):
            found = found.__wrapped__
        else:
            raise LookupError(qualname)
    return found, bound


def find_code(code, name, first_line):
    if code.co_name == name and code.co_firstlineno == first_line:
        return code
    for const in code.co_consts:
        if inspect.iscode(const):
            found = find_code(const, name, first_line)
            if found:
                return found
    return None


def bind(fn, values):
    args, kwargs = [], {}
    for p in inspect.signature(fn).parameters.values():
        if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD):
            args.append(values[p.name])
        elif p.kind is p.VAR_POSITIONAL:
            args.extend(values[p.name])
        elif p.kind is p.KEYWORD_ONLY:
            kwargs[p.name] = values[p.name]
        else:
            kwargs.update(values[p.name])
    return args, kwargs


def describe(fn, bound, qualname, values, root):
    """How a person would write this call: defaults left out, the receiver shown separately."""
    params = list(inspect.signature(fn).parameters.values())
    receiver = None
    if bound in ("self", "class", "property") and params:
        receiver = show(values[params[0].name], root)
        params = params[1:]
    parts = []
    # `f(x, True, 0, None)` is unreadable.
    named = sum(p.kind is p.POSITIONAL_OR_KEYWORD for p in params) > 3
    for p in params:
        value = values[p.name]
        if p.kind is p.VAR_POSITIONAL:
            parts += [show(v, root) for v in value]
            named = named or not value
        elif p.kind is p.VAR_KEYWORD:
            parts += ["%s=%s" % (k, show(v, root)) for k, v in value.items()]
        else:
            if p.default is not p.empty and _same(p.default, value, root):
                named = True
                continue
            named = named or p.kind is p.KEYWORD_ONLY
            bare = not named or p.kind is p.POSITIONAL_ONLY or (not parts and p is params[0])
            parts.append(show(value, root) if bare else "%s=%s" % (p.name, show(value, root)))
    name = qualname.rsplit(".", 1)[-1]
    if bound == "self":
        call = "self.%s(%s)" % (name, ", ".join(parts))
        if name.startswith("__"):
            call = "%s(%s)" % (qualname, ", ".join(["self", *parts]))
    elif bound == "property":
        call = "self." + name
    elif bound == "class":
        call, receiver = "%s(%s)" % (qualname, ", ".join(parts)), None
    else:
        call = "%s(%s)" % (qualname, ", ".join(parts))
    return call, (receiver if bound in ("self", "property") else None)


def _same(default, value, root):
    try:
        return show(default, root) == show(value, root)
    except Exception:
        return False


def nudged(value):
    """Other values a person could mistake this one for, closest first."""
    kind = type(value)
    if kind is bool:
        return [not value]
    if kind is int:
        return [value + 1, value - 1, value * 2, value + 10, -value]
    if kind is str and value:
        middle = len(value) // 2
        return [value[:-1], value + value[-1], value[1:], value[:middle] + value[middle + 1:],
                value.swapcase(), value[middle:] + value[:middle]]
    if kind in (list, tuple) and value:
        return [value[:-1], value + value[-1:], value[1:], value[::-1]]
    if kind is dict and value:
        items = list(value.items())
        return [dict(items[:-1]), dict(items[1:])]
    return []


def nearby(values):
    """The same call with one argument nudged. What it returns is a near miss worth offering."""
    turns = itertools.zip_longest(*([(name, new) for new in nudged(value) if new != value]
                                    for name, value in values.items()))
    for turn in turns:   # every argument once, before any argument twice
        for change in turn:
            if change:
                yield {**values, change[0]: change[1]}


def run(fn, values, root, is_method):
    """Outcome plus the exact lines executed."""
    args, kwargs = bind(fn, values)
    before = show(args[0], root) if is_method and args else None
    lines, depth, code = [], [0], fn.__code__
    outer = []

    def tracer(frame, event, arg):
        if frame.f_code is not code:
            return None
        depth[0] += 1
        mine = depth[0] == 1   # recursion has its own lines; the question is about this call

        def local(frame, event, arg):
            if event == "line":
                lines.append(None)
                if len(lines) > LINE_BUDGET:
                    raise OutOfBudget
                if mine:
                    outer.append(frame.f_lineno)
            return local

        return local

    sys.settrace(tracer)
    try:
        value = fn(*args, **kwargs)
    except Exception as exc:
        sys.settrace(None)
        if isinstance(exc, mv_guard.Blocked):
            raise
        return {"kind": "raise", "value": type(exc).__name__}, outer
    finally:
        sys.settrace(None)
    if inspect.isgenerator(value) or inspect.iscoroutine(value):
        raise ValueError("lazy result")
    if value is None and before is not None:
        after = show(args[0], root)
        if after != before:
            return {"kind": "state", "value": after}, outer
    return {"kind": "return", "value": show(value, root)}, outer


def main(job_path, out_path):
    with open(job_path, encoding="utf-8") as f:
        spec = json.load(f)
    root = os.path.realpath(spec["root"])
    sys.path[:0] = [p for p in spec["sys_path"] if p not in sys.path]
    sys.dont_write_bytecode = True
    out = open(out_path, "w", encoding="utf-8")   # noqa: SIM115 - before the guard goes up
    mv_guard.install(spec["scratch"])
    deadline = time.monotonic() + spec["seconds"]
    codes = {}

    for job in spec["jobs"]:
        if time.monotonic() > deadline:
            break
        result = {"id": job["id"]}
        fn = original = None
        try:
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                module = importlib.import_module(job["module"])
                fn, bound = resolve(module, job["qualname"])
                original = fn.__code__
                for item in list(vars(module).values()):
                    if hasattr(item, "__wrapped__") and callable(getattr(item, "cache_clear", 0)):
                        item.cache_clear()
                values = pickle.loads(base64.b64decode(job["args"]))
                if job.get("nearby") is not None:
                    values = next(itertools.islice(nearby(values), job["nearby"], None))
                if job.get("describe"):
                    result["call"], result["receiver"] = describe(
                        fn, bound, job["qualname"], values, root)
                if job.get("mutant") is not None:
                    index = job["mutant"]
                    if index not in codes:
                        compiled = compile(spec["mutants"][index], original.co_filename, "exec",
                                           dont_inherit=True)
                        codes[index] = find_code(compiled, original.co_name,
                                                 original.co_firstlineno)
                    fn.__code__ = codes[index]
                result["outcome"], lines = run(fn, values, root, bound in ("self", "property"))
                result["last"] = lines[-1] if lines else 0
                hits = {}
                for line in lines:
                    hits[line] = hits.get(line, 0) + 1
                result["hits"] = hits
                result["steps"] = len(lines)
        except (Exception, OutOfBudget, SystemExit) as exc:   # includes StopIteration above
            result = {"id": job["id"], "error": "%s: %s" % (type(exc).__name__, str(exc)[:200])}
        finally:
            sys.settrace(None)
            if fn is not None and original is not None:
                fn.__code__ = original
        out.write(json.dumps(result) + "\n")
        out.flush()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
