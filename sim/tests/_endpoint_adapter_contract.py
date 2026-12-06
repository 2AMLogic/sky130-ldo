"""Shared contract scaffolding for the `klt sim` batch endpoint-adapter tests
(issue #587).

One definition per contract property. The three adapter test files
(`test_batch_dropout_374.py`, `test_batch_line_regulation_379.py`,
`test_batch_load_regulation_381.py`) each carried their own byte-identical copy
of the LDO baseline netlist, the manifest-shape-gate helpers, the two renewal
tripwires and the batch-backend response contract; a change to any of them had
to be made two or three times and could silently be made once. The tripwires in
particular exist to fail when an adapter drifts, so a stale copy is exactly the
failure they are meant to catch. The four chained-step / AC-leg-grid suites
(`test_batch_current_limit_177.py`, `test_batch_loop_gain_754.py`,
`test_batch_enable_shutdown_755.py`, `test_batch_psrr_dc_786.py`) joined the
same mixins in #886: each had rebuilt the baseline netlist wrapper, the
netlist-refusal sequence, the sibling-bench check and the record-provenance
loop by hand.

This applies the split `sim/README.md`'s "Writing a new batch-fleet campaign
driver (issue #574)" section already settles for the campaign drivers — shared
core in one module, per-case shaping left in the caller — one layer up, to the
adapter tests. What stays in each adapter's own file: its admission rules, its
mutation tables, its card lists, its grading maths and its record assertions.

The mixins below carry test methods, so each adapter subclass contributes its
own copy of every shared test (one test method per subclass, as before). The
leading underscore keeps this module out of collection: `sim/selftest.sh` runs
`python3 -m unittest discover -s sim/tests -t sim/tests`, which collects
`test*.py` only — the same reason `_sim_script_loader.py` is named that way.
"""

from __future__ import annotations

import json
import sys

from _batch_test_harness import QUICK, SIM_DIR, HarnessErr, corner_run

sys.path.insert(0, str(SIM_DIR / "bin"))
from _record_common import pvt_input_sections  # noqa: E402


def baseline_netlist(slug: str, *, extra: tuple[str, ...] = ()) -> str:
    """The LDO baseline xschem netlist every pinned batch adapter validates
    against, carrying `slug`'s own validated stimulus pin.

    The body is one deck for all adapters; the only thing that varies is the
    pinned stimulus lines, which already come keyed by slug from
    `corner_run.BATCH_ALLOWLIST[slug]["stimulus"]`. The deck's own `VVREF`
    reference and `COUT`/`RESR` output network are the defaults for a pin that
    leaves them to the testbench; a pin that carries the element itself (the
    enable-shutdown and psrr-dc stimuli, loop-gain's CCVS ESR in place of
    `RESR`) gets no second copy. `extra` appends further baseline lines after
    the stimulus -- a seeded adapter's IC_SEED `.nodeset` card (issues #647,
    #754, #786), the psrr-dc `CDIR` card.
    """
    stimulus = corner_run.BATCH_ALLOWLIST[slug]["stimulus"]
    pinned = {ln.split()[0].lower() for ln in stimulus}
    vvref = [] if "vvref" in pinned else ["VVREF VREF 0 1.2"]
    output_network = [] if "cout" in pinned else ["COUT VOUT VESR 1u m=1", "RESR VESR 0 10m m=1"]
    return (
        "** sch_path: x\n"
        + "\n".join(
            [stimulus[0], ".save i(vvin)", stimulus[1], *vvref,
             "xldo VOUT VREF EN VIN ldo_3v3in_1v8out", *output_network,
             *stimulus[2:], *extra,
             ".subckt ldo_3v3in_1v8out VOUT VREF EN VIN", "R1 VIN VOUT 1", ".ends"]
        )
        + "\n.end\n"
    )


def manifest(slug: str) -> dict:
    """The committed experiment manifest for `slug`, re-read from the repo."""
    return json.loads((SIM_DIR / slug / "experiment.json").read_text())


