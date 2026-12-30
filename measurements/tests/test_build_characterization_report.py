"""Unit coverage for measurements/build_characterization_report.py.

PDK-free by design (no ngspice/xschem/volare required) so this runs on every
`npm run check:ci` invocation, including in CI where the sky130 PDK is not
installed -- same convention as `sim/tests/test_corner_run.py`.

Four things are covered here:

1. the pure parsing/extraction/freshness helpers (the parts that decide what
   verdict text ends up in the report), exercised against fixture strings
   rather than the live tree, so a record landing under `sim/` never silently
   changes what these assertions mean;
2. the **no self-referential provenance** invariant (PR #49 review): the
   generated report must not embed the identity of the commit that generates
   it, because a commit cannot contain its own resulting sha -- a report that
   did would make `--check` fail by construction on the very commit that
   ships it;
3. the **PDK-free structural check** `--check --ignore-sim-freshness` (#220),
   which is what gates the committed rollup on every push/PR. The risk there
   is not that it fails -- it is that it normalises too much and passes
   vacuously, so most of that coverage asserts what it must still *catch*;
4. the **module split** (#885): the layout (DRC/LVS/Area/PEX) evidence helpers
   live in `measurements/_layout_evidence.py` (their own tests in
   `test_layout_evidence.py`) and are re-exported here, and the netlist
   freshness check reaches the PDK through `sim/bin/_pdk_env.py` rather than
   by executing the whole corner runner.
"""

from __future__ import annotations

import ast
import contextlib
import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

MEASUREMENTS_DIR = Path(__file__).resolve().parent.parent
if str(MEASUREMENTS_DIR) not in sys.path:
    sys.path.insert(0, str(MEASUREMENTS_DIR))
_spec = importlib.util.spec_from_file_location(
    "build_characterization_report",
    MEASUREMENTS_DIR / "build_characterization_report.py",
)
bcr = importlib.util.module_from_spec(_spec)
sys.modules["build_characterization_report"] = bcr
_spec.loader.exec_module(bcr)
import _layout_evidence as le  # noqa: E402


SPEC_FIXTURE = """# Target spec (DRAFT)

Some prose that mentions a | pipe | but is not the table.

| Parameter | DRAFT target | DRAFT stretch | Source | Notes |
|---|---|---|---|---|
| Input | 3.0-3.6 V | — | port parity | stimulus condition |
| Output | 1.80 V ±2% | ±1% | port parity | measured by mc-output-accuracy |
| Load regulation (0–50 mA) | < 10 mV | < 5 mV | port parity | en-dash in the name |

Trailing prose after the table.
"""


class TestParseSpecRows(unittest.TestCase):
    def test_parses_every_data_row(self):
        rows = bcr.parse_spec_rows(SPEC_FIXTURE)
        self.assertEqual(
            [r["parameter"] for r in rows],
            ["Input", "Output", "Load regulation (0–50 mA)"],
        )

    def test_preserves_columns_verbatim(self):
        rows = bcr.parse_spec_rows(SPEC_FIXTURE)
        self.assertEqual(rows[1]["draft_target"], "1.80 V ±2%")
        self.assertEqual(rows[1]["draft_stretch"], "±1%")
        self.assertEqual(rows[1]["src"], "port parity")
        self.assertEqual(rows[1]["note"], "measured by mc-output-accuracy")

    def test_stops_at_end_of_table(self):
        rows = bcr.parse_spec_rows(SPEC_FIXTURE)
        self.assertEqual(len(rows), 3)

    def test_raises_when_no_table_header(self):
        with self.assertRaises(RuntimeError):
            bcr.parse_spec_rows("# no table here\n\njust prose\n")

    def test_raises_when_header_has_no_data_rows(self):
        with self.assertRaises(RuntimeError):
            bcr.parse_spec_rows("| Parameter | a | b | c | d |\n|---|---|---|---|---|\n")

    def test_live_spec_rows_are_all_covered_by_evidence_map(self):
        """Guards the report against silently emitting a generic N/A for a spec
        row someone added without updating EVIDENCE_MAP."""
        rows = bcr.parse_spec_rows(bcr.SPEC_FILE.read_text())
        missing = [r["parameter"] for r in rows if r["parameter"] not in bcr.EVIDENCE_MAP]
        self.assertEqual(missing, [], f"spec rows absent from EVIDENCE_MAP: {missing}")


class TestLatestSimRecord(unittest.TestCase):
    """Issue #215: `latest_sim_record` must select the latest *campaign*
    record under a slug's `records/` directory, never a derived record kind
    (e.g. a `klt yield` record, issue #203) sharing that same directory --
    even when the derived record's filename sorts after every campaign
    record's, which is exactly the original bug's trigger condition."""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self._orig_sim_dir = bcr.SIM_DIR
        bcr.SIM_DIR = Path(self._tmpdir.name)

    def tearDown(self):
        bcr.SIM_DIR = self._orig_sim_dir

    def _write_record(self, slug: str, record_id: str, data: dict) -> None:
        records_dir = bcr.SIM_DIR / slug / "records"
        records_dir.mkdir(parents=True, exist_ok=True)
        (records_dir / f"{record_id}.json").write_text(json.dumps(data))
        (records_dir / f"{record_id}.md").write_text(f"# {record_id}\n")

    def test_skips_a_later_yield_record_and_selects_the_campaign_record(self):
        self._write_record(
            "mixed-slug",
            "20260101-000000-campaign",
            {"record_id": "20260101-000000-campaign", "overall_pass": True},
        )
        # Filename sorts *after* the campaign record above -- the exact
        # condition that made the lexicographically-newest-file heuristic
        # pick a yield record instead (issue #215).
        self._write_record(
            "mixed-slug",
            "20260202-000000-yieldrec",
            {"record_id": "20260202-000000-yieldrec", "evidence_kind": "yield"},
        )
        found = bcr.latest_sim_record("mixed-slug")
        self.assertIsNotNone(found)
        data, _md_path = found
        self.assertEqual(data["record_id"], "20260101-000000-campaign")

    def test_returns_none_when_only_non_campaign_records_exist(self):
        self._write_record(
            "yield-only-slug",
            "20260101-000000-yieldrec",
            {"record_id": "20260101-000000-yieldrec", "evidence_kind": "yield"},
        )
        self.assertIsNone(bcr.latest_sim_record("yield-only-slug"))

    def test_still_picks_the_newest_among_multiple_campaign_records(self):
        self._write_record(
            "campaign-only-slug",
            "20260101-000000-first",
            {"record_id": "20260101-000000-first", "overall_pass": False},
        )
        self._write_record(
            "campaign-only-slug",
            "20260202-000000-second",
            {"record_id": "20260202-000000-second", "overall_pass": True},
        )
        data, _md_path = bcr.latest_sim_record("campaign-only-slug")
        self.assertEqual(data["record_id"], "20260202-000000-second")

    def test_missing_records_dir_returns_none(self):
        self.assertIsNone(bcr.latest_sim_record("no-such-slug"))


