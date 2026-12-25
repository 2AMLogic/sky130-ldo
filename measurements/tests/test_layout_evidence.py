"""Unit coverage for measurements/_layout_evidence.py (issue #885).

The layout (DRC / LVS / Area / PEX) evidence, freshness and section-rendering
helpers were extracted from `build_characterization_report.py`, and their
tests move with them. PDK-free by design, like the generator suite: the
layout section's freshness is derived from git history, `LATEST*` pointers and
GDS content hashes, so every case runs a fixture tree under a temp dir with no
toolchain.

Two conventions matter here:

1. The module under test owns the globals its helpers read (`LAYOUT_DIR`,
   `REPO_ROOT`, `current_schematic_sha`, `read_pointer`, `_sha256_of`, ...),
   so the fixtures patch them on `_layout_evidence` directly -- the same rule
   `sim/tests/_batch_test_harness.py` applies to `_pdk_env` after #827. A
   patch on `build_characterization_report.<name>` only rebinds the re-exported
   alias and never reaches the caller's globals.
2. Rows are still asserted through the generator's public entry points
   (`build_spec_row_table` for the Area row, `build_layout_section` for the
   layout section), so what is asserted is what the committed report says.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

MEASUREMENTS_DIR = Path(__file__).resolve().parent.parent
if str(MEASUREMENTS_DIR) not in sys.path:
    sys.path.insert(0, str(MEASUREMENTS_DIR))
import build_characterization_report as bcr  # noqa: E402
import _layout_evidence as le  # noqa: E402


class TestVerdictExtraction(unittest.TestCase):
    def test_overall_verdict_md(self):
        text = "# record\n\nprose\n\n## Overall verdict: PASS (0 violations)\n\nmore\n"
        self.assertEqual(le.extract_overall_verdict_md(text), "PASS (0 violations)")

    def test_overall_verdict_md_missing(self):
        self.assertIsNone(le.extract_overall_verdict_md("no verdict line here"))

    def test_pex_results_are_grouped_by_heading(self):
        text = (
            "## Schematic-side\n"
            "- Result: PASS\n"
            "\n"
            "## Extracted-side\n"
            "- Result: BLOCKED (upstream gap)\n"
        )
        self.assertEqual(
            le.extract_pex_results(text),
            [("Schematic-side", "PASS"), ("Extracted-side", "BLOCKED (upstream gap)")],
        )

    def test_pex_result_before_any_heading_is_ignored(self):
        self.assertEqual(le.extract_pex_results("- Result: PASS\n"), [])


class TestSchematicFreshness(unittest.TestCase):
    def setUp(self):
        self._orig = le.current_schematic_sha

    def tearDown(self):
        le.current_schematic_sha = self._orig

    def test_fresh_when_record_cites_current_commit(self):
        le.current_schematic_sha = lambda: "d0b244d"
        out = le.check_schematic_freshness_from_record(
            "Schematic freshness: netlisted from commit `d0b244d`\n"
        )
        self.assertTrue(out.startswith("fresh"), out)

    def test_stale_when_schematic_has_moved(self):
        le.current_schematic_sha = lambda: "81dc232"
        out = le.check_schematic_freshness_from_record(
            "Schematic freshness: netlisted from commit `d0b244d`\n"
        )
        self.assertTrue(out.startswith("STALE"), out)
        self.assertIn("81dc232", out)

    def test_differing_abbreviation_lengths_still_match(self):
        le.current_schematic_sha = lambda: "d0b244d"
        out = le.check_schematic_freshness_from_record(
            "Schematic freshness: netlisted from commit `d0b244dab12`\n"
        )
        self.assertTrue(out.startswith("fresh"), out)

    def test_unverified_when_record_has_no_freshness_line(self):
        le.current_schematic_sha = lambda: "d0b244d"
        self.assertTrue(
            le.check_schematic_freshness_from_record("no such line").startswith("unverified")
        )

    def test_unverified_when_git_unavailable(self):
        le.current_schematic_sha = lambda: ""
        out = le.check_schematic_freshness_from_record(
            "Schematic freshness: netlisted from commit `d0b244d`\n"
        )
        self.assertTrue(out.startswith("unverified"), out)


class TestPexLayoutFreshness(unittest.TestCase):
    CITE = "**Layout record**: `layout/ldo-core/reports/20260101-000000-lvs`\n"
    LVS = "Schematic freshness: netlisted from commit `aaa1111`\n"

    def setUp(self):
        self._orig = (le.read_pointer, le.read_layout_record_text, le.current_schematic_sha)
        self._geo = le.check_lvs_geometry_freshness
        self.addCleanup(lambda: setattr(le, "check_lvs_geometry_freshness", self._geo))
        le.check_lvs_geometry_freshness = lambda _d: "fresh (stub)"
        le.read_pointer = lambda _p: "20260101-000000-lvs"
        le.read_layout_record_text = lambda _i: self.LVS
        le.current_schematic_sha = lambda: "aaa1111"

    def tearDown(self):
        (le.read_pointer, le.read_layout_record_text, le.current_schematic_sha) = self._orig

    def test_fresh_when_pointer_matches_and_schematic_current(self):
        out = le.check_pex_layout_freshness(self.CITE)
        self.assertTrue(out.startswith("fresh"), out)

    def test_stale_when_pointer_matches_but_schematic_changed(self):
        le.current_schematic_sha = lambda: "bbb2222"
        out = le.check_pex_layout_freshness(self.CITE)
        self.assertTrue(out.startswith("STALE"), out)

    def test_stale_when_latest_pointer_has_moved(self):
        le.read_pointer = lambda _p: "20260202-000000-lvs"
        out = le.check_pex_layout_freshness(self.CITE)
        self.assertTrue(out.startswith("STALE"), out)

    def test_not_fresh_when_lvs_record_missing(self):
        le.read_layout_record_text = lambda _i: None
        out = le.check_pex_layout_freshness(self.CITE)
        self.assertTrue(out.startswith("unverified"), out)

    def test_not_fresh_when_lvs_record_has_no_provenance(self):
        le.read_layout_record_text = lambda _i: "no provenance here"
        out = le.check_pex_layout_freshness(self.CITE)
        self.assertTrue(out.startswith("unverified"), out)

    def test_not_fresh_when_git_history_unavailable(self):
        le.current_schematic_sha = lambda: ""
        out = le.check_pex_layout_freshness(self.CITE)
        self.assertTrue(out.startswith("unverified"), out)

    def test_unverified_when_pointer_missing(self):
        le.read_pointer = lambda _p: None
        out = le.check_pex_layout_freshness(self.CITE)
        self.assertTrue(out.startswith("unverified"), out)

    def test_unverified_when_record_has_no_layout_record_line(self):
        self.assertTrue(le.check_pex_layout_freshness("nothing").startswith("unverified"))

    def test_check_stays_active_under_ignore_sim_freshness(self):
        # The layout section is not normalised away by --ignore-sim-freshness.
        le.current_schematic_sha = lambda: "bbb2222"
        self.assertTrue(le.check_pex_layout_freshness(self.CITE).startswith("STALE"))
        text = "head\n" + bcr.LAYOUT_SECTION_HEADING + "\n| PEX | STALE |\n"
        self.assertIn("| PEX | STALE |", bcr.normalize_sim_freshness(text))


class TestLvsGeometryFreshness(unittest.TestCase):
    """Issue #287: LVS/PEX freshness is also content-based on the routed GDS."""

    SCH = "Schematic freshness: netlisted from commit `aaa1111`\n"
    GDS = b"gds-bytes-A"

    def setUp(self):
        import hashlib

        self.sha = hashlib.sha256(self.GDS).hexdigest()
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        self.reports = root / "layout" / "ldo-core" / "reports"
        self.reports.mkdir(parents=True)
        self._orig = (le.LAYOUT_DIR, le.current_schematic_sha)
        self.addCleanup(lambda: (setattr(le, "LAYOUT_DIR", self._orig[0]),
                                 setattr(le, "current_schematic_sha", self._orig[1])))
        le.LAYOUT_DIR = root / "layout"
        le.current_schematic_sha = lambda: "aaa1111"
        self.lvs = self._record("20260101-000000-lvs", self.GDS, self.sha, lvs=True)
        self._record("20260101-000001-drc", self.GDS)
        (self.reports / "LATEST-LVS").write_text("20260101-000000-lvs\n")
        (self.reports / "LATEST").write_text("20260101-000001-drc\n")
        self.cite = "**Layout record**: `layout/ldo-core/reports/20260101-000000-lvs`\n"

    def _record(self, rid, gds, sha=None, lvs=False):
        import json as _j

        d = self.reports / rid
        d.mkdir()
        (d / "ldo_core.gds").write_bytes(gds)
        if lvs:
            env = {"layout_sha256": sha} if sha is not None else {}
            (d / "lvs.json").write_text(_j.dumps({"environment": env}))
            (d / "record.md").write_text(self.SCH)
        return d

    def test_fresh_when_gds_identical(self):
        self.assertTrue(le.check_lvs_geometry_freshness(self.lvs).startswith("fresh"))
        self.assertTrue(le.check_pex_layout_freshness(self.cite).startswith("fresh"))

    def test_changed_current_gds_makes_lvs_and_pex_stale(self):
        (self.reports / "20260101-000001-drc" / "ldo_core.gds").write_bytes(b"rerouted")
        self.assertTrue(le.check_lvs_geometry_freshness(self.lvs).startswith("STALE"))
        self.assertTrue(le.check_pex_layout_freshness(self.cite).startswith("STALE"))

    def test_new_layout_record_with_identical_bytes_stays_fresh(self):
        self._record("20260202-000000-new", self.GDS)
        (self.reports / "LATEST").write_text("20260202-000000-new\n")
        self.assertTrue(le.check_lvs_geometry_freshness(self.lvs).startswith("fresh"))
        self.assertTrue(le.check_pex_layout_freshness(self.cite).startswith("fresh"))

    def test_tampered_cited_gds_detected(self):
        (self.lvs / "ldo_core.gds").write_bytes(b"tampered")
        self.assertTrue(le.check_lvs_geometry_freshness(self.lvs).startswith("STALE"))
        self.assertTrue(le.check_pex_layout_freshness(self.cite).startswith("STALE"))

    def test_missing_cited_gds_is_stale(self):
        (self.lvs / "ldo_core.gds").unlink()
        self.assertTrue(le.check_lvs_geometry_freshness(self.lvs).startswith("STALE"))

    def test_missing_hash_unverified(self):
        d = self._record("20260303-000000-nohash", self.GDS, None, lvs=True)
        out = le.check_lvs_geometry_freshness(d)
        self.assertTrue(out.startswith("unverified"), out)

    def test_missing_lvs_json_unverified(self):
        (self.lvs / "lvs.json").unlink()
        self.assertTrue(le.check_lvs_geometry_freshness(self.lvs).startswith("unverified"))
        self.assertFalse(le.check_pex_layout_freshness(self.cite).startswith("fresh"))

    def test_corrupt_lvs_json_unverified(self):
        (self.lvs / "lvs.json").write_text("{not json")
        self.assertTrue(le.check_lvs_geometry_freshness(self.lvs).startswith("unverified"))

    def test_missing_latest_pointer_unverified(self):
        (self.reports / "LATEST").unlink()
        out = le.check_lvs_geometry_freshness(self.lvs)
        self.assertTrue(out.startswith("unverified"), out)
        self.assertFalse(le.check_pex_layout_freshness(self.cite).startswith("fresh"))


    def test_missing_current_gds_unverified(self):
        (self.reports / "20260101-000001-drc" / "ldo_core.gds").unlink()
        self.assertTrue(le.check_lvs_geometry_freshness(self.lvs).startswith("unverified"))

    def test_stale_schematic_still_wins_over_fresh_geometry(self):
        le.current_schematic_sha = lambda: "bbb2222"
        self.assertTrue(le.check_pex_layout_freshness(self.cite).startswith("STALE"))

    def test_geometry_verdict_survives_ignore_sim_freshness(self):
        (self.reports / "20260101-000001-drc" / "ldo_core.gds").write_bytes(b"rerouted")
        out = le.check_lvs_geometry_freshness(self.lvs)
        text = "head\n" + bcr.LAYOUT_SECTION_HEADING + "\n| LVS | STALE |\n"
        self.assertTrue(out.startswith("STALE"))
        self.assertIn("| LVS | STALE |", bcr.normalize_sim_freshness(text))


