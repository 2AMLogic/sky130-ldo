# Issue #1069: Stability and Load transient refresh on the schematic of record

Follows [the PSRR and current-limit refresh](issue-1069-psrr-current-limit-refresh.md).
Both records run the full 45-corner matrix on `design/ldo_3v3in_1v8out.sch` with
open_pdks `f6eeac7d`, ngspice 47 and xschem 3.4.7. Bounds and grading rules are
unchanged. Both rows stay **FAIL**, 0/45 corners PASS.

**Startup** was refreshed later; see [its comparison](issue-1069-startup-refresh.md).

## Stability: `20261124-152314-4ddb44da` -> `20261230-053118-671ea42b`

45 corners x 18 legs (810). The prior record ran one corner (tt / 27 degC /
3.30 V) on the same PDK, so deltas are given only there.

- All 810 seeded operating points are inside 1.62-1.98 V
  (1.798344 to 1.817998 V). None is missing.
- Solver diagnostics (`Dynamic gmin stepping failed`) make these corners
  non-passing on all 18 legs: `tt_-40c_3.30v`, `ff_-40c_2.97v`,
  `ff_-40c_3.30v`, `sf_-40c_3.30v`, `fs_-40c_3.30v`, `fs_125c_3.63v`. klt
  reports the diagnostic per request (supply and ESR group), so it is not
  attributed to a single leg.
- Missing margin crossing: `gm_c47_esr500m_1ma_db` at all 45 corners
  ("measurement not found in AC-grid results"). Non-passing.

Bounds: PM >= 45 deg, GM >= 10 dB. PM in deg, GM in dB. "Worst valid" excludes
the six diagnostic corners. "Fails" counts bound and missing-value failures over all 45. No gain margin is below its
bound; the only gain-margin failures are the missing crossings. Legs without an
ESR tag are 10 mOhm.

