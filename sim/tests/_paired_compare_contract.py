"""Shared contract scaffolding for the paired-comparator test suites
(issue #851).

One definition per contract property across the three paired-comparator suites
that share the same remote-engine and CLI validation behavior
(`test_compare_line_regulation_paired_384.py`,
`test_compare_load_regulation_paired_381.py`, and
`test_compare_dropout_paired_375.py`). What stays in each suite's own file: its
`CompareTests`, `values()`, local-log parsing, per-comparator `cmp.main` flag
differences, and bench-specific checks such as dropout's absent-environment and
`ReportedDropoutCrossCheckTests` assertions.

The mixins below carry test methods so each subclass contributes its own copy of
every shared test. The leading underscore keeps this module out of collection:
`python3 -m unittest discover -s sim/tests -t sim/tests` collects `test*.py`
only — the same convention as `_endpoint_adapter_contract.py`.
"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
from pathlib import Path

KNOWN_ENGINE = {"engine_version": "46"}


def write_endpoint_responses(
    d: Path, endpoint_cards, environments, vals=None, change_first=None
) -> None:
    """Lay out `remote/tran{1..N}/response.json` driven by a comparator's
    `ENDPOINT_CARDS`: each request carries its own `environment` and, given
    `vals`, its endpoint measurements."""
    for t, (environment, cards) in enumerate(
        zip(environments, endpoint_cards, strict=True), 1
    ):
        ms = (
            [{"name": f"tran{t}.{n}", "value": vals[n]} for n in cards]
            if vals
            else []
        )
        if t == 1 and change_first is not None:
            change_first(ms)
        (d / "remote" / f"tran{t}").mkdir(parents=True)
        (d / "remote" / f"tran{t}" / "response.json").write_text(
            json.dumps({"environment": environment, "corners": [{"measurements": ms}]})
        )


class RemoteEngineContractMixin:
    """Issue #768: shared remote `engine_version` checks.

    Subclasses implement `load_engine(self, environment) -> str | None`,
    writing a remote fixture whose response(s) carry `environment` and
    returning `cmp.load_remote(d)[1]`.
    """

    KNOWN = KNOWN_ENGINE

    def test_known_version_in_every_response(self):
        self.assertEqual(self.load_engine(self.KNOWN), "46")

    def test_absent_version_is_none_not_the_string(self):
        self.assertIsNone(self.load_engine({}))

    def test_null_version_is_none(self):
        self.assertIsNone(self.load_engine({"engine_version": None}))


class EndpointRemoteEngineContractMixin(RemoteEngineContractMixin):
    """Issue #768: multi-response endpoint `engine_version` checks.

    Subclasses set `CMP` to a comparator module providing `ENDPOINT_CARDS` and
    `load_remote`.
    """

    CMP = None

    def load_engines(self, environments):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            write_endpoint_responses(d, self.CMP.ENDPOINT_CARDS, environments)
            return self.CMP.load_remote(d)[1]

    def load_engine(self, environment):
        return self.load_engines([environment] * len(self.CMP.ENDPOINT_CARDS))

    def test_one_response_missing_its_version_is_none(self):
        for idx in range(len(self.CMP.ENDPOINT_CARDS)):
            envs = [self.KNOWN] * len(self.CMP.ENDPOINT_CARDS)
            envs[idx] = {}
            with self.subTest(missing_index=idx):
                self.assertIsNone(self.load_engines(envs))

    def test_conflicting_versions_are_none(self):
        for idx in range(len(self.CMP.ENDPOINT_CARDS)):
            envs = [self.KNOWN] * len(self.CMP.ENDPOINT_CARDS)
            envs[idx] = {"engine_version": "47"}
            with self.subTest(conflicting_index=idx):
                self.assertIsNone(self.load_engines(envs))


class CliRunnerMixin:
    """Temporary-directory CLI harness for paired-comparator tests.

    Subclasses set:
      CMP         comparator module providing `main(argv)`
      EXTRA_ARGS  extra CLI flags (e.g. `("--local-pass", "FAIL")`)
    and implement `write_fixture(self, d, environment, change=None)`.
    """

    CMP = None
    EXTRA_ARGS: tuple[str, ...] = ()

    def run_cli(
        self,
        environment=KNOWN_ENGINE,
        local_engine: str = "46",
        change=None,
    ):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            self.write_fixture(d, environment, change)
            out = d / "report.json"
            argv = [
                str(d),
                "--local-engine",
                local_engine,
                "--remote-pass",
                "FAIL",
                *self.EXTRA_ARGS,
                "--out",
                str(out),
            ]
            with contextlib.redirect_stdout(io.StringIO()):
                rc = self.CMP.main(argv)
            text = out.read_text()
        return rc, json.loads(text), text


class CliContractMixin(CliRunnerMixin):
    """Issues #768, #818: shared CLI engine-version and measurement-validation
    checks over matching endpoints where both legs grade FAIL.

    Subclasses inherit `CliRunnerMixin` requirements and set:
      UNEXPECTED_NAME  measurement name that triggers unexpected result identity
      WRONG_STEP_NAME  measurement name under the wrong step that triggers not found
    """

    UNEXPECTED_NAME: str = ""
    WRONG_STEP_NAME: str = ""

    def test_missing_version_is_json_null_and_exit_2_for_any_local_engine(self):
        for environment in ({}, {"engine_version": None}):
            for local_engine in ("46", "None"):
                with self.subTest(environment=environment, local_engine=local_engine):
                    rc, rep, text = self.run_cli(environment, local_engine)
                    self.assertEqual(rc, 2)
                    self.assertEqual(rep["verdict"], "engine_mismatch")
                    self.assertIn('"remote_engine": null', text)
                    self.assertFalse(rep["equivalence_claimable"])

    def test_matching_known_version_and_grades_exit_0(self):
        rc, rep, _ = self.run_cli(KNOWN_ENGINE, "46")
        self.assertEqual(rc, 0)
        self.assertEqual(rep["verdict"], "equivalent")

    def test_invalid_remote_measurements_are_unresolved(self):
        def duplicate(ms):
            ms.insert(0, {**ms[0], "value": ms[0]["value"] + 0.1})

        for reason, change in (
            ("reported more than once", duplicate),
            ("status 'error'", lambda ms: ms[0].update(status="error")),
            (
                "unexpected result identity",
                lambda ms: ms.append({**ms[0], "name": self.UNEXPECTED_NAME}),
            ),
            ("not found", lambda ms: ms[0].update(name=self.WRONG_STEP_NAME)),
        ):
            with self.subTest(reason=reason):
                rc, rep, _ = self.run_cli(KNOWN_ENGINE, "46", change)
                self.assertEqual((rc, rep["verdict"]), (2, "unresolved"))
                self.assertFalse(rep["equivalence_claimable"])
                self.assertTrue(any(reason in error for error in rep["remote_errors"]))