class TestLatestSimRecordStoreOnly(unittest.TestCase):
    """Issue #503: a record whose JSON twin lives only in the artifact store
    (#436) must still be selected, and a failed fetch must fail loud rather
    than fall back to an older committed record."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self._orig = (bcr.SIM_DIR, bcr.ARTIFACT_MANIFEST_DIR, bcr._fetch_store_record)
        bcr.SIM_DIR = root / "sim"
        bcr.ARTIFACT_MANIFEST_DIR = root / "manifests"
        bcr.ARTIFACT_MANIFEST_DIR.mkdir()
        self.addCleanup(self._restore)
        d = bcr.SIM_DIR / "s" / "records"
        d.mkdir(parents=True)
        (d / "20260101-old.json").write_text(json.dumps({"record_id": "20260101-old"}))
        (d / "20260101-old.md").write_text("# old\n")
        (d / "20260202-new.md").write_text("# new\n")

    def _restore(self):
        bcr.SIM_DIR, bcr.ARTIFACT_MANIFEST_DIR, bcr._fetch_store_record = self._orig

    def _manifest(self, record_id: str) -> None:
        (bcr.ARTIFACT_MANIFEST_DIR / f"s-{record_id}.manifest.json").write_text(
            json.dumps({"entries": [{"name": f"sim/s/records/{record_id}.json"}]})
        )

    def test_store_only_record_is_selected_over_older_committed(self):
        self._manifest("20260202-new")
        bcr._fetch_store_record = lambda manifest, name: {"record_id": Path(name).stem}
        data, md = bcr.latest_sim_record("s")
        self.assertEqual(data["record_id"], "20260202-new")
        self.assertEqual(md.name, "20260202-new.md")

    def test_fetch_failure_fails_loud_without_fallback(self):
        self._manifest("20260202-new")

        def boom(manifest, name):
            raise RuntimeError(f"{name}: store unreachable")

        bcr._fetch_store_record = boom
        with self.assertRaisesRegex(RuntimeError, "20260202-new"):
            bcr.latest_sim_record("s")

    def test_md_without_json_or_manifest_is_skipped(self):
        data, _ = bcr.latest_sim_record("s")
        self.assertEqual(data["record_id"], "20260101-old")

    def test_store_only_derived_record_is_skipped(self):
        self._manifest("20260202-new")
        bcr._fetch_store_record = lambda manifest, name: {"evidence_kind": "yield"}
        data, _ = bcr.latest_sim_record("s")
        self.assertEqual(data["record_id"], "20260101-old")

    def test_manifest_is_looked_up_once_and_only_for_records_reached(self):
        """Issue #1077: an older `.md`-only record is never probed, and the
        selected store-only twin is probed once, not again by the fetch."""
        import unittest.mock as m

        (bcr.SIM_DIR / "s" / "records" / "20250101-older.md").write_text("# older\n")
        self._manifest("20250101-older")
        self._manifest("20260202-new")
        with (
            m.patch.object(bcr, "manifest_entries", wraps=bcr.manifest_entries) as probes,
            m.patch.object(bcr, "fetch_entry_bytes", return_value=b"{}"),
        ):
            _data, md = bcr.latest_sim_record("s")
        self.assertEqual(md.name, "20260202-new.md")
        self.assertEqual(
            probes.call_args_list,
            [m.call(bcr.ARTIFACT_MANIFEST_DIR / "s-20260202-new.manifest.json")],
        )

    def test_real_fetch_reports_missing_klt(self):
        self._manifest("20260202-new")
        bcr._fetch_store_record = self._orig[2]
        import unittest.mock as m

        with m.patch.object(bcr.subprocess, "run", side_effect=FileNotFoundError("klt")):
            with self.assertRaisesRegex(RuntimeError, "20260202-new.*klt"):
                bcr.latest_sim_record("s")


class TestRecordOverrides(unittest.TestCase):
    """Issue #503 (operator ruling r27, option a): a slug pinned in
    `RECORD_OVERRIDES` cites exactly that record instead of the newest
    campaign record, every other slug keeps newest-first selection, and a
    pin that cannot be honoured fails loud rather than silently reverting to
    newest-first -- which would undo the ruling without a trace."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self._orig = (
            bcr.SIM_DIR,
            bcr.ARTIFACT_MANIFEST_DIR,
            bcr._fetch_store_record,
            bcr.RECORD_OVERRIDES,
        )
        bcr.SIM_DIR = root / "sim"
        bcr.ARTIFACT_MANIFEST_DIR = root / "manifests"
        bcr.ARTIFACT_MANIFEST_DIR.mkdir()
        bcr.RECORD_OVERRIDES = {}
        self.addCleanup(self._restore)

    def _restore(self):
        (
            bcr.SIM_DIR,
            bcr.ARTIFACT_MANIFEST_DIR,
            bcr._fetch_store_record,
            bcr.RECORD_OVERRIDES,
        ) = self._orig

    def _write_record(self, slug: str, record_id: str, **extra) -> None:
        records_dir = bcr.SIM_DIR / slug / "records"
        records_dir.mkdir(parents=True, exist_ok=True)
        data = {"record_id": record_id, "overall_pass": True}
        data.update(extra)
        (records_dir / f"{record_id}.json").write_text(json.dumps(data))
        (records_dir / f"{record_id}.md").write_text(f"# {record_id}\n")

    def _manifest(self, slug: str, record_id: str) -> None:
        (bcr.ARTIFACT_MANIFEST_DIR / f"{slug}-{record_id}.manifest.json").write_text(
            json.dumps({"entries": [{"name": f"sim/{slug}/records/{record_id}.json"}]})
        )

    def test_pinned_record_is_cited_instead_of_the_newest_campaign_record(self):
        self._write_record("s", "20260101-000000-full")
        self._write_record("s", "20260303-000000-subset")
        bcr.RECORD_OVERRIDES["s"] = "20260101-000000-full"
        data, md = bcr.latest_sim_record("s")
        self.assertEqual(data["record_id"], "20260101-000000-full")
        self.assertEqual(md.name, "20260101-000000-full.md")

    def test_a_slug_without_a_pin_keeps_newest_first_selection(self):
        self._write_record("t", "20260101-000000-first")
        self._write_record("t", "20260303-000000-second")
        bcr.RECORD_OVERRIDES["s"] = "20260101-000000-full"
        data, _md = bcr.latest_sim_record("t")
        self.assertEqual(data["record_id"], "20260303-000000-second")

    def test_pinned_store_only_record_is_fetched(self):
        d = bcr.SIM_DIR / "s" / "records"
        d.mkdir(parents=True)
        (d / "20260101-old.json").write_text(json.dumps({"record_id": "20260101-old"}))
        (d / "20260101-old.md").write_text("# old\n")
        (d / "20260202-new.md").write_text("# new\n")
        self._manifest("s", "20260202-new")
        bcr.RECORD_OVERRIDES["s"] = "20260202-new"
        bcr._fetch_store_record = lambda manifest, name: {"record_id": Path(name).stem}
        data, md = bcr.latest_sim_record("s")
        self.assertEqual(data["record_id"], "20260202-new")
        self.assertEqual(md.name, "20260202-new.md")

    def test_pin_to_a_missing_record_fails_loud_without_fallback(self):
        self._write_record("s", "20260101-000000-only")
        bcr.RECORD_OVERRIDES["s"] = "20260202-000000-absent"
        with self.assertRaisesRegex(RuntimeError, "20260202-000000-absent"):
            bcr.latest_sim_record("s")

    def test_pin_to_a_slug_with_no_records_dir_fails_loud(self):
        bcr.RECORD_OVERRIDES["s"] = "20260101-000000-absent"
        with self.assertRaisesRegex(RuntimeError, "20260101-000000-absent"):
            bcr.latest_sim_record("s")

    def test_pin_to_a_derived_record_is_refused(self):
        self._write_record("s", "20260101-000000-yield", evidence_kind="yield")
        bcr.RECORD_OVERRIDES["s"] = "20260101-000000-yield"
        with self.assertRaisesRegex(RuntimeError, "20260101-000000-yield.*evidence_kind"):
            bcr.latest_sim_record("s")

    def test_pin_to_a_non_object_twin_is_refused(self):
        d = bcr.SIM_DIR / "s" / "records"
        d.mkdir(parents=True)
        (d / "20260101-list.json").write_text("[1, 2]")
        (d / "20260101-list.md").write_text("# list\n")
        bcr.RECORD_OVERRIDES["s"] = "20260101-list"
        with self.assertRaisesRegex(RuntimeError, "20260101-list.*not a campaign record"):
            bcr.latest_sim_record("s")

    def test_pin_to_an_unreadable_committed_twin_fails_loud(self):
        d = bcr.SIM_DIR / "s" / "records"
        d.mkdir(parents=True)
        (d / "20260101-broken.json").write_text("{not json")
        (d / "20260101-broken.md").write_text("# broken\n")
        bcr.RECORD_OVERRIDES["s"] = "20260101-broken"
        with self.assertRaisesRegex(RuntimeError, "20260101-broken"):
            bcr.latest_sim_record("s")

    def test_fetch_failure_for_a_pinned_store_only_record_fails_loud(self):
        d = bcr.SIM_DIR / "s" / "records"
        d.mkdir(parents=True)
        (d / "20260101-old.json").write_text(json.dumps({"record_id": "20260101-old"}))
        (d / "20260101-old.md").write_text("# old\n")
        (d / "20260202-new.md").write_text("# new\n")
        self._manifest("s", "20260202-new")
        bcr.RECORD_OVERRIDES["s"] = "20260202-new"

        def boom(manifest, name):
            raise RuntimeError(f"{name}: store unreachable")

        bcr._fetch_store_record = boom
        with self.assertRaisesRegex(RuntimeError, "20260202-new"):
            bcr.latest_sim_record("s")


class TestLiveRecordOverrides(unittest.TestCase):
    """The committed `RECORD_OVERRIDES` table against the real tree, with no
    store fetch (headless CI has no broker): every pin names a slug a spec
    row actually cites, and a record that is citable -- its `.md` is
    committed and its JSON twin is either committed and a campaign record or
    listed in an artifact manifest."""

    def test_every_pinned_slug_is_a_row_evidence_slug(self):
        cited = {slug for slug in bcr.EVIDENCE_MAP.values() if slug is not None}
        self.assertEqual(sorted(bcr.RECORD_OVERRIDES), sorted(set(bcr.RECORD_OVERRIDES) & cited))

    def test_every_pinned_record_is_citable(self):
        for slug, rid in bcr.RECORD_OVERRIDES.items():
            with self.subTest(slug=slug):
                md = bcr.SIM_DIR / slug / "records" / f"{rid}.md"
                self.assertTrue(md.is_file(), md)
                twin = md.with_suffix(".json")
                if twin.is_file():
                    self.assertIsNone(json.loads(twin.read_text()).get("evidence_kind"))
                else:
                    self.assertIsNotNone(bcr._store_manifest_entry(slug, rid))


class TestCheckNetlistFreshnessTolerance(unittest.TestCase):
    """Issue #215 (option 3): a record shape this checker doesn't recognize
    (e.g. missing `links.netlist_snapshot`) must produce a diagnosed error
    string naming the offending record, not a raw KeyError traceback --
    this script's whole job is to report evidence state."""

    def test_missing_links_key_is_diagnosed_not_raised(self):
        record = {"record_id": "some-record", "experiment": {"provenance_source": "x"}}
        out = bcr.check_netlist_freshness(None, None, "some-slug", record)
        self.assertTrue(out.startswith("ERROR"), out)
        self.assertIn("some-record", out)
        self.assertIn("some-slug", out)


