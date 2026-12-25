"""Tests for the #1011 gain-margin-without-a-crossing record. No simulator or fleet needed.

Synthetic fixtures are analytic loop gains written in the shape of klt's
`complex_vectors.json` sidecar. The invariant: a leg without klt's gain margin is
`unresolved`, and is never given a number, an infinity or a pass. The committed
record is then replayed on a scratch copy and must regenerate byte-identically.
"""

from __future__ import annotations

import cmath
import contextlib
import io
import json
import math
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _sim_script_loader import load_script

SIM_DIR = Path(__file__).resolve().parents[1]
RECORD = next((SIM_DIR / "loop-gain" / "diagnostics").glob("*-gm-no-crossing"))
report = load_script("crossing_report_1011", RECORD / "crossing_report.py", register=True)
campaign = load_script("crossing_campaign_1011", RECORD / "crossing_campaign.py", register=True)
screen = campaign.screen
ce = report.load_extractor()
STATUSES = {
    "finite",
    "multiple_crossings",
    "truncated_range",
    "absent_in_range",
    "starts_past_180",
    "no_unity_crossing",
}
BODY = """COUT VOUT VESR 1u m=1
HESR VESRS 0 VESRSENSE 0.01
RLOAD VOUT 0 1800 m=1
.subckt ldo VOUT VREF EN VIN
XR_CZ EA_CZ EA_OUT 0 sky130_fd_pr__res_xhigh_po W=0.42 L=52 mult=1 m=1
.ends
"""


def grid(lo, hi, ppd=30):
    n = int(round((math.log10(hi) - math.log10(lo)) * ppd)) + 1
    return [10 ** (math.log10(lo) + k / ppd) for k in range(n)]


def poles3(s):
    """Three poles at 1 kHz, DC gain 100: crosses -180 deg at sqrt(3) kHz with |T| = 12.5."""
    return 100.0 / (1 + s / (2 * math.pi * 1e3)) ** 3


def poles3_stable(s):
    """As above with DC gain 2: |T| = 0.25 at the crossing, GM = 12.04 dB."""
    return 2.0 / (1 + s / (2 * math.pi * 1e3)) ** 3


def no_crossing(s):
    """Two poles and a zero: the phase dips towards -180 deg and recovers to -90 deg."""
    w = 2 * math.pi
    return 3000.0 * (1 + s / (w * 300)) / ((1 + s / (w * 0.1)) * (1 + s / (w * 10)))


def sidecar(tf, lo=1e-2, hi=1e9, num="v(xldo.fb)", den="v(xldo.lg_den)"):
    """A `complex_vectors.json` object for loop gain `tf`: fb = T/(1+T), lg_den = 1 - fb."""
    freq = grid(lo, hi)
    t = [tf(2j * math.pi * f) for f in freq]
    fb = [z / (1 + z) for z in t]
    dn = [1 - z for z in fb]
    return {
        "vectors": [num, den],
        "points": len(freq),
        "frequency_hz": freq,
        "data": {
            num: {"real": [z.real for z in fb], "imag": [z.imag for z in fb]},
            den: {"real": [z.real for z in dn], "imag": [z.imag for z in dn]},
        },
    }


def render(record):
    """Run the report on `record`, keeping its progress lines out of the test output."""
    with contextlib.redirect_stdout(io.StringIO()):
        return report.main([str(record)])


def klt(gm, status="pass", diagnostics=()):
    return {
        "corner_status": status,
        "measurements": {"pm": 50.0, "gm": gm, "fc": 1e3, "dc": 100.0},
        "error_diagnostics": list(diagnostics),
    }


NO_GM = (
    "[transfer_metric_unavailable] measurement 'gm': gain_margin_db is unavailable "
    "(no_downward_phase_crossing)"
)