| Metric | Worst valid | Corner | Fails | tt/27/3.30 new | old | change |
| --- | --- | --- | --- | --- | --- | --- |
| `pm_c033_50ma_deg` | 33.25 | `sf_-40c_3.63v` | 28/45 | 41.95 | 40.48 | 1.47 |
| `gm_c033_50ma_db` | 15.86 | `sf_-40c_3.63v` | 0/45 | 17.81 | 17.51 | 0.29 |
| `pm_c033_1ma_deg` | 75.96 | `sf_-40c_3.63v` | 0/45 | 83.91 | 82.60 | 1.32 |
| `gm_c033_1ma_db` | 26.44 | `sf_-40c_3.63v` | 0/45 | 28.52 | 28.21 | 0.31 |
| `pm_c033_0ma_deg` | 14.87 | `ss_-40c_2.97v` | 33/45 | 18.96 | 19.66 | -0.69 |
| `gm_c033_0ma_db` | 66.92 | `sf_-40c_3.63v` | 0/45 | 68.68 | 68.57 | 0.10 |
| `pm_c47_50ma_deg` | 76.34 | `sf_-40c_3.63v` | 0/45 | 84.57 | 83.26 | 1.32 |
| `gm_c47_50ma_db` | 28.60 | `sf_-40c_3.63v` | 0/45 | 30.50 | 30.23 | 0.27 |
| `pm_c47_1ma_deg` | 44.80 | `fs_125c_2.97v` | 3/45 | 51.23 | 51.86 | -0.63 |
| `gm_c47_1ma_db` | 40.07 | `sf_-40c_3.63v` | 0/45 | 42.34 | 42.03 | 0.31 |
| `pm_c47_0ma_deg` | 36.22 | `ss_-40c_2.97v` | 14/45 | 51.38 | 53.12 | -1.74 |
| `gm_c47_0ma_db` | 71.64 | `sf_125c_3.63v` | 0/45 | 72.43 | 72.36 | 0.07 |
| `pm_c033_esr500m_50ma_deg` | 47.28 | `sf_-40c_3.63v` | 0/45 | 53.92 | 52.64 | 1.29 |
| `gm_c033_esr500m_50ma_db` | 26.89 | `sf_-40c_3.63v` | 0/45 | 27.60 | 27.43 | 0.17 |
| `pm_c033_esr500m_1ma_deg` | 78.71 | `sf_-40c_3.63v` | 0/45 | 85.75 | 84.54 | 1.21 |
| `gm_c033_esr500m_1ma_db` | 31.22 | `sf_-40c_3.63v` | 0/45 | 32.66 | 32.40 | 0.26 |
| `pm_c033_esr500m_0ma_deg` | 14.88 | `ss_-40c_2.97v` | 33/45 | 18.98 | 19.67 | -0.70 |
| `gm_c033_esr500m_0ma_db` | 67.47 | `sf_-40c_3.63v` | 0/45 | 69.11 | 68.98 | 0.14 |
| `pm_c47_esr500m_50ma_deg` | 101.20 | `ss_125c_3.63v` | 0/45 | 102.55 | 102.31 | 0.24 |
| `gm_c47_esr500m_50ma_db` | 49.02 | `ss_-40c_3.30v` | 0/45 | 56.68 | 50.68 | 6.00 |
| `pm_c47_esr500m_1ma_deg` | 46.57 | `fs_125c_2.97v` | 0/45 | 53.64 | 54.37 | -0.73 |
| `gm_c47_esr500m_1ma_db` | n/a | n/a | 45/45 | n/a | n/a | n/a |
| `pm_c47_esr500m_0ma_deg` | 36.28 | `ss_-40c_2.97v` | 14/45 | 51.43 | 53.17 | -1.74 |
| `gm_c47_esr500m_0ma_db` | 72.63 | `sf_125c_3.63v` | 0/45 | 73.71 | 73.57 | 0.14 |
| `pm_c47_esr0_50ma_deg` | 75.69 | `sf_-40c_3.63v` | 0/45 | 84.15 | 82.81 | 1.34 |
| `gm_c47_esr0_50ma_db` | 27.37 | `sf_-40c_3.63v` | 0/45 | 29.46 | 29.14 | 0.32 |
| `pm_c47_esr0_1ma_deg` | 44.76 | `fs_125c_2.97v` | 3/45 | 51.18 | 51.81 | -0.63 |
| `gm_c47_esr0_1ma_db` | 39.60 | `sf_-40c_3.63v` | 0/45 | 41.88 | 41.56 | 0.32 |
| `pm_c47_esr0_0ma_deg` | 36.22 | `ss_-40c_2.97v` | 14/45 | 51.38 | 53.12 | -1.74 |
| `gm_c47_esr0_0ma_db` | 71.62 | `sf_125c_3.63v` | 0/45 | 72.41 | 72.33 | 0.08 |
| `pm_c033_esr0_0ma_deg` | 14.86 | `ss_-40c_2.97v` | 33/45 | 18.96 | 19.66 | -0.69 |
| `gm_c033_esr0_0ma_db` | 66.90 | `sf_-40c_3.63v` | 0/45 | 68.67 | 68.56 | 0.11 |
| `pm_c033_esr0_1ma_deg` | 75.90 | `sf_-40c_3.63v` | 0/45 | 83.88 | 82.56 | 1.32 |
| `gm_c033_esr0_1ma_db` | 26.34 | `sf_-40c_3.63v` | 0/45 | 28.44 | 28.13 | 0.31 |
| `pm_c033_esr0_50ma_deg` | 32.94 | `sf_-40c_3.63v` | 30/45 | 41.69 | 40.21 | 1.48 |
| `gm_c033_esr0_50ma_db` | 15.60 | `sf_-40c_3.63v` | 0/45 | 17.59 | 17.29 | 0.30 |

## Load transient: `20261121-173321-7fd5183b` -> `20261230-065849-bbc009b2`

