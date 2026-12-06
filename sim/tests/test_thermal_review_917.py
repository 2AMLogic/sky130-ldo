"""PDK-free regression tests for the PR #917 review findings (issue #908)."""

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "bin"))
sys.path.insert(0, str(SIM / "tests"))
import batch_thermal_staircase as bts  # noqa: E402
from _sim_script_loader import load_script  # noqa: E402
from test_batch_thermal_staircase_541 import _complete_vout_corner, _vout_point  # noqa: E402

PUBLISHED = SIM / "thermal/hysteresis/20261203-230838-a15b6033-vout-30case"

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

    def test_intermediate_measurement_required_on_each_branch(self):
        pts = hyst.load_vout_points(PUBLISHED)
        for scen, temp, grade, other in (("cold_exc", 172.5, "turn_off", "recovery"),
                                         ("hot", 160, "recovery", "turn_off")):
            with self.subTest(scenario=scen):
                pt = pts["tt", 3.3, "36", scen, temp]
                with patch.dict(pt["ts_cmp_v"]):
                    del pt["ts_cmp_v"]["end"]
                    case = bts.grade_corner_load(pts, "tt", 3.3, "36", 0.3125)
                self.assertEqual(case[grade]["verdict"], "INCOMPLETE")
                self.assertIn("ts_cmp_v.end", " ".join(case[grade]["reasons"]))
                self.assertEqual(case[other]["verdict"], "PASS")


class TestBranchReversals(unittest.TestCase):
    def test_second_crossing_fails_only_the_affected_branch(self):
        points = hyst.load_vout_points(PUBLISHED)
        for scen, source_temp, branch, other, threshold in (
            ("cold_exc", 170, "turn_off", "recovery", "t_trip_rising_c"),
            ("hot", 150, "recovery", "turn_off", "t_reset_falling_c"),
        ):
            with self.subTest(scenario=scen):
                key = ("tt", 3.3, "36", scen)
                replay = dict(points[(*key, source_temp)], temp_c=190)
                with patch.dict(points, {(*key, 190): replay}):
                    case = bts.grade_corner_load(points, "tt", 3.3, "36", 0.3125)
                self.assertEqual(case[branch]["verdict"], "FAIL")
                self.assertFalse(case[branch]["passed"])
                self.assertNotIn("bracket", case[threshold])
                self.assertRegex(case[threshold]["error"], r"180(?:\.0)? C.*190(?:\.0)? C")
                self.assertIn(case[threshold]["error"], case[branch]["reasons"])
                self.assertEqual(case[other]["verdict"], "PASS")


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

    def test_vout_inside_initial_range_does_not_establish_onset_order(self):
        # A 20 mV drop still leaves VOUT in regulation.
        p = _vout_point("tt", 3.3, "36", "cold_exc", 172.8,
                        ts_cmp_pre=3.25, vout_pre=1.8, ts_cmp_post=0.003, vout_post=1.78,
                        ts_cmp_obs_min=0.003, ts_cmp_obs_max=0.004,
                        vout_obs_min=0.0, vout_obs_max=0.01, vout_end=0.0, ts_cmp_end=0.003, held=False)
        g = bts.grade_turn_off_point(p)
        self.assertTrue(g["cmp_tripped_at_post"])
        self.assertFalse(g["vout_left_regulation_window_at_post"])
        self.assertEqual(g["onset_order_at_post"], "unresolved_from_samples")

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
        self.assertFalse(g["vout_left_regulation_window_at_post"])
        self.assertEqual(g["onset_order_at_post"], "unresolved_from_samples")


class TestPacking(unittest.TestCase):
    def test_each_process_has_its_own_ceiling_key(self):
        top = {"ss": 160.0, "ff": 180.0}
        caps = {p: hyst.proc_cap(p, top) for p in ("ss", "ff", "tt")}
        self.assertEqual(caps, {"ss": 160.0, "ff": 180.0, "tt": None})
        self.assertEqual(len(set(caps.values())), 3)  # never share a request across ceilings


