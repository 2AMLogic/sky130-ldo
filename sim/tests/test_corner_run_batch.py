"""Issue #298: the opt-in `klt sim` batch backend on the pdk-smoke bench, all
mocked, plus the hook contract every batch fake inherits.

Headless: klt, xschem, git and the PDK are mocked by
`_batch_test_harness.BatchHarness`, so nothing is submitted and no ngspice
runs. Covers batch grouping, refusals, request and netlist content, the
record and its provenance, grading (klt's verdict is never substituted for
the harness's own), and that the default/explicit local path is untouched by
the batch work. `TestFakeKltHooks` checks that every fake in the suite family
rides `FakeKlt.__call__`, so each honors the `raise_exc` / `stdout` hooks.
OFFLINE checks only; they are not evidence of remote execution or of
local/fleet equivalence. Split out of `test_corner_run.py` by issue #871.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _batch_test_harness import (
    QUICK, SIM_DIR, BatchHarness, FakeChainedKlt, FakeKlt, FakeSingleStepKlt, FakeStepKlt,
    HarnessErr, corner_run, _evidence_store,
)
from batch_line_regulation import extract_step_values

# The two bench-specific fakes TestFakeKltHooks exercises. Both import from
# _batch_test_harness, so these are module-level imports; while the shared
# fakes lived in test_corner_run.py this had to be a lazy import in the test.
import test_batch_loop_gain_754 as loop_gain
import test_batch_startup_ramp_336 as startup


class TestBatchGrouping(unittest.TestCase):
    def test_full_matrix_is_three_supply_requests_of_45_unique_points(self):
        exp = corner_run.load_experiment(SIM_DIR / "pdk-smoke")
        args = corner_run.parse_args([str(SIM_DIR / "pdk-smoke")])
        matrix, _ = corner_run.build_matrix(exp, args, corner_run.load_pin())
        groups = corner_run.group_batch_requests(matrix, False)
        self.assertEqual([g.supply_v for g in groups], [1.62, 1.8, 1.98])
        for g in groups:
            self.assertEqual(len(g.process), 5)
            self.assertEqual(g.temperature_c, [-40.0, 27.0, 125.0])
        pts = {(c.process, c.temp_c, c.supply_v) for g in groups for c in g.corners}
        self.assertEqual(len(pts), 45)
        self.assertEqual(sum(len(g.corners) for g in groups), 45)

    def test_quick_is_three_singletons_not_27_points(self):
        exp = corner_run.load_experiment(SIM_DIR / "pdk-smoke")
        args = corner_run.parse_args([str(SIM_DIR / "pdk-smoke"), "--quick"])
        matrix, subset = corner_run.build_matrix(exp, args, corner_run.load_pin())
        groups = corner_run.group_batch_requests(matrix, True)
        self.assertTrue(subset)
        self.assertEqual([(g.process, g.temperature_c, g.supply_v) for g in groups],
                         [(["tt"], [27.0], 1.8), (["ss"], [-40.0], 1.62), (["ff"], [125.0], 1.98)])

    def test_cartesian_cli_override_groups_by_supply(self):
        exp = corner_run.load_experiment(SIM_DIR / "pdk-smoke")
        args = corner_run.parse_args([str(SIM_DIR / "pdk-smoke"), "--process", "tt,ss",
                                      "--temp", "27", "--supply", "1.8,1.62"])
        matrix, subset = corner_run.build_matrix(exp, args, corner_run.load_pin())
        groups = corner_run.group_batch_requests(matrix, False)
        self.assertTrue(subset)
        self.assertEqual([g.supply_v for g in groups], [1.8, 1.62])
        self.assertEqual([g.process for g in groups], [["tt", "ss"]] * 2)


class TestBatchRefusals(BatchHarness):
    def test_other_slug_refused_before_any_launch(self):
        raw = json.loads((self.exp_dir / "experiment.json").read_text())
        raw["slug"] = "load-regulation"
        (self.exp_dir / "experiment.json").write_text(json.dumps(raw))
        err, _, _ = self.run_main("--backend", "batch", *QUICK, expect_exit=HarnessErr)
        self.assertIn("bounded", str(err))
        self.assertEqual(self.fake.calls, [])
        corner_run.netlist_with_xschem.assert_not_called()

    def test_changed_smoke_shape_refused(self):
        for edit in (lambda r: r["deck"].update(analyses=["op", "dc"]),
                     lambda r: r["measurements"][0].update(expr="v(vg)*2")):
            raw = json.loads((SIM_DIR / "pdk-smoke" / "experiment.json").read_text())
            edit(raw)
            (self.exp_dir / "experiment.json").write_text(json.dumps(raw))
            err, _, _ = self.run_main("--backend", "batch", *QUICK, expect_exit=HarnessErr)
            self.assertIn("supported smoke shape", str(err))
        self.assertEqual(self.fake.calls, [])
        corner_run.netlist_with_xschem.assert_not_called()

    def test_default_backend_is_local(self):
        self.assertEqual(corner_run.parse_args(["x"]).backend, "local")
        self.assertEqual(corner_run.parse_args(["x", "--backend", "local"]).backend, "local")


class TestBatchRequests(BatchHarness):
    def test_dry_run_prints_requests_without_submission_or_writes(self):
        rc, out, _ = self.run_main("--backend", "batch", "--dry-run", "--timeout", "77")
        self.assertEqual(rc, 0)
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(out.count('"analysis"'), 3)
        self.assertFalse((self.exp_dir / "records").exists())
        self.assertFalse((self.exp_dir / "klt-requests").exists())

    def test_request_and_netlist_content(self):
        rc, _, _ = self.run_main("--backend", "batch", "--quick", "--subset-reason", "t", "--no-write")
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.klt_calls()), 3)
        cmd, kw = self.klt_calls()[0]
        self.assertEqual(cmd[:2], ["/fake/klt", "sim"])
        self.assertEqual(cmd[cmd.index("--backend") + 1], "batch")
        self.assertEqual(cmd[cmd.index("--format") + 1], "json")
        self.assertEqual(kw["env"]["PDK_ROOT"], str(self.pdk.root))
        req = json.loads(Path(cmd[2]).read_text())
        self.assertEqual(req["engine"], "ngspice")
        self.assertEqual(req["models"], {"pdk": "sky130A", "lib": self.pin["ngspice_lib"]})
        self.assertEqual(req["corners"], {"process": ["tt"], "temperature_c": [27.0]})
        self.assertEqual(req["analysis"], {"kind": "op", "args": ""})
        self.assertEqual(req["measurements"], [
            {"name": "meas_vgs", "expr": "v(vg)", "unit": "V"},
            {"name": "meas_isup", "expr": "-i(v1)", "unit": "A"}])
        self.assertEqual(req["options"]["timeout_s"], 300)
        self.assertTrue(req["options"]["keep_artifacts"])
        self.assertNotIn("monte_carlo", req)
        init = [ln for ln in (SIM_DIR / "spiceinit").read_text().splitlines() if ln.strip()]
        self.assertEqual(req["options"]["ngspice_init"], init)
        self.assertTrue(any(ln.startswith("*") for ln in init))  # comments retained
        body = Path(req["netlist"]).read_text().splitlines()
        self.assertEqual(body[0], ".param vsup=1.8")
        self.assertIn(".option wnflag=1", body)
        self.assertIn(".save all", body)
        self.assertIn("V1 VDD 0 'vsup'", body)
        self.assertNotIn(".end", [b.lower() for b in body])
        # supplies of the three singleton requests are exact
        sup = [re.search(r"vsup=(\S+)", Path(json.loads(Path(c[0][2]).read_text())["netlist"]).read_text()).group(1)
               for c in self.klt_calls()]
        self.assertEqual(sup, ["1.8", "1.62", "1.98"])

    def test_full_matrix_makes_three_requests(self):
        rc, _, _ = self.run_main("--backend", "batch", "--no-write")
        self.assertEqual(rc, 0)
        reqs = [json.loads(Path(c[0][2]).read_text()) for c in self.klt_calls()]
        self.assertEqual(len(reqs), 3)
        self.assertTrue(all(len(r["corners"]["process"]) == 5 and len(r["corners"]["temperature_c"]) == 3
                            for r in reqs))


class TestBatchRecord(BatchHarness):
    def test_passing_run_writes_a_record_with_provenance_in_matrix_order(self):
        rc, out, _ = self.run_main("--backend", "batch")
        self.assertEqual(rc, 0, out)
        (rec_path,) = self.records()
        rec = json.loads(rec_path.read_text())
        self.assertTrue(rec["overall_pass"])
        self.assertEqual(rec["backend"], "batch")
        ids = [r["corner_id"] for r in rec["corners"]]
        self.assertEqual(ids, rec["matrix"]["point_ids"])
        self.assertEqual(len(set(ids)), 45)
        self.assertIsNone(rec["corners"][0]["ngspice_exit"])
        self.assertEqual(len(rec["execution"]["requests"]), 3)
        self.assertEqual(rec["execution"]["requested_backend"], "batch")
        md = rec_path.with_suffix(".md").read_text()
        self.assertIn("aws-batch-fleet", md)
        self.assertIn("klt-sim-", md)
        self.assertIn("remote executor, not this machine", md)
        self.assertIn("ngspice-42 (remote executor", md)
        self.assertIn("klt-responses", md)
        self.assertNotIn("ngspice exit 0", md)
        self.assertNotIn("clean nonzero exit", md)
        for sub in ("klt-requests", "klt-responses", "klt-request-netlists"):
            self.assertEqual(len(list((self.exp_dir / sub).iterdir())), 3)
        self.assertEqual(len(list((self.exp_dir / "corners" / rec["record_id"]).iterdir())), 45)

    def test_append_only_refusal(self):
        fixed = mock.patch.object(corner_run, "datetime", wraps=corner_run.datetime)
        with fixed as dt:
            dt.now.return_value = corner_run.datetime(2026, 1, 2, 3, 4, 5, tzinfo=corner_run.timezone.utc)
            self.run_main("--backend", "batch", *QUICK)
            n = len(self.klt_calls())
            # Fresh scratch (as in another clone): only the committed-evidence
            # check can refuse now. The same-scratch case is the reservation's.
            shutil.rmtree(self.tmp / "build" / ".reservations")
            err, _, _ = self.run_main("--backend", "batch", *QUICK, expect_exit=HarnessErr)
        self.assertIn("append-only", str(err))
        self.assertEqual(len(self.klt_calls()), n)

    def test_unavailable_evidence_store_aborts_before_any_klt_call_and_writes_nothing(self):
        # issue #436: fail closed before simulating, nothing under manifests/ or sim/
        err_cls = _evidence_store.EvidenceStoreError
        with mock.patch.object(_evidence_store, "preflight", side_effect=err_cls("$KLT_ARTIFACT_BROKER is not set")):
            err, _, _ = self.run_main("--backend", "batch", *QUICK, expect_exit=HarnessErr)
        self.assertIn("KLT_ARTIFACT_BROKER", str(err))
        self.assertEqual(self.klt_calls(), [])
        self.assertFalse((self.tmp / "manifests").exists())
        self.assertFalse((self.exp_dir / "records").exists())

    def test_same_id_rerun_in_same_scratch_is_refused_by_reservation(self):
        with mock.patch.object(corner_run, "datetime", wraps=corner_run.datetime) as dt:
            dt.now.return_value = corner_run.datetime(2026, 1, 2, 3, 4, 5, tzinfo=corner_run.timezone.utc)
            self.run_main("--backend", "batch", *QUICK)
            n = len(self.klt_calls())
            err, _, _ = self.run_main("--backend", "batch", *QUICK, expect_exit=HarnessErr)
        self.assertIn("already reserved", str(err))
        self.assertEqual(len(self.klt_calls()), n)

    def test_no_write_creates_no_evidence(self):
        rc, out, _ = self.run_main("--backend", "batch", *QUICK, "--no-write")
        self.assertEqual(rc, 0)
        self.assertFalse((self.exp_dir / "records").exists())
        self.assertFalse((self.exp_dir / "klt-responses").exists())


class TestBatchGrading(BatchHarness):
    def run_quick(self, mutate=None, **fake_kw):
        self.fake = FakeKlt(self, self.pin, mutate=mutate, **fake_kw)
        return self.run_main("--backend", "batch", *QUICK, "--no-write")

    def first(self, resp):
        return resp["corners"][0]

    def test_min_max_equality_passes_and_each_bound_miss_fails(self):
        def setv(v, name="meas_vgs"):
            def m(resp, req):
                if req["corners"]["process"] != ["tt"]:
                    return  # alter one request only, so the spread check keeps its range
                for mm in self.first(resp)["measurements"]:
                    if mm["name"] == name:
                        mm["value"] = v
            return m
        # smoke vgs window is [0.3, 1.2], inclusive: the limits themselves pass
        self.assertEqual(self.run_quick(setv(0.3))[0], 0)
        self.assertEqual(self.run_quick(setv(1.2))[0], 0)
        for v, name in ((0.2999, "meas_vgs"), (1.2001, "meas_vgs"), (1e-9, "meas_isup"), (2e-3, "meas_isup")):
            rc, out, err = self.run_quick(setv(v, name))
            self.assertEqual(rc, 2, (v, name))
            self.assertIn("FAIL", out)

    def test_boundary_values_pass_grading(self):
        exp = corner_run.load_experiment(self.exp_dir)
        group = corner_run.group_batch_requests([corner_run.Corner("tt", 27.0, 1.8)], True)[0]
        for vgs in (0.3, 1.2):
            logp = self.tmp / "l.log"
            logp.write_text("ok\n")
            resp = {"corners": [{"process": "tt", "temperature_c": 27, "status": "pass",
                                 "artifacts": {"log": str(logp)},
                                 "measurements": [{"name": "meas_vgs", "value": vgs},
                                                  {"name": "meas_isup", "value": 1e-8}]}]}
            res, _ = corner_run.normalize_batch_response(exp, group, resp, self.tmp, 300)
            self.assertTrue(res[0]["pass"], vgs)
            self.assertEqual(res[0]["measurements"][1]["value"], 1e-8)  # isup == min is inclusive

    def test_klt_verdict_is_not_substituted(self):
        def m(resp, req):
            resp["status"] = "fail"
            for c in resp["corners"]:
                c["status"] = "fail"
        rc, out, _ = self.run_quick(m)
        # numerically fine => the harness verdict is its own, not klt's
        self.assertEqual(rc, 0)

    def test_spread_check_failure_is_recorded(self):
        def flat(resp, req):
            for c in resp["corners"]:
                c["measurements"][0]["value"] = 0.6
        rc, out, _ = self.run_quick(flat)
        self.assertEqual(rc, 2)
        # all per-point results pass; only the corner-sensitivity check fails
        self.assertIn("PASS  vgs=0.6", out)
        self.assertIn("overall  : FAIL", out)

    def test_each_solver_marker_fails_even_with_passing_values(self):
        for marker in corner_run.SOLVER_DIAGNOSTIC_MARKERS:
            def m(resp, req, marker=marker):
                Path(resp["corners"][0]["artifacts"]["log"]).write_text(f"warn\n{marker} here\n")
            rc, out, err = self.run_quick(m)
            self.assertEqual(rc, 2, marker)
            self.assertIn("solver diagnostic", err)

    def test_recovered_warning_in_klt_diagnostics_is_not_the_gate(self):
        def m(resp, req):
            self.first(resp)["diagnostics"] = [{"code": "recovered_warning", "message": "gmin stepping recovered"}]
        rc, out, err = self.run_quick(m)
        self.assertNotIn("solver diagnostic", err)

    def test_absent_or_unreadable_log_cannot_pass(self):
        for edit in (lambda c: c.pop("artifacts"),
                     lambda c: c["artifacts"].update(log=None),
                     lambda c: c["artifacts"].update(log="/nonexistent/x.log")):
            def m(resp, req, edit=edit):
                edit(self.first(resp))
            rc, out, err = self.run_quick(m)
            self.assertEqual(rc, 2)
            self.assertIn("engine log", err)

    def test_bad_values_and_statuses_are_recorded_fails(self):
        for edit in (lambda c: c["measurements"].pop(0),
                     lambda c: c["measurements"][0].update(value=None),
                     lambda c: c["measurements"][0].update(value=float("nan")),
                     lambda c: c["measurements"][0].update(value="0.6"),
                     lambda c: c.update(status="error"),
                     lambda c: c.update(status="inconclusive"),
                     lambda c: c.update(status="timeout")):
            def m(resp, req, edit=edit):
                edit(self.first(resp))
            rc, out, err = self.run_quick(m)
            self.assertEqual(rc, 2)
            self.assertIn("FAIL", out)

    def test_structural_response_problems_raise_and_never_fall_back(self):
        quick_bad = {
            "missing": lambda r, q: r["corners"].clear(),
            "duplicate": lambda r, q: r["corners"].append(dict(r["corners"][0])),
            "extra": lambda r, q: r["corners"].append({**r["corners"][0], "process": "ss"}),
            "wrong-temp": lambda r, q: r["corners"][0].update(temperature_c=28),
            "malformed": lambda r, q: r["corners"].__setitem__(0, "junk"),
            "pdk-missing": lambda r, q: r.pop("provenance"),
            "pdk-other": lambda r, q: r["provenance"]["pdk"].update(version="deadbeef"),
        }
        for name, mut in quick_bad.items():
            self.fake = FakeKlt(self, self.pin, mutate=mut)
            err, _, _ = self.run_main("--backend", "batch", *QUICK, "--no-write", expect_exit=HarnessErr)
            self.assertTrue(str(err), name)
            self.assertTrue(all(c[0][0] == "/fake/klt" for c in self.fake.calls), name)
            self.assertEqual(len(self.klt_calls()), 1, name)  # stopped at first request, no retry

    def test_transport_failures_raise_without_evidence_or_fallback(self):
        cases = {
            "no stdout": dict(stdout="", rc=1),
            "non-json": dict(stdout="Traceback...", rc=1),
            "error envelope": dict(stdout=json.dumps({"error": "boom", "job_id": "klt-sim-abc123"}), rc=3),
            "not an object": dict(stdout="[1]", rc=0),
            "timeout": dict(raise_exc=subprocess.TimeoutExpired("klt", 1, output="submitted klt-sim-feed01")),
        }
        for name, kw in cases.items():
            self.fake = FakeKlt(self, self.pin, **kw)
            err, _, _ = self.run_main("--backend", "batch", *QUICK, expect_exit=HarnessErr)
            self.assertIn("no evidence record written", str(err), name)
            self.assertFalse((self.exp_dir / "records").exists(), name)
            self.assertEqual(len(self.klt_calls()), 1, name)
        self.assertIn("klt-sim-feed01", str(err))

    def test_nonzero_exit_with_valid_response_is_graded_not_trusted(self):
        rc, out, _ = self.run_quick(lambda r, q: None, rc=2)
        self.assertEqual(rc, 0)  # klt's exit status is not the verdict; the graded values are
        self.assertIn("overall  : PASS", out)

    def test_pdk_mismatch_allowed_is_visible_in_record(self):
        def m(resp, req):
            resp["provenance"]["pdk"]["version"] = "other"
        self.fake = FakeKlt(self, self.pin, mutate=m)
        rc, _, err = self.run_main("--backend", "batch", *QUICK, "--allow-pdk-mismatch")
        self.assertIn("WARNING", err)
        rec = json.loads(self.records()[0].read_text())
        self.assertFalse(rec["execution"]["requests"][0]["klt_pdk_names_pin"])
        self.assertIn("does NOT name", self.records()[0].with_suffix(".md").read_text())

    def test_worker_only_mismatch_in_second_request(self):
        pin = self.pin["open_pdks_commit"]
        other = ("1" if pin.startswith("0") else "0") + pin[1:]

        def report_worker(resp, req):
            if req["corners"]["process"] == ["ss"]:
                worker = resp["environment"]["remote"]["worker_environment"]
                worker["pdk"]["stamp_text"] = "open_pdks " + other
                worker["pdk_stamp_comparison"]["status"] = "mismatch"

        self.fake = FakeKlt(self, self.pin, mutate=report_worker)
        err, _, _ = self.run_main("--backend", "batch", *QUICK, expect_exit=HarnessErr)
        self.assertEqual(len(self.klt_calls()), 2)
        self.assertIn(other, str(err))
        self.assertIn(pin, str(err))
        self.assertFalse(self.records())
        self.assertFalse((self.tmp / "manifests").exists())

        rc, _, warnings = self.run_main("--backend", "batch", *QUICK, "--allow-pdk-mismatch")
        self.assertEqual(rc, 0)
        self.assertIn("WARNING", warnings)
        self.assertIn(other, warnings)
        (path,) = self.records()
        requests = json.loads(path.read_text())["execution"]["requests"]
        header, *sections = path.with_suffix(".md").read_text().split("  - request `")
        self.assertIn("submitter", header.lower())
        self.assertEqual(len(requests), 3)
        self.assertEqual(len(sections), len(requests))
        self.assertIn(requests[1]["job_id"], warnings)
        expected = [(pin, "match"), (other, "mismatch"), (pin, "match")]
        for rq, section, (revision, status) in zip(requests, sections, expected):
            self.assertTrue(section.startswith(rq["key"] + "`"))
            evidence = rq["remote"]["worker_environment"]
            stamp = "open_pdks " + revision
            self.assertEqual(evidence["pdk"]["stamp_text"], stamp)
            self.assertEqual(evidence["pdk_stamp_comparison"]["status"], status)
            self.assertIn(stamp, section)
            self.assertIn(f"`{status}`", section)


class TestLocalPathUnchangedByBatchWork(BatchHarness):
    def test_default_and_explicit_local_use_the_same_ngspice_path(self):
        launched = []

        def fake_run(cmd, **kw):
            launched.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout="meas_vgs = 0.6\nmeas_isup = 1e-5\n", stderr="")

        for extra in ([], ["--backend", "local"]):
            launched.clear()
            with mock.patch.object(corner_run.subprocess, "run", side_effect=fake_run):
                self.run_main(*QUICK, "--no-write", *extra)
            self.assertEqual([c[0] for c in launched], ["ngspice"] * 3)

    def test_local_record_has_no_batch_fields(self):
        def fake_run(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 0, stdout="meas_vgs = 0.6\nmeas_isup = 1e-5\n", stderr="")
        with mock.patch.object(corner_run.subprocess, "run", side_effect=fake_run):
            self.run_main(*QUICK)
        rec = json.loads(self.records()[0].read_text())
        self.assertNotIn("backend", rec)
        self.assertNotIn("execution", rec)
        self.assertNotIn("klt_requests", rec["links"])
        self.assertNotIn("Execution backend", self.records()[0].with_suffix(".md").read_text())


class TestFakeKltHooks(unittest.TestCase):
    """Every batch fake rides `FakeKlt.__call__`, so each one honors the
    `raise_exc` and `stdout` hooks (`FakeStepKlt` once dropped both)."""

    PIN = {"open_pdks_commit": "deadbeef"}

    class Probe(FakeSingleStepKlt):
        point_input = staticmethod(lambda req, lines: ())
        values = staticmethod(lambda p, t, point: (1.0, 0.9, 1.1))

    def fakes(self):
        def chained_klt(test, pin, **kw):
            return FakeChainedKlt(test, pin, expected_steps=["op1"], values_of=lambda p, t, vsup: {},
                                  job_id="klt-sim-test", runtime_s=1.0, **kw)
        return [(FakeKlt, "steps"), (self.Probe, "steps"), (chained_klt, "steps"), (FakeStepKlt, "steps"),
                (loop_gain.FakeLoopGainKlt, "steps"), (startup.FakeScalarKlt, "analysis")]

    def launch(self, kind, deck=".param vsup=1.8\n"):
        """A `/fake/klt sim` command whose request satisfies a `kind` of fake."""
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        req = {"corners": {"process": ["tt"], "temperature_c": [27]}}
        if deck is not None:
            (d / "deck.spice").write_text(deck)
            req["netlist"] = str(d / "deck.spice")
        if kind == "steps":
            req["analysis_steps"] = [
                {"name": "op1", "measurements": [{"name": "v", "spice": ".meas tran v avg v(out)"}]}]
        else:
            req["analysis"] = {"kind": "tran"}
        (d / "req.json").write_text(json.dumps(req))
        return ["/fake/klt", "sim", str(d / "req.json"), "-o", str(d / "out"),
                "--backend", "batch", "--format", "json"]

    def test_every_fake_honors_raise_exc_and_stdout(self):
        boom = RuntimeError("klt vanished")
        for make, kind in self.fakes():
            with self.subTest(fake=make.__name__):
                cmd = self.launch(kind)
                raising = make(self, self.PIN, raise_exc=boom)
                with self.assertRaises(RuntimeError):
                    raising(cmd, capture_output=True)
                self.assertEqual(len(raising.calls), 1)
                answered = make(self, self.PIN, stdout="RAW STDOUT")(cmd, capture_output=True)
                self.assertEqual(answered.stdout, "RAW STDOUT")

    def test_scalar_answers_without_smoke_netlist_parameters(self):
        fake = startup.FakeScalarKlt(self, self.PIN)
        for deck in ("VIN VIN 0 3.3\n", None):
            with self.subTest(deck=deck):
                response = json.loads(fake(self.launch("analysis", deck=deck)).stdout)
                corner, = response["corners"]
                self.assertEqual(corner["status"], "pass")
                self.assertEqual([m["name"] for m in corner["measurements"]], ["vpk", "vfloor", "tset"])
                self.assertEqual(json.loads(Path(corner["artifacts"]["waveform"]).read_text()), fake.waveform)

    def test_window_grid_answers_without_a_netlist(self):
        fake = FakeStepKlt(self, self.PIN)
        response = json.loads(fake(self.launch("steps", deck=None)).stdout)
        corner, = response["corners"]
        self.assertEqual(corner["measurements"], [{"name": "op1.v", "status": "pass", "value": 0.01}])

    def test_window_grid_null_reading_reaches_missing_value_diagnostic(self):
        fake = FakeStepKlt(self, self.PIN, value_of=lambda step, name, p, t: None)
        corner, = json.loads(fake(self.launch("steps")).stdout)["corners"]
        self.assertEqual(corner["measurements"], [{"name": "op1.v", "status": "pass", "value": None}])
        _, reasons = extract_step_values("op1", ["op1.v"], corner["measurements"])
        self.assertEqual(reasons, ["[op1] op1.v value is missing or non-finite (None)"])

    def test_chained_job_id_preserves_an_explicit_empty_value(self):
        for job_id in ("", None):
            with self.subTest(job_id=job_id):
                fake = FakeChainedKlt(self, self.PIN, expected_steps=["op1"], values_of=lambda p, t, vsup: {},
                                      job_id=job_id, runtime_s=1.5)
                response = json.loads(fake(self.launch("steps")).stdout)
                self.assertEqual(response["environment"]["remote"]["job_id"], job_id)


if __name__ == "__main__":
    unittest.main()