45 corners x 6 legs (270), each with both step directions ("rise" is 1 -> 50 mA,
"fall" is 50 -> 1 mA). The prior record used open_pdks `c6d73a35`, so every
delta mixes the schematic change with the PDK change.

No solver diagnostic and no missing value. The pre-step baseline gate passes on
all 270 legs. Declared conditions passing: 1469/2160 -> 1439/2160.

"Worst" is over all corners and legs. "Old, same" is the prior value at the new
worst corner and leg. `settle_err_50ma_pct` is ungraded and signed; its row is
the largest signed value, and its largest magnitude is -0.1485 %
(`fs_125c_3.63v`, `c4u7_esr500m`; old there -0.1539 %, old largest magnitude
-0.1563 % at `fs_125c_3.63v`, `c330n_esr500m`).

| Metric | Bound | Fails | Missing | Worst | Corner / leg | Old, same | Change | Old worst, corner / leg |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `vout_pre_v` low | 1.764..1.836 | 0/270 | 0 | 1.8 | `ss_-40c_2.97v` / `c4u7_esr0` | 1.8 | 1e-05 | 1.8, `sf_-40c_2.97v` / `c330n_esr0` |
| `vout_pre_v` high | 1.764..1.836 | 0/270 | 0 | 1.801 | `fs_125c_3.63v` / `c4u7_esr500m` | 1.801 | -9e-06 | 1.801, `fs_125c_3.63v` / `c330n_esr500m` |
| `undershoot_rise_v` | <= 0.15 | 131/270 | 0 | 0.2512 | `fs_125c_2.97v` / `c330n_esr0` | 0.2377 | 0.01352 | 0.2377, `fs_125c_2.97v` / `c330n_esr0` |
| `overshoot_rise_v` | <= 0.15 | 0/270 | 0 | 3e-05 | `fs_27c_2.97v` / `c4u7_esr500m` | -1e-05 | 4e-05 | 0.0778, `sf_125c_3.63v` / `c330n_esr0` |
| `recovery_rise_us` | <= 20 | 270/270 | 0 | 134.7 | `fs_125c_2.97v` / `c4u7_esr0` | 193.9 | -59.2 | 193.9, `fs_125c_2.97v` / `c4u7_esr0` |
| `undershoot_fall_v` | <= 0.15 | 0/270 | 0 | 0.04801 | `sf_125c_2.97v` / `c4u7_esr0` | 0.002453 | 0.04556 | 0.002815, `fs_125c_3.63v` / `c330n_esr500m` |
| `overshoot_fall_v` | <= 0.15 | 50/270 | 0 | 0.1831 | `fs_125c_2.97v` / `c330n_esr0` | 0.1747 | 0.008388 | 0.1747, `fs_125c_2.97v` / `c330n_esr0` |
| `recovery_fall_us` | <= 20 | 270/270 | 0 | 815.5 | `ss_125c_2.97v` / `c4u7_esr0` | 201.9 | 613.6 | 210.3, `fs_125c_2.97v` / `c4u7_esr0` |
| `settle_err_50ma_pct` | none | 0/270 | 0 | -0.0782 | `ff_-40c_3.30v` / `c4u7_esr0` | -0.08081 | 0.00261 | -0.07898, `sf_-40c_3.63v` / `c330n_esr0` |

## How the runs went

Both records came from the committed `corner-run.py --backend batch
--batch-concurrency N --batch-launch-attaches 2`; no scratch driver.

- The fleet's shared vCPU budget (1024) was full for long stretches, and most
  launches were first refused with `batch_no_capacity`.
- The load-transient run was stopped on purpose at about 06:50 UTC to give
  loop-gain the capacity, then finished with `--resume-from`. Delivered
  responses were reused.
- The startup campaign (36 requests) was also started. No response had been collected
  when it was stopped, and its unfinished jobs were cancelled. It wrote no record. The
  Startup row still cites `20261117-221657-efb6bd6b`, marked `STALE`.