class TestNetlistFreshnessSource(unittest.TestCase):
    """Issue #885: the live re-netlist path. At run time `check_netlist_freshness`
    is handed `sim/bin/_pdk_env.py` itself, so the corner runner and the batch
    backend are no longer executed for a PDK lookup; here the netlister is a
    stand-in, so the tail-match rule (and the PVT runner's trailing `.end`) is
    exercised without xschem."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.addCleanup(setattr, bcr, "REPO_ROOT", bcr.REPO_ROOT)
        self.addCleanup(setattr, bcr, "BUILD_DIR", bcr.BUILD_DIR)
        bcr.REPO_ROOT, bcr.BUILD_DIR = root, root / "build"
        (root / "tb.sch").write_text("schematic")
        (root / "snap").mkdir()
        self.snapshot = root / "snap" / "tb.spice"
        self.record = {
            "record_id": "rec",
            "experiment": {"provenance_source": "tb.sch"},
            "links": {"netlist_snapshot": "snap/tb.spice"},
        }

    def _netlister(self, body, error=None):
        netlister = SimpleNamespace(HarnessError=bcr._pdk_env.HarnessError)
        self.netlisted = None

        def netlist_with_xschem(schematic, out_dir, pdk):
            out_dir.mkdir(parents=True, exist_ok=True)
            self.netlisted = (schematic, out_dir, pdk)
            return out_dir / "tb.spice"

        def netlist_body(_path):
            if error is not None:
                raise error
            return list(body)

        netlister.netlist_with_xschem = netlist_with_xschem
        netlister.netlist_body = netlist_body
        return netlister

    def test_verbatim_tail_match_is_fresh_and_netlists_under_build_dir(self):
        self.snapshot.write_text("* header\nM1 a b c d\n.ends\n.end\n")
        pdk = object()
        with unittest.mock.patch.object(bcr.shutil, "which", return_value="/fake/xschem"):
            out = bcr.check_netlist_freshness(
                self._netlister(["M1 a b c d", ".ends"]), pdk, "slug", self.record
            )
        self.assertTrue(out.startswith("fresh"), out)
        schematic, out_dir, seen_pdk = self.netlisted
        self.assertEqual(schematic, bcr.REPO_ROOT / "tb.sch")
        self.assertEqual(out_dir, bcr.BUILD_DIR / "characterization-report" / "slug")
        self.assertIs(seen_pdk, pdk)

    def test_changed_netlist_is_stale(self):
        self.snapshot.write_text("* header\nM1 a b c d\n.ends\n.end\n")
        with unittest.mock.patch.object(bcr.shutil, "which", return_value="/fake/xschem"):
            out = bcr.check_netlist_freshness(
                self._netlister(["M1 a b c e", ".ends"]), object(), "slug", self.record
            )
        self.assertTrue(out.startswith("STALE"), out)

    def test_netlisting_failure_is_unverified_not_a_crash(self):
        self.snapshot.write_text("x\n")
        netlister = self._netlister([], error=bcr._pdk_env.HarnessError("xschem failed"))
        with unittest.mock.patch.object(bcr.shutil, "which", return_value="/fake/xschem"):
            out = bcr.check_netlist_freshness(netlister, object(), "slug", self.record)
        self.assertEqual(out, "unverified: xschem failed")

    def test_spec_row_table_resolves_the_pdk_through_pdk_env(self):
        """With netlist freshness on, the PDK is resolved through
        `_pdk_env.load_pin` / `_pdk_env.resolve_pdk`; a resolution failure
        degrades the `sim/` rows to a diagnosed `unverified`, never a crash."""
        _stub_store_fetch(self)
        calls: list[dict] = []

        def resolve_pdk(pin):
            calls.append(pin)
            raise bcr._pdk_env.HarnessError("no PDK at /nope/sky130A")

        with (
            unittest.mock.patch.object(bcr._pdk_env, "load_pin", return_value={"variant": "x"}),
            unittest.mock.patch.object(bcr._pdk_env, "resolve_pdk", side_effect=resolve_pdk),
        ):
            table, detail = bcr.build_spec_row_table(
                bcr.parse_spec_rows(bcr.SPEC_FILE.read_text()), False
            )
        self.assertEqual(calls, [{"variant": "x"}])
        self.assertTrue(table)
        self.assertTrue(
            any(
                "Freshness: unverified: PDK/toolchain unavailable (no PDK at /nope/sky130A)" in d
                for d in detail
            ),
            detail,
        )


class TestNetlistFreshnessStoreHeldSnapshot(unittest.TestCase):
    """Issue #984: since #436 a record's netlist snapshot is store-held, not
    committed. `check_netlist_freshness` must compare against the bytes the
    artifact store delivers for the record's manifest entry -- the same
    manifest-verified fetch the record's JSON twin gets -- so a row's verdict
    is the same on a clean checkout as on the host that minted the record,
    and a fetch that fails is a diagnosed `unverified`, never a `fresh`."""

    SLUG = "s"
    SNAPSHOT = "snap/tb.spice"
    BODY = ["M1 a b c d", ".ends"]
    STORED = b"* header\nM1 a b c d\n.ends\n.end\n"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        for name in ("REPO_ROOT", "BUILD_DIR", "SIM_DIR", "ARTIFACT_MANIFEST_DIR"):
            self.addCleanup(setattr, bcr, name, getattr(bcr, name))
        bcr.REPO_ROOT, bcr.BUILD_DIR = root, root / "build"
        bcr.SIM_DIR, bcr.ARTIFACT_MANIFEST_DIR = root / "sim", root / "manifests"
        bcr.ARTIFACT_MANIFEST_DIR.mkdir()
        (root / "tb.sch").write_text("schematic")
        self.record = {
            "record_id": "rec",
            "experiment": {"provenance_source": "tb.sch"},
            "links": {"netlist_snapshot": self.SNAPSHOT},
        }

    def _manifest(self, *names: str, slug: str = "s") -> None:
        (bcr.ARTIFACT_MANIFEST_DIR / f"{slug}-rec.manifest.json").write_text(
            json.dumps({"entries": [{"name": n, "sha256": "a" * 64} for n in names]})
        )

    def _no_fetch(self, manifest, name):
        raise AssertionError("no store fetch is expected here")

    def _check(self, body: list[str]) -> str:
        netlister = SimpleNamespace(HarnessError=bcr._pdk_env.HarnessError)
        netlister.netlist_with_xschem = lambda schematic, out_dir, pdk: out_dir / "tb.spice"
        netlister.netlist_body = lambda _path: list(body)
        with unittest.mock.patch.object(bcr.shutil, "which", return_value="/fake/xschem"):
            return bcr.check_netlist_freshness(netlister, object(), self.SLUG, self.record)

    def test_store_held_snapshot_is_fetched_and_a_verbatim_tail_match_is_fresh(self):
        """Absent from the tree, listed in its store manifest: the verdict is
        computed from the fetched bytes, not `unverified: ... not found`."""
        self._manifest(self.SNAPSHOT)
        fetched: list[tuple[Path, str]] = []

        def fetch(manifest, name):
            fetched.append((manifest, name))
            return self.STORED

        with unittest.mock.patch.object(bcr, "fetch_entry_bytes", fetch):
            out = self._check(self.BODY)
        self.assertEqual(
            fetched, [(bcr.ARTIFACT_MANIFEST_DIR / "s-rec.manifest.json", self.SNAPSHOT)]
        )
        self.assertTrue(out.startswith("fresh"), out)

    def test_store_held_snapshot_changed_netlist_is_stale(self):
        self._manifest(self.SNAPSHOT)
        with unittest.mock.patch.object(bcr, "fetch_entry_bytes", return_value=self.STORED):
            out = self._check(["M1 a b c e", ".ends"])
        self.assertTrue(out.startswith("STALE"), out)

    def test_table_freshness_cell_comes_from_the_fetched_snapshot(self):
        """End to end through the row builder: the table cell is `fresh`."""
        slug = "mc-output-accuracy"
        self._manifest(self.SNAPSHOT, slug=slug)
        record = {**self.record, "overall_pass": False}
        md = bcr.REPO_ROOT / "sim" / slug / "records" / "rec.md"
        rows = [{"parameter": "Output", "draft_target": "t", "draft_stretch": "",
                 "src": "", "note": ""}]
        with (
            unittest.mock.patch.object(bcr, "latest_sim_record", return_value=(record, md)),
            unittest.mock.patch.object(bcr._pdk_env, "load_pin", return_value={}),
            unittest.mock.patch.object(bcr._pdk_env, "resolve_pdk", return_value=object()),
            unittest.mock.patch.object(
                bcr._pdk_env, "netlist_with_xschem",
                side_effect=lambda schematic, out_dir, pdk: out_dir / "tb.spice",
            ),
            unittest.mock.patch.object(bcr._pdk_env, "netlist_body", return_value=self.BODY),
            unittest.mock.patch.object(bcr.shutil, "which", return_value="/fake/xschem"),
            unittest.mock.patch.object(bcr, "fetch_entry_bytes", return_value=self.STORED),
        ):
            table, detail = bcr.build_spec_row_table(rows, False)
        self.assertTrue(table[2].endswith("| fresh |"), table)
        self.assertIn("Freshness: fresh (", detail[0])

    def test_snapshot_fetch_failure_renders_same_freshness_in_two_checkouts(self):
        slug = "mc-output-accuracy"
        record = {**self.record, "overall_pass": False}
        rows = [{"parameter": "Output", "draft_target": "t", "draft_stretch": "",
                 "src": "", "note": ""}]
        failure = subprocess.CompletedProcess(
            args=[], returncode=1, stdout=b"", stderr=b"ConnectionRefusedError: connection refused"
        )

        def render(root: Path) -> str:
            manifest_dir = root / "manifests" / "artifacts"
            manifest_dir.mkdir(parents=True)
            (root / "tb.sch").write_text("schematic")
            md = root / "sim" / slug / "records" / "rec.md"
            with (
                unittest.mock.patch.multiple(
                    bcr, REPO_ROOT=root, SIM_DIR=root / "sim", ARTIFACT_MANIFEST_DIR=manifest_dir
                ),
                unittest.mock.patch.object(bcr, "latest_sim_record", return_value=(record, md)),
                unittest.mock.patch.object(bcr._pdk_env, "load_pin", return_value={}),
                unittest.mock.patch.object(bcr._pdk_env, "resolve_pdk", return_value=object()),
                unittest.mock.patch.object(bcr.subprocess, "run", return_value=failure),
            ):
                self._manifest(self.SNAPSHOT, slug=slug)
                table, detail = bcr.build_spec_row_table(rows, False)
            self.assertTrue(table[2].endswith("| unverified |"), table)
            return detail[0].split("Freshness: ", 1)[1]

        first = render(Path(self._tmp.name) / "checkout-a")
        second = render(Path(self._tmp.name) / "checkout-b")
        self.assertEqual(first, second)
        self.assertNotIn(self._tmp.name, first)
        for needle in ("`rec`", f"sim/{slug}", self.SNAPSHOT, "ConnectionRefusedError"):
            self.assertIn(needle, first)

    def test_tree_snapshot_is_used_directly_without_a_store_fetch(self):
        """A copy in the tree (pre-#436 records commit one) is read as before,
        even when a manifest also lists it."""
        (bcr.REPO_ROOT / self.SNAPSHOT).parent.mkdir()
        (bcr.REPO_ROOT / self.SNAPSHOT).write_bytes(self.STORED)
        self._manifest(self.SNAPSHOT)
        with unittest.mock.patch.object(bcr, "fetch_entry_bytes", self._no_fetch):
            out = self._check(self.BODY)
        self.assertTrue(out.startswith("fresh"), out)

    def test_fetch_failure_is_a_diagnosed_unverified_naming_the_record(self):
        """No `klt`, a broker that times out, a nonzero `klt` exit (unreachable
        store, digest mismatch): never a `fresh`, never a crash, and the row
        says which record's snapshot it could not read."""
        self._manifest(self.SNAPSHOT)
        cases = [
            ({"side_effect": FileNotFoundError("klt")}, "cannot run `klt artifact get`"),
            (
                {"side_effect": subprocess.TimeoutExpired(cmd="klt", timeout=120)},
                "cannot run `klt artifact get`",
            ),
            (
                {
                    "return_value": subprocess.CompletedProcess(
                        args=[], returncode=1, stdout=b"", stderr=b"error: sha256 mismatch"
                    )
                },
                "failed (1): error: sha256 mismatch",
            ),
        ]
        for run_kwargs, expected in cases:
            with self.subTest(expected=expected), unittest.mock.patch.object(
                bcr.subprocess, "run", **run_kwargs
            ):
                out = self._check(self.BODY)
            self.assertTrue(
                out.startswith("unverified: netlist snapshot not fetched from the artifact store"),
                out,
            )
            for needle in ("`rec`", f"sim/{self.SLUG}", self.SNAPSHOT, expected):
                self.assertIn(needle, out)

    def test_fetched_snapshot_that_is_not_text_is_a_diagnosed_unverified(self):
        self._manifest(self.SNAPSHOT)
        with unittest.mock.patch.object(bcr, "fetch_entry_bytes", return_value=b"\xff\xfe\x00"):
            out = self._check(self.BODY)
        self.assertTrue(
            out.startswith("unverified: netlist snapshot not fetched from the artifact store"),
            out,
        )
        self.assertIn("`rec`", out)
        self.assertIn("not UTF-8 text", out)

    def test_snapshot_in_neither_tree_nor_any_manifest_is_not_found(self):
        with unittest.mock.patch.object(bcr, "fetch_entry_bytes", self._no_fetch):
            out = self._check(self.BODY)
        self.assertEqual(out, f"unverified: netlist snapshot not found ({self.SNAPSHOT})")

    def test_manifest_that_does_not_list_the_snapshot_is_not_found(self):
        """The record's manifest exists (it holds the JSON twin) but names no
        such snapshot: still `not found`, with no fetch attempted."""
        self._manifest(f"sim/{self.SLUG}/records/rec.json")
        with unittest.mock.patch.object(bcr, "fetch_entry_bytes", self._no_fetch):
            out = self._check(self.BODY)
        self.assertEqual(out, f"unverified: netlist snapshot not found ({self.SNAPSHOT})")


class TestSimTallies(unittest.TestCase):
    def test_corner_tally(self):
        rec = {"corners": [{"pass": True}, {"pass": False}, {"pass": True}]}
        self.assertEqual(bcr.sim_corner_tally(rec), "2/3 corner(s) PASS")

    def test_corner_tally_absent(self):
        self.assertIsNone(bcr.sim_corner_tally({}))
        self.assertIsNone(bcr.sim_corner_tally({"corners": []}))

    def test_mc_sample_tally(self):
        rec = {"klt_response": {"corners": [{"status": "pass"}, {"status": "fail"}]}}
        self.assertEqual(bcr.sim_mc_sample_tally(rec), "1/2 individual sample(s) PASS")

    def test_mc_sample_tally_absent(self):
        self.assertIsNone(bcr.sim_mc_sample_tally({}))
        self.assertIsNone(bcr.sim_mc_sample_tally({"klt_response": {"corners": []}}))


class TestFailingMeasurements(unittest.TestCase):
    """A row-level FAIL must say which bounded measurement failed (issue
    #120: a Thermal FAIL was misread as a theta-JA question when every failing
    corner had failed only the hysteresis-sign bound)."""

    def test_all_pass_reports_nothing(self):
        rec = {"corners": [{"pass": True, "measurements": [{"name": "a", "pass": True}]}]}
        self.assertIsNone(bcr.sim_failing_measurements(rec))

    def test_absent_corner_list_reports_nothing(self):
        self.assertIsNone(bcr.sim_failing_measurements({}))
        self.assertIsNone(bcr.sim_failing_measurements({"corners": []}))

    def test_counts_failing_measurements_per_name_in_record_order(self):
        rec = {
            "corners": [
                {"pass": True, "measurements": [{"name": "trip", "pass": True}]},
                {
                    "pass": False,
                    "measurements": [
                        {"name": "trip", "pass": True},
                        {"name": "hyst", "pass": False},
                    ],
                },
                {
                    "pass": False,
                    "measurements": [
                        {"name": "trip", "pass": False},
                        {"name": "hyst", "pass": False},
                    ],
                },
            ]
        }
        self.assertEqual(
            bcr.sim_failing_measurements(rec),
            "`hyst` at 2 corner(s); `trip` at 1 corner(s)",
        )

    def test_failing_corner_without_flagged_measurement_is_not_guessed(self):
        rec = {"corners": [{"pass": False, "measurements": [{"name": "a", "pass": True}]}]}
        self.assertEqual(
            bcr.sim_failing_measurements(rec),
            "1 corner(s) with no measurement flagged (run-level failure)",
        )


class TestSubsetReason(unittest.TestCase):
    """A verdict extracted from a PVT subset must be labelled as one: "3/3
    corner(s) PASS" from a 3-point subset otherwise reads exactly like
    full-matrix coverage next to a row citing 45 corners (issue #65)."""

    def test_full_matrix_record_has_no_subset_reason(self):
        self.assertIsNone(bcr.sim_subset_reason({"matrix": {"is_subset": False}}))

    def test_record_without_a_matrix_block_is_not_flagged(self):
        self.assertIsNone(bcr.sim_subset_reason({}))
        self.assertIsNone(bcr.sim_subset_reason({"matrix": None}))

    def test_subset_record_returns_its_own_stated_reason(self):
        rec = {"matrix": {"is_subset": True, "subset_reason": "3-point bring-up subset"}}
        self.assertEqual(bcr.sim_subset_reason(rec), "3-point bring-up subset")

    def test_subset_without_a_reason_is_still_flagged(self):
        """The runner will not write one, but the report must not silently
        drop the subset marker if a record somehow lacks the reason text."""
        rec = {"matrix": {"is_subset": True, "subset_reason": ""}}
        self.assertEqual(bcr.sim_subset_reason(rec), "(the record states no reason)")


class TestMcScope(unittest.TestCase):
    """A verdict extracted from a single-point Monte Carlo record must say so:
    "200/200 individual sample(s) PASS" at one process/temp/supply point
    otherwise reads exactly like matrix coverage next to a row citing a
    45-corner sweep (issue #629)."""

    def test_pvt_record_has_no_mc_scope(self):
        self.assertIsNone(bcr.sim_mc_scope({"corners": [], "matrix": {"is_subset": False}}))
        self.assertIsNone(
            bcr.sim_mc_scope({"input_fingerprint": {"kind": "pvt"},
                              "mc_corner": {"process": "tt"}})
        )

    def test_mc_record_states_its_single_point(self):
        rec = {"mc_corner": {"process": "tt_mm", "temperature_c": 27, "vsup": 3.3}}
        text = bcr.sim_mc_scope(rec)
        self.assertIn("tt_mm/27C/3.3V", text)
        self.assertIn("single", text)

    def test_mc_kind_without_coordinates_is_still_flagged(self):
        """An MC record that states no `mc_corner` coordinates still gets the
        scope note -- the missing coordinates must not silently drop the
        qualifier any more than a subset record's missing reason text does."""
        self.assertIn("single", bcr.sim_mc_scope({"klt_request": {}, "mc_corner": {}}))
        self.assertIn("single", bcr.sim_mc_scope({"input_fingerprint": {"kind": "mc"}}))

    def test_partial_coordinates_are_still_listed(self):
        text = bcr.sim_mc_scope({"mc_corner": {"process": "tt_mm"}})
        self.assertIn("tt_mm", text)
        self.assertIn("single", text)

    def test_full_matrix_record_is_untouched(self):
        """Edge case: a full-matrix PVT record (e.g. Line regulation's) must
        render unchanged -- no MC qualifier, no subset qualifier."""
        rec = {"corners": [{"pass": True}], "matrix": {"is_subset": False}}
        self.assertIsNone(bcr.sim_mc_scope(rec))


class TestOfflineCheck(unittest.TestCase):
    """Issue #503: the CI gate is offline -- it never fetches from the store
    and fails loud on a missing or digest-mismatched record."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self._orig = (bcr.SIM_DIR, bcr.ARTIFACT_MANIFEST_DIR, bcr.REPO_ROOT, bcr._fetch_store_record)
        bcr.SIM_DIR, bcr.ARTIFACT_MANIFEST_DIR, bcr.REPO_ROOT = root / "sim", root / "manifests", root
        bcr.ARTIFACT_MANIFEST_DIR.mkdir()

        def no_fetch(manifest, name):
            raise AssertionError("offline mode must never fetch from the store")

        bcr._fetch_store_record = no_fetch
        self.addCleanup(lambda: (setattr(bcr, "SIM_DIR", self._orig[0]),
                                 setattr(bcr, "ARTIFACT_MANIFEST_DIR", self._orig[1]),
                                 setattr(bcr, "REPO_ROOT", self._orig[2]),
                                 setattr(bcr, "_fetch_store_record", self._orig[3])))
        self.rec = bcr.SIM_DIR / "s" / "records"
        self.rec.mkdir(parents=True)
        (self.rec / "r1.md").write_text("# r1\n")
        thermal = ("| Thermal | target | grade |", "- **Thermal**: detail")
        self.enterContext(unittest.mock.patch.object(bcr, "thermal_hysteresis_row", return_value=thermal))
        self.text = "\n".join(("| row | [`r1`](../sim/s/records/r1.md) |", *thermal))

    def _manifest(self, digest):
        (bcr.ARTIFACT_MANIFEST_DIR / "s-r1.manifest.json").write_text(
            json.dumps({"entries": [{"name": "sim/s/records/r1.json", "sha256": digest}]})
        )

    def test_store_only_record_with_digest_passes_without_fetch(self):
        self._manifest("a" * 64)
        self.assertEqual(bcr.offline_check(self.text), [])

    def test_missing_record_md_fails(self):
        (self.rec / "r1.md").unlink()
        self.assertTrue(any("missing" in e for e in bcr.offline_check(self.text)))

    def test_no_twin_and_no_manifest_fails(self):
        self.assertTrue(any("neither committed" in e for e in bcr.offline_check(self.text)))

    def test_malformed_digest_fails(self):
        self._manifest("nothex")
        self.assertTrue(any("sha256" in e for e in bcr.offline_check(self.text)))

    def test_committed_twin_digest_mismatch_fails(self):
        (self.rec / "r1.json").write_text("{}")
        self._manifest("b" * 64)
        self.assertTrue(any("does not hash" in e for e in bcr.offline_check(self.text)))

    def test_committed_twin_digest_match_passes(self):
        (self.rec / "r1.json").write_text("{}")
        self._manifest(bcr.sha256_file(self.rec / "r1.json"))
        self.assertEqual(bcr.offline_check(self.text), [])

    def test_cli_offline_requires_check(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                bcr.parse_args(["--offline"])

    def test_cli_exit_codes(self):
        report = Path(self._tmp.name) / "rep.md"
        report.write_text(self.text)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(bcr.main(["--check", "--offline", "--out", str(report)]), 1)
            self._manifest("a" * 64)
            self.assertEqual(bcr.main(["--check", "--offline", "--out", str(report)]), 0)


def _stub_store_fetch(testcase: unittest.TestCase) -> None:
    """Replace `_fetch_store_record` for tests that call `generate_report()`
    against the live repo. Store-only records (#436/#503) need `klt` and a
    broker, neither of which the headless CI job has; the fail-loud behaviour
    itself is covered by `TestLatestSimRecordStoreOnly`. The stub returns a
    campaign-shaped record (no `evidence_kind`), so selection is unchanged."""
    orig = bcr._fetch_store_record
    bcr._fetch_store_record = lambda manifest, name: {"record_id": Path(name).stem, "overall_pass": True}
    testcase.addCleanup(setattr, bcr, "_fetch_store_record", orig)


class TestNoSelfReferentialProvenance(unittest.TestCase):
    """PR #49 review: the generated report must not embed the identity of the
    commit that generates it, or `--check` fails by construction on the commit
    that ships the regenerated file.

    Both modules' `git` are recorded: the only call site today is
    `_layout_evidence.current_schematic_sha` (the schematic history behind
    every layout freshness verdict), and a generator-side call must not go
    unseen either."""

    def setUp(self):
        _stub_store_fetch(self)
        self._orig = (bcr.git, le.git)
        self.calls: list[tuple[str, ...]] = []

        def recording_git(*args: str) -> str:
            self.calls.append(args)
            return self._orig[0](*args)

        bcr.git = recording_git
        le.git = recording_git

    def tearDown(self):
        bcr.git, le.git = self._orig

    def test_generator_never_asks_git_for_head_or_worktree_state(self):
        bcr.generate_report(skip_netlist_freshness=True)
        self.assertNotEqual(self.calls, [], "expected the generator to consult git at all")
        for args in self.calls:
            self.assertNotIn(
                "HEAD", args, f"generator resolved repo HEAD (self-referential): git {args}"
            )
            self.assertNotEqual(
                args[:1], ("status",), f"generator inspected worktree dirtiness: git {args}"
            )

    def test_report_does_not_name_the_generating_commit(self):
        report = bcr.generate_report(skip_netlist_freshness=True)
        self.assertNotIn("Generated against repo state", report)
        self.assertNotIn("working tree dirty at generation time", report)

    def test_report_is_reproducible_within_a_run(self):
        self.assertEqual(
            bcr.generate_report(skip_netlist_freshness=True),
            bcr.generate_report(skip_netlist_freshness=True),
        )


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


class TestLayoutEvidenceSplit(unittest.TestCase):
    """Issue #885: the layout (DRC/LVS/Area/PEX) evidence helpers live in
    `measurements/_layout_evidence.py` and are re-exported on the generator,
    which reaches the PDK through `sim/bin/_pdk_env.py` instead of executing
    the whole corner runner through `load_corner_run_module()`."""

    REEXPORTED = (
        "AREA_ROW",
        "LDO_CORE_CELL",
        "LAYOUT_RECORD_RE",
        "OVERALL_MD_RE",
        "SCHEMATIC_FILE",
        "SCHEMATIC_FRESHNESS_RE",
        "area_coverage_clause",
        "check_area_freshness",
        "check_drc_input_freshness",
        "check_lvs_geometry_freshness",
        "check_pex_layout_freshness",
        "check_schematic_freshness_from_record",
        "combine_freshness",
        "current_schematic_sha",
        "drc_row_detail",
        "extract_overall_verdict_md",
        "extract_pex_results",
        "latest_area_record",
        "layout_record",
        "read_layout_record_text",
        "read_pointer",
        "rel",
    )

    def test_layout_evidence_imports_neither_store_manifest_pdk_env_nor_the_corner_runner(self):
        imports = _imports(le)
        self.assertLessEqual(
            imports - {"__future__"},
            {"json", "os", "re", "sys", "pathlib", "_record_common", "_digest", "_official_drc"},
        )
        self.assertEqual(_imported_from(le, "_record_common"), ["git"])

    def test_layout_helpers_are_defined_in_layout_evidence(self):
        """The monkeypatch targets the moved tests rely on must be the globals
        the helpers actually read -- an alias re-imported from elsewhere would
        make a patch on `_layout_evidence.<name>` silently miss."""
        for name in self.REEXPORTED:
            if callable(getattr(le, name)):
                self.assertEqual(getattr(le, name).__module__, "_layout_evidence", name)

    def test_layout_helpers_are_reexported_on_the_generator(self):
        for name in self.REEXPORTED:
            self.assertIs(getattr(bcr, name), getattr(le, name), name)

    def test_build_layout_section_is_a_generator_wrapper_over_layout_evidence(self):
        """`bcr.build_layout_section()` keeps its no-argument call shape and
        supplies the PEX record selector `_layout_evidence` deliberately does
        not own."""
        self.assertIsNot(bcr.build_layout_section, le.build_layout_section)
        calls: list[int] = []
        orig = bcr.latest_pex_record
        bcr.latest_pex_record = lambda: calls.append(1) or None
        self.addCleanup(setattr, bcr, "latest_pex_record", orig)
        lines = bcr.build_layout_section()
        self.assertEqual(calls, [1])
        self.assertIn(
            "| Post-layout PEX (issue #20) | **ERROR** | no `sim/pex-post-layout/records/` record | — |",
            lines,
        )

    def test_generator_no_longer_imports_the_corner_runner_shim(self):
        self.assertEqual(
            _imported_from(bcr, "_record_common"),
            [
                "INPUT_FINGERPRINT_VERSION",
                "build_input_fingerprint",
                "git",
                "mc_input_sections",
                "pvt_input_sections",
            ],
        )
        self.assertTrue({"_pdk_env", "_corner_model", "_layout_evidence"} <= _imports(bcr))

    def test_importing_the_generator_executes_neither_the_corner_runner_nor_the_batch_backend(self):
        """The property the shim drop buys: a report import no longer runs
        `corner-run.py`, `_batch_backend.py` or any batch adapter."""
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]); "
            "import build_characterization_report; "
            "print(' '.join(sorted(sys.modules)))"
        )
        loaded = set(
            subprocess.run(
                [sys.executable, "-c", code, str(MEASUREMENTS_DIR)],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.split()
        )
        self.assertTrue({"_pdk_env", "_corner_model", "_layout_evidence"} <= loaded)
        self.assertFalse(
            {"corner_run", "_batch_backend", "_batch_adapters", "_batch_allowlist"} & loaded
        )
        self.assertFalse([m for m in loaded if m.startswith("batch_")])


def _report_fixture(
    *,
    sim_freshness: str = "fresh",
    sim_freshness_prose: str = "fresh (a live xschem re-netlist of the current testbench "
    "schematic matches the committed netlist snapshot verbatim)",
    record_id: str = "20260101-000000-aaaaaaa",
    verdict: str = "**PASS**",
    tally: str = "45/45 corner(s) PASS",
    layout_freshness: str = "fresh",
) -> str:
    """A miniature report with the same shape the generator emits, so the
    normaliser is exercised against structure rather than against whatever
    happens to be committed today."""
    return f"""# LDO characterization report (against the ratified spec)

Prose that mentions `--check` and the Freshness column in passing.

## Per-spec-row characterization

| Parameter | Ratified target | Verdict (vs ratified target) | Evidence | Freshness |
|---|---|---|---|---|
| Input | 3.3 V ±10% | N/A | — | — |
| Dropout @ 50 mA | < 300 mV | {verdict} | [`{record_id}`](../sim/dropout-vs-load/records/{record_id}.md) | {sim_freshness} |
| Iq (excl. load current) | < 30 µA | **FAIL** (PVT subset) | [`20260102-000000-bbbbbbb`](../sim/iq/records/20260102-000000-bbbbbbb.md) | STALE |
| Thermal | Tj ≤ 125 °C | **PASS** | [`20260103-000000-ccccccc`](../sim/thermal/records/20260103-000000-ccccccc.md) | unverified |

### Evidence detail

- **Input**: N/A — exercised as a stimulus condition inside every PVT testbench below.
- **Dropout @ 50 mA**: {verdict} (vs the ratified spec row) — `sim/dropout-vs-load` record [`{record_id}`](../sim/dropout-vs-load/records/{record_id}.md), {tally}. Freshness: {sim_freshness_prose}.
- **Iq (excl. load current)**: **FAIL** (vs the ratified spec row) — `sim/iq` record [`20260102-000000-bbbbbbb`](../sim/iq/records/20260102-000000-bbbbbbb.md), 36/45 corner(s) PASS. Freshness: STALE (a live xschem re-netlist of the current testbench schematic no longer matches the committed netlist snapshot). Failing measurement(s), per the record: `iq_full_load_ua` at 9 corner(s). **PVT subset, not the full matrix this experiment declares** — the record's own stated reason: 3-point bring-up subset
- **Thermal**: **PASS** (vs the ratified spec row) — `sim/thermal` record [`20260103-000000-ccccccc`](../sim/thermal/records/20260103-000000-ccccccc.md), 15/15 corner(s) PASS. Freshness: unverified: PDK/toolchain unavailable (no PDK at /nope/sky130A. install it with: volare fetch).

{bcr.LAYOUT_SECTION_HEADING}

| Check | Verdict (record's own) | Record | Freshness |
|---|---|---|---|
| DRC (issue #16) | **PASS** (status=clean, violation_count=0) | [`20260104-000000-ddddddd`](../layout/ldo-core/reports/20260104-000000-ddddddd/record.md) | {layout_freshness} |

## Limitations

- Prose.
"""


class TestNormalizeSimFreshness(unittest.TestCase):
    """Issue #220. The per-`sim/` Freshness column is produced by a live xschem
    re-netlist, so it is the one part of this report a PDK-less runner cannot
    reproduce. `--check --ignore-sim-freshness` normalises exactly that much --
    and the assertions below are mostly about what it must still catch, since
    a normaliser that ate too much would pass vacuously and reinstate the #215
    blind spot this gate exists to close."""

    def test_mc_scope_clause_does_not_block_freshness_normalisation(self):
        """PR #633 review: the single-point-MC clause follows the Freshness
        sentence, so two machines' verdicts must still collapse together."""
        def report(prose):
            return _report_fixture(sim_freshness_prose=prose).replace(
                "45/45 corner(s) PASS. Freshness: " + prose + ".",
                "45/45 corner(s) PASS. Freshness: " + prose + ". "
                "**Single-point MC, not a PVT or load sweep** \u2014 one point",
            )

        pdk_side = report("STALE (a live xschem re-netlist no longer matches)")
        self.assertIn("**Single-point MC", pdk_side)
        self.assertEqual(
            bcr.normalize_sim_freshness(pdk_side),
            bcr.normalize_sim_freshness(report("unverified: PDK/toolchain unavailable")),
        )

    def test_normalizes_every_sim_freshness_token_in_the_table(self):
        out = bcr.normalize_sim_freshness(_report_fixture())
        header, _, body = out.partition(bcr.LAYOUT_SECTION_HEADING)
        for token in ("| fresh |", "| STALE |", "| unverified |"):
            self.assertNotIn(token, header, f"{token} survived normalisation")
        self.assertEqual(header.count(f"| {bcr.FRESHNESS_PLACEHOLDER} |"), 3)

    def test_leaves_na_rows_em_dash_alone(self):
        """A row losing its evidence is drift, not a freshness change."""
        out = bcr.normalize_sim_freshness(_report_fixture())
        self.assertIn("| Input | 3.3 V ±10% | N/A | — | — |", out)

    def test_normalizes_the_freshness_clause_of_every_detail_bullet(self):
        out = bcr.normalize_sim_freshness(_report_fixture())
        self.assertNotIn("Freshness: fresh", out)
        self.assertNotIn("Freshness: STALE", out)
        self.assertNotIn("Freshness: unverified", out)
        self.assertEqual(out.count(f"Freshness: {bcr.FRESHNESS_PLACEHOLDER}."), 3)

    def test_detail_bullet_text_after_the_freshness_clause_survives(self):
        """The clause ends at its own sentence -- the failing-measurement list
        and the `(PVT subset)` reason after it are real evidence and must stay
        compared."""
        out = bcr.normalize_sim_freshness(_report_fixture())
        self.assertIn(
            "Failing measurement(s), per the record: `iq_full_load_ua` at 9 corner(s).", out
        )
        self.assertIn("the record's own stated reason: 3-point bring-up subset", out)

    def test_a_period_inside_the_freshness_prose_does_not_truncate_the_match(self):
        """The `unverified: PDK/toolchain unavailable (...)` text can embed a
        period; stopping there would leave environment-specific residue in the
        'normalised' text and fail on a healthy tree."""
        out = bcr.normalize_sim_freshness(_report_fixture())
        self.assertNotIn("/nope/sky130A", out)
        self.assertNotIn("volare fetch", out)

    def test_error_freshness_is_normalized_too(self):
        """`ERROR` (#215/#218) is reachable only on the PDK path -- the same
        record reads `unverified` without the toolchain."""
        out = bcr.normalize_sim_freshness(
            _report_fixture(
                sim_freshness="ERROR",
                sim_freshness_prose="ERROR: record `x` under sim/y has no 'links'",
            )
        )
        self.assertNotIn("| ERROR |", out)
        self.assertNotIn("Freshness: ERROR", out)

    def test_layout_section_freshness_is_left_verbatim(self):
        """The layout Freshness column compares git history and `LATEST*`
        pointers -- no toolchain -- so it stays gated on every push/PR."""
        out = bcr.normalize_sim_freshness(_report_fixture(layout_freshness="STALE"))
        _, _, layout = out.partition(bcr.LAYOUT_SECTION_HEADING)
        self.assertIn("| STALE |", layout)
        self.assertNotIn(bcr.FRESHNESS_PLACEHOLDER, layout)

    def test_is_idempotent(self):
        once = bcr.normalize_sim_freshness(_report_fixture())
        self.assertEqual(bcr.normalize_sim_freshness(once), once)

    def test_reports_differing_only_in_sim_freshness_compare_equal(self):
        pdk_side = _report_fixture()
        headless_side = _report_fixture(
            sim_freshness="unverified",
            sim_freshness_prose="unverified: --no-netlist-freshness passed",
        )
        self.assertNotEqual(pdk_side, headless_side)
        self.assertEqual(
            bcr.normalize_sim_freshness(pdk_side),
            bcr.normalize_sim_freshness(headless_side),
        )

    def test_does_not_mask_a_drifted_record_id(self):
        self.assertNotEqual(
            bcr.normalize_sim_freshness(_report_fixture()),
            bcr.normalize_sim_freshness(_report_fixture(record_id="20260909-000000-deadbee")),
        )

    def test_does_not_mask_a_drifted_verdict(self):
        self.assertNotEqual(
            bcr.normalize_sim_freshness(_report_fixture()),
            bcr.normalize_sim_freshness(_report_fixture(verdict="**FAIL**")),
        )

    def test_does_not_mask_a_drifted_corner_tally(self):
        self.assertNotEqual(
            bcr.normalize_sim_freshness(_report_fixture()),
            bcr.normalize_sim_freshness(_report_fixture(tally="44/45 corner(s) PASS")),
        )

    def test_does_not_mask_drifted_layout_freshness(self):
        self.assertNotEqual(
            bcr.normalize_sim_freshness(_report_fixture()),
            bcr.normalize_sim_freshness(_report_fixture(layout_freshness="STALE")),
        )

    def test_raises_when_the_section_boundary_is_missing(self):
        """Without the boundary the function cannot tell PDK-dependent
        freshness from git-derived freshness, and normalising the whole
        document would silently stop checking the layout column."""
        with self.assertRaises(RuntimeError):
            bcr.normalize_sim_freshness("# report\n\nno layout heading here\n")

    def test_live_report_is_actually_normalized_somewhere(self):
        """Anti-vacuity: if the report's shape ever changes such that the
        substitutions stop matching, the gate must not quietly become a
        no-op comparison of two un-normalised documents."""
        _stub_store_fetch(self)
        report = bcr.generate_report(skip_netlist_freshness=True)
        normalized = bcr.normalize_sim_freshness(report)
        self.assertNotEqual(normalized, report)
        self.assertIn(bcr.FRESHNESS_PLACEHOLDER, normalized)


class TestCheckCli(unittest.TestCase):
    """Issue #220: the PDK-free regenerate-and-compare mode (`--check
    --ignore-sim-freshness`), exercised end to end. Not what headless CI
    runs: `npm run check:ci` reaches the report only through the offline
    citation check (`check:characterization` in package.json)."""

    def setUp(self):
        _stub_store_fetch(self)
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.report_path = Path(self._tmpdir.name) / "characterization.md"
        self.report = bcr.generate_report(skip_netlist_freshness=True)

    def _run(self, *argv: str) -> int:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            return bcr.main(list(argv))

    def test_ignore_sim_freshness_requires_check(self):
        """Writing a report whose freshness column is a placeholder would
        commit a rollup that states nothing about freshness."""
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                bcr.parse_args(["--ignore-sim-freshness"])

    def test_passes_on_a_current_report(self):
        self.report_path.write_text(self.report)
        self.assertEqual(
            self._run("--check", "--ignore-sim-freshness", "--out", str(self.report_path)), 0
        )

    def test_passes_when_only_the_sim_freshness_column_differs(self):
        """The committed file is generated WITH the PDK, so its cells say
        fresh/STALE where a headless run says unverified. That difference is
        the whole reason this mode exists -- it must not fail."""
        # Only the LAST cell is the schematic Freshness verdict; the Inputs
        # column before it is headless and must stay compared (#237). Only the
        # per-spec-row section is PDK-dependent: the layout section's
        # Freshness (which can itself read `unverified`, #304) is headless.
        idx = self.report.index(bcr.LAYOUT_SECTION_HEADING)
        head, tail = self.report[:idx], self.report[idx:]
        pdk_flavoured = re.sub(
            r"\| unverified \|$", "| fresh |", head, flags=re.MULTILINE
        ).replace(
            "Freshness: unverified: --no-netlist-freshness passed",
            "Freshness: fresh (a live xschem re-netlist of the current testbench "
            "schematic matches the committed netlist snapshot verbatim)",
        ) + tail
        self.assertNotEqual(pdk_flavoured, self.report)
        self.report_path.write_text(pdk_flavoured)
        self.assertEqual(
            self._run("--check", "--ignore-sim-freshness", "--out", str(self.report_path)), 0
        )

    def test_fails_on_a_drifted_record_id(self):
        """The drift class that went unnoticed for two days in #215."""
        drifted = re.sub(r"\[`(\d{8}-\d{6})-([0-9a-f]{7,8})`\]", r"[`\1-deadbee`]", self.report, count=1)
        self.assertNotEqual(drifted, self.report)
        self.report_path.write_text(drifted)
        self.assertEqual(
            self._run("--check", "--ignore-sim-freshness", "--out", str(self.report_path)), 1
        )

    def test_fails_when_only_the_inputs_column_drifts(self):
        """#237: the headless Inputs verdict is compared even under
        --ignore-sim-freshness (only the schematic Freshness cell is masked)."""
        drifted = self.report.replace("| unverified | unverified |", "| STALE | unverified |", 1)
        self.assertNotEqual(drifted, self.report)
        self.report_path.write_text(drifted)
        self.assertEqual(
            self._run("--check", "--ignore-sim-freshness", "--out", str(self.report_path)), 1
        )

    def test_fails_on_a_missing_report(self):
        self.assertEqual(
            self._run("--check", "--ignore-sim-freshness", "--out", str(self.report_path)), 1
        )


class TestInputFreshness(unittest.TestCase):
    """Issue #237: experiment/solver freshness, headless and independent of the
    schematic re-netlist. Each dimension must move on its own; prose-only
    manifest edits must not; legacy records must read `unverified`."""

    PVT = {
        "slug": "demo",
        "title": "Demo",
        "claim": "prose claim",
        "schematic": "testbench/tb.sch",
        "corners": {"process": ["tt", "ss"], "temperature_c": [27], "supply_v": [3.3]},
        "corners_note": "prose",
        "quick_subset": [["tt", 27, 3.3]],
        "deck": {
            "options": ["wnflag=1"],
            "params": {"a": 1},
            "analyses": ["* a comment", "", "dc temp 80 180 2"],
        },
        "measurements": [
            {"name": "m1", "expr": "v(vout)", "unit": "V", "min": 1.0, "max": 2.0, "note": "n"}
        ],
        "spread_checks": [{"measurement": "m1", "min_spread": 0.03, "note": "x"}],
    }
    MC = {
        "slug": "mcdemo",
        "claim": "prose",
        "schematic": "testbench/tb.sch",
        "mc_corner": {"process": "tt_mm", "temperature_c": 27, "vsup": 3.3, "note": "p"},
        "mc_analysis": {"kind": "tran", "args": "10u 3m uic", "note": "p"},
        "mc_measurements": [
            {"name": "v", "spice": ".meas tran v avg v(vout)", "unit": "V",
             "limits": {"min": 1.7, "max": 1.9}, "note": "p"}
        ],
        "monte_carlo_defaults": {"n": 200},
    }
    SPICEINIT = "option klu\n"

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        root = Path(self._tmpdir.name)
        (root / "sim" / "demo").mkdir(parents=True)
        self._orig = (bcr.REPO_ROOT, bcr.SIM_DIR)
        bcr.REPO_ROOT, bcr.SIM_DIR = root, root / "sim"
        self.addCleanup(lambda: setattr(bcr, "REPO_ROOT", self._orig[0]))
        self.addCleanup(lambda: setattr(bcr, "SIM_DIR", self._orig[1]))
        (root / "sim" / "spiceinit").write_text(self.SPICEINIT)
        self.manifest = root / "sim" / "demo" / "experiment.json"

    def _write(self, raw):
        self.manifest.write_text(json.dumps(raw))

    def _record(self, raw, kind="pvt", **extra):
        if kind == "pvt":
            sections = bcr.pvt_input_sections(raw, self.SPICEINIT)
        else:
            sections = bcr.mc_input_sections(raw)
        rec = {
            "links": {"manifest": "sim/demo/experiment.json"},
            "input_fingerprint": bcr.build_input_fingerprint(kind, sections),
        }
        if kind == "mc":
            rec["klt_request"] = {}
        rec.update(extra)
        return rec

    def _edit(self, raw, fn):
        import copy

        raw = copy.deepcopy(raw)
        fn(raw)
        return raw

    def test_unchanged_inputs_are_fresh(self):
        self._write(self.PVT)
        self.assertTrue(bcr.check_input_freshness("demo", self._record(self.PVT)).startswith("fresh"))

    def test_each_execution_input_changes_independently(self):
        cases = {
            "analyses": lambda r: r["deck"]["analyses"].append("dc temp 1 2 1"),
            "measurements": lambda r: r["measurements"][0].update(expr="v(vin)"),
            "matrix": lambda r: r["corners"].update(supply_v=[3.3, 3.6]),
        }
        for dim, fn in cases.items():
            with self.subTest(dim=dim):
                self._write(self._edit(self.PVT, fn))
                out = bcr.check_input_freshness("demo", self._record(self.PVT))
                self.assertTrue(out.startswith("STALE"), out)
                self.assertIn(dim, out)
                for other in {"analyses", "measurements", "matrix", "solver"} - {dim}:
                    self.assertNotIn(other, out)

    def test_measurement_bound_change_is_stale(self):
        self._write(self._edit(self.PVT, lambda r: r["measurements"][0].update(max=1.9)))
        out = bcr.check_input_freshness("demo", self._record(self.PVT))
        self.assertTrue(out.startswith("STALE") and "measurements" in out, out)

    def test_solver_settings_change_is_stale(self):
        self._write(self.PVT)
        rec = self._record(self.PVT)
        (bcr.SIM_DIR / "spiceinit").write_text(self.SPICEINIT + "option noopac\n")
        out = bcr.check_input_freshness("demo", rec)
        self.assertTrue(out.startswith("STALE") and "solver" in out, out)

    def test_prose_only_edits_stay_fresh(self):
        def prose(r):
            r["claim"] = "totally different prose"
            r["title"] = "New"
            r["corners_note"] = "edited"
            r["measurements"][0].update(note="edited", unit="mV")
            r["spread_checks"][0]["note"] = "edited"
            r["deck"]["analyses"] = ["* another comment", "dc temp 80 180 2", ""]
            r["corners"]["supply_v"] = [3.30]
        self._write(self._edit(self.PVT, prose))
        out = bcr.check_input_freshness("demo", self._record(self.PVT))
        self.assertTrue(out.startswith("fresh"), out)

    def test_legacy_record_is_unverified_and_unmodified(self):
        self._write(self.PVT)
        rec = {"links": {"manifest": "sim/demo/experiment.json"}}
        before = json.dumps(rec, sort_keys=True)
        out = bcr.check_input_freshness("demo", rec)
        self.assertTrue(out.startswith("unverified: analyses, measurements, matrix, solver"), out)
        self.assertIn("legacy", out)
        self.assertEqual(json.dumps(rec, sort_keys=True), before)

    def test_legacy_pvt_record_with_init_hash_still_compares_solver(self):
        self._write(self.PVT)
        good = {"links": {"manifest": "sim/demo/experiment.json"},
                "tools": {"spiceinit_sha256": bcr.pvt_input_sections(self.PVT, self.SPICEINIT)["solver"]}}
        out = bcr.check_input_freshness("demo", good)
        self.assertTrue(out.startswith("unverified: analyses, measurements, matrix "), out)
        self.assertIn("matching: solver", out)
        bad = {"links": good["links"], "tools": {"spiceinit_sha256": "0" * 64}}
        self.assertTrue(bcr.check_input_freshness("demo", bad).startswith("STALE"))

    def test_unknown_fingerprint_version_is_unverified(self):
        self._write(self.PVT)
        rec = self._record(self.PVT)
        rec["input_fingerprint"]["version"] = 999
        self.assertTrue(bcr.check_input_freshness("demo", rec).startswith("unverified"))

    def test_missing_manifest_is_unverified(self):
        self.assertTrue(bcr.check_input_freshness("demo", self._record(self.PVT)).startswith("unverified"))

    def test_mc_has_no_solver_dimension_and_ignores_spiceinit(self):
        self._write(self.MC)
        rec = self._record(self.MC, kind="mc")
        self.assertNotIn("solver", rec["input_fingerprint"]["sections"])
        (bcr.SIM_DIR / "spiceinit").write_text("option something-else\n")
        out = bcr.check_input_freshness("demo", rec)
        self.assertTrue(out.startswith("fresh"), out)
        self.assertIn("not applicable", out)

    def test_mc_dimensions_change_independently_and_prose_does_not(self):
        rec = self._record(self.MC, kind="mc")
        cases = {
            "analyses": lambda r: r["mc_analysis"].update(args="10u 4m uic"),
            "measurements": lambda r: r["mc_measurements"][0]["limits"].update(max=1.85),
            "matrix": lambda r: r["mc_corner"].update(vsup=3.0),
        }
        for dim, fn in cases.items():
            with self.subTest(dim=dim):
                self._write(self._edit(self.MC, fn))
                out = bcr.check_input_freshness("demo", rec)
                self.assertTrue(out.startswith("STALE") and dim in out, out)
        def prose(r):
            r["claim"] = "x"
            r["mc_analysis"]["note"] = "y"
            r["mc_measurements"][0]["note"] = "z"
            r["monte_carlo_defaults"]["n"] = 50
        self._write(self._edit(self.MC, prose))
        self.assertTrue(bcr.check_input_freshness("demo", rec).startswith("fresh"))

    def test_inputs_verdict_survives_ignore_sim_freshness_normalisation(self):
        """The Inputs verdict must not be masked by `--ignore-sim-freshness`."""
        report = (
            "| P | T | V | E | Inputs | Freshness |\n|---|---|---|---|---|---|\n"
            "| Output | x | **PASS** | [`r`](a.md) | STALE | fresh |\n"
            "- **Output**: **PASS** — rec. Experiment/solver inputs: STALE (changed: matrix). "
            "Freshness: fresh (x).\n\n"
            f"{bcr.LAYOUT_SECTION_HEADING}\n"
        )
        norm = bcr.normalize_sim_freshness(report)
        self.assertIn("| STALE | <freshness not compared> |", norm)
        self.assertIn("Experiment/solver inputs: STALE (changed: matrix).", norm)
        self.assertNotEqual(
            norm, bcr.normalize_sim_freshness(report.replace("| STALE |", "| fresh |", 1))
        )

    def test_fingerprint_is_deterministic_and_numeric_spelling_insensitive(self):
        a = bcr.pvt_input_sections(self.PVT, self.SPICEINIT)
        b = bcr.pvt_input_sections(
            self._edit(self.PVT, lambda r: r["corners"].update(temperature_c=[27.0])), self.SPICEINIT
        )
        self.assertEqual(a, b)
        fp = bcr.build_input_fingerprint("pvt", a)
        self.assertEqual(fp, bcr.build_input_fingerprint("pvt", dict(reversed(list(a.items())))))
        self.assertEqual(fp["version"], bcr.INPUT_FINGERPRINT_VERSION)



class TestMalformedCampaignVerdict(unittest.TestCase):
    """Issue #255: a selected campaign's `overall_pass` must be a JSON boolean.
    Anything else is an evidence ERROR naming the record -- never coerced to
    PASS/FAIL by truthiness, and never replaced by an older campaign."""

    SLUG = "fake-slug"
    PARAM = "Fake param"
    ROWS = [{"parameter": PARAM, "draft_target": "< 1", "draft_stretch": "—",
             "src": "G+S", "note": ""}]
    MISSING = object()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self._saved = (bcr.REPO_ROOT, bcr.SIM_DIR, dict(bcr.EVIDENCE_MAP))
        bcr.REPO_ROOT, bcr.SIM_DIR = root, root / "sim"
        bcr.EVIDENCE_MAP[self.PARAM] = self.SLUG
        bcr.EVIDENCE_ERRORS.clear()
        self.addCleanup(self._restore)

    def _restore(self):
        bcr.REPO_ROOT, bcr.SIM_DIR = self._saved[0], self._saved[1]
        bcr.EVIDENCE_MAP.clear()
        bcr.EVIDENCE_MAP.update(self._saved[2])
        bcr.EVIDENCE_ERRORS.clear()

    def _write(self, record_id, overall=True, **extra):
        d = bcr.SIM_DIR / self.SLUG / "records"
        d.mkdir(parents=True, exist_ok=True)
        data = {"record_id": record_id, **extra}
        if overall is not self.MISSING:
            data["overall_pass"] = overall
        (d / f"{record_id}.json").write_text(json.dumps(data))
        (d / f"{record_id}.md").write_text(f"# {record_id}\n")

    def _row(self):
        table, detail = bcr.build_spec_row_table(self.ROWS, True)
        return table[-1], detail[-1]

    def test_valid_booleans_render_unchanged(self):
        for value, word in ((True, "PASS"), (False, "FAIL")):
            with self.subTest(value=value):
                bcr.EVIDENCE_ERRORS.clear()
                self._write("20260101-000000-good", value)
                row, _ = self._row()
                self.assertIn(f"**{word}**", row)
                self.assertEqual(bcr.EVIDENCE_ERRORS, [])

    def test_electrical_clamp_pass_leaves_continuous_short_unqualified(self):
        self.SLUG = "current-limit"
        bcr.EVIDENCE_MAP[self.PARAM] = self.SLUG
        for overall, grade, clamp in ((True, "PARTIAL", "PASS"), (False, "FAIL", "FAIL")):
            with self.subTest(overall=overall):
                self._write("20260101-000000-clamp", overall)
                row, detail = self._row()
                for text in (row, detail):
                    self.assertIn(f"**{grade}** (electrical clamp **{clamp}**, continuous-short survival unqualified)", text)

    def test_non_boolean_verdicts_are_errors_not_pass_or_fail(self):
        bad = ["false", "true", "", "PASS", 0, 1, None, self.MISSING, [], [True], {}, {"a": 1}]
        for value in bad:
            with self.subTest(value=repr(value)):
                bcr.EVIDENCE_ERRORS.clear()
                self._write("20260101-000000-bad", value)
                row, detail = self._row()
                self.assertIn("**ERROR**", row)
                self.assertNotIn("**PASS**", row)
                self.assertNotIn("**FAIL**", row)
                self.assertIn("20260101-000000-bad", detail)
                self.assertEqual(len(bcr.EVIDENCE_ERRORS), 1)
                self.assertIn("20260101-000000-bad", bcr.EVIDENCE_ERRORS[0])

    def test_valid_older_then_invalid_newer_errors_naming_newer(self):
        self._write("20260101-000000-older", True)
        self._write("20260202-000000-newer", "false")
        row, detail = self._row()
        self.assertIn("**ERROR**", row)
        self.assertIn("20260202-000000-newer", row)
        self.assertNotIn("20260101-000000-older", row + detail)
        self.assertIn("20260202-000000-newer", bcr.EVIDENCE_ERRORS[0])

    def test_derived_record_with_no_verdict_is_still_excluded(self):
        self._write("20260101-000000-camp", False)
        self._write("20260202-000000-yield", self.MISSING, evidence_kind="yield")
        row, _ = self._row()
        self.assertIn("**FAIL**", row)
        self.assertIn("20260101-000000-camp", row)
        self.assertEqual(bcr.EVIDENCE_ERRORS, [])

    def test_subset_disclosure_and_freshness_still_rendered_for_valid_record(self):
        self._write("20260101-000000-sub", True,
                    matrix={"is_subset": True, "subset_reason": "3-point subset"})
        row, detail = self._row()
        self.assertIn("(PVT subset)", row)
        self.assertIn("3-point subset", detail)
        self.assertIn("unverified: --no-netlist-freshness passed", detail)

    def test_mc_record_verdict_is_scoped_not_bare(self):
        """Issue #629: an MC record's verdict carries the single-point scope
        qualifier next to it, and the detail names the record's own point."""
        self._write("20260101-000000-mc", True,
                    klt_request={"analysis": {"kind": "tran"}},
                    mc_corner={"process": "tt_mm", "temperature_c": 27, "vsup": 3.3})
        row, detail = self._row()
        self.assertIn("**PASS** (single-point MC)", row)
        self.assertNotIn("**PASS** |", row)
        self.assertIn("Single-point MC", detail)
        self.assertIn("tt_mm/27C/3.3V", detail)

    def test_full_matrix_record_renders_without_either_qualifier(self):
        """Edge case: a full-matrix PVT record keeps its bare verdict."""
        self._write("20260101-000000-full", True,
                    matrix={"is_subset": False}, corners=[{"pass": True}])
        row, _ = self._row()
        self.assertIn("**PASS** |", row)
        self.assertNotIn("(single-point MC)", row)
        self.assertNotIn("(PVT subset)", row)

    def test_cli_exits_nonzero_on_malformed_verdict(self):
        self._write("20260101-000000-bad", "false")
        saved_spec = bcr.parse_spec_rows
        bcr.parse_spec_rows = lambda _text: self.ROWS
        self.addCleanup(lambda: setattr(bcr, "parse_spec_rows", saved_spec))
        out = Path(self._tmp.name) / "out.md"
        out.write_text("x")
        for argv in (["--check", "--ignore-sim-freshness"], ["--stdout"], []):
            with self.subTest(argv=argv):
                err = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    rc = bcr.main([*argv, "--out", str(out)])
                self.assertEqual(rc, 1)
                self.assertIn("20260101-000000-bad", err.getvalue())
        self.assertEqual(out.read_text(), "x")


class TestWindowGridDisclosure(unittest.TestCase):
    """Issue #313: the report keeps PVT coverage and COUT/ESR coverage apart and
    never claims window qualification from a record that did not evidence it."""

    def test_record_without_grid_is_declared_not_evidenced(self):
        text = bcr.sim_window_grid_disclosure("load-transient", {"record_id": "old"})
        self.assertIn("declared but not", text)
        self.assertIn("no claim of COUT/ESR window qualification", text)
        self.assertIn("not a continuous-window proof", text)
        self.assertIn("separate from the PVT coverage", text)

    def test_incomplete_grid_is_disclosed_and_not_qualified(self):
        rec = {"window_grid": {"complete": False, "pass": False,
                               "conditions_passing": 10, "conditions_expected": 42}}
        text = bcr.sim_window_grid_disclosure("load-transient", rec)
        self.assertIn("INCOMPLETE", text)
        self.assertIn("10/42", text)
        self.assertIn("NOT qualified", text)

    def test_complete_failing_grid_is_not_qualified(self):
        rec = {"window_grid": {"complete": True, "pass": False,
                               "conditions_passing": 41, "conditions_expected": 42}}
        text = bcr.sim_window_grid_disclosure("load-transient", rec)
        self.assertIn("complete but failing", text)
        self.assertIn("NOT qualified", text)

    def test_passing_grid_still_states_finite_sample(self):
        rec = {"window_grid": {"complete": True, "pass": True,
                               "conditions_passing": 42, "conditions_expected": 42}}
        text = bcr.sim_window_grid_disclosure("load-transient", rec)
        self.assertIn("interior worst case", text)

    def test_experiment_without_grid_gets_no_clause(self):
        self.assertIsNone(bcr.sim_window_grid_disclosure("pdk-smoke", {}))
        self.assertIsNone(bcr.sim_window_grid_disclosure("no-such-experiment", {}))


class TestThermalHysteresisRow(unittest.TestCase):
    """Exercise the final #908 schema, including its unbracketed rated-load case."""

    ROW = {"parameter": "Thermal", "draft_target": "target"}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        sim = root / "sim"
        directory = Path("thermal/hysteresis") / bcr.THERMAL_HYSTERESIS_RECORD
        (sim / directory).mkdir(parents=True)
        self.grade = sim / directory / bcr.THERMAL_REGRADE
        self.record = json.loads((bcr.SIM_DIR / directory / bcr.THERMAL_REGRADE).read_text())
        for rel in ("design", "sim/thermal/testbench", "sim/thermal/experiment.json",
                    "sim/spiceinit", "sim/pdk.json", f"sim/{directory}/netlist.spice"):
            (root / rel).symlink_to(bcr.REPO_ROOT / rel)
        self.addCleanup(setattr, bcr, "SIM_DIR", bcr.SIM_DIR)
        bcr.SIM_DIR = sim
        self.addCleanup(bcr.EVIDENCE_ERRORS.clear)

    def render(self):
        self.grade.write_text(json.dumps(self.record))
        return bcr.thermal_hysteresis_row(self.ROW)

    def test_two_load_regrade_discloses_unresolved_trip_and_prepared_recovery(self):
        table, detail = self.render()
        self.assertIn("DR-005 nominal **FAIL**, comparator bounds **PARTIAL** (29/30 resolved)", table)
        self.assertIn("1.8 kΩ 172.34/159.22/13.125 °C, 36 Ω 172.97/159.22/13.75 °C", detail)
        self.assertNotIn(bcr.THERMAL_REGRADE, table)  # cell cites the record directory
        self.assertIn(bcr.THERMAL_REGRADE, detail)
        self.assertIn("1.8 kΩ: 15/15 resolved", detail)
        self.assertIn("interval floor 11.875 °C", detail)
        self.assertIn("36 Ω: 14/15 resolved", detail)
        self.assertIn("interval floor 12.8125 °C", detail)
        self.assertIn("ff_2.97V_36", detail)
        self.assertIn("29/30 turn-offs and 30/30 recoveries from a prepared shutdown", detail)

    def test_measured_bound_failure_takes_precedence_over_unresolved(self):
        case = self.record["cases"]["ss_3.30V_36"]
        for field, value in (("t_trip_rising_c", {"bracket": [124.9, 130]}),
                             ("hysteresis_c", {"min": -0.5})):
            with self.subTest(field=field), unittest.mock.patch.dict(case, {field: value}):
                table, detail = self.render()
                self.assertIn("comparator bounds **FAIL**", table)
                self.assertIn("Failed comparator bounds: ss_3.30V_36", detail)

    def test_resolving_last_corner_does_not_clear_nominal_failure(self):
        case = self.record["cases"]["ff_2.97V_36"]
        case.update({k: self.record["cases"]["ff_3.30V_36"][k]
                     for k in ("t_trip_rising_c", "hysteresis_c", "turn_off")})
        self.assertIn("DR-005 nominal **FAIL**, comparator bounds **PASS** (30/30 resolved)", self.render()[0])

    def test_missing_case_cannot_be_a_full_matrix(self):
        del self.record["cases"]["ff_2.97V_36"]
        self.assertIn("**ERROR**", self.render()[0])

    def test_mismatched_execution_pin_or_dut_is_visible(self):
        self.record["worker_pdk"]["pinned_commit"] = "old"
        self.record["fingerprints"]["dut_schematic_sha256"] = "old"
        self.assertIn("STALE (worker PDK, deck, spiceinit) | STALE (DUT and bench hashes)", self.render()[0])

    def test_offline_check_catches_a_stale_thermal_verdict(self):
        self.grade.write_text(json.dumps(self.record))
        row = next(r for r in bcr.parse_spec_rows(bcr.SPEC_FILE.read_text()) if r["parameter"] == "Thermal")
        report = "\n".join(bcr.thermal_hysteresis_row(row))
        self.assertEqual(bcr.offline_check(report), [])
        self.assertTrue(bcr.offline_check(report.replace("**PARTIAL**", "**PASS**")))
        self.assertTrue(bcr.offline_check(report.replace("nominal **FAIL**", "nominal **PASS**")))
        self.assertIn("Thermal row missing", " ".join(bcr.offline_check("")))

    def test_missing_final_grade_is_a_diagnosed_error(self):
        table, _ = bcr.thermal_hysteresis_row(self.ROW)
        self.assertIn("**ERROR**", table)
        self.assertTrue(bcr.EVIDENCE_ERRORS)


if __name__ == "__main__":
    unittest.main()