class Sidecar(unittest.TestCase):
    def test_recovers_the_loop_gain(self):
        freq, re_, im_ = report.read_sidecar(sidecar(poles3))
        for f, r, i in zip(freq, re_, im_, strict=True):
            want = poles3(2j * math.pi * f)
            self.assertLess(abs(complex(r, i) - want), 1e-9 * max(1.0, abs(want)))

    def test_vector_names_are_case_insensitive(self):
        data = sidecar(poles3, num="V(XLDO.FB)", den="V(xldo.LG_DEN)")
        self.assertEqual(len(report.read_sidecar(data)[0]), data["points"])

    def test_unusable_sidecars_are_refused(self):
        def broken(edit):
            data = sidecar(poles3)
            edit(data)
            return data

        cases = {
            "missing": lambda d: d["data"].pop("v(xldo.lg_den)"),
            "grid": lambda d: d["data"]["v(xldo.fb)"]["real"].pop(),
            "non-finite": lambda d: d["data"]["v(xldo.fb)"]["imag"].__setitem__(4, math.nan),
            "increasing": lambda d: d["frequency_hz"].__setitem__(5, d["frequency_hz"][4]),
            "frequency_hz": lambda d: d.pop("frequency_hz"),
            "zero": lambda d: (
                d["data"]["v(xldo.lg_den)"]["real"].__setitem__(7, 0.0),
                d["data"]["v(xldo.lg_den)"]["imag"].__setitem__(7, 0.0),
            ),
        }
        for word, edit in cases.items():
            with self.subTest(word), self.assertRaisesRegex(ValueError, word):
                report.read_sidecar(broken(edit))

    def test_truncate_keeps_the_shared_grid(self):
        long = report.read_sidecar(sidecar(no_crossing, hi=1e12))
        short = report.read_sidecar(sidecar(no_crossing, hi=1e9))
        cut = report.truncate(*long, short[0][-1])
        self.assertEqual(len(cut[0]), len(short[0]))
        self.assertEqual(len(long[0]) - len(cut[0]), 90)


class Classify(unittest.TestCase):
    def test_finite_crossing_carries_a_number(self):
        view = report.response_view(ce.analyze(*report.read_sidecar(sidecar(poles3_stable))))
        self.assertEqual(view["status"], "finite")
        self.assertEqual(view["n_negative_axis_crossings"], 1)
        self.assertAlmostEqual(view["gm_db"], 20 * math.log10(4), delta=0.05)
        self.assertAlmostEqual(view["legacy_gm_db"], view["gm_db"], delta=0.05)

    def test_absent_crossing_carries_no_number(self):
        resp = report.read_sidecar(sidecar(no_crossing))
        view = report.response_view(ce.analyze(*resp))
        self.assertEqual(view["status"], "absent_in_range")
        self.assertFalse(view["gm_supported"])
        self.assertEqual(view["n_negative_axis_crossings"], 0)
        for name in ("gm_db", "worst_gm_db", "legacy_gm_db", "gm_crossing_hz"):
            self.assertIsNone(view[name])
        self.assertIsNotNone(view["pm_deg"])

    def test_quantities_of_a_loop_without_a_crossing(self):
        freq, re_, im_ = report.read_sidecar(sidecar(no_crossing))
        q = report.quantities(freq, re_, im_, ce)
        view = report.response_view(ce.analyze(freq, re_, im_))
        closest = q["closest_approach_to_axis"]
        # No crossing: the closest approach is the phase minimum, and it is not on the axis.
        self.assertAlmostEqual(closest["angle_deg"], 180.0 + view["min_phase_deg"], places=9)
        self.assertEqual(closest["f_hz"], view["f_at_min_phase_hz"])
        self.assertGreater(closest["angle_deg"], 5.0)
        dense = min(abs(1 + no_crossing(2j * math.pi * f)) for f in grid(1e-2, 1e9, 300))
        vm = q["vector_margin"]
        self.assertAlmostEqual(vm["min_abs_one_plus_t"], dense, delta=0.02 * dense)
        self.assertAlmostEqual(vm["sensitivity_peak_db"], -20 * math.log10(dense), delta=0.2)
        self.assertGreater(vm["sensitivity_peak_db"], 0.0)
        # Sectors nest, and the widest one spans the unity crossing of this loop.
        counts = [q["sectors"][str(h)]["n_samples"] for h in report.SECTORS_DEG]
        self.assertEqual(counts, sorted(counts, reverse=True))
        wide = q["sectors"]["45"]
        self.assertGreater(wide["max_gain_db"], 0.0)
        self.assertLess(wide["min_gain_db"], 0.0)
        self.assertEqual(q["sectors"]["10"], {"n_samples": 0})
        self.assertGreaterEqual(q["high_frequency"]["f_hz"], report.HF_FROM_HZ)

    def test_closest_approach_of_a_crossing_loop_is_at_the_crossing(self):
        freq, re_, im_ = report.read_sidecar(sidecar(poles3_stable))
        closest = report.quantities(freq, re_, im_, ce)["closest_approach_to_axis"]
        self.assertLess(closest["angle_deg"], 10.0)
        self.assertAlmostEqual(closest["f_hz"], 1e3 * math.sqrt(3), delta=150)

    def test_axis_angle_is_independent_of_the_branch(self):
        for deg, want in ((-170.0, 10.0), (170.0, 10.0), (-190.0, 10.0), (0.0, 180.0)):
            z = cmath.rect(2.0, math.radians(deg))
            self.assertAlmostEqual(report.axis_angle_deg(z.real, z.imag), want, places=9)


