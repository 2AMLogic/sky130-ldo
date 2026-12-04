"""Issue #907: thermal-comparator sizing variants. Headless, offline: the netlist
transformation, its structural invariants and the extended ff search grid only.
Not evidence of any trip or reset temperature."""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

THERMAL_DIR = Path(__file__).resolve().parent.parent / "thermal"
sys.path.insert(0, str(THERMAL_DIR.parent / "bin"))
sys.path.insert(0, str(THERMAL_DIR))
import batch_thermal_staircase as bts  # noqa: E402
import compare_sizing as cs  # noqa: E402
import sizing_variants as sv  # noqa: E402

# The bench's committed staircase netlist (graded 2026-11-05 record): the real LDO
# testbench around the production DUT subcircuit.
FIXTURE = THERMAL_DIR / "hysteresis" / "20261105-202028-97cd9a9e-qual-15corner" / "netlist.spice"
RAW = FIXTURE.read_text()


def card(text: str, name: str) -> str:
    return sv._cards(text.splitlines())[name]


class TestGeometryFormulas(unittest.TestCase):
    def test_regenerate_the_committed_production_cards(self):
        cards = sv._cards(RAW.splitlines())
        for k, v in sv.xschem_geom(17, 2, 2).items():
            self.assertEqual(float(sv._kv(sv._tokens(cards["XM_RCC1"]))[k]), float(v))
        for k, v in sv.xschem_geom(7, 1, 1).items():
            self.assertEqual(float(sv._kv(sv._tokens(cards["XM_TSPR"]))[k]), float(v))


class TestApplyVariant(unittest.TestCase):
    def test_production_variant_is_byte_identical(self):
        edited, notes = sv.apply_variant(RAW, "prod")
        self.assertEqual(edited, RAW)
        self.assertEqual(notes, [])
        self.assertEqual(sv.check_variant(RAW, edited, "prod"), [])

    def test_every_variant_passes_its_invariants_and_resizes_only_its_knobs(self):
        for variant in sv.VARIANTS:
            with self.subTest(variant=variant):
                edited, notes = sv.apply_variant(RAW, variant)
                self.assertEqual(sv.check_variant(RAW, edited, variant), [])
                sizing = sv.sizing_of(variant)
                before, after = sv._cards(RAW.splitlines()), sv._cards(edited.splitlines())
                self.assertEqual(set(before), set(after))
                for name in before:
                    knob = next((k for k, (names, _l, _nf) in sv.GEOM.items() if name in names), None)
                    if knob is None or sizing[knob] == sv.PROD[knob]:
                        self.assertEqual(before[name], after[name], name)
                    else:
                        want = sv.xschem_geom(sizing[knob], sv.GEOM[knob][2], sv.GEOM[knob][1])
                        self.assertEqual(sv._kv(sv._tokens(after[name])), dict(sv._kv(sv._tokens(before[name])), **want))
                self.assertEqual(len(notes), sum(sizing[k] != sv.PROD[k] for k in sv.VARIANTS[variant]
                                                 for _ in sv.GEOM[k][0]))

    def test_ratio_variants_keep_the_pair_matched_and_the_sense_reference_bias(self):
        for variant in ("r15", "r185", "r20", "r235"):
            edited, _ = sv.apply_variant(RAW, variant)
            a, b = card(edited, "XM_RCC1"), card(edited, "XM_RCC2")
            self.assertEqual(sv._tokens(a)[6:], sv._tokens(b)[6:])
            self.assertEqual(card(edited, "XM_TSPR"), card(RAW, "XM_TSPR"))
            self.assertEqual(float(sv._kv(sv._tokens(a))["W"]) / sv.RCD_W, sv.sizing_of(variant)["rcc_w"] / 10)

    def test_centring_variants_change_only_m_tspr_beyond_the_ratio(self):
        ratio_only, _ = sv.apply_variant(RAW, "r185")
        for variant in ("r185_tspr9", "r185_tspr11", "r185_tspr13"):
            edited, _ = sv.apply_variant(RAW, variant)
            for name in sv._cards(RAW.splitlines()):
                if name != "XM_TSPR":
                    self.assertEqual(card(edited, name), card(ratio_only, name), (variant, name))
            self.assertEqual(float(sv._kv(sv._tokens(card(edited, "XM_TSPR")))["W"]), sv.sizing_of(variant)["tspr_w"])

    def test_unknown_variant_is_refused(self):
        with self.assertRaises(ValueError):
            sv.apply_variant(RAW, "r99")