class TestLvsGeometryFreshnessNetlistShape(unittest.TestCase):
    """Issue #461: a compare that reads a pre-extracted netlist hashes the
    netlist, not the GDS; freshness then rests on the GDS copy stored beside
    the netlist and the layout record it names."""

    GDS = b"gds-bytes-A"
    NETLIST = b".subckt x\n"

    def setUp(self):
        import hashlib

        self.net_sha = hashlib.sha256(self.NETLIST).hexdigest()
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        self.reports = root / "layout" / "ldo-core" / "reports"
        self.reports.mkdir(parents=True)
        self._orig = (le.LAYOUT_DIR, le.current_schematic_sha)
        self.addCleanup(lambda: (setattr(le, "LAYOUT_DIR", self._orig[0]),
                                 setattr(le, "current_schematic_sha", self._orig[1])))
        le.LAYOUT_DIR = root / "layout"
        le.current_schematic_sha = lambda: "aaa1111"
        self.lvs = self.reports / "20260101-000000-lvs"
        self.lvs.mkdir()
        (self.lvs / "ldo_core.gds").write_bytes(self.GDS)
        (self.lvs / "ldo_core.extract.spice").write_bytes(self.NETLIST)
        (self.lvs / "layout-record-id.txt").write_text("20260101-000001-drc\n")
        self.gds_sha = __import__("hashlib").sha256(self.GDS).hexdigest()
        self.write_extract(self.gds_sha, self.net_sha)
        (self.lvs / "lvs.json").write_text(json.dumps({
            "layout": "ldo_core.extract.spice",
            "environment": {"layout_sha256": self.net_sha},
            "provenance": {"input": {"content_hash": self.net_sha, "role": "netlist"}},
        }))
        layout = self.reports / "20260101-000001-drc"
        layout.mkdir()
        (layout / "ldo_core.gds").write_bytes(self.GDS)
        (self.reports / "LATEST").write_text("20260101-000001-drc\n")

    def write_extract(self, gds_sha, net_sha):
        (self.lvs / "extract.json").write_text(json.dumps({
            "netlist_sha256": net_sha,
            "provenance": {"input": {"content_hash": "sha256:" + gds_sha, "role": "layout"}},
        }))

    def test_stale_extraction_is_not_fresh_when_both_gds_copies_are_swapped(self):
        # Both GDS copies and the layout-record-id now agree with each other
        # (a placed-only stream), but the extraction envelope still says the
        # netlist came from the original bytes.
        other = b"placed-only-stream"
        (self.lvs / "ldo_core.gds").write_bytes(other)
        (self.reports / "20260101-000001-drc" / "ldo_core.gds").write_bytes(other)
        out = le.check_lvs_geometry_freshness(self.lvs)
        self.assertTrue(out.startswith("STALE"), out)

    def test_missing_extraction_envelope_is_unverified(self):
        (self.lvs / "extract.json").unlink()
        out = le.check_lvs_geometry_freshness(self.lvs)
        self.assertTrue(out.startswith("unverified"), out)

    def test_envelope_without_digests_is_unverified(self):
        (self.lvs / "extract.json").write_text(json.dumps({"provenance": {}}))
        self.assertTrue(le.check_lvs_geometry_freshness(self.lvs).startswith("unverified"))

    def test_envelope_for_another_netlist_is_stale(self):
        self.write_extract(self.gds_sha, "f" * 64)
        self.assertTrue(le.check_lvs_geometry_freshness(self.lvs).startswith("STALE"))

    def test_envelope_naming_other_gds_than_the_stored_copy_is_stale(self):
        self.write_extract("e" * 64, self.net_sha)
        self.assertTrue(le.check_lvs_geometry_freshness(self.lvs).startswith("STALE"))

    def test_fresh_when_the_gds_copy_matches_the_current_layout(self):
        out = le.check_lvs_geometry_freshness(self.lvs)
        self.assertTrue(out.startswith("fresh"), out)
        self.assertIn("extracted netlist has the LVS-recorded sha256", out)

    def test_tampered_netlist_is_stale(self):
        (self.lvs / "ldo_core.extract.spice").write_bytes(b".subckt y\n")
        self.assertTrue(le.check_lvs_geometry_freshness(self.lvs).startswith("STALE"))

    def test_missing_netlist_is_stale(self):
        (self.lvs / "ldo_core.extract.spice").unlink()
        self.assertTrue(le.check_lvs_geometry_freshness(self.lvs).startswith("STALE"))

    def test_rerouted_current_gds_is_stale(self):
        (self.reports / "20260101-000001-drc" / "ldo_core.gds").write_bytes(b"rerouted")
        self.assertTrue(le.check_lvs_geometry_freshness(self.lvs).startswith("STALE"))

    def test_gds_copy_named_for_another_layout_record_is_stale(self):
        (self.lvs / "layout-record-id.txt").write_text("20250101-000000-old\n")
        self.assertTrue(le.check_lvs_geometry_freshness(self.lvs).startswith("STALE"))

    def test_identical_gds_in_a_new_layout_record_stays_stale_until_re_run(self):
        newer = self.reports / "20260202-000000-new"
        newer.mkdir()
        (newer / "ldo_core.gds").write_bytes(self.GDS)
        (self.reports / "LATEST").write_text("20260202-000000-new\n")
        self.assertTrue(le.check_lvs_geometry_freshness(self.lvs).startswith("STALE"))


