#!/usr/bin/env python3
"""Aggregated, per-spec-row characterization report generator (issue #21).

Rolls up the append-only evidence this repo already has -- the PVT-corner and
Monte Carlo records under `sim/*/records/`, the DRC/LVS records under
`layout/ldo-core/reports/`, and the post-layout PEX record under
`sim/pex-post-layout/records/` -- into one committed Markdown report,
`measurements/characterization.md`, keyed to each row of
`spec/target-spec.md`.

Design rules (see the issue and `sim/README.md`'s own conventions):

- **Extraction, not derivation.** Every PASS/FAIL/MATCH/clean verdict printed
  here is read verbatim from a record's own stated result (a JSON
  `overall_pass` field, a `## Overall verdict: ...` line, or a `status`
  field) -- this script never recomputes a verdict from raw measurements.
- **Freshness, not staleness-blindness.** For each `sim/` PVT/MC experiment
  cited, the script re-netlists the current testbench schematic via xschem
  and checks it against the committed netlist snapshot verbatim -- read from
  the working tree when the tree has one, else fetched from the artifact
  store against the record's manifest digest (issue #984). For the
  DRC/LVS/PEX layout records, it checks the schematic/layout commit each
  record itself cites against the current git history / `LATEST*` pointers,
  and the stored GDS against the input content hash each checker recorded
  (`check_drc_input_freshness`, `check_lvs_geometry_freshness`). A record that no longer matches is flagged `STALE`, not silently reported
  as current.
- **Conformance guardrail.** `spec/target-spec.md` is ratified (issue #1,
  DR-006) -- every verdict below is a conformance check against that ratified
  target, never a claim that ratification itself implies the implementation
  meets it (see #19's own record for the same convention, and DR-006 for why
  several rows are ratified while still failing this report's own checks).
- **N/A, not a fabricated PASS/FAIL.** A spec row with no independent
  testbench (e.g. Input, Load -- exercised as stimulus conditions inside
  other rows' testbenches, not measured by one of their own) is reported
  N/A with a stated reason, never forced into a PASS/FAIL slot it has no
  evidence for.
- **A subset verdict is labelled as one.** A record that ran fewer corners
  than its `experiment.json` declares is marked `(PVT subset)` and its own
  stated `--subset-reason` is quoted, so a 3-of-45-corner `PASS` cannot be
  read at a glance as full-matrix coverage.
- **Deterministic, and never self-referential.** No wall-clock timestamps and
  no *generating-commit* identity (repo `HEAD` sha, dirty flag, run id) are
  embedded. That second half is what makes `--check` usable: the commit that
  regenerates `measurements/characterization.md` necessarily has a different
  sha than whatever `HEAD` was before it, so any line naming the generating
  commit would make `--check` fail on the very commit that ships the file,
  and on every regenerate+commit cycle thereafter, forever. Content is
  therefore a pure function of the *cited evidence* (records, spec table,
  netlists, `LATEST*` pointers) -- so re-running this script against an
  unchanged tree reproduces byte-identical output both before and after the
  commit that lands it. This file itself is *not* append-only evidence in the
  `sim/README.md` sense -- it is a generated rollup of evidence that already
  lives under version control, so git history (not a per-run record id) is
  its audit trail; regenerate and commit it whenever the evidence it cites
  changes.

Usage
-----
    python3 measurements/build_characterization_report.py            # print to stdout
    python3 measurements/build_characterization_report.py --out PATH # write PATH
    python3 measurements/build_characterization_report.py --check    # verify
        measurements/characterization.md matches a fresh run; exit 1 if stale
    python3 measurements/build_characterization_report.py \\
        --no-netlist-freshness   # skip the xschem-based sim/ freshness re-check
                                  # (reports "unverified" instead) -- for
                                  # machines without the PDK toolchain
    python3 measurements/build_characterization_report.py \\
        --check --ignore-sim-freshness   # PDK-free structural check: compare
                                  # everything EXCEPT the per-`sim/` Freshness
                                  # column, which only a machine with the PDK
                                  # toolchain can evaluate (issue #220)

    python3 measurements/build_characterization_report.py --check --offline
                                  # CI gate (issue #503): no klt, no store. Verifies the
                                  # committed report's cited records exist and match their
                                  # manifest digests; fails loud, never fetches or falls back.
                                  # The store-backed --check (above) runs on fleet/Spot hosts.

Why `--check` has two modes (issue #220)
----------------------------------------
Plain `--check` is byte-exact, and the per-`sim/` **Freshness** column it
compares is produced by a *live* xschem re-netlist -- so it can only be run
where the pinned sky130 PDK toolchain is installed. On a PDK-less machine the
generator honestly degrades every such cell to `unverified`, which means a bare
`--check` there FAILs on a perfectly healthy tree. That is why nothing gated
this generator for its first months: neither mode of the tool fit the headless
CI job, so no job ran it, and a `KeyError` that crashed *every* invocation went
unnoticed for two days (#215, fixed by #218) while CI stayed green.

`--ignore-sim-freshness` closes that gap without weakening the committed file:
it normalises **only** the per-`sim/`-row freshness verdict (the table cell and
the `Freshness: ...` clause of the matching Evidence-detail bullet) on *both*
sides before diffing. Everything else is still compared verbatim -- verdicts,
record ids, corner tallies, failing-measurement lists, `(PVT subset)` markers,
spec-row text, the prose, and the whole layout (DRC/LVS/PEX) section including
*its* Freshness column, which is derived from git history and `LATEST*`
pointers and therefore needs no toolchain at all.

The **Inputs** column (issue #237) is NOT normalised: it compares a record's
versioned input fingerprint (analyses, measurements, matrix, solver settings)
with the current `experiment.json` / `sim/spiceinit`, needs no toolchain, and
so stays verbatim-compared under `--ignore-sim-freshness` -- settings drift is
caught headlessly even where the schematic re-netlist is unavailable.

The gate is documented in `.github/workflows/ci.yml` and `package.json` rather
than inside the report it checks, deliberately: `measurements/characterization.md`
is sha256-pinned for T1 item 8 in `signoff/artifact-pins.json` (and, transitively,
in `signoff/block-manifest.json`, `signoff/evidence/characterization.generic.json`
and `signoff/records/t1-tier-report.json`), so **any** change to the text this
function emits -- prose included -- makes `signoff/check.sh` fail until all four
are re-pinned with a note saying why the artifact moved. Editing the emitted
prose is therefore a signoff-evidence change, not a docs change; keep
tooling/CI notes out of the report unless the pin move is the point.
"""

from __future__ import annotations

import argparse
import difflib
import json
import math
import os
import re
import shutil
import subprocess  # noqa: F401 -- kept importable here; tests patch bcr.subprocess.run
import sys
from pathlib import Path

MEASUREMENTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = MEASUREMENTS_DIR.parent
SIM_DIR = REPO_ROOT / "sim"
ARTIFACT_MANIFEST_DIR = REPO_ROOT / "manifests" / "artifacts"
LAYOUT_DIR = REPO_ROOT / "layout"
SPEC_FILE = REPO_ROOT / "spec" / "target-spec.md"

_SIM_BIN_DIR = str(SIM_DIR / "bin")
if _SIM_BIN_DIR not in sys.path:
    sys.path.insert(0, _SIM_BIN_DIR)
import _pdk_env  # PDK resolution + xschem netlisting helpers (issue #827)
from _corner_model import BUILD_DIR
from _record_common import (  # shared helpers (issues #51, #96, #237)
    INPUT_FINGERPRINT_VERSION,
    build_input_fingerprint,  # noqa: F401 -- re-exported; tests use the module attribute
    git,  # noqa: F401 -- kept importable here; tests patch bcr.git alongside _layout_evidence.git
    mc_input_sections,
    pvt_input_sections,
)

_LAYOUT_BIN_DIR = str(LAYOUT_DIR / "bin")
if _LAYOUT_BIN_DIR not in sys.path:
    sys.path.insert(0, _LAYOUT_BIN_DIR)
from _digest import sha256_file  # the repo's one digest contract (#589)
from _store_manifest import (  # the one store-manifest read/fetch contract (issue #671)
    StoreFetchError,
    fetch_entry_bytes,
    manifest_entries,
)

if str(MEASUREMENTS_DIR) not in sys.path:
    sys.path.insert(0, str(MEASUREMENTS_DIR))
