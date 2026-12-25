# LDO core area record: 20261215-204251-e1483423

Measures the routed `ldo_core` layout against the ratified Area row (`spec/target-spec.md`: < 0.1 mm^2 total core area, pass FET included, excluding pads and sealring), issue #236. The target is unchanged; this record reports where the current layout stands against it.

## Overall verdict: PASS

- Core footprint: 443.360 um x 189.770 um = 84136.4 um^2 = **0.084136 mm^2**
- Limit: 0.1 mm^2, strict (`area < limit` passes; exactly the limit fails)
- Ratio to limit: 0.84x

## Measured artifact (content-pinned)

- Routed GDS: `layout/ldo-core/reports/20261215-204213-e1483423/ldo_core.gds` (layout record `20261215-204213-e1483423`, the `LATEST` layout record when this was minted)
- SHA-256: `17a62621c095ebb70c78a8b8e9a1fa830d0efb11f75ff8e8b6f6c4ed0c3a4ba9`
- Cell: `ldo_core`; database unit 0.001 um (from the stream's UNITS record)
- Bounding box (um): (0.500, -23.160) to (443.860, 166.610)

## Geometry convention

Top-cell flattened bounding rectangle over all layers/datatypes (hierarchy, SREF/AREF transforms and path widths included; TEXT and NODE excluded); area = width x height in um^2 converted to mm^2 from the stream's own UNITS record; PASS iff area < 0.1 mm^2 (strict).

Details: the whole instantiated hierarchy counts (routing, rails, taps, well and marker layers, and the pass device); a bounding rectangle is conservative because it charges empty corners and the routing channel to the block; TEXT labels are excluded; PATH shapes grow by half their width; a non-Manhattan transform can only over-count. The core cell contains no pads or sealring, so nothing further is carved out for the row's exclusion clause. This is a measurement of the current routed layout, not a statement about what a compacted floorplan could reach -- compaction is a separate task.

## Independent cross-check

`{"tool": "klt 0.7.1.dev2457+gdc136150a49e", "command": "klt stats <gds> --format json", "bbox_width_um": "443.36", "bbox_height_um": "189.77", "status": "agrees", "tolerance_um": "0.002"}`

## Coverage limitations (issue #318)

floorplan.json lists no undrawn schematic elements: the footprint includes the 4 schematic capacitor(s) (C_COMP, C_SS, C_CL, C_TS) as a MiM overlay. Electrical requalification with the overlay's parasitics is not part of an area record.

- Drawn inventory (from `layout/ldo-core/reports/20261215-204213-e1483423/floorplan.json`): 48 MOS + 5 resistor blocks (53 blocks)
- Widest MOS (the pass device): `M_PASS` W_total 5000.0 um drawn as 50 x 100.0 um parallel units, L 0.5 um
- Capacitors drawn as a MiM overlay (unit side um, planned / schematic value): `C_COMP` 5x9 x 28.68 um, 1.500193e-10 / 1.500000e-10 F; `C_SS` 2x2 x 24.81 um, 9.999422e-12 / 1.000000e-11 F; `C_CL` 1x1 x 15.625 um, 1.000313e-12 / 1.000000e-12 F; `C_TS` 1x1 x 15.625 um, 1.000313e-12 / 1.000000e-12 F
- Official-deck DRC for this exact layout record (`layout/ldo-core/reports/20261215-204213-e1483423/record.md`): clean -- 0 markers across 244 declared rule categories
- LVS: `LATEST-LVS` record `20261215-204244-e1483423` (status `match`) extracted these exact GDS bytes (layout record `20261215-204213-e1483423`)
- Standalone capacitor/rail demonstrator, cited separately: [`layout/cap-rail-demo/reports/20261123-201859-6f2a9f2e/record.md`](../../../../layout/cap-rail-demo/reports/20261123-201859-6f2a9f2e/record.md) -- standalone MiM-capacitor + supply-rail overlay; no MOS device, resistor or signal route drawn. Its results are about that demonstrator only and do not certify this core.

## Freshness

`measurements/build_characterization_report.py` compares this record's GDS SHA-256 with the current routed GDS named by `layout/ldo-core/reports/LATEST`. A re-routed layout makes this record STALE until a new area record is minted (this one is never edited).

## Reproduce

```bash
python3 layout/bin/render-ldo-area-record.py --gds layout/ldo-core/reports/20261215-204213-e1483423/ldo_core.gds
```

Provenance: repo state `e14834230d82006b2a18d1f703a75ac872f62b3a`.
