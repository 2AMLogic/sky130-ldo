# LDO core layout record: 20261215-204213-e1483423

Placed and routed layout for the sky130 LDO's core regulation loop (issues #15/#33, compacted with every capacitor drawn by #461), generated from `design/ldo_3v3in_1v8out.sch`'s own headless xschem netlist: one `klt gen` block per active schematic device, placed by `klt gen-compose` and wired net-for-net by `layout/bin/gen-ldo-blocks.py`'s channel router, with the schematic's capacitors as a stacked-MiM overlay. LVS against the schematic is its own driver and its own record -- see `layout/bin/run-ldo-lvs-flow.sh` and `reports/LATEST-LVS`.

## Overall verdict: PASS

- [x] Curated-deck DRC (`klt drc --deck sky130`) on the routed ldo-core layout is clean
- [x] Official-deck DRC (PDK `sky130A_mr.drc`) ran to completion and reports zero markers (0 markers across 244 declared rule categories)
- [x] Every schematic MOS/resistor device has exactly one placed `klt gen` block (53 devices; a folded resistor is one block)
- [x] Every schematic capacitor is drawn as a stacked-MiM overlay block (4 capacitors)
- [x] Every schematic net the drawn devices touch is routed (28 nets, 310 terminals)

## Flow

1. `klt netlist -o <file.spice> --rcfile sim/xschemrc ...` -- headless netlist of `design/ldo_3v3in_1v8out.sch`, the single source this layout's device set and connectivity are both derived from.
2. `layout/bin/gen-ldo-blocks.py` runs `klt gen mos_array` / `klt gen res_array` once per schematic device (48 MOS + 5 resistor blocks), places the MOS row beside the folded resistor bank, lays the straight bias resistor over the rails (see `layout/ldo-core/floorplan.md`), runs `klt gen-compose` to place them, draws the inter-block routing and the two body ties, and draws the schematic's capacitors as a stacked-MiM overlay whose plates connect to the routed nets (`_ldo_caps.py`, issue #461).
3. `klt drc ldo_core.gds --deck sky130` (curated deck)
4. `klayout -b -r sky130A_mr.drc` on the same `ldo_core.gds` (the PDK's official deck; FEOL/BEOL/offgrid on, floating-metal and seal off, mirroring `layout/bin/run-cap-rail-demo-flow.sh`), then `layout/bin/diagnose-official-drc.py` to attribute any markers

## Composed cell

- Cell name: `ldo_core`
- Block count: 53
- Placed bbox (um), before routing: {'x0': 0.5, 'y0': 0.0, 'x1': 442.86, 'y1': 166.60982558139534}
- MOS row: x 98.38 to 444.86 um (346.48 um), 101.42 um tall
- Routing channel: 26 met1 trunks on a 0.8um pitch below the row, 310 terminals landed
- Routed bounding rectangle (stdlib `_gds_area`, the area record's convention): 443.360 um x 189.770 um = **0.0841364272 mm^2** (PASS against < 0.1 mm^2; `reports/LATEST-AREA` is the area record of record)

### Function groups (x extent)

The MOS row is ordered every NMOS -> every PMOS, inside each span by function group, so a group that has both flavors (e.g. the error amplifier) occupies two x ranges rather than one contiguous block. The flavor split is load-bearing: the PMOS bodies are tied through one n-well drawn across the whole PMOS span, and `klt extract` decides a device's flavor by n-well containment. The resistor groups' x extents are the bank column left of the row and the straight strip above the rails.

| Group | Blocks | x0 (um) | x1 (um) | top y (um) |
| --- | --- | --- | --- | --- |
| bias_resistor | R_BIAS | 0.50 | 371.78 | 166.61 |
| feedback_divider | R_FB_A, R_FB_B, R_FB_C | 3.00 | 94.28 | 21.20 |
| compensation | R_CZ | 3.00 | 56.28 | 2.60 |
| bias_enable | M_BIASN1, M_ENN, M_BIASN2, M_BIASP1, M_ENP2, M_ENN2, M_ENP, M_ENP5, M_ENP3, M_ENP4 | 114.38 | 245.38 | 11.42 |
| error_amp | M_TAIL, M_IN1, M_IN2, M_MIR1, M_MIR2, M_MIR3, M_MIR4, M_MIRP1, M_MIRP2, M_IN2S | 129.94 | 280.22 | 41.42 |
| current_limit | M_SENSE, M_CLN1, M_CLN2, M_CLP, M_CLIM | 158.50 | 291.64 | 21.42 |
| soft_start | M_INVP, M_INVN, M_SSDIS, M_SSCHG | 166.78 | 306.42 | 3.42 |
| thermal_shutdown | M_TSPS, M_TSD1, M_TSD2, M_TSPR, M_TSR1, M_TSHUT, M_RCTAIL, M_RCN1, M_RCN2, M_RCD1, M_RCD2, M_RCC1, M_RCC2, M_RCEA, M_RCEB, M_RCOP, M_RCOS, M_RCEO | 174.06 | 353.96 | 81.42 |
| output_pass | M_PASS | 355.96 | 442.86 | 101.42 |

### Devices drawn as parallel unit arrays

| Device | W_total (um) | Units | Unit W (um) |
| --- | --- | --- | --- |
| `M_PASS` | 5000 | 50 | 100 |

A device wider than 100.0um is drawn as that many equal parallel unit devices with their terminals strapped, rather than as one enormous single-finger device. `klt lvs`'s `options.combine_devices` folds them back into one device of the summed width for the compare.

### Resistors: folded bank and straight strip (issue #461)

| Resistor | Schematic L (um) | Segments | Segment L (um) | Placement |
| --- | --- | --- | --- | --- |
| `R_CZ` | 52 | 1 | 52 | bank block, x 3.00..56.28, y 0.00..2.60 |
| `R_FB_A` | 180 | 2 | 90 | bank block, x 3.00..94.28, y 16.00..21.20 |
| `R_FB_B` | 180 | 2 | 90 | bank block, x 3.00..94.28, y 3.60..8.80 |
| `R_FB_C` | 180 | 2 | 90 | bank block, x 3.00..94.28, y 9.80..15.00 |
| `R_BIAS` | 370 | 1 | 370 | straight strip, x 0.50..371.78, y 164.01..166.61 |

A folded resistor's segment lengths sum to the schematic `L` exactly and each keeps the schematic `W`; the segment count is the one the folded-resistor qualification record (`layout/folded-res-qual/pvt-reports/``20261017-031511-76e0ba72`) found EQUIVALENT. The series joints are li1 straps; a chain end whose straight drop would cross a block below it jogs into a lane beside the bank. `R_BIAS` is one straight body (DR-013) laid above the rails, its load-current end descending onto the VIN band and its other end dropping on met1 down the core's left edge. The li1 resistance of the lane drops and the coupling of the overlay above the bank are not measured by this record.

### Voltage-domain marking

Every MOS block is drawn inside the sky130 voltage-domain marker its own schematic model implies (issue #142), so `klt extract --pdk` binds the model the schematic actually instantiates instead of defaulting to the 1.8V core flavour:

| `voltage_flavor` | Marker layer | MOS blocks |
| --- | --- | --- |
| `hvi` | 75/20 | 48 |

DRC neutrality is measured here, not assumed: the marker layer(s) ['75/20'] appear in this record's own `drc.json` coverage under `layers_in_stream_without_rules` -- i.e. the geometry is really in the stream, and no rule in the curated sky130 deck reads it, so every rule kept applying its general-case threshold. The verdict above (`clean`, violation_count=0) is the authority.

## Results

| Stage | Status | Detail |
| --- | --- | --- |
| DRC, curated deck (`klt drc --deck sky130`) | clean | violation_count=0 |
| DRC, official deck (`sky130A_mr.drc`) | clean | 0 markers across 244 declared rule categories |

The two decks are separate gates and neither substitutes for the other: the curated deck is a hand-transcribed subset that is clean on this layout, while the PDK's own deck is the authority a tapeout would be checked against.

DRC coverage: layers_checked=['64/20', '65/20', '65/44', '66/20', '66/44', '67/20', '67/44', '68/20', '68/44', '69/20', '69/44', '70/20', '70/44', '71/20', '71/44', '72/20', '75/20', '79/20', '89/44', '93/44', '94/20', '95/20', '97/44'], rules_skipped=36.

## Capacitors: stacked-MiM overlay (issue #461)

Every schematic capacitor is drawn as a parallel array of stacked sky130 MiM units (`cap_mim_m3_1` under `cap_mim_m3_2`, the #254 demonstrator's structure), sized so the deck's extraction law reproduces the schematic value, and connected: the outer plates through via stacks onto a rail tail or a met2 column, the inner plate through a met2 column onto the net's met1 trunk. met3 is used outside a plate only in the pass-device rail column.

| Capacitor | Nets (outer / inner) | Array | Unit (um) | Planned (F) | Schematic (F) | Error | Block (um) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `C_COMP` | VOUT / EA_CZ | 5x9 | 28.68 | 1.500193e-10 | 1.500000e-10 | +0.0129% | x 64.72..339.84, y -22.15..127.05 |
| `C_SS` | 0 / SS | 2x2 | 24.81 | 9.999422e-12 | 1.000000e-11 | -0.0058% | x 1.00..59.22, y 22.20..74.02 |
| `C_CL` | VIN / CL_CMP | 1x1 | 15.625 | 1.000313e-12 | 1.000000e-12 | +0.0313% | x 1.00..24.02, y 137.78..154.40 |
| `C_TS` | VIN / TS_CMP | 1x1 | 15.625 | 1.000313e-12 | 1.000000e-12 | +0.0313% | x 27.02..50.05, y 137.78..154.40 |

- Overlay blocks: 4, 44830 um^2 (MiM footprint 39965 um^2); largest sizing error 0.0313% (grid rounding).
- met3 keep-out (pass-device rail column): x 354.12..442.9, y 101.72..163.01 um.
- Plate landings (x um): 0 -> 2.60; CL_CMP -> 23.67; EA_CZ -> 339.49; SS -> 58.87; TS_CMP -> 49.70; VIN -> 4.70, 30.73; VOUT -> 97.90, 127.78, 157.66, 187.54, 217.42, 277.18, 307.06
- `C_COMP` contacts the VOUT tail at 7 of its 8 column gaps (a gap whose met2 pad would touch a VIN sense riser under the plate is skipped).

Not established by this record: coupling between the plates and the routing under them (the extractor models adjacent levels only), the antenna behaviour of the large plates, and any electrical effect of the overlay -- the loop is not requalified here. The LVS record compares each capacitor's value to the schematic's within 0.1 %.

## Provenance

- Record ID: `20261215-204213-e1483423`
- `klt` version: `klt 0.7.1.dev2457+gdc136150a49e` (pinned commit, see `layout/requirements.txt`)
- KLayout engine version: `0.30.14`
- Official deck: `sky130A_mr.drc` sha256 `caf4a6b08cb12f78d6bb2d120737424c786b3bae8d6489234b9b269e91107bfc` from the resolved PDK; switches `feol=true beol=true offgrid=true floating_met=false seal=false`; `klayout -v`: `KLayout 0.30.12`
- PDK: `sky130A`, `open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`
- PDK pin cross-check: compare `version` above against `sim/pdk.json`'s `open_pdks_commit` -- this flow does not itself enforce the pin (unlike `sim/bin/corner-run.py`), consistent with `layout/README.md`'s trivial-cell flow.
- Schematic freshness: `design/ldo_3v3in_1v8out.sch` as of commit `cf790e5e` (see `design/README.md`'s own Freshness note). This record's device set was read from that schematic at run time, not from a table.
- Repo state: `e14834230d82006b2a18d1f703a75ac872f62b3a` on `feature/issue-461` (dirty)

## Links

- [`floorplan.json`](floorplan.json) -- resolved placement, per-device sizing, and the routed net table
- [`compose.request.json`](compose.request.json), [`compose.json`](compose.json)
- [`ldo_core.gds`](ldo_core.gds) -- the routed layout
- [`ldo_core.placed.gds`](ldo_core.placed.gds) -- `klt gen-compose`'s own output, before this flow's routing was drawn
- [`drc.json`](drc.json) -- curated-deck envelope
- [`mr-drc.lyrdb`](mr-drc.lyrdb), [`mr-drc.run.json`](mr-drc.run.json) -- the official deck's report database and the run record (deck sha256, switches, exit status)
- [`official-drc-diagnosis.json`](official-drc-diagnosis.json) -- per-family attribution measured from this record's `ldo_core.gds`
- `gen.<device>.json` / `<device>.gds` -- per-device `klt gen` report and standalone cell, one pair per schematic device
- [`report.md`](report.md) -- `klt report --format github-summary` rendering of `drc.json`