import _layout_evidence
from _layout_evidence import (  # noqa: F401  (re-exported: build_characterization_report.<name> is a public surface)
    AREA_ROW,
    LDO_CORE_CELL,
    LAYOUT_RECORD_RE,
    OVERALL_MD_RE,
    SCHEMATIC_FILE,
    SCHEMATIC_FRESHNESS_RE,
    area_coverage_clause,
    check_area_freshness,
    check_drc_input_freshness,
    check_lvs_geometry_freshness,
    check_pex_layout_freshness,
    check_schematic_freshness_from_record,
    combine_freshness,
    current_schematic_sha,
    drc_row_detail,
    extract_overall_verdict_md,
    extract_pex_results,
    latest_area_record,
    layout_record,
    read_layout_record_text,
    read_pointer,
    rel,
)

DEFAULT_OUT = MEASUREMENTS_DIR / "characterization.md"

# Heading that ends the per-spec-row (PDK-dependent freshness) section and
# starts the layout section, whose freshness is git-derived and needs no
# toolchain. `--ignore-sim-freshness` normalises text ABOVE this line only, so
# the two places that spell it must never drift apart -- hence the constant.
LAYOUT_SECTION_HEADING = "## Layout verification (not itself a spec row)"

# --------------------------------------------------------------------------
# spec row -> evidence mapping
# --------------------------------------------------------------------------

# Parameter name (must match spec/target-spec.md's own "Parameter" column
# text verbatim) -> sim/<slug> experiment that substantiates it, or None if
# no independent testbench exists for that row yet.
EVIDENCE_MAP: dict[str, str | None] = {
    "Input": None,
    "Output": "mc-output-accuracy",
    "Load": None,
    "Dropout @ 50 mA": "dropout-vs-load",
    "Line regulation": "line-regulation",
    "Load regulation (0–50 mA)": "load-regulation",
    "Load transient": "load-transient",
    "PSRR": "psrr-dc",
    "Iq (excl. load current)": "iq",
    "Current limit": "current-limit",
    "Startup / soft-start": "startup",
    "Enable / shutdown": "enable-shutdown",
    "Thermal": "thermal",
    "Output noise": None,
    # "Area" is deliberately absent from the sim/ map: its evidence is a layout
    # record (issue #236), read by the AREA_ROW branch of build_spec_row_table.
    "Area": None,
    "Stability": "loop-gain",
}

# Reason shown for a row this script reports N/A. Rows not listed here (a
# future spec row EVIDENCE_MAP doesn't know about) get a generic reason
# instead of crashing -- see GENERIC_NA_REASON.
NA_REASONS: dict[str, str] = {
    "Input": (
        "exercised as a stimulus condition (VIN step/sweep) inside every PVT "
        "testbench below, not measured by a testbench of its own."
    ),
    "Load": (
        "exercised as a stimulus condition (I_LOAD step/sweep) inside every "
        "PVT testbench below, not measured by a testbench of its own."
    ),
    "Output noise": (
        'waived by the spec row itself ("not specified — waived unless a '
        'consumer states a requirement").'
    ),
}
GENERIC_NA_REASON = "no independent testbench under `sim/` substantiates this row yet."


# --------------------------------------------------------------------------
# spec/target-spec.md table parsing
# --------------------------------------------------------------------------


def parse_spec_rows(text: str) -> list[dict]:
    lines = text.splitlines()
    header_idx = None
    for i, ln in enumerate(lines):
        if ln.strip().startswith("| Parameter |"):
            header_idx = i
            break
    if header_idx is None:
        raise RuntimeError(f"{SPEC_FILE}: could not find the '| Parameter |' table header")
    rows = []
    i = header_idx + 2  # skip header row + '|---|---|' separator row
    while i < len(lines) and lines[i].strip().startswith("|"):
        cols = [c.strip() for c in lines[i].strip().strip("|").split("|")]
        if len(cols) >= 5 and cols[0]:
            rows.append(
                {
                    "parameter": cols[0],
                    "draft_target": cols[1],
                    "draft_stretch": cols[2],
                    "src": cols[3],
                    "note": cols[4],
                }
            )
        i += 1
    if not rows:
        raise RuntimeError(f"{SPEC_FILE}: table header found but no data rows parsed")
    return rows


# --------------------------------------------------------------------------
# sim/<slug> evidence (PVT + Monte Carlo records share one JSON schema)
# --------------------------------------------------------------------------


# Malformed-evidence diagnostics collected while a report is generated; the
# CLI exits nonzero when any are present (issue #255).
EVIDENCE_ERRORS: list[str] = []

# Per-slug record pins: the record a row cites instead of the newest campaign
# record under its slug. Newest-first (`latest_sim_record`) is the rule
# everywhere else; a pin here is an operator decision, never a generator
# preference, so each entry names its ruling.
#
#   iq -> 20270102-005859-9e952efb, the full 45-corner PVT matrix record on
#     the current schematic (issue #1067, Overall: PASS). The pin is the
#     operator ruling 2026-12-06 on issue #503 (`/fleet:decide` round
#     20261206-r27, slate H, option a): the Iq row cites a full 45-corner
#     record, not a newer subset; keep PSRR/Stability on their records. It
#     first named 20261105-052332-05df7a01 (Overall: FAIL), and #1046 kept
#     that until a full Iq run on the current schematic existed. Newest-first
#     would cite this same record today. The pin stays so that a later subset
#     run cannot take the row, which is the case the ruling was made for
#     (20261110-223334-f66373a0, an 18-corner ll/hh subset). A global "prefer
#     the newest full-matrix record" rule was rejected there: it would also
#     move the Stability row.
#
# A pin that cannot be honoured (record absent, unreadable, or a derived
# record kind) fails loud. It never falls back to newest-first, which would
# silently undo the ruling.
RECORD_OVERRIDES: dict[str, str] = {
    "iq": "20270102-005859-9e952efb",
}


def _describe_value(value: object) -> str:
    if value is None:
        return "null or missing"
    return f"{type(value).__name__} {json.dumps(value)[:40]}"


def latest_sim_record(slug: str) -> tuple[dict, Path] | None:
    """The latest *campaign* record under `sim/<slug>/records/`.

    A campaign record (minted by `mc-run.py` / `corner-run.py`) stamps no
    `evidence_kind` key at all. A *derived* record kind -- e.g. `sim/bin/
    yield-run.py`'s `klt yield` records (issue #203) -- always stamps an
    explicit non-`None` `evidence_kind` and measures nothing of its own (no
    netlist, no ngspice run), so it must never be selected here even if its
    filename sorts after every campaign record's (issue #215: the newest
    file under a slug's `records/` is not necessarily a campaign record
    once a second record kind shares that directory).

    Selecting on "no `evidence_kind` key" rather than an allow-list of one
    derived-kind string keeps the *next* new derived record kind from
    silently resurrecting this same bug.

    A slug pinned in `RECORD_OVERRIDES` cites that record instead; see there
    for why a pin is an operator decision and why it never falls back.
    """
    records_dir = SIM_DIR / slug / "records"
    pinned = RECORD_OVERRIDES.get(slug)
    if not records_dir.is_dir():
        if pinned is not None:
            raise RuntimeError(
                f"sim/{slug}/records/{pinned}: pinned by RECORD_OVERRIDES but sim/{slug}/records/ "
                "does not exist"
            )
        return None
    # Candidates are every committed `.json` twin plus every `.md` record whose
    # twin lives only in the artifact store (issue #503; the twin stopped being
    # committed in #436). Ordering is by record id across both kinds. A `.md`
    # record's manifest is read only when the walk reaches it.
    twins = {f.stem: f for f in records_dir.glob("*.json")}
    record_ids = set(twins) | {f.stem for f in records_dir.glob("*.md")}
    for record_id in [pinned] if pinned is not None else sorted(record_ids, reverse=True):
        json_path = twins.get(record_id)
        if json_path is None:
            ref = _store_manifest_entry(slug, record_id) if record_id in record_ids else None
            if ref is None:
                if pinned is not None:
                    raise RuntimeError(
                        f"sim/{slug}/records/{pinned}: pinned by RECORD_OVERRIDES but no record "
                        "exists there (neither a committed JSON twin nor a .md with an artifact "
                        "manifest entry)"
                    )
                continue
            # Fail loud (no fallback to an older committed record): an
            # unreachable store must not silently reproduce this bug.
            data = _fetch_store_record(*ref)
        else:
            try:
                data = json.loads(json_path.read_text())
            except (OSError, json.JSONDecodeError) as exc:
                if pinned is not None:
                    raise RuntimeError(
                        f"sim/{slug}/records/{record_id}.json: pinned by RECORD_OVERRIDES but "
                        f"unreadable: {exc}"
                    ) from exc
                continue
        if isinstance(data, dict) and data.get("evidence_kind") is None:
            return data, records_dir / f"{record_id}.md"
        if pinned is not None:
            found = (
                f"a derived record (evidence_kind={_describe_value(data.get('evidence_kind'))})"
                if isinstance(data, dict)
                else _describe_value(data)
            )
            raise RuntimeError(
                f"sim/{slug}/records/{record_id}.json: pinned by RECORD_OVERRIDES but is {found}, "
                "not a campaign record"
            )
    return None


