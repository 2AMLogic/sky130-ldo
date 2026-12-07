"""Tests for the same-campaign 63-point Iq driver (issue #968).

The driver's figures must be the corner runner's own: the console lines are
parsed, never recomputed. These tests pin that parse against the committed
#492 consoles (whose 63 graded rows are also tabulated by hand in
`sim/bias-retopo/20261104-ratio-a-492/record.md`), pin the committed-record
parse against the #536 attribution (3 caused, 7 pre-existing), and grade the
issue's pass condition on synthetic legs built from the committed tables: the
DR-013 candidate's own figures must fail it (its three caused points), the
same figures 2 uA lower must meet it, and a point that is in budget for one of
the other legs but fails for the candidate must be named as a regression.

Pure python and offline: the archive replay stubs `subprocess.run` and reads a
scratch tree, so no corner runs, nothing is submitted, no PDK or `klt` is
needed, and the schematic is never touched.
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _sim_script_loader import load_script

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR / "bin"))

iq = load_script("bias_retopo_iq63", SIM_DIR / "bin" / "bias-retopo-iq63.py", register=True)
RATIO_A = SIM_DIR / "bias-retopo" / "20261104-ratio-a-492"
ORDER = ["tt", "ss", "ff", "sf", "fs", "ll", "hh"]


def committed_legs() -> dict[str, dict]:
    return {d: iq.parse_committed(p) for d, p in iq.COMMITTED.items()}


def fake_leg(design: str, base: str, shift: float) -> dict:
    leg = {}
    for q, r in committed_legs()[base].items():
        leg[q] = {**r, "process": q[0], "temp_c": q[1], "supply_v": q[2], "pass": r["iq_full_load_ua"] + shift < 30,
                  "iq_full_load_ua": round(r["iq_full_load_ua"] + shift, 1),
                  "vout_no_load_v": 1.8, "vout_full_load_v": 1.8}
    return leg


class ParseConsole(unittest.TestCase):
    def test_the_committed_492_consoles_parse_to_63_graded_rows_that_match_its_record(self):
        rows = {**iq.parse_console((RATIO_A / "iq45.console").read_text()),
                **iq.parse_console((RATIO_A / "iqllhh.console").read_text())}
        self.assertEqual(len(rows), 63)
        self.assertEqual(len({q[0] for q in rows}), 7)
        # hand-tabulated in sim/bias-retopo/20261104-ratio-a-492/record.md
        self.assertEqual(rows[("tt", -40, 2.97)], {"process": "tt", "temp_c": -40, "supply_v": 2.97, "pass": True,
                         "iq_no_load_ua": 12.9175, "iq_full_load_ua": 27.1, "vout_no_load_v": 1.80152, "vout_full_load_v": 1.79886})
        self.assertFalse(rows[("ll", 27, 3.63)]["pass"])
        self.assertEqual(rows[("ll", 27, 3.63)]["iq_full_load_ua"], 34.4)
        self.assertEqual(rows[("fs", 125, 3.63)]["iq_no_load_ua"], 16.4658)

    def test_the_summary_lines_and_a_failure_reason_do_not_parse_as_corners(self):
        self.assertEqual(iq.parse_console("overall  : FAIL\n[  1/45] x\n"), {})
        self.assertEqual(iq.parse_console("      iq_full_load_ua 27.1 above max 30\n"), {})


class Committed(unittest.TestCase):
    def test_both_committed_legs_have_all_63_points(self):
        legs = committed_legs()
        for d in ("record", "dr013"):
            self.assertEqual(len(legs[d]), 63)
            self.assertEqual({q[0] for q in legs[d]}, set(ORDER))
        self.assertEqual(legs["record"][("ll", 27, 3.63)]["iq_full_load_ua"], 31.9)
        self.assertEqual(legs["dr013"][("ff", 125, 3.30)]["iq_full_load_ua"], 30.2)
        self.assertEqual(legs["dr013"][("hh", -40, 2.97)]["iq_no_load_ua"], 9.87)

    def test_the_536_attribution_is_reproduced(self):
        legs = committed_legs()
        kinds = {}
        for q in legs["record"]:
            kinds.setdefault(iq.classify(q, legs), []).append(q)
        self.assertEqual(sorted(kinds["caused"]), sorted(iq.CAUSED))
        self.assertEqual(sorted(kinds["pre-existing"]), sorted(
            [("ff", -40, 3.63), ("ff", 27, 3.63), ("ff", 125, 3.63), ("fs", 27, 3.63),
             ("ll", -40, 3.63), ("ll", 27, 3.63), ("ll", 125, 3.63)]))
        self.assertEqual(len(kinds["in budget"]), 53)
        # fs / -40C / 3.63V is a design-of-record failure the candidate brings into budget
        self.assertEqual(iq.classify(("fs", -40, 3.63), legs), "in budget")
        # a point the candidate keeps in budget is in budget, however much it moved
        self.assertEqual(iq.classify(("ff", 27, 3.30), legs), "in budget")
        self.assertEqual(iq.pre_existing(legs), sorted(kinds["pre-existing"], key=lambda q: (q[2], ORDER.index(q[0]), q[1])))


class Verdict(unittest.TestCase):
    def legs(self, shift: float, tweak: dict | None = None) -> dict:
        legs = {"record": fake_leg("record", "record", 0.0), "dr013": fake_leg("dr013", "dr013", 0.0),
                "k2h": fake_leg("k2h", "dr013", shift)}
        for q, v in (tweak or {}).items():
            legs["k2h"][q]["iq_full_load_ua"] = v
        return legs

    def test_the_dr013_figures_fail_the_pass_condition_on_the_three_caused_points(self):
        ok, notes = iq.verdict(self.legs(0.0), committed_legs())
        self.assertFalse(ok)
        self.assertIn("- caused point ff / 125 °C / 3.30 V: `k2h` 30.2 uA -> FAIL (margin -0.2 uA)", notes)
        # the three caused points pass for the design of record, so failing them is also a regression
        self.assertIn("- regressions (a point in budget for `record` or `dr013` that `k2h` fails): "
                      "ff / 125 °C / 3.30 V, fs / 125 °C / 3.63 V, ll / 125 °C / 3.30 V", notes)

    def test_two_and_a_half_microamps_lower_meets_it_and_clears_the_seven_pre_existing_points(self):
        legs = self.legs(-2.5)
        ok, notes = iq.verdict(legs, committed_legs())
        self.assertTrue(ok)
        self.assertIn("- caused point ll / 125 °C / 3.30 V: `k2h` 27.8 uA -> PASS (margin +2.2 uA)", notes)
        text = iq.render("r", ["record", "dr013", "k2h"], legs, committed_legs(), {})
        self.assertIn("**Pass condition: MET.**", text)
        self.assertEqual(text.count("| cleared |"), 7)
        self.assertIn("| ff / 125 °C / 3.63 V | 30.7 | 31.9 | 29.4 | cleared |", text)
        self.assertIn("| `k2h` | 0 of 63 | 29.9 | ll / 125 °C / 3.63 V | 19.15 |", text)
        self.assertIn("| tt / 125 °C / 2.97 V | 11.87 | 25.6 | 12.49 | 26.2 | 12.49 | 23.7 | +6.3 | in budget |", text)

    def test_two_microamps_lower_meets_it_and_carries_the_worst_pre_existing_point(self):
        legs = self.legs(-2.0)
        ok, _ = iq.verdict(legs, committed_legs())
        self.assertTrue(ok)
        text = iq.render("r", ["record", "dr013", "k2h"], legs, committed_legs(), {})
        self.assertEqual(text.count("| cleared |"), 6)
        self.assertIn("| ll / 125 °C / 3.63 V | 31.4 | 32.4 | 30.4 | still carried |", text)
        self.assertIn("| `k2h` | 1 of 63 | 30.4 | ll / 125 °C / 3.63 V |", text)

    def test_a_point_in_budget_for_another_leg_that_fails_for_the_candidate_is_a_regression(self):
        legs = self.legs(-2.0, {("hh", -40, 2.97): 30.4})
        ok, notes = iq.verdict(legs, committed_legs())
        self.assertFalse(ok)
        self.assertIn("- regressions (a point in budget for `record` or `dr013` that `k2h` fails): hh / -40 °C / 2.97 V", notes)
        text = iq.render("r", ["record", "dr013", "k2h"], legs, committed_legs(), {})
        self.assertIn("**Pass condition: NOT MET.**", text)
        self.assertIn("| hh / -40 °C / 2.97 V | 10.24 | 24.5 | 9.87 | 24.1 | 9.87 | **30.4** | -0.4 | in budget |", text)

    def test_a_carried_pre_existing_point_is_reported_not_counted_as_a_regression(self):
        legs = self.legs(-2.0, {("ff", 27, 3.63): 30.3})
        ok, _ = iq.verdict(legs, committed_legs())
        self.assertTrue(ok)
        text = iq.render("r", ["record", "dr013", "k2h"], legs, committed_legs(), {})
        self.assertIn("| ff / 27 °C / 3.63 V | 31.3 | 31.6 | 30.3 | still carried |", text)

    def test_cross_engine_check_reports_differences_and_verdict_flips(self):
        legs = self.legs(-2.0)
        legs["record"][("tt", 27, 2.97)]["iq_full_load_ua"] = 30.1
        legs["record"][("ss", 27, 2.97)]["iq_no_load_ua"] += 0.0032
        text = iq.render("r", ["record", "dr013", "k2h"], legs, committed_legs(), {"k2h": "ngspice-47"})
        self.assertIn("| `record` | 63 | 0.0032 | 4.2 | 1 (tt / 27 °C / 2.97 V) |", text)
        self.assertIn("| `dr013` | 63 | 0.0000 | 0.0 | 0 |", text)
        self.assertIn("- `k2h`: ngspice-47", text)


class RunLeg(unittest.TestCase):
    def test_archives_the_klt_trees_skipping_engine_logs_and_raw_files(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            run = root / "sim" / "build" / "iq" / "r.ephemeral-1"
            for rel in ("klt-requests/v2.97-tran1.json", "klt-requests/v2.97-tran1.spice",
                        "klt-out/v2.97-tran1/response.json", "klt-out/v2.97-tran1/batch-receipt.json",
                        "klt-out/v2.97-tran1/tt_novdd_27C/corner.cir", "klt-out/v2.97-tran1/tt_novdd_27C/.spiceinit",
                        "klt-out/v2.97-tran1/tt_novdd_27C/ngspice.log", "klt-out/v2.97-tran1/tt_novdd_27C/tt_novdd_27C.raw"):
                (run / rel).parent.mkdir(parents=True, exist_ok=True)
                (run / rel).write_text("x")
            console = f"experiment      : iq\nscratch run dir : {run}\n[  1/45] tt_27c_2.97v        PASS  iq_no_load_ua=12.0, iq_full_load_ua=25.0, vout_no_load_v=1.8, vout_full_load_v=1.8\noverall  : PASS\n"
            done = subprocess.CompletedProcess([], 2, console, "a warning")
            with mock.patch.object(iq.subprocess, "run", return_value=done) as run_mock, \
                 mock.patch.object(iq, "REPO", root):
                text, got = iq.run_leg("record", [], root, "45")
            self.assertEqual(text, console + "\n--- stderr ---\na warning")
            self.assertEqual(got, run)
            self.assertEqual(run_mock.call_args.args[0][-1:], ["--no-write"])
            self.assertEqual(run_mock.call_args.args[0][1], str(SIM_DIR / "bin" / "corner-run.py"))
            self.assertEqual(run_mock.call_args.kwargs["cwd"], root)
            self.assertTrue((root / "iq-record-45.console").exists())
            self.assertEqual(sorted(str(p.relative_to(root)) for p in (root / "responses").rglob("*") if p.is_file()), [
                "responses/iqrecord45-klt-out/v2.97-tran1/batch-receipt.json",
                "responses/iqrecord45-klt-out/v2.97-tran1/response.json",
                "responses/iqrecord45-klt-out/v2.97-tran1/tt_novdd_27C/.spiceinit",
                "responses/iqrecord45-klt-out/v2.97-tran1/tt_novdd_27C/corner.cir"])
            self.assertEqual(len(list((root / "requests").rglob("*.*"))), 2)

    def test_a_harness_error_is_not_a_completed_leg(self):
        with tempfile.TemporaryDirectory() as td, \
             mock.patch.object(iq.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", "PDK mismatch")):
            with self.assertRaises(SystemExit) as cm:
                iq.run_leg("record", [], Path(td), "45")
        self.assertIn("corner-run exited 1 (harness error)", str(cm.exception))

    def test_a_console_without_a_run_dir_is_refused(self):
        with tempfile.TemporaryDirectory() as td, \
             mock.patch.object(iq.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "nothing", "")):
            with self.assertRaises(SystemExit):
                iq.run_leg("record", [], Path(td), "45")


class EngineSummary(unittest.TestCase):
    def test_reads_engine_host_and_worker_stamp_from_the_responses(self):
        with tempfile.TemporaryDirectory() as td:
            for k, (ver, host, stamp) in enumerate([("47", "worker", "open_pdks f6ee"), ("47", "worker", "open_pdks f6ee")]):
                d = Path(td) / f"v{k}"; d.mkdir()
                (d / "response.json").write_text(json.dumps(
                    {"environment": {"engine_version": ver, "engine_host": host,
                                     "remote": {"worker_environment": {"pdk": {"stamp_text": stamp}}}}}))
            self.assertEqual(iq.engine_summary(Path(td)),
                             "ngspice-47 on the worker; worker PDK stamp open_pdks f6ee")


class Main(unittest.TestCase):
    def test_a_partial_design_list_is_refused_before_anything_runs(self):
        with mock.patch.object(sys, "argv", ["x", "--record-id", "r", "--designs", "record,k2h"]), \
             contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                iq.main()
        self.assertIn("run all of", str(cm.exception))

    def test_an_existing_record_is_never_rewritten(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "summary.json").write_text("{}")
            with mock.patch.object(iq, "REPO", Path(td).parent), \
                 mock.patch.object(sys, "argv", ["x", "--record-id", td.split("/")[-1], "--out-root", "."]), \
                 contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as cm:
                    iq.main()
        self.assertIn("append-only", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
