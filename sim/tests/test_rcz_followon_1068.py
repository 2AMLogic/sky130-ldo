"""Follow-on R_CZ screen (#1068): deck edits, corner frequencies and grading."""

import contextlib
import io
import itertools
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _sim_script_loader import load_script

BIN = Path(__file__).resolve().parents[1] / "bin"
screen = load_script("rcz_followon_1068", BIN / "rcz-followon-1068.py", register=True)
BODY = screen.ORIGINAL + "\n"


def row(pm, gm=20.0, reason=None):
    return dict(
        cap="4.7u", esr="0", load="0mA", process="tt", temp=27.0,
        pm=pm, gm=gm, reason=reason,
    )


def write_tt(out, meta, pm=30):
    """A fully answered typical stage in which every point has the same margins."""
    (out / "campaign.json").write_text(json.dumps(meta))
    values = [("pm", pm), ("gm", 20.0)]
    values += [(f"op_{load}.vout", 1.8) for load in screen.screen.LOADS]
    resp = {
        "environment": {"remote": {"job_id": "j"}},
        "corners": [
            {
                "process": "tt",
                "temperature_c": 27.0,
                "status": "pass",
                "measurements": [
                    {"name": n, "value": v, "status": "pass"} for n, v in values
                ],
            }
        ],
    }
    for design in screen.DESIGNS:
        for key in screen.required_requests("tt", design):
            (out / "responses" / key).mkdir(parents=True)
            (out / "responses" / key / "klt.stdout").write_text(json.dumps(resp))


