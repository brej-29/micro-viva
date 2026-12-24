"""Drives the target project's own interpreter: record its tests, replay calls, try mutants.

Nothing in here interprets the results. It starts processes, hands them JSON and reads JSON back.
"""

from __future__ import annotations

import concurrent.futures as futures
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .mutate import Mutant
from .source import Function, Project

PAYLOAD = Path(__file__).parent / "payload"
WORKERS = max(1, min(4, (os.cpu_count() or 2) - 1))


class EngineError(RuntimeError):
    """Something about the target project stopped us. The message says what to do about it."""


def find_python(root: Path, override: str | None = None) -> str:
    """The interpreter that can already run this project's tests."""
    if override:
        found = shutil.which(override) or (override if Path(override).exists() else None)
        if not found:
            raise EngineError(f"No Python interpreter at {override!r}.")
        return os.path.abspath(found)   # not resolve(): a venv's python is a symlink that matters
    homes = [root / ".venv", root / "venv"]
    if os.environ.get("VIRTUAL_ENV"):
        homes.append(Path(os.environ["VIRTUAL_ENV"]))
    for home in homes:
        for rel in ("bin/python", "Scripts/python.exe"):
            if (home / rel).exists():
                return str(home / rel)
    return sys.executable


@dataclass
class Replay:
    outcome: dict[str, str]
    last: int
    hits: dict[int, int]
    steps: int
    call: str = ""
    receiver: str | None = None