class TestAreaRow(unittest.TestCase):
    """Issue #236: the Area row reads a layout area record's verdict and
    detects a changed routed GDS as stale, without recomputing anything."""

    SPEC_ROWS = [{"parameter": "Area", "draft_target": "< 0.1 mm² total core area",
                  "draft_stretch": "—", "src": "G+S", "note": ""}]

    def setUp(self):
        import hashlib

        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.reports = self.root / "layout" / "ldo-core" / "reports"
        (self.reports / "L1").mkdir(parents=True)
        (self.reports / "A1").mkdir()
        self.gds = self.reports / "L1" / "ldo_core.gds"
        self.gds.write_bytes(b"routed-v1")
        (self.reports / "LATEST").write_text("L1\n")
        (self.reports / "LATEST-AREA").write_text("A1\n")
        self.rec = {
            "record_id": "A1", "cell": "ldo_core", "verdict": "FAIL", "area_mm2": "0.4",
            "limit_mm2": "0.1", "width_um": "1", "height_um": "1", "convention": "conv.",
            "gds": {"path": "layout/ldo-core/reports/L1/ldo_core.gds",
                    "sha256": hashlib.sha256(b"routed-v1").hexdigest()},
        }
        self._write_rec()
        (self.reports / "A1" / "record.md").write_text("# rec\n")
        self._saved = (le.REPO_ROOT, le.LAYOUT_DIR)
        le.REPO_ROOT, le.LAYOUT_DIR = self.root, self.root / "layout"

    def tearDown(self):
        le.REPO_ROOT, le.LAYOUT_DIR = self._saved
        self._tmp.cleanup()

    def _write_rec(self):
        (self.reports / "A1" / "area.json").write_text(json.dumps(self.rec))

    def _row(self):
        table, detail = bcr.build_spec_row_table(self.SPEC_ROWS, True)
        return table[-1], detail[-1]

    def test_verdict_is_read_from_the_record_not_derived(self):
        self.rec["verdict"] = "PASS"  # contradicts area_mm2 on purpose
        self._write_rec()
        row, detail = self._row()
        self.assertIn("**PASS**", row)
        self.assertIn("**PASS**", detail)

    def test_fresh_when_current_routed_gds_matches(self):
        row, detail = self._row()
        self.assertIn("**FAIL**", row)
        self.assertTrue(row.endswith("| fresh (GDS sha256) |"), row)
        self.assertIn("GDS freshness: fresh", detail)

    def test_changed_routed_gds_is_stale(self):
        # A re-route: LATEST now names a new record whose GDS bytes differ.
        (self.reports / "L2").mkdir()
        (self.reports / "L2" / "ldo_core.gds").write_bytes(b"routed-v2")
        (self.reports / "LATEST").write_text("L2\n")
        row, detail = self._row()
        self.assertTrue(row.endswith("| STALE (GDS sha256) |"), row)
        self.assertIn("GDS freshness: STALE", detail)

    def test_edited_cited_gds_is_stale(self):
        self.gds.write_bytes(b"routed-v1-edited")
        row, _ = self._row()
        self.assertIn("STALE", row)

    def test_missing_pointer_is_an_error_row_not_na(self):
        (self.reports / "LATEST-AREA").unlink()
        row, _ = self._row()
        self.assertIn("**ERROR**", row)

    def test_area_freshness_survives_ignore_sim_freshness(self):
        """The headless GDS-hash freshness must still be compared under
        --ignore-sim-freshness: a stale Area row may not normalise away."""
        row, detail = self._row()
        text = bcr.LAYOUT_SECTION_HEADING + "\n"
        fresh = "\n".join([row, detail, text])
        (self.reports / "L2").mkdir()
        (self.reports / "L2" / "ldo_core.gds").write_bytes(b"routed-v2")
        (self.reports / "LATEST").write_text("L2\n")
        row2, detail2 = self._row()
        stale = "\n".join([row2, detail2, text])
        self.assertNotEqual(bcr.normalize_sim_freshness(fresh), bcr.normalize_sim_freshness(stale))

    def test_pre_318_record_without_coverage_gets_no_clause(self):
        _, detail = self._row()
        self.assertNotIn("Coverage (from the record)", detail)

    def test_coverage_disclosure_is_quoted_next_to_the_verdict(self):
        """Issue #318: a footprint measured without the capacitors, beside an
        official-DRC FAIL and a stale LVS, must say so in the Area detail."""
        self.rec["coverage"] = {
            "statement": "The measured footprint omits 4 schematic element(s) (C_X).",
            "official_drc": {"state": "violations", "detail": "9 markers in 2 rule families"},
            "lvs": {"record": "V0", "freshness": "STALE", "detail": "checked a different GDS"},
            "capacitor_demonstrator": {"record": "layout/cap-rail-demo/reports/D1/record.md"},
        }
        self._write_rec()
        _, detail = self._row()
        self.assertIn("omits 4 schematic element(s)", detail)
        self.assertIn("Official-deck DRC on the same layout record: violations", detail)
        self.assertIn("LVS at mint time: STALE", detail)
        self.assertIn("does not certify the core", detail)

    def test_committed_area_record_discloses_coverage(self):
        le.REPO_ROOT, le.LAYOUT_DIR = self._saved
        text = (MEASUREMENTS_DIR / "characterization.md").read_text()
        area = [ln for ln in text.splitlines() if ln.startswith("- **Area**")]
        self.assertEqual(len(area), 1)
        self.assertIn("C_COMP", area[0])
        # The official-deck verdict is read from the committed record, so accept
        # either rendering; the synthetic-record test above pins "violations".
        self.assertRegex(
            area[0],
            r"Official-deck DRC on the same layout record: (violations|clean)",
        )
        # The LVS freshness verdict is read from the committed record (STALE or
        # fresh depending on whether LATEST-LVS checked the measured GDS); the
        # synthetic-record test above pins the STALE rendering.
        self.assertIn("LVS at mint time: ", area[0])

    def test_area_is_no_longer_na_in_the_committed_report(self):
        le.REPO_ROOT, le.LAYOUT_DIR = self._saved
        text = (MEASUREMENTS_DIR / "characterization.md").read_text()
        area = [ln for ln in text.splitlines() if ln.startswith("| Area |")]
        self.assertEqual(len(area), 1)
        self.assertNotIn("N/A", area[0])
        self.assertIn("layout/ldo-core/reports/", area[0])