class Followon(unittest.TestCase):
    def test_each_candidate_edits_only_the_compensation_resistor(self):
        self.assertEqual(screen.variant(BODY, "baseline"), BODY)
        for name, (series, bypassed, cap) in screen.CANDIDATES.items():
            deck = screen.variant(BODY, name)
            self.assertIn(f"L={series} mult", deck)
            self.assertIn(f"L={bypassed} mult", deck)
            self.assertIn(f"C_BYP RZ_MID EA_OUT {cap}p", deck)
        with self.assertRaises(ValueError):
            screen.variant(BODY.replace("L=52", "L=53"), "c143")

    def test_corner_frequencies_interlace(self):
        for name in screen.CANDIDATES:
            pz = screen.poles_zeros(name)
            low, high = pz["zeros"]
            self.assertLess(low, pz["pole"])
            self.assertLess(pz["pole"], high)

    def test_invalid_rows_are_counted_and_never_graded(self):
        base = [row(30), row(60), row(30, None, "no crossing")]
        cand = [row(60), row(30), row(60)]
        self.assertEqual(screen.counts(base), {"pass": 1, "fail": 1, "invalid": 1})
        pair = screen.compare(base, cand)
        self.assertEqual([len(v) for v in pair.values()], [1, 1, 1])
        self.assertEqual(screen.cell(base[2]), "30.00 / — INVALID")

    def test_disposition(self):
        base, better = [row(30), row(60)], [row(60), row(60)]
        self.assertEqual(screen.disposition(base, better, False), "REVISE")
        self.assertEqual(screen.disposition(base, base, False), "REJECT")
        gone = [row(None, None, "no batch response")] * 2
        self.assertEqual(screen.disposition(base, gone, False), "INCOMPLETE")

    def test_unpaired_points_do_not_decide_disposition(self):
        base = [row(60), row(30, None, "no crossing")]
        cand = [row(60), row(60)]
        self.assertEqual(screen.disposition(base, cand, False), "REJECT")

    def test_missing_or_refused_requests_leave_report_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            meta = {"preflight": {"exit": 0, "job_id": "j"}, "errors": {}}
            write_tt(out, meta)
            verdict = screen.render(out)
            self.assertTrue(verdict["measurement_complete"], verdict["missing_requests"])

            refused = screen.screen.key_for("tt", "c143", *next(screen.screen.grid("tt")))
            op = screen.screen.op_key("tt", "c286")
            meta["errors"][refused] = "batch_no_capacity"
            (out / "campaign.json").write_text(json.dumps(meta))
            (out / "responses" / op / "klt.stdout").unlink()
            verdict = screen.render(out)
            self.assertFalse(verdict["measurement_complete"])
            self.assertEqual(verdict["missing_requests"], [refused, op])
            for cand in verdict["candidates"].values():
                self.assertEqual(cand["disposition"], "INCOMPLETE")

    def test_open_gate_requires_the_next_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            write_tt(out, {"preflight": {"exit": 0, "job_id": "j"}, "errors": {}}, pm=60)
            verdict = screen.render(out)
            self.assertFalse(verdict["measurement_complete"])
            self.assertIn(screen.screen.op_key("pvt", "c143"), verdict["missing_requests"])

    def test_pvt_baseline_block_reaches_the_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            write_tt(out, {"preflight": {"exit": 0, "job_id": "j"}, "errors": {}}, pm=60)
            key = screen.screen.key_for("pvt", "baseline", "4.7u", "10m", "100uA")
            corners = [
                {
                    "process": process,
                    "temperature_c": temp,
                    "status": "pass",
                    "measurements": [{"name": "pm", "value": 60, "status": "pass"}],
                }
                for process, temp in screen.screen.CORNERS["pvt"][:1]
            ]
            (out / "responses" / key).mkdir(parents=True)
            (out / "responses" / key / "klt.stdout").write_text(
                json.dumps(
                    {"environment": {"remote": {"job_id": "j"}}, "corners": corners}
                )
            )
            verdict = screen.render(out)
            process, temp = screen.screen.CORNERS["pvt"][0]
            where = f"4.7uF / 10mΩ / 100uA / {process} {temp:g} °C"
            self.assertIn(
                where, [b["condition"] for b in verdict["blocking_baseline_rows"]]
            )
            for cand in verdict["candidates"].values():
                self.assertIn(where, cand["unpaired"])
                stage = cand["stages"]["pvt"]
                self.assertIn(f"{where}: baseline invalid", stage["controlling"])
                self.assertEqual(stage["counts"]["candidate"]["invalid"], 56)

    def test_all_invalid_candidate_leaves_report_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            write_tt(out, {"preflight": {"exit": 0, "job_id": "j"}, "errors": {}})
            path = out / "responses" / screen.screen.op_key("tt", "c143") / "klt.stdout"
            resp = json.loads(path.read_text())
            for m in resp["corners"][0]["measurements"]:
                if m["name"].startswith("op_"):
                    m["value"] = 1.5
            path.write_text(json.dumps(resp))
            verdict = screen.render(out)
            self.assertEqual(verdict["missing_requests"], [])
            self.assertEqual(verdict["counts"]["c143"]["invalid"], 42)
            self.assertEqual(
                verdict["candidates"]["c143"]["disposition"], "INCOMPLETE"
            )
            self.assertFalse(verdict["measurement_complete"])

    def test_report_refuses_completeness_without_responses(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "campaign.json").write_text(
                '{"preflight": {"exit": 1}, "errors": {}}'
            )
            verdict = screen.render(out)
            self.assertFalse(verdict["measurement_complete"])
            self.assertEqual(
                {v["disposition"] for v in verdict["candidates"].values()},
                {"INCOMPLETE"},
            )


class Netlisted(Exception):
    """Raised by the mocked netlister: the probe was accepted and the run went on."""