class Outcome(unittest.TestCase):
    def test_existing_rule_grades_a_klt_gain_margin(self):
        self.assertEqual(
            report.outcome(klt(12.0), 10.0),
            {"outcome": "graded", "gm_db": 12.0, "meets_gm_min": True},
        )
        self.assertFalse(report.outcome(klt(9.99), 10.0)["meets_gm_min"])
        self.assertTrue(report.outcome(klt(10.0), 10.0)["meets_gm_min"])

    def test_missing_gain_margin_is_unresolved_never_a_pass(self):
        for view in (
            klt(None, "error", [NO_GM]),
            klt(None),
            klt(12.0, "error", ["solver diagnostic"]),
            klt(12.0, "inconclusive"),
            {},
            None,
        ):
            with self.subTest(view=view):
                got = report.outcome(view, 10.0)
                self.assertEqual(got["outcome"], "unresolved")
                self.assertIsNone(got["gm_db"])
                self.assertIsNone(got["meets_gm_min"])
                self.assertTrue(got["reason"])
        reason = report.outcome(klt(None, "error", [NO_GM]), 10.0)["reason"]
        self.assertIn("no_downward_phase_crossing", reason)

    def test_klt_view_never_passes_an_errored_or_infinite_measurement(self):
        resp = {
            "environment": {"remote": {"job_id": "klt-sim-0"}},
            "corners": [
                {
                    "status": "error",
                    "measurements": [
                        {"name": "pm", "value": 20.0, "status": "pass"},
                        {"name": "gm", "value": None, "status": "error"},
                        {"name": "fc", "value": math.inf, "status": "pass"},
                        {"name": "dc", "value": 12.0, "status": "fail"},
                    ],
                    "diagnostics": [
                        {"severity": "error", "code": "measurement", "message": NO_GM},
                        {"severity": "info", "code": "dc_homotopy_recovery"},
                    ],
                }
            ],
        }
        view = report.klt_view(resp)
        self.assertEqual(view["measurements"], {"pm": 20.0, "gm": None, "fc": None, "dc": None})
        self.assertEqual(view["error_diagnostics"], [NO_GM])
        self.assertEqual(report.outcome(view, 10.0)["outcome"], "unresolved")
        self.assertIsNone(report.klt_view({"corners": []})["corner_status"])


def write_leg(record, key, tf, gm, hi):
    corner = record / "responses" / key / "tt_novdd_27C"
    corner.mkdir(parents=True)
    (corner / "complex_vectors.json").write_text(json.dumps(sidecar(tf, hi=hi)))
    error = gm is None
    resp = {
        "environment": {"remote": {"job_id": "klt-sim-" + key[-8:]}},
        "corners": [
            {
                "status": "error" if error else "pass",
                "measurements": [
                    {"name": "pm", "value": 30.0, "status": "pass"},
                    {"name": "gm", "value": gm, "status": "error" if error else "pass"},
                    {"name": "fc", "value": 500.0, "status": "pass"},
                ],
                "diagnostics": (
                    [{"severity": "error", "code": "measurement", "message": NO_GM}]
                    if error
                    else []
                ),
            }
        ],
    }
    (corner.parent / "report.json").write_text(json.dumps(resp))


