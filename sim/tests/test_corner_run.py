"""Unit coverage for sim/bin/corner-run.py's pure helper functions.

PDK-free by design (no ngspice/xschem/ciel required) so this runs on every
`npm run check:ci` invocation, including in CI where the sky130 PDK is not
installed -- see sim/selftest.sh stage 1/3.

corner-run.py is loaded by file path (not `import corner_run`) because the
CLI convention keeps the hyphenated `corner-run.py` filename, matching the
sibling sky130-bandgap repo's harness. That loader, the mocked `klt sim` fakes
and the scratch-repo `BatchHarness` live in `_batch_test_harness.py`; the
batch and window-grid suites built on them are `test_corner_run_batch.py` and
`test_corner_run_window_grid.py` (issue #871).
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _batch_test_harness import SIM_DIR, BatchHarness, SMOKE_NETLIST, corner_run, _pdk_env


class TestLocalRunnerModule(unittest.TestCase):
    def test_cli_reexports_local_helpers(self):
        import _corner_local

        for name in (
            "leg_measurement_name",
            "expand_measurements",
            "load_experiment",
            "build_matrix",
            "fmt_spice_value",
            "window_leg_lines",
            "build_deck",
            "MEAS_RE",
            "parse_measurements",
            "signal_name",
            "exit_note",
            "run_corner",
            "GRID_FAILURE_CAP",
            "grid_coverage",
            "spread_checks",
        ):
            self.assertIs(getattr(corner_run, name), getattr(_corner_local, name), name)

    def test_local_import_and_soft_release_probe_do_not_load_batch_or_reporting(self):
        # Use a fresh interpreter since the batch test harness already imported the CLI.
        probe = """
import runpy, sys
import _corner_local
screen = runpy.run_path('enp-soft-release-709.py')
assert 'importlib' not in screen
assert screen['run_corner'] is _corner_local.run_corner
assert screen['load_experiment'] is _corner_local.load_experiment
print(sorted(name for name in sys.modules if name.startswith(('_batch_', 'batch_'))
             or name in {'_corner_report', '_evidence_store'}))
"""
        result = subprocess.run(
            [sys.executable, "-c", probe], cwd=SIM_DIR / "bin", capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "[]")

    def test_mixed_grid_failures_keep_their_details_order_and_cap(self):
        leg = {"id": "load", "cout_f": 1e-6, "esr_ohm": 0.01}
        measurement = corner_run.Measurement(
            "peak", "v(out)", max=2.0, leg="load", direction="rise", cout_f=1e-6, esr_ohm=0.01
        )
        exp = corner_run.Experiment(
            SIM_DIR, {"window_grid": {"legs": [leg]}, "ramp_monotonicity": {"legs": [leg]}}, [measurement]
        )
        corners = [corner_run.Corner("tt", i, 3.3) for i in range(corner_run.GRID_FAILURE_CAP // 2 + 4)]
        ramp_name = "ramp_drawdown_load_v"
        results = [
            {
                "corner_id": corners[0].id,
                "measurements": [
                    {"name": "peak", "value": float("nan")},
                    {"name": ramp_name, "value": float("inf")},
                ],
            },
            {
                "corner_id": corners[1].id,
                "measurements": [
                    {"name": "peak", "value": 3.0, "pass": True},
                    {"name": ramp_name, "value": 0.5, "pass": False, "reason": "drawdown"},
                ],
            },
            {
                "corner_id": corners[2].id,
                "measurements": [
                    {"name": "peak", "value": 1.8, "pass": True},
                    {"name": ramp_name, "value": 0, "pass": True},
                ],
            },
        ]
        coverage = corner_run.grid_coverage(exp, results, corners)
        # Measurements precede ramp checks within each corner. The third corner passes.
        failing_corners = [corners[0], corners[1], *corners[3:]]
        expected_rows = [(c.id, name) for c in failing_corners for name in ("peak", ramp_name)]
        failures = coverage["failures"]
        self.assertEqual(
            [(f["corner_id"], f["measurement"]) for f in failures],
            expected_rows[: corner_run.GRID_FAILURE_CAP],
        )
        details = [
            ("non-finite", None, "value is NaN/inf"),
            ("non-finite", None, "value is NaN/inf"),
            ("fail", 3.0, "above max 2"),
            ("fail", 0.5, "drawdown"),
            ("missing", None, "no result for this condition"),
            ("missing", None, "no valid ramp-monotonicity trace for this condition"),
        ]
        for i, (status, value, reason) in enumerate(details):
            corner = failing_corners[i // 2]
            name = expected_rows[i][1]
            self.assertEqual(
                failures[i],
                {
                    "corner_id": corner.id,
                    "process": "tt",
                    "temperature_c": corner.temp_c,
                    "supply_v": 3.3,
                    "leg": "load",
                    "cout_f": 1e-6,
                    "esr_ohm": 0.01,
                    "direction": "rise" if name == "peak" else "ramp",
                    "measurement": name,
                    "status": status,
                    "value": value,
                    "reason": reason,
                },
            )
        self.assertEqual(coverage["n_failing_or_missing"], len(expected_rows))
        self.assertEqual(coverage["failures_truncated"], len(expected_rows) - len(failures))
        self.assertEqual(coverage["conditions_expected"], 2 * len(corners))
        self.assertEqual(coverage["conditions_evaluated"], 4)
        self.assertEqual(coverage["conditions_passing"], 2)


class TestToolVersionPin(unittest.TestCase):
    """Issue #291: ngspice/xschem versions are declared in sim/pdk.json and checked."""

    def test_parse_versions(self):
        self.assertEqual(
            corner_run.parse_tool_version("ngspice", "ngspice-42 : Circuit level simulation program"), "42"
        )
        self.assertEqual(corner_run.parse_tool_version("xschem", "XSCHEM V3.4.4"), "3.4.4")
        self.assertIsNone(corner_run.parse_tool_version("xschem", "not found"))

    def test_compare_flags_only_drift(self):
        declared = {"ngspice": "42", "xschem": "3.4.4"}
        ok = {"ngspice": "ngspice-42 : x", "xschem": "XSCHEM V3.4.4"}
        self.assertEqual(corner_run.compare_tool_versions(declared, ok), [])
        drift = corner_run.compare_tool_versions(declared, {**ok, "xschem": "XSCHEM V3.4.5"})
        self.assertEqual(drift, [("xschem", "3.4.4", "3.4.5")])
        gone = corner_run.compare_tool_versions(declared, {"ngspice": "ngspice-42 : x"})
        self.assertEqual([d[0] for d in gone], ["xschem"])

    def test_pin_declares_tools(self):
        self.assertEqual(set(corner_run.declared_tool_versions(corner_run.load_pin())), {"ngspice", "xschem"})

    def _check_env(self, require_pdk, xschem_line):
        lines = {"ngspice": "ngspice-42 : x", "xschem": xschem_line, "ciel": "2.6.1"}
        pdk = mock.Mock(matches_pin=True, installed_commit="c", dir="d", lib_file="l")
        with mock.patch.object(corner_run.shutil, "which", return_value="/bin/x"), \
             mock.patch.object(_pdk_env, "first_line", side_effect=lambda cmd: lines[cmd[0]]), \
             mock.patch.object(_pdk_env, "load_pin", return_value={"tools": {"ngspice": "42", "xschem": "3.4.4"}}), \
             mock.patch.object(_pdk_env, "resolve_pdk", return_value=pdk), \
             mock.patch("builtins.print") as pr:
            rc = corner_run.check_env(require_pdk=require_pdk)
        return rc, "\n".join(str(c.args[0]) for c in pr.call_args_list if c.args)

    def test_drift_warns_locally_and_fails_under_require_pdk(self):
        rc, out = self._check_env(False, "XSCHEM V3.4.5")
        self.assertEqual(rc, 0)
        self.assertIn("WARN xschem drifted from declared 3.4.4 to 3.4.5", out)
        rc, out = self._check_env(True, "XSCHEM V3.4.5")
        self.assertEqual(rc, 1)
        self.assertIn("FAIL xschem drifted from declared 3.4.4 to 3.4.5", out)

    def test_baseline_is_clean(self):
        rc, out = self._check_env(True, "XSCHEM V3.4.4")
        self.assertEqual(rc, 0)
        self.assertNotIn("drifted", out)