def _store_manifest_entry(
    slug: str, record_id: str, name: str | None = None
) -> tuple[Path, str] | None:
    """(manifest path, entry name) when a record's artifact `name` is held in
    the artifact store per `manifests/artifacts/<slug>-<id>.manifest.json`.
    `name` defaults to `record_id`'s JSON twin; its netlist snapshot is looked
    up the same way (issue #984)."""
    manifest = ARTIFACT_MANIFEST_DIR / f"{slug}-{record_id}.manifest.json"
    if name is None:
        name = f"sim/{slug}/records/{record_id}.json"
    if any(e.get("name") == name for e in manifest_entries(manifest)):
        return manifest, name
    return None


def _fetch_store_record(manifest: Path, name: str) -> dict:
    """Fetch a store-only record's JSON twin, as resolved by
    `_store_manifest_entry`, via `klt artifact get`, which emits bytes only if
    their sha256 matches the manifest entry. Any failure raises RuntimeError
    naming the record."""
    try:
        raw = fetch_entry_bytes(manifest, name)
    except StoreFetchError as exc:
        raise RuntimeError(f"{name}: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{name}: fetched twin is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"{name}: fetched twin is not a JSON object")
    return data


def _netlist_snapshot_lines(slug: str, record_id: str, snapshot_rel: str) -> list[str] | None:
    """The netlist snapshot a record cites, as lines -- or None when neither
    the working tree nor the artifact store holds it (issue #984).

    Since #436 a new record commits no snapshot: it is store-held, named only
    by its `manifests/artifacts/<slug>-<id>.manifest.json` entry. Reading the
    working tree alone made a row's Freshness verdict depend on which host
    regenerated the report -- `fresh`/`STALE` on the minting host, whose
    untracked copy was still on disk, `unverified` everywhere else. A copy in
    the tree is still used directly (pre-#436 records commit one); otherwise
    the bytes come through the same manifest-verified fetch as the record's
    JSON twin (`_fetch_store_record`). Raises RuntimeError naming the
    snapshot when the store cannot deliver it; never falls back to another.
    """
    snapshot_path = REPO_ROOT / snapshot_rel
    if snapshot_path.is_file():
        return snapshot_path.read_text().splitlines()
    ref = _store_manifest_entry(slug, record_id, snapshot_rel)
    if ref is None:
        return None
    try:
        raw = fetch_entry_bytes(*ref)
    except StoreFetchError as exc:
        # The fetch diagnostic embeds the manifest argument (even in a timeout).
        # Keep the reason, but use repo-relative paths in the generated report.
        detail = str(exc).replace(f"{REPO_ROOT}{os.sep}", "")
        raise RuntimeError(f"{snapshot_rel}: {detail}") from exc
    try:
        return raw.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise RuntimeError(f"{snapshot_rel}: fetched snapshot is not UTF-8 text: {exc}") from exc


def sim_corner_tally(record: dict) -> str | None:
    corners = record.get("corners")
    if isinstance(corners, list) and corners:
        passed = sum(1 for c in corners if c.get("pass"))
        return f"{passed}/{len(corners)} corner(s) PASS"
    return None


def sim_subset_reason(record: dict) -> str | None:
    """The record's own stated reason for running a PVT subset, or None if it
    ran the full matrix its manifest declares.

    A verdict extracted from a 3-corner subset is not the same claim as one
    extracted from the full 45-point matrix — "3/3 corner(s) PASS" would
    otherwise read, at a glance, exactly like full-matrix coverage. The runner
    already refuses to write a subset record without a `--subset-reason`
    (`sim/README.md`), so this is an extraction of what the record itself
    states, not a re-derivation."""
    matrix = record.get("matrix")
    if not isinstance(matrix, dict) or not matrix.get("is_subset"):
        return None
    reason = str(matrix.get("subset_reason") or "").strip()
    return reason or "(the record states no reason)"


def sim_mc_scope(record: dict) -> str | None:
    """A single-point scope note for an MC-kind record, or None for a record
    that carries PVT-matrix evidence.

    A Monte Carlo record samples per-instance device mismatch at one declared
    process/temp/supply point — no PVT sweep, no load sweep — so "200/200
    individual sample(s) PASS" next to a neighbour's 45-corner row reads, at a
    glance, like matrix coverage it does not have (issue #629). Like
    `sim_subset_reason` this extracts what the record's own shape states (the
    `mc_corner` coordinates when present); the verdict itself is never
    re-derived."""
    explicit_pvt = (
        isinstance(record.get("input_fingerprint"), dict)
        and record["input_fingerprint"].get("kind") == "pvt"
    )
    mc = record.get("mc_corner")
    if explicit_pvt:
        return None
    if not isinstance(mc, dict) and _record_kind(record) != "mc":
        return None
    if not isinstance(mc, dict):
        return (
            "the record samples device mismatch at a single declared operating "
            "point (it states no `mc_corner` coordinates); the verdict covers "
            "that one point, not a PVT or load sweep"
        )
    bits = []
    if mc.get("process"):
        bits.append(str(mc["process"]))
    if isinstance(mc.get("temperature_c"), (int, float)):
        bits.append(f"{mc['temperature_c']:g}C")
    if isinstance(mc.get("vsup"), (int, float)):
        bits.append(f"{mc['vsup']:g}V")
    point = "/".join(bits)
    if point:
        return (
            "the record samples device mismatch at the single declared point "
            f"`{point}` (its `mc_corner`); the verdict covers that one "
            "operating point, not a PVT or load sweep"
        )
    return (
        "the record samples device mismatch at a single declared operating "
        "point (its `mc_corner` states no coordinates); the verdict covers "
        "that one point, not a PVT or load sweep"
    )


def sim_failing_measurements(record: dict) -> str | None:
    """Which bounded measurement(s) a corner-matrix record's FAIL corners
    actually failed on, as the record's own per-measurement `pass` flags state
    them — or None if every corner passed (or the record has no corner list).

    A row-level "FAIL, 12/15" does not say *which clause* failed, and a spec
    row can carry several (issue #120: the Thermal row's FAIL was read as a
    theta-JA/Tj question when every failing corner had in fact failed only
    the thermal-shutdown hysteresis-sign bound). Extraction only, no
    re-derivation: a corner that failed without any measurement flagged (e.g.
    an ngspice error or timeout) is counted as such rather than guessed at."""
    corners = record.get("corners")
    if not isinstance(corners, list) or not corners:
        return None
    counts: dict[str, int] = {}
    unflagged = 0
    for corner in corners:
        if corner.get("pass"):
            continue
        failed = [
            str(m.get("name", "?"))
            for m in corner.get("measurements") or []
            if isinstance(m, dict) and m.get("pass") is False
        ]
        if not failed:
            unflagged += 1
        for name in failed:
            counts[name] = counts.get(name, 0) + 1
    if not counts and not unflagged:
        return None
    parts = [f"`{name}` at {n} corner(s)" for name, n in counts.items()]
    if unflagged:
        parts.append(f"{unflagged} corner(s) with no measurement flagged (run-level failure)")
    return "; ".join(parts)


def sim_window_grid_disclosure(slug: str, record: dict) -> str | None:
    """Coverage disclosure for an experiment whose manifest declares a COUT/ESR
    `window_grid` (issue #313), or None when it declares none.

    Keeps the two coverage axes apart: PVT coverage (the `is_subset` flag /
    subset reason, reported elsewhere on the row) and COUT/ESR window coverage
    (this clause). It never claims window qualification: a record without a
    `window_grid` block is "declared but not yet evidenced", an incomplete or
    failing block says so, and even a complete passing one is described as a
    finite sample of the ratified window, not a continuous proof.
    """
    manifest = SIM_DIR / slug / "experiment.json"
    try:
        declared = json.loads(manifest.read_text()).get("window_grid")
    except (OSError, ValueError):
        return None
    if not isinstance(declared, dict):
        return None
    legs = declared.get("legs") or []
    leg_txt = ", ".join(
        f"{leg.get('cout_f'):g} F / {leg.get('esr_ohm'):g} ohm"
        + (f" / {leg['rload_ohm']:g} ohm load" if "rload_ohm" in leg else "")
        for leg in legs
    )
    head = (
        "COUT/ESR window coverage (separate from the PVT coverage above): the manifest "
        f"declares a finite {len(legs)}-leg grid ({leg_txt}) that samples the ratified "
        "window; it is not a continuous-window proof."
    )
    grid = record.get("window_grid")
    if not isinstance(grid, dict):
        return (
            head
            + " **This record carries no window-grid result: the grid is declared but not "
            "yet evidenced (the record measured only the single pre-grid COUT/ESR point), "
            "so no claim of COUT/ESR window qualification is made.**"
        )
    done = (
        f"{grid.get('conditions_passing')}/{grid.get('conditions_expected')} declared "
        "(corner x COUT x ESR x direction) conditions present and passing"
    )
    if grid.get("complete") and grid.get("pass"):
        return head + f" Completed grid: {done}; every declared leg passed, but a finite " \
            "grid cannot rule out an interior worst case."
    state = "complete but failing" if grid.get("complete") else "INCOMPLETE"
    return (
        head
        + f" **Grid {state}: {done}; the window is NOT qualified.** Missing, non-finite "
        "or failing conditions are itemised in the record."
    )


def sim_mc_sample_tally(record: dict) -> str | None:
    resp = record.get("klt_response")
    if not isinstance(resp, dict):
        return None
    corners = resp.get("corners")
    if not isinstance(corners, list) or not corners:
        return None
    passed = sum(1 for c in corners if c.get("status") == "pass")
    return f"{passed}/{len(corners)} individual sample(s) PASS"


def _record_kind(record: dict) -> str:
    fp = record.get("input_fingerprint")
    if isinstance(fp, dict) and fp.get("kind") in ("pvt", "mc"):
        return fp["kind"]
    return "mc" if "klt_request" in record else "pvt"


def check_input_freshness(slug: str, record: dict) -> str:
    """Experiment/solver freshness (issue #237): does the cited record's
    effective-input fingerprint still match the current manifest and solver
    settings? Headless -- reads `experiment.json` and `sim/spiceinit` only, no
    xschem/PDK -- so it runs under `--ignore-sim-freshness` and
    `--no-netlist-freshness` too. Independent of the schematic re-netlist
    (`check_netlist_freshness`); the two are reported as separate reasons.

    Dimensions: analyses, measurements, matrix, solver (PVT) or
    analyses, measurements, matrix, netlist_patch (MC; the klt backend is not
    shown to read `sim/spiceinit`, so no solver dimension is claimed for it).
    A dimension the record carries no provenance for is "unverified", never
    assumed fresh; the original record is never modified.
    """
    manifest_rel = (record.get("links") or {}).get("manifest") or f"sim/{slug}/experiment.json"
    manifest = REPO_ROOT / manifest_rel
    if not manifest.is_file():
        return f"unverified: experiment manifest not found ({manifest_rel})"
    try:
        raw = json.loads(manifest.read_text())
    except (OSError, ValueError) as exc:
        return f"unverified: experiment manifest unreadable ({manifest_rel}: {exc})"

    kind = _record_kind(record)
    spiceinit = SIM_DIR / "spiceinit"
    if kind == "pvt":
        current = pvt_input_sections(
            raw, spiceinit.read_text() if spiceinit.is_file() else None
        )
    else:
        current = mc_input_sections(raw)

    fp = record.get("input_fingerprint")
    recorded: dict = {}
    legacy_note = ""
    if isinstance(fp, dict) and fp.get("version") == INPUT_FINGERPRINT_VERSION and isinstance(
        fp.get("sections"), dict
    ):
        recorded = dict(fp["sections"])
    else:
        legacy_note = (
            "no input fingerprint in this legacy record"
            if not isinstance(fp, dict)
            else f"unsupported input-fingerprint version {fp.get('version')!r}"
        )
        # A PVT record from #190 on already carries the init-settings hash.
        legacy_solver = (record.get("tools") or {}).get("spiceinit_sha256")
        if kind == "pvt" and legacy_solver:
            recorded["solver"] = legacy_solver

    dims = list(current) if kind == "mc" else ["analyses", "measurements", "matrix", "solver"]
    if kind == "pvt" and "ramp_monotonicity" in current:
        # issue #309: a manifest that declares a ramp-monotonicity checker
        # makes its settings part of the effective inputs; a record minted
        # before it carries no such section and is therefore never "fresh".
        dims.append("ramp_monotonicity")
    stale, unverified, matched = [], [], []
    for dim in dims:
        if dim not in recorded:
            unverified.append(dim)
        elif dim not in current:
            unverified.append(dim)
        elif recorded[dim] == current[dim]:
            matched.append(dim)
        else:
            stale.append(dim)

    na = (
        "; solver settings: not applicable (klt backend; `sim/spiceinit` is not consumed)"
        if kind == "mc"
        else ""
    )
    if stale:
        msg = f"STALE (changed since the record: {', '.join(stale)}"
        if unverified:
            msg += f"; unverified: {', '.join(unverified)}"
        return msg + ")"
    if unverified:
        why = f" -- {legacy_note}" if legacy_note else ""
        ok = f"; matching: {', '.join(matched)}" if matched else ""
        return f"unverified: {', '.join(unverified)}{why}{ok}"
    return (
        f"fresh (the record's input fingerprint v{INPUT_FINGERPRINT_VERSION} matches the "
        f"current manifest/solver inputs: {', '.join(matched)}{na})"
    )


def check_netlist_freshness(module, pdk, slug: str, record: dict) -> str:
    # Defense in depth alongside `latest_sim_record`'s own campaign-only
    # selection (issue #215): this function's whole job is to report
    # evidence state, so an unexpected record shape (e.g. a future derived
    # record kind that also lacks `links.netlist_snapshot`) must produce a
    # diagnosed error naming the offending record -- never a raw KeyError
    # traceback that takes the whole report generator down with it.
    record_id = record.get("record_id", "?")
    try:
        provenance_source = record["experiment"]["provenance_source"]
        snapshot_rel = record["links"]["netlist_snapshot"]
    except (KeyError, TypeError) as exc:
        return (
            f"ERROR: record `{record_id}` under sim/{slug} has no {exc} -- "
            "not a campaign record this checker recognizes"
        )
    schematic = REPO_ROOT / provenance_source
    if not schematic.is_file():
        return f"unverified: testbench schematic not found ({provenance_source})"
    try:
        snapshot_lines = _netlist_snapshot_lines(slug, record_id, snapshot_rel)
    except RuntimeError as exc:
        return (
            "unverified: netlist snapshot not fetched from the artifact store "
            f"(record `{record_id}` under sim/{slug}: {exc})"
        )
    if snapshot_lines is None:
        return f"unverified: netlist snapshot not found ({snapshot_rel})"
    if not shutil.which("xschem"):
        return "unverified: xschem not on PATH (skipping live re-netlist)"
    try:
        tmp_dir = BUILD_DIR / "characterization-report" / slug
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir)
        fresh_netlist = module.netlist_with_xschem(schematic, tmp_dir, pdk)
        fresh_body = module.netlist_body(fresh_netlist)
    except module.HarnessError as exc:
        return f"unverified: {exc}"

    # `corner-run.py` (PVT records) appends a trailing `.end` line the runner
    # itself owns (never part of `netlist_body()`'s own output, which strips
    # every `.end` line already); `mc-run.py` (Monte Carlo records) appends no
    # such line. Drop only that literal trailing `.end` -- NOT trailing blank
    # lines, which `netlist_body()`'s own output can legitimately end with
    # (the schematic's last `.ends` is often followed by a blank line before
    # xschem's own `.end`), so stripping blanks here would silently misalign
    # the tail-match below by one line.
    if snapshot_lines and snapshot_lines[-1].strip().lower() == ".end":
        snapshot_lines.pop()

    if fresh_body and len(fresh_body) <= len(snapshot_lines) and (
        snapshot_lines[len(snapshot_lines) - len(fresh_body) :] == fresh_body
    ):
        return (
            "fresh (a live xschem re-netlist of the current testbench schematic "
            "matches the committed netlist snapshot verbatim)"
        )
    return (
        "STALE (a live xschem re-netlist of the current testbench schematic no "
        "longer matches the committed netlist snapshot)"
    )


