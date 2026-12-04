"""PDK-free regression tests for the PR #917 review findings (issue #908)."""

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "bin"))
sys.path.insert(0, str(SIM / "tests"))
import batch_thermal_staircase as bts  # noqa: E402
from _sim_script_loader import load_script  # noqa: E402
from test_batch_thermal_staircase_541 import _complete_vout_corner, _vout_point  # noqa: E402

hyst = load_script("run_hysteresis_917", SIM / "thermal" / "run_hysteresis.py")


class TestEndpointValidation(unittest.TestCase):
    def _graded(self, scen, temp, key, which):
        pts = _complete_vout_corner("tt", 3.3, "36")
        k = ("tt", 3.3, "36", scen, temp)
        del pts[k][which][key]
        return bts.grade_corner_load(pts, "tt", 3.3, "36", 10.0)

    def test_missing_measurement_at_either_bracket_endpoint_is_incomplete(self):
        base = bts.grade_corner_load(_complete_vout_corner("tt", 3.3, "36"), "tt", 3.3, "36", 10.0)
        self.assertEqual(base["turn_off"]["verdict"], "PASS")
        lo, hi = base["t_trip_rising_c"]["bracket"]
        rlo, rhi = base["t_reset_falling_c"]["bracket"]
        for scen, T, branch in (("cold_exc", lo, "turn_off"), ("cold_exc", hi, "turn_off"),
                                ("hot", rlo, "recovery"), ("hot", rhi, "recovery")):
            g = self._graded(scen, T, "pre", "vout_v")
            self.assertEqual(g[branch]["verdict"], "INCOMPLETE", (scen, T))
            self.assertFalse(g[branch]["passed"])


class TestOnsetOrder(unittest.TestCase):
    def test_both_moved_is_unresolved_and_predicates_are_precisely_named(self):
        # heating edge: comparator tripped and VOUT already left its regulation window at post
        p = _vout_point("tt", 3.3, "36", "cold_exc", 172.8,
                        ts_cmp_pre=3.25, vout_pre=1.8, ts_cmp_post=0.7, vout_post=0.7,
                        ts_cmp_obs_min=0.003, ts_cmp_obs_max=0.004,
                        vout_obs_min=0.0, vout_obs_max=0.01, vout_end=0.0, ts_cmp_end=0.003, held=False)
        g = bts.grade_turn_off_point(p)
        self.assertNotIn("cmp_before_vout_order", g)
        self.assertTrue(g["vout_above_off_limit_at_post"])
        self.assertTrue(g["vout_left_regulation_window_at_post"])
        self.assertEqual(g["onset_order_at_post"], "unresolved_both_moved_before_post")

    def test_comparator_only_moved(self):
        p = _vout_point("tt", 3.3, "36", "cold_exc", 172.8,
                        ts_cmp_pre=3.25, vout_pre=1.8, ts_cmp_post=0.003, vout_post=1.8,
                        ts_cmp_obs_min=0.003, ts_cmp_obs_max=0.004,
                        vout_obs_min=0.0, vout_obs_max=0.01, vout_end=0.0, ts_cmp_end=0.003, held=False)
        self.assertEqual(bts.grade_turn_off_point(p)["onset_order_at_post"], "comparator_moved_vout_not_at_post")

    def test_cooling_both_moved(self):
        p = _vout_point("tt", 3.3, "36", "hot", 159.0,
                        ts_cmp_pre=0.003, vout_pre=0.0, ts_cmp_post=3.2, vout_post=0.31,
                        ts_cmp_obs_min=3.2, ts_cmp_obs_max=3.25,
                        vout_obs_min=1.8, vout_obs_max=1.8, vout_end=1.8, ts_cmp_end=3.2, held=False)
        g = bts.grade_recovery_point(p)
        self.assertEqual(g["onset_order_at_post"], "unresolved_both_moved_before_post")
        self.assertTrue(g["vout_below_regulation_at_post"])