class TestCornerId(unittest.TestCase):
    def test_id_format(self):
        c = corner_run.Corner(process="tt", temp_c=27.0, supply_v=1.8)
        self.assertEqual(c.id, "tt_27c_1.80v")

    def test_id_negative_temp(self):
        c = corner_run.Corner(process="ss", temp_c=-40.0, supply_v=1.62)
        self.assertEqual(c.id, "ss_-40c_1.62v")

    def test_id_non_integer_temp(self):
        c = corner_run.Corner(process="ff", temp_c=27.5, supply_v=1.98)
        self.assertEqual(c.id, "ff_27.5c_1.98v")


class TestFmtTemp(unittest.TestCase):
    def test_integer_temp_has_no_trailing_zero(self):
        self.assertEqual(corner_run.fmt_temp(125.0), "125")

    def test_negative_temp(self):
        self.assertEqual(corner_run.fmt_temp(-40.0), "-40")


class TestUniqueInOrder(unittest.TestCase):
    def test_dedupes_preserving_first_occurrence_order(self):
        self.assertEqual(
            corner_run.unique_in_order(["tt", "ss", "tt", "ff", "ss"]),
            ["tt", "ss", "ff"],
        )

    def test_empty(self):
        self.assertEqual(corner_run.unique_in_order([]), [])


class TestParseMeasurements(unittest.TestCase):
    def test_parses_meas_lines(self):
        log = "\n".join(
            [
                "some ngspice banner text",
                "meas_vgs = 6.306570e-01",
                "meas_isup = 1.169340e-06",
                "trailing noise",
            ]
        )
        self.assertEqual(
            corner_run.parse_measurements(log),
            {"vgs": 0.630657, "isup": 1.16934e-06},
        )

    def test_ignores_non_measurement_lines(self):
        self.assertEqual(corner_run.parse_measurements("no measurements here"), {})

    def test_handles_negative_values(self):
        log = "meas_delta = -3.5e-02"
        self.assertEqual(corner_run.parse_measurements(log), {"delta": -0.035})


class TestSignalName(unittest.TestCase):
    def test_known_signal(self):
        self.assertEqual(corner_run.signal_name(9), "SIGKILL")

    def test_unknown_signal_number(self):
        self.assertEqual(corner_run.signal_name(999), "signal 999")


class TestExitNote(unittest.TestCase):
    def test_timeout_note(self):
        note = corner_run.exit_note(-1, timed_out=True, killed_by_signal=None)
        self.assertIn("TIMEOUT", note)

    def test_signal_note(self):
        note = corner_run.exit_note(-9, timed_out=False, killed_by_signal=9)
        self.assertIn("SIGKILL", note)
        self.assertIn("OUTSIDE the harness", note)

    def test_clean_exit_has_no_note(self):
        self.assertEqual(corner_run.exit_note(0, timed_out=False, killed_by_signal=None), "")


class TestCsvHelpers(unittest.TestCase):
    def test_csv_list_strips_whitespace(self):
        self.assertEqual(corner_run.csv_list(" tt, ss ,ff"), ["tt", "ss", "ff"])

    def test_csv_floats(self):
        self.assertEqual(corner_run.csv_floats("1.62,1.8,1.98"), [1.62, 1.8, 1.98])