class TestInvariantCheckRejects(unittest.TestCase):
    def setUp(self):
        self.edited, _ = sv.apply_variant(RAW, "r185")

    def test_drifted_baseline_card_is_a_hard_error(self):
        drifted = RAW.replace("XM_RCC1 RC_A RC_B", "XM_RCC1 RC_A RC_X", 1)
        with self.assertRaises(ValueError):
            sv.apply_variant(drifted, "r185")

    def test_tampered_width(self):
        self.assertTrue(any("stated sizing" in p for p in sv.check_variant(RAW, self.edited.replace("W=18.5", "W=19.5"), "r185")))

    def test_unmatched_pair(self):
        tampered = self.edited.replace("XM_RCC2 RC_B RC_A VIN VIN sky130_fd_pr__pfet_g5v0d10v5 L=2 W=18.5",
                                       "XM_RCC2 RC_B RC_A VIN VIN sky130_fd_pr__pfet_g5v0d10v5 L=2 W=17", 1)
        self.assertNotEqual(tampered, self.edited)
        self.assertIn("XM_RCC1 and XM_RCC2 are not matched", sv.check_variant(RAW, tampered, "r185"))

    def test_changed_channel_length_or_connection(self):
        self.assertTrue(sv.check_variant(RAW, self.edited.replace("L=2 W=18.5", "L=1 W=18.5"), "r185"))
        self.assertTrue(sv.check_variant(RAW, self.edited.replace("XM_RCC1 RC_A RC_B", "XM_RCC1 RC_A RC_X"), "r185"))

    def test_edited_card_outside_the_declared_knobs(self):
        other = self.edited.replace("XM_RCD1 RC_A RC_A VIN VIN sky130_fd_pr__pfet_g5v0d10v5 L=2 W=10",
                                    "XM_RCD1 RC_A RC_A VIN VIN sky130_fd_pr__pfet_g5v0d10v5 L=2 W=12", 1)
        self.assertNotEqual(other, self.edited)
        self.assertTrue(any("not token-identical" in p for p in sv.check_variant(RAW, other, "r185")))


class TestExtendedGridTop(unittest.TestCase):
    def test_default_bounds_are_unchanged(self):
        self.assertEqual(bts.grid_for("ff"), [130, 140, 150, 160, 170, 180])
        self.assertEqual(bts.grid_for("tt"), bts.GRID)
        self.assertEqual(bts.grid_for("ff", {"ff": 180}), [130, 140, 150, 160, 170, 180])

    def test_bound_above_the_last_grid_point_becomes_the_top_point(self):
        self.assertEqual(bts.grid_for("ff", {"ff": 185}), [130, 140, 150, 160, 170, 180, 185])
        self.assertEqual(bts.grid_for("tt", {"ff": 185}), bts.GRID)

    def test_a_crossing_above_the_historical_ceiling_is_bracketed(self):
        def drive(top):
            res, asked = {}, []
            oracle = lambda T: T <= 180.7  # noqa: E731  (untripped state held below the crossing)
            for _ in range(50):
                p = bts.plan(res, "cold_exc", 0.3125, bts.grid_for("ff", {"ff": top}))
                if "pending" in p:
                    for T in p["pending"]:
                        res[T] = oracle(T)
                        asked.append(T)
                    continue
                return p
        self.assertIn("error", drive(180))
        p = drive(185)
        self.assertTrue(p.get("done"))
        self.assertLessEqual(p["bracket"][1] - p["bracket"][0], 0.3125)
        self.assertTrue(180 < p["bracket"][0] <= 180.7 <= p["bracket"][1])


