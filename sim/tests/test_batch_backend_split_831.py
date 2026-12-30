"""Check the batch backend's module layout and shared adapter behavior (#831, #891).

The allowlist, adapters, response normalizers and execution module form an
acyclic chain. The backend re-exports its siblings' public names for callers
such as `corner-run.py`. These tests exercise the gates and finalizers with
canned responses.
"""

from __future__ import annotations

import ast
import dataclasses
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from _batch_test_harness import SIM_DIR, corner_run, _batch_backend

sys.path.insert(0, str(SIM_DIR / "bin"))
import batch_current_limit as bcl  # noqa: E402
import batch_enable_shutdown as bes  # noqa: E402
import batch_line_regulation as blr  # noqa: E402
import batch_loop_gain as blg  # noqa: E402
import batch_psrr_dc as bpd  # noqa: E402
import _batch_allowlist  # noqa: E402
import _batch_adapters  # noqa: E402
import _batch_normalize  # noqa: E402
import _corner_report  # noqa: E402


def _imports(module) -> set[str]:
    """Every module `module` imports anywhere in its source."""
    tree = ast.parse(Path(module.__file__).read_text())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def _imported_from(module, source: str) -> list[str]:
    """The names `module` imports with `from <source> import ...`."""
    tree = ast.parse(Path(module.__file__).read_text())
    return [
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == source
        for alias in node.names
    ]


def _exp(slug: str):
    return corner_run.Experiment(dir=SIM_DIR / slug, raw={"slug": slug})


# The shared stimulus-pin gate's per-adapter specification: what the refusal
# calls the baseline, the noun `blr.check_netlist` names in its own message,
# and the extra card (if any) pinned verbatim on top of the stimulus.
PINNED = {
    "dropout-vs-load": ("cold-start shape", "a cold-start crossing request", None),
    "line-regulation": ("line-regulation endpoint baseline", "an endpoint request", None),
    "load-regulation": ("load-regulation endpoint baseline", "an endpoint request", None),
    "iq": ("iq endpoint baseline", "an endpoint request", None),
    "loop-gain": ("ac-leg-grid baseline", "an AC leg-grid request", blg.NODESET_CARD),
    "psrr-dc": ("chained-steps baseline", "a psrr-dc chained-step request", bpd.NODESET_CARD),
    "enable-shutdown": (
        "chained-steps baseline", "an enable/shutdown chained-step request", bes.NODESET_CARD,
    ),
    "current-limit": (
        "chained-steps baseline", "a current-limit chained-step request", bcl.NODESET_CARD,
    ),
}
# Allowlisted shapes whose stimulus is not pinned (checked by other gates).
UNPINNED = ("pdk-smoke", "load-transient", "startup")