class TestDetectSolverDiagnostic(unittest.TestCase):
    """issue #171: corner-run.py must recognize an ngspice solver-diagnostic
    line rather than grading the corner as if the solve converged cleanly.
    See sim/README.md's "Initial-condition contract" for the three marker
    forms and why they were chosen."""

    def test_detects_singular_matrix(self):
        log = "\n".join(
            ["Note: starting op", "Warning: singular matrix:  check node xldo.ea_cz", "done"]
        )
        self.assertEqual(
            corner_run.detect_solver_diagnostic(log),
            "Warning: singular matrix:  check node xldo.ea_cz",
        )

    def test_detects_dynamic_gmin_stepping_failed(self):
        log = "Warning: Dynamic gmin stepping failed"
        self.assertEqual(corner_run.detect_solver_diagnostic(log), log)

    def test_detects_true_gmin_stepping_failed(self):
        log = "Warning: True gmin stepping failed"
        self.assertEqual(corner_run.detect_solver_diagnostic(log), log)

    def test_detects_out_of_range_for_caret(self):
        log = "Error: 3.683e+157, 2 out of range for ^"
        self.assertEqual(corner_run.detect_solver_diagnostic(log), log)

    def test_clean_log_returns_none(self):
        log = "\n".join(
            [
                "Circuit: * pdk-smoke corner deck",
                "meas_vgs = 6.306570e-01",
                "meas_isup = 1.169340e-06",
            ]
        )
        self.assertIsNone(corner_run.detect_solver_diagnostic(log))

    def test_empty_text_returns_none(self):
        self.assertIsNone(corner_run.detect_solver_diagnostic(""))

    def test_unrelated_out_of_range_form_is_not_matched(self):
        # A fourth ngspice error shape ("out of range for -") seen in some
        # committed logs is a deliberately-not-yet-matched form -- see
        # sim/README.md's "Initial-condition contract" for why the marker
        # set is these three confirmed forms and not a broader catalog.
        log = "Error: inf, -inf out of range for -"
        self.assertIsNone(corner_run.detect_solver_diagnostic(log))

    def test_against_real_committed_diagnostic_log(self):
        # sim/line-regulation/corners/20260925-114251-1f54ca6/ff_-40c_2.97v.log
        # is a real corner-run.py-produced log carrying the exact "singular
        # matrix" fingerprint issue #171 was filed against (issue #171,
        # acceptance criterion 4: verify against existing committed
        # artifacts rather than a fresh matrix re-run).
        log_path = (
            SIM_DIR
            / "line-regulation"
            / "corners"
            / "20260925-114251-1f54ca6"
            / "ff_-40c_2.97v.log"
        )
        text = log_path.read_text()
        diagnostic = corner_run.detect_solver_diagnostic(text)
        self.assertIsNotNone(diagnostic)
        self.assertIn("singular matrix", diagnostic)

    def test_against_real_committed_clean_log(self):
        # sim/pdk-smoke/corners/20260814-000938-42bbf2e/ff_-40c_1.62v.log is a
        # real corner-run.py-produced log with no solver diagnostic -- the
        # known-clean case issue #171's acceptance criterion 4 asks for.
        log_path = (
            SIM_DIR / "pdk-smoke" / "corners" / "20260814-000938-42bbf2e" / "ff_-40c_1.62v.log"
        )
        text = log_path.read_text()
        self.assertIsNone(corner_run.detect_solver_diagnostic(text))


def _fixture_experiment_and_pdk():
    """A run_corner()-shaped fixture: no PDK, no ngspice, no manifest on disk."""
    exp = corner_run.Experiment(
        dir=SIM_DIR / "pdk-smoke",  # any real dir; not read by run_corner itself
        raw={
            "slug": "test-solver-diagnostic",
            "claim": "unit test fixture",
            "schematic": "testbench/tb_pdk_smoke.sch",
            "corners": {},
            "measurements": [],
            "deck": {},
        },
    )
    exp.measurements = [
        corner_run.Measurement(name="vout", expr="v(vout)", unit="V", min=1.0, max=2.0)
    ]
    pdk = corner_run.Pdk(
        pin={},
        root=Path("/tmp/pdk-root"),
        variant="sky130A",
        dir=Path("/tmp/pdk-root/sky130A"),
        installed_commit="deadbeef",
        lib_file=Path("/tmp/pdk-root/sky130A/libs.tech/combined/sky130.lib.spice"),
    )
    corner = corner_run.Corner(process="tt", temp_c=27.0, supply_v=1.8)
    return exp, pdk, corner


def _run_corner_with_fake_ngspice(stdout: str, stderr: str = "", spiceinit: str | None = None):
    """Drive run_corner() against a stubbed ngspice, returning (result, log_text).

    `spiceinit`, when given, is written to `.spiceinit` in the scratch run
    directory first -- mirroring what main() does before the corner loop
    (`shutil.copyfile(SPICEINIT_FILE, run_dir / ".spiceinit")`).
    """
    exp, pdk, corner = _fixture_experiment_and_pdk()
    fake_proc = subprocess.CompletedProcess(
        args=["ngspice", "-b"], returncode=0, stdout=stdout, stderr=stderr
    )
    # run_corner() computes log_path.relative_to(REPO_ROOT) for the
    # returned record, so the scratch dir must live under REPO_ROOT.
    with tempfile.TemporaryDirectory(dir=corner_run.REPO_ROOT) as td:
        run_dir = Path(td)
        if spiceinit is not None:
            (run_dir / ".spiceinit").write_text(spiceinit)
        log_path = run_dir / "corner.log"
        with mock.patch.object(corner_run.subprocess, "run", return_value=fake_proc):
            result = corner_run.run_corner(exp, pdk, corner, [], run_dir, log_path, 60)
        log_text = log_path.read_text()
    return result, log_text


class TestRunCornerSolverDiagnostic(unittest.TestCase):
    """issue #171: run_corner() must force a corner to FAIL when ngspice
    emits a solver diagnostic, regardless of whether its measurements happen
    to pass their bounds, with a reason distinct from an ordinary
    measurement-bound failure -- and must not disturb the log's raw
    stdout/stderr."""

    def _run(self, stdout: str, stderr: str = ""):
        return _run_corner_with_fake_ngspice(stdout, stderr)

    def test_diagnostic_forces_fail_even_when_measurement_passes(self):
        stdout = (
            "meas_vout = 1.500000e+00\n"
            "Warning: singular matrix:  check node xldo.ea_cz\n"
        )
        result, log_text = self._run(stdout)

        # The measurement itself is within [1.0, 2.0] ...
        self.assertTrue(result["measurements"][0]["pass"])
        # ... but the corner must still FAIL, because of the diagnostic.
        self.assertFalse(result["pass"])
        self.assertEqual(
            result["solver_diagnostic"],
            "Warning: singular matrix:  check node xldo.ea_cz",
        )
        # Raw ngspice stdout/stderr is still shown unchanged in the log.
        self.assertIn("Warning: singular matrix:  check node xldo.ea_cz", log_text)
        self.assertIn("meas_vout = 1.500000e+00", log_text)
        self.assertIn("# result: FAIL", log_text)

    def test_no_diagnostic_leaves_verdict_on_measurement_bounds(self):
        stdout = "meas_vout = 1.500000e+00\n"
        result, log_text = self._run(stdout)

        self.assertTrue(result["pass"])
        self.assertIsNone(result["solver_diagnostic"])
        self.assertIn("# result: PASS", log_text)

    def test_diagnostic_reason_not_overwritten_by_measurement_bound_failure(self):
        # A corner whose measurement is ALSO out of bounds, and which ALSO
        # emits a diagnostic -- both reasons must be independently visible,
        # not one silently replacing the other.
        stdout = "meas_vout = 9.000000e+00\nWarning: Dynamic gmin stepping failed\n"
        result, _log_text = self._run(stdout)

        self.assertFalse(result["pass"])
        self.assertFalse(result["measurements"][0]["pass"])
        self.assertEqual(result["measurements"][0]["reason"], "above max 2")
        self.assertEqual(result["solver_diagnostic"], "Warning: Dynamic gmin stepping failed")