class TestAlreadyTrippedInitialOutput(unittest.TestCase):
    def test_vout_above_limit_at_pre_is_reported_not_claimed_off(self):
        p = _vout_point("tt", 3.63, "1.8k", "cold_exc", 190,
                        ts_cmp_pre=0.004, vout_pre=0.2367, ts_cmp_post=0.0037, vout_post=0.1,
                        ts_cmp_obs_min=0.0036, ts_cmp_obs_max=0.0037,
                        vout_obs_min=0.001, vout_obs_max=0.002, vout_end=0.001, ts_cmp_end=0.0037, held=False)
        g = bts.grade_turn_off_point(p)
        self.assertEqual(g["class"], "shutdown_from_power_up")
        self.assertFalse(g["vout_pre_off_before_removal"])


class TestPacking(unittest.TestCase):
    def test_each_process_has_its_own_ceiling_key(self):
        top = {"ss": 160.0, "ff": 180.0}
        caps = {p: hyst.proc_cap(p, top) for p in ("ss", "ff", "tt")}
        self.assertEqual(caps, {"ss": 160.0, "ff": 180.0, "tt": None})
        self.assertEqual(len(set(caps.values())), 3)  # never share a request across ceilings


class TestFingerprint(unittest.TestCase):
    def test_measurement_expression_change_changes_cards(self):
        before = json.dumps(hyst._rendered_measurement_cards("vout", ["36"]), sort_keys=True)
        old = bts.PROBE
        try:
            bts.PROBE = "v(vout)"
            after = json.dumps(hyst._rendered_measurement_cards("vout", ["36"]), sort_keys=True)
        finally:
            bts.PROBE = old
        self.assertNotEqual(before, after)


class TestResume(unittest.TestCase):
    def _record(self, tmp, **cfg):
        d = Path(tmp) / "rec"
        (d / "points").mkdir(parents=True)
        (d / "run_config.json").write_text(json.dumps({"grading_mode": "vout", **cfg}))
        return d

    def test_resume_restores_mode_loads_and_corners(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = self._record(tmp, loads=["1.8k", "36"], corners=[["tt", 3.3], ["ff", 2.97]])
            mode, loads, corners = hyst.resolve_campaign(d, None, "", "")
            self.assertEqual((mode, loads), ("vout", ["1.8k", "36"]))
            self.assertEqual(sorted(corners), [("ff", 2.97), ("tt", 3.3)])

    def test_resume_rejects_mismatched_corners_loads_and_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = self._record(tmp, loads=["1.8k", "36"], corners=[["tt", 3.3], ["ff", 2.97]])
            with self.assertRaises(SystemExit):
                hyst.resolve_campaign(d, None, "", "tt:3.30")
            with self.assertRaises(SystemExit):
                hyst.resolve_campaign(d, None, "36", "")
            with self.assertRaises(SystemExit):
                hyst.resolve_campaign(d, "cmp", "", "")

    def test_legacy_config_without_corners_derives_them_from_points(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = self._record(tmp, loads=["36"])
            pt = _vout_point("tt", 3.3, "36", "hot", 150, ts_cmp_pre=0, vout_pre=0, ts_cmp_post=0, vout_post=0,
                             ts_cmp_obs_min=0, ts_cmp_obs_max=0, vout_obs_min=0, vout_obs_max=0,
                             vout_end=0, ts_cmp_end=0, held=True)
            (d / "points" / "a.json").write_text(json.dumps(pt))
            _m, _l, corners = hyst.resolve_campaign(d, None, "", "")
            self.assertEqual(corners, [("tt", 3.3)])
            with self.assertRaises(SystemExit):
                hyst.resolve_campaign(d, None, "", "ff:3.30")

    def test_new_record_uses_requested_values(self):
        mode, loads, corners = hyst.resolve_campaign(None, "vout", "", "tt:3.30")
        self.assertEqual((mode, corners), ("vout", [("tt", 3.3)]))
        self.assertEqual(loads, ["1.8k", "36"])


if __name__ == "__main__":
    unittest.main()