class TestFingerprint(unittest.TestCase):
    def test_measurement_expression_change_changes_effective_input_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = Path(tmp)
            (record / "netlist.spice").write_text("* test deck\n")
            config = dict(grading_mode="vout", loads=["36"], tol=0.3125,
                          grid_top_c={}, pin=hyst.load_pin(),
                          model={"pdk": "sky130A", "lib": hyst.load_pin()["ngspice_lib"]})
            before = hyst.compute_fingerprints(record, **config)
            with patch.object(bts, "PROBE", "v(vout)"):
                after = hyst.compute_fingerprints(record, **config)
        self.assertNotEqual(before["effective_input_sha256"], after["effective_input_sha256"])


def fake_pdk(root, variant="sky130A", lib="libs.tech/combined/sky130.lib.spice"):
    return SimpleNamespace(root=root, dir=root / variant, variant=variant,
                           lib_file=root / variant / lib, installed_commit=hyst.load_pin()["open_pdks_commit"])


class TestBatchResumeInputs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.record = self.root / "record"
        self.record.mkdir()
        (self.record / "netlist.spice").write_bytes((PUBLISHED / "netlist.spice").read_bytes())
        self.args = SimpleNamespace(resume=None, tol=0.3125, grid_top_c={}, max_rounds=0,
                                    max_in_flight=4, capacity_wait_s=1, compare_historical=None,
                                    capacity_retries=0)
        self.pdk = fake_pdk(self.root)
        self.enterContext(patch.object(tempfile, "tempdir", tmp.name))
        self.enterContext(patch.object(hyst, "klt_binary", return_value="klt"))
        self.enterContext(patch.object(hyst, "klt_client_version", return_value="test"))
        self.enterContext(patch.object(hyst, "tool_versions", return_value={}))
        # Stop the launch at its first submission. The real runner saves its configuration.
        with patch.object(hyst.subprocess, "run", side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                self.run_campaign(self.pdk)
        self.args.resume = self.record

    def run_campaign(self, pdk):
        return hyst.run_batch_vout(self.args, pdk, hyst.load_pin(), {}, "rec",
                                   self.record, [], [("tt", 3.3)], ["36"])

    def test_changed_resolved_model_cannot_resume(self):
        log = self.record / "invocations.jsonl"
        before = log.read_bytes()
        for changed in (fake_pdk(self.root, variant="sky130B"),
                        fake_pdk(self.root, lib="libs.tech/ngspice/sky130.lib.spice")):
            with (
                self.subTest(model=changed.lib_file),
                patch.object(hyst.subprocess, "run", side_effect=AssertionError("unexpected submission")) as submit,
            ):
                with self.assertRaisesRegex(SystemExit, "differ"):
                    self.run_campaign(changed)
                submit.assert_not_called()
                self.assertEqual(log.read_bytes(), before)

    def test_resume_stops_both_invalid_branches_before_requesting_the_next_split(self):
        for src in (PUBLISHED / "points").glob("tt_3.30V_36_vout_*.json"):
            pt = json.loads(src.read_text())
            key = (pt["scenario"], pt["temp_c"])
            if key in {("cold_exc", 172.8125), ("hot", 159.375)}:
                continue  # without validation these later splits would be submitted
            if key in {("cold_exc", 172.5), ("hot", 160)}:
                del pt["ts_cmp_v"]["end"]
            (self.record / "points" / src.name).write_text(json.dumps(pt))
        with patch.object(hyst.subprocess, "run", side_effect=AssertionError("unexpected submission")) as submit:
            self.assertEqual(self.run_campaign(self.pdk), 1)
            submit.assert_not_called()
        result = json.loads(next(self.record.glob("result-incomplete-*.json")).read_text())
        self.assertFalse(result["complete"])
        case = result["cases"]["tt_3.30V_36"]
        for branch in ("turn_off", "recovery"):
            self.assertEqual(case[branch]["verdict"], "INCOMPLETE")
            self.assertIn("ts_cmp_v.end", " ".join(case[branch]["reasons"]))


class TestComparatorCLI(unittest.TestCase):
    def test_unsupported_options_stop_before_netlisting_or_submission(self):
        for backend in ("local", "batch"):
            for option in (["--loads", "36"], ["--max-rounds", "1"]):
                argv = ["run_hysteresis", "--backend", backend, "--corners", "tt:3.30", *option]
                with (
                    self.subTest(argv=argv),
                    patch.object(sys, "argv", argv),
                    patch.object(sys, "stderr", new_callable=io.StringIO) as stderr,
                    patch.object(hyst, "resolve_pdk", side_effect=AssertionError("unexpected PDK access")) as resolve,
                    patch.object(hyst, "netlist_body_for_staircase") as netlist,
                    patch.object(hyst.subprocess, "run", side_effect=AssertionError("unexpected submission")) as submit,
                ):
                    with self.assertRaises(SystemExit) as err:
                        hyst.main()
                    self.assertEqual(err.exception.code, 2)
                    self.assertIn(option[0], stderr.getvalue())
                    resolve.assert_not_called()
                    netlist.assert_not_called()
                    submit.assert_not_called()

    def test_light_load_cli_submits_the_comparator_decks(self):
        decks = []

        def capture_batch(cmd, **kwargs):
            requests = cmd[cmd.index("--batch-set") + 1:cmd.index("--max-in-flight")]
            for request in requests:
                spec = json.loads(Path(request).read_text())
                decks.append(Path(spec["netlist"]).read_text().splitlines())
            return SimpleNamespace(stdout=json.dumps({"requests": [
                {"request": r, "error": {"code": "batch_no_capacity"}} for r in requests
            ]}))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            body = (PUBLISHED / "netlist.spice").read_text().splitlines()
            argv = ["run_hysteresis", "--loads", "1.8k", "--corners", "tt:3.30", "--out", str(root / "out")]
            with (
                patch.object(sys, "argv", argv),
                patch.object(tempfile, "tempdir", tmp),
                patch.object(hyst, "resolve_pdk", return_value=fake_pdk(root)),
                patch.object(hyst, "git_state", return_value={"sha": "test"}),
                patch.object(hyst, "netlist_body_for_staircase", return_value=(body, 0)),
                patch.object(hyst, "klt_binary", return_value="klt"),
                patch.object(hyst.subprocess, "run", side_effect=capture_batch) as submit,
            ):
                self.assertEqual(hyst.main(), 3)
                submit.assert_called_once()
        self.assertEqual(len(decks), 2)  # heating and cooling in the same submission
        for deck in decks:
            self.assertEqual([word for line in deck for word in line.split() if word.startswith("rload=")],
                             ["rload=1.8k"])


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

    def test_legacy_incomplete_campaign_restores_original_requested_corners(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = self._record(tmp, loads=["36"])
            pt = _vout_point("tt", 3.3, "36", "hot", 150, ts_cmp_pre=0, vout_pre=0, ts_cmp_post=0, vout_post=0,
                             ts_cmp_obs_min=0, ts_cmp_obs_max=0, vout_obs_min=0, vout_obs_max=0,
                             vout_end=0, ts_cmp_end=0, held=True)
            (d / "points" / "a.json").write_text(json.dumps(pt))
            invocation = {"resume": False, "argv": ["--corners=tt:3.30,ff:2.97"]}
            (d / "invocations.jsonl").write_text(json.dumps(invocation) + "\n")
            _m, _l, corners = hyst.resolve_campaign(d, None, "", "")
            self.assertEqual(corners, [("tt", 3.3), ("ff", 2.97)])
            with self.assertRaises(SystemExit):
                hyst.resolve_campaign(d, None, "", "tt:3.30")

    def test_batch_runner_refuses_subset_before_recording_a_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = self._record(tmp, loads=["36"], corners=[["tt", 3.3], ["ff", 2.97]],
                                  effective_input_sha256="same")
            args = SimpleNamespace(resume=record, tol=0.3125, grid_top_c={})
            with patch.object(hyst, "compute_fingerprints", return_value={"effective_input_sha256": "same"}):
                with self.assertRaisesRegex(SystemExit, "corners"):
                    hyst.run_batch_vout(args, fake_pdk(Path(tmp)), {}, {}, "rec", record, [], [("tt", 3.3)], ["36"])
            self.assertFalse((record / "invocations.jsonl").exists())
            self.assertFalse(list(record.glob("result*.json")))

    def test_new_record_uses_requested_values(self):
        mode, loads, corners = hyst.resolve_campaign(None, "vout", "", "tt:3.30")
        self.assertEqual((mode, corners), ("vout", [("tt", 3.3)]))
        self.assertEqual(loads, ["1.8k", "36"])


if __name__ == "__main__":
    unittest.main()