class TestCornerLogRecordsSpiceinit(unittest.TestCase):
    """issue #190: the deck is only half of what ngspice was given -- it also
    reads `.spiceinit` from the run directory, and `option klu` in there
    decides whether a corner emits a singular-matrix diagnostic at all. A
    corner log must therefore record that second input and must not claim the
    deck alone is the "exact input"."""

    SPICEINIT = "* test settings\nset ngbehavior=hsa\noption klu\n"

    def test_log_embeds_the_spiceinit_that_was_in_the_run_directory(self):
        _result, log_text = self._run_with_spiceinit()
        self.assertIn("# ==== .spiceinit (2nd input:", log_text)
        for line in self.SPICEINIT.splitlines():
            self.assertIn(f"| {line}", log_text)

    def test_log_records_the_spiceinit_hash(self):
        _result, log_text = self._run_with_spiceinit()
        digest = hashlib.sha256(self.SPICEINIT.encode("utf-8")).hexdigest()
        self.assertIn(f"# sha256: {digest}", log_text)

    def test_embedded_hash_tracks_the_file_contents(self):
        # A different `.spiceinit` must produce a different recorded hash --
        # i.e. the record reflects the settings this run actually used, not a
        # constant baked into the runner.
        _r1, log_a = self._run_with_spiceinit()
        _r2, log_b = _run_corner_with_fake_ngspice(
            "meas_vout = 1.500000e+00\n", spiceinit=self.SPICEINIT + "option noklu\n"
        )
        hash_a = re.search(r"# sha256: ([0-9a-f]{64})", log_a).group(1)
        hash_b = re.search(r"# sha256: ([0-9a-f]{64})", log_b).group(1)
        self.assertNotEqual(hash_a, hash_b)

    def test_missing_spiceinit_is_recorded_as_missing_not_silently_omitted(self):
        _result, log_text = _run_corner_with_fake_ngspice("meas_vout = 1.500000e+00\n")
        self.assertIn("# ==== .spiceinit (2nd input:", log_text)
        self.assertIn("NOT PRESENT", log_text)

    def test_deck_header_does_not_claim_to_be_the_whole_input(self):
        _result, log_text = self._run_with_spiceinit()
        self.assertNotIn("exact input given to ngspice", log_text)
        self.assertIn("# ==== deck (1st input:", log_text)

    def test_log_tells_the_reader_how_to_reproduce_the_corner(self):
        _result, log_text = self._run_with_spiceinit()
        self.assertIn("ngspice -b tt_27c_1.80v.spice", log_text)
        self.assertIn("`.spiceinit` in the SAME directory", log_text)

    def test_real_repo_spiceinit_is_what_the_provenance_block_hashes(self):
        prov = corner_run.spiceinit_provenance()
        self.assertEqual(prov["spiceinit_file"], "sim/spiceinit")
        self.assertEqual(
            prov["spiceinit_sha256"],
            hashlib.sha256((SIM_DIR / "spiceinit").read_bytes()).hexdigest(),
        )

    def test_rendered_record_names_the_solver_config(self):
        record = _minimal_record()
        record["tools"].update(corner_run.spiceinit_provenance())
        md = corner_run.render_record(record)
        self.assertIn("ngspice init settings", md)
        self.assertIn(record["tools"]["spiceinit_sha256"], md)

    def test_rendered_record_survives_a_pre_190_record_without_the_field(self):
        # Records minted before #190 carry no spiceinit fields; re-rendering
        # one must not crash (sim/ is append-only -- old records stay as-is).
        md = corner_run.render_record(_minimal_record())
        self.assertNotIn("ngspice init settings", md)

    def _run_with_spiceinit(self):
        return _run_corner_with_fake_ngspice(
            "meas_vout = 1.500000e+00\n", spiceinit=self.SPICEINIT
        )


def _minimal_record() -> dict:
    """The smallest record dict render_record() accepts (no spiceinit fields)."""
    return {
        "record_id": "20260101-000000-abcdef0",
        "timestamp": "2026-01-01T00:00:00Z",
        "author": "unit-test",
        "supersedes": "",
        "experiment": {
            "slug": "unit-test",
            "title": "unit test fixture",
            "claim": "none",
            "provenance": "schematic",
            "provenance_source": "sim/pdk-smoke/testbench/tb_pdk_smoke.sch",
            "statistical_convention": "N/A",
        },
        "pdk": {
            "root": "/tmp/pdk-root",
            "variant": "sky130A",
            "installed_commit": "deadbeef",
            "pinned_commit": "deadbeef",
            "matches_pin": True,
            "lib_file": "/tmp/pdk-root/sky130A/libs.tech/combined/sky130.lib.spice",
        },
        "tools": {
            "ngspice": "ngspice-44",
            "xschem": "xschem 3.4.5",
            "platform": "Linux 6.0 x86_64",
            "python": "3.11.0",
        },
        "git": {"sha": "abcdef0", "branch": "main", "dirty": False},
        "matrix": {
            "process": ["tt"],
            "temperature_c": [27.0],
            "supply_v": [1.8],
            "n_points": 1,
            "is_subset": False,
            "subset_reason": "",
            "points": [["tt", 27.0, 1.8]],
            "point_ids": ["tt_27c_1.80v"],
        },
        "corners": [],
        "spread_checks": [],
        "overall_pass": True,
        "links": {
            "testbench": "sim/pdk-smoke/testbench/tb_pdk_smoke.sch",
            "manifest": "sim/pdk-smoke/experiment.json",
            "netlist_snapshot": "sim/pdk-smoke/netlist-snapshots/x.spice",
            "corners_dir": "sim/pdk-smoke/corners/x/",
            "json": "sim/pdk-smoke/records/x.json",
            "record": "sim/pdk-smoke/records/x.md",
        },
    }