class EndpointShapeGate:
    """The manifest-shape-gate helpers and the two renewal tripwires.

    Mix into a `BatchHarness` subclass that sets `SLUG` and provides
    `write_manifest()`. `REFUSAL_TEXT` is the adapter's own shape-gate refusal
    phrase, the one `refused()` asserts by default.
    """

    REFUSAL_TEXT: str = ""

    def refused(self, edit, expect=None):
        """Apply `edit` to the committed manifest and assert the adapter refuses
        it before anything is netlisted or submitted."""
        raw = manifest(self.SLUG)
        edit(raw)
        self.write_manifest(raw)
        err, _, _ = self.run_main("--backend", "batch", *QUICK, expect_exit=HarnessErr)
        self.assertIn(self.REFUSAL_TEXT if expect is None else expect, str(err))
        self.assertEqual(self.fake.calls, [])
        corner_run.netlist_with_xschem.assert_not_called()
        return str(err)

    def code_lines(self, raw):
        """Indices of the manifest's non-comment analysis lines."""
        return [i for i, ln in enumerate(raw["deck"]["analyses"]) if not ln.lstrip().startswith("*")]

    def find(self, raw, prefix, nth=0):
        """Index of the `nth` non-comment analysis line starting with `prefix`."""
        hits = [i for i in self.code_lines(raw) if raw["deck"]["analyses"][i].startswith(prefix)]
        return hits[nth]

    # -- renewal tripwires: they fail when the committed manifest's execution
    #    sections drift from the pins the adapter was validated against.
    def test_prose_only_edits_keep_the_validated_shape(self):
        raw = manifest(self.SLUG)
        raw["claim"] += " (edited)"
        raw["measurements"][0]["note"] = "short"
        raw["deck"]["analyses"].insert(0, "* an added comment")
        self.write_manifest(raw)
        rc, _, _ = self.run_main("--backend", "batch", *QUICK, "--no-write")
        self.assertEqual(rc, 0)

    def test_pins_equal_the_committed_manifest(self):
        # Renewal tripwire: editing the manifest's execution sections fails
        # this test until the adapter is re-validated and the pins updated.
        want = corner_run.BATCH_ALLOWLIST[self.SLUG]["manifest_sections"]
        self.assertEqual(pvt_input_sections(manifest(self.SLUG), None), want)


class NetlistGate:
    """The netlist-shape gate: a netlist that is not the validated baseline is
    refused before anything is netlisted or submitted.

    Mix into a `BatchHarness` subclass whose class attribute `NETLIST` is the
    validated baseline netlist, and set `NETLIST_REFUSAL_TEXT` to the
    adapter's own netlist-shape refusal phrase. `refused_netlist()` swaps the
    netlist the fixture hands to xschem for `netlist` for one run and restores
    the class baseline afterwards, so repeated calls in one test never see
    each other's netlist and the shared forbidden-card loop never accumulates
    cards. Further `expect` substrings are asserted on the refusal.
    """

    NETLIST_REFUSAL_TEXT: str = ""

    def refused_netlist(self, netlist, *expect):
        self.NETLIST = netlist
        try:
            err, _, _ = self.run_main("--backend", "batch", *QUICK, expect_exit=HarnessErr)
            self.assertIn(self.NETLIST_REFUSAL_TEXT, str(err))
            for text in expect:
                self.assertIn(text, str(err))
            self.assertEqual(self.fake.calls, [])
            return str(err)
        finally:
            self.__dict__.pop("NETLIST", None)

    def test_initial_condition_and_control_cards_are_refused(self):
        for card in (".ic v(vout)=1.8", ".nodeset v(vout)=1.8", ".control", ".tran 1u 1m",
                     ".meas tran x avg v(vout)", ".temp 50"):
            msg = self.refused_netlist(type(self).NETLIST.replace(".end\n", card + "\n.end\n"))
            self.assertIn(card.split()[0], msg)


class SiblingBenchGate:
    """The sibling-regulation benches stay off the batch allowlist.

    Its own mixin rather than part of `EndpointShapeGate` so an adapter opts
    in: the dropout adapter never claimed it.
    """

    def test_sibling_regulation_benches_stay_refused(self):
        # issue #336 admits sim/startup through its own ramp-trace shape
        # (sim/tests/test_batch_startup_ramp_336.py); the remaining sibling
        # stays local-only.
        self.assertNotIn("thermal", corner_run.BATCH_ALLOWLIST)
        self.assertEqual(
            corner_run.BATCH_ALLOWLIST.get("startup"), {"window_grid": True, "ramp_traces": True}
        )


