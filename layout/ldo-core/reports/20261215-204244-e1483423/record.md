# LDO core LVS record: 20261215-204244-e1483423

`klt extract` + `klt lvs` against the LDO core layout (issue #17's driver), comparing the netlist `klt extract` read from `layout/ldo-core/reports/20261215-204213-e1483423/ldo_core.gds` against a reference netlist mechanically translated from `design/ldo_3v3in_1v8out.sch`'s own xschem netlist by `layout/bin/gen-ldo-reference-netlist.py`. Both sides are derived from that one netlist -- the layout's device set comes from it too (`layout/bin/gen-ldo-blocks.py`, issue #33) -- so neither side can silently describe a different circuit than the schematic.

## Overall verdict: MATCH

- [x] `klt lvs` reports `status: match`
- [x] no `device.parameter_tolerated` entry on a non-capacitor class (0 found) -- the 0.1 % tolerance scopes the grid-sized MiM capacitors only
- [x] negative control: C_COMP perturbed by 2 % reports `mismatch` (must be `mismatch`)

## Flow

1. `klt netlist -o <file.spice> --rcfile sim/xschemrc design/ldo_3v3in_1v8out.sch` -- headless netlist, same invocation `design/README.md`'s "Validating this schematic" section documents.
2. `layout/bin/gen-ldo-reference-netlist.py` translates that netlist into an LVS reference (MOS model names -> `klt extract`'s generic `nfet`/`pfet` classes, `W_total = W * mult`; each resistor's expected `R`/`A`/`P` computed from its drawn geometry using `klt`'s own deck constants; capacitors stated as the layout draws them -- each capacitor is drawn as stacked parallel MiM units and is stated in the reference as one element per sky130 MiM class at half the schematic value).
3. `klt extract ldo_core.gds --deck sky130 --top ldo_core --pins ...` (the schematic's own four ports; every other labelled net stays an internal node).
4. `klt lvs` (`layout.netlist`: the extracted netlist vs. the translated reference), with `options.combine_devices`, `layout.declared_pins`, `reference.device_bulk` and `options.parameter_tolerance` -- see `run-ldo-lvs-flow.sh`'s header for what each one reconciles and why. Every one of them is disclosed as its own `warning` entry in `lvs.json`.

## Results

| Stage | Status | Detail |
| --- | --- | --- |
| Extract | extracted | device_count=207, net_count=31, pin_count=4, device_counts={'nfet': 19, 'pfet': 78, 'res_xhigh_po': 8, 'sky130_fd_pr__model__cap_mim': 51, 'sky130_fd_pr__model__cap_mim_m4': 51} |
| LVS negative control (C_COMP +2 %) | mismatch | mismatch_count=12, category_counts={'device.bulk_reconciled': 1, 'device.geometry_not_compared': 3, 'device.parameter_tolerated': 6, 'device.property': 2} |

### Capacitor compare

| Class | Layout devices | Reference devices | Compared | Max tolerated C error |
| --- | --- | --- | --- | --- |
| `sky130_fd_pr__model__cap_mim` | 4 | 4 | C | 0.0312% |
| `sky130_fd_pr__model__cap_mim_m4` | 4 | 4 | C | 0.0312% |

The capacitors are the only class compared to a tolerance: their plates are sized on the 0.005 um grid, so the drawn value reproduces the schematic value to within 0.04 %. Every other class compared exactly.

| LVS | match | mismatch_count=12, category_counts={'device.bulk_reconciled': 1, 'device.geometry_not_compared': 3, 'device.parameter_tolerated': 8}, nets(layout/reference/matched)={'layout': 27, 'reference': 27, 'matched': 27}, devices(layout/reference/matched)={'layout': 59, 'reference': 59, 'matched': 59}, pins(layout/reference/matched)={'layout': 4, 'reference': 4, 'matched': 4} |

## Disclosed warnings (non-blocking)

- `device.bulk_reconciled` -- request.reference.device_bulk reconciled reference device class 'RES_XHIGH_PO' with the layout side: a 'W' terminal was added to the reference class (layout: ['A', 'B', 'W'], reference was: ['A', 'B']) and tied to reference net '0' on 4 device instance(s), an existing reference net -- that terminal's connectivity was asserted by the request, not read from the reference netlist, so this dimension of the compare is not independently verified (see docs/cli/lvs.md, 'device.bulk_reconciled')
- `device.geometry_not_compared` -- device class 'res_xhigh_po' is a resistor class, whose ['A', 'L', 'P', 'W'] parameter(s) KLayout declares *secondary*: kdb.NetlistComparer compares primary parameters only, so none of them took part in this compare and each is NOT verified -- this resistor's geometry could differ between the two sides by any amount and this run would still report 'match'. The compared parameter(s) were ['R']. Name them in options.compare_parameters to compare them (see docs/cli/lvs.md, 'device.geometry_not_compared')
- `device.geometry_not_compared` -- device class 'sky130_fd_pr__model__cap_mim' is a capacitor class, whose ['A', 'P'] parameter(s) KLayout declares *secondary*: kdb.NetlistComparer compares primary parameters only, so none of them took part in this compare and each is NOT verified -- this capacitor's geometry could differ between the two sides by any amount and this run would still report 'match'. The compared parameter(s) were ['C']. Name them in options.compare_parameters to compare them (see docs/cli/lvs.md, 'device.geometry_not_compared')
- `device.geometry_not_compared` -- device class 'sky130_fd_pr__model__cap_mim_m4' is a capacitor class, whose ['A', 'P'] parameter(s) KLayout declares *secondary*: kdb.NetlistComparer compares primary parameters only, so none of them took part in this compare and each is NOT verified -- this capacitor's geometry could differ between the two sides by any amount and this run would still report 'match'. The compared parameter(s) were ['C']. Name them in options.compare_parameters to compare them (see docs/cli/lvs.md, 'device.geometry_not_compared')
- `device.parameter_tolerated` -- matched device parameter 'c' differs by 0.005776%, within the requested options.parameter_tolerance -- the reference value was snapped to the layout value for the comparison, so this dimension of the compare was verified only to that tolerance, not exactly (see docs/cli/lvs.md, 'device.parameter_tolerated')
- `device.parameter_tolerated` -- matched device parameter 'c' differs by 0.03124%, within the requested options.parameter_tolerance -- the reference value was snapped to the layout value for the comparison, so this dimension of the compare was verified only to that tolerance, not exactly (see docs/cli/lvs.md, 'device.parameter_tolerated')
- `device.parameter_tolerated` -- matched device parameter 'c' differs by 0.03124%, within the requested options.parameter_tolerance -- the reference value was snapped to the layout value for the comparison, so this dimension of the compare was verified only to that tolerance, not exactly (see docs/cli/lvs.md, 'device.parameter_tolerated')
- `device.parameter_tolerated` -- matched device parameter 'c' differs by 0.01289%, within the requested options.parameter_tolerance -- the reference value was snapped to the layout value for the comparison, so this dimension of the compare was verified only to that tolerance, not exactly (see docs/cli/lvs.md, 'device.parameter_tolerated')
- `device.parameter_tolerated` -- matched device parameter 'c' differs by 0.005776%, within the requested options.parameter_tolerance -- the reference value was snapped to the layout value for the comparison, so this dimension of the compare was verified only to that tolerance, not exactly (see docs/cli/lvs.md, 'device.parameter_tolerated')
- `device.parameter_tolerated` -- matched device parameter 'c' differs by 0.03124%, within the requested options.parameter_tolerance -- the reference value was snapped to the layout value for the comparison, so this dimension of the compare was verified only to that tolerance, not exactly (see docs/cli/lvs.md, 'device.parameter_tolerated')
- `device.parameter_tolerated` -- matched device parameter 'c' differs by 0.03124%, within the requested options.parameter_tolerance -- the reference value was snapped to the layout value for the comparison, so this dimension of the compare was verified only to that tolerance, not exactly (see docs/cli/lvs.md, 'device.parameter_tolerated')
- `device.parameter_tolerated` -- matched device parameter 'c' differs by 0.01289%, within the requested options.parameter_tolerance -- the reference value was snapped to the layout value for the comparison, so this dimension of the compare was verified only to that tolerance, not exactly (see docs/cli/lvs.md, 'device.parameter_tolerated')

A `warning` entry never changes `status`; each one records a dimension this compare could not verify structurally, or a request-level reconciliation it was given. Read them alongside the verdict, not instead of it.

## Provenance

- Record ID: `20261215-204244-e1483423`
- `klt` version: `klt 0.7.1.dev2457+gdc136150a49e` (pinned commit, see `layout/requirements.txt`)
- KLayout engine version: `0.30.14`
- PDK: `sky130A`, `open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`
- PDK pin cross-check: compare `version` above against `sim/pdk.json`'s `open_pdks_commit` -- this flow does not itself enforce the pin, consistent with `layout/README.md`'s trivial-cell flow.
- Schematic freshness: `design/ldo_3v3in_1v8out.sch` as of commit `cf790e5e`.
- Layout freshness: `layout/ldo-core/` as of commit `e1483423`; GDS taken from layout record `20261215-204213-e1483423`.
- Repo state: `e14834230d82006b2a18d1f703a75ac872f62b3a` on `feature/issue-461` (dirty)

## Links

- [`ldo_core.gds`](ldo_core.gds) -- copy of the layout record's composed GDS
- [`xschem_out/ldo_3v3in_1v8out.spice`](xschem_out/ldo_3v3in_1v8out.spice) -- headless schematic netlist
- [`reference.spice`](reference.spice) -- translated LVS reference
- [`extract.json`](extract.json), [`ldo_core.extract.spice`](ldo_core.extract.spice)
- [`lvs.request.json`](lvs.request.json), [`lvs.json`](lvs.json)
- [`reference.neg-cap.spice`](reference.neg-cap.spice), [`lvs-neg-cap.request.json`](lvs-neg-cap.request.json), [`lvs-neg-cap.json`](lvs-neg-cap.json) -- the capacitor negative control
- [`report.md`](report.md) -- `klt report --format github-summary` rendering of `lvs.json`