class TestModuleLayout(unittest.TestCase):
    def test_backend_reexports_every_public_sibling_name(self):
        for mod in (_batch_allowlist, _batch_adapters, _batch_normalize):
            for name in mod.__all__:
                self.assertIs(getattr(_batch_backend, name), getattr(mod, name), name)
        # the private helper the backend keeps calling resolves there too
        self.assertIs(_batch_backend._check_pinned_netlist, _batch_adapters._check_pinned_netlist)
        self.assertFalse(hasattr(_batch_adapters, "_vector_adapter"))
        self.assertFalse(hasattr(_batch_backend, "_vector_adapter"))

    def test_allowlist_module_holds_the_pin_data(self):
        self.assertEqual(
            set(_batch_allowlist.__all__), {"BATCH_ALLOWLIST", "BATCH_REFUSAL_HINT", "BatchGroup"}
        )
        self.assertIs(corner_run.BATCH_ALLOWLIST, _batch_allowlist.BATCH_ALLOWLIST)
        self.assertIs(corner_run.BATCH_REFUSAL_HINT, _batch_allowlist.BATCH_REFUSAL_HINT)
        self.assertIs(corner_run.BatchGroup, _batch_allowlist.BatchGroup)

    def test_dependency_dag_is_acyclic(self):
        layers = (_batch_allowlist, _batch_adapters, _batch_normalize, _batch_backend)
        for index, module in enumerate(layers):
            imports = _imports(module)
            for downstream in layers[index + 1:]:
                self.assertNotIn(downstream.__name__, imports, module.__name__)
        self.assertLessEqual(
            {"_batch_allowlist", "_batch_adapters", "_batch_normalize"}, _imports(_batch_backend)
        )

    def test_normalizer_owns_response_functions_and_avoids_execution_imports(self):
        public = {
            "normalize_batch_response", "normalize_startup_response", "normalize_endpoint_response",
            "finalize_endpoint_results", "normalize_chained_response", "normalize_ac_grid_response",
            "finalize_ac_grid_results", "merge_leg_parts",
        }
        shared = ("_corner_part", "_finalize_corner_parts", "_grade_indexed_corners")
        self.assertEqual(set(_batch_normalize.__all__), public)
        for name in public | set(shared):
            self.assertEqual(getattr(_batch_normalize, name).__module__, "_batch_normalize", name)
        for name in shared:
            self.assertIs(getattr(_batch_backend, name), getattr(_batch_normalize, name), name)
        self.assertEqual(_imports(_batch_normalize) & {"_klt_sim", "json", "subprocess"}, set())

    def test_allowlist_depends_only_on_the_corner_model(self):
        self.assertLessEqual(
            _imports(_batch_allowlist) - {"__future__"}, {"_corner_model", "dataclasses"}
        )

    def test_adapters_depend_only_on_their_declared_dependencies(self):
        external = _imports(_batch_adapters) - {"__future__"}
        adapters = {m for m in external if m.startswith("batch_")} | {"ramp_monotonicity"}
        self.assertEqual(
            external - adapters, {"_batch_allowlist", "_corner_model", "_record_common"}
        )

    def test_corner_report_imports_the_siblings_not_the_backend(self):
        imports = _imports(_corner_report)
        self.assertTrue({"_batch_allowlist", "_batch_adapters"} <= imports)
        self.assertNotIn("_batch_backend", imports)

    def test_corner_run_reexports_resolve_to_the_backend(self):
        names = _imported_from(corner_run, "_batch_backend")
        self.assertTrue(
            {"BATCH_ALLOWLIST", "cold_start_step", "endpoint_deck", "endpoint_module"} <= set(names)
        )
        for name in names:
            self.assertIs(getattr(corner_run, name), getattr(_batch_backend, name), name)

    def test_execution_symbols_stay_in_the_backend(self):
        # The existing monkeypatch targets (`sim/tests/_batch_test_harness.py`,
        # `sim/tests/test_batch_capacity_retry_345.py`) patch these on
        # `_batch_backend` itself, so they must be defined there, not imported
        # from a sibling (a patch would not reach the caller's globals).
        own = (
            "klt_binary", "run_klt_batch", "spiceinit_lines", "prepare_batch_requests", "run_batch",
        )
        for name in own:
            self.assertEqual(getattr(_batch_backend, name).__module__, "_batch_backend", name)
        self.assertIs(_batch_backend.SPICEINIT_FILE, corner_run.SPICEINIT_FILE)
        for name in own:
            self.assertNotIn(name, _batch_adapters.__all__)


