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
from _bias_retopo import BASELINE  # noqa: E402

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
            with mock.patch.object(iq.subprocess, "run", return_value=done) as run_mock:
                text, got = iq.run_leg(root, "record", [], root, "45")
            self.assertEqual(text, console + "\n--- stderr ---\na warning")
            self.assertEqual(got, run)
            self.assertEqual(run_mock.call_args.args[0][-1:], ["--no-write"])
            self.assertEqual(run_mock.call_args.args[0][1], str(root / "sim" / "bin" / "corner-run.py"))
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
                iq.run_leg(Path(td), "record", [], Path(td), "45")
        self.assertIn("corner-run exited 1 (harness error)", str(cm.exception))

    def test_a_console_without_a_run_dir_is_refused(self):
        with tempfile.TemporaryDirectory() as td, \
             mock.patch.object(iq.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "nothing", "")):
            with self.assertRaises(SystemExit):
                iq.run_leg(Path(td), "record", [], Path(td), "45")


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
    def console_for(self, base: str, shift: float) -> str:
        """A corner-runner console for one 63-point leg: the committed `base`
        figures moved by `shift`, in the runner's own line format."""
        lines = []
        rows = committed_legs()[base]
        for i, q in enumerate(sorted(rows, key=lambda q: (q[2], ORDER.index(q[0]), q[1])), 1):
            r = rows[q]
            fl = round(r["iq_full_load_ua"] + shift, 1)
            lines.append(f"[{i:3d}/63] {q[0]}_{q[1]}c_{q[2]}v   {'PASS' if fl < 30 else 'FAIL'}  iq_no_load_ua={r['iq_no_load_ua']:.4f}, "
                         f"iq_full_load_ua={fl}, vout_no_load_v=1.8022, vout_full_load_v=1.7989")
        return "\n".join(lines) + "\noverall  : PASS\n"

    def test_main_runs_each_leg_with_its_patch_applied_then_reverted_and_grades(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out = root / "sim" / "bias-retopo" / "r"
            out.mkdir(parents=True)
            (out / "candidate-k2h.patch").write_text("patch")  # the record may pre-hold the candidate
            calls, applied = [], set()

            def fake_run(cmd, **kw):
                calls.append(cmd)
                if cmd[3] == "apply" and "--check" not in cmd and "-R" not in cmd:
                    applied.add(cmd[-1])
                elif cmd[3] == "apply" and "-R" in cmd:
                    applied.discard(cmd[-1])
                return subprocess.CompletedProcess(cmd, 0, "", "")

            def fake_leg(repo, design, extra, out_dir, tag):
                self.assertNotEqual(repo, root)
                self.assertEqual(extra[-len(iq.LEG_ARGS):], iq.LEG_ARGS)
                self.assertEqual(tag, "63")
                self.assertEqual(applied, set() if design == "record" else {iq.DESIGNS[design]})
                shift = {"record": 0.0, "dr013": 0.0, "k2h": -2.5}[design]
                return self.console_for("record" if design == "record" else "dr013", shift), root

            with mock.patch.object(iq, "REPO", root), mock.patch.object(iq.subprocess, "run", side_effect=fake_run), \
                 mock.patch.object(iq, "run_leg", side_effect=fake_leg), \
                 mock.patch.object(sys, "argv", ["x", "--record-id", "r", "--out-root", "sim/bias-retopo"]), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(iq.main(), 0)
            worktree = calls[0][6]
            self.assertEqual(calls[0][3:], ["worktree", "add", "--detach", worktree, BASELINE])
            self.assertEqual(calls[-1][3:], ["worktree", "remove", "--force", worktree])
            self.assertEqual([c[3:] for c in calls[1:-1]], [
                ["apply", "--check", iq.DESIGNS["dr013"]],
                ["apply", "--check", iq.DESIGNS["k2h"]],
                ["apply", iq.DESIGNS["dr013"]],
                ["apply", "-R", iq.DESIGNS["dr013"]],
                ["apply", iq.DESIGNS["k2h"]],
                ["apply", "-R", iq.DESIGNS["k2h"]],
            ])
            self.assertTrue(all(c[2] == worktree for c in calls[1:-1]))
            self.assertEqual(applied, set())
            summary = json.loads((out / "summary.json").read_text())
            self.assertTrue(summary["pass_condition_met"])
            self.assertEqual(sorted(summary["legs"]), ["dr013", "k2h", "record"])
            self.assertEqual(len(summary["legs"]["k2h"]), 63)
            self.assertIn("**Pass condition: MET.**", (out / "iq63.md").read_text())
            self.assertEqual((out / "record.md").read_text(), (out / "iq63.md").read_text())
            # the consoles and klt trees are run_leg's (mocked here); main adds the summary and the two renders
            self.assertEqual(sorted(p.name for p in out.iterdir()),
                             ["candidate-k2h.patch", "iq63.md", "record.md", "summary.json"])

    def test_main_exits_nonzero_and_says_so_when_the_candidate_misses(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ok = subprocess.CompletedProcess([], 0, "", "")
            legs = lambda repo, d, e, o, tag: (self.console_for("record" if d == "record" else "dr013", 0.0), root)
            with mock.patch.object(iq, "REPO", root), \
                 mock.patch.object(iq.subprocess, "run", return_value=ok), \
                 mock.patch.object(iq, "run_leg", side_effect=legs), \
                 mock.patch.object(sys, "argv", ["x", "--record-id", "r", "--out-root", "."]), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(iq.main(), 2)
            self.assertFalse(json.loads((root / "r" / "summary.json").read_text())["pass_condition_met"])
            self.assertIn("**Pass condition: NOT MET.**", (root / "r" / "iq63.md").read_text())

    def test_a_short_leg_is_refused_before_any_verdict(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ok = subprocess.CompletedProcess([], 0, "", "")
            short = lambda repo, d, e, o, tag: (self.console_for("record" if d == "record" else "dr013", 0.0).splitlines()[0] + "\n", root)
            with mock.patch.object(iq, "REPO", root), \
                 mock.patch.object(iq.subprocess, "run", return_value=ok), \
                 mock.patch.object(iq, "run_leg", side_effect=short), \
                 mock.patch.object(sys, "argv", ["x", "--record-id", "r", "--out-root", "."]), \
                 contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as cm:
                    iq.main()
        self.assertIn("1 graded corners, expected 63", str(cm.exception))

    def test_an_existing_campaign_is_never_rerun_into(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "iq-record-63.console").write_text("evidence")
            with mock.patch.object(iq, "REPO", Path(td).parent), \
                 mock.patch.object(sys, "argv", ["x", "--record-id", td.split("/")[-1], "--out-root", "."]), \
                 contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as cm:
                    iq.main()
        self.assertIn("append-only", str(cm.exception))

    def test_a_failed_apply_is_never_reversed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            def fake_run(cmd, **kwargs):
                if cmd[3:] == ["apply", iq.DESIGNS["k2h"]]:
                    return subprocess.CompletedProcess(cmd, 1, "", "patch does not apply")
                return subprocess.CompletedProcess(cmd, 0, "", "")

            with mock.patch.object(iq, "REPO", root), \
                 mock.patch.object(iq.subprocess, "run", side_effect=fake_run) as run_mock, \
                 mock.patch.object(iq, "run_leg") as run_leg, \
                 mock.patch.object(sys, "argv", ["x", "--record-id", "r", "--designs", "k2h,record,dr013"]):
                with self.assertRaisesRegex(SystemExit, "patch does not apply"):
                    iq.main()
            run_leg.assert_not_called()
            self.assertFalse(any("-R" in call.args[0] for call in run_mock.call_args_list))
            self.assertEqual(run_mock.call_args.args[0][3:6], ["worktree", "remove", "--force"])


if __name__ == "__main__":
    unittest.main()
