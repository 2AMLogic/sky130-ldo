# Issue #1067: Dropout, Line regulation, Load regulation and Iq on the schematic of record

The four rows below last had records from November 2026, before the DR-013 bias
was adopted in `design/ldo_3v3in_1v8out.sch` (2026-12-13, #1001). Each is re-run
as a full 45-corner matrix (5 process x 3 temperature x 3 supply) with the
existing grid, bounds and grading rules.

| Row | Bench | New record | Verdict | Replaces |
| --- | --- | --- | --- | --- |
| Dropout @ 50 mA | `sim/dropout-vs-load` | `20270101-225147-6c1bb17b` | FAIL, 0/45 | `20261112-110230-820ba8b3` (FAIL, 0/45) |
| Iq | `sim/iq` | run complete, not cited (see below) | | `20261105-052332-05df7a01` still cited |
| Load regulation | `sim/load-regulation` | `20270101-225147-6c1bb17b` | FAIL, 44/45 | `20261112-112631-820ba8b3` (FAIL, 44/45) |
| Line regulation | `sim/line-regulation` | `20270102-005859-9e952efb` | PASS, 45/45 | `20261112-110736-820ba8b3` (PASS, 45/45) |

## How the runs were made

- Repository state `6c1bb17b`, clean tree. Runner:
  `corner-run.py sim/<bench> --backend batch --batch-launch-attaches 2 --supersedes <old record>`,
  one request in flight per bench. Each request carries
  `batch.capacity_wait_s` 10800 and `batch.launch_timeout_s` 3600.
- The Line regulation run was stopped by a session time limit after 10 of its 12
  requests had come back, and was finished with `--resume-from` from `9e952efb`
  (which differs from `6c1bb17b` only in records, their manifests, the report,
  signoff and documentation files). The ten saved responses were reused, the
  eleventh request, already launched, was collected, and the twelfth was
  launched. That is why its record id carries `20270102` and `9e952efb`.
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

## Line regulation: PASS, 45/45 corners PASS

Record `20270102-005859-9e952efb` supersedes `20261112-110736-820ba8b3`
(12 requests, all delivered, no solver diagnostic at any corner in either
record). The verdict is unchanged and no corner changed verdict.

| Metric | Bound | Old range | New range | Worst new corner | Old, same corner |
| --- | --- | --- | --- | --- | --- |
| `line_reg_1ma_mv_per_v` (mV/V) | <= 5 | 0.217 to 0.597 | 0.206 to 0.586 | 0.586 at `fs_125c_3.63v` | 0.597 |
| `line_reg_50ma_mv_per_v` (mV/V) | <= 5 | 0.271 to 0.370 | 0.273 to 0.368 | 0.368 at `ff_125c_3.63v` | 0.370 |
| the four `vout_*` endpoints and their tail extrema (V) | 1.764 to 1.836 | 1.79835 to 1.80126 | 1.79834 to 1.80125 | inside the bound at all 45 | |

- At 1 mA, line regulation is lower at 42 corners and equal at 3 (change -0.015
  to 0 mV/V). At 50 mA it is within 0.002 mV/V of the old value at every corner.

## Iq: run complete, not cited

The full 45-corner Iq run on the current schematic finished (record id
`20270102-005859-9e952efb` under `sim/iq`, 45/45 corners PASS, full-load Iq 21.6
to 29.3 uA against 30 uA; the November record was FAIL, 40/45). It is **not**
committed here, and the report's Iq row still cites `20261105-052332-05df7a01`.

The blocker is `scripts/check_artifact_manifests.py`, which allows a given set of
bytes in the artifact store or in git, not both. The record's six request
netlists are held in the store, and they are byte-identical to the six files
already committed under
`sim/bias-retopo/20261207-highvin-iq-968/requests/iqk2h63/`. Landing the record
as it is fails that check. Making it pass means removing or changing files of
the earlier campaign, or changing the check, and neither was done here.

The record, its manifest, the re-pointed `RECORD_OVERRIDES` pin and the matching
report, signoff and documentation changes are on the branch
`evidence/issue-1067-iq-increment`, which is not part of a pull request.

## Signoff

- Item 5 cites the new envelopes
  `signoff/evidence/item5-dropout-vs-load-20270101-225147-6c1bb17b.sim.json`,
  `signoff/evidence/item5-load-regulation-20270101-225147-6c1bb17b.sim.json` and
  `signoff/evidence/item5-line-regulation-20270102-005859-9e952efb.sim.json`.
  The `dropout` and `load-regulation` rows stay `unmet` and the `line-regulation`
  row stays `met`.
- Item 8 is re-pinned to the regenerated `measurements/characterization.md`, where
  all three rows read Inputs `fresh`, Freshness `fresh`.
- T1 stays 9/11. The report still grades 9 FAIL, 4 PASS, 3 N/A.
