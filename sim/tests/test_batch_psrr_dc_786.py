"""Issue #786: the psrr-dc chained-steps adapter on the opt-in `klt sim` batch backend.

PDK-free and headless: klt, xschem, git and the PDK are mocked by
_batch_test_harness.BatchHarness, so nothing is submitted and no ngspice runs.
The fake answers each four-step request the way klt's `analysis_steps[]`
runner is assumed to (step `expr` measurements reported as `<step>.<name>`,
the request's top-level `meas_<name>` rows evaluated over them). The step
`expr` form (`-vdb(vout)[0]` over an `ac` step) is inferred from the
loop-gain (#754) precedent: OFFLINE translation/grading checks only, not
evidence of remote execution or of local/fleet equivalence.
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

from _batch_test_harness import SIM_DIR, BatchHarness, FakeChainedKlt, HarnessErr
from _endpoint_adapter_contract import (
    BackendContract,
    EndpointShapeGate,
    NetlistGate,
    RecordProvenance,
    SiblingBenchGate,
    baseline_netlist,
    manifest,
)

sys.path.insert(0, str(SIM_DIR / "bin"))
import _batch_normalize  # noqa: E402
import batch_psrr_dc as bpd  # noqa: E402

SLUG = "psrr-dc"

PSRR_NETLIST = baseline_netlist(SLUG, extra=("CDIR VOUT 0 0", bpd.NODESET_CARD))

# the six distinct readings, keyed by the step result the fake reports
SEED1, P1K_1MA, P100K_1MA = "op1.vout_seed_1ma_v", "ac1.psrr_1khz_1ma_db", "ac1.psrr_100khz_1ma_db"
SEED2, P1K_50MA, P100K_50MA = "op2.vout_seed_50ma_v", "ac2.psrr_1khz_50ma_db", "ac2.psrr_100khz_50ma_db"


def healthy_values(p: str, t: float, vsup: float) -> dict[str, float]:
    return {SEED1: 1.8001, P1K_1MA: 71.0, P100K_1MA: 41.0,
            SEED2: 1.7982, P1K_50MA: 62.0, P100K_50MA: 23.0}


# the two-corner subset the issue #808 regression runs: both temperatures of
# one supply group, so both points travel in ONE klt response
TWO_POINT = ("--process", "tt", "--temp", "27,125", "--supply", "3.30",
             "--subset-reason", "fixture", "--no-write")


def _corner_verdicts(out: str) -> dict[str, str]:
    """The per-corner verdict lines the CLI prints ({corner id: PASS/FAIL})."""
    verdicts: dict[str, str] = {}
    for ln in out.splitlines():
        m = re.match(r"\[\s*\d+/\s*\d+\]\s+(\S+)\s+(PASS|FAIL)", ln)
        if m:
            verdicts[m.group(1)] = m.group(2)
    return verdicts


class PsrrHarness(BatchHarness):
    SLUG = SLUG
    NETLIST = PSRR_NETLIST
    REFUSAL_TEXT = "no longer has the validated chained-steps shape"
    NETLIST_REFUSAL_TEXT = "netlist is not the validated chained-steps baseline"
    HEALTHY_VALUES = staticmethod(healthy_values)

    def make_fake(self, values_of=None, **kw):
        return FakeChainedKlt(
            self, self.pin, expected_steps=["op1", "ac1", "op2", "ac2"],
            values_of=values_of or healthy_values, job_id="klt-sim-786001", runtime_s=55.0, **kw,
        )


class TestPsrrDcAdapter(
    EndpointShapeGate, NetlistGate, SiblingBenchGate, BackendContract, RecordProvenance, PsrrHarness
):
    FIRST_CARD = "psrr_1khz_1ma_db"
    DEFAULT_VALUES = staticmethod(lambda p, t, vsup=3.3: healthy_values(p, t, vsup))

    # -- the translation -----------------------------------------------------
    def test_parse_deck_translates_the_four_steps(self):
        legs = bpd.parse_deck(manifest(SLUG)["deck"]["analyses"])
        self.assertEqual([(l.step_name, l.kind, l.analysis_args) for l in legs],
                         [("op1", "op", ""), ("ac1", "ac", "lin 3 1e3 1e5"),
                          ("op2", "op", ""), ("ac2", "ac", "lin 3 1e3 1e5")])
        self.assertEqual([l.alters for l in legs], [[], [], [("rload", 36.0)], []])

    def test_request_matches_the_reference_deck(self):
        rc, _, _ = self.quick()
        self.assertEqual(rc, 0)
        req = self.requests()[0]
        steps = {s["name"]: s for s in req["analysis_steps"]}
        self.assertNotIn("analysis", req)
        self.assertNotIn("alter", steps["op1"])
        self.assertNotIn("alter", steps["ac1"])
        self.assertEqual(steps["op2"]["alter"], {"rload": 36.0})
        self.assertEqual(steps["ac1"]["analysis"], {"kind": "ac", "args": "lin 3 1e3 1e5"})
        self.assertEqual(steps["ac2"]["analysis"], {"kind": "ac", "args": "lin 3 1e3 1e5"})
        self.assertEqual(steps["op1"]["measurements"],
                         [{"name": "vout_seed_1ma_v", "expr": "v(vout)", "unit": "V"}])
        self.assertEqual(steps["op2"]["measurements"],
                         [{"name": "vout_seed_50ma_v", "expr": "v(vout)", "unit": "V"}])
        for ac, load in (("ac1", "1ma"), ("ac2", "50ma")):
            self.assertEqual(steps[ac]["measurements"], [
                {"name": f"psrr_1khz_{load}_db", "expr": "-vdb(vout)[0]", "unit": "dB"},
                {"name": f"psrr_100khz_{load}_db", "expr": "-vdb(vout)[2]", "unit": "dB"}])
        derived = {m["name"]: m["expr"] for m in req["measurements"]}
        self.assertEqual(len(derived), 6)
        self.assertEqual(derived["meas_psrr_100khz_50ma_db"], "ac2.psrr_100khz_50ma_db")
        self.assertEqual(derived["meas_vout_seed_1ma_v"], "op1.vout_seed_1ma_v")
        # the seed and the stimulus travel in the netlist, verbatim
        net = Path(req["netlist"]).read_text()
        self.assertIn(bpd.NODESET_CARD, net)
        self.assertIn("VVIN VIN 0 DC 'vsup' AC 1", net)

    def test_full_matrix_is_three_supply_groups_covering_45_corners(self):
        self.fake = self.make_fake()
        rc, _, _ = self.run_main("--backend", "batch", "--no-write")
        self.assertEqual(rc, 0)
        reqs = self.requests()
        self.assertEqual(len(reqs), 3)
        self.assertEqual(sum(len(r["corners"]["process"]) * len(r["corners"]["temperature_c"])
                             for r in reqs), 45)
        for req in reqs:
            self.assertEqual(len(req["analysis_steps"]), 4)
            self.assertEqual(len(req["measurements"]), 6)

    # -- grading ----------------------------------------------------------------
    def test_healthy_values_pass_and_report_distinct_readings(self):
        rec_path, rec = self.run_and_load_record()
        for c in rec["corners"]:
            vals = {m["name"]: m["value"] for m in c["measurements"]}
            self.assertEqual(vals["psrr_1khz_1ma_db"], 71.0)
            self.assertEqual(vals["psrr_100khz_1ma_db"], 41.0)
            self.assertEqual(vals["psrr_1khz_50ma_db"], 62.0)
            self.assertEqual(vals["psrr_100khz_50ma_db"], 23.0)
            self.assertEqual(vals["vout_seed_1ma_v"], 1.8001)
            self.assertEqual(vals["vout_seed_50ma_v"], 1.7982)
            self.assertTrue(c["pass"])

    def test_strict_bounds_per_load_and_frequency(self):
        for key, bound in ((P1K_1MA, 50.0), (P1K_50MA, 50.0), (P100K_1MA, 20.0), (P100K_50MA, 20.0)):
            rc, out, _ = self.graded(**{key: bound})
            self.assertEqual(rc, 2, key)  # exactly at the bound fails (strict)
            self.assertIn("FAIL", out)
            rc, _, _ = self.graded(**{key: bound + 0.001})
            self.assertEqual(rc, 0, key)

    def test_a_swapped_reading_is_detected(self):
        # 100 kHz reading below its 20 dB bound while 1 kHz is huge: only the
        # right (load, frequency) pairing fails
        rc, _, _ = self.graded(**{P100K_50MA: 19.0, P1K_50MA: 90.0})
        self.assertEqual(rc, 2)

    def test_seed_voltages_are_reported_without_a_bound(self):
        rc, _, _ = self.graded(**{SEED1: 0.0, SEED2: 3.6})
        self.assertEqual(rc, 0)

    def test_missing_or_nonfinite_reading_at_either_load_cannot_pass(self):
        for key in (P1K_1MA, P100K_1MA, SEED1, P1K_50MA, P100K_50MA, SEED2):
            def missing(p, t, vsup, key=key):
                v = healthy_values(p, t, vsup)
                v.pop(key)
                return v
            rc, out, _ = self.quick(values_of=missing)
            self.assertEqual(rc, 2, key)
            self.assertIn("FAIL", out)
            for bad in (float("nan"), float("inf")):
                rc, _, _ = self.graded(**{key: bad})
                self.assertEqual(rc, 2, (key, bad))

    # -- issue #808: a corner's diagnostics follow its validated pairing ------
    def test_a_corner_error_fails_only_that_corner_without_worker_ids(self):
        # The chained grader indexed the response by the worker's optional
        # `corner_id`: with two corners sharing an id (or both omitting it)
        # every corner graded against whichever raw entry came last, so a real
        # corner error was lost. The validated process/temperature pairing
        # (sim/bin/_batch_backend.py, `_index_response_corners`) keeps each
        # corner's diagnostics with its own measurements, whatever the worker
        # ids say and in either response order.
        def err_27c(resp, req):
            for c in resp["corners"]:
                if c["temperature_c"] == 27:
                    c["diagnostics"] = [
                        {"severity": "error", "code": "measurement", "message": "injected error"}]

        def strip_ids(resp, req):
            for c in resp["corners"]:
                c.pop("corner_id", None)

        def repeat_id(resp, req):
            for c in resp["corners"]:
                c["corner_id"] = "tt/novdd/shared"

        def two_point(mutate=None):
            self.fake = self.make_fake(mutate=mutate)
            return self.run_main("--backend", "batch", *TWO_POINT)

        rc, out, _ = two_point()  # healthy control: distinct ids, no error
        self.assertEqual(rc, 0, out)
        self.assertEqual(_corner_verdicts(out),
                         {"tt_27c_3.30v": "PASS", "tt_125c_3.30v": "PASS"})
        for mangle in (lambda r, q: None, strip_ids, repeat_id):
            for order in ("as-built", "reversed"):
                def mutate(resp, req, mangle=mangle, order=order):
                    mangle(resp, req)
                    err_27c(resp, req)
                    if order == "reversed":
                        resp["corners"].reverse()
                rc, out, err = two_point(mutate)
                self.assertEqual(rc, 2, (mangle, order, out))
                self.assertEqual(_corner_verdicts(out),
                                 {"tt_27c_3.30v": "FAIL", "tt_125c_3.30v": "PASS"},
                                 (mangle, order))
                self.assertIn("klt diagnostic", err)

    # -- issue #1052: the gated index is the one the grader reads ---------------
    def test_one_response_is_indexed_once(self):
        # The completion gate at entry already matched the response's corners
        # to the request's points; the grader then matched them a second time
        # before grading. The two-point fixture travels in ONE klt response,
        # so the indexer runs exactly once for it, and the verdicts still
        # come out in request point order whichever way the response lists
        # its corners.
        real = _batch_normalize._index_response_corners
        for order in ("as-built", "reversed"):
            def mutate(resp, req, order=order):
                if order == "reversed":
                    resp["corners"].reverse()
            with mock.patch.object(
                _batch_normalize, "_index_response_corners", wraps=real
            ) as indexer:
                self.fake = self.make_fake(mutate=mutate)
                rc, out, _ = self.run_main("--backend", "batch", *TWO_POINT)
            self.assertEqual(rc, 0, out)
            self.assertEqual(len(self.requests()), 1, order)
            self.assertEqual(indexer.call_count, 1, order)
            self.assertEqual(_corner_verdicts(out),
                             {"tt_27c_3.30v": "PASS", "tt_125c_3.30v": "PASS"}, order)
            self.assertEqual(list(_corner_verdicts(out)),
                             ["tt_27c_3.30v", "tt_125c_3.30v"], order)

    def test_structural_refusals_keep_their_reason_and_gate_order(self):
        # The refusals stay the gate's own, in its order: the remote job's
        # completion is judged before any corner is looked at (a running job
        # carrying a malformed entry refuses as running), then the malformed /
        # unexpected / duplicate / missing-corner checks, each with its message.
        for name, mutate, reason in (
            ("malformed", lambda r, q: r["corners"][0].pop("status"),
             "malformed corner entry #0 in response"),
            ("unexpected", lambda r, q: r["corners"][0].update(process="ss"),
             "unexpected corner ('ss', 27.0) in response"),
            ("duplicate", lambda r, q: r["corners"].append(dict(r["corners"][0])),
             "duplicate corner ('tt', 27.0) in response"),
            ("missing", lambda r, q: r["corners"].pop(),
             "response is missing corner(s) [('tt', 125.0)]"),
        ):
            self.fake = self.make_fake(mutate=mutate)
            err, _, _ = self.run_main("--backend", "batch", *TWO_POINT, expect_exit=HarnessErr)
            self.assertIn(reason, str(err), name)
            self.assertNotIn("is not a completed run", str(err), name)

        def running_and_malformed(resp, req):
            resp["environment"]["remote"].update(state="running", exit_code="")
            resp["corners"][0].pop("status")

        self.fake = self.make_fake(mutate=running_and_malformed)
        err, _, _ = self.run_main("--backend", "batch", *TWO_POINT, expect_exit=HarnessErr)
        self.assertIn("is not a completed run", str(err))
        self.assertNotIn("malformed corner entry", str(err))

    # -- refusals -----------------------------------------------------------------
    def test_deck_shape_refusals(self):
        for edit in (
            lambda a: [x.replace("ac lin 3 1e3 1e5", "ac lin 2 1e3 1e5") for x in a],
            lambda a: [x.replace("alter rload = 36", "alter rload = 40") for x in a],
            lambda a: [x.replace("-vdb(vout)[2]", "-vdb(vout)[1]") for x in a],
            lambda a: [x for x in a if x != "alter rload = 36"],
            lambda a: a + ["op"],
            lambda a: [x for x in a if not x.startswith("let vseed")],
        ):
            raw = json.loads(json.dumps(manifest(SLUG)))
            raw["deck"]["analyses"] = edit(raw["deck"]["analyses"])
            with self.assertRaises(bpd.PsrrDcTranslationError):
                bpd.parse_deck(raw["deck"]["analyses"])

    def test_untranslatable_measurement_expression_is_refused(self):
        legs = bpd.parse_deck(manifest(SLUG)["deck"]["analyses"])
        for expr in ("ac1.p1k+ac2.p1k", "ac3.p1k", "ac1.nope", "op1.p1k"):
            with self.assertRaises(bpd.PsrrDcTranslationError):
                bpd.check_measurements(legs, [("m", expr, "dB")])

    def test_changed_manifest_sections_refused_before_submission(self):
        self.refused(lambda raw: raw["deck"]["analyses"].__setitem__(
            self.find(raw, "ac lin"), "ac lin 3 1e3 2e5"))
        self.refused(lambda raw: raw["deck"]["analyses"].__setitem__(
            self.find(raw, "alter rload"), "alter rload = 40"))
        self.refused(lambda raw: raw["measurements"][0].update(min=40))
        self.refused(lambda raw: raw["measurements"][0].update(expr="ac2.p1k"))

    def test_stimulus_and_seed_changes_refused_before_submission(self):
        for old, new in (("VVIN VIN 0 DC 'vsup' AC 1", "VVIN VIN 0 DC 'vsup' AC 2"),
                         ("VEN EN 0 'vsup'", "VEN EN 0 'vsup' AC 1"),
                         ("VVREF VREF 0 1.2", "VVREF VREF 0 1.1"),
                         ("COUT VOUT VESR 1u m=1", "COUT VOUT VESR 2u m=1"),
                         ("RESR VESR 0 10m m=1", "RESR VESR 0 20m m=1"),
                         ("RLOAD VOUT 0 1.8k m=1", "RLOAD VOUT 0 1k m=1"),
                         (bpd.NODESET_CARD, ".nodeset v(VOUT)=1.8 v(xldo.FB)=1.2"),
                         (bpd.NODESET_CARD, "")):
            with self.subTest(old=old):
                self.refused_netlist(PSRR_NETLIST.replace(old, new))

    # -- provenance ------------------------------------------------------------
    def test_record_carries_batch_provenance_and_every_result(self):
        _, rec = self.run_and_load_record()
        self.assertEqual(len(rec["execution"]["requests"]), 3)


if __name__ == "__main__":
    unittest.main()