class TestPlannerErrorBounds(unittest.TestCase):
    """compare_sizing.bound_of decodes the bound the bench's own planner puts on a
    crossing it could not bracket; decoded from bts.plan's real messages."""

    def plan_error(self, scenario, held):
        p = bts.plan({T: held for T in bts.GRID}, scenario, 0.3125)
        self.assertIn("error", p)
        return p["error"]

    def test_reset_below_the_search_floor(self):
        err = self.plan_error("hot", True)  # tripped state held even at 130 C
        self.assertIn("held already at the coldest grid point 130 C", err)
        self.assertEqual(cs.bound_of("t_reset_falling_c", err), "reset at or below 130 C (below the search floor)")

    def test_trip_below_the_search_floor(self):
        err = self.plan_error("cold_exc", False)  # untripped state not held even at 130 C
        self.assertIn("not held at the coldest grid point 130 C", err)
        self.assertEqual(cs.bound_of("t_trip_rising_c", err), "trip at or below 130 C (below the search floor)")

    def test_reset_above_the_search_ceiling(self):
        err = self.plan_error("hot", False)  # tripped state never held anywhere on the grid
        self.assertIn("never flips above 190 C", err)
        self.assertEqual(cs.bound_of("t_reset_falling_c", err), "reset above 190 C (beyond the search ceiling)")

    def test_trip_beyond_a_lifted_ff_ceiling(self):
        res = {T: True for T in bts.grid_for("ff", {"ff": 185})}
        err = bts.plan(res, "cold_exc", 0.3125, bts.grid_for("ff", {"ff": 185}))["error"]
        self.assertIn("never flips above 185 C", err)
        self.assertEqual(cs.bound_of("t_trip_rising_c", err), "trip above 185 C (beyond the search ceiling)")

    def test_a_point_failure_carries_no_geometric_bound(self):
        self.assertIsNone(cs.bound_of("t_trip_rising_c", "a point failed (see failures.jsonl)"))


FLOOR_ERROR = {"t_trip_rising_c": "cold_exc: not held at the coldest grid point 130 C (bracket start)",
               "t_reset_falling_c": "hot: held already at the coldest grid point 130 C (bracket start)"}


def corner(trip, reset, trip_status="resolved"):
    """A compare_sizing corner_view-shaped corner; `None` leaves that crossing
    unresolved with the planner's own below-the-floor message for its scenario."""
    c = {}
    for key, mid, tgt in (("t_trip_rising_c", trip, "trip_c"), ("t_reset_falling_c", reset, "reset_c")):
        if mid is None:
            c[key] = {"error": FLOOR_ERROR[key], "status": "unresolved"}
            continue
        br = (mid - 0.3125, mid) if key == "t_trip_rising_c" else (mid, mid + 0.3125)
        c[key] = {"midpoint": mid, "bracket": list(br), "error_c": mid - cs.TARGETS[tgt],
                  "status": trip_status if key == "t_trip_rising_c" else "resolved"}
    if trip is not None and reset is not None:
        c["hysteresis_c"] = {"midpoint": trip - reset, "min": trip - 0.3125 - reset - 0.3125, "max": trip - reset}
    return c


def screen_row(variant, rcc_w, tspr_w, trip, reset):
    return {"variant": variant, "record": f"rec-{variant}", "sizing": {"rcc_w": rcc_w, "tspr_w": tspr_w},
            **corner(trip, reset)}