def latest_pex_record() -> tuple[dict, Path] | None:
    return latest_sim_record("pex-post-layout")


def build_layout_section() -> list[str]:
    """The report's layout (DRC/LVS/PEX) section, rendered by
    `_layout_evidence` against the current `sim/pex-post-layout` record."""
    return _layout_evidence.build_layout_section(latest_pex_record)


# --------------------------------------------------------------------------
# report assembly
# --------------------------------------------------------------------------


def _short_verdict(text: str) -> str:
    for token in ("fresh", "STALE", "ERROR"):
        if text.startswith(token):
            return token
    return "unverified"


def build_spec_row_table(
    spec_rows: list[dict], skip_netlist_freshness: bool
) -> tuple[list[str], list[str]]:
    """Returns (table_lines, detail_lines)."""
    pdk = None
    if not skip_netlist_freshness:
        try:
            # Reused purely for its xschem-netlisting + PDK-resolution helpers
            # (`netlist_with_xschem`, `netlist_body`, `resolve_pdk`,
            # `load_pin`). Read-only reuse: this script never calls anything
            # that writes evidence.
            pdk = _pdk_env.resolve_pdk(_pdk_env.load_pin())
        except Exception as exc:  # noqa: BLE001 -- degrade to "unverified", never crash the report
            pdk = None
            _pdk_error = str(exc)
        else:
            _pdk_error = None
    else:
        _pdk_error = None

    table = [
        "| Parameter | Ratified target | Verdict (vs ratified target) | Evidence | Inputs | Freshness |",
        "|---|---|---|---|---|---|",
    ]
    detail: list[str] = []

    for row in spec_rows:
        param = row["parameter"]
        if param == AREA_ROW:
            area = latest_area_record()
            if area is None:
                table.append(
                    f"| {param} | {row['draft_target']} | **ERROR** | no record under "
                    f"`layout/ldo-core/reports/LATEST-AREA` | — | — |"
                )
                detail.append(
                    f"- **{param}**: ERROR — no area record is pointed to by "
                    f"`layout/ldo-core/reports/LATEST-AREA`. Mint one with "
                    f"`layout/bin/render-ldo-area-record.py`."
                )
                continue
            arec, amd = area
            verdict = arec.get("verdict", "?")
            rid = arec.get("record_id", "?")
            freshness = check_area_freshness(arec)
            fshort = _short_verdict(freshness)
            # The Freshness cell is "<token> (GDS sha256)", not a bare token:
            # this verdict is headless (a content hash, no PDK), so it must
            # stay verbatim-compared under `--ignore-sim-freshness`, whose
            # normaliser only rewrites bare-token cells.
            table.append(
                f"| {param} | {row['draft_target']} | **{verdict}** | "
                f"[`{rid}`]({rel(amd)}) | — | {fshort} (GDS sha256) |"
            )
            detail.append(
                f"- **{param}**: **{verdict}** (vs the ratified row; verdict read from the "
                f"record) — layout record [`{rid}`]({rel(amd)}): `{arec.get('cell')}` measures "
                f"{arec.get('width_um')} um x {arec.get('height_um')} um = "
                f"{arec.get('area_mm2')} mm² against the unchanged < {arec.get('limit_mm2')} mm² "
                f"limit (strict). Convention: {arec.get('convention')} "
                f"GDS `{(arec.get('gds') or {}).get('path')}` "
                f"(sha256 `{(arec.get('gds') or {}).get('sha256')}`). "
                f"GDS freshness: {freshness}.{area_coverage_clause(arec)}"
            )
            continue

        if param == THERMAL_ROW:
            t_line, t_detail = thermal_hysteresis_row(row)
            table.append(t_line)
            detail.append(t_detail)
            continue

        slug = EVIDENCE_MAP.get(param)
        if slug is None:
            reason = NA_REASONS.get(param, GENERIC_NA_REASON)
            table.append(f"| {param} | {row['draft_target']} | N/A | — | — | — |")
            detail.append(f"- **{param}**: N/A — {reason}")
            continue

        found = latest_sim_record(slug)
        if found is None:
            table.append(
                f"| {param} | {row['draft_target']} | **ERROR** | no record found under "
                f"`sim/{slug}/records/` | — | — |"
            )
            detail.append(
                f"- **{param}**: ERROR — `EVIDENCE_MAP` cites `sim/{slug}`, but no record "
                f"exists there. This is a report/mapping bug, not an N/A row."
            )
            continue

        record, md_path = found
        record_id = record.get("record_id", "?")
        record_rel = rel(md_path)
        overall = record.get("overall_pass")
        if not isinstance(overall, bool):
            msg = (
                f"record `{record_id}` ({record_rel}) under sim/{slug} has a malformed "
                f"`overall_pass` verdict ({_describe_value(overall)}); a campaign record "
                "must state a JSON boolean. Not coerced, and no older campaign record is "
                "substituted."
            )
            EVIDENCE_ERRORS.append(f"{param}: {msg}")
            table.append(
                f"| {param} | {row['draft_target']} | **ERROR** | "
                f"[`{record_id}`]({record_rel}) | — | — |"
            )
            detail.append(f"- **{param}**: ERROR — {msg}")
            continue
        verdict = "PASS" if overall else "FAIL"
        table_grade = f"**{verdict}**"
        detail_grade = f"{table_grade} (vs the ratified spec row)"
        coverage_note = ""
        if slug == "current-limit":
            row_verdict = "PARTIAL" if overall else "FAIL"
            table_grade = f"**{row_verdict}** (electrical clamp **{verdict}**, continuous-short survival unqualified)"
            detail_grade = table_grade
            coverage_note = ("The electrical bench imposes junction temperature during the short. "
                             "Continuous-short survival requires a qualified assembly and recovery after fault removal. ")
        tally = sim_corner_tally(record) or sim_mc_sample_tally(record) or "n/a"

        if pdk is not None:
            freshness = check_netlist_freshness(_pdk_env, pdk, slug, record)
        elif skip_netlist_freshness:
            freshness = "unverified: --no-netlist-freshness passed"
        else:
            freshness = f"unverified: PDK/toolchain unavailable ({_pdk_error})"

        freshness_short = "fresh" if freshness.startswith("fresh") else (
            "STALE" if freshness.startswith("STALE") else (
                "ERROR" if freshness.startswith("ERROR") else "unverified"
            )
        )

        inputs = check_input_freshness(slug, record)
        inputs_short = _short_verdict(inputs)

        subset_reason = sim_subset_reason(record)
        subset_flag = " (PVT subset)" if subset_reason else ""
        mc_scope = sim_mc_scope(record)
        mc_flag = " (single-point MC)" if mc_scope else ""

        table.append(
            f"| {param} | {row['draft_target']} | {table_grade}{subset_flag}{mc_flag} | "
            f"[`{record_id}`]({record_rel}) | {inputs_short} | {freshness_short} |"
        )
        detail_line = (
            f"- **{param}**: {detail_grade} — "
            f"`sim/{slug}` record [`{record_id}`]({record_rel}), {tally}. "
            f"{coverage_note}Experiment/solver inputs: {inputs}. "
            f"Freshness: {freshness}."
        )
        failing = sim_failing_measurements(record)
        if failing:
            detail_line += f" Failing measurement(s), per the record: {failing}."
        grid_note = sim_window_grid_disclosure(slug, record)
        if grid_note:
            detail_line += " " + grid_note
        if subset_reason:
            detail_line += (
                " **PVT subset, not the full matrix this experiment declares** — "
                f"the record's own stated reason: {subset_reason}"
            )
        if mc_scope:
            detail_line += f" **Single-point MC, not a PVT or load sweep** — {mc_scope}"
        detail.append(detail_line)

    return table, detail