class TestEvalXschemExprs(unittest.TestCase):
    """xschem 3.4.4 writes raw expr('...') templates; ngspice 42 cannot read
    them (issue #288). They must evaluate to what xschem 3.4.7 writes."""

    RAW = (
        "XM1 VG VG 0 0 sky130_fd_pr__nfet_01v8 L=0.5 W=2 nf=1 "
        "ad=expr('int((@nf + 1)/2) * @W / @nf * 0.29') as=expr('int((@nf + 2)/2) * @W / @nf * 0.29')\n"
        "+ pd=expr('2*int((@nf + 1)/2) * (@W / @nf + 0.29)') ps=expr('2*int((@nf + 2)/2) * (@W / @nf + 0.29)') "
        "nrd=expr('0.29 / @W ')\n"
        "+ nrs=expr('0.29 / @W ') sa=0 sb=0 sd=0 mult=1 m=1\n"
    )

    def test_matches_xschem_347_output(self):
        text, n = corner_run.eval_xschem_exprs(self.RAW)
        self.assertEqual(n, 6)
        self.assertNotIn("expr(", text)
        for want in ("ad=0.58", "as=0.58", "pd=4.58", "ps=4.58", "nrd=0.145", "nrs=0.145"):
            self.assertIn(want, text)

    def test_noop_without_expr(self):
        plain = "R1 VDD VG 1meg m=1\nV1 VDD 0 'vsup'\n"
        self.assertEqual(corner_run.eval_xschem_exprs(plain), (plain, 0))

    def test_unknown_parameter_left_visible(self):
        raw = "X1 a b m W=2 ad=expr('@nope * 2')\n"
        text, n = corner_run.eval_xschem_exprs(raw)
        self.assertEqual((text, n), (raw, 0))

    def test_refuses_unsafe_expression(self):
        raw = "X1 a b m W=2 ad=expr('__import__(1)')\n"
        self.assertEqual(corner_run.eval_xschem_exprs(raw)[1], 0)


class TestPdkResolution(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.home = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.pin = corner_run.load_pin()
        self.stack.enter_context(mock.patch.dict(os.environ, HOME=str(self.home)))
        os.environ.pop("PDK_ROOT", None)
        os.environ.pop("PDK", None)
        self.store = Path(self.pin["default_pdk_root"]).expanduser()
        self.pinned = self.store / "versions" / self.pin["open_pdks_commit"]

    def install_variant(self, root, variant):
        library = root / variant / self.pin["ngspice_lib"]
        library.parent.mkdir(parents=True)
        library.touch()

    def test_missing_requested_variant_allows_deliberate_off_pin_run(self):
        # Ciel can report the pin's path even if only another variant exists there.
        self.install_variant(self.pinned, "sky130A")
        os.environ["PDK"] = "sky130B"
        enabled = self.store / "versions" / "other-build"
        self.install_variant(enabled, "sky130B")
        (self.store / "sky130B").symlink_to(enabled / "sky130B")
        self.stack.enter_context(mock.patch.object(_pdk_env, "ciel_path", return_value=self.pinned))

        netlist = self.home / "smoke.spice"
        netlist.write_text(SMOKE_NETLIST)
        self.stack.enter_context(mock.patch.object(corner_run, "BUILD_DIR", self.home / "build"))
        netlister = self.stack.enter_context(
            mock.patch.object(corner_run, "netlist_with_xschem", return_value=netlist)
        )
        args = [str(SIM_DIR / "pdk-smoke"), "--dry-run"]
        with self.assertRaisesRegex(corner_run.HarnessError, "--allow-pdk-mismatch"):
            corner_run.main(args)
        netlister.assert_not_called()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(corner_run.main([*args, "--allow-pdk-mismatch"]), 0)
        pdk = netlister.call_args.args[2]
        self.assertEqual(pdk.dir, self.store / "sky130B")
        self.assertEqual(pdk.installed_commit, "other-build")

    def test_installed_pin_and_explicit_root_precedence(self):
        variant = self.pin["variant"]
        self.install_variant(self.pinned, variant)
        with mock.patch.object(_pdk_env, "ciel_path", return_value=self.pinned):
            self.assertTrue(corner_run.resolve_pdk(self.pin).matches_pin)
        os.environ["PDK_ROOT"] = str(self.home / "explicit")
        with mock.patch.object(_pdk_env, "ciel_path") as lookup:
            with self.assertRaisesRegex(corner_run.HarnessError, "no PDK at .*explicit"):
                corner_run.resolve_pdk(self.pin)
            lookup.assert_not_called()

    @unittest.skipUnless(shutil.which("tclsh"), "requires tclsh")
    def test_xschemrc_sources_the_configured_default_with_no_environment(self):
        pdk_rc = self.store / self.pin["variant"] / self.pin["xschem_pdk_rc"]
        pdk_rc.parent.mkdir(parents=True)
        pdk_rc.write_text("puts [info script]\n")
        project_rc = shutil.copy(SIM_DIR / "xschemrc", self.home)
        result = subprocess.run(["tclsh", project_rc], capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), str(pdk_rc))