class TestPinnedNetlistGate(unittest.TestCase):
    """One `blr.check_netlist` call per adapter shape, same refusals as before."""

    def test_every_pinned_adapter_refuses_a_missing_stimulus_with_its_own_label(self):
        self.assertEqual(set(PINNED) | set(UNPINNED), set(_batch_allowlist.BATCH_ALLOWLIST))
        for slug, (baseline, _context, _extra) in PINNED.items():
            with self.subTest(slug=slug):
                with self.assertRaises(corner_run.HarnessError) as caught:
                    _batch_adapters._check_pinned_netlist(_exp(slug), [])
                msg = str(caught.exception)
                self.assertIn(
                    f"--backend batch: {slug!r} netlist is not the validated {baseline} (", msg
                )
                self.assertIn("stimulus element VVIN is []", msg)
                self.assertTrue(msg.endswith(_batch_allowlist.BATCH_REFUSAL_HINT))
                self.assertIs(
                    _batch_backend._check_pinned_netlist, _batch_adapters._check_pinned_netlist
                )

    def test_forbidden_card_is_reported_in_each_adapters_own_noun(self):
        for slug, (_baseline, context, extra) in PINNED.items():
            with self.subTest(slug=slug):
                stimulus = _batch_allowlist.BATCH_ALLOWLIST[slug]["stimulus"]
                body = list(stimulus) + (list(extra) if extra else [])
                body.append(".ic v(vout)=1.8")
                with self.assertRaises(corner_run.HarnessError) as caught:
                    _batch_adapters._check_pinned_netlist(_exp(slug), body)
                self.assertIn(
                    f"netlist carries `.ic v(vout)=1.8`: .ic is not allowed in {context}",
                    str(caught.exception),
                )

    def test_only_the_seeded_adapters_pin_an_extra_card(self):
        for slug, (_baseline, _context, extra) in PINNED.items():
            with self.subTest(slug=slug):
                body = list(_batch_allowlist.BATCH_ALLOWLIST[slug]["stimulus"])
                if extra is None:
                    _batch_adapters._check_pinned_netlist(_exp(slug), body)
                    continue
                with self.assertRaises(corner_run.HarnessError) as caught:
                    _batch_adapters._check_pinned_netlist(_exp(slug), body)
                self.assertIn(
                    "pinned card is 0x present, expected exactly once", str(caught.exception)
                )
                _batch_adapters._check_pinned_netlist(_exp(slug), body + [extra])
                with self.assertRaises(corner_run.HarnessError):
                    _batch_adapters._check_pinned_netlist(_exp(slug), body + [extra, extra])

    def test_unpinned_shapes_pass_through(self):
        for slug in UNPINNED:
            with self.subTest(slug=slug):
                _batch_adapters._check_pinned_netlist(_exp(slug), ["VVIN VIN 0 3.3"])


