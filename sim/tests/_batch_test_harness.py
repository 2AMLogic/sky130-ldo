"""Shared batch test harness for the `klt sim` backend suites (issue #871).

The runner loader and the mocked batch infrastructure that every batch suite
under `sim/tests/` imports -- `test_corner_run*.py`, the `test_batch_*.py`
adapter suites and `_endpoint_adapter_contract.py`: `SIM_DIR` and `corner_run`
(`sim/bin/corner-run.py`, loaded by file path because the CLI keeps its
hyphenated filename), the module handles the suites monkeypatch
(`_batch_backend`, `_pdk_env`, `_evidence_store`), the `klt sim` fakes
(`FakeKlt` and its subclasses) and the scratch-repo `BatchHarness` with
`QUICK` and `HarnessErr`.

Everything here is PDK-free: no ngspice/xschem/ciel, no fleet access, nothing
submitted. The leading underscore keeps this module out of collection:
`sim/selftest.sh` runs `python3 -m unittest discover -s sim/tests -t
sim/tests`, which collects `test*.py` only -- the same convention as
`_sim_script_loader.py` and `_endpoint_adapter_contract.py`.
"""

from __future__ import annotations

import contextlib
import datetime
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))
import _batch_backend  # noqa: E402  # the batch backend is its own module (issue #580)
import _corner_local  # noqa: E402
import _pdk_env  # noqa: E402  # PDK/toolchain/netlisting helpers are their own module (issue #827)
import _evidence_store  # noqa: E402  # corner-run.py imports _record_common (issue #46)
from batch_line_regulation import evaluate  # noqa: E402
from _sim_script_loader import load_script  # noqa: E402
corner_run = load_script("corner_run", SIM_DIR / "bin" / "corner-run.py", register=True)

# The pdk-smoke bench: the netlist the mocked xschem hands back.
SMOKE_NETLIST = "** sch_path: x\nV1 VDD 0 'vsup'\nR1 VDD vg 1Meg\nXM1 vg vg 0 0 sky130_fd_pr__nfet_01v8\n.end\n"