class TestBoundInclusivity(BatchHarness):
    """Issue #335: explicit per-bound inclusivity, one grader for every path."""

    @staticmethod
    def meas(**kw):
        return corner_run.Measurement(name="x", expr="x", **kw)

    def test_strict_upper_equality_fails_inclusive_passes(self):
        strict = self.meas(max=0.3, max_inclusive=False)
        incl = self.meas(max=0.3)
        self.assertFalse(corner_run.grade_bounds(strict, 0.3)[0])
        self.assertTrue(corner_run.grade_bounds(strict, 0.2999)[0])
        self.assertFalse(corner_run.grade_bounds(strict, 0.3001)[0])
        self.assertTrue(corner_run.grade_bounds(incl, 0.3)[0])
        self.assertFalse(corner_run.grade_bounds(incl, 0.3001)[0])

    def test_strict_lower_equality_fails_inclusive_passes(self):
        strict = self.meas(min=50, min_inclusive=False)
        incl = self.meas(min=50)
        self.assertFalse(corner_run.grade_bounds(strict, 50.0)[0])
        self.assertTrue(corner_run.grade_bounds(strict, 50.0001)[0])
        self.assertFalse(corner_run.grade_bounds(strict, 49.9999)[0])
        self.assertTrue(corner_run.grade_bounds(incl, 50.0)[0])

    def test_zero_valued_bounds_are_enforced(self):
        # 0 is a real bound, not "unset"
        self.assertFalse(corner_run.grade_bounds(self.meas(min=0, min_inclusive=False), 0.0)[0])
        self.assertTrue(corner_run.grade_bounds(self.meas(min=0), 0.0)[0])
        self.assertFalse(corner_run.grade_bounds(self.meas(min=0), -1e-12)[0])
        self.assertFalse(corner_run.grade_bounds(self.meas(max=0, max_inclusive=False), 0.0)[0])
        self.assertTrue(corner_run.grade_bounds(self.meas(max=0), 0.0)[0])
        self.assertFalse(corner_run.grade_bounds(self.meas(max=0), 1e-12)[0])

    def test_flags_without_a_bound_are_inert_and_default_is_inclusive(self):
        m = self.meas()
        self.assertTrue(m.min_inclusive and m.max_inclusive)
        self.assertTrue(corner_run.grade_bounds(self.meas(min_inclusive=False), 1.0)[0])

    def test_missing_and_nonfinite_fail(self):
        m = self.meas(max=1.0, max_inclusive=False)
        self.assertFalse(corner_run.grade_bounds(m, None)[0])
        for v in (float("nan"), float("inf"), float("-inf")):
            self.assertFalse(corner_run.grade_bounds(self.meas(), v)[0], v)

    def test_malformed_policy_fails_clearly(self):
        for kw in ({"max": 1.0, "max_inclusive": "false"}, {"min": 1.0, "min_inclusive": 0},
                   {"min": 1.0, "min_inclusive": None}):
            with self.assertRaisesRegex(corner_run.HarnessError, r"_inclusive must be a JSON boolean"):
                corner_run.grade_bounds(self.meas(**kw), 1.0)
        with self.assertRaisesRegex(corner_run.HarnessError, "finite number or null"):
            corner_run.grade_bounds(self.meas(max="0.3"), 0.1)

    def test_unknown_flag_spelling_is_rejected_at_load(self):
        with self.assertRaises(TypeError):
            corner_run.Measurement(name="x", expr="x", max_exclusive=True)

    def test_batch_path_agrees_with_local_grader(self):
        exp = corner_run.load_experiment(self.exp_dir)
        group = corner_run.group_batch_requests([corner_run.Corner("tt", 27.0, 1.8)], True)[0]
        vgs_m = next(m for m in exp.measurements if m.name == "vgs")
        isup_m = next(m for m in exp.measurements if m.name == "isup")
        cases = [(True, True), (False, True), (True, False), (False, False)]
        for lo_i, hi_i in cases:
            for vgs in (vgs_m.min, vgs_m.max, 0.6, vgs_m.min - 1e-6, vgs_m.max + 1e-6, float("nan"), None):
                vgs_m.min_inclusive, vgs_m.max_inclusive = lo_i, hi_i
                logp = self.tmp / "l.log"
                logp.write_text("ok\n")
                ms = [{"name": "meas_isup", "value": 1e-8}]
                if vgs is not None:
                    ms.append({"name": "meas_vgs", "value": vgs})
                resp = {"corners": [{"process": "tt", "temperature_c": 27, "status": "pass",
                                     "artifacts": {"log": str(logp)}, "measurements": ms}]}
                res, _ = corner_run.normalize_batch_response(exp, group, resp, self.tmp, 300)
                chk = next(c for c in res[0]["measurements"] if c["name"] == "vgs")
                self.assertEqual(chk["pass"], corner_run.grade_bounds(vgs_m, vgs)[0], (lo_i, hi_i, vgs))
                self.assertIs(chk["min_inclusive"], lo_i)  # serialized with the check
                self.assertIs(chk["max_inclusive"], hi_i)
        self.assertIsNotNone(isup_m)

    def test_window_grid_expansion_carries_policy(self):
        raw = {"measurements": [{"name": "t", "expr": "e", "max": 1, "max_inclusive": False,
                                 "per_leg": True}],
               "window_grid": {"legs": [{"id": "a", "cout_f": 1e-6, "esr_ohm": 0.0},
                                        {"id": "b", "cout_f": 2e-6, "esr_ohm": 0.1}]}}
        ms = corner_run.expand_measurements(raw)
        self.assertEqual(len(ms), 2)
        for m in ms:
            self.assertFalse(corner_run.grade_bounds(m, 1.0)[0])
            self.assertTrue(corner_run.grade_bounds(m, 0.5)[0])

    def test_policy_only_change_alters_fingerprint_and_legacy_is_stable(self):
        from _record_common import pvt_input_sections
        base = {"measurements": [{"name": "d", "expr": "e", "min": None, "max": 0.3}]}

        def sec(m):
            return pvt_input_sections({"measurements": [m]}, None)["measurements"]

        legacy = sec(base["measurements"][0])
        # omitted == explicit default: identical to the pre-#335 digest (legacy records stay fresh)
        self.assertEqual(legacy, sec({**base["measurements"][0], "max_inclusive": True}))
        strict = sec({**base["measurements"][0], "max_inclusive": False})
        self.assertNotEqual(legacy, strict)
        self.assertNotEqual(strict, sec({**base["measurements"][0], "min_inclusive": False}))
        self.assertNotEqual(legacy, sec({**base["measurements"][0], "max_inclusive": "false"}))
        # pinned legacy digest: the exact pre-#335 canonicalisation of this entry
        from _record_common import canonical_digest
        self.assertEqual(
            legacy,
            canonical_digest({"measurements": [{"name": "d", "expr": "e", "min": None, "max": 0.3}],
                              "spread_checks": []}),
        )

    def test_shipped_strict_manifests_match_ratified_rows(self):
        expect = {
            "dropout-vs-load": {"dropout_v": "max_inclusive"},
            "psrr-dc": {n: "min_inclusive" for n in (
                "psrr_1khz_1ma_db", "psrr_100khz_1ma_db", "psrr_1khz_50ma_db", "psrr_100khz_50ma_db")},
            "iq": {"iq_no_load_ua": "max_inclusive", "iq_full_load_ua": "max_inclusive"},
            "load-regulation": {"load_reg_v": "max_inclusive", "load_reg_pct": "max_inclusive"},
            "line-regulation": {"line_reg_1ma_mv_per_v": "max_inclusive",
                                "line_reg_50ma_mv_per_v": "max_inclusive"},
            "enable-shutdown": {"iq_shutdown_static_ua": "max_inclusive",
                                "iq_shutdown_after_edge_ua": "max_inclusive"},
        }
        for slug, strict in expect.items():
            raw = json.loads((SIM_DIR / slug / "experiment.json").read_text())
            for m in raw["measurements"]:
                for flag in ("min_inclusive", "max_inclusive"):
                    self.assertEqual(m.get(flag) is False, strict.get(m["name"]) == flag, (slug, m["name"], flag))
            corner_run.load_experiment(SIM_DIR / slug)