# --------------------------------------------------------------------------
# Thermal row: graded from the integrated-comparator hysteresis record
# --------------------------------------------------------------------------

THERMAL_ROW = "Thermal"
# Pin the final corrected grade. The acquisition and two subsequent grades
# share one directory, alongside other campaigns using different DUTs.
THERMAL_HYSTERESIS_RECORD = "20261203-230838-a15b6033-vout-30case"
THERMAL_REGRADE = "result-regraded-024516.json"


def thermal_corner_edges(corner: dict) -> tuple[float, float]:
    """(trip lower bracket edge, hysteresis `min`) of one hysteresis-record corner.

    The conservative edges the Thermal row is graded on: bisection tolerance can
    only cost margin, never add it. Shared with `signoff/make_item5_envelope.py`
    so the rollup and the item-5 envelope cannot grade a corner differently.
    """
    return corner["t_trip_rising_c"]["bracket"][0], corner["hysteresis_c"]["min"]


def thermal_corner_fails(corner: dict, trip_min: float, hyst_min: float) -> bool:
    """True if the corner's conservative edges miss the `experiment.json` bounds."""
    trip_lo, h_min = thermal_corner_edges(corner)
    return trip_lo < trip_min or h_min < hyst_min


def thermal_resolved_cases(record: dict, experiment: dict) -> tuple[dict, dict]:
    """Separate measured brackets from explicitly unresolved cases in the #908 matrix."""
    cases = record["cases"]
    axes = experiment["corners"]
    expected = {f"{proc}_{supply:.2f}V_{load}" for proc in axes["process"]
                for supply in axes["supply_v"] for load in ("1.8k", "36")}
    if record["complete"] is not True or set(cases) != expected:
        raise ValueError("incomplete two-load thermal matrix")
    measured, unresolved = {}, {}
    for cid, case in cases.items():
        if cid != f"{case['process']}_{case['supply_v']:.2f}V_{case['load_label']}":
            raise ValueError(f"{cid}: inconsistent case identity")
        if case.get("hysteresis_c") is None:
            if case["turn_off"]["verdict"] != "UNRESOLVED":
                raise ValueError(f"{cid}: missing interval without an unresolved turn-off")
            unresolved[cid] = case["t_trip_rising_c"]["error"]
        else:
            if not all(math.isfinite(value) for value in thermal_corner_edges(case)):
                raise ValueError(f"{cid}: nonfinite bracket edge")
            measured[cid] = case
    return measured, unresolved


