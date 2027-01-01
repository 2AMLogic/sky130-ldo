"""Bounded stability-screen coverage. No simulator or fleet needed."""

import contextlib
import io
import itertools
import json
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from _sim_script_loader import load_script

BIN = Path(__file__).resolve().parents[1] / "bin"
screen = load_script("rcz_shelf_691", BIN / "rcz-shelf-691.py", register=True)
BODY = """COUT VOUT VESR 1u m=1
HESR VESRS 0 VESRSENSE 0.01
RLOAD VOUT 0 1800 m=1
.subckt ldo VOUT VREF EN VIN
XR_CZ EA_CZ EA_OUT 0 sky130_fd_pr__res_xhigh_po W=0.42 L=52 mult=1 m=1
.ends
"""


class Grid(unittest.TestCase):
    def test_requests_match_electrical_grid_and_design(self):
        loads = ["0mA", "10uA", "30uA", "100uA", "300uA", "1mA", "50mA"]
        caps = ["0.33u", "4.7u"]
        esr_values = {"0": "0", "10m": "0.01", "500m": "0.5"}
        resistances = dict(
            zip(loads, ["1e12", "180k", "60k", "18k", "6k", "1800", "36"], strict=True)
        )
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "requests").mkdir()
            for stage, esrs, procs, temps in (
                ("tt", ["0", "10m", "500m"], ["tt"], [27]),
                ("pvt", ["10m"], ["ss", "ff"], [-40, 125]),
            ):
                for design in screen.DESIGNS:
                    jobs = screen.ac_requests(
                        out,
                        {"variant": "sky130A", "ngspice_lib": "model"},
                        BODY,
                        stage,
                        design,
                    )
                    expected = set(itertools.product(caps, esrs, loads))
                    self.assertEqual(len(jobs), len(expected))
                    self.assertEqual(
                        {key.split("__")[2] for key, _ in jobs},
                        {"_".join(v) for v in expected},
                    )
                    for key, path in jobs:
                        # The shared writer's paired, two-space-indented form (#1016).
                        self.assertEqual(path, out / "requests" / f"{key}.json")
                        raw = path.read_bytes()
                        req = json.loads(raw)
                        self.assertEqual(
                            Path(req["netlist"]),
                            (out / "requests" / f"{key}.spice").resolve(),
                        )
                        self.assertEqual(raw, (json.dumps(req, indent=2) + "\n").encode())
                        self.assertEqual(
                            req["corners"], {"process": procs, "temperature_c": temps}
                        )
                        deck = Path(req["netlist"]).read_text()
                        cap, esr, load = key.split("__")[2].split("_")
                        self.assertIn(f"COUT VOUT VESR {cap} m=1", deck)
                        self.assertIn(
                            f"HESR VESRS 0 VESRSENSE {esr_values[esr]}\n",
                            deck,
                        )
                        self.assertIn(
                            f"RLOAD VOUT 0 {resistances[load]} ",
                            deck,
                        )
                        self.assertEqual(deck.count("ELG_DEN "), 1)
                        self.assertEqual("C_BYP" in deck, design == "shelf")

    def test_gates_require_every_paired_result_but_baseline_may_fail(self):
        rows = [
            {"design": d, "pm": 20 if d == "baseline" else 45, "gm": 10, "reason": None}
            for _ in range(42)
            for d in screen.DESIGNS
        ]
        self.assertTrue(screen.advance(rows, "tt"))
        self.assertFalse(screen.advance(rows[:-1], "tt"))
        for field, value in [("pm", 44.99), ("gm", 9.99), ("reason", "missing gm")]:
            with self.subTest(field=field):
                bad = [*rows[:-1], dict(rows[-1], **{field: value})]
                self.assertFalse(screen.advance(bad, "tt"))
        rows[0]["reason"] = "missing baseline"
        self.assertFalse(screen.advance(rows, "tt"))

    def test_missing_duplicate_and_bad_metrics_are_explained(self):
        case = {
            "process": "tt",
            "temperature_c": 27,
            "status": "pass",
            "measurements": [
                {"name": "pm", "value": 45, "status": "pass"},
                {"name": "gm", "value": 10, "status": "pass"},
            ],
        }
        for corners, fragment in [
            ([], "missing"),
            ([case, case], "duplicate"),
            ([dict(case, measurements=case["measurements"][:1])], "gm"),
            ([dict(case, status="error")], "error"),
        ]:
            r = {"environment": {"remote": {"job_id": "job"}}, "corners": corners}
            self.assertIn(fragment, screen.margins(r, "tt", 27)["reason"])