class Engine:
    def __init__(self, project: Project, python: str, test_args: list[str] | None = None,
                 timeout: float = 300) -> None:
        self.project = project
        self.python = python
        self.test_args = test_args or []
        self.timeout = timeout
        self.scratch = Path(tempfile.mkdtemp(prefix="microviva-"))
        self.sys_path: list[str] = []

    def close(self) -> None:
        shutil.rmtree(self.scratch, ignore_errors=True)

    def __enter__(self) -> Engine:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    # ------------------------------------------------------------------ processes

    def _env(self, seed: int, own_tmp: bool) -> dict[str, str]:
        env = dict(os.environ)
        root = self.project.root
        paths = [str(PAYLOAD), str(root)]
        if (root / "src").is_dir():
            paths.insert(1, str(root / "src"))
        if env.get("PYTHONPATH"):
            paths.append(env["PYTHONPATH"])
        env.update(PYTHONPATH=os.pathsep.join(paths), PYTHONHASHSEED=str(seed),
                   PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
        env.pop("PYTEST_ADDOPTS", None)
        if own_tmp:
            tmp = self.scratch / "tmp"
            tmp.mkdir(exist_ok=True)
            env.update(TMPDIR=str(tmp), TEMP=str(tmp), TMP=str(tmp))
        return env

    def _pytest(self, config: dict[str, Any], args: list[str], *, guarded: bool,
                timeout: float) -> dict[str, Any]:
        run_id = uuid.uuid4().hex[:10]
        out, cfg = self.scratch / f"{run_id}.out.json", self.scratch / f"{run_id}.cfg.json"
        config = {**config, "root": str(self.project.root), "out": str(out),
                  "scratch": str(self.scratch)}
        cfg.write_text(json.dumps(config), encoding="utf-8")
        cmd = [self.python, "-m", "pytest", "-p", "mv_pytest", "-p", "no:cacheprovider",
               # Project options often enable coverage or xdist, which fight over sys.settrace.
               "-o", "addopts=", "-q", "--no-header", "--tb=no",
               "--continue-on-collection-errors", "--rootdir",
               str(self.project.root)]
        if guarded:
            cmd += ["--basetemp", str(self.scratch / f"{run_id}.tmp")]
        env = self._env(0, own_tmp=guarded)
        env["MICROVIVA_CONFIG"] = str(cfg)
        try:
            proc = subprocess.run([*cmd, *args], cwd=self.project.root, env=env, text=True,
                                  capture_output=True, timeout=timeout, encoding="utf-8",
                                  errors="replace", stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            return {"exit": "timeout", "outcomes": {}, "log": ""}
        log = (proc.stdout + "\n" + proc.stderr).strip()
        if not out.exists():
            return {"exit": "crashed", "outcomes": {}, "log": log}
        return {**json.loads(out.read_text(encoding="utf-8")), "log": log}

    # ------------------------------------------------------------------ the three jobs

    def record(self) -> dict[str, Any]:
        """Run the project's tests once, watching every function we know about."""
        probe = subprocess.run([self.python, "-c", "import pytest"], capture_output=True, text=True)
        if probe.returncode:
            raise EngineError(
                f"pytest is not installed for {self.python}.\n"
                "micro-viva learns how your code behaves by watching your tests run. Point it at "
                "the environment that runs them with --python, or install pytest there.")
        targets = [{"path": f.path, "first_line": f.first_line, "name": f.name, "key": f.key,
                    "replayable": f.replayable} for f in self.project.functions.values()]
        seen = self._pytest({"mode": "record", "targets": targets}, self.test_args,
                            guarded=False, timeout=self.timeout)
        if seen["exit"] == "timeout":
            raise EngineError(f"The test suite did not finish within {self.timeout:.0f}s. Pass a "
                              "faster subset with --tests, or raise --timeout.")
        tail = "\n".join(seen["log"].splitlines()[-15:])
        if not any(v == "passed" for v in seen["outcomes"].values()):
            raise EngineError(f"No passing tests to learn from. pytest said:\n\n{tail}")
        if not seen.get("tests"):
            raise EngineError(
                "The tests passed but never ran any function in this folder. They are probably "
                f"importing an installed copy instead. Try an editable install.\n\n{tail}")
        self.sys_path = seen["sys_path"]
        return seen

    def replay(self, jobs: list[dict[str, Any]], mutants: dict[str, str], *, seconds: float,
               seeds: tuple[int, int] = (1, 2)) -> dict[str, Replay]:
        """Run every job twice, in separate processes with different hash seeds.

        Only results that agree survive. That removes set ordering, clocks, randomness and object
        identity without having to recognise any of them.
        """
        if not jobs:
            return {}
        # Keep one function's jobs together: they share an import and a mutation target.
        groups: dict[str, list[dict[str, Any]]] = {}
        for job in jobs:
            groups.setdefault(job["module"], []).append(job)
        shards: list[list[dict[str, Any]]] = [[] for _ in range(max(1, WORKERS // 2))]
        for group in sorted(groups.values(), key=len, reverse=True):
            min(shards, key=len).extend(group)
        shards = [s for s in shards if s]

        def one(shard: list[dict[str, Any]], seed: int) -> dict[str, dict[str, Any]]:
            run_id = uuid.uuid4().hex[:10]
            job_file, out = self.scratch / f"{run_id}.jobs.json", self.scratch / f"{run_id}.jsonl"
            used = {j["mutant"] for j in shard if j.get("mutant") is not None}
            job_file.write_text(json.dumps({
                "root": str(self.project.root), "sys_path": self.sys_path, "jobs": shard,
                "scratch": str(self.scratch), "seconds": seconds,
                "mutants": {k: mutants[k] for k in used}}), encoding="utf-8")
            try:
                subprocess.run([self.python, str(PAYLOAD / "mv_replay.py"), str(job_file),
                                str(out)], cwd=self.project.root, env=self._env(seed, own_tmp=True),
                               capture_output=True, timeout=seconds + 15, stdin=subprocess.DEVNULL)
            except subprocess.TimeoutExpired:
                pass   # one job hung; everything before it was already written
            if not out.exists():
                return {}
            rows = (line for line in out.read_text(encoding="utf-8").splitlines()
                    if line.endswith("}"))
            return {r["id"]: r for r in map(json.loads, rows)}

        with futures.ThreadPoolExecutor(WORKERS) as pool:
            runs = {seed: [pool.submit(one, s, seed) for s in shards] for seed in seeds}
            first, second = ({k: v for f in runs[s] for k, v in f.result().items()} for s in seeds)
        agreed = {}
        for key, row in first.items():
            other = second.get(key)
            if other is None or "error" in row or row != other:
                continue
            agreed[key] = Replay(row["outcome"], row["last"],
                                 {int(k): v for k, v in row["hits"].items()}, row["steps"],
                                 row.get("call", ""), row.get("receiver"))
        return agreed

    def check(self, mutant: Mutant | None, tests: list[str], timeout: float
              ) -> dict[str, str] | None:
        """Outcome per test with one edit applied, or None if the run is not usable evidence."""
        config: dict[str, Any] = {"mode": "check"}
        if mutant:
            path = self.project.functions[mutant.function].path
            config["mutant"] = {"path": path, "text": mutant.text}
        seen = self._pytest(config, tests, guarded=True, timeout=timeout)
        if seen["exit"] not in (0, 1) or not seen["outcomes"] or seen["edit_missed"]:
            return None   # hung, crashed, broke at import, or never ran the edited code
        return seen["outcomes"]


def base_test(nodeid: str) -> str:
    """`t.py::test_x[1-2]` and `t.py::test_x[3-4]` are the same test to a reader."""
    head, sep, rest = nodeid.partition("::")
    return head + sep + rest.split("[", 1)[0]


def merge_outcomes(outcomes: dict[str, str]) -> dict[str, str]:
    """Collapse parametrised cases: one failing case fails the test."""
    merged: dict[str, str] = {}
    rank = {"failed": 2, "passed": 1, "skipped": 0}
    for nodeid, outcome in outcomes.items():
        base = base_test(nodeid)
        if rank[outcome] >= rank.get(merged.get(base, ""), -1):
            merged[base] = outcome
    return merged


def job(fn: Function, module: str, args: str, job_id: str, *, mutant: str | None = None,
        nearby: int | None = None, describe: bool = False) -> dict[str, Any]:
    return {"id": job_id, "module": module, "qualname": fn.qualname, "args": args,
            "mutant": mutant, "nearby": nearby, "describe": describe}