def thermal_load_summary(cases: dict, measured: dict) -> str:
    summaries = []
    for load, label in (("1.8k", "1.8 kΩ"), ("36", "36 Ω")):
        total = sum(c["load_label"] == load for c in cases.values())
        edges = [thermal_corner_edges(c) for c in measured.values() if c["load_label"] == load]
        detail = f"{label}: {len(edges)}/{total} resolved"
        if edges:
            trips, intervals = zip(*edges)
            detail += f" (lowest trip edge {min(trips):g} °C, interval floor {min(intervals):g} °C)"
        summaries.append(detail)
    return ". ".join(summaries)


def thermal_nominal_result(measured: dict) -> tuple[str, str]:
    """Compare DR-005's nominal targets to the resolved TT brackets at each load."""
    verdict = "PASS"
    samples = []
    for load, label in (("1.8k", "1.8 kΩ"), ("36", "36 Ω")):
        case = measured.get(f"tt_3.30V_{load}")
        if case is None:
            samples.append(f"{label} unresolved")
            if verdict == "PASS":
                verdict = "PARTIAL"
            continue
        trip, reset, interval = case["t_trip_rising_c"], case["t_reset_falling_c"], case["hysteresis_c"]
        # Use the measured resolution. DR-005 specifies no extra tolerance.
        bounds = (trip["bracket"], reset["bracket"], (interval["min"], interval["max"]))
        if any(not low <= target <= high for target, (low, high) in zip((150, 135, 15), bounds)):
            verdict = "FAIL"
        samples.append(f"{label} {trip['midpoint']:.2f}/{reset['midpoint']:.2f}/{interval['midpoint']:g} °C")
    return verdict, ", ".join(samples)


def thermal_hysteresis_row(row: dict) -> tuple[str, str]:
    """Grade the comparator bounds and disclose VOUT evidence separately."""
    param = row["parameter"]
    directory = SIM_DIR / "thermal" / "hysteresis" / THERMAL_HYSTERESIS_RECORD
    path = directory / THERMAL_REGRADE
    evidence = f"[`{THERMAL_HYSTERESIS_RECORD}`]({rel(directory)}/)"
    try:
        record = json.loads(path.read_text())
        experiment = json.loads((SIM_DIR / "thermal/experiment.json").read_text())
        measured, unresolved = thermal_resolved_cases(record, experiment)
        bounds = {m["name"]: m for m in experiment["measurements"]}
        trip_min, hyst_min = bounds["trip_temp_c"]["min"], bounds["hysteresis_c"]["min"]
        failed = [cid for cid, case in measured.items() if thermal_corner_fails(case, trip_min, hyst_min)]
        loads = thermal_load_summary(record["cases"], measured)
        nominal, midpoints = thermal_nominal_result(measured)
        cases = record["cases"].values()
        turn_off = sum(c["turn_off"]["verdict"] == "PASS" for c in cases)
        recovery = sum(c["recovery"]["verdict"] == "PASS" for c in cases)
        count = len(cases)
        tool_versions = record["tools"]
        engine = tool_versions["ngspice"].split(" :")[0]
        worker = record["worker_pdk"]
        pin = json.loads((SIM_DIR / "pdk.json").read_text())["open_pdks_commit"]
        worker_match = (worker["all_executed_and_matched_pin"] is True
                        and worker["n_points"] == record["n_points"] and worker["pinned_commit"] == pin)
        hashes = record["fingerprints"]
        inputs_match = (worker_match and sha256_file(directory / "netlist.spice") == hashes["netlist_spice_sha256"]
                        and sha256_file(SIM_DIR / "spiceinit") == hashes["spiceinit_sha256"])
        schematics_match = all(sha256_file(SIM_DIR.parent / hashes[key + "_path"]) == hashes[key + "_sha256"]
                               for key in ("dut_schematic", "testbench_schematic"))
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        msg = f"cannot grade the Thermal record {evidence}: {exc}"
        EVIDENCE_ERRORS.append(f"{param}: {msg}")
        return (
            f"| {param} | {row['draft_target']} | **ERROR** | {evidence} | — | — |",
            f"- **{param}**: ERROR — {msg}",
        )

    verdict = "PARTIAL" if unresolved else "PASS"
    if failed:
        verdict = "FAIL"
    inputs = "match" if inputs_match else "STALE"
    sources = "match" if schematics_match else "STALE"
    table = (f"| {param} | {row['draft_target']} | DR-005 nominal **{nominal}**, "
             f"comparator bounds **{verdict}** ({len(measured)}/{count} resolved) | {evidence} | "
             f"{inputs} (worker PDK, deck, spiceinit) | {sources} (DUT and bench hashes) |")
    detail = (f"- **{param}**: DR-005 nominal **{nominal}**. Trip/reset/interval midpoints at tt/3.30 V "
              f"against 150/135/15 °C are {midpoints}. Comparator bounds **{verdict}** in `sim/thermal/experiment.json` "
              f"(trip ≥ {trip_min:g} °C, interval ≥ {hyst_min:g} °C). "
              f"{loads}. ")
    if unresolved:
        detail += "Unresolved: " + ", ".join(f"`{cid}` ({why})" for cid, why in unresolved.items()) + ". "
    if failed:
        detail += "Failed comparator bounds: " + ", ".join(failed) + ". "
    detail += (f"The VOUT grade records {turn_off}/{count} turn-offs and {recovery}/{count} recoveries from a prepared shutdown "
               "with EN held. Restart after a thermally reached "
               "shutdown remains unqualified. See [DR-008](../spec/decision-records/"
               "DR-008-thermal-theta-ja-integration-constraint.md). "
               f"The worker PDK recorded for {worker['n_points']} points is `{worker['pinned_commit'][:8]}`. "
               f"The run used {engine} and {tool_versions['xschem']}. All crossings extrapolate the device "
               f"models above 125 °C. [Final regrade]({rel(path)}).")
    return table, detail


