"""Unit coverage for sim/bin/mc-run.py's pure helper functions.

PDK-free by design (no ngspice/xschem/volare/klt required) so this runs on
every `npm run check:ci` invocation, including in CI where the sky130 PDK is
not installed -- see sim/selftest.sh stage 1/3, and the sibling
test_corner_run.py this file mirrors.

mc-run.py is loaded by file path (not `import mc_run`) because the CLI
convention keeps the hyphenated `mc-run.py` filename, exactly as
test_corner_run.py does for `corner-run.py`.

Scope (issue #217): the three pure helpers PR #216 grew without coverage --
`validate_netlist_patch`, `apply_netlist_patch` and
`assert_klt_read_the_pinned_pdk`. The first two are the `netlist_patch`
negative-control machinery from issue #211, whose whole value is that it
refuses to run rather than quietly sampling an undegraded circuit; the third
asserts `klt sim`'s own provenance names the pinned PDK. Each one's job is to
raise, so each `HarnessError` branch is covered here rather than just the
happy path.
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from _sim_script_loader import load_script  # noqa: E402

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))  # mc-run.py imports _record_common (issue #46)
import _corner_model  # noqa: E402  # mc-run.py imports the shared model directly (issue #827)
mc_run = load_script("mc_run", SIM_DIR / "bin" / "mc-run.py", register=True)

MANIFEST = Path("sim/mc-fixture/experiment.json")


def _patch(**overrides) -> dict:
    """A minimal well-formed `netlist_patch` block, with overrides applied."""
    patch = {
        "purpose": "negative control",
        "rationale": "halve the pass device width so the loop cannot regulate",
        "substitutions": [{"match": "W=10u", "replace": "W=5u", "count": 1}],
    }
    patch.update(overrides)
    return patch


class TestValidateNetlistPatch(unittest.TestCase):
    def test_none_is_a_no_op(self):
        self.assertIsNone(mc_run.validate_netlist_patch(None, MANIFEST))

    def test_well_formed_patch_passes(self):
        self.assertIsNone(mc_run.validate_netlist_patch(_patch(), MANIFEST))

    def test_multiple_substitutions_pass(self):
        patch = _patch(
            substitutions=[
                {"match": "W=10u", "replace": "W=5u", "count": 2},
                {"match": "L=0.5u", "replace": "L=1u", "count": 1},
            ]
        )
        self.assertIsNone(mc_run.validate_netlist_patch(patch, MANIFEST))

    def test_non_dict_patch_rejected(self):
        with self.assertRaisesRegex(mc_run.HarnessError, "must be an object"):
            mc_run.validate_netlist_patch(["not", "a", "dict"], MANIFEST)

    def test_missing_purpose_rejected(self):
        patch = _patch()
        del patch["purpose"]
        with self.assertRaisesRegex(mc_run.HarnessError, "missing 'purpose'"):
            mc_run.validate_netlist_patch(patch, MANIFEST)

    def test_missing_rationale_rejected(self):
        patch = _patch()
        del patch["rationale"]
        with self.assertRaisesRegex(mc_run.HarnessError, "missing 'rationale'"):
            mc_run.validate_netlist_patch(patch, MANIFEST)

    def test_empty_rationale_rejected(self):
        # A declared defect with a blank rationale is exactly the prose-free
        # patch the manifest convention exists to prevent.
        with self.assertRaisesRegex(mc_run.HarnessError, "missing 'rationale'"):
            mc_run.validate_netlist_patch(_patch(rationale=""), MANIFEST)

    def test_missing_substitutions_rejected(self):
        patch = _patch()
        del patch["substitutions"]
        with self.assertRaisesRegex(mc_run.HarnessError, "missing 'substitutions'"):
            mc_run.validate_netlist_patch(patch, MANIFEST)

    def test_empty_substitutions_rejected(self):
        with self.assertRaisesRegex(mc_run.HarnessError, "missing 'substitutions'"):
            mc_run.validate_netlist_patch(_patch(substitutions=[]), MANIFEST)

    def test_non_list_substitutions_rejected(self):
        patch = _patch(substitutions={"match": "a", "replace": "b", "count": 1})
        with self.assertRaisesRegex(mc_run.HarnessError, "substitutions must be an array"):
            mc_run.validate_netlist_patch(patch, MANIFEST)

    def test_non_dict_substitution_entry_rejected(self):
        patch = _patch(substitutions=["W=10u -> W=5u"])
        with self.assertRaisesRegex(
            mc_run.HarnessError, r"substitutions\[0\] must be an object"
        ):
            mc_run.validate_netlist_patch(patch, MANIFEST)

    def test_missing_match_rejected(self):
        patch = _patch(substitutions=[{"replace": "W=5u", "count": 1}])
        with self.assertRaisesRegex(
            mc_run.HarnessError, r"substitutions\[0\]\.match must be a non-empty string"
        ):
            mc_run.validate_netlist_patch(patch, MANIFEST)

    def test_empty_match_rejected(self):
        patch = _patch(substitutions=[{"match": "", "replace": "W=5u", "count": 1}])
        with self.assertRaisesRegex(
            mc_run.HarnessError, r"substitutions\[0\]\.match must be a non-empty string"
        ):
            mc_run.validate_netlist_patch(patch, MANIFEST)

    def test_non_string_match_rejected(self):
        patch = _patch(substitutions=[{"match": 10, "replace": "W=5u", "count": 1}])
        with self.assertRaisesRegex(
            mc_run.HarnessError, r"substitutions\[0\]\.match must be a non-empty string"
        ):
            mc_run.validate_netlist_patch(patch, MANIFEST)

    def test_missing_replace_rejected(self):
        patch = _patch(substitutions=[{"match": "W=10u", "count": 1}])
        with self.assertRaisesRegex(
            mc_run.HarnessError, r"substitutions\[0\]\.replace must be a non-empty string"
        ):
            mc_run.validate_netlist_patch(patch, MANIFEST)

    def test_empty_replace_rejected(self):
        patch = _patch(substitutions=[{"match": "W=10u", "replace": "", "count": 1}])
        with self.assertRaisesRegex(
            mc_run.HarnessError, r"substitutions\[0\]\.replace must be a non-empty string"
        ):
            mc_run.validate_netlist_patch(patch, MANIFEST)

    def test_no_op_substitution_rejected(self):
        # "a declared defect that changes nothing is worse than no defect at
        # all" -- the reason match == replace is a hard error, not a warning.
        patch = _patch(substitutions=[{"match": "W=10u", "replace": "W=10u", "count": 1}])
        with self.assertRaisesRegex(mc_run.HarnessError, r"is a no-op \(match == replace\)"):
            mc_run.validate_netlist_patch(patch, MANIFEST)

    def test_missing_count_rejected(self):
        patch = _patch(substitutions=[{"match": "W=10u", "replace": "W=5u"}])
        with self.assertRaisesRegex(
            mc_run.HarnessError, r"substitutions\[0\]\.count must be a positive integer"
        ):
            mc_run.validate_netlist_patch(patch, MANIFEST)

    def test_zero_count_rejected(self):
        patch = _patch(substitutions=[{"match": "W=10u", "replace": "W=5u", "count": 0}])
        with self.assertRaisesRegex(
            mc_run.HarnessError, r"substitutions\[0\]\.count must be a positive integer"
        ):
            mc_run.validate_netlist_patch(patch, MANIFEST)

    def test_negative_count_rejected(self):
        patch = _patch(substitutions=[{"match": "W=10u", "replace": "W=5u", "count": -1}])
        with self.assertRaisesRegex(
            mc_run.HarnessError, r"substitutions\[0\]\.count must be a positive integer"
        ):
            mc_run.validate_netlist_patch(patch, MANIFEST)

    def test_non_integer_count_rejected(self):
        patch = _patch(substitutions=[{"match": "W=10u", "replace": "W=5u", "count": 1.0}])
        with self.assertRaisesRegex(
            mc_run.HarnessError, r"substitutions\[0\]\.count must be a positive integer"
        ):
            mc_run.validate_netlist_patch(patch, MANIFEST)

    def test_second_substitution_is_reported_by_its_own_index(self):
        patch = _patch(
            substitutions=[
                {"match": "W=10u", "replace": "W=5u", "count": 1},
                {"match": "L=0.5u", "replace": "L=0.5u", "count": 1},
            ]
        )
        with self.assertRaisesRegex(mc_run.HarnessError, r"substitutions\[1\] is a no-op"):
            mc_run.validate_netlist_patch(patch, MANIFEST)

    def test_error_message_names_the_manifest(self):
        with self.assertRaises(mc_run.HarnessError) as ctx:
            mc_run.validate_netlist_patch(_patch(purpose=""), MANIFEST)
        self.assertIn(str(MANIFEST), str(ctx.exception))


DECK = "\n".join(
    [
        "* fixture deck",
        "XM1 vout vg vin vin pfet_g5v0d10v5 W=10u L=0.5u",
        "XM2 vout vg vin vin pfet_g5v0d10v5 W=10u L=0.5u",
        ".end",
    ]
)


class TestApplyNetlistPatch(unittest.TestCase):
    def test_none_patch_passes_text_through_unchanged(self):
        text, report = mc_run.apply_netlist_patch(DECK, None)
        self.assertEqual(text, DECK)
        self.assertIsNone(report)

    def test_substitution_is_applied_to_every_asserted_occurrence(self):
        patch = _patch(substitutions=[{"match": "W=10u", "replace": "W=5u", "count": 2}])
        text, report = mc_run.apply_netlist_patch(DECK, patch)
        self.assertNotIn("W=10u", text)
        self.assertEqual(text.count("W=5u"), 2)
        self.assertIsNotNone(report)

    def test_applied_report_records_purpose_rationale_and_substitutions(self):
        patch = _patch(substitutions=[{"match": "W=10u", "replace": "W=5u", "count": 2}])
        _text, report = mc_run.apply_netlist_patch(DECK, patch)
        self.assertEqual(report["purpose"], patch["purpose"])
        self.assertEqual(report["rationale"], patch["rationale"])
        self.assertEqual(
            report["substitutions"],
            [{"match": "W=10u", "replace": "W=5u", "count": 2}],
        )

    def test_applied_report_hashes_the_deck_before_and_after(self):
        patch = _patch(substitutions=[{"match": "W=10u", "replace": "W=5u", "count": 2}])
        text, report = mc_run.apply_netlist_patch(DECK, patch)
        self.assertEqual(
            report["netlist_sha256_before"],
            "sha256:" + hashlib.sha256(DECK.encode()).hexdigest(),
        )
        self.assertEqual(
            report["netlist_sha256_after"],
            "sha256:" + hashlib.sha256(text.encode()).hexdigest(),
        )
        self.assertNotEqual(report["netlist_sha256_before"], report["netlist_sha256_after"])

    def test_multiple_substitutions_are_all_reported(self):
        patch = _patch(
            substitutions=[
                {"match": "W=10u", "replace": "W=5u", "count": 2},
                {"match": "L=0.5u", "replace": "L=1u", "count": 2},
            ]
        )
        text, report = mc_run.apply_netlist_patch(DECK, patch)
        self.assertIn("W=5u", text)
        self.assertIn("L=1u", text)
        self.assertEqual([s["match"] for s in report["substitutions"]], ["W=10u", "L=0.5u"])
        self.assertEqual([s["count"] for s in report["substitutions"]], [2, 2])

    def test_undercount_is_refused(self):
        # The count assertion is the whole point: a patch whose stated
        # occurrence count no longer matches the deck must abort the run
        # rather than sample a differently-degraded circuit.
        patch = _patch(substitutions=[{"match": "W=10u", "replace": "W=5u", "count": 1}])
        with self.assertRaises(mc_run.HarnessError) as ctx:
            mc_run.apply_netlist_patch(DECK, patch)
        message = str(ctx.exception)
        self.assertIn("asserts 1 occurrence(s)", message)
        self.assertIn("has 2", message)

    def test_overcount_is_refused(self):
        patch = _patch(substitutions=[{"match": "W=10u", "replace": "W=5u", "count": 3}])
        with self.assertRaisesRegex(mc_run.HarnessError, "asserts 3 occurrence"):
            mc_run.apply_netlist_patch(DECK, patch)

    def test_match_absent_from_the_deck_is_refused(self):
        patch = _patch(substitutions=[{"match": "W=99u", "replace": "W=5u", "count": 1}])
        with self.assertRaisesRegex(mc_run.HarnessError, "the design this patch degrades"):
            mc_run.apply_netlist_patch(DECK, patch)

    def test_count_mismatch_in_a_later_substitution_is_refused(self):
        patch = _patch(
            substitutions=[
                {"match": "W=10u", "replace": "W=5u", "count": 2},
                {"match": "L=0.5u", "replace": "L=1u", "count": 1},
            ]
        )
        with self.assertRaisesRegex(
            mc_run.HarnessError, r"substitutions\[1\] asserts 1 occurrence"
        ):
            mc_run.apply_netlist_patch(DECK, patch)

    def test_byte_identical_deck_after_patching_is_refused(self):
        # The defensive guard behind "refusing to record an undegraded deck as
        # a patched one": reachable only with a substitution list that changes
        # nothing, which validate_netlist_patch() rejects up front -- so it is
        # exercised here directly rather than through the manifest path.
        patch = _patch(substitutions=[])
        with self.assertRaisesRegex(mc_run.HarnessError, "byte-identical afterwards"):
            mc_run.apply_netlist_patch(DECK, patch)


PIN = {"open_pdks_commit": "cd1748bb197f9b7af62a5507a29b6a6a1b7b3b1e"}


def _pdk(installed_commit: str = PIN["open_pdks_commit"]):
    """A resolve_pdk()-shaped Pdk with no PDK on disk (nothing reads it)."""
    return _corner_model.Pdk(
        pin=PIN,
        root=Path("/tmp/pdk-root"),
        variant="sky130A",
        dir=Path("/tmp/pdk-root/sky130A"),
        installed_commit=installed_commit,
        lib_file=Path("/tmp/pdk-root/sky130A/libs.tech/combined/sky130.lib.spice"),
    )


def _response(version) -> dict:
    return {"provenance": {"pdk": {"version": version}}}


class TestAssertKltReadThePinnedPdk(unittest.TestCase):
    """issue #211: a record could name the pinned open_pdks commit while the
    simulation behind it read a different build's FET cards. Passing PDK_ROOT
    fixed the cause; this function asserts the effect."""

    def test_exact_pin_match_passes(self):
        self.assertIsNone(
            mc_run.assert_klt_read_the_pinned_pdk(
                _response(PIN["open_pdks_commit"]), _pdk(), PIN, False
            )
        )

    def test_pin_embedded_in_a_longer_version_string_passes(self):
        # klt reports e.g. "sky130A open_pdks <commit>"; the check is a
        # substring test against the pin, not string equality.
        version = f"sky130A open_pdks {PIN['open_pdks_commit']}"
        self.assertIsNone(
            mc_run.assert_klt_read_the_pinned_pdk(_response(version), _pdk(), PIN, False)
        )

    def test_different_commit_raises(self):
        with self.assertRaises(mc_run.HarnessError) as ctx:
            mc_run.assert_klt_read_the_pinned_pdk(
                _response("sky130A open_pdks deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"),
                _pdk(),
                PIN,
                False,
            )
        message = str(ctx.exception)
        self.assertIn(PIN["open_pdks_commit"], message)
        self.assertIn("/tmp/pdk-root/sky130A", message)

    def test_missing_provenance_block_raises(self):
        with self.assertRaisesRegex(mc_run.HarnessError, "provenance.pdk.version is ''"):
            mc_run.assert_klt_read_the_pinned_pdk({}, _pdk(), PIN, False)

    def test_null_provenance_pdk_raises_rather_than_crashing(self):
        # `klt` emitting an explicit null here must be an explained
        # HarnessError, not an AttributeError traceback.
        with self.assertRaisesRegex(mc_run.HarnessError, "provenance.pdk.version is ''"):
            mc_run.assert_klt_read_the_pinned_pdk(
                {"provenance": {"pdk": None}}, _pdk(), PIN, False
            )

    def test_mismatch_is_downgraded_to_a_stderr_warning_when_allowed(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            result = mc_run.assert_klt_read_the_pinned_pdk(
                _response("sky130A open_pdks deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"),
                _pdk(),
                PIN,
                True,
            )
        self.assertIsNone(result)
        self.assertIn("WARNING:", stderr.getvalue())
        self.assertIn(PIN["open_pdks_commit"], stderr.getvalue())

    def test_matching_pin_emits_no_warning_even_when_mismatch_is_allowed(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            mc_run.assert_klt_read_the_pinned_pdk(
                _response(PIN["open_pdks_commit"]), _pdk(), PIN, True
            )
        self.assertEqual(stderr.getvalue(), "")


class TestWorkerPdk(unittest.TestCase):
    def setUp(self):
        # Projection of PR #790's paired-batch-report.json, job klt-sim-7a400ce98ee7.
        self.response = json.loads((SIM_DIR / "tests/fixtures/issue-791-paired-pdk.json").read_text())
        self.pin = {"open_pdks_commit": "c6d73a35f524070e85faff4a6a9eef49553ebc2b"}
        self.remote = self.response["environment"]["remote"]
        self.worker = self.remote["worker_environment"]

    def check(self, allow=False):
        mc_run.assert_klt_read_the_pinned_pdk(self.response, _pdk(), self.pin, allow)

    def render(self):
        return "\n".join(mc_run.render_execution_backend({"backend": "batch", "klt_response": self.response}))

    def test_paired_report(self):
        stamp = self.worker["pdk"]["stamp_text"]
        with self.assertRaises(mc_run.HarnessError) as err:
            self.check()
        with contextlib.redirect_stderr(io.StringIO()) as warnings:
            self.check(allow=True)
        for text in (str(err.exception), warnings.getvalue()):
            for expected in (self.remote["job_id"], self.pin["open_pdks_commit"], stamp):
                self.assertIn(expected, text)
        md = self.render()
        self.assertIn(stamp, md)
        self.assertIn("mismatch", md)

    def test_matching_stamps_still_require_the_pin(self):
        self.worker["pdk_stamp_comparison"] = {"status": "match"}
        with self.assertRaises(mc_run.HarnessError):
            self.check()  # pinned client, unpinned worker
        self.response["provenance"]["pdk"]["version"] = self.worker["pdk"]["stamp_text"]
        with self.assertRaises(mc_run.HarnessError):
            self.check()  # both name the same unpinned revision
        version = "open_pdks " + self.pin["open_pdks_commit"]
        self.response["provenance"]["pdk"]["version"] = self.worker["pdk"]["stamp_text"] = version
        self.check()
        self.worker["pdk_stamp_comparison"]["status"] = "mismatch"
        with self.assertRaisesRegex(mc_run.HarnessError, "mismatch"):
            self.check()  # the full SOURCES stamps disagree despite the same open_pdks entry

    def test_pin_on_another_sources_line_is_insufficient(self):
        self.worker["pdk_stamp_comparison"] = {"status": "match"}
        self.worker["pdk"]["stamp_text"] += "\nother_dependency " + self.pin["open_pdks_commit"]
        with self.assertRaises(mc_run.HarnessError):
            self.check()

    def test_missing_or_unusable_executed_stamp(self):
        self.worker["pdk_stamp_comparison"] = {"status": "match"}
        stamp = "open_pdks " + self.pin["open_pdks_commit"]
        for pdk in (
            None,
            "invalid",
            {},
            {"stamp_scope": "image", "stamp_text": stamp},
            {"stamp_scope": "executed", "stamp_text": 17},
            {"stamp_scope": "executed", "stamp_text": "no revision"},
        ):
            with self.subTest(pdk=pdk):
                self.worker["pdk"] = pdk
                with self.assertRaisesRegex(mc_run.HarnessError, "unavailable"):
                    self.check()
                with contextlib.redirect_stderr(io.StringIO()) as warnings:
                    self.check(allow=True)
                self.assertIn("unavailable", warnings.getvalue())
                self.assertIn("unavailable", self.render())

    def test_backend_supplies_execution_context_for_older_responses(self):
        self.response.pop("environment")
        for backend in ("batch", "remote"):
            with self.subTest(backend=backend), self.assertRaisesRegex(mc_run.HarnessError, "unavailable"):
                mc_run.assert_klt_read_the_pinned_pdk(self.response, _pdk(), self.pin, False, backend=backend)
        for backend in ("local", "local-parallel"):
            mc_run.assert_klt_read_the_pinned_pdk(self.response, _pdk(), self.pin, False, backend=backend)


class TestMcReportModule(unittest.TestCase):
    """Issue #880: Markdown formatting lives in sibling module `_mc_report`."""

    EXPORTED_FUNCTIONS = (
        "nominal_vs_spread",
        "render_nominal_vs_spread",
        "render_execution_backend",
        "fmt_or_na",
        "render_record",
    )

    COMMITTED_RECORDS = (
        (
            "nominal",
            SIM_DIR / "mc-output-accuracy" / "records" / "20260925-131502-808cece.json",
            6440,
            "7ae9e890b641bd03db5ceb4691b7bf3b42562ce12c982c7fb6c68ed445de746e",
        ),
        (
            "negative_control",
            SIM_DIR / "mc-output-accuracy-negctl" / "records" / "20260927-092313-227be3e.json",
            10292,
            "9d89041f56644e7fea430191f35c1e5f7fd08d52ba0e317f22c3351a11199a8d",
        ),
        (
            "ic_screen",
            SIM_DIR / "mc-ic-screen-a" / "records" / "20260925-145526-5168438.json",
            12489,
            "81707f27ca7de64b8f8f5378112cb111ba7136034f2d2ff2c0fdff1377ba8bae",
        ),
    )

    def test_module_imports_only_statistics_and_record_common(self):
        import _mc_report

        tree = ast.parse(Path(_mc_report.__file__).read_text(encoding="utf-8"))
        imported_modules = set()
        record_common_names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_modules.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_modules.add(node.module)
                if node.module == "_record_common":
                    record_common_names.update(alias.name for alias in node.names)
        self.assertEqual(imported_modules - {"__future__"}, {"statistics", "_record_common"})
        self.assertEqual(
            record_common_names,
            {"WorkerPdkStamp", "render_record_footer", "render_record_header"},
        )

    def test_mc_run_reexports_functions_from_mc_report(self):
        import _mc_report

        for name in self.EXPORTED_FUNCTIONS:
            with self.subTest(name=name):
                self.assertIs(getattr(mc_run, name), getattr(_mc_report, name))
                self.assertEqual(getattr(_mc_report, name).__module__, "_mc_report")

    def test_renders_committed_records_byte_for_byte(self):
        import _mc_report

        for mode, record_path, expected_bytes, expected_sha256 in self.COMMITTED_RECORDS:
            with self.subTest(mode=mode):
                record = json.loads(record_path.read_text(encoding="utf-8"))
                rendered = _mc_report.render_record(record).encode("utf-8")
                self.assertEqual(len(rendered), expected_bytes)
                self.assertEqual(hashlib.sha256(rendered).hexdigest(), expected_sha256)

    def test_cli_help_exercises_script_imports(self):
        proc = subprocess.run(
            [sys.executable, str(SIM_DIR / "bin" / "mc-run.py"), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("usage: mc-run.py", proc.stdout)


if __name__ == "__main__":
    unittest.main()