class FakeKlt:
    """Stands in for subprocess.run: answers `klt sim` from the request, fails the
    test if ngspice (or anything else) is launched.

    `__call__` is the one request/response skeleton every batch fake shares:
    the `/fake/klt` launch guard, `raise_exc`, the request load, the `-o`
    directory, the process x temperature corner loop with its per-corner
    `.log`, the response envelope, `finish_response`, the `stdout` override
    and the CompletedProcess. The defaults answer the pdk-smoke `meas_vgs` /
    `meas_isup` bench; a subclass sets the class attributes (ENGINE_VERSION,
    KLT_VERSION, JOB_ID, RUNTIME_S, CORNER_ID, ERROR_CODE / ERROR_MESSAGE,
    REMOTE_STATE, CORNER_COUNT) and overrides the hooks:
      check_request(req)              request-shape assertions
      prepare(req) -> ctx             per-request reads; `ctx` reaches the corner hooks
      engine_log(p, t, ctx)           the corner's engine log text
      corner(p, t, ctx, log_path)     (ok, measurements, extra artifacts)
    """

    ENGINE_VERSION = "42"
    KLT_VERSION = "0.7.0"
    RUNTIME_S = 1.5
    CORNER_ID = "{p}/{t:g}C"
    ERROR_CODE = "measurement"
    ERROR_MESSAGE = "no value"
    REMOTE_STATE = False  # environment.remote carries state / exit_code / runner_compatibility
    CORNER_COUNT = True  # the envelope carries corner_count

    def __init__(self, test, pin, mutate=None, rc=0, stdout=None, raise_exc=None):
        self.test, self.pin, self.mutate, self.rc = test, pin, mutate, rc
        self.stdout, self.raise_exc = stdout, raise_exc
        self.calls = []

    def finish_response(self, resp, req):
        env = resp["environment"]
        env["engine_host"] = "worker"
        env["remote"]["worker_environment"] = {
            "pdk": {"stamp_scope": "executed", "stamp_text": "open_pdks " + self.pin["open_pdks_commit"]},
            "pdk_stamp_comparison": {"status": "match"},
        }
        if self.mutate:
            self.mutate(resp, req)

    def check_request(self, req):
        pass

    def prepare(self, req):
        return float(re.search(r"\.param vsup=(\S+)", Path(req["netlist"]).read_text()).group(1))

    @staticmethod
    def vgs(p, t):
        return 0.6 + {"tt": 0, "ss": -0.03, "ff": 0.03, "sf": 0.01, "fs": -0.01}[p] + 0.0004 * t

    def engine_log(self, p, t, ctx):
        return f"ngspice log {p} {t}\nmeas_vgs = {self.vgs(p, t)}\n"

    def corner(self, p, t, ctx, log_path):
        """(ok, measurements, extra artifacts) of one corner; its log is already written."""
        vsup, vgs = ctx, self.vgs(p, t)
        return True, [
            {"name": "meas_vgs", "value": vgs, "unit": "V", "status": "pass"},
            {"name": "meas_isup", "value": (vsup - vgs) / 1e6, "unit": "A", "status": "pass"},
        ], {}

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        if cmd[0] != "/fake/klt":
            self.test.fail(f"unexpected launch: {cmd}")
        if self.raise_exc:
            raise self.raise_exc
        req_path = Path(cmd[2])
        req = json.loads(req_path.read_text())
        self.check_request(req)
        ctx = self.prepare(req)
        outdir = Path(cmd[cmd.index("-o") + 1])
        outdir.mkdir(parents=True, exist_ok=True)
        corners = []
        for p in req["corners"]["process"]:
            for t in req["corners"]["temperature_c"]:
                log_path = outdir / f"{p}_{t}.log"
                log_path.write_text(self.engine_log(p, t, ctx))
                ok, measurements, artifacts = self.corner(p, t, ctx, log_path)
                corners.append({
                    "corner_id": self.CORNER_ID.format(p=p, t=t), "process": p, "temperature_c": t,
                    "status": "pass" if ok else "error", "runtime_s": self.RUNTIME_S,
                    "diagnostics": [] if ok else [
                        {"severity": "error", "code": self.ERROR_CODE, "message": self.ERROR_MESSAGE}],
                    "artifacts": {"log": str(log_path), **artifacts}, "measurements": measurements,
                })
        job_id = self.JOB_ID if hasattr(self, "JOB_ID") else f"klt-sim-{abs(hash(str(req_path))) % 10**6:06x}"
        remote = {"provider": "aws-batch-fleet", "job_id": job_id}
        if self.REMOTE_STATE:
            remote.update({"state": "done", "exit_code": "0", "runner_compatibility": "match"})
        resp = {"status": "pass", "corners": corners}
        if self.CORNER_COUNT:
            resp["corner_count"] = len(corners)
        resp["environment"] = {"engine": "ngspice", "engine_version": self.ENGINE_VERSION, "remote": remote}
        resp["provenance"] = {"klt_version": self.KLT_VERSION, "pdk": {"version": self.pin["open_pdks_commit"]}}
        self.finish_response(resp, req)
        out = self.stdout if self.stdout is not None else json.dumps(resp)
        return subprocess.CompletedProcess(cmd, self.rc, stdout=out, stderr="")