def generate_report(skip_netlist_freshness: bool = False) -> str:
    EVIDENCE_ERRORS.clear()
    spec_text = SPEC_FILE.read_text()
    spec_rows = parse_spec_rows(spec_text)
    table, detail = build_spec_row_table(spec_rows, skip_netlist_freshness)
    layout_lines = build_layout_section()

    lines: list[str] = []
    lines.append("# LDO characterization report (against the ratified spec)")
    lines.append("")
    lines.append(
        "Generated by [`measurements/build_characterization_report.py`]"
        "(build_characterization_report.py) — the capstone rollup of the "
        "block's own append-only evidence (DRC #16, LVS #17, full PVT-corner + "
        "Monte Carlo/yield #19, post-layout extracted-netlist #20), keyed to "
        "each row of [`spec/target-spec.md`](../spec/target-spec.md)."
    )
    lines.append("")
    lines.append(
        "**This is not a compliance claim — it is the opposite: a live "
        "conformance check against `spec/target-spec.md`, which is ratified "
        "(issue #1, DR-006).** Every verdict below is stated explicitly as "
        "*against the ratified row*, per the same guardrail issue #19's own "
        "records already use. A `PASS`/`FAIL`/`MATCH`/`clean` value here is "
        "read verbatim from the cited record's own stated result — this "
        "script never recomputes a verdict from raw measurements (see the "
        "module docstring in "
        "`build_characterization_report.py` for the full extraction/"
        "freshness/no-re-derivation rules)."
    )
    lines.append("")
    lines.append(
        "This file is a **generated rollup**, not itself append-only "
        "evidence in the `sim/README.md` sense: it is overwritten in place "
        "each time the generator runs, and git history — not a per-run "
        "record id — is its audit trail. Regenerate it (and commit the "
        "result) whenever the evidence it cites changes:"
    )
    lines.append("")
    lines.append("```bash")
    lines.append(
        "python3 measurements/build_characterization_report.py "
        "--out measurements/characterization.md"
    )
    lines.append("# or verify the committed file is not stale:")
    lines.append("python3 measurements/build_characterization_report.py --check")
    lines.append("```")
    lines.append("")
    lines.append(
        "Re-running this generator against an unchanged tree with the same "
        "pinned toolchain (`sim/pdk.json`) reproduces this file byte-for-"
        "byte — no wall-clock timestamps and no generating-commit identity "
        "are embedded, so `--check` passes both before and after the commit "
        "that lands a regenerated report. The per-`sim/` "
        "**Freshness** column below is a live check (a fresh `xschem` "
        "re-netlist of the current testbench schematic, compared verbatim "
        "against the committed netlist snapshot); on a machine without the "
        "PDK toolchain it degrades to `unverified` rather than a false "
        "claim of freshness (`--no-netlist-freshness` forces this "
        "explicitly). The Thermal row is the exception: it uses no live "
        "re-netlist. Its **Freshness** cell compares the SHA-256 of the DUT "
        "and testbench schematic files with the hashes stored in the record, "
        "and its **Inputs** cell checks the worker PDK metadata, the stored "
        "`netlist.spice` deck and `sim/spiceinit` against the record's "
        "fingerprints, not the experiment fingerprint. Both checks are "
        "headless. The separate **Inputs** column / `Experiment/solver "
        "inputs` clause is a headless check (no `xschem`/PDK): it compares "
        "the cited record's versioned input fingerprint (analyses, "
        "measurement expressions/bounds, declared matrix, solver settings — "
        "an allow-list of execution-relevant manifest keys, so prose edits do "
        "not invalidate a simulation; `sim/README.md`) with the current "
        "`experiment.json` and `sim/spiceinit`, and reports a legacy record "
        "without that provenance as `unverified` rather than guessing. It is "
        "compared even under `--ignore-sim-freshness`. The layout (DRC/LVS/PEX) **Freshness** column instead "
        "compares the schematic/layout commit each record itself cites "
        "against the current git history / `LATEST*` pointers, and the "
        "stored GDS bytes against the content hash each checker recorded "
        "for its input (DRC: the curated deck's `provenance.input."
        "content_hash` and the official deck's `input_sha256`; LVS: "
        "`environment.layout_sha256`) — no toolchain required. A record "
        "missing that provenance is `unverified`, never assumed fresh."
    )
    lines.append("")
    lines.append(
        "No generating-commit SHA is stamped into this file, deliberately: a "
        "commit that regenerates this report cannot contain its own resulting "
        "hash, so such a line would make `--check` fail by construction on the "
        "very commit that ships the regenerated file. Provenance instead comes "
        "from the record ids cited per row (each of which is itself an "
        "append-only, commit-pinned record) plus this file's own git history."
    )
    lines.append("")

    lines.append("## Per-spec-row characterization")
    lines.append("")
    lines.extend(table)
    lines.append("")
    lines.append("### Evidence detail")
    lines.append("")
    lines.extend(detail)
    lines.append("")

    lines.append(LAYOUT_SECTION_HEADING)
    lines.append("")
    lines.append(
        "DRC/LVS/post-layout PEX substantiate that the routed layout matches "
        "the schematic these spec-row testbenches above simulate — they are "
        "not measurements of a numeric spec parameter themselves, so they "
        "are rolled up separately rather than forced into the table above."
    )
    lines.append("")
    lines.extend(layout_lines)
    lines.append("")

    lines.append("## Limitations")
    lines.append("")
    lines.append(
        "- **Ratified spec, unratified implementation.** Every verdict above "
        "is against `spec/target-spec.md`'s ratified row (issue #1, DR-006) — "
        "a FAIL here means the current implementation, not the target, falls "
        "short. Re-verification is required whenever the underlying `sim/` or "
        "layout evidence changes, or a future decision record supersedes a "
        "ratified row's target (see DR-006's Consequences)."
    )
    lines.append(
        "- **N/A rows are a coverage gap, not a pass.** A row marked N/A above "
        "has no independent testbench yet — it is neither substantiated nor "
        "refuted by this report."
    )
    lines.append(
        "- **A `(PVT subset)` verdict is narrower than a full-matrix one.** "
        "That marker means the cited record ran fewer corners than its own "
        "`experiment.json` declares (the runner refuses to write such a record "
        "without a stated reason, quoted in the Evidence detail above). A "
        "subset `PASS` says the corners that ran passed — it does not say the "
        "full matrix would."
    )
    lines.append(
        "- **Freshness checks trust the tree, not the working copy.** The "
        "schematic-freshness check (layout section) compares against git "
        "history, so uncommitted local edits to "
        f"`{SCHEMATIC_FILE}` will not be detected as stale until committed."
    )
    lines.append(
        "- **Post-layout PEX (issue #20) has no single PASS/FAIL** — see "
        "`sim/pex-post-layout/README.md` for the disclosed `klt`/PDK/layout "
        "caveats that bound the extracted-side leg for the cited record, and "
        "for that record's own narrative summary. This bullet is generated "
        "and deliberately makes no record-specific claim of its own: which "
        "caveats bind, and whether they are upstream or repo-local, changes "
        "from record to record and is tracked in that file, not here."
    )
    lines.append("")

    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------
# PDK-free structural comparison (issue #220)
# --------------------------------------------------------------------------

# What a normalised per-`sim/`-row freshness verdict is replaced with. Chosen
# to be obviously not a verdict, so it cannot be mistaken for one if it ever
# leaks into a diff a human reads.
FRESHNESS_PLACEHOLDER = "<freshness not compared>"

# The freshness verdicts the generator can emit for a `sim/` row. Anchoring the
# substitutions on this closed set matters: a freshness cell holding anything
# else is NOT normalised, so a malformed/hand-edited committed report surfaces
# as drift instead of being silently accepted.
#
# `ERROR` (an unrecognized record shape, #215/#218) belongs here too: it is
# only ever reachable on the PDK path -- the same record reads `unverified` on
# a machine without the toolchain -- so leaving it out would make the headless
# check fail on a tree whose committed report is perfectly current.
_FRESHNESS_TOKENS = r"(?:fresh|STALE|unverified|ERROR)"

# `| ... | <verdict> |` -- the last cell of a per-spec-row table line. N/A rows
# carry an em dash there and are deliberately left alone (a row losing its
# evidence is drift, not a freshness change).
_TABLE_FRESHNESS_RE = re.compile(rf"^(\|[^\n]*\| ){_FRESHNESS_TOKENS}( \|)$", re.MULTILINE)

# `Freshness: <prose>.` inside an Evidence-detail bullet. The bullet may
# continue after that sentence ("Failing measurement(s)...", "**PVT subset..."),
# so the match ends at the first period that is followed by end-of-line or one
# of those continuations -- never at a period *inside* the freshness prose
# (a PDK error string can contain one).
_DETAIL_FRESHNESS_RE = re.compile(
    rf"(Freshness: ){_FRESHNESS_TOKENS}.*?\.(?=$| Failing measurement\(s\)| \*\*PVT subset| \*\*Single-point MC| COUT/ESR window coverage)",
    re.MULTILINE,
)