def corner_response(measures, diagnostics=(), process="tt", temp=27, status="pass"):
    return {
        "environment": {"remote": {"job_id": "job"}},
        "corners": [
            {
                "process": process,
                "temperature_c": temp,
                "status": status,
                "measurements": [
                    {"name": k, "value": v, "status": "pass"}
                    for k, v in measures.items()
                ],
                "diagnostics": list(diagnostics),
            }
        ],
    }


SINGULAR = {
    "severity": "warning",
    "code": "singular_matrix",
    "message": "Warning: singular matrix:  check node xldo.ea_cz",
}


class Validity(unittest.TestCase):
    def test_warning_severity_solver_diagnostics_invalidate_ac(self):
        resp = corner_response({"pm": 45, "gm": 10}, [SINGULAR])
        reason = screen.margins(resp, "tt", 27)["reason"]
        self.assertIn("solver diagnostic", reason)
        self.assertIn("singular matrix", reason)
        resp = corner_response({"pm": 45, "gm": 10}, [dict(SINGULAR, message="note")])
        self.assertIsNone(screen.margins(resp, "tt", 27)["reason"])

    def test_op_request_covers_every_load_per_design_and_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "requests").mkdir()
            for stage in ("tt", "pvt"):
                for design in screen.DESIGNS:
                    ((key, path),) = screen.op_requests(
                        out,
                        {"variant": "sky130A", "ngspice_lib": "model"},
                        BODY,
                        stage,
                        design,
                    )
                    self.assertEqual(key, screen.op_key(stage, design))
                    req = json.loads(path.read_text())
                    steps = req["analysis_steps"]
                    self.assertEqual(
                        [x["name"] for x in steps], ["op_" + k for k in screen.LOADS]
                    )
                    self.assertTrue(all(x["reset"] for x in steps))
                    self.assertEqual(
                        [x["alter"]["RLOAD"] for x in steps],
                        [screen.ohms(v) for v in screen.LOADS.values()],
                    )

    def test_bias_window_gates_every_ac_row_before_advance(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            meta = {"preflight": {"exit": 0}, "errors": {}}
            ac = corner_response({"pm": 62, "gm": 39})
            for design in screen.DESIGNS:
                for cap, esr, load in screen.grid("tt"):
                    key = screen.key_for("tt", design, cap, esr, load)
                    (out / "responses" / key).mkdir(parents=True)
                    (out / "responses" / key / "klt.stdout").write_text(json.dumps(ac))

            def write_op(design, vout, diagnostics=(), status="pass"):
                values = (
                    {} if vout is None else {f"op_{k}.vout": vout for k in screen.LOADS}
                )
                path = out / "responses" / screen.op_key("tt", design)
                path.mkdir(parents=True, exist_ok=True)
                (path / "klt.stdout").write_text(
                    json.dumps(corner_response(values, diagnostics, status=status))
                )

            def rows():
                return screen.ac_rows(out, "tt", meta)

            # no operating-point data at all
            self.assertTrue(all("operating point" in r["reason"] for r in rows()))
            for design in screen.DESIGNS:
                write_op(design, 1.8)
            self.assertTrue(all(r["reason"] is None for r in rows()))
            self.assertTrue(screen.advance(rows(), "tt"))
            for vout, ok in ((1.62, True), (1.98, True), (1.6199, False), (3.3, False)):
                write_op("shelf", vout)
                self.assertEqual(screen.advance(rows(), "tt"), ok, vout)
            write_op("shelf", 1.8, [SINGULAR])
            self.assertFalse(screen.advance(rows(), "tt"))
            self.assertTrue(
                any("solver diagnostic" in (r["reason"] or "") for r in rows())
            )
            # An errored corner or an error diagnostic is not a regulating state,
            # whatever VOUT it reports; the paired baseline rows stay valid.
            for status, diagnostics, fragment in (
                ("error", [], "corner error"),
                (
                    "pass",
                    [{"severity": "error", "code": "measurement", "message": "no op"}],
                    "no op",
                ),
            ):
                with self.subTest(status=status, diagnostics=diagnostics):
                    write_op("shelf", 1.8, diagnostics, status)
                    invalid = rows()
                    self.assertFalse(screen.advance(invalid, "tt"))
                    for r in invalid:
                        if r["design"] == "baseline":
                            self.assertIsNone(r["reason"])
                        else:
                            self.assertTrue(
                                r["reason"]
                                and r["reason"].startswith("operating point")
                                and fragment in r["reason"],
                                r["reason"],
                            )
            write_op("shelf", 1.8)
            self.assertTrue(screen.advance(rows(), "tt"))


class Submit(unittest.TestCase):
    def test_refused_submits_map_into_keyed_errors(self):
        """submit() rides fc.submit_all(), so an envelope refusal comes back
        from run_klt_sim as {"key": ..., "error": ...} and must land in the
        campaign's {key: error} dict (issue #728)."""

        def fake_submit(key, path, out, env):
            if key == "bad":
                return {"key": key, "error": "batch_no_capacity"}
            return {"key": key, "resp": corner_response({"pm": 60, "gm": 30})}

        with tempfile.TemporaryDirectory() as tmp:
            jobs = [("good", Path("/n/good.json")), ("bad", Path("/n/bad.json"))]
            with mock.patch.object(screen.fc, "submit", fake_submit):
                errors = screen.submit(jobs, Path(tmp), {}, 2)
        self.assertEqual(errors, {"bad": "batch_no_capacity"})


class Preflight(unittest.TestCase):
    """`run_preflight`, the batch-probe reader this screen shares with the #1068 follow-on."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.scratch = Path(tmp.name)

    def read(self, code, stdout, stderr="", **kw):
        """The report read from a probe that exited `code` after writing `stdout`."""
        done = subprocess.CompletedProcess([], code, stdout, stderr)
        with mock.patch.object(subprocess, "run", return_value=done) as self.launched:
            probe, info = screen.run_preflight(self.scratch, {"PDK_ROOT": "/pdk"}, **kw)
        self.assertIs(probe, done)
        return info

    def transcript(self):
        return (self.scratch / "probe.txt").read_text()

    def test_reads_back_what_the_probe_prints(self):
        # The producer's own `--keep --json` output, accepted and refused, so a change
        # to what batch-preflight.py prints is caught here, in the one reader.
        bp = load_script("batch_preflight_691", BIN / "batch-preflight.py")
        accepted = {
            "status": "pass",
            "environment": {
                "remote": {"job_id": "klt-sim-aaa111", "state": "done", "exit_code": "0"}
            },
            "corners": [{"process": "tt", "temperature_c": 27.0, "status": "pass"}],
        }

        def refuse(cr, scratch):
            raise OSError("klt not found")

        fake_cr = types.SimpleNamespace(HarnessError=RuntimeError)
        for submit, want in (
            (lambda cr, scratch: accepted, (0, "klt-sim-aaa111", "")),
            (refuse, (1, None, "klt not found")),
        ):
            printed = io.StringIO()
            with (
                mock.patch.object(tempfile, "tempdir", str(self.scratch)),
                contextlib.redirect_stdout(printed),
            ):
                code = bp.main(["--keep", "--json"], cr=fake_cr, submit=submit)
            info = self.read(code, printed.getvalue(), absent={"job_id": "stand-in"})
            self.assertEqual((code, info["exit"]), (want[0], want[0]))
            self.assertEqual((info["job_id"], info["reason"]), want[1:])

    def test_runs_the_probe_in_scratch_and_reads_the_first_report_line(self):
        first = '{"exit": 0, "job_id": "klt-sim-aaa111"}'
        info = self.read(
            0,
            f"job id : klt-sim-aaa111  \n{first}\n" + '{"exit": 9}\n',
            "klt: warning \t\n",
            absent={"job_id": None},
        )
        self.assertEqual(info, json.loads(first))
        self.assertEqual(
            self.transcript(),
            f"job id : klt-sim-aaa111\n{first}\n" + '{"exit": 9}\nklt: warning\n',
        )
        self.launched.assert_called_once_with(
            [sys.executable, str(BIN / "batch-preflight.py"), "--keep", "--json"],
            env={"PDK_ROOT": "/pdk", "TMPDIR": str(self.scratch)},
            capture_output=True,
            text=True,
        )

    def test_missing_report_is_the_process_exit_or_1(self):
        # A pretty-printed error envelope is not a report line.
        for code, want in ((0, 1), (7, 7)):
            self.assertEqual(
                self.read(code, '{\n  "error": 1\n}\n'),
                {"exit": want, "reason": "missing preflight report"},
            )
        info = self.read(7, "", absent={"job_id": None})
        self.assertEqual(
            list(info.items()),
            [("exit", 7), ("reason", "missing preflight report"), ("job_id", None)],
        )

    def test_malformed_report_raises_after_the_transcript_is_saved(self):
        with self.assertRaises(json.JSONDecodeError):
            self.read(0, '{"exit": 0, "job_id": }\n')
        self.assertEqual(self.transcript(), '{"exit": 0, "job_id": }\n')


report = load_script("rcz_shelf_report_691", BIN / "rcz-shelf-691-report.py")


class Reporting(unittest.TestCase):
    def write(self, out, key, resp):
        path = out / "responses" / key
        path.mkdir(parents=True, exist_ok=True)
        (path / "klt.stdout").write_text(json.dumps(resp))

    def unavailable_gm(self, pm, message="gain_margin_db is unavailable (no_downward_phase_crossing)"):
        return {
            "environment": {"remote": {"job_id": "job"}},
            "corners": [
                {
                    "process": "tt",
                    "temperature_c": 27,
                    "status": "error",
                    "measurements": [
                        {"name": "pm", "value": pm, "status": "pass"},
                        {"name": "gm", "value": None, "status": "error"},
                    ],
                    "diagnostics": [
                        {
                            "severity": "error",
                            "code": "measurement",
                            "message": message,
                        }
                    ],
                }
            ],
        }

    def test_valid_shelf_failures_lead_the_next_action(self):
        """A candidate that fails valid points is revised even when some
        paired points are invalid; the invalid ones are still named."""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            meta = {"mechanism": screen.MECHANISM, "preflight": {"exit": 0}, "errors": {}}
            (out / "campaign.json").write_text(json.dumps(meta))
            for design in screen.DESIGNS:
                self.write(
                    out,
                    screen.op_key("tt", design),
                    corner_response({f"op_{k}.vout": 1.8 for k in screen.LOADS}),
                )
            base_bad = {"10uA", "30uA", "100uA", "300uA", "1mA"}
            shelf_bad = {"300uA", "1mA", "50mA"}
            for cap, esr, load in screen.grid("tt"):
                for design in screen.DESIGNS:
                    if (cap, esr) == ("4.7u", "500m") and load in (
                        base_bad if design == "baseline" else shelf_bad
                    ):
                        resp = self.unavailable_gm(30.0)
                    else:
                        resp = corner_response(
                            {"pm": 21.3, "gm": 43.4}
                            if design == "shelf"
                            else {"pm": 60.0, "gm": 50.0}
                        )
                    self.write(out, screen.key_for("tt", design, cap, esr, load), resp)

            verdict = report.render(out)
            self.assertEqual(verdict["verdict"], "REVISE")
            self.assertEqual(
                (verdict["ac"]["tt"]["shelf"]["valid"], verdict["ac"]["tt"]["baseline"]["valid"]),
                (39, 37),
            )
            self.assertTrue(verdict["next_action"].startswith("Move the bypass transition"))
            self.assertIn("Resolve the missing or invalid paired measurements", verdict["next_action"])
            # Every zero-load shelf row fails here, so the action claims no repair.
            self.assertNotIn("zero-load", verdict["next_action"])
            # Shelf failures lead next_action, yet the invalid baseline rows are
            # still named as blocking, by condition and reason (DR-016).
            blocking = verdict["blocking_baseline_rows"]
            self.assertEqual(
                [b["condition"] for b in blocking],
                [f"4.7uF / 500mΩ / {load} / tt 27 °C" for load in ("10uA", "30uA", "100uA", "300uA", "1mA")],
            )
            self.assertTrue(all("no_downward_phase_crossing" in b["reason"] for b in blocking))
            tables = (out / "tables.md").read_text()
            self.assertIn("### Baseline rows blocking the tt stage", tables)
            for b in blocking:
                self.assertIn(f"| {b['condition']} | {b['reason']} |", tables)

            # A zero-load repair is a measured baseline failure that the shelf
            # passes. A preserved pass, a still-failing or invalid row, and a
            # repair at another load are not one.
            fail, ok = {"pm": 18.96, "gm": 68.67}, {"pm": 59.98, "gm": 49.43}
            for cap, esr, load, base, shelf in (
                ("0.33u", "0", "0mA", fail, ok),
                ("0.33u", "10m", "0mA", fail, ok),
                ("0.33u", "500m", "0mA", fail, fail),
                ("4.7u", "0", "0mA", ok, ok),
                ("4.7u", "10m", "0mA", None, ok),
                ("4.7u", "500m", "0mA", fail, None),
                ("0.33u", "0", "50mA", fail, ok),
            ):
                for design, values in (("baseline", base), ("shelf", shelf)):
                    self.write(
                        out,
                        screen.key_for("tt", design, cap, esr, load),
                        corner_response(values) if values else self.unavailable_gm(60.0),
                    )
            verdict = report.render(out)
            self.assertEqual(
                verdict["next_action"],
                "Move the bypass transition or change the residual resistance to "
                "address the limiting conditions above, retaining the zero-load "
                "repair measured at 0.33uF / 0Ω / 0mA / tt 27 °C, "
                "0.33uF / 10mΩ / 0mA / tt 27 °C. Resolve the missing or invalid "
                "paired measurements before the next screen.",
            )

            # Every valid shelf point passing: only the invalid companions remain.
            for cap, esr, load in screen.grid("tt"):
                if (cap, esr, load) not in {("4.7u", "500m", l) for l in shelf_bad}:
                    self.write(
                        out,
                        screen.key_for("tt", "shelf", cap, esr, load),
                        corner_response({"pm": 60.0, "gm": 50.0}),
                    )
            verdict = report.render(out)
            self.assertEqual(
                (verdict["ac"]["tt"]["shelf"]["valid"], verdict["ac"]["tt"]["shelf"]["failed"]),
                (39, []),
            )
            self.assertEqual(
                verdict["next_action"],
                "Resolve the missing or invalid paired measurements before changing the network.",
            )

    def test_baseline_row_without_a_crossing_is_named_as_blocking(self):
        """DR-016: a baseline leg whose loop gain has no -180 degree crossing
        stays invalid. The stage cannot advance on it, the report names the
        row as blocking by condition and reason, and its GM is neither a
        number nor an infinity."""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            meta = {"mechanism": screen.MECHANISM, "preflight": {"exit": 0}, "errors": {}}
            (out / "campaign.json").write_text(json.dumps(meta))
            for design in screen.DESIGNS:
                self.write(
                    out,
                    screen.op_key("tt", design),
                    corner_response({f"op_{k}.vout": 1.8 for k in screen.LOADS}),
                )
            leg = ("4.7u", "500m", "10uA")
            # The diagnostic message is klt's, as the committed 2026-12-21 record carries it.
            reason = (
                "[transfer_metric_unavailable] measurement 'gm': gain_margin_db is "
                "unavailable (no_downward_phase_crossing)"
            )
            for cap, esr, load in screen.grid("tt"):
                for design in screen.DESIGNS:
                    no_crossing = design == "baseline" and (cap, esr, load) == leg
                    resp = (
                        self.unavailable_gm(17.92, reason)
                        if no_crossing
                        else corner_response({"pm": 60.0, "gm": 50.0})
                    )
                    self.write(out, screen.key_for("tt", design, cap, esr, load), resp)

            rows = screen.ac_rows(out, "tt", meta)
            self.assertFalse(screen.advance(rows, "tt"))
            blocked = next(
                r for r in rows if (r["design"], r["cap"], r["esr"], r["load"]) == ("baseline", *leg)
            )
            self.assertIsNone(blocked["gm"])
            named = "4.7uF / 500mΩ / 10uA / tt 27 °C"

            verdict = report.render(out)
            self.assertEqual(verdict["verdict"], "REVISE")
            self.assertNotIn("pvt", verdict["ac"])
            self.assertEqual(
                verdict["blocking_baseline_rows"], [{"condition": named, "reason": reason}]
            )
            self.assertNotIn("gm", verdict["blocking_baseline_rows"][0])
            baseline = verdict["ac"]["tt"]["baseline"]
            self.assertEqual((baseline["valid"], baseline["total"]), (41, 42))
            self.assertNotEqual(baseline["worst"]["gm"]["condition"], named)
            tables = (out / "tables.md").read_text()
            self.assertIn("### Baseline rows blocking the tt stage", tables)
            self.assertIn(f"| {named} | {reason} |", tables)
            # The stage table shows the blocked leg's GM as an em dash, never a number.
            cell = next(
                l
                for l in tables.splitlines()
                if l.startswith(f"| {named} |") and "17.92" in l
            )
            self.assertIn("17.92 / — (", cell)

            # A shelf failure alone blocks the stage: no baseline row is named,
            # and the report says so rather than staying silent.
            self.write(
                out,
                screen.key_for("tt", "baseline", *leg),
                corner_response({"pm": 17.92, "gm": 20.0}),
            )
            self.write(
                out,
                screen.key_for("tt", "shelf", "0.33u", "0", "0mA"),
                corner_response({"pm": 20.0, "gm": 30.0}),
            )
            self.assertFalse(screen.advance(screen.ac_rows(out, "tt", meta), "tt"))
            verdict = report.render(out)
            self.assertEqual(verdict["blocking_baseline_rows"], [])
            tables = (out / "tables.md").read_text()
            self.assertIn("No baseline row blocks the tt stage", tables)
            self.assertNotIn("| Condition | Reason |", tables)

    def test_replay_the_refused_preflight(self):
        # The source is the actual refused probe. No prior campaign is a data source.
        rec = BIN.parent / "loop-gain/diagnostics/20261120-223530-542c11e-rcz-shelf"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "campaign.json").write_bytes((rec / "campaign.json").read_bytes())
            verdict = report.render(out)
            self.assertEqual(verdict["verdict"], "REVISE")
            self.assertFalse(verdict["ac_evidence_complete"])
            self.assertNotIn("pvt", verdict["ac"])
            for result in verdict["ac"]["tt"].values():
                self.assertEqual((result["valid"], result["total"]), (0, 42))
                self.assertIsNone(result["worst"]["pm"])
            # Every baseline row is unmeasured, so each one is named as blocking.
            blocking = verdict["blocking_baseline_rows"]
            self.assertEqual(len(blocking), 42)
            self.assertEqual({b["reason"] for b in blocking}, {"preflight refused"})
            self.assertIn("| Condition | Reason |", (out / "tables.md").read_text())
            # The archived record stays untouched; this render publishes the full
            # possible-request grid that the archived hand tally understated, keeps
            # the refusal and its skipped stages explicit, and is deterministic.
            self.assertEqual(
                verdict["possible_requests"],
                {"tt_ac": 84, "pvt_ac": 28, "op": 4, "survivor": 6, "total": 122},
            )
            tables = (out / "tables.md").read_text()
            self.assertIn("**Total if all gates pass** | **122**", tables)
            for stage in screen.CORNERS:
                for design in screen.DESIGNS:
                    self.assertIn(f"`{screen.op_key(stage, design)}`", tables)
            self.assertIn("preflight refused", tables)
            self.assertIn("require an accepted batch preflight", tables)
            self.assertIn(
                "Iq and load transients require both paired AC stages to clear.",
                tables,
            )
            first = (
                (out / "tables.md").read_bytes(),
                (out / "verdict.json").read_bytes(),
            )
            report.render(out)
            self.assertEqual(
                (
                    (out / "tables.md").read_bytes(),
                    (out / "verdict.json").read_bytes(),
                ),
                first,
            )
            with self.assertRaises(ValueError):
                report.render(out, adoption_issue=1)

    def test_published_inventory_matches_the_request_builders(self):
        # The published counts are derived, not hand-tallied: enumerate the real
        # builders into a scratch directory and compare every key by category.
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "requests").mkdir()
            pdk = {"variant": "sky130A", "ngspice_lib": "model"}
            built = {stage: set() for stage in screen.CORNERS}
            op, survivor = set(), set()
            for stage in screen.CORNERS:
                for design in screen.DESIGNS:
                    built[stage].update(
                        k for k, _ in screen.ac_requests(out, pdk, BODY, stage, design)
                    )
                    op.update(
                        k for k, _ in screen.op_requests(out, pdk, BODY, stage, design)
                    )
            for design in screen.DESIGNS:
                survivor.update(
                    k for k, _ in screen.survivor_requests(out, pdk, BODY, design)
                )
            inv = report.request_inventory()
            self.assertEqual({s: set(v) for s, v in inv["ac"].items()}, built)
            self.assertEqual(set(inv["op"]), op)
            self.assertEqual(set(inv["survivor"]), survivor)
            every = [
                k for v in inv["ac"].values() for k in v
            ] + inv["op"] + inv["survivor"]
            self.assertEqual(len(every), len(set(every)))
            self.assertEqual(
                (len(inv["ac"]["tt"]), len(inv["ac"]["pvt"])), (84, 28)
            )
            self.assertEqual((len(inv["op"]), len(inv["survivor"])), (4, 6))
            self.assertEqual(len(every), 122)

    def test_transient_crossings_must_match_observed_excursions(self):
        m = {
            "vmin": 1.79,
            "vmax": 1.81,
            "pre": 1.8,
            "vfin": 1.8,
            "tlo": None,
            "thi": None,
        }
        self.assertEqual(report.tran_result(m)["rec_us"], 0)
        self.assertFalse(report.tran_result(dict(m, vmax=1.9, vfin=1.85))["recovered"])
        self.assertFalse(
            report.tran_result(dict(m, vmin=1.74, vmax=1.89, thi=0.00015))["valid"]
        )
        self.assertAlmostEqual(
            report.tran_result(dict(m, vmin=1.70, tlo=0.00014))["rec_us"], 40
        )

    def test_transient_limits_are_inclusive_at_reported_precision(self):
        m = {
            "pre": 1.8,
            "vmin": 1.8,
            "vmax": 1.8,
            "vfin": 1.8,
            "tlo": None,
            "thi": None,
        }
        down = report.tran_result(dict(m, pre=1.8, vmin=1.65, vfin=1.8, tlo=0.00012))
        up = report.tran_result(dict(m, vmax=1.95, vfin=1.8, thi=0.00012))
        self.assertEqual(down["peak_v"], up["peak_v"])
        self.assertEqual(down["peak_v"], 0.15)
        self.assertEqual(down["rec_us"], 20.0)
        # the strict inequality on peak and recovery lives in the table; these sit on the limit
        self.assertFalse(
            report.tran_result(dict(m, vmin=1.6499, tlo=0.00012))["peak_v"] <= 0.15
        )
        for edge in (1.782, 1.818):
            r = report.tran_result(
                dict(m, vmin=1.7, vfin=edge, tlo=0.00014, thi=0.00014)
            )
            self.assertTrue(r["recovered"], edge)
        for edge in (1.7819, 1.8181):
            r = report.tran_result(
                dict(m, vmin=1.7, vfin=edge, tlo=0.00014, thi=0.00014)
            )
            self.assertFalse(r["recovered"], edge)
        self.assertEqual(
            report.tran_result(dict(m, vmin=1.782, vmax=1.818))["rec_us"], 0.0
        )

    def test_survivor_warning_diagnostics_invalidate_the_corner(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            path = out / "responses" / "iq__baseline"
            path.mkdir(parents=True)
            resp = corner_response({"iq_0mA.ivin": 1e-5}, [SINGULAR], "ss", -40)
            (path / "klt.stdout").write_text(json.dumps(resp))
            _, _, error = report.survivor_corner(out, "iq__baseline", "ss", -40)
            self.assertIn("singular matrix", error)
            resp["corners"][0]["diagnostics"] = []
            (path / "klt.stdout").write_text(json.dumps(resp))
            self.assertIsNone(report.survivor_corner(out, "iq__baseline", "ss", -40)[2])

    def test_survivor_iq_delta_and_strict_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            for design, draw in (("baseline", 0.050029), ("shelf", 0.050030)):
                path = out / "responses" / f"iq__{design}"
                path.mkdir(parents=True)
                values = {
                    "iq_0mA.ivin": 0.000014,
                    "iq_0mA.vout": 1.8,
                    "iq_50mA.ivin": draw,
                    "iq_50mA.vout": 1.8,
                }
                data = {
                    "environment": {"remote": {"job_id": "test"}},
                    "corners": [
                        {
                            "process": "ss",
                            "temperature_c": -40,
                            "status": "pass",
                            "measurements": [
                                {"name": k, "value": v, "status": "pass"}
                                for k, v in values.items()
                            ],
                        }
                    ],
                }
                (path / "klt.stdout").write_text(json.dumps(data))
            iq, tran = report.survivor_tables(out, [])
            self.assertEqual(len(iq), 18)
            self.assertEqual(len(tran), 36)
            row = next(
                r
                for r in iq
                if (r["process"], r["temp"], r["load"]) == ("ss", -40, "50mA")
            )
            self.assertEqual(
                (row["delta_uA"], row["shelf"]["iq_uA"], row["passed"]), (1, 30, False)
            )
            self.assertFalse(any(r["passed"] for r in tran))
