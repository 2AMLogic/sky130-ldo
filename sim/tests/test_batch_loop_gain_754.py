"""Issue #754: the loop-gain `ac_leg_grid` adapter on the opt-in `klt sim`
batch backend.

PDK-free and headless: klt, xschem, git and the PDK are mocked by
_batch_test_harness.BatchHarness, so nothing is submitted and no ngspice runs.
The fake answers each ESR-group `analysis_steps[]` request the way klt does
(step cards reported as `<step>.<name>`, intermediates unreported, an
unreached `.meas` crossing reported `not_reached` with a null value, a
retained engine log and a finished batch job in environment.remote). OFFLINE
translation/grading checks only; they are not evidence of remote execution or
of local/fleet equivalence.
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

from _batch_test_harness import QUICK, SIM_DIR, BatchHarness, FakeKlt, corner_run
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
import batch_loop_gain as blg  # noqa: E402

SLUG = "loop-gain"

LG_NETLIST = baseline_netlist(SLUG, extra=(blg.NODESET_CARD,))


def healthy_values(p: str, t: float, vsup: float) -> dict[str, float | None]:
    """Plausible raw step-card values for one corner, ALL eighteen legs."""
    v: dict[str, float | None] = {}
    for i in range(1, blg.N_LEGS + 1):
        v[f"op{i}.vseed"] = 1.8
        v[f"ac{i}.fc"] = 2.0e5
        v[f"ac{i}.phc"] = -115.0 - i * 0.1  # PM ~ 65 deg
        v[f"ac{i}.gmdb"] = -18.0  # GM 18 dB
    v["ac1.dcg"] = 72.0
    return v


class FakeLoopGainKlt(FakeKlt):
    JOB_ID = "klt-sim-00109a"
    RUNTIME_S = 55.0
    ENGINE_VERSION = "47"
    KLT_VERSION = "0.9.3.dev4220+g01d19126ca02"
    CORNER_ID = "{p}/novdd/{t:g}C"
    ERROR_CODE = "step_failed"
    REMOTE_STATE = True
    CORNER_COUNT = False

    def __init__(self, test, pin, values_of=None, log_text=None, **kw):
        super().__init__(test, pin, **kw)
        self.values_of = values_of or healthy_values
        self.log_text = log_text

    def check_request(self, req):
        self.test.assertNotIn("analysis", req)
        self.test.assertNotIn("measurements", req)  # graded locally, never by klt

    def prepare(self, req):
        vsup = float(Path(req["netlist"]).read_text().splitlines()[0].split("=")[1])
        return req["analysis_steps"], vsup

    def engine_log(self, p, t, ctx):
        return self.log_text or f"ac sweep {p} {t}\n"

    def corner(self, p, t, ctx, log_path):
        steps, vsup = ctx
        vals = self.values_of(p, t, vsup)
        ok = vals is not None
        meas = []
        for step in steps:
            for m in step["measurements"]:
                if m.get("intermediate"):
                    continue
                name = f"{step['name']}.{m['name']}"
                if not ok:
                    continue
                value = vals.get(name)
                if value is None:
                    meas.append({"name": name, "value": None, "status": "not_reached", "severity": "info"})
                else:
                    meas.append({"name": name, "value": value, "status": "pass"})
        return ok, meas, {}


class LoopGainHarness(BatchHarness):
    SLUG = SLUG
    NETLIST = LG_NETLIST
    REFUSAL_TEXT = "no longer has the validated ac-leg-grid shape"
    NETLIST_REFUSAL_TEXT = "netlist is not the validated ac-leg-grid baseline"

    def make_fake(self, **kw):
        return FakeLoopGainKlt(self, self.pin, **kw)


def deck_of(edit):
    raw = json.loads(json.dumps(manifest(SLUG)))
    edit(raw)
    return raw


class TestLoopGainAdapter(
    EndpointShapeGate, NetlistGate, SiblingBenchGate, BackendContract, RecordProvenance, LoopGainHarness
):
    FIRST_CARD = "vseed"
    DEFAULT_VALUES = staticmethod(healthy_values)

    # -- the translation -----------------------------------------------------
    def test_parse_deck_replays_the_eighteen_legs_into_three_esr_groups(self):
        raw = manifest(SLUG)
        legs = blg.parse_deck(raw["deck"]["analyses"], raw["ac_leg_grid"])
        self.assertEqual(len(legs), 18)
        self.assertEqual([l.group for l in legs], ["esr10m"] * 6 + ["esr500m"] * 6 + ["esr0"] * 6)
        self.assertEqual([l.id for l in legs], [g["id"] for g in raw["ac_leg_grid"]["legs"]])
        leg13 = legs[12]
        self.assertEqual((leg13.cout_f, leg13.esr_ohm, leg13.rload_ohm), (4.7e-6, 0.0, 36.0))
        self.assertEqual(legs[2].rload_ohm, 1e12)  # the 0 mA leg
        self.assertEqual(legs[1].rload_ohm, 1800.0)

    def test_request_is_twelve_steps_per_esr_group_with_explicit_alters(self):
        rc, _, _ = self.quick()
        self.assertEqual(rc, 0)
        reqs = self.requests()
        self.assertEqual(len(reqs), 9)  # 3 quick points x 3 ESR groups
        first = reqs[:3]
        for req, (key, _e, lit) in zip(first, blg.ESR_GROUPS):
            self.assertEqual(len(req["analysis_steps"]), 12)
            self.assertEqual(req["options"]["ngspice_init"][-1], "set units=degrees")
            self.assertEqual(req["options"]["ngspice_init"][:-1], corner_run.spiceinit_lines())
            net = Path(req["netlist"]).read_text().splitlines()
            self.assertEqual([l for l in net if l.startswith("HESR")], [f"HESR VESRS 0 VESRSENSE {lit}"])
            self.assertTrue(key in Path(req["netlist"]).name)
            for s in req["analysis_steps"][::2]:
                self.assertEqual(s["analysis"], {"kind": "op", "args": ""})
                self.assertEqual(set(s["alter"]), {"COUT", "RLOAD"})
        esr0 = first[2]["analysis_steps"]
        self.assertEqual(esr0[0]["name"], "op13")
        self.assertEqual(esr0[0]["alter"], {"COUT": 4.7e-6, "RLOAD": 36.0})  # self-contained group
        self.assertEqual(esr0[1]["analysis"], {"kind": "ac", "args": "dec 30 1e-2 1e9"})
        cards = {m["name"]: m for m in esr0[1]["measurements"]}
        for c in ("fc", "phc", "gmdb"):
            self.assertEqual(cards[c]["on_unreached"], "null")
        self.assertNotIn("dcg", cards)  # leg 1 only
        ac1 = {m["name"]: m for m in first[0]["analysis_steps"][1]["measurements"]}
        self.assertEqual(ac1["dcg"]["expr"], "lgdb[0]")
        # the zero-ESR group carries the exact CCVS short, never a resistor
        self.assertNotIn("RESR", Path(first[2]["netlist"]).read_text())

    def test_emitted_ac_vectors_and_crossing_cards_are_the_committed_decks_own(self):
        # #1025: what each `ac<i>` step asks the fleet for, read back as deck
        # text, must be the committed deck's own lines for that leg. The
        # reference is the manifest, never the adapter's constants, so a change
        # to the emitted side alone fails here even while the deck is admitted.
        deck_legs: list[list[str]] = []
        in_ac = False
        for line in manifest(SLUG)["deck"]["analyses"]:
            if line.startswith("*"):
                continue
            if line.startswith("ac "):
                deck_legs.append([])
                in_ac = True
            elif line == "op" or line.startswith("alter "):
                in_ac = False
            elif in_ac:
                deck_legs[-1].append(line)
        self.assertEqual(len(deck_legs), blg.N_LEGS)
        rc, _, _ = self.quick()
        self.assertEqual(rc, 0)
        seen = set()
        for req in self.requests():
            for step in req["analysis_steps"][1::2]:
                self.assertEqual(step["analysis"]["kind"], "ac")
                emitted = []
                for m in step["measurements"]:
                    if "spice" in m:
                        self.assertTrue(m["spice"].startswith("."), m)
                        emitted.append(m["spice"][1:])
                    else:
                        emitted.append(f"let {m['name']} = {m['expr']}")
                leg = int(step["name"].removeprefix("ac"))
                self.assertEqual(emitted, deck_legs[leg - 1], step["name"])
                seen.add(leg)
        self.assertEqual(seen, set(range(1, blg.N_LEGS + 1)))

    def test_expected_results_are_read_from_the_steps_that_were_sent(self):
        # #1089: which results a response must carry, which of them may be
        # null, and what a graded expression may reference all come from the
        # emitted steps. The references are the request JSON the fake received,
        # spelled-out card names and the manifest's own expressions -- never
        # the adapter's constants.
        rc, _, _ = self.quick()
        self.assertEqual(rc, 0)
        reported: set[str] = set()
        starts = []
        for req in self.requests():
            start = int(req["analysis_steps"][0]["name"].removeprefix("op"))
            starts.append(start)
            want: dict[str, bool] = {}
            for i in range(start, start + blg.LEGS_PER_GROUP):
                want[f"op{i}.vseed"] = False
                want.update({f"ac{i}.fc": True, f"ac{i}.phc": True, f"ac{i}.gmdb": True})
                if i == 1:
                    want["ac1.dcg"] = False
            cards = blg.response_cards(req["analysis_steps"])
            self.assertEqual(list(cards.items()), list(want.items()), start)  # ordered
            reported |= set(cards)
        self.assertEqual(sorted(starts), [1] * 3 + [7] * 3 + [13] * 3)  # 3 quick points x 3 groups
        raw = manifest(SLUG)
        legs = blg.parse_deck(raw["deck"]["analyses"], raw["ac_leg_grid"])
        self.assertEqual(blg.card_refs(legs), reported)
        self.assertEqual(len(reported), 4 * blg.N_LEGS + 1)
        graded = {ref for m in raw["measurements"] for ref in re.findall(r"(?:op|ac)\d+\.\w+", m["expr"])}
        self.assertEqual(len(graded), 56)
        self.assertLessEqual(graded, reported)
        # the #757 paired reader's crossing-card names are the deck's own three
        self.assertEqual(blg.UNREACHABLE, ("fc", "phc", "gmdb"))

    def test_full_matrix_is_nine_requests_covering_45_points(self):
        self.fake = self.make_fake()
        rc, _, _ = self.run_main("--backend", "batch", "--no-write")
        self.assertEqual(rc, 0)
        reqs = self.requests()
        self.assertEqual(len(reqs), 9)
        self.assertEqual(sum(len(r["corners"]["process"]) * len(r["corners"]["temperature_c"])
                             for r in reqs), 3 * 3 * 15)

    # -- grading ----------------------------------------------------------------
    def checks(self, out_rec):
        return {m["name"]: m for m in out_rec["corners"][0]["measurements"]}

    def test_record_grades_all_56_measurements_and_passes(self):
        _, rec = self.run_and_load_record()
        ex = rec["execution"]
        self.assertEqual(len(ex["requests"]), 9)
        self.assertEqual(ex["adapter"]["name"], "loop-gain-ac-leg-grid")
        self.assertEqual(ex["adapter"]["issue"], 754)
        for c in rec["corners"]:
            self.assertEqual(len(c["klt_request"]), 3)

    def boundary(self, name_value):
        def values(p, t, vsup):
            v = healthy_values(p, t, vsup)
            v.update(name_value)
            return v
        return values

    def run_values(self, values_of):
        self.fake = self.make_fake(values_of=values_of)
        rc, out, err = self.run_main("--backend", "batch", *QUICK)
        (path,) = self.records()
        return rc, json.loads(path.read_text())

    def test_bounds_are_strict_at_equality(self):
        # PM = 45.0, GM = 10.0 and the vout_seed window ends all PASS ...
        rc, rec = self.run_values(self.boundary({
            "ac4.phc": -135.0, "ac4.gmdb": -10.0, "op1.vseed": 1.62, "op2.vseed": 1.98}))
        self.assertEqual(rc, 0)
        # ... and a hair outside FAILS
        for edit in ({"ac4.phc": -135.0001}, {"ac4.gmdb": -9.9999},
                     {"op1.vseed": 1.6199}, {"op2.vseed": 1.9801}):
            self.setUp_fresh()
            rc, rec = self.run_values(self.boundary(edit))
            self.assertEqual(rc, 2, edit)
            self.assertFalse(rec["corners"][0]["pass"], edit)

    def setUp_fresh(self):
        for f in self.records():
            f.unlink()

    def test_unreached_crossing_grades_fail_never_pass_and_keeps_other_legs(self):
        def values(p, t, vsup):
            v = healthy_values(p, t, vsup)
            v["ac8.gmdb"] = None  # leg 8 never crosses -180 deg
            return v
        rc, rec = self.run_values(values)
        self.assertEqual(rc, 2)
        c = rec["corners"][0]
        by = {m["name"]: m for m in c["measurements"]}
        self.assertFalse(by["gm_c033_esr500m_1ma_db"]["pass"])
        self.assertIsNone(by["gm_c033_esr500m_1ma_db"]["value"])
        self.assertTrue(by["pm_c033_esr500m_1ma_deg"]["pass"])  # the rest still graded
        self.assertEqual(c["batch_reasons"], [])  # a missing crossing is not a corner error
        self.assertEqual(sum(1 for m in c["measurements"] if not m["pass"]), 1)

    def test_null_result_is_accepted_only_where_the_emitted_card_allows_it(self):
        # #1089: the decoder takes each result's null policy from the steps it
        # is given, card by card; it keeps no list of its own.
        raw = manifest(SLUG)
        legs = blg.parse_deck(raw["deck"]["analyses"], raw["ac_leg_grid"])
        steps = blg.group_steps(legs, "esr10m")

        def decode(steps, unreached):
            cards = blg.response_cards(steps)
            response = [
                {"name": n, "value": None, "status": "not_reached", "severity": "info"}
                if n == unreached else {"name": n, "value": 1.0, "status": "pass"}
                for n in cards
            ]
            values, reasons = blg.extract_values(cards, response)
            self.assertIsNone(values[unreached])  # never a value, whatever the policy
            self.assertEqual(sum(v is None for v in values.values()), 1)
            return reasons

        def gmdb_of(steps):
            (card,) = [m for m in steps[1]["measurements"] if m["name"] == "gmdb"]
            return card

        self.assertEqual(steps[1]["name"], "ac1")
        self.assertEqual(decode(steps, "ac1.gmdb"), [])
        refused = ["result 'ac1.gmdb' value is missing or non-finite (None)"]
        for policy in (None, "error"):
            with self.subTest(on_unreached=policy):
                strict = json.loads(json.dumps(steps))
                if policy is None:
                    del gmdb_of(strict)["on_unreached"]
                else:
                    gmdb_of(strict)["on_unreached"] = policy
                self.assertEqual(decode(strict, "ac1.gmdb"), refused)
                self.assertEqual(decode(strict, "ac1.phc"), [])  # the step's other cards keep theirs
                self.assertEqual(decode(strict, "ac2.gmdb"), [])  # and so does the next leg's gmdb
        # a required result is never nullable
        for name in ("op1.vseed", "ac1.dcg"):
            with self.subTest(name):
                self.assertEqual(
                    decode(steps, name), [f"result {name!r} value is missing or non-finite (None)"])

    def test_required_result_reported_not_reached_is_a_missing_value_reason(self):
        for name, group in (("op8.vseed", "esr500m"), ("ac1.dcg", "esr10m")):
            with self.subTest(name):
                self.setUp_fresh()
                rc, rec = self.run_values(self.boundary({name: None}))
                self.assertEqual(rc, 2)
                c = rec["corners"][0]
                self.assertFalse(c["pass"])
                self.assertEqual(
                    c["batch_reasons"],
                    [f"[{group}] result {name!r} value is missing or non-finite (None)"])

    def test_unreached_crossing_is_a_reason_once_its_card_is_not_sent_nullable(self):
        # The same `not_reached` null that is a plain measurement FAIL above
        # becomes a corner reason when the request stops asking for it as
        # nullable: the grader follows what was sent.
        real = blg.group_steps

        def gmdb8_required(legs, key):
            steps = real(legs, key)
            for step in steps:
                if step["name"] == "ac8":
                    for m in step["measurements"]:
                        if m["name"] == "gmdb":
                            del m["on_unreached"]
            return steps

        with mock.patch.object(blg, "group_steps", side_effect=gmdb8_required):
            rc, rec = self.run_values(self.boundary({"ac8.gmdb": None}))
        self.assertEqual(rc, 2)
        sent = [m for req in self.requests() for s in req["analysis_steps"] if s["name"] == "ac8"
                for m in s["measurements"] if "spice" in m]
        self.assertEqual([(m["name"], m.get("on_unreached")) for m in sent],
                         [("fc", "null"), ("phc", "null"), ("gmdb", None)] * 3)
        c = rec["corners"][0]
        self.assertFalse(c["pass"])
        self.assertEqual(
            c["batch_reasons"], ["[esr500m] result 'ac8.gmdb' value is missing or non-finite (None)"])
        by = {m["name"]: m for m in c["measurements"]}
        self.assertIsNone(by["gm_c033_esr500m_1ma_db"]["value"])
        self.assertTrue(by["pm_c033_esr500m_1ma_deg"]["pass"])  # the rest still graded

    def test_missing_result_and_unrequested_result_cannot_pass(self):
        def drop_leg(resp, req):
            if req["analysis_steps"][0]["name"] == "op7":
                resp["corners"][0]["measurements"] = [
                    m for m in resp["corners"][0]["measurements"] if not m["name"].startswith("ac9.")]
        rc, out, err = self.quick(mutate=drop_leg)
        self.assertEqual(rc, 2)
        self.assertIn("reported 0 time(s)", err)

        def extra(resp, req):
            resp["corners"][0]["measurements"].append(
                {"name": "ac1.lgdb", "value": 1.0, "status": "pass"})
        rc, out, err = self.quick(mutate=extra)
        self.assertEqual(rc, 2)
        self.assertIn("is not one the request asked for", err)

    def test_corner_with_a_missing_esr_group_cannot_pass(self):
        exp = corner_run.load_experiment(self.exp_dir)
        from _batch_backend import finalize_ac_grid_results
        corner = corner_run.Corner("tt", 27.0, 3.3)
        values = healthy_values("tt", 27.0, 3.3)
        part = lambda g: {"corner": corner, "group": g, "values": values, "reasons": [],
                          "solver_diagnostic": None, "elapsed_s": 1.0, "klt_request": g,
                          "klt_corner_id": "c", "klt_status": "pass"}
        ok = finalize_ac_grid_results(exp, [corner], {corner.id: [part(g) for g in blg.GROUP_KEYS]}, 60)
        self.assertTrue(ok[0]["pass"])
        short = finalize_ac_grid_results(exp, [corner], {corner.id: [part("esr10m"), part("esr0")]}, 60)
        self.assertFalse(short[0]["pass"])
        self.assertTrue(any("esr500m" in r for r in short[0]["batch_reasons"]))
        dup = finalize_ac_grid_results(
            exp, [corner], {corner.id: [part(g) for g in blg.GROUP_KEYS] + [part("esr0")]}, 60)
        self.assertFalse(dup[0]["pass"])

    # -- refusals -----------------------------------------------------------------
    def test_deck_shape_refusals(self):
        edits = (
            lambda a: [x.replace("ac dec 30 1e-2 1e9", "ac dec 10 1e-2 1e9") for x in a],
            lambda a: [x for x in a if x != "set units=degrees"],
            lambda a: [x for x in a if x != "let dcg = lgdb[0]"],
            lambda a: [x.replace("alter hesr gain = 500m", "alter hesr gain = 400m") for x in a],
            lambda a: [x.replace("alter rload = 1.8k", "alter rload = 2k") for x in a],
            # unsupported suffix still raises this adapter's own error (#769)
            lambda a: [x.replace("alter rload = 1.8k", "alter rload = 1.8q") for x in a],
            lambda a: a + ["alter rload = 36"],
            lambda a: [x.replace("meas ac phc find lgph when lgdb=0 cross=1",
                                 "meas ac phc find lgph when lgdb=0 cross=2") for x in a],
        )
        for edit in edits:
            raw = deck_of(lambda r, edit=edit: r["deck"].update(analyses=edit(r["deck"]["analyses"])))
            with self.assertRaises(blg.LoopGainTranslationError):
                blg.parse_deck(raw["deck"]["analyses"], raw["ac_leg_grid"])

    def test_unsupported_suffix_refused_by_the_number_parser_itself(self):
        # #778: the deck-shape `1.8q` edit above can be caught by the pinned-value
        # check instead of the suffix grammar if `q` ever joins _SCALE; this
        # case fails under that widening on its own, whichever check wins there.
        with self.assertRaisesRegex(blg.LoopGainTranslationError,
                                    r"unsupported alter value '1\.8q'"):
            blg._num("1.8q")

    def test_ac_leg_grid_drift_refused_even_though_digests_do_not_cover_it(self):
        def edit(raw):
            raw["ac_leg_grid"]["legs"][3]["cout_f"] = 2.2e-6
        self.refused(edit)

    def test_measurement_expression_edit_refused(self):
        self.refused(lambda raw: raw["measurements"][0].update(expr="170 + ac1.phc"))

    def test_deck_edit_refused_before_submission(self):
        self.refused(lambda raw: raw["deck"]["analyses"].__setitem__(
            self.find(raw, "ac dec", 4), "ac dec 31 1e-2 1e9"))

    def test_netlist_refusals_before_submission(self):
        cases = {
            "seed absent": ([ln for ln in LG_NETLIST.splitlines() if not ln.startswith(".nodeset")],
                            "pinned card"),
            "seed edited": ([ln.replace("=0.6", "=0.7") if ln.startswith(".nodeset") else ln
                             for ln in LG_NETLIST.splitlines()], "is not allowed in an AC leg-grid request"),
            "hesr changed": ([ln.replace("VESRSENSE 10m", "VESRSENSE 20m") for ln in LG_NETLIST.splitlines()],
                             "stimulus element HESR"),
            "hesr duplicated": (LG_NETLIST.splitlines() + ["HESR VESRS 0 VESRSENSE 10m"],
                                "stimulus element HESR"),
            "cout changed": ([ln.replace("0.33u", "1u") for ln in LG_NETLIST.splitlines()],
                             "stimulus element COUT"),
        }
        for name, (lines, why) in cases.items():
            with self.subTest(name):
                self.refused_netlist("\n".join(lines) + "\n", why)

    def test_dry_run_prints_the_nine_requests(self):
        self.fake = self.make_fake()
        rc, out, _ = self.run_main("--backend", "batch", "--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("batch (9 klt sim request(s))", out)
        self.assertIn("HESR VESRS 0 VESRSENSE 0", out)
        self.assertEqual(self.klt_calls(), [])


if __name__ == "__main__":
    unittest.main()
