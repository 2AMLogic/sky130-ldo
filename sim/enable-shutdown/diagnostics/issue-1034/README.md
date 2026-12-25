# Disabled operating points (#1034)

All nine failing logs in [record 20261124-042548-d0bee518](../../records/20261124-042548-d0bee518.md)
reproduced byte for byte. Adding only the shutdown seed cleared all nine
diagnostics and passed all eight measurement checks at each point. These
local probes leave the 45-corner batch verdict to the campaign runner.

## Which analysis raised the diagnostic?

From the repo root, run `python3 sim/enable-shutdown/diagnostics/issue-1034/replay.py`.
It combines the [archived circuit](../issue-755/local/deck.spice) with
[klt's control block](../issue-755/remote/corner.cir), verifies the three
request netlists and nine unseeded engine logs against the [manifest SHA-256
digests](../../../../manifests/artifacts/enable-shutdown-20261124-042548-d0bee518.manifest.json),
then repeats each solve with the seed. Read the `klt_step_begin` index
(0–3) in the interleaved log. The plot names are offset by one for DC,
so the first `op` ends with `klt_step_end 1 op2`.

| Corner | Diagnostic | Adapter steps |
|---|---|---|
| `ff_-40c_2.97v` | singular matrix at the `xm_rcn1` drain | `tran1` initial point, `op1` |
| `fs_-40c_3.63v` | singular matrix at `xldo.ea_cz` | `tran1` initial point, `op1` |
| `fs_27c_3.30v` | singular matrix at `xldo.ea_cz` | `tran1` initial point, `op1` |
| `sf_27c_3.63v` | singular matrix at `xldo.ea_cz` | `tran1` initial point, `op1` |
| `tt_-40c_3.63v` | `out of range for ^` in `b.xldo.xr_fb_b.brbody` | `tran1` initial point, `op1` |
| `fs_-40c_3.30v` | `out of range for ^` in `b.xldo.xr_fb_a.brbody` | `tran1` initial point, `op1` |
| `fs_27c_2.97v` | `out of range for ^` in `b.xldo.xr_cz.brbody` | `tran1` initial point, `op1` |
| `tt_125c_3.30v` | `Dynamic gmin stepping failed` | `op3` only |
| `sf_125c_3.63v` | `Dynamic gmin stepping failed` | `op3` only |

## Choice of seed

EN is low at every operating point. M_ENP through M_ENP5 pull EA_OUT,
BIASP, CL_CMP, TS_CMP and PB to VIN. In an unseeded TT / 27 °C / 3.30 V
probe these five nodes were within 0.1 µV of VIN across all three DC
points. Seeding EA_OUT alone left the historical SF / 125 °C / 3.63 V
`op3` diagnostic. Adding BIASP still left the TT / 125 °C / 3.30 V
`op3` diagnostic. The five-clamp `.nodeset` gives Newton a supply-relative
guess for the [disabled branch](../../../docs/initial-condition-contract.md).
VOUT, FB and N_FBB are left unseeded. The output is free in `tran1` and
`op1`, grounded in `op2` and held at 1.8 V in `op3`.

## Controls on the current schematic

2026-12-25, DUT at `5a21945f` with the DR-013 bias, xschem 3.4.7,
ngspice 47, KLU via `sim/spiceinit`, sky130A `f6eeac7d` per
[`sim/pdk.json`](../../../pdk.json). The same nine PVT points plus the
three clean controls below passed **12/12** with the seed. Without it,
four failed on this DUT. `sf_27c_3.63v` and `fs_-40c_3.30v` raised
`out of range for ^`, `fs_-40c_3.63v` raised `singular matrix` at
`xldo.ea_cz`, and `sf_125c_3.63v` raised `Dynamic gmin stepping failed`.

The three controls passed with and without the card. Cells show
**unseeded → seeded**, with a single value for equality at ngspice print
precision. Absolute comparison tolerances were 1 pA (0.000001 µA) and
1 µV. The largest current difference was 0.0302 pA. All voltages matched.

| Measurement | `tt_27c_3.30v` | `ss_-40c_2.97v` | `ff_125c_3.63v` |
|---|---|---|---|
| `iq_shutdown_static_ua` | 0.0002839662 → 0.0002839964 | 0.000224646 | 0.08645003 → 0.08645004 |
| `iq_shutdown_after_edge_ua` | 0.0008159998 → 0.0008160152 | 0.0007489380 → 0.0007489381 | 0.03854589 |
| `iq_shutdown_after_edge_mean_ua` | 0.0002802523 | 0.0002270453 → 0.0002270454 | 0.03789364 |
| `leak_vin_vout_ua` | 0.0001781908 | 0.0001485003 | 0.1032853 |
| `vout_pre_disable_v` | 1.813409 | 1.809619 | 1.819720 |
| `vout_hold_2ms_v` | 1.812208 | 1.808432 | 1.818609 |
| `vout_disabled_static_v` | 0.0005562568 | 0.0004635851 | 0.2462426 |
| `ivout_held_1v8_ua` | 0.5766034 | 0.5766276 | 0.5462075 |

**Negative control.** Adding `v(VOUT)=1.8` to the guess returned all eight
measurements within the same tolerances at all three controls, with no
solver diagnostic. At TT the first transient sample and free `op1` both
returned 0.0005562568 V in all three variants. The forced `op3` cannot
demonstrate release because its source already holds VOUT at 1.8 V.

To repeat the controls, run the following from the repository root.

```sh
python3 sim/bin/corner-run.py sim/enable-shutdown --quick --no-write \
    --subset-reason "Check disabled DC seed at previously clean PVT points"
```

In the printed scratch directory, use the generated `*.deck.spice` files
and the accompanying `.spiceinit`. Make two scratch copies per deck, deleting
the `.nodeset` line in one and appending ` v(VOUT)=1.8` to that line in the
other. To witness the first sample insert `print v(vout)[0]` immediately
after `tran 5u 4.5m`. Run `ngspice -b -o <log> <deck>` there for each variant.
Compare the eight `meas_` lines and check the entire log for solver diagnostics.
