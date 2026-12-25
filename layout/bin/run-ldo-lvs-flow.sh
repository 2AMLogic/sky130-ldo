#!/usr/bin/env bash
# layout/bin/run-ldo-lvs-flow.sh -- run `klt extract` against the committed
# LDO-core layout and `klt lvs` against a reference netlist mechanically
# derived from design/ldo_3v3in_1v8out.sch's own xschem netlist (issue #17).
#
# Usage:
#   layout/bin/setup-venv.sh          # once, or after bumping requirements.txt
#   layout/bin/run-ldo-lvs-flow.sh
#
# Requires: layout/.venv (see setup-venv.sh), `xschem` on PATH with the
# pinned sky130A PDK resolvable (same pin as sim/pdk.json), and a landed
# ldo-core layout record (layout/ldo-core/reports/LATEST).
#
# Four request-level hooks make the compare well-posed; each is disclosed
# in lvs.json's own mismatches[] as a `warning`, so a `match` reached
# through them is never indistinguishable from one reached without:
#
#   * options.combine_devices -- folds the layout's parallel unit devices
#     (a wide device is drawn as N strapped units, see gen-ldo-blocks.py)
#     back into the single W_total-wide device the reference states, and
#     folds series strings identically on both sides: a folded resistor's
#     N segments become the reference's one element.
#   * layout.declared_pins -- every routed net is labelled with its
#     schematic name, so without this every one of them would promote to a
#     top-level pin; the block's actual interface is the schematic's four
#     ports.
#   * reference.device_bulk -- `klt extract` gives a drawn poly resistor a
#     third (bulk) terminal that a schematic netlist has no node for; this
#     names the reference-side net it carries, for every resistor class the
#     reference actually holds.
#   * options.parameter_tolerance 0.001 -- the MiM capacitors (#461) are
#     sized on the 0.005 um grid, so their drawn value reproduces the
#     schematic value to within 0.04 %, never exactly. The tolerance is
#     scoped by the renderer, not by klt: a `device.parameter_tolerated`
#     entry on any non-capacitor class fails the record.
#
# The compare reads `layout.netlist` -- the record's own `klt extract`
# output -- rather than the GDS (`layout.file`), because the pinned klt's
# GDS-direct path mis-combines the two stacked MiM classes
# (klayout-tools#3019; the cap-rail demonstrator keeps that mismatch as
# evidence). The GDS the netlist was extracted from is the layout record's
# own copy, named in layout-record-id.txt.
#
# One negative control proves the capacitor compare is live: a reference
# with C_COMP's value perturbed by 2 % (20x the tolerance) must mismatch.
#
# As of issue #33 this reports `status: match`. Issue #17's first run
# reported `mismatch` against the then-committed placed-but-unrouted
# floorplan skeleton; that record is kept (append-only evidence), and the
# gaps it root-caused are what #33 closed.
set -euo pipefail

# LAYOUT_DIR/REPO_ROOT, the klt/PDK guards, the record mint and the headless
# netlist step are shared with the other layout/bin/run-*-flow.sh drivers
# (issue #599).
source "$(dirname "${BASH_SOURCE[0]}")/_flow_common.sh"
BLOCK_DIR="$LAYOUT_DIR/ldo-core"
KLT="$LAYOUT_DIR/.venv/bin/klt"
CELL=ldo_core
PDK_VARIANT=sky130A
SCHEMATIC="$REPO_ROOT/design/ldo_3v3in_1v8out.sch"
PORTS="VOUT VREF EN VIN"
PIN_LIST="VOUT,VREF,EN,VIN"

flow_require_klt run-ldo-lvs-flow.sh "$KLT"
flow_require_pdk run-ldo-lvs-flow.sh "$PDK_VARIANT" "see sim/pdk.json for the pin" "$KLT"

if ! command -v xschem >/dev/null; then
  echo "run-ldo-lvs-flow.sh: xschem not found on PATH -- needed to netlist the schematic" >&2
  exit 1
fi

LAYOUT_RECORD_ID="$(cat "$BLOCK_DIR/reports/LATEST")"
LAYOUT_RECORD_DIR="$BLOCK_DIR/reports/$LAYOUT_RECORD_ID"
if [[ ! -f "$LAYOUT_RECORD_DIR/$CELL.gds" ]]; then
  echo "run-ldo-lvs-flow.sh: $LAYOUT_RECORD_DIR/$CELL.gds not found -- run layout/bin/run-ldo-layout-flow.sh first" >&2
  exit 1
fi

flow_mint_record run-ldo-lvs-flow.sh "$BLOCK_DIR/reports" \
  --suffix " (layout from $LAYOUT_RECORD_ID)"

# Schematic-only, matching measurements/build_characterization_report.py's
# own freshness check (SCHEMATIC_FILE, the .sch alone) -- see
# run-ldo-layout-flow.sh's matching comment (issue #89).
SCHEMATIC_SHA="$(git -C "$REPO_ROOT" log -1 --format=%h -- design/ldo_3v3in_1v8out.sch)"
LAYOUT_SHA="$(git -C "$REPO_ROOT" log -1 --format=%h -- layout/ldo-core)"