class TestSharedFinalizer(unittest.TestCase):
    """`_finalize_corner_parts`: the grading loop the endpoint and AC-grid
    finalizers share (reasons order, value merge, local grading, assembly)."""

    def _part(self, values, reasons, request):
        return {
            "values": values, "reasons": reasons, "solver_diagnostic": None, "elapsed_s": 1.5,
            "klt_request": request, "klt_corner_id": "c", "klt_status": "pass",
        }

    def test_reasons_merge_and_grade_in_order(self):
        corner = corner_run.Corner("tt", 27.0, 3.3)
        meas = [
            corner_run.Measurement("vout", "vout_a", min=1.7, max=1.9),
            corner_run.Measurement("droop", "vout_b", max=0.1),
        ]
        parts = {corner.id: [
            self._part({"vout_a": 1.8}, ["[a] first"], "g1"),
            self._part({"vout_b": None}, ["[b] second"], "g2"),
        ]}
        calls = []

        def evaluate(expr, values):
            calls.append((expr, dict(values)))
            return values.get(expr)

        def coverage(mine):
            return [f"[{len(mine)} parts] covered"]

        results = _batch_backend._finalize_corner_parts(
            [corner], parts, 60, meas, coverage, evaluate, "measurement not found in test results"
        )
        self.assertEqual(len(results), 1)
        r = results[0]
        self.assertEqual(r["corner_id"], corner.id)
        self.assertEqual(r["batch_reasons"], ["[a] first", "[b] second", "[2 parts] covered"])
        merged = {"vout_a": 1.8, "vout_b": None}
        self.assertEqual(calls, [("vout_a", merged), ("vout_b", merged)])
        self.assertEqual([c["value"] for c in r["measurements"]], [1.8, None])
        self.assertEqual([c["pass"] for c in r["measurements"]], [True, False])
        self.assertEqual(r["measurements"][0]["reason"], "")
        self.assertEqual(r["measurements"][1]["reason"], "measurement not found in test results")
        self.assertFalse(r["pass"])
        # assembled by `_corner_from_parts` over the two parts
        self.assertEqual(r["elapsed_s"], 3.0)
        self.assertEqual(r["klt_request"], ["g1", "g2"])
        self.assertEqual(r["klt_status"], ["pass", "pass"])
        self.assertEqual(r["execution"], "batch")

    def test_corner_without_parts_cannot_pass(self):
        corner = corner_run.Corner("tt", 27.0, 3.3)
        meas = [corner_run.Measurement("vout", "vout_a")]
        seen = []
        results = _batch_backend._finalize_corner_parts(
            [corner], {}, 60, meas, lambda mine: seen.append(mine) or ["[x] no result"],
            lambda expr, values: values.get(expr), "measurement not found in test results",
        )
        self.assertEqual(seen, [[]])
        r = results[0]
        self.assertEqual(r["batch_reasons"], ["[x] no result"])
        self.assertEqual(r["measurements"][0]["reason"], "measurement not found in test results")
        self.assertFalse(r["pass"])
        self.assertIsNone(r["elapsed_s"])
        self.assertEqual((r["klt_request"], r["klt_corner_id"], r["klt_status"]), ([], [], []))

    def test_public_finalizers_keep_their_exact_coverage_strings(self):
        corner = corner_run.Corner("tt", 27.0, 3.3)
        endpoint = corner_run.load_experiment(SIM_DIR / "line-regulation")
        (r,) = _batch_backend.finalize_endpoint_results(endpoint, [corner], {}, 60)
        for step in [e.step_name for e in _batch_adapters.endpoint_deck(endpoint)]:
            self.assertIn(f"[{step}] no result for this endpoint", r["batch_reasons"])
        self.assertEqual(
            {c["reason"] for c in r["measurements"]}, {"measurement not found in endpoint results"}
        )
        ac = corner_run.load_experiment(SIM_DIR / "loop-gain")
        (r,) = _batch_backend.finalize_ac_grid_results(ac, [corner], {}, 60)
        for key in blg.GROUP_KEYS:
            self.assertIn(
                f"[{key}] 0 result(s) for this ESR group (expected exactly one)", r["batch_reasons"]
            )
        self.assertEqual(
            {c["reason"] for c in r["measurements"]}, {"measurement not found in AC-grid results"}
        )