class TestRecordHelpers(unittest.TestCase):
    def test_load_falls_back_to_the_latest_incomplete_snapshot_unless_complete_only(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.assertIsNone(cs.load(d))
            self.assertIsNone(cs.load(d, True))
            (d / "result-incomplete-225959.json").write_text('{"complete": false, "n": 1}')
            (d / "result-incomplete-230110.json").write_text('{"complete": false, "n": 2}')
            self.assertEqual(cs.load(d)["n"], 2)
            self.assertIsNone(cs.load(d, True))
            (d / "result.json").write_text('{"complete": true, "n": 3}')
            self.assertEqual(cs.load(d)["n"], 3)
            self.assertEqual(cs.load(d, True)["n"], 3)

    def test_screen_table_keeps_the_resolved_crossing_of_a_partially_resolved_row(self):
        rows = [screen_row("r185", 18.5, 7, 172.5, 157.5),
                screen_row("r185_tspr13", 18.5, 13, 135.0, None),
                {"variant": "r20", "record": None, "status": "not run"}]
        table = "\n".join(cs.screen_table(rows, "tspr_w")).splitlines()
        self.assertEqual(len(table), 2 + len(rows))
        partial = table[3]
        self.assertIn("| 135 [134.6875, 135] |", partial)
        self.assertIn("unresolved: reset at or below 130 C (below the search floor)", partial)
        self.assertIn("unresolved (one crossing unresolved)", partial)
        self.assertEqual(table[4].count("|"), 10)  # a not-run row still renders every column
        self.assertIn("| 18.5 | 1.85 |", "\n".join(cs.screen_table(rows[:1], "rcc_w")))

    def test_trends_are_taken_over_the_resolved_rows_in_knob_order(self):
        # collinear by construction in x = ratio: trip 170 + 2 (x - 1.5), interval 5 (x - 0.5), so
        # reset = trip - interval and centre = trip - interval / 2
        sc = {"ratio": [screen_row("prod", 17, 7, 170.4, 164.4), screen_row("r15", 15, 7, 170.0, 165.0),
                        screen_row("r20", 20, 7, 171.0, 163.5), screen_row("r235", 23.5, 7, None, None)],
              "centering": [screen_row("r185", 18.5, 7, 172.0, 157.0), screen_row("r185_tspr9", 18.5, 9, 155.0, 145.0)]}
        tr = cs.trends(sc)
        a = tr["load_width_ratio"]
        self.assertEqual([r["x"] for r in a["rows"]], [1.5, 1.7, 2.0])
        self.assertEqual([r["variant"] for r in a["rows"]], ["r15", "prod", "r20"])
        self.assertEqual(a["x_range"], [1.5, 2.0])
        self.assertEqual(a["unresolved_variants"], ["r235"])
        for key, want in (("trip_c", 2.0), ("interval_c", 5.0), ("reset_c", -3.0), ("centre_c", -0.5)):
            self.assertAlmostEqual(a[key]["slope_per_unit_x"], want, places=9, msg=key)
        b = tr["tspr_width_um"]
        self.assertAlmostEqual(b["centre_c"]["slope_per_unit_x"], (150.0 - 164.5) / 2)
        self.assertAlmostEqual(b["interval_c"]["slope_per_unit_x"], (10.0 - 15.0) / 2)
        self.assertEqual(tr["tspr_width_um"]["x_range"], [7, 9])
        self.assertEqual(cs.trends({"ratio": [], "centering": []})["load_width_ratio"], {"n_resolved": 0, "unresolved_variants": []})
        md = "\n".join(cs.trends_md(tr))
        self.assertIn("(1.5 → 2, `r15` → `r20`, 3 resolved rows)", md)
        self.assertIn("`r235`", md)

    def test_extrema_carry_the_point_records_of_their_bracket_edges(self):
        g = lambda T: format(T, "g")  # noqa: E731  the bench names a point file with its temperature at %g precision
        with tempfile.TemporaryDirectory() as d:
            corners = {"ss_3.63V": corner(161.0, 148.0), "fs_2.97V": corner(181.0, 167.0), "tt_3.30V": corner(None, None)}
            ex = cs.extrema(corners, Path(d))
            mm, ht, rr, sm = (ex["min_trip_margin_above_rated_c"], ex["highest_trip_c"], ex["reset_range_c"],
                              ex["smallest_cooling_interval_c"])
            rel = lambda x: [str(Path(e).relative_to(Path(d))) for e in x]  # noqa: E731  (a record outside the repo yields absolute paths)
            self.assertEqual((mm["corner"], mm["value"]), ("ss_3.63V", 160.6875 - 125.0))
            self.assertEqual(rel(mm["evidence"]), [f"points/ss_3.63V_cold_exc_{g(160.6875)}C.json", "points/ss_3.63V_cold_exc_161C.json"])
            self.assertEqual(rel(ht["evidence"]), [f"points/fs_2.97V_cold_exc_{g(180.6875)}C.json", "points/fs_2.97V_cold_exc_181C.json"])
            self.assertEqual(rel(rr["min"]["evidence"]), ["points/ss_3.63V_hot_148C.json", f"points/ss_3.63V_hot_{g(148.3125)}C.json"])
            self.assertEqual(rel(rr["max"]["evidence"]), ["points/fs_2.97V_hot_167C.json", f"points/fs_2.97V_hot_{g(167.3125)}C.json"])
            self.assertEqual(sm["corner"], "ss_3.63V")
            self.assertEqual(["cold_exc" if "cold_exc" in e else "hot" for e in sm["evidence"]], ["cold_exc", "cold_exc", "hot", "hot"])
            self.assertEqual(ex["unresolved_corners"], ["tt_3.30V"])
            self.assertEqual(cs.extrema(corners)["min_trip_margin_above_rated_c"]["evidence"], [])  # no record dir: no paths
            none = cs.extrema({"tt_3.30V": corner(None, None)}, Path(d))  # nothing resolved: None, not a crash
            self.assertEqual((none["highest_trip_c"], none["min_trip_margin_above_rated_c"], none["smallest_cooling_interval_c"]),
                             (None, None, None))
            self.assertEqual((none["reset_range_c"], none["n_corners_resolved"], none["nominal_guard_band_c"]),
                             ({"min": None, "max": None}, 0, {}))

    def test_extrema_name_every_corner_tied_at_the_extremum(self):
        g = lambda T: format(T, "g")  # noqa: E731  the bench names a point file with its temperature at %g precision
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            # sf_3.63V and ss_3.63V share the lowest trip edge and the lowest reset edge; fs_2.97V is alone at the top
            corners = {"sf_3.63V": corner(163.75, 148.125), "ss_3.63V": corner(163.75, 148.125),
                       "fs_2.97V": corner(183.125, 168.125)}
            ex = cs.extrema(corners, d)
            mm, rr, ht, sm = (ex["min_trip_margin_above_rated_c"], ex["reset_range_c"], ex["highest_trip_c"],
                              ex["smallest_cooling_interval_c"])
            rel = lambda e: [str(Path(x).relative_to(d)) for x in e]  # noqa: E731  (a record outside the repo yields absolute paths)
            tie = ["sf_3.63V", "ss_3.63V"]
            self.assertEqual((mm["corner"], mm["corners"]), ("sf_3.63V", tie))
            self.assertEqual(rel(mm["evidence"]), [f"points/{c}_cold_exc_{t}C.json" for c in tie for t in (g(163.4375), "163.75")])
            self.assertEqual(rel(rr["min"]["evidence"]), [f"points/{c}_hot_{t}C.json" for c in tie for t in ("148.125", g(148.4375))])
            self.assertEqual(rel(rr["max"]["evidence"]), ["points/fs_2.97V_hot_168.125C.json", f"points/fs_2.97V_hot_{g(168.4375)}C.json"])
            self.assertEqual((ht["corners"], sm["corners"]), (["fs_2.97V"], ["fs_2.97V"]))
            text = "\n".join(cs._extrema_bullets(ex, "cand", {"path": "rec", "corners": corners}, cs.TARGETS))
            self.assertIn("**38.4375 °C** at sf_3.63V and ss_3.63V (tied) (lower trip bracket edge) — the observed guard band.", text)
            self.assertIn("(lower edge at sf_3.63V and ss_3.63V (tied), upper edge at fs_2.97V)", text)
            self.assertIn("(12 files under `rec/points/`)", text)  # both tied corners' edges, each file once
            self.assertIn("at fs_2.97V", text)
            self.assertNotIn("fs_2.97V (tied)", text)
            self.assertEqual(cs._at({"corner": "fs_2.97V", "corners": ["fs_2.97V"]}), "fs_2.97V")

    def test_control_reproduction_is_checked_bracket_for_bracket(self):
        graded = cs.variant_view_legacy(json.loads((cs.GRADED / "result.json").read_text()))
        self.assertTrue(cs.reproduces_graded(graded)["all_identical"])
        self.assertEqual(cs.reproduces_graded(graded)["n_corners_identical"], 15)
        moved = {k: {**v} for k, v in graded.items()}
        moved["fs_2.97V"] = {**moved["fs_2.97V"], "t_trip_rising_c": {**moved["fs_2.97V"]["t_trip_rising_c"], "bracket": [181.25, 182.0]}}
        rg = cs.reproduces_graded(moved)
        self.assertEqual((rg["all_identical"], rg["n_corners_identical"], rg["differing_corners"]), (False, 14, ["fs_2.97V"]))
        rg = cs.reproduces_graded({k: v for k, v in graded.items() if k != "tt_3.30V"})
        self.assertEqual((rg["all_identical"], rg["unbracketed_corners"]), (False, ["tt_3.30V"]))

    def test_tightest_bracket_tracks_the_planner_at_every_step_of_a_search(self):
        for scen, oracle in (("cold_exc", lambda T: T <= 182.3), ("hot", lambda T: T >= 157.8)):
            for grid in (bts.GRID, bts.grid_for("ff", {"ff": 185})):
                res = {}
                for _ in range(60):
                    br = cs.tightest_bracket(res, scen, 0.3125, grid)
                    self.assertIsNone(br)                                   # coarse grid unfinished
                    p = bts.plan(res, scen, 0.3125, grid)
                    self.assertEqual(p.get("pending"), grid)                # planner agrees: every grid point missing
                    for T in p["pending"]:
                        res[T] = oracle(T)
                    break
                for _ in range(60):
                    p = bts.plan(res, scen, 0.3125, grid)
                    br = cs.tightest_bracket(res, scen, 0.3125, grid)
                    if "pending" in p:
                        self.assertGreater(br[1] - br[0], 0.3125)           # bisecting: bracket still wider than tol
                        self.assertTrue(br[0] < p["pending"][0] < br[1])    # and the planner's next point lies inside it
                        for T in p["pending"]:
                            res[T] = oracle(T)
                        continue
                    self.assertTrue(p.get("done"))
                    self.assertEqual(br, p["bracket"])                      # finished: identical bracket
                    break
        self.assertIsNone(cs.tightest_bracket({T: True for T in bts.GRID}, "hot", 0.3125, bts.GRID))  # planner error
        self.assertEqual(cs.pending_corners({"a_1.00V": {"t_trip_rising_c": {"status": "pending"}}}), ["a_1.00V"])

    def test_worker_jobs_summary_comes_from_the_sidecar_and_is_empty_without_one(self):
        job = {"round": "round01", "request": "tt_3.30V_hot", "job_id": "klt-sim-1", "state": "done", "status": "pass",
               "runner_klt_version": "0.9.0", "client_klt_version": "0.9.0", "runner_compatibility": "match",
               "worker_simulator": "ngspice-47 : Circuit level simulation program", "engine_build_comparison": "match",
               "pdk_stamp_comparison": "match", "worker_pdk": {"stamp_scheme": "sources-sha256", "stamp_sha256": "4ca1"},
               "ami_id": "ami-1", "instance_type": "c7i.4xlarge", "lifecycle": "spot", "region": "us-east-1",
               "elapsed_seconds": 17, "n_corners": 7}
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.assertEqual(cs.worker_jobs(d), {"n_jobs": 0, "note": "no worker-jobs.jsonl beside this record"})
            (d / "worker-jobs.jsonl").write_text(json.dumps(job) + "\n" + json.dumps({**job, "job_id": "klt-sim-2", "round": "round02", "n_corners": 1}) + "\n")
            w = cs.worker_jobs(d)
            self.assertEqual((w["n_jobs"], w["n_points_covered"], w["rounds"]), (2, 8, ["round01", "round02"]))
            self.assertEqual(w["worker_simulator"], ["ngspice-47 : Circuit level simulation program"])
            self.assertEqual(w["worker_pdk_stamp"], ["sources-sha256:4ca1"])
            self.assertEqual(w["max_job_elapsed_seconds"], 17)
            md = "\n".join(cs._worker_jobs_md({"control": w, "candidate": {"n_jobs": 0, "note": "no worker-jobs.jsonl beside this record"}}))
            self.assertIn("2 runner-matched jobs covering 8 submitted points over 2 round(s)", md)
            self.assertIn("`ngspice-47 : Circuit level simulation program`", md)
            self.assertIn("Executed fleet environment (candidate): no worker-jobs.jsonl beside this record.", md)

    def test_derived_limits_name_failures_unresolved_bounds_and_ceiling_brackets(self):
        ff = corner(184.9, 160.0, "resolved; upper bracket edge is the search ceiling (the predicate flipped AT the ceiling)")
        ff["t_trip_rising_c"]["bracket"] = [184.6875, 185]
        cv = cs.corner_view({"t_reset_falling_c": {"bracket": [159, 159.3125], "midpoint": 159.15625},
                             "t_trip_rising_c": {"bracket": [172, 172.3125], "midpoint": 172.15625}}, "tt", None)
        view = lambda corners, **kw: {"record": "rec", "complete": True, "failures": [], "refusals": [],  # noqa: E731
                                      "incomplete_results": [], "grid_top_c": {"ff": 185}, "corners": corners, **kw}
        pv = {"control": view({"tt_3.30V": cv, "ff_2.97V": ff, "ss_3.63V": corner(None, 150.0)}),
              "candidate": view({"tt_3.30V": cv}, failures=[{"failure": "tt_3.30V_hot: solver diagnostic: timestep_too_small"}],
                                refusals=[{"code": "batch_no_capacity"}], incomplete_results=["result-incomplete-1.json"])}
        lines = cs.derived_limits(pv)
        self.assertTrue(any("ff_2.97V: trip bracket [184.6875, 185] ends on the 185 C search ceiling" in ln for ln in lines))
        self.assertTrue(any("ss_3.63V: t_trip_rising_c unresolved — cold_exc: not held at the coldest grid point 130 C "
                            "(bracket start) ⇒ trip at or below 130 C (below the search floor)." == ln.split("`rec` ", 1)[1]
                            for ln in lines))
        self.assertFalse(any(ln.startswith(("control `rec` tt_3.30V", "candidate `rec` tt_3.30V")) for ln in lines))  # fully resolved
        self.assertTrue(any("1 point failure(s)" in ln and "timestep_too_small" in ln for ln in lines))
        self.assertTrue(any("1 capacity refusal(s)" in ln for ln in lines))
        self.assertTrue(any("result-incomplete-1.json'] precede the complete result.json" in ln for ln in lines))
        self.assertTrue(lines[-1].startswith("Model extrapolation: every crossing in this record lies above the 125 C"))
        fin = cs.derived_limits({"control": view({}), "candidate": view({}, complete=False, incomplete_results=["result-incomplete-1.json"])})
        self.assertTrue(any("finished incomplete; `['result-incomplete-1.json']` is its final snapshot" in ln for ln in fin))
        self.assertEqual(cs.corner_view({"t_reset_falling_c": {}, "t_trip_rising_c": {}}, "tt", None)["t_trip_rising_c"],
                         {"error": "missing", "status": "unresolved"})


class TestUnfinishedRunWording(unittest.TestCase):
    """A run that has no result file is reported as not finished, with the time of its
    newest point: whether it is still running or was stopped is not in the directory."""

    NEWEST = dt.datetime(2026, 12, 4, 1, 16, tzinfo=dt.timezone.utc)
    NOW = dt.datetime(2026, 12, 4, 4, 21, tzinfo=dt.timezone.utc)  # 3 h 5 min after NEWEST
    FINISHED = {"complete": True, "corners": {}, "n_points": 688, "bisection_tol_c": 0.3125, "grid_top_c": {"ff": 185.0}}

    def record(self, d: Path, mtimes=()) -> None:
        """A record directory: its sizing.json always, and `tt_3.30V` hot points at 130 / 140 / 150 C
        (a coarse grid that started and did not finish) with the given mtimes."""
        (d / "sizing.json").write_text(json.dumps({"sizing": {"rcc_w": 18.5, "tspr_w": 11.0}, "load_width_ratio": 1.85,
                                                   "command": "python3 sim/thermal/run_sizing.py --variant r185_tspr11 --grid-top ff:185",
                                                   "pairing": {"source_commit": "c9942adf"}}))
        if not mtimes:
            return
        (d / "points").mkdir()
        for T, m in zip((130, 140, 150), mtimes):
            f = d / "points" / f"tt_3.30V_hot_{T}C.json"
            f.write_text(json.dumps({"process": "tt", "supply_v": 3.3, "scenario": "hot", "temp_c": T, "held": True}))
            os.utime(f, (m, m))

    def mtimes(self):
        return [self.NEWEST.timestamp() - 7200, self.NEWEST.timestamp() - 3600, self.NEWEST.timestamp()]

    def supplementary(self, d: Path, res: dict) -> dict:
        sp = cs.variant_view(d, res)
        return sp | {"per_corner": [], "extrema": cs.extrema(sp["corners"], d), "pairing": cs.pairing(d, d, self.FINISHED, res)}

    def full_md(self, d: Path, sp: dict, cand_res: dict) -> str:
        """The whole record with the same run as the candidate and as the supplementary."""
        cand = cs.variant_view(d, cand_res)
        ctrl = cs.variant_view(d, self.FINISHED)
        screen = {"ratio": [screen_row("prod", 17, 7, 172.3, 159.2)], "centering": [screen_row("r185", 18.5, 7, 173.9, 157.6)]}
        doc = {"record_id": "rec", "targets": cs.TARGETS, "historical_reference": cs.historical_reference(),
               "nominal_screen": {cs.NOMINAL: screen}, "trends": cs.trends(screen),
               "pvt_comparison": {"control": ctrl, "candidate": cand, "per_corner": [],
                                  "control_extrema": cs.extrema({}, d), "candidate_extrema": cs.extrema(cand["corners"], d),
                                  "control_bracketed_corners": 0, "candidate_bracketed_corners": 0},
               "supplementary": {"r185_tspr11": sp}, "control_reproduces_graded": cs.reproduces_graded({}),
               "pairing": sp["pairing"] | {"declared": None, "on_declared_baseline": None},
               "mismatch_margin": "unmeasured", "limits": [], "variants": {}}
        return cs.md(doc)

    def test_points_view_reports_an_unfinished_run_with_its_newest_point_time(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.record(d, self.mtimes())
            view = cs.points_view(d, now=self.NOW)
            self.assertEqual((view["complete"], view["unfinished"], view["n_points"]), (False, True, 3))
            self.assertNotIn("in_progress", view)
            self.assertEqual((view["newest_point_at"], view["quiet_for_s"]), ("2026-12-04T01:16:00+00:00", 3 * 3600 + 5 * 60))
            reset = view["corners"]["tt_3.30V"]["t_reset_falling_c"]
            self.assertEqual((reset["status"], reset["error"]), ("pending", "pending: no bracket yet"))
            self.assertEqual([cs.quiet_for(s) for s in (0, 59, 60, 305 * 60, 3 * 3600)], ["0 min", "0 min", "1 min", "5 h 5 min", "3 h 0 min"])

    def test_the_record_says_not_finished_and_when_the_run_went_quiet(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.record(d, self.mtimes())
            view = cs.points_view(d, now=self.NOW)
            sp = self.supplementary(d, view)
            limits = "\n".join(cs.supplementary_limits({"r185_tspr11": sp}))
            self.assertIn(": run NOT FINISHED at record time — no result file; 3 points, the newest written "
                          "2026-12-04T01:16:00+00:00 (3 h 5 min before this record was read); 0/15 corners with both "
                          "crossings resolved.", limits)
            self.assertIn("1 corner(s) with crossings pending at record time (tt_3.30V); those crossings carry no bracket yet.", limits)
            md = self.full_md(d, sp, view)
            self.assertIn("## Supplementary candidate (unfinished run): `r185_tspr11`", md)
            self.assertIn("3 points recorded, complete: False (no result file: the run has not finished; its newest point "
                          "was written 2026-12-04T01:16:00+00:00, 3 h 5 min before this record was read — still running "
                          "or stopped, the directory alone cannot say)", md)
            self.assertIn("`pending, now [lo, hi]` crossings have no bracket yet", md)
            self.assertIn("The run is resumable and append-only: `python3 sim/thermal/run_sizing.py --variant r185_tspr11 "
                          "--grid-top ff:185 --resume ", md)  # the run's own grid, not a constant
            self.assertIn(", UNFINISHED: no result file, read from its point records; both crossings bracketed at 0/15 corners)", md)
            self.assertIn("over PVT at the re-centred sizing it is measured only by the unfinished run `r185_tspr11` above, "
                          "whose figures are provisional", md)
            self.assertIn("1 corner(s) with crossings still pending at record time (tt_3.30V)", md)
            for phrase in ("IN PROGRESS", "Still bisecting", "still bisecting", "in progress", "bisecting"):
                self.assertNotIn(phrase, md)
                self.assertNotIn(phrase, limits)

    def test_a_finished_run_is_not_called_unfinished(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.record(d)
            sp = self.supplementary(d, self.FINISHED)
            self.assertEqual((sp["complete"], sp["unfinished"], sp["newest_point_at"]), (True, False, None))
            limits = "\n".join(cs.supplementary_limits({"r185_tspr11": sp}))
            self.assertIn(": finished run (688 points, complete: True); 0/15 corners with both crossings resolved.", limits)
            self.assertNotIn("NOT FINISHED", limits)
            md = self.full_md(d, sp, self.FINISHED)
            for phrase in ("UNFINISHED", "unfinished", "NOT FINISHED", "resumable", "rebuilt from the recorded points"):
                self.assertNotIn(phrase, md)
            self.assertIn("## Supplementary candidate (finished run): `r185_tspr11`", md)
            self.assertIn("- Brackets below are the run's own result.json; `UNRESOLVED` ones carry the planner's bound.", md)
            self.assertIn("over PVT at the re-centred sizing it is measured only by the finished run `r185_tspr11` above", md)


if __name__ == "__main__":
    unittest.main()