def normalize_sim_freshness(text: str) -> str:
    """Replace every per-`sim/`-row freshness verdict with a fixed placeholder.

    Only the region *above* `LAYOUT_SECTION_HEADING` is touched: that is where
    the PDK-dependent verdicts live. The layout (DRC/LVS/PEX) section's own
    Freshness column is derived from git history and the `LATEST*` pointers --
    no toolchain required, identical on every machine -- so it stays compared
    verbatim and keeps protecting against layout-evidence drift.

    Raises if the boundary heading is absent: without it this function cannot
    tell the two kinds of freshness apart, and normalising the whole document
    would silently stop checking the layout column too.
    """
    idx = text.find(LAYOUT_SECTION_HEADING)
    if idx == -1:
        raise RuntimeError(
            f"cannot scope the freshness normalisation: heading "
            f"{LAYOUT_SECTION_HEADING!r} not found in the report text"
        )
    head, tail = text[:idx], text[idx:]
    head = _TABLE_FRESHNESS_RE.sub(rf"\g<1>{FRESHNESS_PLACEHOLDER}\g<2>", head)
    head = _DETAIL_FRESHNESS_RE.sub(rf"\g<1>{FRESHNESS_PLACEHOLDER}.", head)
    return head + tail


_REPORT_SIM_LINK_RE = re.compile(r"\(\.\./sim/([A-Za-z0-9_.-]+)/records/([A-Za-z0-9_.-]+)\.md\)")
_REPORT_LAYOUT_LINK_RE = re.compile(r"\(\.\./(layout/[A-Za-z0-9_./-]+/record\.md)\)")
_HEX64_RE = re.compile(r"[0-9a-f]{64}")


def offline_check(report_text: str) -> list[str]:
    """Offline structural check of a committed report (issue #503, CI mode).

    Never fetches from the artifact store and never falls back to another
    record. For every record the report cites it requires: the record `.md`
    exists; its JSON twin is either committed or listed in the store manifest
    with a well-formed sha256 digest; and, when a twin is committed AND the
    manifest lists it, the twin hashes to the manifest digest. Returns one
    message per problem (empty = consistent).

    It does NOT regenerate the report, so it cannot say whether the cited
    record is the *latest* campaign record -- that needs the store-only
    twins, which only the store-backed `--check` (hosts with `klt` + store
    access) can read.
    """
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    for slug, rid in _REPORT_SIM_LINK_RE.findall(report_text):
        if (slug, rid) in seen:
            continue
        seen.add((slug, rid))
        where = f"sim/{slug}/records/{rid}"
        if not (SIM_DIR / slug / "records" / f"{rid}.md").is_file():
            errors.append(f"{where}.md: cited by the report but missing")
            continue
        twin = SIM_DIR / slug / "records" / f"{rid}.json"
        digest = None
        manifest = ARTIFACT_MANIFEST_DIR / f"{slug}-{rid}.manifest.json"
        name = f"{where}.json"
        entries = manifest_entries(manifest)
        entry = next((e for e in entries if e.get("name") == name), None)
        if entry is not None:
            digest = entry.get("sha256")
            if not isinstance(digest, str) or not _HEX64_RE.fullmatch(digest):
                errors.append(f"{manifest.name}: entry {name} has no well-formed sha256 digest")
                continue
        if twin.is_file():
            if digest is not None and sha256_file(twin) != digest:
                errors.append(f"{name}: committed twin does not hash to the manifest digest")
        elif entry is None:
            errors.append(f"{name}: neither committed nor listed in an artifact manifest")
    lines = report_text.splitlines()
    if not any(line.startswith("| Thermal |") for line in lines):
        errors.append("Thermal row missing from the characterization report")
    else:
        row = next(row for row in parse_spec_rows(SPEC_FILE.read_text()) if row["parameter"] == THERMAL_ROW)
        table, detail = thermal_hysteresis_row(row)
        if "**ERROR**" in table or table not in lines or detail not in lines:
            errors.append("Thermal row differs from the current two-load regrade or its input hashes")
    for rel_path in sorted(set(_REPORT_LAYOUT_LINK_RE.findall(report_text))):
        if not (REPO_ROOT / rel_path).is_file():
            errors.append(f"{rel_path}: cited by the report but missing")
    return errors


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help=f"path to write (or, with --check, compare against); default {DEFAULT_OUT}",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify --out matches a fresh run instead of writing it; exit 1 if stale/missing",
    )
    parser.add_argument(
        "--no-netlist-freshness",
        action="store_true",
        help="skip the xschem-based sim/ netlist freshness re-check (reports 'unverified' "
        "instead) -- for machines without the PDK toolchain",
    )
    parser.add_argument(
        "--ignore-sim-freshness",
        action="store_true",
        help="with --check: regenerate the report and compare everything EXCEPT the "
        "per-sim/ Freshness column (which only a PDK-equipped machine can evaluate). "
        "Implies --no-netlist-freshness. Not what headless CI runs: the "
        "`check:characterization` script in package.json selects --offline, which "
        "checks citations only.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="with --check: offline structural check for headless CI (issue #503). Verifies every "
        "record the committed report cites exists and is consistent with its artifact manifest "
        "digest; never fetches from the store, never falls back to an older record. The full "
        "store-backed --check runs on hosts with klt + store access.",
    )
    parser.add_argument(
        "--stdout",
        action="store_true",
        help="print the generated report to stdout instead of writing --out",
    )
    args = parser.parse_args(argv)
    if args.ignore_sim_freshness and not args.check:
        # Writing a report whose freshness column is a placeholder would commit
        # a rollup that states nothing about freshness -- exactly the false
        # artifact this mode exists to avoid. It is a comparison mode only.
        parser.error("--ignore-sim-freshness is only meaningful together with --check")
    if args.offline and not args.check:
        parser.error("--offline is only meaningful together with --check")
    if args.offline and (args.ignore_sim_freshness or args.no_netlist_freshness):
        parser.error("--offline does not regenerate the report; drop the freshness flags")
    return args


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    if args.offline:
        if not args.out.is_file():
            print(f"FAIL: {args.out} does not exist.", file=sys.stderr)
            return 1
        problems = offline_check(args.out.read_text())
        for msg in problems:
            print(f"FAIL: {msg}", file=sys.stderr)
        if problems:
            return 1
        print(f"OK: {args.out} cites only present, digest-consistent records (offline; no store fetch).")
        return 0
    skip_netlist_freshness = args.no_netlist_freshness or args.ignore_sim_freshness
    report = generate_report(skip_netlist_freshness=skip_netlist_freshness)

    if EVIDENCE_ERRORS:
        for err in EVIDENCE_ERRORS:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    if args.check:
        if not args.out.is_file():
            print(f"FAIL: {args.out} does not exist -- run without --check to generate it.", file=sys.stderr)
            return 1
        committed = args.out.read_text()
        expected, actual = committed, report
        if args.ignore_sim_freshness:
            expected, actual = normalize_sim_freshness(expected), normalize_sim_freshness(actual)
        if expected != actual:
            scope = (
                " (per-`sim/` Freshness column not compared: --ignore-sim-freshness)"
                if args.ignore_sim_freshness
                else ""
            )
            print(
                f"FAIL: {args.out} is stale relative to a fresh run of this generator{scope}.",
                file=sys.stderr,
            )
            print("Regenerate with:", file=sys.stderr)
            print(
                f"  python3 {Path(__file__).relative_to(REPO_ROOT)} --out {args.out}",
                file=sys.stderr,
            )
            if args.ignore_sim_freshness:
                print(
                    "  (run that on a machine with the pinned sky130 PDK toolchain, so the "
                    "Freshness column is evaluated rather than degraded to 'unverified')",
                    file=sys.stderr,
                )
            diff = difflib.unified_diff(
                expected.splitlines(keepends=True),
                actual.splitlines(keepends=True),
                fromfile=str(args.out),
                tofile="freshly generated",
            )
            sys.stderr.writelines(list(diff)[:200])
            return 1
        if args.ignore_sim_freshness:
            print(
                f"OK: {args.out} matches a fresh run, except the per-`sim/` Freshness "
                "column, which was not compared (--ignore-sim-freshness)."
            )
        else:
            print(f"OK: {args.out} matches a fresh run.")
        return 0

    if args.stdout:
        sys.stdout.write(report)
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report)
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