class TestDrcRowDetail(unittest.TestCase):
    """Issue #260 / PR #268 review: the DRC row's verdict covers both the
    curated deck and the official `sky130A_mr.drc` deck, so its parenthetical
    must name each deck -- a FAIL beside only `status=clean, violation_count=0`
    contradicts itself."""

    LYRDB = """<?xml version="1.0" encoding="utf-8"?>
<report-database>
 <top-cell>ldo_core</top-cell>
 <categories>
  <category><name>m2.5</name><description>d</description><categories/></category>
  <category><name>via.1a_b</name><description>d</description><categories/></category>
 </categories>
 <items>
{items} </items>
</report-database>
"""
    ITEM = (
        "  <item><category>'{rule}'</category><cell>ldo_core</cell>"
        "<values><value>polygon: (0,0;0,0.16;0.16,0.16;0.16,0)</value></values></item>\n"
    )
    RUN_OK = {"deck_present": True, "klayout_found": True, "exit_code": 0}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.d = Path(self._tmp.name)
        (self.d / "drc.json").write_text(json.dumps({"status": "clean", "violation_count": 0}))

    def tearDown(self):
        self._tmp.cleanup()

    def _official(self, rules, run=None):
        (self.d / "mr-drc.run.json").write_text(json.dumps(run or self.RUN_OK))
        items = "".join(self.ITEM.format(rule=r) for r in rules)
        (self.d / "mr-drc.lyrdb").write_text(self.LYRDB.format(items=items))

    def test_official_violations_surface_beside_curated_clean(self):
        self._official(["m2.5", "m2.5", "via.1a_b"])
        detail = le.drc_row_detail(self.d)
        self.assertIn("curated deck: status=clean, violation_count=0", detail)
        self.assertIn(
            "official deck `sky130A_mr.drc`: violations, violation_count=3 in 2 rule families", detail
        )

    def test_official_clean_is_labelled_clean(self):
        self._official([])
        detail = le.drc_row_detail(self.d)
        self.assertIn("official deck `sky130A_mr.drc`: clean", detail)

    def test_official_error_is_not_clean(self):
        self._official([], run={"deck_present": True, "klayout_found": True, "exit_code": 1})
        detail = le.drc_row_detail(self.d)
        self.assertIn("official deck `sky130A_mr.drc`: ERROR", detail)
        self.assertNotIn("official deck `sky130A_mr.drc`: clean", detail)

    def test_truncated_official_report_is_an_error(self):
        self._official([])
        p = self.d / "mr-drc.lyrdb"
        p.write_text(p.read_text()[:40])
        self.assertIn("official deck `sky130A_mr.drc`: ERROR", le.drc_row_detail(self.d))

    def test_pre_dual_deck_record_says_official_not_run(self):
        detail = le.drc_row_detail(self.d)
        self.assertIn("curated deck: status=clean", detail)
        self.assertIn("official deck: not run in this record", detail)

    def test_committed_report_drc_row_names_both_decks(self):
        text = (MEASUREMENTS_DIR / "characterization.md").read_text()
        rows = [ln for ln in text.splitlines() if ln.startswith("| DRC (issue #16) |")]
        self.assertEqual(len(rows), 1)
        self.assertIn("curated deck:", rows[0])
        self.assertIn("official deck", rows[0])


