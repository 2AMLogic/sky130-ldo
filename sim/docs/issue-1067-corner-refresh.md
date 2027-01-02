# Issue #1067: Dropout, Line regulation, Load regulation and Iq on the schematic of record

The four rows below last had records from November 2026, before the DR-013 bias
was adopted in `design/ldo_3v3in_1v8out.sch` (2026-12-13, #1001). Each is re-run
as a full 45-corner matrix (5 process x 3 temperature x 3 supply) with the
existing grid, bounds and grading rules.

| Row | Bench | New record | Verdict | Replaces |
| --- | --- | --- | --- | --- |
| Dropout @ 50 mA | `sim/dropout-vs-load` | `20270101-225147-6c1bb17b` | FAIL, 0/45 | `20261112-110230-820ba8b3` (FAIL, 0/45) |
| Iq | `sim/iq` | `20270102-005859-9e952efb` | PASS, 45/45 | `20261105-052332-05df7a01` (FAIL, 40/45) |
| Load regulation | `sim/load-regulation` | `20270101-225147-6c1bb17b` | FAIL, 44/45 | `20261112-112631-820ba8b3` (FAIL, 44/45) |
| Line regulation | `sim/line-regulation` | not yet landed | | `20261112-110736-820ba8b3` still cited |

## How the runs were made

- Repository state `6c1bb17b`, clean tree. Runner:
  `corner-run.py sim/<bench> --backend batch --batch-launch-attaches 2 --supersedes <old record>`,
  one request in flight per bench. Each request carries
  `batch.capacity_wait_s` 10800 and `batch.launch_timeout_s` 3600.
- The Iq run was stopped by a session time limit after 5 of its 6 requests had
  come back, and was finished with `--resume-from` from `9e952efb` (which differs
  from `6c1bb17b` only in records, report, signoff and documentation files). The
  five saved responses were reused and the sixth request, already launched, was
  collected. That is why the Iq record id carries `20270102` and `9e952efb`.
- open_pdks `f6eeac7d`, ngspice 47 on the fleet, xschem 3.4.7. Every request of a
  landed record carries an executed-worker PDK stamp of `f6eeac7d` that matches
  the submitter.
- On the submitting host the runner's xschem call was served by `klt netlist`
  (which runs the same xschem 3.4.7). Before anything was submitted, a netlist
  made that way was compared with the committed Startup snapshot
  (`20261231-033720-abf339a4`, 130 of 130 lines identical), and
  `build_characterization_report.py --check` reproduced the committed report.

## What the old-to-new change includes

- The schematic change (DR-013 bias, #1001).
- ngspice 46 to 47: each November record names ngspice 46 on the remote executor.
- **The November workers' PDK revision is unknown.** Those records name
  open_pdks `c6d73a35`, but that is the repository pin and the submitter's PDK.
  They carry no executed-worker stamp. Whether a change below also includes a
  PDK change is therefore not established by the records.

No replay on a single toolchain was done here, so the changes are not attributed
to any one of these.

## Dropout @ 50 mA: FAIL, 0/45 corners PASS

Record `20270101-225147-6c1bb17b` supersedes `20261112-110230-820ba8b3`
(3 requests, all delivered, no solver diagnostic at any corner in either record).

| Metric | Bound | Old range | New range | Worst new corner | Old, same corner |
| --- | --- | --- | --- | --- | --- |
| `dropout_v` (V) | <= 0.3 | 0.330 to 0.673 | 0.343 to 0.786 | 0.786 at `ff_-40c_3.63v` | 0.658 |
| `vout_at_max_vin_v` (V) | 0.5 to 3.7 | 1.79835 to 1.79913 | 1.79834 to 1.79912 | inside the bound at all 45 | |

- `dropout_v` is above 0.3 V at all 45 corners, as before. The smallest value is
  0.343 V at `ss_125c_2.97v` (was 0.330 V there).
- Dropout is higher at 42 corners and lower at 3. Per-corner change: -0.012 V
  (`ff_125c_2.97v`) to +0.127 V (`ff_-40c_3.63v`), median +0.013 V.
- The worst corner moved from `ff_125c_3.63v` (0.673 V, now 0.661 V) to
  `ff_-40c_3.63v`.

| Process | Old (V) | New (V) | Change (V) |
| --- | --- | --- | --- |
| tt | 0.398 to 0.472 | 0.435 to 0.492 | +0.011 to +0.061 |
| ss | 0.330 to 0.513 | 0.343 to 0.514 | +0.001 to +0.013 |
| ff | 0.649 to 0.673 | 0.661 to 0.786 | -0.012 to +0.127 |
| sf | 0.422 to 0.554 | 0.433 to 0.556 | +0.001 to +0.041 |
| fs | 0.382 to 0.432 | 0.443 to 0.444 | +0.011 to +0.061 |

The largest increases are at -40 degC (+0.001 to +0.127 V); at 125 degC the
change is -0.012 to +0.013 V.

## Load regulation: FAIL, 44/45 corners PASS

Record `20270101-225147-6c1bb17b` supersedes `20261112-112631-820ba8b3`
(6 requests, all delivered, no solver diagnostic at any corner in either record).
The same single corner fails, by a smaller amount. No corner changed verdict.

| Metric | Bound | Old range | New range | Worst new corner | Old, same corner |
| --- | --- | --- | --- | --- | --- |
| `load_reg_v` (mV) | <= 18 | 2.62 to 19.94 | 2.60 to 19.40 | 19.40 at `fs_125c_3.63v` | 19.94 |
| `load_reg_pct` (%) | <= 1 | 0.146 to 1.108 | 0.144 to 1.078 | 1.078 at `fs_125c_3.63v` | 1.108 |
| `vout_0ma_v` (V) | 1.764 to 1.836 | 1.80149 to 1.81856 | 1.80144 to 1.81801 | inside the bound at all 45 | |
| `vout_50ma_v` (V) | 1.764 to 1.836 | 1.79835 to 1.79913 | 1.79834 to 1.79912 | inside the bound at all 45 | |

- `fs_125c_3.63v` is the only failing corner in both records: 19.40 mV and
  1.078 %, against 18 mV and 1 %.
- The next largest is `fs_125c_3.30v` at 14.18 mV (was 14.51 mV).
- `load_reg_v` is lower at 42 corners and higher at 3. Per-corner change:
  -0.543 mV (`fs_125c_3.63v`) to +0.014 mV (`ff_125c_3.30v`), median -0.029 mV.
- The tail minimum and maximum of each endpoint (`*_min_v`, `*_max_v`) are inside
  1.764 to 1.836 V at all 45 corners.

## Iq: PASS, 45/45 corners PASS

Record `20270102-005859-9e952efb` supersedes `20261105-052332-05df7a01`
(6 requests, all delivered, no solver diagnostic at any corner in either record).
**The row's verdict changes from FAIL (40/45) to PASS (45/45).**

| Metric | Bound | Old range | New range | Worst new corner | Old, same corner |
| --- | --- | --- | --- | --- | --- |
| `iq_full_load_ua` (uA) | < 30 | 23.9 to 31.3 | 21.6 to 29.3 | 29.3 at `ff_125c_3.63v` | 30.7 |
| `iq_no_load_ua` (uA) | < 30 | 10.81 to 16.72 | 8.83 to 14.48 | 14.48 at `sf_125c_3.63v` | 16.37 |
| `vout_no_load_v` (V) | 1.764 to 1.836 | 1.80149 to 1.81856 | 1.80144 to 1.81801 | inside the bound at all 45 | |
| `vout_full_load_v` (V) | 1.764 to 1.836 | 1.79835 to 1.79913 | 1.79834 to 1.79912 | inside the bound at all 45 | |

- Both currents are lower at all 45 corners, by 1.1 to 3.2 uA (median 2.1 uA).
- The five corners that failed in November now pass:

| Corner | Old `iq_full_load_ua` (uA) | New (uA) |
| --- | --- | --- |
| `ff_-40c_3.63v` | 31.3 | 28.8 |
| `ff_27c_3.63v` | 31.3 | 29.1 |
| `ff_125c_3.63v` | 30.7 | 29.3 |
| `fs_-40c_3.63v` | 30.4 | 27.7 |
| `fs_27c_3.63v` | 30.2 | 27.9 |

- The smallest margin to the 30 uA bound is 0.7 uA, at `ff_125c_3.63v`.
- The report's Iq row is pinned by `RECORD_OVERRIDES` in
  `measurements/build_characterization_report.py`. The pin now names the new
  record. It is kept, not removed, so that a later subset run cannot take the
  row (the #503 ruling).
- The row's targets come from DR-009, which is still `proposed`. This record
  says the current schematic meets those targets at the 45 corners. It does not
  ratify them.

## Signoff

- Item 5 cites the new envelopes
  `signoff/evidence/item5-dropout-vs-load-20270101-225147-6c1bb17b.sim.json`,
  `signoff/evidence/item5-load-regulation-20270101-225147-6c1bb17b.sim.json` and
  `signoff/evidence/item5-iq-20270102-005859-9e952efb.sim.json`.
- Item 8 is re-pinned to the regenerated `measurements/characterization.md`, where
  all three rows read Inputs `fresh`, Freshness `fresh`.
- The report now grades 8 FAIL, 5 PASS, 3 N/A (was 9 FAIL, 4 PASS, 3 N/A): Iq
  moved to PASS.
- T1 stays 9/11. Item 5 is still `unmet`: its `iq` row is now `met`, and its
  `dropout` and `load-regulation` rows stay `unmet`.