class FakeSingleStepKlt(FakeKlt):
    """Shared `klt sim` fake for single-step (`analysis_steps`) batch adapters:
    owns the `analysis_steps` unpacking and the `<step>.<name>` measurement
    records. Subclasses set JOB_ID (and optionally RUNTIME_S / ERROR_MESSAGE)
    and supply:
      point_input(req, lines)      -> tuple of per-request inputs from the netlist
      values(p, t, point)          -> per-corner result object (None = corner error)
    and may override measurement_value(vals, m) / corner_ok(vals)."""

    JOB_ID = "klt-sim-000000"
    RUNTIME_S = 9.0
    ENGINE_VERSION = "46"
    CORNER_ID = "{p}/novdd/{t:g}C"
    REMOTE_STATE = True
    CORNER_COUNT = False

    def __init__(self, test, pin, log_text=None, **kw):
        super().__init__(test, pin, **kw)
        self.log_text = log_text

    def check_request(self, req):
        self.test.assertNotIn("analysis", req)

    @staticmethod
    def single_step(req):
        (step,) = req["analysis_steps"]
        return step

    def prepare(self, req):
        step = self.single_step(req)
        lines = Path(req["netlist"]).read_text().splitlines()
        return step, self.point_input(req, lines)

    def point_input(self, req, lines):
        raise NotImplementedError

    def values(self, p, t, point):
        raise NotImplementedError

    def corner_ok(self, vals):
        return vals is not None

    def measurement_value(self, vals, m):
        """Default: vals is an (avg, min, max) tuple picked by the .meas kind."""
        return vals[{"avg": 0, "min": 1, "max": 2}[m["spice"].split()[3]]]

    def engine_log(self, p, t, ctx):
        return self.log_text or f"Operating point simulation skipped by 'uic'\n{p} {t}\n"

    def corner(self, p, t, ctx, log_path):
        step, point = ctx
        vals = self.values(p, t, point)
        ok = self.corner_ok(vals)
        measurements = []
        for m in step["measurements"]:
            v = None if vals is None else self.measurement_value(vals, m)
            measurements.append({"name": f"{step['name']}.{m['name']}", "value": v,
                                 "status": "pass" if v is not None else "error"})
        return ok, measurements, {}


class FakeChainedKlt(FakeKlt):
    """Answer a chained request with the bench's raw readings and the request's derived rows."""

    ENGINE_VERSION = "46"
    KLT_VERSION = "0.9.3.dev614+g32005e5ebde1"
    CORNER_ID = "{p}/novdd/{t:g}C"
    REMOTE_STATE = True
    CORNER_COUNT = False

    def __init__(self, test, pin, *, expected_steps, values_of, job_id, runtime_s, log_text=None, **kw):
        super().__init__(test, pin, **kw)
        self.expected_steps = expected_steps
        self.values_of = values_of
        self.JOB_ID = job_id
        self.RUNTIME_S = runtime_s
        self.log_text = log_text

    def check_request(self, req):
        self.test.assertNotIn("analysis", req)
        self.test.assertEqual([step["name"] for step in req["analysis_steps"]], self.expected_steps)

    def prepare(self, req):
        steps = req["analysis_steps"]
        # A declared reading remains a valid reference even when a corner omits its value.
        refs = {
            f"{step['name']}.{measurement['name']}".lower()
            for step in steps for measurement in step.get("measurements") or []
        }
        vsup = float(Path(req["netlist"]).read_text().splitlines()[0].split("=")[1])
        return req.get("measurements") or [], refs, vsup

    def engine_log(self, p, t, ctx):
        return self.log_text or f"triangle waveform {p} {t}\n"

    def corner(self, p, t, ctx, log_path):
        rows, refs, vsup = ctx
        readings = self.values_of(p, t, vsup)
        ok = readings is not None
        measurements = [
            {"name": name, "value": value, "status": "pass"} for name, value in (readings or {}).items()
        ]
        for row in rows:
            value = evaluate(row["expr"], readings, refs) if ok else None
            measurements.append({"name": row["name"], "value": value,
                                 "status": "pass" if value is not None else "error"})
        return ok, measurements, {}