class TestSharedCornerGate(unittest.TestCase):
    """`_corner_part`: one source of truth for the per-corner status /
    diagnostic / log / runtime bookkeeping, with the reasons in their order."""

    def _corner_entry(self, rc, *, extract=None, diagnostics=True):
        logs = {}
        part = _batch_backend._corner_part(
            corner_run.Corner("tt", 27.0, 3.3), rc, SIM_DIR / "nonexistent", "[leg x] ", logs, "g",
            extract, diagnostics=diagnostics,
        )
        return part, logs

    def test_status_diagnostics_extract_and_log_reasons_keep_their_order(self):
        rc = {
            "status": "error", "corner_id": "c1", "runtime_s": 2.5,
            "diagnostics": [{"severity": "error", "code": "step_failed", "message": "boom"}],
        }
        part, logs = self._corner_entry(
            rc, extract=lambda rc: ({"a": 1.0}, ["[leg x] card a missing"])
        )
        self.assertEqual(part["reasons"], [
            "[leg x] klt sim corner status 'error' (not a completed result)",
            "[leg x] klt diagnostic step_failed: boom",
            "[leg x] card a missing",
            "[leg x] engine log not retained in klt sim response (artifacts.log absent)",
        ])
        self.assertEqual(part["values"], {"a": 1.0})
        self.assertEqual(part["elapsed_s"], 2.5)
        self.assertEqual(
            (part["klt_request"], part["klt_corner_id"], part["klt_status"]), ("g", "c1", "error")
        )
        self.assertIsNone(part["solver_diagnostic"])
        self.assertEqual(logs, {})

    def test_completed_corner_without_extract(self):
        rc = {"status": "pass", "runtime_s": "n/a"}
        part, logs = self._corner_entry(rc)
        self.assertEqual(
            part["reasons"],
            ["[leg x] engine log not retained in klt sim response (artifacts.log absent)"],
        )
        self.assertIsNone(part["values"])
        self.assertIsNone(part["elapsed_s"])
        self.assertEqual(part["klt_status"], "pass")

    def test_diagnostics_can_be_switched_off_and_the_log_is_retained(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        log = tmp / "ngspice.log"
        log.write_text("run finished\n")
        rc = {
            "status": "fail", "runtime_s": 1, "artifacts": {"log": str(log)},
            "diagnostics": [{"severity": "error", "code": "step_failed", "message": "boom"}],
        }
        part, logs = self._corner_entry(rc, diagnostics=False)
        self.assertEqual(part["reasons"], [])
        self.assertEqual(logs, {corner_run.Corner("tt", 27.0, 3.3).id: "run finished\n"})
        self.assertEqual(part["klt_status"], "fail")


class TestChainedAdapterConsolidation(unittest.TestCase):
    """Issue #882: shared Leg/step-builder/result-name helpers and uniform
    `chained_module` dispatch across the three chained-steps adapters."""

    def test_chained_adapters_share_leg_step_and_cursor_helpers(self):
        for mod in (bes, bpd):
            self.assertIs(mod.Leg, bcl.Leg)
            self.assertIs(mod.chained_steps, bcl.chained_steps)
            self.assertIs(mod.step_result_names, bcl.step_result_names)
            self.assertIs(mod._ALTER_RE, bcl._ALTER_RE)
        self.assertIs(bes.card_refs, bcl.card_refs)
        leg = bcl.Leg("s1", "op", "", [])
        self.assertEqual((leg.cards, leg.vectors, leg.exprs), ([], [], []))

    def test_chained_module_dispatches_all_three_adapters_uniformly(self):
        self.assertIn("chained_module", _batch_adapters.__all__)
        self.assertIs(_batch_backend.chained_module, _batch_adapters.chained_module)
        self.assertIs(_batch_adapters.chained_module(_exp("current-limit")), bcl)
        self.assertIs(_batch_adapters.chained_module(_exp("enable-shutdown")), bes)
        self.assertIs(_batch_adapters.chained_module(_exp("psrr-dc")), bpd)

    def test_step_result_names_and_request_measurements_preserve_order(self):
        expected_step_names = {
            "current-limit": [
                "dc1.ilim_short", "dc1.ilim_knee",
                "tran1.vout_50ma", "tran1.vout_50ma_lo", "tran1.vout_50ma_hi",
                "tran1.vin_50ma", "tran1.cl_cmp_50ma",
                "tran2.ipre", "tran2.ish_avg", "tran2.ish_max", "tran2.ish_min", "tran2.vsh_max",
            ],
            "enable-shutdown": [
                "tran1.vpre", "tran1.iq_avg", "tran1.iq_worst", "tran1.vhold",
                "op1.iq_shutdown_static_ua", "op1.vout_disabled_static_v",
                "op2.leak_vin_vout_ua", "op3.ivout_held_1v8_ua",
            ],
            "psrr-dc": [
                "op1.vout_seed_1ma_v", "ac1.psrr_1khz_1ma_db", "ac1.psrr_100khz_1ma_db",
                "op2.vout_seed_50ma_v", "ac2.psrr_1khz_50ma_db", "ac2.psrr_100khz_50ma_db",
            ],
        }
        for slug, want_names in expected_step_names.items():
            with self.subTest(slug=slug):
                exp = corner_run.load_experiment(SIM_DIR / slug)
                mod = _batch_adapters.chained_module(exp)
                legs = mod.parse_deck(exp.raw["deck"]["analyses"])
                meas = [(m.name, m.expr, m.unit) for m in exp.measurements]
                rows = mod.request_measurements(legs, meas)
                self.assertEqual(rows, _batch_adapters.chained_request_shape(exp)["measurements"])
                self.assertEqual(
                    [row["name"] for row in rows], [f"meas_{m.name}" for m in exp.measurements]
                )
                self.assertEqual(mod.step_result_names(legs), want_names)
                if slug == "current-limit":
                    self.assertEqual(rows, [
                        {"name": f"meas_{name}", "expr": expr, "unit": unit}
                        for name, expr, unit in meas
                    ])

    def test_expect_deck_line_uses_caller_error_class(self):
        with self.assertRaises(bes.EnableShutdownTranslationError):
            bcl.expect_deck_line([], 0, "`op`", bes.EnableShutdownTranslationError)
        with self.assertRaises(bpd.PsrrDcTranslationError):
            bcl.expect_deck_line(["op"], 0, "`alter`", bpd.PsrrDcTranslationError, bcl._ALTER_RE)

    def test_chained_request_shape_translates_measurements_once(self):
        for slug in ("current-limit", "enable-shutdown", "psrr-dc"):
            with self.subTest(slug=slug):
                exp = corner_run.load_experiment(SIM_DIR / slug)
                mod = _batch_adapters.chained_module(exp)
                calls = 0

                def count_split(frame, event, arg):
                    nonlocal calls
                    if event == "call" and frame.f_code is mod.split_measurements.__code__:
                        calls += 1

                prev = sys.getprofile()
                sys.setprofile(count_split)
                try:
                    shape = _batch_adapters.chained_request_shape(exp)
                finally:
                    sys.setprofile(prev)

                self.assertEqual(calls, 1)

                legs = _batch_adapters.chained_deck(exp)
                meas = [(m.name, m.expr, m.unit) for m in exp.measurements]
                expected = {
                    "analysis_steps": mod.chained_steps(legs),
                    "measurements": mod.request_measurements(legs, meas),
                }
                self.assertEqual(
                    json.dumps(shape, sort_keys=False),
                    json.dumps(expected, sort_keys=False),
                )
                step_exprs = [
                    m for step in shape["analysis_steps"] for m in step["measurements"] if "expr" in m
                ]
                if slug == "current-limit":
                    self.assertEqual(step_exprs, [])
                else:
                    self.assertTrue(step_exprs)

    def test_endpoint_step_validates_measurements_once(self):
        for slug in ("line-regulation", "load-regulation", "iq"):
            exp = corner_run.load_experiment(SIM_DIR / slug)
            for ep in _batch_adapters.endpoint_deck(exp):
                with self.subTest(slug=slug, endpoint=ep.step_name):
                    calls = 0

                    def count_checks(frame, event, arg):
                        nonlocal calls
                        if event == "call" and frame.f_code is blr.check_measurements.__code__:
                            calls += 1

                    prev = sys.getprofile()
                    sys.setprofile(count_checks)
                    try:
                        _batch_adapters.endpoint_step(exp, ep.step_name)
                    finally:
                        sys.setprofile(prev)

                    self.assertEqual(calls, 1)

    def test_chained_request_shape_raises_same_error_on_invalid_measurement(self):
        for slug in ("current-limit", "enable-shutdown", "psrr-dc"):
            with self.subTest(slug=slug):
                exp = corner_run.load_experiment(SIM_DIR / slug)
                bad_meas = [
                    dataclasses.replace(exp.measurements[0], expr="nonexistent.nope"),
                    *exp.measurements[1:],
                ]
                bad_exp = dataclasses.replace(exp, measurements=bad_meas)

                with self.assertRaises(ValueError) as deck_ctx:
                    _batch_adapters.chained_deck(bad_exp)
                with self.assertRaises(ValueError) as shape_ctx:
                    _batch_adapters.chained_request_shape(bad_exp)

                self.assertIs(type(shape_ctx.exception), type(deck_ctx.exception))
                self.assertEqual(str(shape_ctx.exception), str(deck_ctx.exception))


if __name__ == "__main__":
    unittest.main()
