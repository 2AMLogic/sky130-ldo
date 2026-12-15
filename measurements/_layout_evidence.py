"""Layout (DRC / LVS / Area / PEX) evidence, freshness and section rendering
for `measurements/build_characterization_report.py` (issue #885).

Extracted verbatim from `build_characterization_report.py`, where the layout
evidence helpers sat beside the `sim/<slug>/` record rollup inside the largest
Python source file in the repo. Everything here reads the layout tree's own
committed evidence -- the DRC, LVS and area records under
`layout/ldo-core/reports/`, their `LATEST*` pointers and the schematic's git
history -- and renders the report's "Layout verification" section from it.
Every verdict is read from a record's own stated result; nothing here
recomputes one (the generator module's docstring carries the full extraction /
freshness / no-re-derivation rules).

`build_characterization_report.py` re-exports every public name below, so
`build_characterization_report.<name>` keeps resolving for existing attribute
callers unchanged. Its one dependency on the `sim/` record store -- which
post-layout PEX record is current -- is injected by the caller through
`build_layout_section(latest_pex_record_fn)`, so this module imports neither
`_store_manifest` nor `_pdk_env` nor `sim/bin/corner-run.py`: it depends only
on the standard library, `git()` from `sim/bin/_record_common.py`, the repo's
one digest contract (`layout/bin/_digest.py`, issue #589) and the fail-closed
official-DRC reader (`layout/bin/_official_drc.py`, issue #260). No PDK
toolchain is involved: the layout section's freshness is derived from git
history and `LATEST*` pointers, so it is identical on every machine.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

MEASUREMENTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = MEASUREMENTS_DIR.parent
LAYOUT_DIR = REPO_ROOT / "layout"

_SIM_BIN_DIR = str(REPO_ROOT / "sim" / "bin")
if _SIM_BIN_DIR not in sys.path:
    sys.path.insert(0, _SIM_BIN_DIR)
from _record_common import git

_LAYOUT_BIN_DIR = str(LAYOUT_DIR / "bin")
if _LAYOUT_BIN_DIR not in sys.path:
    sys.path.insert(0, _LAYOUT_BIN_DIR)
from _digest import normalize_sha256, sha256_file  # the repo's one digest contract (#589)
from _official_drc import official_result  # fail-closed official-deck reader (issue #260)

SCHEMATIC_FILE = "design/ldo_3v3in_1v8out.sch"


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------


def read_pointer(path: Path) -> str | None:
    if not path.is_file():
        return None
    val = path.read_text().strip()
    return val or None


def rel(path: Path) -> str:
    """Path relative to `measurements/` (where the generated report lives),
    for use as a Markdown link target -- NOT relative to REPO_ROOT, which
    would silently produce a broken link from a reader viewing the committed
    `measurements/characterization.md` file."""
    return os.path.relpath(path, MEASUREMENTS_DIR)


# --------------------------------------------------------------------------
# layout (DRC/LVS) evidence
# --------------------------------------------------------------------------

OVERALL_MD_RE = re.compile(r"^## Overall verdict:\s*(.+)$", re.MULTILINE)
SCHEMATIC_FRESHNESS_RE = re.compile(r"Schematic freshness:.*?commit `([0-9a-f]+)`")
LAYOUT_RECORD_RE = re.compile(r"\*\*Layout record\*\*:\s*`([^`]+)`")


def current_schematic_sha() -> str:
    return git(REPO_ROOT, "log", "-1", "--format=%h", "--", SCHEMATIC_FILE)


def extract_overall_verdict_md(text: str) -> str | None:
    m = OVERALL_MD_RE.search(text)
    return m.group(1).strip() if m else None


def check_schematic_freshness_from_record(record_text: str) -> str:
    m = SCHEMATIC_FRESHNESS_RE.search(record_text)
    if not m:
        return "unverified: no 'Schematic freshness' line found in the record"
    recorded_sha = m.group(1)
    current_sha = current_schematic_sha()
    if not current_sha:
        return "unverified: could not resolve the schematic's current git history"
    if current_sha.startswith(recorded_sha) or recorded_sha.startswith(current_sha):
        return (
            f"fresh (record cites commit `{recorded_sha}`, matching the schematic's "
            "current last-touching commit)"
        )
    return (
        f"STALE (record cites commit `{recorded_sha}`; the schematic has since moved "
        f"to `{current_sha}`)"
    )


def layout_record(pointer_name: str) -> tuple[str, Path] | None:
    pointer = LAYOUT_DIR / "ldo-core" / "reports" / pointer_name
    record_id = read_pointer(pointer)
    if record_id is None:
        return None
    d = LAYOUT_DIR / "ldo-core" / "reports" / record_id
    if not d.is_dir():
        return None
    return record_id, d


AREA_ROW = "Area"


def latest_area_record() -> tuple[dict, Path] | None:
    """The record `layout/ldo-core/reports/LATEST-AREA` names (issue #236),
    as `(area.json contents, record.md path)`."""
    found = layout_record("LATEST-AREA")
    if found is None:
        return None
    _record_id, d = found
    path = d / "area.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text()), d / "record.md"
    except ValueError:
        return None


_sha256_of = sha256_file  # one chunked-SHA-256 helper; name kept for test monkeypatching


def check_area_freshness(record: dict) -> str:
    """Is the area record about the routed GDS that exists now?

    Two content checks, no toolchain: (1) the artifact the record cites still
    hashes to the sha256 it recorded, and (2) the CURRENT routed GDS -- the
    `ldo_core.gds` in the `layout/ldo-core/reports/LATEST` record -- hashes to
    the same value. A re-routed layout fails (2) and is reported STALE until a
    new area record is minted; the verdict itself is never recomputed here.
    """
    gds = record.get("gds") or {}
    recorded = gds.get("sha256")
    cited = gds.get("path")
    if not recorded or not cited:
        return "unverified: area record carries no GDS path/sha256"
    cited_path = REPO_ROOT / cited
    if not cited_path.is_file():
        return f"STALE (cited GDS `{cited}` no longer exists)"
    if _sha256_of(cited_path) != recorded:
        return f"STALE (cited GDS `{cited}` no longer hashes to the recorded sha256)"
    latest = layout_record("LATEST")
    if latest is None:
        return "unverified: layout/ldo-core/reports/LATEST pointer is missing"
    latest_id, latest_dir = latest
    current = latest_dir / f"{record.get('cell', 'ldo_core')}.gds"
    if not current.is_file():
        return f"unverified: no routed GDS in the current `LATEST` record `{latest_id}`"
    if _sha256_of(current) == recorded:
        return f"fresh (the routed GDS in the current `LATEST` record `{latest_id}` has the recorded sha256)"
    return (
        f"STALE (the routed GDS in the current `LATEST` record `{latest_id}` differs from "
        f"the measured one; mint a new area record)"
    )


def area_coverage_clause(record: dict) -> str:
    """The area record's own coverage disclosure (issue #318), quoted -- never
    recomputed. Records minted before #318 carry none and get no clause, so
    their detail line is unchanged; a record that does carry one keeps its
    missing-capacitor statement, official-DRC state and LVS freshness visible
    next to the Area verdict."""
    cov = record.get("coverage")
    if not isinstance(cov, dict):
        return ""
    parts = [f" Coverage (from the record): {cov.get('statement', 'unstated')}"]
    off = cov.get("official_drc") or {}
    if off:
        parts.append(f"Official-deck DRC on the same layout record: {off.get('state')} ({off.get('detail')}).")
    lvs = cov.get("lvs") or {}
    if lvs:
        parts.append(
            f"LVS at mint time: {lvs.get('freshness')} (`LATEST-LVS` `{lvs.get('record')}`: {lvs.get('detail')})."
        )
    demo = cov.get("capacitor_demonstrator") or {}
    if demo:
        parts.append(f"Standalone capacitor demonstrator `{demo.get('record')}` is cited separately and does not certify the core.")
    return " ".join(parts)


def check_lvs_geometry_freshness(lvs_dir: Path) -> str:
    """Is the LVS record about the routed GDS that exists now? (issue #287)

    Content-based and toolchain-free, modelled on `check_area_freshness`: (1)
    the layout input stored in the LVS record dir hashes to the
    `environment.layout_sha256` its `lvs.json` recorded, and (2) the CURRENT
    routed GDS in the `layout/ldo-core/reports/LATEST` record is the one that
    input was read from. Identity is bytes, never timestamps, directory
    names or pointer identity. Every missing input gives a diagnosed
    `unverified`/`STALE` result.

    Two request shapes (issue #461). A GDS-direct compare cites the GDS
    itself, so (1) and (2) compare the stored GDS to the recorded hash and
    to the current GDS. A pre-extracted-netlist compare (``layout.netlist``,
    which the stacked MiM capacitors need) hashes the extracted netlist, so
    (1) checks that netlist against the recorded hash and (2) checks the
    GDS the extraction envelope (``extract.json``) says the netlist was
    extracted from (``provenance.input.content_hash``, which must also match
    the GDS copy stored beside it) against the current GDS, and the
    envelope's ``netlist_sha256`` against the compared netlist's recorded
    hash, with ``layout-record-id.txt`` naming the layout record it came
    from. A missing or mismatching envelope is never ``fresh``.
    """
    path = lvs_dir / "lvs.json"
    try:
        lvs = json.loads(path.read_text())
        env = lvs.get("environment") or {}
        recorded = env.get("layout_sha256")
        role = str(((lvs.get("provenance") or {}).get("input") or {}).get("role") or "")
    except (OSError, ValueError, AttributeError):
        return "unverified: LVS record has no readable lvs.json"
    if not isinstance(recorded, str) or not recorded:
        return "unverified: LVS record carries no environment.layout_sha256"
    cited_path = lvs_dir / "ldo_core.gds"
    if role == "netlist":
        netlist = lvs_dir / "ldo_core.extract.spice"
        if not netlist.is_file():
            return "STALE (the extracted netlist cited by the LVS record no longer exists)"
        try:
            if _sha256_of(netlist) != recorded:
                return (
                    "STALE (the extracted netlist stored with the LVS record no longer "
                    "hashes to its recorded layout_sha256)"
                )
        except OSError:
            return "unverified: the extracted netlist stored with the LVS record is unreadable"
        # The extraction envelope is what ties the netlist to a GDS: comparing
        # two GDS copies to each other proves nothing about which bytes were
        # extracted. It must name the GDS (input content hash) and the netlist
        # (netlist_sha256) that the LVS compared.
        try:
            ext = json.loads((lvs_dir / "extract.json").read_text())
            if not isinstance(ext, dict):
                raise ValueError("not an object")
        except (OSError, ValueError):
            return "unverified: the LVS record has no readable extract.json envelope tying its netlist to a GDS"
        ext_in = (ext.get("provenance") or {}).get("input")
        ext_gds = normalize_sha256(ext_in.get("content_hash")) if isinstance(ext_in, dict) else None
        ext_net = normalize_sha256(ext.get("netlist_sha256"))
        if ext_gds is None or ext_net is None:
            return "unverified: extract.json records no input GDS digest or no netlist_sha256"
        if ext_net != normalize_sha256(recorded):
            return "STALE (extract.json describes a different netlist than the one the LVS compared)"
        try:
            gds_copy = _sha256_of(cited_path)
        except OSError:
            return "STALE (the GDS cited by the LVS record no longer exists)" if not cited_path.is_file() else (
                "unverified: the GDS stored with the LVS record is unreadable"
            )
        if gds_copy != ext_gds:
            return "STALE (the GDS stored with the LVS record is not the one extract.json says was extracted)"
    else:
        try:
            if _sha256_of(cited_path) != recorded:
                return "STALE (the GDS stored with the LVS record no longer hashes to its recorded layout_sha256)"
        except OSError:
            return "STALE (the GDS cited by the LVS record no longer exists)" if not cited_path.is_file() else (
                "unverified: the GDS stored with the LVS record is unreadable"
            )
    latest = layout_record("LATEST")
    if latest is None:
        return "unverified: layout/ldo-core/reports/LATEST pointer is missing"
    latest_id, latest_dir = latest
    current = latest_dir / "ldo_core.gds"
    if not current.is_file():
        return f"unverified: no routed GDS in the current `LATEST` record `{latest_id}`"
    try:
        current_sha = _sha256_of(current)
        if role == "netlist":
            same = ext_gds == current_sha
            if same:
                try:
                    named = (lvs_dir / "layout-record-id.txt").read_text().strip()
                except OSError:
                    named = ""
                same = named == latest_id
        else:
            same = current_sha == recorded
    except OSError:
        return f"unverified: routed GDS in the current `LATEST` record `{latest_id}` is unreadable"
    if same:
        if role == "netlist":
            return (
                f"fresh (the extraction envelope names the routed GDS in the current `LATEST` "
                f"record `{latest_id}`, the layout record it names; the extracted netlist has "
                f"the LVS-recorded sha256)"
            )
        return f"fresh (the routed GDS in the current `LATEST` record `{latest_id}` has the LVS-recorded sha256)"
    return (
        f"STALE (the routed GDS in the current `LATEST` record `{latest_id}` differs from "
        "the one LVS checked; re-run LVS)"
    )


def check_drc_input_freshness(drc_dir: Path) -> str:
    """Are the DRC record's verdicts about the GDS bytes it stores? (issue #304)

    Content-based and toolchain-free, the DRC analogue of
    `check_lvs_geometry_freshness`. The record dir's GDS is the artifact the
    report cites; it must hash to what each checker recorded reading:

    1. the curated klt deck: `drc.json` names its input (`file`, resolved by
       basename inside the record dir, since the absolute path is the flow's
       out dir at run time) and records its bytes in
       `provenance.input.content_hash`. Both are required -- a record without
       them is unverified, never assumed to cover whatever GDS sits in the
       directory.
    2. the official deck: when `mr-drc.run.json` exists (dual-deck records,
       #260), it must carry `input_sha256` for the same bytes. A run record
       that predates that field leaves the official verdict's input
       association unproven, so the result is unverified (the verdict itself
       is untouched). A record with no official run at all (pre-#260) has
       nothing to associate and is judged on the curated deck alone.

    Only reads; the verdicts are never recomputed here and no record is
    modified. Every missing or malformed input gives a diagnosed
    `unverified`/`STALE` result.
    """
    try:
        drc = json.loads((drc_dir / "drc.json").read_text())
        if not isinstance(drc, dict):
            raise ValueError("not an object")
    except (OSError, ValueError):
        return "unverified: DRC record has no readable drc.json"
    cited = drc.get("file")
    if not isinstance(cited, str) or not cited.strip():
        return "unverified: drc.json records no input file"
    prov = drc.get("provenance")
    inp = prov.get("input") if isinstance(prov, dict) else None
    if not isinstance(inp, dict) or "content_hash" not in inp:
        return "unverified: drc.json carries no provenance.input.content_hash"
    role = inp.get("role")
    if role is not None and role != "layout":
        return f"unverified: drc.json provenance.input.role is {role!r}, not 'layout'"
    recorded = normalize_sha256(inp.get("content_hash"))
    if recorded is None:
        return "unverified: drc.json provenance.input.content_hash is not a sha256 digest"
    name = cited.replace("\\", "/").rsplit("/", 1)[-1]
    gds = drc_dir / name
    if not gds.is_file():
        return f"STALE (the GDS `{name}` cited by the DRC record no longer exists)"
    try:
        actual = _sha256_of(gds)
    except OSError:
        return f"unverified: the GDS `{name}` stored with the DRC record is unreadable"
    if actual != recorded:
        return (
            f"STALE (the GDS `{name}` stored with the DRC record no longer hashes to the "
            "curated deck's recorded input content_hash; re-run DRC)"
        )
    run_path = drc_dir / "mr-drc.run.json"
    if not run_path.exists():
        return (
            f"fresh (`{name}` hashes to the curated deck's recorded input content_hash; "
            "no official-deck run in this record)"
        )
    try:
        run = json.loads(run_path.read_text())
        if not isinstance(run, dict):
            raise ValueError("not an object")
    except (OSError, ValueError):
        return "unverified: the official-deck run record mr-drc.run.json is unreadable"
    if "input_sha256" not in run:
        return (
            f"unverified: `{name}` hashes to the curated deck's recorded input, but "
            "mr-drc.run.json records no input_sha256, so the official-deck verdict's "
            "input is not bound to these bytes"
        )
    official = normalize_sha256(run.get("input_sha256"))
    if official is None:
        return "unverified: mr-drc.run.json input_sha256 is not a sha256 digest"
    if official != actual:
        return (
            f"STALE (the GDS `{name}` stored with the DRC record no longer hashes to the "
            "official deck's recorded input_sha256; re-run DRC)"
        )
    return (
        f"fresh (`{name}` hashes to both the curated deck's recorded input content_hash "
        "and the official deck's recorded input_sha256)"
    )


def combine_freshness(*parts: str) -> str:
    """STALE if any part is STALE; fresh only if all are; otherwise unverified."""
    for p in parts:
        if p.startswith("STALE"):
            return p
    for p in parts:
        if not p.startswith("fresh"):
            return p if p.startswith("unverified") else f"unverified: {p}"
    return "fresh (" + "; ".join(parts) + ")"


def read_layout_record_text(record_id: str) -> str | None:
    path = LAYOUT_DIR / "ldo-core" / "reports" / record_id / "record.md"
    try:
        return path.read_text()
    except OSError:
        return None


def check_pex_layout_freshness(record_text: str) -> str:
    m = LAYOUT_RECORD_RE.search(record_text)
    if not m:
        return "unverified: no 'Layout record' line found in the record"
    cited = m.group(1).rsplit("/", 1)[-1]
    current = read_pointer(LAYOUT_DIR / "ldo-core" / "reports" / "LATEST-LVS")
    if current is None:
        return "unverified: layout/ldo-core/reports/LATEST-LVS pointer is missing"
    if cited != current:
        return f"STALE (cites LVS record `{cited}`; `LATEST-LVS` now points to `{current}`)"
    # The pointer matching is necessary but not sufficient: the cited LVS
    # record must itself be current against the schematic (#245).
    lvs_text = read_layout_record_text(cited)
    if lvs_text is None:
        return f"unverified: cited LVS record `{cited}` record.md is missing or unreadable"
    sch = combine_freshness(
        check_schematic_freshness_from_record(lvs_text),
        check_lvs_geometry_freshness(LAYOUT_DIR / "ldo-core" / "reports" / cited),
    )
    if sch.startswith("fresh"):
        return f"fresh (cites the current `LATEST-LVS` record `{cited}`; its {sch})"
    if sch.startswith("STALE"):
        return f"STALE (cites the current `LATEST-LVS` record `{cited}`, but that LVS record is stale: {sch})"
    return f"unverified: cites the current `LATEST-LVS` record `{cited}`, but its schematic provenance is unverified ({sch})"


def extract_pex_results(text: str) -> list[tuple[str, str]]:
    results = []
    heading = None
    for line in text.splitlines():
        if line.startswith("## "):
            heading = line[3:].strip()
        m = re.match(r"^- Result: (.+)$", line.strip())
        if m and heading:
            results.append((heading, m.group(1).strip()))
    return results


LDO_CORE_CELL = "ldo_core"  # top cell of the ldo-core flow (run-ldo-layout-flow.sh CELL)


def drc_row_detail(d: Path) -> str:
    """The DRC row's parenthetical, naming each deck explicitly (issue #260).

    The record's overall verdict covers BOTH the curated klt deck (`drc.json`)
    and, from #260 on, the PDK's official deck (`mr-drc.run.json` +
    `mr-drc.lyrdb`). Showing only the curated fields beside a FAIL driven by
    the official deck would make the row contradict itself, so each deck is
    labelled. The official deck's state comes from the same fail-closed reader
    the flow uses (`layout/bin/_official_drc.py`); a record that predates the
    dual-deck gate (no `mr-drc.run.json`) says so rather than implying clean.
    """
    parts: list[str] = []
    drc_json_path = d / "drc.json"
    if drc_json_path.is_file():
        try:
            drc_json = json.loads(drc_json_path.read_text())
            if not isinstance(drc_json, dict):
                raise ValueError("not an object")
            parts.append(
                f"curated deck: status={drc_json.get('status')}, "
                f"violation_count={drc_json.get('violation_count')}"
            )
        except ValueError:
            parts.append("curated deck: ERROR (unreadable drc.json)")
    else:
        parts.append("curated deck: ERROR (no drc.json)")

    if not (d / "mr-drc.run.json").is_file():
        parts.append("official deck: not run in this record")
    else:
        off = official_result(d, LDO_CORE_CELL)
        if off.state == "clean":
            parts.append(f"official deck `sky130A_mr.drc`: clean, {off.detail}")
        elif off.state == "violations":
            parts.append(
                f"official deck `sky130A_mr.drc`: violations, violation_count={off.total} "
                f"in {len(off.counts)} rule families"
            )
        else:
            parts.append(f"official deck `sky130A_mr.drc`: ERROR ({off.detail})")
    return "; ".join(parts)


def build_layout_section(latest_pex_record_fn) -> list[str]:
    """The report's "Layout verification" section: DRC, LVS and post-layout PEX.

    `latest_pex_record_fn` is the caller's `() -> (record dict, .md path) | None`
    for the current `sim/pex-post-layout` record -- the one input that comes
    from the `sim/` record store rather than the layout tree, injected so this
    module never imports a store-manifest reader.
    """
    lines: list[str] = []
    lines.append("| Check | Verdict (record's own) | Record | Freshness |")
    lines.append("|---|---|---|---|")

    notes: list[str] = []
    drc = layout_record("LATEST")
    if drc is not None:
        record_id, d = drc
        record_text = (d / "record.md").read_text() if (d / "record.md").is_file() else ""
        verdict = extract_overall_verdict_md(record_text) or "?"
        detail = drc_row_detail(d)
        # Schematic history AND the checked bytes (#304): a record whose GDS
        # no longer matches what the checkers read is STALE however current
        # the schematic is. The verdict is the record's own, either way.
        freshness = (
            combine_freshness(
                check_schematic_freshness_from_record(record_text),
                check_drc_input_freshness(d),
            )
            if record_text
            else "unverified: DRC record has no record.md"
        )
        notes.append(f"DRC freshness detail (record `{record_id}`): {freshness}.")
        freshness_short = "fresh" if freshness.startswith("fresh") else (
            "STALE" if freshness.startswith("STALE") else "unverified"
        )
        lines.append(
            f"| DRC (issue #16) | **{verdict}** ({detail}) | "
            f"[`{record_id}`]({rel(d / 'record.md')}) | {freshness_short} |"
        )
    else:
        lines.append("| DRC (issue #16) | **ERROR** | no `layout/ldo-core/reports/LATEST` record | — |")

    lvs = layout_record("LATEST-LVS")
    if lvs is not None:
        record_id, d = lvs
        record_text = (d / "record.md").read_text() if (d / "record.md").is_file() else ""
        verdict = extract_overall_verdict_md(record_text) or "?"
        lvs_json_path = d / "lvs.json"
        detail = ""
        if lvs_json_path.is_file():
            lvs_json = json.loads(lvs_json_path.read_text())
            detail = (
                f"status={lvs_json.get('status')}, mismatch_count={lvs_json.get('mismatch_count')}"
            )
        freshness = (
            combine_freshness(
                check_schematic_freshness_from_record(record_text),
                check_lvs_geometry_freshness(d),
            )
            if record_text
            else "unverified"
        )
        freshness_short = "fresh" if freshness.startswith("fresh") else (
            "STALE" if freshness.startswith("STALE") else "unverified"
        )
        lines.append(
            f"| LVS (issue #17) | **{verdict}** ({detail}) | "
            f"[`{record_id}`]({rel(d / 'record.md')}) | {freshness_short} |"
        )
    else:
        lines.append(
            "| LVS (issue #17) | **ERROR** | no `layout/ldo-core/reports/LATEST-LVS` record | — |"
        )

    pex = latest_pex_record_fn()
    if pex is not None:
        pex_json, pex_md = pex
        record_id = pex_json.get("record_id", "?")
        record_text = pex_md.read_text() if pex_md.is_file() else ""
        results = extract_pex_results(record_text)
        detail = "; ".join(f"{h}: {r}" for h, r in results) if results else "?"
        freshness = check_pex_layout_freshness(record_text) if record_text else "unverified"
        freshness_short = "fresh" if freshness.startswith("fresh") else (
            "STALE" if freshness.startswith("STALE") else "unverified"
        )
        lines.append(
            f"| Post-layout PEX (issue #20) | see detail — no single PASS/FAIL "
            f"([caveat](../sim/pex-post-layout/README.md)) | "
            f"[`{record_id}`]({rel(pex_md)}) | {freshness_short} |"
        )
        lines.append("")
        lines.append(
            f"Post-layout PEX detail (record `{record_id}`): {detail}. "
            "This paragraph is generated from the record's own `- Result:` "
            "lines and carries no hand-written triage beyond them — the "
            "per-record narrative (`klt` pin, per-corner root-cause "
            "attribution, upstream/repo-local issue cross-references) is "
            "hand-maintained in "
            "[`sim/pex-post-layout/README.md`](../sim/pex-post-layout/README.md) "
            "instead, so do not hand-edit it in here."
        )
    else:
        lines.append(
            "| Post-layout PEX (issue #20) | **ERROR** | no `sim/pex-post-layout/records/` record | — |"
        )

    for note in notes:
        lines.append("")
        lines.append(note)
    return lines