class TestGradeCheck(unittest.TestCase):
    """Issue #736: one measurement-check row builder for every backend (local
    run_corner, standard batch, startup ramp-trace, endpoint) -- the same ten
    keys in the same order, the window-grid leg fields when the measurement is
    per-leg, and `grade_bounds`'s own verdict. Only the missing-value reason
    is caller-supplied."""

    SHARED_KEYS = ["name", "expr", "unit", "value", "min", "max",
                   "min_inclusive", "max_inclusive", "pass", "reason"]

    @staticmethod
    def meas(**kw):
        return corner_run.Measurement(name="x", expr="x", unit="V", **kw)

    def test_row_keys_and_order_match_the_recorded_schema(self):
        self.assertEqual(list(corner_run.grade_check(self.meas(), 1.0)), self.SHARED_KEYS)
        m = corner_run.Measurement(
            name="x", expr="x", leg="c330n_0ma_esr0", cout_f=3.3e-7, esr_ohm=0.0, direction="up"
        )
        self.assertEqual(
            list(corner_run.grade_check(m, 1.0)),
            self.SHARED_KEYS + ["leg", "cout_f", "esr_ohm", "direction"],
        )

    def test_bounds_verdicts_are_grade_bounds_own(self):
        m = self.meas(max=0.3, max_inclusive=False)
        for v, want in ((0.2, True), (0.3, False), (0.4, False)):
            d = corner_run.grade_check(m, v)
            self.assertIs(d["pass"], want, v)
            self.assertEqual(d["value"], v)
            self.assertEqual(d["reason"], "" if want else corner_run.grade_bounds(m, v)[1])

    def test_nonfinite_values_fail_without_missing_reason_substitution(self):
        for v in (float("nan"), float("inf"), float("-inf")):
            d = corner_run.grade_check(self.meas(), v, missing_reason="caller reason")
            self.assertIs(d["pass"], False, v)
            self.assertTrue(math.isnan(d["value"]) if v != v else d["value"] == v)
            self.assertEqual(d["reason"], "non-finite measurement value")

    def test_missing_value_reason_and_its_caller_override(self):
        m = self.meas()
        d = corner_run.grade_check(m, None)
        self.assertIs(d["pass"], False)
        self.assertIsNone(d["value"])
        self.assertEqual(d["reason"], "measurement not found in ngspice output")
        d = corner_run.grade_check(m, None, missing_reason="measurement not found in klt sim response")
        self.assertEqual(d["reason"], "measurement not found in klt sim response")

    def test_missing_reason_is_inert_for_a_present_value(self):
        m = self.meas(max=0.5)
        self.assertEqual(corner_run.grade_check(m, 0.9, missing_reason="caller reason")["reason"],
                         "above max 0.5")
        self.assertEqual(corner_run.grade_check(m, 0.1, missing_reason="caller reason")["reason"], "")

    def test_leg_fields_follow_the_leg_measurement_only(self):
        m = corner_run.Measurement(
            name="x", expr="x", leg="c330n_0ma_esr0", cout_f=3.3e-7, esr_ohm=0.0, direction="up"
        )
        d = corner_run.grade_check(m, 1.0)
        self.assertEqual((d["leg"], d["cout_f"], d["esr_ohm"], d["direction"]),
                         ("c330n_0ma_esr0", 3.3e-7, 0.0, "up"))
        self.assertNotIn("leg", corner_run.grade_check(self.meas(), 1.0))


class TestLoadRegulationManifestGate(unittest.TestCase):
    """Issue #364: the ACTUAL load-regulation manifest, graded by the shared
    grade_bounds, must gate both settled endpoints on the Output window and
    treat the ratified delta maxima as strict."""

    @classmethod
    def setUpClass(cls):
        exp = corner_run.load_experiment(SIM_DIR / "load-regulation")
        cls.ms = {m.name: m for m in exp.measurements}

    def grade(self, v0, v50):
        """Derive each manifest measurement from the endpoints exactly as its
        expr does (delta = abs difference), then grade via grade_bounds."""
        vals = {"vout_0ma_v": v0, "vout_50ma_v": v50}
        ok = all(isinstance(v, float) for v in (v0, v50))
        if ok and all(v == v for v in (v0, v50)) and abs(v0) != float("inf") and abs(v50) != float("inf"):
            d = abs(v50 - v0)
            vals["load_reg_v"] = d
            vals["load_reg_pct"] = 100 * d / 1.8
        else:
            vals["load_reg_v"] = vals["load_reg_pct"] = None
        return {n: corner_run.grade_bounds(self.ms[n], vals[n])[0] for n in vals}

    def test_manifest_shape(self):
        for n in ("vout_0ma_v", "vout_50ma_v"):
            self.assertEqual((self.ms[n].min, self.ms[n].max), (1.764, 1.836))
            self.assertTrue(self.ms[n].min_inclusive and self.ms[n].max_inclusive)
        self.assertEqual(self.ms["vout_0ma_v"].expr, "tran1.vout_0ma")
        self.assertEqual(self.ms["vout_50ma_v"].expr, "tran2.vout_50ma")
        self.assertEqual((self.ms["load_reg_v"].max, self.ms["load_reg_pct"].max), (0.018, 1))
        for n in ("load_reg_v", "load_reg_pct"):
            self.assertFalse(self.ms[n].max_inclusive)

    def test_equal_out_of_window_endpoints_fail_with_zero_delta(self):
        for v in (1.9, 1.7):
            r = self.grade(v, v)
            self.assertTrue(r["load_reg_v"] and r["load_reg_pct"])  # the old hole
            self.assertFalse(r["vout_0ma_v"])
            self.assertFalse(r["vout_50ma_v"])

    def test_one_invalid_endpoint_fails(self):
        r = self.grade(1.80, 1.837)
        self.assertTrue(r["vout_0ma_v"])
        self.assertFalse(r["vout_50ma_v"])
        r = self.grade(1.763, 1.80)
        self.assertFalse(r["vout_0ma_v"])
        self.assertTrue(r["vout_50ma_v"])

    def test_window_edges_pass(self):
        r = self.grade(1.764, 1.836)
        self.assertTrue(r["vout_0ma_v"] and r["vout_50ma_v"])

    def test_missing_and_nonfinite_endpoints_fail(self):
        for bad in (None, float("nan"), float("inf"), float("-inf")):
            self.assertFalse(corner_run.grade_bounds(self.ms["vout_0ma_v"], bad)[0], bad)
            self.assertFalse(corner_run.grade_bounds(self.ms["vout_50ma_v"], bad)[0], bad)

    def test_delta_equal_to_limit_fails_smaller_passes(self):
        self.assertFalse(corner_run.grade_bounds(self.ms["load_reg_v"], 0.018)[0])
        self.assertFalse(corner_run.grade_bounds(self.ms["load_reg_pct"], 1)[0])
        self.assertFalse(corner_run.grade_bounds(self.ms["load_reg_pct"], 1.0)[0])
        r = self.grade(1.80, 1.80 + 0.017)
        self.assertTrue(all(r.values()), r)
        self.assertFalse(corner_run.grade_bounds(self.ms["load_reg_v"], 0.018001)[0])