class BackendContract:
    """The batch-backend response contract, which is adapter-independent by
    construction: response-envelope integrity, solver-diagnostic refusal, and
    the structural-abort guarantee — no evidence record written, no retry, no
    local fallback, exactly one `klt` call.

    Mix into a `BatchHarness` subclass providing `make_fake()`, `quick()` and
    `klt_calls()`, and set:
      FIRST_CARD      the name of the manifest's first raw `.meas` card
      DEFAULT_VALUES  staticmethod: the adapter's healthy per-endpoint values
    """

    FIRST_CARD: str = ""
    DEFAULT_VALUES = None

    def test_missing_duplicate_nonfinite_or_unexpected_values_cannot_pass(self):
        card = self.FIRST_CARD
        edits = {
            "missing": lambda c: c["measurements"].pop(1),
            "duplicate": lambda c: c["measurements"].append(dict(c["measurements"][0])),
            "nan": lambda c: c["measurements"][2].update(value=float("nan")),
            "null": lambda c: c["measurements"][0].update(value=None),
            "string": lambda c: c["measurements"][0].update(value="1.8"),
            "unexpected identity": lambda c: c["measurements"].append(
                {"name": "tran1.not_requested", "value": 1.8, "status": "pass"}),
            "wrong step": lambda c: c["measurements"][0].update(name=f"dropout.{card}"),
            "unqualified name": lambda c: c["measurements"][0].update(name=card),
            "errored value": lambda c: c["measurements"][0].update(status="error"),
        }
        for name, edit in edits.items():
            def m(resp, req, edit=edit):
                edit(resp["corners"][0])
            rc, out, err = self.quick(mutate=m)
            self.assertEqual(rc, 2, name)
            self.assertIn("FAIL", out, name)

    def test_errored_or_incomplete_corner_cannot_pass(self):
        healthy = self.DEFAULT_VALUES
        rc, out, err = self.quick(values_of=lambda p, t, *pt: None if p == "ss" else healthy(p, t, *pt))
        self.assertEqual(rc, 2)
        self.assertIn("ss_-40c_2.97v        FAIL", out)
        self.assertIn("not a completed result", err)
        for edit in (lambda c: c.update(status="error"),
                     lambda c: c.update(diagnostics=[{"severity": "warning", "code": "step_failed", "message": "x"}]),
                     lambda c: c.update(artifacts={})):  # missing log
            rc, _, _ = self.quick(mutate=lambda r, q, edit=edit: edit(r["corners"][0]))
            self.assertEqual(rc, 2)

    def test_solver_diagnostic_in_any_endpoint_log_fails(self):
        for marker in corner_run.SOLVER_DIAGNOSTIC_MARKERS:
            rc, _, err = self.quick(log_text=f"tran\n{marker} here\n")
            self.assertEqual(rc, 2, marker)
            self.assertIn("solver diagnostic", err)

    def test_structural_failures_abort_without_record_or_fallback(self):
        cases = {
            "missing corner": lambda r, q: r["corners"].clear(),
            "duplicate corner": lambda r, q: r["corners"].append(dict(r["corners"][0])),
            "unexpected corner": lambda r, q: r["corners"][0].update(process="ss"),
            "running": lambda r, q: r["environment"]["remote"].update(state="running", exit_code=""),
            "mismatch": lambda r, q: r["environment"]["remote"].update(runner_compatibility="mismatch"),
            "no remote": lambda r, q: r["environment"].pop("remote"),
        }
        for name, mutate in cases.items():
            self.fake = self.make_fake(mutate=mutate)
            err, _, _ = self.run_main("--backend", "batch", *QUICK, expect_exit=HarnessErr)
            self.assertIn("no evidence record written", str(err), name)
            self.assertFalse((self.exp_dir / "records").exists())
            self.assertEqual(len(self.klt_calls()), 1, name)  # no retry, no local fallback

    def test_error_envelope_aborts(self):
        env = {"schema_version": 1, "error": {"command": "sim", "message": "batch backend failed"}}
        self.fake = self.make_fake(stdout=json.dumps(env), rc=1)
        err, _, _ = self.run_main("--backend", "batch", *QUICK, expect_exit=HarnessErr)
        self.assertIn("error envelope", str(err))


class RecordProvenance:
    """The provenance head every adapter's evidence record carries.

    A helper, not a test: each adapter's own record test calls it and then
    asserts its own adapter block, request count and log contents.
    """

    def run_and_load_record(self):
        """Run the quick subset writing a record, load the one it minted and
        assert the provenance every adapter's record carries: the batch
        backend, the pinned manifest sections in its input fingerprint, the
        subset matrix, one finished fleet job per request that names the
        pinned PDK, and every corner reporting each manifest measurement with
        a value and passing."""
        rc, out, _ = self.run_main("--backend", "batch", *QUICK)
        self.assertEqual(rc, 0, out)
        (rec_path,) = self.records()
        rec = json.loads(rec_path.read_text())
        self.assertEqual(rec["backend"], "batch")
        for section, digest in corner_run.BATCH_ALLOWLIST[self.SLUG]["manifest_sections"].items():
            self.assertEqual(rec["input_fingerprint"]["sections"][section], digest, section)
        self.assertTrue(rec["matrix"]["is_subset"])
        self.assertEqual([r["corner_id"] for r in rec["corners"]], rec["matrix"]["point_ids"])
        for r in rec["execution"]["requests"]:
            self.assertEqual(r["reported_backend"], "aws-batch-fleet", r["key"])
            self.assertTrue(r["job_id"], r["key"])
            self.assertTrue(r["klt_pdk_names_pin"], r["key"])
        n_measurements = len(manifest(self.SLUG)["measurements"])
        for c in rec["corners"]:
            self.assertEqual(len(c["measurements"]), n_measurements, c["corner_id"])
            self.assertTrue(all(m["value"] is not None for m in c["measurements"]), c["corner_id"])
            self.assertTrue(c["pass"], c["corner_id"])
        return rec_path, rec