def _fake_commit(self):
    """Stand-in for EvidenceRun.commit(): no broker; copy staged files to
    REPO_ROOT/<store name> and write a manifest with artifact: uris."""
    import hashlib
    entries = []
    for path in sorted(p for p in self.stage.rglob("*") if p.is_file()):
        name = self.uri_label(path.relative_to(self.stage).as_posix())
        dest = self.repo_root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
        data = path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        entries.append({"sha256": sha, "size": len(data), "name": name, "kind": "evidence",
                        "uri": f"artifact:evidence/test/{sha[:2]}/{sha}"})
    self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
    self.manifest_path.write_text(json.dumps({"schema_version": 1, "entries": entries}))
    return entries


class BatchHarness(unittest.TestCase):
    """A scratch repo root holding a copy of sim/pdk-smoke (or SLUG), with the PDK,
    xschem, git and tool-version lookups mocked."""

    SLUG = "pdk-smoke"
    NETLIST = SMOKE_NETLIST

    def make_fake(self, **kw):
        return FakeKlt(self, self.pin, **kw)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        sim = self.tmp / "sim"
        sim.mkdir()
        # stage only the runner's inputs (experiment.json + testbench): the
        # committed outputs (records/corners/netlist-snapshots) are excluded
        # as before, and never copying the slug's diagnostics archives keeps
        # fixture setup O(inputs), not O(diagnostic history)
        exp = sim / self.SLUG
        exp.mkdir()
        shutil.copyfile(SIM_DIR / self.SLUG / "experiment.json",
                        exp / "experiment.json")
        shutil.copytree(SIM_DIR / self.SLUG / "testbench", exp / "testbench")
        shutil.copyfile(SIM_DIR / "spiceinit", sim / "spiceinit")
        self.pin = corner_run.load_pin()
        pdk_dir = self.tmp / "pdkroot" / "sky130A"
        (pdk_dir / "libs.tech/combined").mkdir(parents=True)
        lib = pdk_dir / self.pin["ngspice_lib"]
        lib.write_text("* lib\n")
        self.pdk = corner_run.Pdk(self.pin, self.tmp / "pdkroot", "sky130A", pdk_dir,
                                  self.pin["open_pdks_commit"], lib)
        self.fake = self.make_fake()
        self.exp_dir = sim / self.SLUG

        def fake_netlist(schematic, out_dir, pdk):
            out_dir.mkdir(parents=True, exist_ok=True)
            p = out_dir / (schematic.stem + ".spice")
            p.write_text(self.NETLIST)
            return p

        tools = {"ngspice": "ngspice-42 : x", "xschem": "XSCHEM V3.4.4", "platform": "p", "python": "3",
                 "declared": {"ngspice": "42", "xschem": "3.4.4"}, "on_baseline": True}
        patches = [
            mock.patch.object(corner_run, "REPO_ROOT", self.tmp),
            mock.patch.object(corner_run, "BUILD_DIR", self.tmp / "build"),
            mock.patch.object(corner_run, "SPICEINIT_FILE", sim / "spiceinit"),
            # The batch backend lives in its own module (issue #580) and reads
            # these from its own globals, so the runner-side patch above does
            # not reach it -- patch both, or a batch run escapes the fixture.
            mock.patch.object(_batch_backend, "SPICEINIT_FILE", sim / "spiceinit"),
            mock.patch.object(_batch_backend, "klt_binary", return_value="/fake/klt"),
            # Same for the PDK/toolchain/netlisting helpers (issue #827): the
            # record's .spiceinit provenance is computed in _pdk_env.
            mock.patch.object(_pdk_env, "SPICEINIT_FILE", sim / "spiceinit"),
            mock.patch.object(_pdk_env, "REPO_ROOT", self.tmp),
            mock.patch.object(_corner_local, "REPO_ROOT", self.tmp),
            mock.patch.object(corner_run, "load_pin", return_value=self.pin),
            mock.patch.object(corner_run, "resolve_pdk", side_effect=lambda pin: self.pdk),
            mock.patch.object(corner_run, "netlist_with_xschem", side_effect=fake_netlist),
            mock.patch.object(corner_run, "git_state", return_value={"sha": "abc1234", "branch": "b", "dirty": False}),
            mock.patch.object(corner_run, "tool_versions", side_effect=lambda: dict(tools)),
            mock.patch.object(corner_run, "default_author", return_value="tester"),
            mock.patch.object(corner_run, "klt_binary", return_value="/fake/klt"),
            mock.patch.object(corner_run.subprocess, "run", side_effect=lambda *a, **k: self.fake(*a, **k)),
            # evidence store (issue #436): the broker is faked; commit()
            # materialises the staged files at their store-name paths so the
            # record-content assertions below still read them from disk.
            mock.patch.object(_evidence_store, "preflight", return_value="/fake/klt"),
            mock.patch.object(_evidence_store.EvidenceRun, "commit", _fake_commit),
            # ticking clock: every run mints a fresh record id (a consumed id
            # stays reserved, issue #310), so repeated main() calls don't collide
            mock.patch.object(corner_run, "datetime", self._ticking_datetime()),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    @staticmethod
    def _ticking_datetime():
        real = corner_run.datetime
        ticks = iter(range(10**6))
        fake = mock.Mock(wraps=real)
        fake.now.side_effect = lambda tz=None: real(2026, 6, 1, tzinfo=corner_run.timezone.utc) + \
            datetime.timedelta(seconds=next(ticks))
        return fake

    def run_main(self, *argv, expect_exit=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            if expect_exit is HarnessErr:
                with self.assertRaises(corner_run.HarnessError) as cm:
                    corner_run.main([str(self.exp_dir), *argv])
                return cm.exception, out.getvalue(), err.getvalue()
            rc = corner_run.main([str(self.exp_dir), *argv])
        return rc, out.getvalue(), err.getvalue()

    def records(self):
        return sorted((self.exp_dir / "records").glob("*.json"))

    def klt_calls(self):
        return [c for c in self.fake.calls if c[0][0] == "/fake/klt"]

    def requests(self):
        return [json.loads(Path(c[0][2]).read_text()) for c in self.klt_calls()]

    def write_manifest(self, raw):
        (self.exp_dir / "experiment.json").write_text(json.dumps(raw))

    def quick(self, **fake_kw):
        self.fake = self.make_fake(**fake_kw)
        return self.run_main("--backend", "batch", *QUICK, "--no-write")

    def graded(self, **overrides):
        """`quick()` with the healthy run's raw values overridden card by
        card: a harness whose `make_fake()` takes `values_of` sets
        `HEALTHY_VALUES` to its healthy `values_of(p, t, vsup)`, and only the
        named cards change."""
        def values(p, t, vsup):
            v = self.HEALTHY_VALUES(p, t, vsup)
            v.update(overrides)
            return v
        return self.quick(values_of=values)


HarnessErr = object()
QUICK = ["--quick", "--subset-reason", "test"]


class FakeStepKlt(FakeSingleStepKlt):
    """Answers a single-step (`analysis_steps`) request: every step measurement
    is reported as `<step>.<name>` with `value_of(step, name, process, temp)`."""

    JOB_ID = "klt-sim-0000aa"
    RUNTIME_S = 40.0
    ENGINE_VERSION = "42"
    CORNER_ID = "{p}/{t:g}C"
    REMOTE_STATE = False

    def __init__(self, test, pin, value_of=None, **kw):
        super().__init__(test, pin, **kw)
        self.value_of = value_of or (lambda step, name, p, t: 1.8 if name == "vout_pre_v" else 0.01)

    def prepare(self, req):
        return self.single_step(req)

    def engine_log(self, p, t, step):
        return f"ngspice log {step['name']} {p} {t}\n"

    def corner(self, p, t, step, log_path):
        leg = step["name"]
        return True, [
            {"name": f"{leg}.{m['name']}", "status": "pass", "value": self.value_of(leg, m["name"], p, t)}
            for m in step["measurements"]
        ], {}