class TestLineRegulationManifestGate(unittest.TestCase):
    """Issue #369: the ACTUAL line-regulation manifest, graded by the shared
    grade_bounds, must gate all four settled endpoints on the Output window
    and treat the ratified slope maxima as strict."""

    ENDPOINTS = ("vout_1ma_lo", "vout_1ma_hi", "vout_50ma_lo", "vout_50ma_hi")
    SLOPES = ("line_reg_1ma_mv_per_v", "line_reg_50ma_mv_per_v")

    @classmethod
    def setUpClass(cls):
        exp = corner_run.load_experiment(SIM_DIR / "line-regulation")
        cls.ms = {m.name: m for m in exp.measurements}

    def grade(self, l1, h1, l50, h50):
        """Derive each slope by evaluating its manifest expr over the endpoint
        values, then grade everything via grade_bounds."""
        vals = {"vout_1ma_lo": l1, "vout_1ma_hi": h1,
                "vout_50ma_lo": l50, "vout_50ma_hi": h50}
        env = {"abs": abs, "tran1": mock.Mock(vout_1ma_lo=l1), "tran2": mock.Mock(vout_1ma_hi=h1),
               "tran3": mock.Mock(vout_50ma_lo=l50), "tran4": mock.Mock(vout_50ma_hi=h50)}
        for n in self.SLOPES:
            vals[n] = eval(self.ms[n].expr, {"__builtins__": {}}, env)
        return {n: corner_run.grade_bounds(self.ms[n], v)[0] for n, v in vals.items()}

    def test_manifest_shape(self):
        exprs = {"vout_1ma_lo": "tran1.vout_1ma_lo", "vout_1ma_hi": "tran2.vout_1ma_hi",
                 "vout_50ma_lo": "tran3.vout_50ma_lo", "vout_50ma_hi": "tran4.vout_50ma_hi"}
        for n, e in exprs.items():
            self.assertEqual(self.ms[n].expr, e)
            self.assertEqual((self.ms[n].min, self.ms[n].max), (1.764, 1.836))
            self.assertTrue(self.ms[n].min_inclusive and self.ms[n].max_inclusive)
        for n in self.SLOPES:
            self.assertEqual(self.ms[n].max, 5)
            self.assertFalse(self.ms[n].max_inclusive)
        self.assertIn("tran1.vout_1ma_lo", self.ms["line_reg_1ma_mv_per_v"].expr)
        self.assertIn("tran4.vout_50ma_hi", self.ms["line_reg_50ma_mv_per_v"].expr)

    def test_equal_collapsed_endpoints_fail_with_zero_slope(self):
        r = self.grade(0.0, 0.0, 0.0, 0.0)
        self.assertTrue(r["line_reg_1ma_mv_per_v"] and r["line_reg_50ma_mv_per_v"])  # the old hole
        for n in self.ENDPOINTS:
            self.assertFalse(r[n], n)
        r = self.grade(1.0, 1.0, 1.0, 1.0)
        for n in self.ENDPOINTS:
            self.assertFalse(r[n], n)

    def test_equal_overvoltage_endpoints_fail(self):
        r = self.grade(1.9, 1.9, 1.9, 1.9)
        self.assertTrue(r["line_reg_1ma_mv_per_v"] and r["line_reg_50ma_mv_per_v"])
        for n in self.ENDPOINTS:
            self.assertFalse(r[n], n)

    def test_valid_regulated_endpoints_pass(self):
        r = self.grade(1.800, 1.8020, 1.799, 1.8008)  # ~3.0 / ~2.7 mV/V
        self.assertTrue(all(r.values()), r)

    def test_slope_exactly_five_fails_at_each_load(self):
        for n in self.SLOPES:
            self.assertFalse(corner_run.grade_bounds(self.ms[n], 5)[0])
            self.assertFalse(corner_run.grade_bounds(self.ms[n], 5.0)[0])
            self.assertTrue(corner_run.grade_bounds(self.ms[n], 4.999)[0])
            self.assertFalse(corner_run.grade_bounds(self.ms[n], 5.001)[0])
        # an endpoint pair that really yields a slope above 5 through the expr fails
        r = self.grade(1.800, 1.804, 1.800, 1.804)
        self.assertFalse(r["line_reg_1ma_mv_per_v"] or r["line_reg_50ma_mv_per_v"])
        self.assertTrue(all(r[n] for n in self.ENDPOINTS))

    def test_window_edges_pass(self):
        r = self.grade(1.764, 1.836, 1.764, 1.836)
        for n in self.ENDPOINTS:
            self.assertTrue(r[n], n)
        r = self.grade(1.7639, 1.8361, 1.7639, 1.8361)
        for n in self.ENDPOINTS:
            self.assertFalse(r[n], n)

    def test_missing_and_nonfinite_endpoints_fail(self):
        for bad in (None, float("nan"), float("inf"), float("-inf")):
            for n in self.ENDPOINTS + self.SLOPES:
                self.assertFalse(corner_run.grade_bounds(self.ms[n], bad)[0], (n, bad))


if __name__ == "__main__":
    unittest.main()