class Preflight(unittest.TestCase):
    """Both screens through one mocked batch probe, stopped at netlisting.

    They share #691's `run_preflight`. DRIVERS lists every way they differ around it.
    """

    # entry point, argv, order of the version lookup and the probe, fields of the
    # stand-in report beyond exit and reason, campaign keys filled from the probe.
    DRIVERS = {
        "shelf": (
            screen.screen.main,
            ["--outdir"],
            ["klt", "probe"],
            {"job_id": None},
            {"preflight_submission_ids", "preflight"},
        ),
        "followon": (screen.main, ["run", "--outdir"], ["probe", "klt"], {}, {"preflight"}),
    }
    REPORT = {"exit": 0, "job_id": "klt-sim-aaa111", "reason": ""}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.records = (Path(tmp.name) / str(n) for n in itertools.count())

    def drive(self, name, code, stdout, stderr=""):
        """Run driver `name` into a new record `self.out` against a probe that exits `code`.

        Returns (result, external calls in order, campaign.json, stderr).
        """
        self.out = next(self.records)
        calls = []

        def check_output(cmd, **kw):
            calls.append(cmd[0])
            return "abc123\n" if cmd[0] == "git" else "klt 9.9.9\n"

        def run(cmd, **kw):
            if cmd[0] == "git":
                return subprocess.CompletedProcess(cmd, 0)
            calls.append("probe")
            return subprocess.CompletedProcess(cmd, code, stdout, stderr)

        def netlist(*a, **kw):
            calls.append("netlist")
            raise Netlisted

        entry, argv = self.DRIVERS[name][:2]
        err = io.StringIO()
        with (
            mock.patch.object(subprocess, "check_output", check_output),
            mock.patch.object(subprocess, "run", run),
            mock.patch.object(screen.fc, "preamble", lambda *a: ({}, "/pdk", {})),
            mock.patch.object(screen.fc, "netlist", netlist),
            mock.patch.object(sys, "argv", [name, *argv, str(self.out)]),
            contextlib.redirect_stderr(err),
        ):
            try:
                result = entry()
            except Netlisted:
                result = "netlisted"
        campaign = json.loads((self.out / "campaign.json").read_text())
        return result, calls, campaign, err.getvalue()

    def test_only_an_accepted_probe_reaches_netlisting(self):
        stdout = (
            "klt: batch job klt-sim-bbb222 submitting\n"
            "job id : klt-sim-aaa111, retried klt-sim-bbb222\n"
            f"{json.dumps(self.REPORT)}\n"
        )
        for name, (_, _, order, _, keys) in self.DRIVERS.items():
            with self.subTest(driver=name):
                result, calls, meta, err = self.drive(name, 0, stdout, "klt-sim-ccc333\n")
                self.assertEqual((result, err), ("netlisted", ""))
                self.assertEqual(calls, ["git", *order, "netlist"])
                self.assertEqual(meta["preflight"], self.REPORT)
                self.assertEqual({k for k in meta if k.startswith("preflight")}, keys)
                if "preflight_submission_ids" in keys:
                    # Ordered and deduplicated, from stdout only.
                    self.assertEqual(
                        meta["preflight_submission_ids"],
                        ["klt-sim-bbb222", "klt-sim-aaa111"],
                    )

    def test_a_refused_probe_is_checkpointed_and_stops_the_run(self):
        refusals = {
            "explicit refusal": (3, {"exit": 3, "reason": "runner 0.5.0 vs client 0.7.0"}),
            "process passed, report refused": (0, {"exit": 1, "reason": "spot interrupted"}),
            "process failed, report passed": (2, {"reason": "late failure"}),
            "no job id": (0, {"job_id": None, "reason": "not a batch run"}),
        }
        for name, (_, _, order, _, _) in self.DRIVERS.items():
            for label, (code, over) in refusals.items():
                with self.subTest(driver=name, refusal=label):
                    report = {**self.REPORT, **over}
                    result, calls, meta, err = self.drive(name, code, json.dumps(report) + "\n")
                    self.assertEqual((result, err), (1, report["reason"] + "\n"))
                    self.assertEqual(calls, ["git", *order])
                    self.assertEqual(meta["preflight"], report)

    def test_a_missing_report_is_checkpointed_as_each_screens_stand_in(self):
        for name, (_, _, order, absent, _) in self.DRIVERS.items():
            for code, want in ((0, 1), (7, 7)):
                with self.subTest(driver=name, code=code):
                    result, calls, meta, err = self.drive(name, code, "usage: probe\n")
                    self.assertEqual((result, err), (1, "missing preflight report\n"))
                    self.assertEqual(calls, ["git", *order])
                    self.assertEqual(
                        list(meta["preflight"].items()),
                        [("exit", want), ("reason", "missing preflight report"), *absent.items()],
                    )

    def test_a_malformed_report_raises_before_any_checkpoint(self):
        for name in self.DRIVERS:
            with self.subTest(driver=name):
                with self.assertRaises(json.JSONDecodeError):
                    self.drive(name, 0, '{"exit": 0, "job_id": }\n')
                self.assertTrue((self.out / "preflight" / "probe.txt").is_file())
                self.assertFalse((self.out / "campaign.json").exists())


if __name__ == "__main__":
    unittest.main()
