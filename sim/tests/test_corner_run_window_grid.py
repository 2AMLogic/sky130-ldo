"""Issue #313 / #326: the load-transient COUT/ESR window grid -- deck walk,
coverage and batch translation -- plus the window-grid leg translator.

PDK-free: reads the real sim/load-transient manifest, builds decks and
results by hand, and never invokes ngspice. The batch suites ride
`_batch_test_harness.BatchHarness` with the single-step `FakeStepKlt`, so
nothing is submitted. OFFLINE translation/grading checks only; they are not
evidence of remote execution or of local/fleet equivalence. Split out of
`test_corner_run.py` by issue #871.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _batch_test_harness import (
    QUICK, SIM_DIR, BatchHarness, FakeStepKlt, HarnessErr, corner_run,
)

# issue #326: the load-transient bench as the mocked xschem hands it back
LT_NETLIST = (
    "** sch_path: x\nVVIN VIN 0 'vsup'\nCOUT VOUT VESR 4.7u m=1\nRESR VESR 0 10m m=1\n"
    "CDIR VOUT 0 0 m=1\nILOAD VOUT 0 PULSE(1m 50m 1m 1u 1u 1m 4m)\n.end\n"
)


class TestWindowGrid(unittest.TestCase):
    """Issue #313: COUT/ESR window-grid expansion, deck walk and conservative aggregation.

    PDK-free: reads the real sim/load-transient manifest, builds decks and
    results by hand, and never invokes ngspice.
    """

    @classmethod
    def setUpClass(cls):
        cls.exp = corner_run.load_experiment(SIM_DIR / "load-transient")
        cls.corners = [
            corner_run.Corner("tt", 27, 3.3),
            corner_run.Corner("ss", -40, 2.97),
        ]

    def good_results(self):
        """One fully present, passing result per corner (values well inside bounds)."""
        out = []
        for corner in self.corners:
            checks = []
            for m in self.exp.measurements:
                checks.append(
                    {"name": m.name, "value": 1.8 if m.name.startswith("vout_pre_v") else 0.001, "min": m.min, "max": m.max,
                     "pass": True, "reason": ""}
                )
            out.append({"corner_id": corner.id, "pass": True, "measurements": checks})
        return out

    def cov(self, results):
        return corner_run.grid_coverage(self.exp, results, self.corners)

    def test_grid_is_declared_and_covers_dr002_corners_and_reference(self):
        legs = {(l["cout_f"], l["esr_ohm"]) for l in corner_run.window_legs(self.exp.raw)}
        self.assertEqual(legs, {(c, e) for c in (0.33e-6, 4.7e-6) for e in (0, 0.01, 0.5)})
        self.assertIn((4.7e-6, 0.01), legs)  # the pre-#313 reference point
        self.assertIn("NOT a continuous-window proof", self.exp.raw["window_grid"]["sampling_statement"])

    def test_bounds_unchanged_by_the_grid(self):
        bounded = {m.name.split("__")[0]: (m.max) for m in self.exp.measurements if m.max is not None}
        self.assertEqual(bounded["undershoot_rise_v"], 0.15)
        self.assertEqual(bounded["overshoot_fall_v"], 0.15)
        self.assertEqual(bounded["recovery_rise_us"], 20)
        self.assertEqual(bounded["recovery_fall_us"], 20)

    def test_measurements_carry_coordinates_and_both_directions(self):
        n_legs = len(corner_run.window_legs(self.exp.raw))
        leg_ms = [m for m in self.exp.measurements if m.leg]
        self.assertEqual(len(leg_ms), 8 * n_legs)
        self.assertEqual({m.direction for m in leg_ms}, {"rise", "fall", "pre"})
        zero = [m for m in leg_ms if m.esr_ohm == 0 and m.cout_f == 0.33e-6]
        self.assertTrue(zero and all(m.name.endswith("__c330n_esr0") for m in zero))

    def test_deck_walks_every_leg_with_independent_reset_and_alters(self):
        pdk = mock.Mock(lib_file="/x/sky130.lib.spice")
        deck = corner_run.build_deck(self.exp, pdk, self.corners[0], ["* body"])
        lines = deck.splitlines()
        n_legs = len(corner_run.window_legs(self.exp.raw))
        self.assertEqual(lines.count("reset"), n_legs)
        self.assertEqual(lines.count("tran 200n 3m"), n_legs)
        self.assertEqual(sum(1 for l in lines if l.startswith("alter cdir")), n_legs)
        # every leg re-applies ALL three alters between its reset and its tran
        for i, l in enumerate(lines):
            if l == "reset":
                self.assertEqual(
                    [x.split("=")[0].strip() for x in lines[i + 2 : i + 5]],
                    ["alter cout", "alter resr", "alter cdir"],
                )

    def test_zero_esr_leg_uses_direct_capacitor_not_a_resistor(self):
        lines = corner_run.window_leg_lines(self.exp, ["c4u7_esr0"])
        self.assertIn("alter cdir = 4.7e-06", lines)
        self.assertIn("alter cout = 0.0", lines)  # series branch open
        nonzero = corner_run.window_leg_lines(self.exp, ["c4u7_esr500m"])
        self.assertIn("alter cdir = 0.0", nonzero)
        self.assertIn("alter cout = 4.7e-06", nonzero)
        self.assertIn("alter resr = 0.5", nonzero)

    def test_leg_order_override_reorders_blocks_only(self):
        ids = [l["id"] for l in corner_run.window_legs(self.exp.raw)]
        fwd = corner_run.window_leg_lines(self.exp, ids)
        rev = corner_run.window_leg_lines(self.exp, ids[::-1])
        self.assertNotEqual(fwd, rev)
        self.assertEqual(sorted(fwd), sorted(rev))

    def test_full_grid_passes(self):
        cov = self.cov(self.good_results())
        self.assertTrue(cov["complete"])
        self.assertTrue(cov["pass"])
        self.assertEqual(cov["conditions_passing"], cov["conditions_expected"])
        self.assertEqual(cov["conditions_expected"], 2 * 8 * 6)

    def test_missing_leg_is_not_a_pass(self):
        results = self.good_results()
        results[0]["measurements"] = [
            c for c in results[0]["measurements"] if not c["name"].endswith("__c330n_esr0")
        ]
        cov = self.cov(results)
        self.assertFalse(cov["pass"])
        self.assertFalse(cov["complete"])
        self.assertEqual({f["status"] for f in cov["failures"]}, {"missing"})
        self.assertEqual({f["leg"] for f in cov["failures"]}, {"c330n_esr0"})

    def test_missing_corner_is_not_a_pass(self):
        cov = self.cov(self.good_results()[:1])
        self.assertFalse(cov["pass"])
        self.assertEqual({f["corner_id"] for f in cov["failures"]}, {self.corners[1].id})

    def test_one_failed_condition_is_not_a_pass(self):
        results = self.good_results()
        bad = next(c for c in results[1]["measurements"] if c["name"] == "recovery_fall_us__c4u7_esr10m")
        bad.update(value=25.0, **{"pass": False, "reason": "above max 20"})
        cov = self.cov(results)
        self.assertFalse(cov["pass"])
        self.assertTrue(cov["complete"])  # present and finite, but failing
        self.assertEqual(cov["conditions_passing"], cov["conditions_expected"] - 1)
        (f,) = cov["failures"]
        self.assertEqual((f["leg"], f["direction"], f["cout_f"], f["esr_ohm"]), ("c4u7_esr10m", "fall", 4.7e-6, 0.01))

    def test_stale_pass_flag_cannot_hide_an_out_of_bound_value(self):
        results = self.good_results()
        bad = next(c for c in results[0]["measurements"] if c["name"] == "undershoot_rise_v__c330n_esr10m")
        bad["value"] = 0.2  # still flagged pass=True
        self.assertFalse(self.cov(results)["pass"])

    def test_grid_rechecks_equality_at_manifest_bounds(self):
        measurement = next(m for m in self.exp.measurements if m.name == "vout_pre_v__c330n_esr0")
        results = self.good_results()
        check = next(c for c in results[0]["measurements"] if c["name"] == measurement.name)
        for bound, strict_reason in (("min", "not above strict min"), ("max", "not below strict max")):
            value = getattr(measurement, bound)
            check["value"] = value  # the stored check still says pass
            for inclusive in (False, True):
                with (
                    self.subTest(bound=bound, inclusive=inclusive),
                    mock.patch.object(measurement, f"{bound}_inclusive", inclusive),
                ):
                    cov = self.cov(results)
                    self.assertTrue(cov["complete"])
                    self.assertEqual(cov["conditions_evaluated"], 96)
                    self.assertEqual(cov["pass"], inclusive)
                    self.assertEqual(cov["conditions_passing"], 96 if inclusive else 95)
                    if inclusive:
                        self.assertEqual(cov["failures"], [])
                    else:
                        (failure,) = cov["failures"]
                        self.assertEqual(failure["measurement"], measurement.name)
                        self.assertEqual(failure["status"], "fail")
                        self.assertEqual(failure["reason"], f"{strict_reason} {value:g}")

    def test_failing_stored_check_vetoes_an_in_bounds_value(self):
        results = self.good_results()
        results[0]["measurements"][0].update({"pass": False, "reason": "flagged by corner"})
        cov = self.cov(results)
        self.assertFalse(cov["pass"])
        (failure,) = cov["failures"]
        self.assertEqual(failure["reason"], "flagged by corner")

    def test_nan_and_unparsable_values_are_not_a_pass(self):
        for value in (float("nan"), float("inf"), None):
            results = self.good_results()
            bad = next(c for c in results[0]["measurements"] if c["name"] == "overshoot_fall_v__c4u7_esr0")
            bad["value"] = value  # a NaN compares False to every bound
            cov = self.cov(results)
            self.assertFalse(cov["pass"], value)
            self.assertFalse(cov["complete"], value)

    def test_run_corner_flags_nan_measurement(self):
        stdout = "meas_undershoot_rise_v__c330n_esr0 = nan\n"
        proc = subprocess.CompletedProcess([], 0, stdout=stdout, stderr="")
        pdk = mock.Mock(lib_file="/x/l")
        with tempfile.TemporaryDirectory() as td, \
             mock.patch.object(corner_run.subprocess, "run", return_value=proc):
            res = corner_run.run_corner(self.exp, pdk, self.corners[0], ["* b"], Path(td), None, 5)
        self.assertFalse(res["pass"])
        chk = next(c for c in res["measurements"] if c["name"] == "undershoot_rise_v__c330n_esr0")
        self.assertFalse(chk["pass"])
        self.assertEqual((chk["leg"], chk["direction"]), ("c330n_esr0", "rise"))

    def test_non_finite_value_fails_even_without_bounds(self):
        self.assertFalse(corner_run._finite_number(float("nan")))

    def test_record_markdown_discloses_incomplete_coverage(self):
        results = self.good_results()
        results[0]["measurements"] = results[0]["measurements"][:-1]
        text = "\n".join(corner_run.render_window_grid(self.cov(results)))
        self.assertIn("INCOMPLETE", text)
        self.assertIn("grid verdict **FAIL**", text)
        self.assertIn("finite sample", text)
        self.assertIn("PVT coverage and COUT/ESR coverage are separate axes", text)
        self.assertIn("COUT=", text)

    def test_experiments_without_a_grid_are_unaffected(self):
        exp = corner_run.load_experiment(SIM_DIR / "pdk-smoke")
        self.assertIsNone(corner_run.grid_coverage(exp, [], self.corners))
        self.assertEqual(corner_run.window_leg_lines(exp), [])


class TestBatchWindowGrid(BatchHarness):
    SLUG = "load-transient"
    NETLIST = LT_NETLIST

    def make_fake(self, **kw):
        return FakeStepKlt(self, self.pin, **kw)

    def legs(self):
        return [leg["id"] for leg in corner_run.window_legs(json.loads((SIM_DIR / self.SLUG / "experiment.json").read_text()))]

    def test_full_matrix_is_one_request_per_supply_and_leg(self):
        rc, out, _ = self.run_main("--backend", "batch", "--dry-run")
        self.assertEqual(rc, 0)
        self.assertEqual(self.fake.calls, [])
        n_legs = len(self.legs())
        self.assertEqual(n_legs, 6)
        self.assertEqual(out.count('"analysis_steps"'), 3 * n_legs)
        self.assertIn("backend         : batch (18 klt sim request(s))", out)
        self.assertFalse((self.exp_dir / "records").exists())

    def test_quick_is_singletons_times_legs(self):
        exp = corner_run.load_experiment(self.exp_dir)
        args = corner_run.parse_args([str(self.exp_dir), "--quick"])
        matrix, _ = corner_run.build_matrix(exp, args, self.pin)
        groups = corner_run.group_batch_requests(matrix, True, corner_run.batch_legs(exp))
        self.assertEqual(len(groups), 3 * 6)
        self.assertTrue(all(len(g.corners) == 1 and g.leg for g in groups))
        self.assertEqual(len({g.key for g in groups}), 18)

    def test_step_request_content_matches_the_local_leg_block(self):
        rc, _, _ = self.run_main("--backend", "batch", *QUICK, "--no-write")
        reqs = self.requests()
        self.assertEqual(len(reqs), 18)
        by_leg = {r["analysis_steps"][0]["name"]: r for r in reqs[:6]}
        self.assertEqual(sorted(by_leg), sorted(self.legs()))
        esr0 = by_leg["c4u7_esr0"]["analysis_steps"][0]
        self.assertEqual(esr0["analysis"], {"kind": "tran", "args": "200n 3m"})
        # same numbers the local deck substitutes: series branch open, CDIR full, RESR parked
        self.assertEqual(esr0["alter"], {"cout": 0.0, "resr": 0.01, "cdir": 4.7e-06})
        self.assertEqual(by_leg["c330n_esr500m"]["analysis_steps"][0]["alter"],
                         {"cout": 3.3e-07, "resr": 0.5, "cdir": 0.0})
        names = [m["name"] for m in esr0["measurements"]]
        self.assertEqual(names[:6], ["v_pre", "v_rise_min", "v_rise_max", "v_fall_min", "v_fall_max", "v_50ma"])
        self.assertTrue(all(m["spice"].startswith(".meas tran ") for m in esr0["measurements"][:6]))
        exprs = {m["name"]: m["expr"] for m in esr0["measurements"][6:]}
        self.assertEqual(sorted(exprs), sorted(
            ["vout_pre_v", "undershoot_rise_v", "overshoot_rise_v", "undershoot_fall_v", "overshoot_fall_v",
             "recovery_rise_us", "recovery_fall_us", "settle_err_50ma_pct"]))
        for helper in ("outband", "w_rise", "w_fall", "vpre", "dev", "band"):
            for e in exprs.values():
                self.assertIsNone(re.search(rf"(?<![\w.])\b{helper}\b(?!\()", e), (helper, e))
        self.assertIn("v(vout)", exprs["recovery_fall_us"])
        self.assertTrue(exprs["recovery_rise_us"].startswith("vecmax("))
        body = Path(reqs[0]["netlist"]).read_text().splitlines()
        self.assertEqual(body[0], ".param vsup=3.3")
        self.assertNotIn("reset", "\n".join(json.dumps(r) for r in reqs))

    def test_legs_merge_into_one_complete_result_per_corner(self):
        rc, out, _ = self.run_main("--backend", "batch")
        self.assertEqual(rc, 0, out)
        (rec_path,) = self.records()
        rec = json.loads(rec_path.read_text())
        self.assertEqual(len(rec["corners"]), 45)
        self.assertEqual(len(rec["execution"]["requests"]), 18)
        self.assertEqual({r["leg"] for r in rec["execution"]["requests"]}, set(self.legs()))
        exp = corner_run.load_experiment(self.exp_dir)
        want = [m.name for m in exp.measurements]
        for res in rec["corners"]:
            self.assertEqual([c["name"] for c in res["measurements"]], want)
            self.assertEqual(len(res["klt_request"]), 6)
            self.assertEqual(res["elapsed_s"], 240.0)
            self.assertTrue(all(c.get("leg") and c.get("direction") for c in res["measurements"]))
        g = rec["window_grid"]
        self.assertTrue(g["complete"] and g["pass"])
        self.assertEqual(g["conditions_expected"], 45 * 8 * 6)
        log = (self.exp_dir / "corners" / rec["record_id"] / "tt_27c_3.30v.log").read_text()
        for leg in self.legs():
            self.assertIn(f"window leg {leg}", log)
        md = rec_path.with_suffix(".md").read_text()
        self.assertIn("one per COUT/ESR window-grid leg", md)
        self.assertIn("COMPLETE", md)

    def test_bound_miss_and_missing_leg_value_are_conservative(self):
        def value_of(step, name, p, t):
            if step == "c330n_esr0" and name == "undershoot_rise_v":
                return 0.19  # above the ratified 150 mV
            return 1.8 if name == "vout_pre_v" else 0.01

        def drop(resp, req):
            if req["analysis_steps"][0]["name"] == "c4u7_esr500m":
                for c in resp["corners"]:
                    c["measurements"] = [m for m in c["measurements"] if not m["name"].endswith("recovery_fall_us")]

        self.fake = FakeStepKlt(self, self.pin, value_of=value_of, mutate=drop)
        rc, out, _ = self.run_main("--backend", "batch", *QUICK, "--no-write")
        self.assertEqual(rc, 2)
        self.assertIn("INCOMPLETE", out)
        self.assertIn("overall  : FAIL", out)

    def test_one_failed_leg_request_aborts_without_evidence_or_fallback(self):
        def boom(resp, req):
            if req["analysis_steps"][0]["name"] == "c330n_esr10m":
                resp["corners"].clear()
        self.fake = FakeStepKlt(self, self.pin, mutate=boom)
        err, _, _ = self.run_main("--backend", "batch", *QUICK, expect_exit=HarnessErr)
        self.assertIn("no local fallback", str(err))
        self.assertFalse((self.exp_dir / "records").exists())
        self.assertEqual(len(self.klt_calls()), 2)  # stopped at the failing leg, no retry

    def test_leg_order_is_refused_under_batch(self):
        err, _, _ = self.run_main("--backend", "batch", *QUICK, "--leg-order",
                                  ",".join(reversed(self.legs())), expect_exit=HarnessErr)
        self.assertIn("local-only", str(err))
        self.assertEqual(self.fake.calls, [])

    def test_edited_window_grid_shape_is_refused_before_netlisting(self):
        edits = {
            "deck analysis": lambda r: r["deck"]["analyses"].append("op"),
            "unknown leg card": lambda r: r["window_grid"]["leg_analyses"].insert(6, "ac dec 10 1 1meg"),
            "second tran": lambda r: r["window_grid"]["leg_analyses"].append("tran 1n 1u"),
            "no reset": lambda r: r["window_grid"]["leg_analyses"].pop(0),
            "non-leg measurement": lambda r: r["measurements"].append({"name": "x", "expr": "1", "unit": "V"}),
        }
        for name, edit in edits.items():
            raw = json.loads((SIM_DIR / self.SLUG / "experiment.json").read_text())
            edit(raw)
            (self.exp_dir / "experiment.json").write_text(json.dumps(raw))
            err, _, _ = self.run_main("--backend", "batch", *QUICK, expect_exit=HarnessErr)
            self.assertIn("window-grid", str(err), name)
        self.assertEqual(self.fake.calls, [])
        corner_run.netlist_with_xschem.assert_not_called()

    def test_other_transient_slugs_stay_refused(self):
        for slug in ("startup", "load-regulation"):
            raw = json.loads((SIM_DIR / self.SLUG / "experiment.json").read_text())
            raw["slug"] = slug
            (self.exp_dir / "experiment.json").write_text(json.dumps(raw))
            err, _, _ = self.run_main("--backend", "batch", *QUICK, expect_exit=HarnessErr)
            self.assertIn("bounded", str(err), slug)
        # issue #336: startup itself is admitted, but only WITH its ramp
        # block — a foreign manifest under that slug refuses on the missing
        # ramp_monotonicity (it would qualify no trace condition).
        raw = json.loads((SIM_DIR / self.SLUG / "experiment.json").read_text())
        raw["slug"] = "startup"
        (self.exp_dir / "experiment.json").write_text(json.dumps(raw))
        err, _, _ = self.run_main("--backend", "batch", *QUICK, expect_exit=HarnessErr)
        self.assertIn("declares no ramp_monotonicity", str(err))
        # issue #374: dropout-vs-load is admitted only in its validated
        # cold-start shape; a foreign manifest under that slug is refused.
        raw = json.loads((SIM_DIR / self.SLUG / "experiment.json").read_text())
        raw["slug"] = "dropout-vs-load"
        (self.exp_dir / "experiment.json").write_text(json.dumps(raw))
        err, _, _ = self.run_main("--backend", "batch", *QUICK, expect_exit=HarnessErr)
        self.assertIn("validated cold-start crossing shape", str(err))
        self.assertEqual(self.fake.calls, [])

    def test_local_deck_still_uses_reset_per_leg(self):
        exp = corner_run.load_experiment(self.exp_dir)
        deck = corner_run.build_deck(exp, mock.Mock(lib_file="/x/l"), corner_run.Corner("tt", 27, 3.3), ["* b"])
        self.assertEqual(deck.splitlines().count("reset"), 6)


class TestLoadTransientBaselineGate(BatchHarness):
    """Issue #372: every COUT/ESR leg must show an in-window absolute pre-step
    output; the relative measurements alone cannot validate the baseline."""

    SLUG = "load-transient"
    NETLIST = LT_NETLIST

    def make_fake(self, **kw):
        return FakeStepKlt(self, self.pin, **kw)

    @classmethod
    def setUpClass(cls):
        cls.exp = corner_run.load_experiment(SIM_DIR / "load-transient")
        cls.base = [m for m in cls.exp.measurements if m.name.startswith("vout_pre_v__")]

    def grade_leg(self, v_pre, rel=0.0):
        """Grade one leg: baseline = v_pre; every relative measurement = rel."""
        out = {}
        for m in self.exp.measurements:
            if m.leg != "c4u7_esr10m":
                continue
            v = v_pre if m.name.startswith("vout_pre_v__") else rel
            out[m.name.split("__")[0]] = corner_run.grade_bounds(m, v)[0]
        return out

    def test_every_leg_carries_exact_inclusive_bounds(self):
        legs = [l["id"] for l in corner_run.window_legs(self.exp.raw)]
        self.assertEqual([m.leg for m in self.base], legs)
        for m in self.base:
            self.assertEqual((m.min, m.max, m.expr), (1.764, 1.836, "v_pre"))
            self.assertTrue(m.min_inclusive and m.max_inclusive)

    def test_flat_3v3_cannot_pass_though_relative_checks_do(self):
        res = self.grade_leg(3.3)
        self.assertFalse(res.pop("vout_pre_v"))
        self.assertTrue(res and all(res.values()))  # zero-deviation waveform passes every relative check

    def test_undervoltage_baseline_fails(self):
        self.assertFalse(self.grade_leg(1.0)["vout_pre_v"])

    def test_endpoints_pass_and_just_outside_fails(self):
        for v in (1.764, 1.8, 1.836):
            self.assertTrue(self.grade_leg(v)["vout_pre_v"], v)
        for v in (math.nextafter(1.764, 0), math.nextafter(1.836, 9), float("nan"), None):
            self.assertFalse(self.grade_leg(v)["vout_pre_v"], v)

    def test_local_deck_measures_v_pre_for_every_leg(self):
        deck = corner_run.build_deck(self.exp, mock.Mock(lib_file="/x/l"), corner_run.Corner("tt", 27, 3.3), ["* b"])
        n = len(self.base)
        self.assertEqual(deck.count("meas tran v_pre AVG v(vout) FROM=0.800m TO=0.999m"), n)

    def test_batch_requests_carry_per_leg_baseline_and_bounds(self):
        rc, _, _ = self.run_main("--backend", "batch", *QUICK, "--no-write")
        reqs = self.requests()
        self.assertEqual(len(reqs), 18)
        for r in reqs:
            (step,) = r["analysis_steps"]
            ms = {m["name"]: m for m in step["measurements"]}
            self.assertIn("v_pre", ms)
            self.assertEqual(ms["vout_pre_v"]["expr"], "v_pre")

    def test_failed_baseline_is_retained_in_import_and_grid_accounting(self):
        def value_of(step, name, p, t):
            if name == "vout_pre_v":
                return 3.3 if step == "c330n_esr0" else 1.8
            return 0.0  # every relative measurement "passes"

        self.fake = FakeStepKlt(self, self.pin, value_of=value_of)
        rc, out, _ = self.run_main("--backend", "batch", *QUICK, "--no-write")
        self.assertEqual(rc, 2)
        self.assertIn("overall  : FAIL", out)
        self.assertIn("vout_pre_v__c330n_esr0", out)


class TestBatchWindowGridTranslator(unittest.TestCase):
    """sim/bin/batch_window_grid.py, PDK-free."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(SIM_DIR / "bin"))
        import batch_window_grid as bwg
        cls.bwg = bwg

    def test_inline_skips_signal_arguments_numbers_and_functions(self):
        lets = {"band": "0.01*x", "m": "BAD"}
        out = self.bwg._inline("vecmax(v(band)-band)*1.0m+1e-18+abs(band)", lets)
        self.assertEqual(out, "vecmax(v(band)-(0.01*x))*1.0m+1e-18+abs((0.01*x))")

    def test_lets_inline_transitively_in_declaration_order(self):
        t = self.bwg.parse_leg_template([
            "reset", "save all", "alter c1 = {a}", "tran 1n 1u",
            "meas tran v0 AVG v(o) FROM=0 TO=1n", "let p = v0", "let q = 2*p",
        ])
        self.assertEqual(t.lets["q"], "2*(v0)")
        step = self.bwg.leg_step(t, "L1", {"a": 1e-6}, [("r", "q+p", "V")])
        self.assertEqual(step["measurements"][-1], {"name": "r", "expr": "(2*(v0))+(v0)", "unit": "V"})
        self.assertEqual(step["alter"], {"c1": 1e-6})
        self.assertEqual(step["measurements"][0]["spice"], ".meas tran v0 AVG v(o) FROM=0 TO=1n")

    def test_refusals(self):
        bad = [
            ["save all", "alter c1 = {a}", "tran 1n 1u"],
            ["reset", "save all", "tran 1n 1u"],
            ["reset", "save all", "alter c1 = 1u", "tran 1n 1u"],
            ["reset", "save all", "alter c1 = {a}", "meas tran x AVG v(o)", "tran 1n 1u"],
            ["reset", "save all", "alter c1 = {a}", "tran 1n 1u", "print v(o)"],
            ["reset", "save all", "alter c1 = {a}"],
        ]
        for lines in bad:
            with self.assertRaises(self.bwg.TranslationError, msg=lines):
                self.bwg.parse_leg_template(lines)
        t = self.bwg.parse_leg_template(["reset", "save all", "alter c1 = {a}", "tran 1n 1u"])
        with self.assertRaises(self.bwg.TranslationError):
            self.bwg.leg_step(t, "L", {}, [])


if __name__ == "__main__":
    unittest.main()
