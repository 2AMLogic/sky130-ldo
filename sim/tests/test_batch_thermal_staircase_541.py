"""Issue #541: dependent cold-start / EN re-enable / amplitude rounds of the thermal
batch adapter. Headless, offline: point selection, request shape, record fields.
Not evidence of remote execution."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))
sys.path.insert(0, str(SIM_DIR / "thermal"))
import batch_thermal_staircase as bts  # noqa: E402
import run_hysteresis as rh  # noqa: E402

RESET, TRIP = [159.0, 159.3125], [172.0, 172.3125]


def cmp_report(temps, values):
    """Minimal klt corner report: one passing corner per temperature, cards from `values`."""
    return {"environment": {"remote": {"job_id": "j1"}}, "corners": [
        {"temperature_c": T, "status": "pass", "artifacts": {"log": "x.log"},
         "measurements": [{"name": f"tran1.{n}", "value": v} for n, v in values.items()]} for T in temps]}


class TestDependentPoints(unittest.TestCase):
    def test_cold_and_en_temps_are_the_literal_schedule(self):
        # literal expectation (issue #715): this test previously recomputed the
        # offsets as a fourth copy, so a driver edit escaped it unnoticed
        pts = bts.dependent_points(RESET, TRIP)
        self.assertEqual([T for lab, T in pts if lab == "cold"], [151, 158, 161, 166, 170, 173, 180])
        self.assertEqual([T for lab, T in pts if lab == "en"], [151, 158, 161, 166, 170, 173, 180])
        amp = {(lab, T) for lab, T in pts if lab not in ("cold", "en")}
        self.assertEqual(amp, {("hot_ix+0.25uA", 159.3125), ("hot_ix+0.25uA", 159.0),
                               ("hot_ix+1uA", 159.3125), ("hot_ix+1uA", 159.0),
                               ("cold_exc_ix-0.25uA", 172.0), ("cold_exc_ix-0.25uA", 172.3125),
                               ("cold_exc_ix-1uA", 172.0), ("cold_exc_ix-1uA", 172.3125)})

    def test_pure_function_of_brackets(self):
        self.assertEqual(bts.dependent_points(RESET, TRIP), bts.dependent_points(list(RESET), list(TRIP)))

    def test_labels_are_unique_per_temperature(self):
        pts = bts.dependent_points(RESET, TRIP)
        self.assertEqual(len(pts), len(set(pts)))


class TestScenarioParams(unittest.TestCase):
    def test_en_uses_the_dip_and_hot_disturbance(self):
        p = bts.scenario_params("en")
        self.assertEqual((p["ix_amp"], p["en_dip"]), (bts.IX_HOT, "0"))
        self.assertIn(f"ts_cmp_{bts.T_EN_LOW}", p["cards"])
        self.assertIn(f"ts_cmp_{bts.T_REEN}", p["cards"])

    def test_cold_has_no_disturbance(self):
        self.assertEqual(bts.scenario_params("cold")["ix_amp"], 0.0)

    def test_amplitude_label_roundtrip(self):
        for base, amp in (("hot", 0.25e-6), ("hot", 1.0e-6), ("cold_exc", -0.25e-6), ("cold_exc", -1.0e-6)):
            p = bts.scenario_params(bts.amp_label(base, amp))
            self.assertEqual(p["base"], base)
            self.assertAlmostEqual(p["ix_amp"], amp, places=12)

    def test_staircase_cards_unchanged_and_unknown_label_rejected(self):
        self.assertEqual(list(bts.scenario_params("hot")["cards"]), ["ts_cmp_19", "ts_cmp_39", "ts_cmp_90"])
        with self.assertRaises(ValueError):
            bts.scenario_params("bogus")

    def test_request_netlist_and_cards_for_en(self):
        p = bts.scenario_params("en")
        nl = bts.request_netlist(["R1 a b 1"], 3.3, p["ix_amp"], p["en_dip"])
        self.assertIn(".param en_dip=0", nl)
        req = bts.build_request("/x.spice", "tt", [150], {"pdk": "sky130A", "lib": "l"}, [], 900, 600, p["cards"])
        names = [m["spice"] for m in req["analysis_steps"][0]["measurements"]]
        self.assertIn(".meas tran ts_cmp_165 find v(xldo.ts_cmp) at=165u", names)
        self.assertIn(".meas tran ts_cmp_108 find v(xldo.ts_cmp) at=108u", names)

    def test_extract_requires_the_extended_cards(self):
        three = [{"name": f"tran1.{n}", "value": 1.0} for n in bts.CARDS]
        self.assertTrue(bts.extract_values(three, bts.CARDS_EXT)[1])  # EN cards missing -> point fails
        self.assertEqual(bts.extract_values(three)[1], [])


class TestIngest(unittest.TestCase):
    def ingest(self, label, values, temps=(160,)):
        d = self.enterContext(tempfile.TemporaryDirectory())
        rep = cmp_report(temps, values)
        from unittest import mock
        with mock.patch.object(rh.batch_dropout, "remote_completion_problem", return_value=None), \
             mock.patch.object(rh, "assert_klt_read_the_pinned_pdk"), \
             mock.patch.object(rh.batch_dropout, "corner_diagnostic_problems", return_value=[]), \
             mock.patch.object(rh, "detect_solver_diagnostic", return_value=None), \
             mock.patch.object(Path, "read_text", return_value=""):
            n, fails = rh.ingest_report(Path(d), Path(d), rep, "tt", 3.3, label, list(temps), None, None, "r")
        return Path(d), n, fails

    def test_en_point_records_states(self):
        vals = {"ts_cmp_19": 3.3, "ts_cmp_39": 3.3, "ts_cmp_90": 0.1, "ts_cmp_108": 3.0, "ts_cmp_165": 3.3}
        out, n, fails = self.ingest("en", vals)
        self.assertEqual((n, fails), (1, []))
        rec = json.loads(rh.point_path(out, "tt", 3.3, "en", 160).read_text())
        self.assertTrue(rec["hold_tripped"])
        self.assertFalse(rec["after_en_reenable_tripped"])
        self.assertEqual(rec["ts_cmp_while_en_low_v"], 3.0)
        self.assertNotIn("held", rec)
        self.assertEqual(rec["en_dip"], "0")

    def test_missing_en_card_fails_the_point(self):
        vals = {"ts_cmp_19": 3.3, "ts_cmp_39": 3.3, "ts_cmp_90": 0.1}
        out, n, fails = self.ingest("en", vals)
        self.assertEqual(n, 0)
        self.assertIn("missing", fails[0])
        self.assertFalse(rh.point_path(out, "tt", 3.3, "en", 160).exists())

    def test_amplitude_point_has_held_and_unique_key(self):
        vals = {"ts_cmp_19": 3.3, "ts_cmp_39": 0.1, "ts_cmp_90": 0.1}
        out, n, _ = self.ingest("hot_ix+0.25uA", vals)
        self.assertEqual(n, 1)
        rec = json.loads(rh.point_path(out, "tt", 3.3, "hot_ix+0.25uA", 160).read_text())
        self.assertTrue(rec["held"])
        self.assertFalse(rh.point_path(out, "tt", 3.3, "hot", 160).exists())
        self.assertIn(("tt", 3.3, "hot_ix+0.25uA", 160), rh.load_points(out))


class TestWorkerPdkStampRetention(unittest.TestCase):
    """Issue #795: the per-point `remote` projection keeps the executed worker
    PDK stamp (issue #791's evidence) instead of dropping it at ingest."""

    vals = {"ts_cmp_19": 3.3, "ts_cmp_39": 3.3, "ts_cmp_90": 0.1}

    def setUp(self):
        self.env = json.loads((SIM_DIR / "tests/fixtures/issue-791-paired-pdk.json").read_text())["environment"]

    def ingest(self, env):
        """Ingest one passing 160 C hot point reported under `env`; return (record, guard mock)."""
        from unittest import mock
        d = self.enterContext(tempfile.TemporaryDirectory())
        rep = cmp_report((160,), self.vals)
        rep["environment"] = env
        with mock.patch.object(rh.batch_dropout, "remote_completion_problem", return_value=None), \
             mock.patch.object(rh, "assert_klt_read_the_pinned_pdk") as guard, \
             mock.patch.object(rh.batch_dropout, "corner_diagnostic_problems", return_value=[]), \
             mock.patch.object(rh, "detect_solver_diagnostic", return_value=None), \
             mock.patch.object(Path, "read_text", return_value=""):
            n, fails = rh.ingest_report(Path(d), Path(d), rep, "tt", 3.3, "hot", [160], None, None, "r")
        self.assertEqual((n, fails), (1, []))
        rec = json.loads(rh.point_path(Path(d), "tt", 3.3, "hot", 160).read_text())
        return rec, guard

    def test_fixture_stamp_fields_are_retained_verbatim(self):
        rec, guard = self.ingest(self.env)
        worker = rec["remote"]["worker_environment"]
        self.assertEqual(worker["pdk"]["stamp_text"], "open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7")
        self.assertEqual(worker["pdk"]["stamp_scope"], "executed")
        self.assertEqual(worker["pdk_stamp_comparison"]["status"], "mismatch")
        guard.assert_called_once()
        self.assertEqual(guard.call_args.kwargs.get("backend"), "batch")

    def test_missing_worker_environment_yields_none_fields(self):
        rec, _ = self.ingest({"engine_host": "worker", "remote": {"job_id": "j1"}})
        self.assertEqual(rec["remote"]["worker_environment"],
                         {"pdk": {"stamp_scope": None, "stamp_text": None},
                          "pdk_stamp_comparison": {"status": None}})

    def test_raw_stamp_text_and_missing_comparison_are_saved_as_received(self):
        text = "open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7  \n"
        rec, _ = self.ingest({"remote": {"job_id": "j1", "worker_environment": {
            "pdk": {"stamp_scope": "executed", "stamp_text": text}}}})
        self.assertEqual(rec["remote"]["worker_environment"],
                         {"pdk": {"stamp_scope": "executed", "stamp_text": text},
                          "pdk_stamp_comparison": {"status": None}})

    def test_guard_refusal_raises_before_any_record_is_minted(self):
        from unittest import mock
        d = self.enterContext(tempfile.TemporaryDirectory())
        rep = cmp_report((160,), self.vals)
        rep["environment"] = self.env
        with mock.patch.object(rh.batch_dropout, "remote_completion_problem", return_value=None), \
             mock.patch.object(rh, "assert_klt_read_the_pinned_pdk",
                               side_effect=RuntimeError("worker PDK stamp mismatch")):
            with self.assertRaises(RuntimeError):
                rh.ingest_report(Path(d), Path(d), rep, "tt", 3.3, "hot", [160], None, None, "r")
        self.assertFalse(rh.point_path(Path(d), "tt", 3.3, "hot", 160).exists())


class TestCornerBrackets(unittest.TestCase):
    def test_none_until_both_staircases_done(self):
        self.assertIsNone(rh.corner_brackets({}, "tt", 3.3, 0.3125))

    def test_amplitude_points_do_not_leak_into_staircase(self):
        pts = {("tt", 3.3, "hot_ix+1uA", T): {"held": True} for T in bts.GRID}
        self.assertIsNone(rh.corner_brackets(pts, "tt", 3.3, 0.3125))

    def test_ff_uses_lowered_grid_top(self):
        # ff stops at 180 C (issue #231): a staircase that settles on the lowered grid
        # must count as bracketed, not wait for the unreachable 190 C point.
        pts = {}
        for T in bts.grid_for("ff"):
            pts[("ff", 3.3, "hot", T)] = {"held": T >= 160}
            pts[("ff", 3.3, "cold_exc", T)] = {"held": T <= 170}
        self.assertNotIn(190, bts.grid_for("ff"))
        self.assertEqual(rh.corner_brackets(pts, "ff", 3.3, 10.0), [[150, 160], [170, 180]])
        # a non-ff process still needs the full 190 C grid
        self.assertIsNone(rh.corner_brackets(
            {("tt", 3.3, sc, T): v for (_, _, sc, T), v in pts.items()}, "tt", 3.3, 10.0))


def _vout_point(proc, vsup, load_label, scen, temp, *,
                en_min=None, ts_cmp_pre, vout_pre, ts_cmp_post, vout_post,
                ts_cmp_obs_min, ts_cmp_obs_max, vout_obs_min, vout_obs_max,
                vout_end, ts_cmp_end, held, solver_diagnostic=None):
    """Build a synthetic VOUT-graded staircase point record for offline unit tests."""
    rload_ohm = 1800.0 if load_label == "1.8k" else 36.0
    return {
        "process": proc, "supply_v": vsup, "load_label": load_label, "rload_ohm": rload_ohm,
        "grading_mode": "vout", "scenario": scen, "temp_c": temp,
        "en_min_v": vsup if en_min is None else en_min,
        "ts_cmp_v": {"pre": ts_cmp_pre, "post": ts_cmp_post,
                     "obs_min": ts_cmp_obs_min, "obs_max": ts_cmp_obs_max, "end": ts_cmp_end},
        "vout_v": {"pre": vout_pre, "post": vout_post,
                   "obs_min": vout_obs_min, "obs_max": vout_obs_max, "end": vout_end},
        "i_load_ma": {"pre": round(vout_pre / rload_ohm * 1e3, 4),
                      "end": round(vout_end / rload_ohm * 1e3, 4)},
        "held": held, "solver_diagnostic": solver_diagnostic,
    }


def _complete_vout_corner(proc, vsup, load_label, *, reset_flip=159.2, trip_flip=172.3,
                          override_point=None):
    """Build a complete monotone VOUT-graded corner across grid + bisection to tol=10.0."""
    pts = {}
    grid = bts.grid_for(proc)
    for T in grid:
        hot_held = T >= reset_flip
        if hot_held:
            hp = _vout_point(proc, vsup, load_label, "hot", T,
                             ts_cmp_pre=0.003, vout_pre=0.02, ts_cmp_post=0.004, vout_post=0.02,
                             ts_cmp_obs_min=0.003, ts_cmp_obs_max=0.004,
                             vout_obs_min=0.004, vout_obs_max=0.01, vout_end=0.004, ts_cmp_end=0.004,
                             held=True)
        else:
            hp = _vout_point(proc, vsup, load_label, "hot", T,
                             ts_cmp_pre=0.003, vout_pre=0.02, ts_cmp_post=vsup - 0.05, vout_post=0.35,
                             ts_cmp_obs_min=vsup - 0.06, ts_cmp_obs_max=vsup - 0.05,
                             vout_obs_min=1.798, vout_obs_max=1.801, vout_end=1.800, ts_cmp_end=vsup - 0.05,
                             held=False)
        pts[(proc, vsup, load_label, "hot", T)] = hp

        cold_held = T <= trip_flip
        if cold_held:
            cp = _vout_point(proc, vsup, load_label, "cold_exc", T,
                             ts_cmp_pre=vsup - 0.05, vout_pre=1.800, ts_cmp_post=vsup - 0.1, vout_post=1.800,
                             ts_cmp_obs_min=vsup - 0.1, ts_cmp_obs_max=vsup - 0.05,
                             vout_obs_min=1.798, vout_obs_max=1.801, vout_end=1.800, ts_cmp_end=vsup - 0.08,
                             held=True)
        else:
            cp = _vout_point(proc, vsup, load_label, "cold_exc", T,
                             ts_cmp_pre=vsup - 0.05, vout_pre=1.800, ts_cmp_post=0.003, vout_post=1.20,
                             ts_cmp_obs_min=0.003, ts_cmp_obs_max=0.004,
                             vout_obs_min=0.005, vout_obs_max=0.015, vout_end=0.006, ts_cmp_end=0.003,
                             held=False)
        pts[(proc, vsup, load_label, "cold_exc", T)] = cp
    if override_point:
        for k, v in override_point.items():
            pts[k] = v
    return pts


class TestVoutGrading908(unittest.TestCase):
    """Issue #908: load-aware VOUT turn-off and recovery grading, negative failure cases,
    and resume isolation between loads and legacy comparator-only points."""

    def test_vout_request_overrides_rload_and_timing_preserving_prefix(self):
        timing = bts.vout_timing("36", "cold_exc")
        nl = bts.request_netlist(["RLOAD VOUT 0 'rload' m=1"], 3.3, -0.5e-6,
                                 rload="36", ix_timing=timing)
        self.assertEqual(nl[:3], [".param vsup=3.3", ".param ix_amp=-5e-07", ".param en_dip=vsup"])
        self.assertTrue(any(".param rload=36" in ln for ln in nl[nl.index("RLOAD VOUT 0 'rload' m=1") + 1:]))
        self.assertTrue(any("ix_t2=2000u" in ln for ln in nl))
        st = bts.vout_step(timing)
        self.assertEqual(st["analysis"]["args"], "2u 5000u uic")
        meas_names = {m["name"] for m in st["measurements"]}
        self.assertEqual(meas_names, set(bts.VOUT_CARD_NAMES))

    def test_passing_corner_grades_both_turn_off_and_recovery(self):
        pts = _complete_vout_corner("tt", 3.3, "36")
        g = bts.grade_corner_load(pts, "tt", 3.3, "36", 10.0)
        self.assertEqual(g["t_reset_falling_c"]["bracket"], [150, 160])
        self.assertEqual(g["t_trip_rising_c"]["bracket"], [170, 180])
        self.assertTrue(g["turn_off"]["passed"])
        self.assertEqual(g["turn_off"]["verdict"], "PASS")
        self.assertTrue(g["recovery"]["passed"])
        self.assertEqual(g["recovery"]["verdict"], "PASS")

    def test_ts_cmp_resets_but_vout_stays_low_fails_recovery(self):
        # Required by #908 Test Plan: TS_CMP resets on cooling, but VOUT stays low -> FAIL
        bad = _vout_point("tt", 3.3, "36", "hot", 150,
                          ts_cmp_pre=0.003, vout_pre=0.01, ts_cmp_post=3.25, vout_post=0.05,
                          ts_cmp_obs_min=3.24, ts_cmp_obs_max=3.25,
                          vout_obs_min=0.04, vout_obs_max=0.08, vout_end=0.05, ts_cmp_end=3.25,
                          held=False)
        pts = _complete_vout_corner("tt", 3.3, "36", override_point={("tt", 3.3, "36", "hot", 150): bad})
        g = bts.grade_corner_load(pts, "tt", 3.3, "36", 10.0)
        self.assertFalse(g["recovery"]["passed"])
        self.assertEqual(g["recovery"]["verdict"], "FAIL")
        self.assertTrue(any("1.764" in r or "window" in r for r in g["recovery"]["reasons"]))
        # turn_off is graded separately and still passes
        self.assertTrue(g["turn_off"]["passed"])

    def test_vout_briefly_crosses_window_but_fails_sustained_observation_fails_recovery(self):
        # Required by #908 Test Plan: VOUT peaks inside 1.764-1.836 V (vout_obs_max=1.80,
        # vout_end=1.79) but dips below 1.764 V during observation window -> FAIL
        brief = _vout_point("tt", 3.3, "36", "hot", 150,
                            ts_cmp_pre=0.003, vout_pre=0.01, ts_cmp_post=3.25, vout_post=0.50,
                            ts_cmp_obs_min=3.24, ts_cmp_obs_max=3.25,
                            vout_obs_min=1.62, vout_obs_max=1.80, vout_end=1.79, ts_cmp_end=3.25,
                            held=False)
        pts = _complete_vout_corner("tt", 3.3, "36", override_point={("tt", 3.3, "36", "hot", 150): brief})
        g = bts.grade_corner_load(pts, "tt", 3.3, "36", 10.0)
        self.assertFalse(g["recovery"]["passed"])
        self.assertEqual(g["recovery"]["verdict"], "FAIL")
        # Overshoot above 1.836 V during observation window also fails
        over = _vout_point("tt", 3.3, "36", "hot", 150,
                           ts_cmp_pre=0.003, vout_pre=0.01, ts_cmp_post=3.25, vout_post=0.50,
                           ts_cmp_obs_min=3.24, ts_cmp_obs_max=3.25,
                           vout_obs_min=1.79, vout_obs_max=1.89, vout_end=1.80, ts_cmp_end=3.25,
                           held=False)
        pts2 = _complete_vout_corner("tt", 3.3, "36", override_point={("tt", 3.3, "36", "hot", 150): over})
        g2 = bts.grade_corner_load(pts2, "tt", 3.3, "36", 10.0)
        self.assertFalse(g2["recovery"]["passed"])
        self.assertEqual(g2["recovery"]["verdict"], "FAIL")

    def test_legacy_comparator_only_point_cannot_satisfy_vout_load(self):
        # Required by #908 Test Plan: a requested load with only legacy comparator points
        # must fail grading or be reported incomplete
        legacy_pts = {}
        for T in bts.GRID:
            legacy_pts[("tt", 3.3, "hot", T)] = {
                "process": "tt", "supply_v": 3.3, "scenario": "hot", "temp_c": T,
                "ts_cmp_v": {"ts_cmp_19": 3.3, "ts_cmp_39": 0.1, "ts_cmp_90": 0.1 if T >= 160 else 3.2},
                "held": T >= 160, "solver_diagnostic": None,
            }
            legacy_pts[("tt", 3.3, "cold_exc", T)] = {
                "process": "tt", "supply_v": 3.3, "scenario": "cold_exc", "temp_c": T,
                "ts_cmp_v": {"ts_cmp_19": 3.3, "ts_cmp_39": 3.2, "ts_cmp_90": 3.2 if T <= 170 else 0.1},
                "held": T <= 170, "solver_diagnostic": None,
            }
        g = bts.grade_corner_load(legacy_pts, "tt", 3.3, "1.8k", 10.0)
        self.assertFalse(g["turn_off"]["passed"])
        self.assertFalse(g["recovery"]["passed"])
        self.assertEqual(g["turn_off"]["verdict"], "INCOMPLETE")
        self.assertEqual(g["recovery"]["verdict"], "INCOMPLETE")
        # Direct point grading also rejects a legacy comparator-only point
        self.assertFalse(bts.grade_turn_off_point(legacy_pts[("tt", 3.3, "cold_exc", 180)])["passed"])
        self.assertFalse(bts.grade_recovery_point(legacy_pts[("tt", 3.3, "hot", 150)])["passed"])

    def test_empty_initial_cap_or_en_dip_or_diagnostic_cannot_pass(self):
        # Initially empty capacitor on heating branch cannot mimic turn-off success
        empty_cap = _vout_point("tt", 3.3, "1.8k", "cold_exc", 180,
                                ts_cmp_pre=3.25, vout_pre=0.05, ts_cmp_post=0.003, vout_post=0.04,
                                ts_cmp_obs_min=0.003, ts_cmp_obs_max=0.004,
                                vout_obs_min=0.004, vout_obs_max=0.006, vout_end=0.004, ts_cmp_end=0.003,
                                held=False)
        self.assertFalse(bts.grade_turn_off_point(empty_cap)["passed"])
        # EN dip on cooling branch cannot mimic automatic recovery
        en_dip = _vout_point("tt", 3.3, "36", "hot", 150, en_min=0.0,
                             ts_cmp_pre=0.003, vout_pre=0.01, ts_cmp_post=3.25, vout_post=0.35,
                             ts_cmp_obs_min=3.24, ts_cmp_obs_max=3.25,
                             vout_obs_min=1.798, vout_obs_max=1.801, vout_end=1.800, ts_cmp_end=3.25,
                             held=False)
        self.assertFalse(bts.grade_recovery_point(en_dip)["passed"])
        # Diagnostic-invalid run cannot earn a passing grade
        diag_bad = _vout_point("tt", 3.3, "36", "hot", 150, solver_diagnostic="gmin stepping failed",
                               ts_cmp_pre=0.003, vout_pre=0.01, ts_cmp_post=3.25, vout_post=0.35,
                               ts_cmp_obs_min=3.24, ts_cmp_obs_max=3.25,
                               vout_obs_min=1.798, vout_obs_max=1.801, vout_end=1.800, ts_cmp_end=3.25,
                               held=False)
        self.assertFalse(bts.grade_recovery_point(diag_bad)["passed"])

    def test_power_up_trip_above_edge_is_held_shutdown_not_a_turn_off_failure(self):
        # Far above T_trip the fixed -0.5 uA preparation can no longer hold the DUT untripped:
        # the comparator is already tripped at `pre` and VOUT is off across the observation
        # window.  That is shutdown asserted from power-up (a HOLD), not a failed
        # regulated-to-off transition; the transition is graded at the bracket edge.
        pwr = _vout_point("tt", 3.3, "1.8k", "cold_exc", 190,
                          ts_cmp_pre=0.004, vout_pre=0.22, ts_cmp_post=0.0037, vout_post=0.21,
                          ts_cmp_obs_min=0.0036, ts_cmp_obs_max=0.0037,
                          vout_obs_min=0.0012, vout_obs_max=0.002, vout_end=0.0012, ts_cmp_end=0.0037,
                          held=False)
        self.assertEqual(bts.grade_turn_off_point(pwr)["class"], "shutdown_from_power_up")
        self.assertFalse(bts.grade_turn_off_point(pwr)["passed"])  # ...but it is not a transition either
        pts = _complete_vout_corner("tt", 3.3, "1.8k", override_point={("tt", 3.3, "1.8k", "cold_exc", 190): pwr})
        g = bts.grade_corner_load(pts, "tt", 3.3, "1.8k", 10.0)
        self.assertEqual(g["turn_off"]["verdict"], "PASS")
        self.assertEqual(g["turn_off"]["class"], "transition")
        self.assertEqual(g["turn_off"]["shutdown_from_power_up_temps_c"], [190])
        self.assertEqual(g["turn_off"]["transition_temps_c"], [180])

    def test_tripped_comparator_with_output_back_in_regulation_fails_turn_off(self):
        # Comparator tripped at pre, yet VOUT rises back toward regulation in the window:
        # the output did not stay off -> FAIL even though the edge point passes
        bad = _vout_point("tt", 3.3, "1.8k", "cold_exc", 190,
                          ts_cmp_pre=0.004, vout_pre=0.22, ts_cmp_post=0.0037, vout_post=0.5,
                          ts_cmp_obs_min=0.0036, ts_cmp_obs_max=0.0037,
                          vout_obs_min=1.70, vout_obs_max=1.80, vout_end=1.80, ts_cmp_end=0.0037,
                          held=False)
        self.assertEqual(bts.grade_turn_off_point(bad)["class"], "invalid")
        pts = _complete_vout_corner("tt", 3.3, "1.8k", override_point={("tt", 3.3, "1.8k", "cold_exc", 190): bad})
        g = bts.grade_corner_load(pts, "tt", 3.3, "1.8k", 10.0)
        self.assertEqual(g["turn_off"]["verdict"], "FAIL")
        self.assertTrue(any(r.startswith("190C:") for r in g["turn_off"]["reasons"]))

    def test_edge_point_power_up_trip_does_not_demonstrate_turn_off_transition(self):
        # The bracket edge itself never regulated: no regulated-to-off transition is shown -> FAIL
        pwr = _vout_point("tt", 3.3, "1.8k", "cold_exc", 180,
                          ts_cmp_pre=0.004, vout_pre=0.0, ts_cmp_post=0.0037, vout_post=0.0,
                          ts_cmp_obs_min=0.0036, ts_cmp_obs_max=0.0037,
                          vout_obs_min=0.0, vout_obs_max=0.0, vout_end=0.0, ts_cmp_end=0.0037,
                          held=False)
        pts = _complete_vout_corner("tt", 3.3, "1.8k", override_point={("tt", 3.3, "1.8k", "cold_exc", 180): pwr})
        g = bts.grade_corner_load(pts, "tt", 3.3, "1.8k", 10.0)
        self.assertEqual(g["turn_off"]["verdict"], "FAIL")
        self.assertEqual(g["turn_off"]["class"], "shutdown_from_power_up")
        self.assertTrue(any("transition not demonstrated" in r for r in g["turn_off"]["reasons"]))

    def test_ff_unresolved_at_ceiling_separates_turn_off_from_recovery(self):
        # ff/2.97V at 36 ohm: cold_exc never flips by 180 C -> turn_off UNRESOLVED, recovery PASS
        pts = _complete_vout_corner("ff", 2.97, "36", reset_flip=166.7, trip_flip=185.0)
        g = bts.grade_corner_load(pts, "ff", 2.97, "36", 10.0)
        self.assertFalse(g["turn_off"]["passed"])
        self.assertEqual(g["turn_off"]["verdict"], "UNRESOLVED")
        self.assertTrue(g["recovery"]["passed"])
        self.assertEqual(g["recovery"]["verdict"], "PASS")

    def test_resume_isolates_loads_and_legacy_points_on_disk(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "points").mkdir()
            p_legacy = rh.point_path(out, "tt", 3.3, "hot", 150)
            p_1k8 = rh.point_path(out, "tt", 3.3, "hot", 150, load_label="1.8k", grading_mode="vout")
            p_36 = rh.point_path(out, "tt", 3.3, "hot", 150, load_label="36", grading_mode="vout")
            self.assertEqual(len({p_legacy, p_1k8, p_36}), 3)
            rh.write_new_text(p_legacy, json.dumps({
                "process": "tt", "supply_v": 3.3, "scenario": "hot", "temp_c": 150, "held": False,
            }))
            rh.write_new_text(p_1k8, json.dumps(_vout_point(
                "tt", 3.3, "1.8k", "hot", 150,
                ts_cmp_pre=0.003, vout_pre=0.02, ts_cmp_post=3.25, vout_post=0.35,
                ts_cmp_obs_min=3.24, ts_cmp_obs_max=3.25,
                vout_obs_min=1.800, vout_obs_max=1.801, vout_end=1.801, ts_cmp_end=3.25, held=False,
            )))
            vout_pts = rh.load_vout_points(out)
            self.assertIn(("tt", 3.3, "1.8k", "hot", 150), vout_pts)
            self.assertNotIn(("tt", 3.3, "36", "hot", 150), vout_pts)
            self.assertEqual(len(vout_pts), 1)
            # Legacy loader still sees only the legacy comparator point
            legacy_pts = rh.load_points(out)
            self.assertEqual(list(legacy_pts), [("tt", 3.3, "hot", 150)])

    def test_vout_ingest_records_vout_fields_and_worker_pdk_summary(self):
        from unittest import mock
        env = json.loads((SIM_DIR / "tests/fixtures/issue-791-paired-pdk.json").read_text())["environment"]
        vals = {
            "en_min": 3.3, "ts_cmp_pre": 0.003, "vout_pre": 0.005,
            "ts_cmp_post": 3.24, "vout_post": 0.30,
            "ts_cmp_obs_min": 3.24, "ts_cmp_obs_max": 3.25,
            "vout_obs_min": 1.798, "vout_obs_max": 1.799,
            "vout_end": 1.798, "ts_cmp_end": 3.24,
        }
        rep = {
            "environment": dict(env, remote=dict(env["remote"], client_klt_version="0.9.0", runner_klt_version="0.9.0", runner_compatibility="match")),
            "corners": [
                {"process": p, "temperature_c": 150.0, "status": "pass", "artifacts": {"log": "x.log"},
                 "measurements": [{"name": f"tran1.{n}", "value": v} for n, v in vals.items()]}
                for p in ("tt", "ss")
            ],
        }
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            with mock.patch.object(rh.batch_dropout, "remote_completion_problem", return_value=None), \
                 mock.patch.object(rh, "assert_klt_read_the_pinned_pdk"), \
                 mock.patch.object(rh.batch_dropout, "corner_diagnostic_problems", return_value=[]), \
                 mock.patch.object(rh, "detect_solver_diagnostic", return_value=None), \
                 mock.patch.object(Path, "read_text", return_value=""):
                n, fails = rh.ingest_report(out, out, rep, ["tt", "ss"], 3.3, "hot", [150.0],
                                            None, None, "r", load_label="36", grading_mode="vout")
            self.assertEqual((n, fails), (2, []))
            vpts = rh.load_vout_points(out)
            self.assertEqual(sorted(vpts), [("ss", 3.3, "36", "hot", 150.0), ("tt", 3.3, "36", "hot", 150.0)])
            g = bts.grade_recovery_point(vpts[("tt", 3.3, "36", "hot", 150.0)])
            self.assertTrue(g["passed"])
            self.assertAlmostEqual(g["recovered_i_load_ma"], 49.9444, places=3)
            wpdk = rh.summarize_worker_pdk(vpts.values(), "f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7")
            self.assertTrue(wpdk["all_executed_and_matched_pin"])
            self.assertEqual(wpdk["n_unavailable"], 0)
            self.assertEqual(wpdk["n_points"], 2)
            # tool versions (#908 AC 3): the klt client/runner pair behind `runner_compatibility == match`
            for p in vpts.values():
                self.assertEqual(p["remote"]["klt"], {"client": "0.9.0", "runner": "0.9.0"})



    def test_above_bound_only_for_lowered_process(self):
        self.assertTrue(rh.above_bound("ff", 188, None))
        self.assertFalse(rh.above_bound("ff", 180, None))
        self.assertFalse(rh.above_bound("tt", 188, None))
        self.assertFalse(rh.above_bound("ff", 188, {}))


    def test_ingest_records_absent_klt_versions_as_none(self):
        from unittest import mock
        env = json.loads((SIM_DIR / "tests/fixtures/issue-791-paired-pdk.json").read_text())["environment"]
        vals = {"en_min": 3.3, "ts_cmp_pre": 0.003, "vout_pre": 0.005, "ts_cmp_post": 3.24, "vout_post": 0.30,
                "ts_cmp_obs_min": 3.24, "ts_cmp_obs_max": 3.25, "vout_obs_min": 1.798, "vout_obs_max": 1.799,
                "vout_end": 1.798, "ts_cmp_end": 3.24}
        rep = {"environment": env, "corners": [
            {"process": "tt", "temperature_c": 150.0, "status": "pass", "artifacts": {"log": "x.log"},
             "measurements": [{"name": f"tran1.{n}", "value": v} for n, v in vals.items()]}]}
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            with mock.patch.object(rh.batch_dropout, "remote_completion_problem", return_value=None), \
                 mock.patch.object(rh, "assert_klt_read_the_pinned_pdk"), \
                 mock.patch.object(rh.batch_dropout, "corner_diagnostic_problems", return_value=[]), \
                 mock.patch.object(rh, "detect_solver_diagnostic", return_value=None), \
                 mock.patch.object(Path, "read_text", return_value=""):
                rh.ingest_report(out, out, rep, ["tt"], 3.3, "hot", [150.0], None, None, "r",
                                 load_label="36", grading_mode="vout")
            p = rh.load_vout_points(out)[("tt", 3.3, "36", "hot", 150.0)]
            self.assertEqual(p["remote"]["klt"], {"client": None, "runner": None})


class TestVoutProvenance908(unittest.TestCase):
    """Issue #908 AC 3/4: reproduction invocation log, klt tool versions and the
    record's declared coverage limits, all computed offline."""

    def test_klt_client_version_strips_program_name(self):
        from unittest import mock
        with mock.patch.object(rh.subprocess, "run",
                               return_value=mock.Mock(stdout="klt 0.9.0\n", returncode=0)):
            self.assertEqual(rh.klt_client_version("/x/klt"), "0.9.0")
        with mock.patch.object(rh.subprocess, "run", side_effect=OSError("no klt")):
            self.assertIsNone(rh.klt_client_version("/x/klt"))

    def test_append_invocation_logs_every_call(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            git = {"sha": "abc1234", "branch": "feature/x", "dirty": False}
            rh.append_invocation(out, ["--backend", "batch", "--grading-mode", "vout"], git, "0.9.0", False)
            rh.append_invocation(out, ["--resume", "rec"], git, "0.9.0", True)
            lines = [json.loads(x) for x in (out / "invocations.jsonl").read_text().splitlines()]
            self.assertEqual([x["argv"] for x in lines],
                             [["--backend", "batch", "--grading-mode", "vout"], ["--resume", "rec"]])
            self.assertEqual([x["resume"] for x in lines], [False, True])
            self.assertEqual([x["klt_client_version"] for x in lines], ["0.9.0", "0.9.0"])
            self.assertEqual(lines[0]["repo"]["sha"], "abc1234")
            self.assertTrue(all("timestamp" in x for x in lines))

    def test_coverage_limits_name_ceiling_extrapolation_and_provenance(self):
        pts = _complete_vout_corner("ff", 2.97, "36", reset_flip=166.7, trip_flip=185.0)
        cases = {"ff_2.97V_36": bts.grade_corner_load(pts, "ff", 2.97, "36", 10.0)}
        cl = rh.coverage_limits(cases, pts, {"ff": 180}, 125, "f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7")
        self.assertEqual(cl["preparation_stimulus_limit"]["n_points"], 0)
        self.assertEqual(cl["preparation_stimulus_limit"]["n_above_off_limit_at_pre"], 0)
        self.assertIsNone(cl["preparation_stimulus_limit"]["max_vout_at_pre_v"])
        self.assertEqual(cl["preparation_stimulus_limit"]["cases"], [])
        self.assertEqual(cl["model_extrapolation"]["characterized_max_c"], 125)
        self.assertEqual(cl["model_extrapolation"]["n_points_total"], len(pts))
        self.assertEqual(cl["model_extrapolation"]["n_points_above_characterized_max"],
                         sum(1 for k in pts if k[4] > 125))
        self.assertEqual(cl["search_ceiling"]["per_process_grid_top_c"], {"ff": 180})
        self.assertEqual(cl["search_ceiling"]["unresolved_at_ceiling"], ["ff_2.97V_36"])
        self.assertEqual(cl["search_ceiling"]["bracket_touching_ceiling"], [])
        self.assertEqual(cl["unresolved_cases"], ["ff_2.97V_36"])
        self.assertEqual(cl["failed_cases"], [])
        # synthetic points carry no `remote` block: provenance is reported unavailable, never assumed
        self.assertEqual(cl["worker_provenance"]["n_unavailable"], len(pts))
        self.assertFalse(cl["worker_provenance"]["all_executed_and_matched_pin"])


    def test_coverage_limits_report_power_up_shutdown_points(self):
        pwr = _vout_point("tt", 3.3, "1.8k", "cold_exc", 190,
                          ts_cmp_pre=0.004, vout_pre=0.22, ts_cmp_post=0.0037, vout_post=0.21,
                          ts_cmp_obs_min=0.0036, ts_cmp_obs_max=0.0037,
                          vout_obs_min=0.0012, vout_obs_max=0.002, vout_end=0.0012, ts_cmp_end=0.0037,
                          held=False)
        pts = _complete_vout_corner("tt", 3.3, "1.8k", override_point={("tt", 3.3, "1.8k", "cold_exc", 190): pwr})
        cases = {"tt_3.30V_1.8k": bts.grade_corner_load(pts, "tt", 3.3, "1.8k", 10.0)}
        cl = rh.coverage_limits(cases, pts, {}, 125, "f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7")
        lim = cl["preparation_stimulus_limit"]
        self.assertEqual(lim["cases"], ["tt_3.30V_1.8k"])
        self.assertEqual(lim["n_points"], 1)
        self.assertEqual(lim["n_above_off_limit_at_pre"], 1)
        self.assertEqual(lim["max_vout_at_pre_v"], 0.22)
        self.assertEqual(lim["ix_amp_a"], {"hot": 0.5e-6, "cold_exc": -0.5e-6})
        self.assertEqual(cl["unresolved_cases"], [])
        self.assertEqual(cl["failed_cases"], [])


    def test_result_doc_name_never_overwrites_an_existing_grade(self):
        import datetime as dt
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            now = dt.datetime(2026, 12, 4, 0, 30, 0)
            self.assertEqual(rh.result_doc_name(out, False, now), ("result-incomplete-003000.json", False))
            self.assertEqual(rh.result_doc_name(out, True, now), ("result.json", False))
            rh.write_new_text(out / "result.json", "{}\n")
            # a re-grade of the same points is a new, superseding document; the first grade stays
            self.assertEqual(rh.result_doc_name(out, True, now), ("result-regraded-003000.json", True))


if __name__ == "__main__":
    unittest.main()