class SyntheticRecord(unittest.TestCase):
    def build(self, tmp):
        record = Path(tmp)
        legs = [
            ("s1__prod", "subject", "500m", "10uA", "prod"),
            ("s1__ext", "subject", "500m", "10uA", "ext"),
            ("s2__prod", "subject", "500m", "1mA", "prod"),
            ("s2__ext", "subject", "500m", "1mA", "ext"),
            ("c1__prod", "control_esr", "10m", "10uA", "prod"),
        ]
        meta = {
            "issue": 1011,
            "dut_sha": "0" * 40,
            "condition": {"process": "tt", "temperature_c": 27.0, "supply_v": 3.3},
            "thresholds": {"pm_min_deg": 45.0, "gm_min_db": 10.0},
            "sweeps": {"prod": "dec 30 1e-2 1e9", "ext": "dec 30 1e-2 1e12"},
            "legs": [
                dict(zip(("key", "role", "esr", "load", "sweep"), leg, strict=True), cap="4.7u")
                for leg in legs
            ],
            "op_key": "op",
            "errors": {"s2__ext": "batch_no_capacity: refused\nmore"},
        }
        (record / "campaign.json").write_text(json.dumps(meta))
        write_leg(record, "s1__prod", no_crossing, None, 1e9)
        write_leg(record, "s1__ext", no_crossing, None, 1e12)
        write_leg(record, "s2__prod", poles3_stable, 12.04, 1e9)
        write_leg(record, "c1__prod", poles3_stable, 12.04, 1e9)
        return record

    def test_report_states_one_outcome_per_subject_leg(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = self.build(tmp)
            self.assertEqual(render(record), 0)
            res = json.loads((record / "results.json").read_text())
            tables = (record / "tables.md").read_text()
        first, second = res["subject"]
        self.assertEqual(first["outcome"], "unresolved")
        self.assertIsNone(first["gm_db"])
        self.assertEqual(first["response_status_prod"], "absent_in_range")
        self.assertEqual(first["response_status_ext"], "absent_in_range")
        self.assertLess(first["ext_vs_prod_max_abs_delta_t"], 1e-9)
        self.assertEqual(second["outcome"], "graded")
        self.assertTrue(second["meets_gm_min"])
        # The refused extended leg is a named gap, not a filled-in result.
        self.assertIsNone(second["response_status_ext"])
        missing = next(r for r in res["legs"] if r["key"] == "s2__ext")
        self.assertEqual(missing["error"], "no batch response")
        self.assertIn("NOT MEASURED (no batch response)", tables)
        self.assertIn("batch_no_capacity", tables)
        self.assertEqual(res["operating_point"]["error"], "no batch response")
        control = res["controls"][0]
        self.assertAlmostEqual(control["klt_minus_response_gm_db"], 0.0, delta=0.05)
        # The subject leg is read at the sample nearest its control's axis crossing.
        twin = first["twin"]
        self.assertEqual(twin["key"], "c1__prod")
        self.assertAlmostEqual(twin["axis_crossing_hz"], 1e3 * math.sqrt(3), delta=40)
        self.assertLess(abs(math.log10(twin["subject_sample_hz"] / twin["axis_crossing_hz"])), 1 / 60)
        want = no_crossing(2j * math.pi * twin["subject_sample_hz"])
        self.assertAlmostEqual(twin["subject_gain_db"], 20 * math.log10(abs(want)), places=6)
        self.assertAlmostEqual(
            twin["subject_axis_angle_deg"], 180 - abs(math.degrees(cmath.phase(want))), places=6
        )
        self.assertNotIn("twin", second)
        self.assertIn("| 1mA | — | — | — | — | no control measured |", tables)
        row = next(
            ln for ln in tables.splitlines() if ln.startswith("| 500mΩ / 10uA | unresolved")
        )
        self.assertIn("| — |", row)
        for word in ("inf", "PASS", "nan"):
            self.assertNotIn(word, tables)


    def test_report_never_writes_into_a_committed_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = self.build(tmp)
            with (
                mock.patch.object(report, "tracked", return_value=True),
                self.assertRaises(SystemExit) as caught,
            ):
                render(record)
            self.assertIn("append-only", str(caught.exception))
            self.assertFalse((record / "results.json").exists())
            self.assertFalse((record / "tables.md").exists())
            self.assertFalse(report.tracked(record))


class Campaign(unittest.TestCase):
    def test_legs_cover_the_five_subject_loads_and_finite_controls(self):
        legs = campaign.legs()
        self.assertEqual(len(legs), len({leg[0] for leg in legs}))
        subject = [leg for leg in legs if leg[1] == "subject"]
        self.assertEqual(
            {(leg[2], leg[3], leg[4]) for leg in subject},
            {("4.7u", "500m", load) for load in ("10uA", "30uA", "100uA", "300uA", "1mA")},
        )
        self.assertEqual({leg[5] for leg in subject}, {"prod", "ext"})
        self.assertEqual(len(subject), 10)
        controls = [leg for leg in legs if leg[1] != "subject"]
        self.assertEqual(len(controls), 7)
        self.assertEqual({leg[5] for leg in controls}, {"prod"})
        self.assertEqual(campaign.SWEEPS["prod"], "dec 30 1e-2 1e9")

    def test_request_is_the_screen_deck_plus_the_complex_response(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "requests").mkdir()
            path = campaign.write_request(
                out,
                {"variant": "sky130A", "ngspice_lib": "model"},
                "k",
                campaign.ac_deck(BODY, "4.7u", "500m", "10uA"),
                campaign.ac_shape("ext", 600),
            )
            req = json.loads(path.read_text())
            deck = Path(req["netlist"]).read_text()
            pdk = {"variant": "sky130A", "ngspice_lib": "model"}
            screen_jobs = dict(screen.ac_requests(out, pdk, BODY, "tt", "baseline"))
            twin = json.loads(screen_jobs["tt__baseline__4.7u_500m_10uA"].read_text())
            twin_deck = Path(twin["netlist"]).read_text()
        # Byte-for-byte the paired screen's baseline deck for the same leg.
        self.assertEqual(deck, twin_deck)
        for line in (
            "COUT VOUT VESR 4.7u m=1",
            "HESR VESRS 0 VESRSENSE 0.5",
            "RLOAD VOUT 0 180k m=1",
            campaign.fc.LOOP_GAIN_PROBE,
            "XR_CZ EA_CZ EA_OUT 0 sky130_fd_pr__res_xhigh_po W=0.42 L=52 mult=1 m=1",
        ):
            self.assertEqual(deck.splitlines().count(line), 1, line)
        self.assertEqual(req["analysis"], {"kind": "ac", "args": "dec 30 1e-2 1e12"})
        self.assertEqual(req["measurements"], twin["measurements"])
        self.assertEqual(req["corners"], twin["corners"])
        self.assertEqual(req["corners"], {"process": ["tt"], "temperature_c": [27.0]})
        self.assertEqual(req["options"]["complex_vectors"], ["v(xldo.fb)", "v(xldo.lg_den)"])
        self.assertTrue(req["options"]["keep_artifacts"])
        self.assertEqual(req["batch"], {"capacity_wait_s": 600})

    def test_capacity_wait_below_the_host_minimum_is_refused(self):
        with mock.patch("sys.argv", ["crossing_campaign.py", "--capacity-wait", "599"]):
            with self.assertRaises(SystemExit) as caught:
                campaign.main()
        self.assertIn("at least 600 s", str(caught.exception))

    def test_committed_record_is_never_resubmitted(self):
        tracked = mock.Mock(returncode=0)
        with (
            mock.patch("sys.argv", ["crossing_campaign.py"]),
            mock.patch.object(campaign, "git", return_value=tracked) as git,
            mock.patch.object(campaign.fc, "preamble") as preamble,
            mock.patch.object(campaign.fc, "submit_all") as submit_all,
            self.assertRaises(SystemExit) as caught,
        ):
            campaign.main()
        self.assertIn("append-only", str(caught.exception))
        self.assertEqual(git.call_args.args[:2], ("ls-files", "--error-unmatch"))
        preamble.assert_not_called()
        submit_all.assert_not_called()


class CommittedRecord(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta = json.loads((RECORD / "campaign.json").read_text())
        cls.res = json.loads((RECORD / "results.json").read_text())

    def test_replay_regenerates_the_record_byte_for_byte(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "record"
            shutil.copytree(RECORD, copy, ignore=shutil.ignore_patterns("*.raw", "__pycache__"))
            # Inside the repository's ignored scratch the copy would still be untracked;
            # a temporary directory is outside the work tree altogether.
            self.assertFalse(report.tracked(copy))
            self.assertEqual(render(copy), 0)
            for name in ("results.json", "tables.md"):
                self.assertEqual((copy / name).read_bytes(), (RECORD / name).read_bytes(), name)

    def test_every_leg_went_through_the_batch_fleet_with_a_capacity_wait(self):
        keys = [leg["key"] for leg in self.meta["legs"]] + [self.meta["op_key"]]
        self.assertEqual(len(keys), 18)
        jobs = set()
        for key in keys:
            req = json.loads((RECORD / "requests" / f"{key}.json").read_text())
            self.assertGreaterEqual(req["batch"]["capacity_wait_s"], 600, key)
            resp = json.loads((RECORD / "responses" / key / "report.json").read_text())
            env = resp["environment"]
            self.assertEqual(env["backend"]["resolved"], "batch", key)
            self.assertEqual(env["engine_host"], "worker", key)
            self.assertGreaterEqual(env["remote"]["capacity_wait"]["requested_s"], 600, key)
            self.assertRegex(env["remote"]["job_id"], r"^klt-sim-[0-9a-f]+$", key)
            jobs.add(env["remote"]["job_id"])
        self.assertEqual(len(jobs), len(keys))
        self.assertEqual(self.meta["errors"], {})

    def test_every_leg_has_a_committed_response_and_a_360_status(self):
        self.assertEqual(len(self.res["legs"]), 17)
        for row in self.res["legs"]:
            self.assertNotIn("error", row, row["key"])
            self.assertTrue((RECORD / row["sidecar"]).is_file(), row["key"])
            self.assertIn(row["response"]["status"], STATUSES, row["key"])
            # A GM number appears only where a crossing exists.
            crossing = row["response"]["n_negative_axis_crossings"] > 0
            self.assertEqual(row["response"]["gm_db"] is not None, crossing, row["key"])
            self.assertEqual(row["response"]["gm_supported"], crossing, row["key"])

    def test_subject_legs_are_graded_or_unresolved_and_never_passed_without_a_number(self):
        self.assertEqual(
            [s["load"] for s in self.res["subject"]], ["10uA", "30uA", "100uA", "300uA", "1mA"]
        )
        for s in self.res["subject"]:
            self.assertEqual((s["cap"], s["esr"]), ("4.7u", "500m"))
            self.assertIn(s["outcome"], ("graded", "unresolved"))
            if s["outcome"] == "unresolved":
                self.assertIsNone(s["gm_db"])
                self.assertIsNone(s["meets_gm_min"])
                self.assertTrue(s["reason"])
            else:
                self.assertIsInstance(s["gm_db"], float)

    def test_paired_screen_gate_reads_the_same_legs_as_invalid(self):
        """`rcz-shelf-691.py` is not edited: its row check still refuses every unresolved leg."""
        outcomes = {s["load"]: s["outcome"] for s in self.res["subject"]}
        for leg in self.meta["legs"]:
            if leg["sweep"] != "prod":
                continue
            resp = json.loads((RECORD / "responses" / leg["key"] / "report.json").read_text())
            row = screen.margins(resp, "tt", 27.0)
            if leg["role"] == "subject":
                unresolved = outcomes[leg["load"]] == "unresolved"
                self.assertEqual(bool(row["reason"]), unresolved, leg["key"])
            else:
                self.assertIsNone(row["reason"], leg["key"])
                self.assertIsNotNone(row["gm"], leg["key"])

    def test_controls_have_a_finite_gain_margin_that_klt_and_the_response_agree_on(self):
        self.assertEqual(len(self.res["controls"]), 7)
        for c in self.res["controls"]:
            self.assertIn(c["response_status"], ("finite", "multiple_crossings"), c["key"])
            self.assertLess(abs(c["klt_minus_legacy_gm_db"]), 1e-6, c["key"])
            if not c["notch_like"]:
                self.assertLess(abs(c["klt_minus_response_gm_db"]), 0.5, c["key"])

    def test_thresholds_are_the_ratified_ones(self):
        self.assertEqual(
            self.meta["thresholds"],
            {"pm_min_deg": campaign.fc.PM_MIN, "gm_min_db": campaign.fc.GM_MIN},
        )


if __name__ == "__main__":
    unittest.main()