class TestDrcInputFreshness(unittest.TestCase):
    """Issue #304: the DRC row's Freshness covers the GDS bytes the checkers
    read, not only the schematic commit. Every case renders the REAL DRC row
    through `build_layout_section` against a PDK-free fixture tree, so what is
    asserted is what the committed report would say."""

    RID = "20260101-000000-drc"
    SCH = "aaa1111"
    GDS = b"routed-gds-bytes"
    RECORD_MD = "## Overall verdict: FAIL\n\nSchematic freshness: netlisted from commit `aaa1111`\n"
    LYRDB = TestDrcRowDetail.LYRDB
    ITEM = TestDrcRowDetail.ITEM

    def setUp(self):
        import hashlib
        import shutil

        self.sha = hashlib.sha256(self.GDS).hexdigest()
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        saved = (le.LAYOUT_DIR, bcr.SIM_DIR, le.current_schematic_sha, le._sha256_of)
        self.addCleanup(lambda: (
            setattr(le, "LAYOUT_DIR", saved[0]), setattr(bcr, "SIM_DIR", saved[1]),
            setattr(le, "current_schematic_sha", saved[2]), setattr(le, "_sha256_of", saved[3]),
        ))
        le.LAYOUT_DIR = root / "layout"
        bcr.SIM_DIR = root / "sim"  # no PEX record: that row renders its own ERROR line
        le.current_schematic_sha = lambda: self.SCH
        reports = le.LAYOUT_DIR / "ldo-core" / "reports"
        self.d = reports / self.RID
        self.d.mkdir(parents=True)
        (reports / "LATEST").write_text(self.RID + "\n")
        (self.d / "record.md").write_text(self.RECORD_MD)
        (self.d / "ldo_core.gds").write_bytes(self.GDS)
        self.write_drc()
        self.write_run()

    # -- fixture writers ---------------------------------------------------

    def write_drc(self, content_hash="__default__", file="/elsewhere/out/ldo_core.gds", **extra):
        drc = {"status": "clean", "violation_count": 0}
        if file is not None:
            drc["file"] = file
        if content_hash is not None:
            if content_hash == "__default__":
                content_hash = "sha256:" + self.sha
            drc["provenance"] = {"input": {"content_hash": content_hash, "role": "layout"}}
        drc.update(extra)
        (self.d / "drc.json").write_text(json.dumps(drc))

    def write_run(self, input_sha256="__default__", rules=("m2.5", "m2.5", "via.1a_b")):
        run = dict(TestDrcRowDetail.RUN_OK)
        if input_sha256 is not None:
            run["input_sha256"] = self.sha if input_sha256 == "__default__" else input_sha256
        (self.d / "mr-drc.run.json").write_text(json.dumps(run))
        items = "".join(self.ITEM.format(rule=r) for r in rules)
        (self.d / "mr-drc.lyrdb").write_text(self.LYRDB.format(items=items))

    # -- readers -----------------------------------------------------------

    def row(self) -> str:
        rows = [ln for ln in bcr.build_layout_section() if ln.startswith("| DRC (issue #16) |")]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def freshness(self) -> str:
        return self.row().rstrip(" |").rsplit("|", 1)[-1].strip()

    def verdict_cells(self) -> str:
        return self.row().rsplit("|", 2)[0]

    def note(self) -> str:
        notes = [ln for ln in bcr.build_layout_section() if ln.startswith("DRC freshness detail")]
        self.assertEqual(len(notes), 1)
        return notes[0]

    # -- acceptance --------------------------------------------------------

    def test_matching_bytes_and_schematic_are_fresh(self):
        self.assertEqual(self.freshness(), "fresh")
        self.assertIn("official deck's recorded input_sha256", self.note())

    def test_appended_gds_bytes_are_stale_with_schematic_unchanged(self):
        before = self.verdict_cells()
        with (self.d / "ldo_core.gds").open("ab") as f:
            f.write(b"\x00\x04\x04\x00")
        self.assertEqual(self.freshness(), "STALE")
        self.assertIn("curated deck's recorded input content_hash", self.note())
        # The verdict and both decks' results are the record's own, unchanged.
        self.assertEqual(self.verdict_cells(), before)

    def test_both_verdicts_stay_visible_whatever_the_freshness(self):
        for mutate in (lambda: None, lambda: (self.d / "ldo_core.gds").write_bytes(b"x"),
                       lambda: self.write_drc(content_hash=None)):
            mutate()
            row = self.row()
            self.assertIn("**FAIL**", row)
            self.assertIn("curated deck: status=clean, violation_count=0", row)
            self.assertIn(
                "official deck `sky130A_mr.drc`: violations, violation_count=3 in 2 rule families", row
            )

    def test_moved_schematic_is_stale_even_with_matching_bytes(self):
        le.current_schematic_sha = lambda: "bbb2222"
        self.assertEqual(self.freshness(), "STALE")

    def test_missing_gds_is_stale(self):
        (self.d / "ldo_core.gds").unlink()
        self.assertEqual(self.freshness(), "STALE")

    def test_unreadable_gds_is_not_fresh(self):
        def boom(_p):
            raise OSError("permission denied")

        le._sha256_of = boom
        self.assertEqual(self.freshness(), "unverified")
        self.assertIn("unreadable", self.note())

    def test_cited_file_is_resolved_inside_the_record_not_at_its_absolute_path(self):
        # The recorded absolute path is the flow's run-time out dir; a file
        # that happens to exist there must not stand in for the record's GDS.
        self.write_drc(file=str(Path(self._outside_gds(b"other-bytes"))))
        self.assertEqual(self.freshness(), "fresh")
        (self.d / "ldo_core.gds").write_bytes(b"other-bytes")
        self.assertEqual(self.freshness(), "STALE")

    def _outside_gds(self, data: bytes) -> str:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = Path(tmp.name) / "ldo_core.gds"
        p.write_bytes(data)
        return str(p)

    # -- missing / malformed provenance ------------------------------------

    def test_missing_curated_input_hash_is_unverified(self):
        self.write_drc(content_hash=None)
        self.assertEqual(self.freshness(), "unverified")
        self.assertIn("provenance.input.content_hash", self.note())

    def test_missing_input_file_is_unverified_not_inferred_from_the_directory(self):
        self.write_drc(file=None)
        self.assertEqual(self.freshness(), "unverified")
        self.assertIn("no input file", self.note())

    def test_malformed_curated_hashes_are_unverified(self):
        for bad in ("md5:" + self.sha[:32], "sha256:" + self.sha[:40], "sha256:", 1234, None, ""):
            with self.subTest(bad=bad):
                drc = {"status": "clean", "violation_count": 0, "file": "ldo_core.gds",
                       "provenance": {"input": {"content_hash": bad, "role": "layout"}}}
                (self.d / "drc.json").write_text(json.dumps(drc))
                self.assertEqual(self.freshness(), "unverified")

    def test_non_layout_input_role_is_unverified(self):
        drc = json.loads((self.d / "drc.json").read_text())
        drc["provenance"]["input"]["role"] = "netlist"
        (self.d / "drc.json").write_text(json.dumps(drc))
        self.assertEqual(self.freshness(), "unverified")

    def test_corrupt_or_missing_drc_json_is_unverified(self):
        (self.d / "drc.json").write_text("{not json")
        self.assertEqual(self.freshness(), "unverified")
        (self.d / "drc.json").write_text("[]")
        self.assertEqual(self.freshness(), "unverified")
        (self.d / "drc.json").unlink()
        self.assertEqual(self.freshness(), "unverified")

    def test_missing_record_md_is_unverified(self):
        (self.d / "record.md").unlink()
        self.assertEqual(self.freshness(), "unverified")

    def test_official_input_hash_mismatch_is_stale(self):
        self.write_run(input_sha256="0" * 64)
        self.assertEqual(self.freshness(), "STALE")
        self.assertIn("official deck's recorded input_sha256", self.note())

    def test_malformed_official_input_hash_is_unverified(self):
        for bad in ("deadbeef", None, 7):
            with self.subTest(bad=bad):
                run = dict(TestDrcRowDetail.RUN_OK, input_sha256=bad)
                (self.d / "mr-drc.run.json").write_text(json.dumps(run))
                self.assertEqual(self.freshness(), "unverified")

    def test_unreadable_official_run_record_is_unverified_and_its_verdict_an_error(self):
        (self.d / "mr-drc.run.json").write_text("{not json")
        self.assertEqual(self.freshness(), "unverified")
        self.assertIn("official deck `sky130A_mr.drc`: ERROR", self.row())

    # -- legacy records ----------------------------------------------------

    def test_legacy_dual_deck_record_without_official_input_hash_is_unverified(self):
        # The shape of every dual-deck record minted before #304.
        self.write_run(input_sha256=None)
        self.assertEqual(self.freshness(), "unverified")
        self.assertIn("records no input_sha256", self.note())
        self.assertIn("**FAIL**", self.row())

    def test_legacy_pre_dual_deck_record_is_judged_on_the_curated_deck(self):
        for name in ("mr-drc.run.json", "mr-drc.lyrdb"):
            (self.d / name).unlink()
        self.assertEqual(self.freshness(), "fresh")
        self.assertIn("official deck: not run in this record", self.row())
        (self.d / "ldo_core.gds").write_bytes(b"rerouted")
        self.assertEqual(self.freshness(), "STALE")

    def test_legacy_curated_envelope_without_provenance_is_unverified(self):
        for name in ("mr-drc.run.json", "mr-drc.lyrdb"):
            (self.d / name).unlink()
        (self.d / "drc.json").write_text(json.dumps(
            {"file": "ldo_core.gds", "status": "clean", "violation_count": 0, "provenance": None}
        ))
        self.assertEqual(self.freshness(), "unverified")

    def test_check_never_modifies_the_record(self):
        before = {p.name: p.read_bytes() for p in self.d.iterdir()}
        (self.d / "ldo_core.gds").write_bytes(b"changed")
        before["ldo_core.gds"] = b"changed"
        self.row()
        self.assertEqual({p.name: p.read_bytes() for p in self.d.iterdir()}, before)

    # -- hash spelling -----------------------------------------------------

    def test_hash_prefix_spellings_are_normalized(self):
        for curated, official in (
            ("sha256:" + self.sha, self.sha),
            (self.sha, "sha256:" + self.sha),
            ("SHA256:" + self.sha.upper(), self.sha.upper()),
            (" sha256:" + self.sha + "\n", self.sha),
        ):
            with self.subTest(curated=curated, official=official):
                self.write_drc(content_hash=curated)
                self.write_run(input_sha256=official)
                self.assertEqual(self.freshness(), "fresh")

    def test_normalize_sha256(self):
        self.assertEqual(le.normalize_sha256("sha256:" + self.sha), self.sha)
        self.assertEqual(le.normalize_sha256(self.sha.upper()), self.sha)
        for bad in (None, 1, "", "sha256:", "md5:" + self.sha, "sha1:" + self.sha, self.sha + "0"):
            self.assertIsNone(le.normalize_sha256(bad), bad)

    # -- headless check ----------------------------------------------------

    def test_drc_staleness_survives_ignore_sim_freshness(self):
        (self.d / "ldo_core.gds").write_bytes(b"rerouted")
        row = self.row()
        self.assertTrue(row.endswith("| STALE |"), row)
        text = "head\n| Out | x | PASS | r | fresh | fresh |\n" + bcr.LAYOUT_SECTION_HEADING + "\n" + row + "\n"
        self.assertIn(row, bcr.normalize_sim_freshness(text))
        fresh_text = text.replace("| STALE |", "| fresh |")
        self.assertNotEqual(bcr.normalize_sim_freshness(text), bcr.normalize_sim_freshness(fresh_text))


class TestCommittedDrcRow(unittest.TestCase):
    """The committed rollup's DRC row is the live renderer's output for the
    real tree (headless -- no PDK needed for the layout section)."""

    def test_committed_drc_row_matches_the_live_renderer(self):
        text = (MEASUREMENTS_DIR / "characterization.md").read_text()
        live = bcr.build_layout_section()
        for prefix in ("| DRC (issue #16) |", "DRC freshness detail"):
            committed = [ln for ln in text.splitlines() if ln.startswith(prefix)]
            rendered = [ln for ln in live if ln.startswith(prefix)]
            self.assertEqual(len(rendered), 1, prefix)
            self.assertEqual(committed, rendered, prefix)


if __name__ == "__main__":
    unittest.main()