cp "$LAYOUT_RECORD_DIR/$CELL.gds" "$OUT_DIR/$CELL.gds"
echo "$LAYOUT_RECORD_ID" > "$OUT_DIR/layout-record-id.txt"

# --- 1. Netlist the schematic headlessly (same invocation design/README.md
#         documents for validating the schematic) -----------------------------
flow_netlist_schematic run-ldo-lvs-flow.sh "$SCHEMATIC" "$OUT_DIR/xschem_out" "$KLT"
MISSING_COUNT="$(grep -c MISSING "$SCHEM_NETLIST" || true)"
echo "run-ldo-lvs-flow.sh: schematic netlist MISSING count = $MISSING_COUNT"

# --- 2. Translate the schematic netlist into an LVS reference -------------
# Run under layout/.venv: the translator reads the resistor sheet-rho/offset
# constants out of `klt`'s own extraction deck rather than transcribing them.
"$LAYOUT_DIR/.venv/bin/python" "$LAYOUT_DIR/bin/gen-ldo-reference-netlist.py" \
  --netlist "$SCHEM_NETLIST" --subckt-name "$CELL" --ports "$PORTS" --deck sky130 \
  -o "$OUT_DIR/reference.spice"

# --- 3. Extract the composed layout ----------------------------------------
"$KLT" extract "$OUT_DIR/$CELL.gds" --deck sky130 --top "$CELL" \
  --pins "$PIN_LIST" \
  -o "$OUT_DIR/$CELL.extract.spice" --format json > "$OUT_DIR/extract.json"

# --- 4. LVS: extracted layout vs. schematic-derived reference --------------
# The bulk map names every resistor class the reference holds (the DR-013
# bias moved R_BIAS to res_xhigh_po; klt refuses a class the reference lacks).
python3 - "$OUT_DIR" "$CELL" <<'PYEOF'
import json, re, sys
out_dir, cell = sys.argv[1], sys.argv[2]
reference = open(f"{out_dir}/reference.spice").read()
classes = sorted(set(re.findall(r"\bres_(?:high|xhigh)_po\b", reference)))
if not classes:
    raise SystemExit("run-ldo-lvs-flow.sh: the reference holds no resistor class")
request = {
    "schema": "klt.lvs.request/1",
    "engine": "klayout",
    "layout": {
        "netlist": f"{cell}.extract.spice",
        "deck": "sky130",
        "top": cell,
        "declared_pins": ["VOUT", "VREF", "EN", "VIN"],
    },
    "reference": {
        "netlist": "reference.spice",
        "top": cell,
        "device_bulk": {name: "0" for name in classes},
    },
    "options": {"combine_devices": True, "parameter_tolerance": 0.001},
}
json.dump(request, open(f"{out_dir}/lvs.request.json", "w"), indent=2)
# Negative control: C_COMP 2 % high on both MiM classes (20x the tolerance).
perturbed = re.sub(
    r"^(C_COMP_M[34] VOUT EA_CZ )([0-9.eE+-]+)",
    lambda m: f"{m.group(1)}{float(m.group(2)) * 1.02:.6e}",
    reference,
    flags=re.M,
)
if perturbed == reference:
    raise SystemExit("run-ldo-lvs-flow.sh: the negative control did not perturb C_COMP")
open(f"{out_dir}/reference.neg-cap.spice", "w").write(perturbed)
control = json.loads(json.dumps(request))
control["reference"]["netlist"] = "reference.neg-cap.spice"
json.dump(control, open(f"{out_dir}/lvs-neg-cap.request.json", "w"), indent=2)
PYEOF
"$KLT" lvs "$OUT_DIR/lvs.request.json" --format json > "$OUT_DIR/lvs.json" || true
"$KLT" lvs "$OUT_DIR/lvs-neg-cap.request.json" --format json > "$OUT_DIR/lvs-neg-cap.json" || true

# --- 5. Combined human-readable report --------------------------------------
"$KLT" report "$OUT_DIR/lvs.json" --format github-summary > "$OUT_DIR/report.md"

# --- 6. Record summary (honest pass/fail verdict, root-caused if mismatch) -
# render-ldo-lvs-record.py exits non-zero when the verdict is not a clean
# LVS match -- captured deliberately (not `set -e` fatal) so the record.md
# it already wrote before returning is preserved as evidence either way.
set +e
python3 "$LAYOUT_DIR/bin/render-ldo-lvs-record.py" \
  --out-dir "$OUT_DIR" --record-id "$RECORD_ID" --repo-root "$REPO_ROOT" \
  --klt "$KLT" --pdk-variant "$PDK_VARIANT" --cell-name "$CELL" \
  --schematic-sha "$SCHEMATIC_SHA" --layout-sha "$LAYOUT_SHA" \
  --layout-record-id "$LAYOUT_RECORD_ID" \
  > "$OUT_DIR/record.md"
RECORD_STATUS=$?
set -e

echo "$RECORD_ID" > "$BLOCK_DIR/reports/LATEST-LVS"

echo "run-ldo-lvs-flow.sh: done. See $OUT_DIR/record.md"
exit "$RECORD_STATUS"
