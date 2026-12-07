# LDO core area budget, issue #968 high-VIN Iq bias candidate: 20261207-study-968

Issue #968 (DR-013). **Geometric estimate only** -- no DRC/LVS/PEX on a full core with capacitors. Method of `layout/bin/ldo-area-budget-dr013.py` (#467; not edited): same #459 inputs, `R_BIAS` charged the full-width strip. The ratified Area row (< 0.1 mm^2, strict) is unchanged and is not claimed met by a layout.

## Candidate

- `R_BIAS`: res_xhigh_po W=0.35 L=370 (single straight body, no fold); body 2729 kohm = 2.237 x the DR-013 body (1220 kohm at W=0.42 L=211) in the executed model: 2 x (the 1:2 mirror) x 1.118 (aimed at the ff / 125 C hot shift; the model's width-crowding term makes W=0.35 about 8.5 % more resistive per length than the plain sheet ratio).
- M_BIASN2 = two unit copies of M_BIASN1 (mult=2): one added 4 x 1 um unit device, about 20 um^2 with its S/D areas and spacing (0.02 % of the rectangle), not in the #459 floorplan.
- Body 371.28 um wide against the 439.48 um core width (68.20 um spare): one straight body, no fold.
- Charged to the budget as a full-width strip of height 2.88 um + 2 um gap = 2145 um^2 (upper bound: full-width strip at the #459 N=4 strip height (W=0.42 geometry; W=0.35 is no taller)).
- N/A: one segment, nothing to fold; #263 M1/M2/joint criteria compare folded vs unsplit.
- Rectangle before capacitors: 439.48 x 184.17 um = **83084 um^2 (0.0831 mm^2)**.

## Result

| scenario | cap block um^2 | fills overlay | total mm^2 | margin | < 0.1? |
|---|---|---|---|---|---|
| `caps_overlay_stacked_4fF_drawn` | 44830 | 58% | 0.0831 | 16.9% | yes |
| `caps_overlay_nominal_4fF` | 45431 | 58% | 0.0831 | 16.9% | yes |
| `caps_overlay_single_2fF_drawn_counterfactual` | 89038 | 114% | 0.0944 | 5.6% | yes |
| `caps_overlay_single_2fF_nominal` | 90862 | 117% | 0.0962 | 3.8% | yes |

**`< 0.1 mm^2` without a fold waiver: YES** -- the worst scenario (`caps_overlay_single_2fF_nominal`) is 0.0962 mm^2, 3.8% under the limit, and `R_BIAS` is one straight body, so no #263 fold gate applies.

Reference (#459, N=4 fold, not qualified): 0.08308 mm^2 stacked; straight `res_high_po` floor 0.27649 mm^2.

## Not established

- A drawn full core with capacitors (DRC/LVS/PEX); MiM-over-MOS coupling; the real straight-body routing.
- W=0.35 um on `res_xhigh_po` is the PDK's minimum rule width (it ships `sky130_fd_pr__res_xhigh_po_0p35`) but is not DRC-checked for this device here; the #467 note that W=0.42 was not DRC-checked applies equally.
- The area figure equals #459's and #467's because `R_BIAS` is charged the same full-width strip; the candidate removes the fold qualification dependency, it does not shrink the rectangle.

## Reproduce

```bash
python3 layout/bin/ldo-area-budget-dr013-968.py --record-id 20261207-study-968
```
