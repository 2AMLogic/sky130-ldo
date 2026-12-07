# DR-013 high-VIN Iq bias candidate, designed and measured: 20261207-highvin-iq-968

Issue #968 (operator rulings 2026-11-10 and 2026-12-06 on #467; parent #467, DR-013). Append-only: nothing earlier is edited. The bounds are the unchanged
ratified rows (Iq `< 30 uA` at no load and full load, DR-009; PSRR > 50 dB @ 1 kHz and > 20 dB @ 100 kHz; PM >= 45 deg; GM >= 10 dB; Area < 0.1 mm^2). No spec row,
bound, gate or `Status` word is changed and no waiver is taken. The schematic of record is unchanged: the candidate is `candidate-k2h.patch`, applied to
`design/ldo_3v3in_1v8out.sch` for netlisting only and reverted (as #478 and #496 did). One candidate, no revision, no sweep. Records in this campaign:

- ledger: `../20261207-iq-ledger-968/record.md` (branch currents on the `sim/iq` deck, three designs, 7 points x 2 loads);
- Iq, 63 points, three legs in one campaign: this directory (`iq63.md` is the generated view; `summary.json` the numbers);
- PSRR: `../20261207-psrr-k2h-968/`; loop gain: `../20261207-loop-k2h-968/` (same legs and points as `../20261101-psrr-pvt-467/` and `../20261101-loop-pvt-467/`);
- EN=0: `enshut-ff125-3.63.console` (one corner); area: `layout/area-study/20261207-study-968/`.

All simulation ran on the Spot batch fleet (`klt sim --backend batch`, no local grid, no local fallback): ngspice-47 on the worker; worker PDK stamp open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7. The attribution records it is compared with were minted on
ngspice-46 at the previous PDK pin, so the design of record and the DR-013 candidate were re-run beside the candidate in the same campaign (below) rather than compared
across engines.

## Candidate (`candidate-k2h.patch`)

- `R_BIAS`: `res_xhigh_po` **W=0.35 L=370**, one straight body (no fold). Body 2729 kohm = **2.24 x** the DR-013 candidate's 1220 kohm body (W=0.42 L=211) in the executed
  models (resistor-only probe below).
- `M_BIASN2`: **`mult=2`**, i.e. two unit copies of `M_BIASN1` (W=4 L=1 each), so the NMOS mirror is 1:2 instead of 1:1. No other device changes; no branch is added.

Sizing, from the ledger (all figures from `../20261207-iq-ledger-968/record.md`, design of record unless named):

1. **The reference branch is paid once per bias current.** Every bias branch is a copy of the reference current `I_ref = (VIN - V_GS) / R_BIAS`. At tt/27C/2.97 V the
   no-load Iq of 11.92 uA is 11.34 uA of bias-proportional branches = 6.5 x `I_ref` (1.741 uA), plus the 0.58 uA divider:
   the `R_BIAS` branch itself is one of those 6.5 units. With the mirror at 1:2 and `R_BIAS` doubled, `I_ref` halves while `M_BIASP1`'s
   current and every BIASP-referenced branch keep theirs, so the reference branch costs half a unit less. The two NB-referenced branches (`M_RCTAIL`, `M_RCOS`, gated by
   the `M_BIASN1` diode) follow `I_ref` and halve with it. This is alternative (a) of DR-013 turned the other way: #492 ran k = 2 (reference branch at twice the current,
   +0.4 to +3.5 uA of Iq); this is k = 0.5.
2. **Aimed at the design of record's hot corner, not its 27 C one.** The DR-013 candidate was sized to the design of record at 27 C, and the three caused points are
   at 125 C, where its bias is +5.5 to +8.4 % above the design of record's (`20261029-bias-grid-467`). L = 370 at W = 0.35 was chosen as 2 x (the mirror) x 1.086
   (the ff / 125 C shift, the largest in the grid) times the DR-013 body by the plain sheet-resistance formula. The executed model's width-crowding term makes W = 0.35
   about 8.5 % more resistive per unit length than that formula, so the body is 2.24 x the DR-013 body; the ledger shows where that lands. At ff/125C/3.30 V the
   candidate's `M_BIASP1` current is the design of record's to +0.2 % (2.087 vs 2.082 uA); it is -2.5 % at fs/125C/3.63 V, -2.1 % at ll/125C/3.30 V and -8.1 % at ll/27C/3.63 V (room), and about -12 % at -40 C.
3. **W = 0.35 um keeps it one straight body.** At W = 0.42 the 2.24 x body would be about 470 um, longer than the 439.48 um core width, and a fold is what DR-013 exists to
   avoid. At W = 0.35 (the PDK's minimum rule width for `res_xhigh_po`; it ships `sky130_fd_pr__res_xhigh_po_0p35`) the body is 370 um (371.28 um with the 1.28 um
   bbox overhead), 68 um inside the core width. Same flavour, same one-body topology as DR-013; only the width and length differ.

| bias branch at tt/27C/2.97 V, no load (design of record) | uA | units of `I_ref` |
|---|---|---|
| reference branch, `R_BIAS` | 1.741 | 1.00 |
| mirror branch `M_BIASP1` | 1.821 | 1.05 |
| EA tail `M_TAIL` | 2.772 | 1.59 |
| EA turnaround (`M_MIRP1` + `M_MIRP2`) | 2.796 | 1.61 |
| thermal sense + reference | 1.717 | 0.99 |
| thermal comparator (`M_RCD*` + `M_RCC*` + `M_RCOS`) | 0.499 | 0.29 |
| sum, bias-proportional | 11.345 | 6.52 |

`M_BIASN2` as two unit devices (mult=2) rather than one W=8 device keeps both mirror devices in the same model bin: the pinned `nfet_g5v0d10v5` library bins by
finger width at 3, 5, 7 and 15 um, so W=4 and W=8 (like the W=2 of alternative (a)) sit in different bins with different parameters.

## What the ledger says (`../20261207-iq-ledger-968/record.md`)

The `sim/iq` deck with a 0 V source in series with one pin of every branch, at the four issue points and tt/27C at 2.97 / 3.30 / 3.63 V, for the design of record,
the DR-013 candidate and this candidate. `-i(vvin)` reproduces the committed records at every point (e.g. 29.1 / 29.7 / 29.5 / 31.9 uA full load at the four points),
and the sensed branches sum to `-i(vvin)` to within 0.002 uA once the unsensed `M_RCOP` pull-up is counted (the remainder equals `M_RCOS`, which it supplies).

- **Full-load Iq is no-load Iq plus two terms, and both are load-only.** At 50 mA the difference is `M_SENSE`'s replica of the pass current
  (13.005 uA at tt/27C/2.97 V; 12.5 to 14.3 uA over the seven points) and the `M_CLP` current that balances its 1/12.5 mirror `M_CLN2` (1.029 uA); every other branch moves
  by less than 0.03 uA with load. The two terms are identical for the three designs to four decimals: they do not move with the bias. They are 54 % of the design of
  record's 25.9 uA at that point. The replica is 1.55 x its geometric ratio (50 mA x 0.84 / 5000 = 8.4 uA): `M_SENSE` sits at V_SD about 2.5 V in saturation while
  `M_PASS` is at V_SD = 1.5 V, near the edge of triode, so the sense ratio is electrical (about 1:3800), not the drawn 1:5952.
- **What moves with VIN:** `I_ref`, as `(VIN - V_GS) / R_BIAS` -- tt/27C: 1.741 / 2.005 / 2.269 uA at 2.97 / 3.30 / 3.63 V (+15 %, +30 %) -- and with it every bias-proportional branch; no-load Iq
  +3.93 uA (+33 %) and full-load Iq +3.50 uA over the range, the replica falling 0.45 uA. The divider (0.58 uA) does not move. This is the high-VIN Iq: it is the bias share, not the load share.
- **What moves with the resistor change:** only the bias-proportional branches, by the bias-grid pair shift, and nothing else. DR-013 candidate minus design of record at
  ff/125C/3.30V, fs/125C/3.63V, ll/125C/3.30V: `R_BIAS` +0.165 / +0.121 / +0.135 / -0.002, `M_BIASP1` +0.173 / +0.127 / +0.141 / -0.002, all bias branches together
  +1.067 / +0.780 / +0.869 / -0.014, load-only terms 0.000, Iq +1.1 / +0.7 / +0.8 / +0.0 uA. At ll/27C/3.63V every term is within 0.004 uA: that point is pre-existing.
- **This candidate minus design of record, 50 mA:** `R_BIAS` -0.982 / -1.119 / -1.187 / -1.446, all bias branches -1.254 / -1.671 / -1.771 / -2.932, load-only terms 0.000,
  Iq -1.30 / -1.70 / -1.80 / -2.90 uA at the four points (ff/125C/3.30V, fs/125C/3.63V, ll/125C/3.30V, ll/27C/3.63V).

## Iq, 63 points, same campaign

`python3 sim/bin/bias-retopo-iq63.py --record-id 20261207-highvin-iq-968`: one `corner-run.py sim/iq --backend batch --no-write --process tt,ss,ff,sf,fs,ll,hh` leg
per design (6 `klt sim` requests of 21 corners each, two 200 ms cold-start settled transients per corner), same deck, grading and `< 30 uA` bound as the committed
records; the figures are the runner's own console lines. Request netlists `requests/iq<design>63/`, raw responses `responses/iq<design>63-klt-out/`, consoles
`iq-<design>-63.console`. `--no-write` on purpose: a `sim/iq/records/` entry would label candidate numbers as the design of record's. The runner exited FAIL (2) on the
`record` (8 points) and `dr013` (10 points) legs and PASS on `k2h`.


| design | same-campaign full-load Iq > 30 uA | worst full-load (uA) | at | no-load max (uA) |
|---|---|---|---|---|
| `record` | 8 of 63 | 31.9 | ll / 27 °C / 3.63 V | 18.40 |
| `dr013` | 10 of 63 | 32.4 | ll / 125 °C / 3.63 V | 19.15 |
| `k2h` | 0 of 63 | 29.4 | ll / 125 °C / 3.63 V | 16.12 |

## Pass condition (issue #968), graded on the same-campaign legs

- caused point ff / 125 °C / 3.30 V: `k2h` 27.8 uA -> PASS (margin +2.2 uA)
- caused point fs / 125 °C / 3.63 V: `k2h` 28.0 uA -> PASS (margin +2.0 uA)
- caused point ll / 125 °C / 3.30 V: `k2h` 27.7 uA -> PASS (margin +2.3 uA)
- regressions (a point in budget for `record` or `dr013` that `k2h` fails): none

**Pass condition: MET.**

## The seven pre-existing points

| point | `record` (ngspice-46 record) | `dr013` (ngspice-46 record) | `k2h` same campaign | status |
|---|---|---|---|---|
| ff / -40 °C / 3.63 V | 31.3 | 31.2 | 28.8 | cleared |
| ff / 27 °C / 3.63 V | 31.3 | 31.6 | 29.1 | cleared |
| ff / 125 °C / 3.63 V | 30.7 | 31.9 | 29.3 | cleared |
| fs / 27 °C / 3.63 V | 30.2 | 30.2 | 27.9 | cleared |
| ll / -40 °C / 3.63 V | 31.8 | 31.3 | 28.5 | cleared |
| ll / 27 °C / 3.63 V | 31.9 | 31.9 | 29.0 | cleared |
| ll / 125 °C / 3.63 V | 31.4 | 32.4 | 29.4 | cleared |


No-load Iq: candidate 8.27 to 16.12 uA (in budget at all 63 points, both loads); full-load 21.6 to 29.4 uA. vout in window at every point
(1.7983 to 1.7991 V full load, 1.8014 to 1.8180 V no load). The candidate is below the design of record at every one of the 63 points by 1.1 to 3.3 uA and below the DR-013
candidate by 1.6 to 3.0 uA (full load), which is the regression clause in one line. The thinnest margins (30 uA minus full-load Iq): ll/125C/3.63V 0.6 uA, ff/125C/3.63V 0.7 uA, ff/27C/3.63V 0.9 uA, ll/27C/3.63V 1.0 uA, ff/-40C/3.63V 1.2 uA, ll/-40C/3.63V 1.5 uA. Six of them are hot or high-VIN points with 0.6 to 1.5 uA of margin against a figure
quantised at about 0.1 uA; the pass condition's own three points have 2.0 to 2.3 uA.

## 63-point table

Same campaign (one engine, one PDK pin). `nl` = no load, `fl` = 50 mA, uA; `record` / `dr013` / `k2h` columns are the same-campaign legs; `k2h margin` = 30 uA minus `k2h fl`. `class` is the #536 attribution's class of the point on the committed ngspice-46 figures: the three `caused` points, the seven `pre-existing` ones, or in budget.

| point | record nl | record fl | dr013 nl | dr013 fl | k2h nl | k2h fl | k2h margin | class |
|---|---|---|---|---|---|---|---|---|
| tt / -40 °C / 2.97 V | 11.55 | 25.8 | 11.23 | 25.5 | 9.41 | 23.7 | +6.3 | in budget |
| tt / 27 °C / 2.97 V | 11.92 | 25.9 | 11.89 | 25.9 | 9.99 | 24.0 | +6.0 | in budget |
| tt / 125 °C / 2.97 V | 11.87 | 25.6 | 12.49 | 26.2 | 10.52 | 24.3 | +5.7 | in budget |
| ss / -40 °C / 2.97 V | 11.82 | 23.9 | 11.22 | 23.3 | 9.44 | 21.6 | +8.4 | in budget |
| ss / 27 °C / 2.97 V | 12.18 | 24.2 | 11.86 | 23.8 | 10.01 | 22.0 | +8.0 | in budget |
| ss / 125 °C / 2.97 V | 12.11 | 24.0 | 12.43 | 24.3 | 10.51 | 22.4 | +7.6 | in budget |
| ff / -40 °C / 2.97 V | 11.40 | 28.1 | 11.36 | 28.0 | 9.48 | 26.1 | +3.9 | in budget |
| ff / 27 °C / 2.97 V | 11.78 | 28.0 | 12.03 | 28.3 | 10.08 | 26.3 | +3.7 | in budget |
| ff / 125 °C / 2.97 V | 11.73 | 27.6 | 12.66 | 28.5 | 10.63 | 26.5 | +3.5 | in budget |
| sf / -40 °C / 2.97 V | 12.36 | 24.9 | 12.02 | 24.6 | 10.04 | 22.6 | +7.4 | in budget |
| sf / 27 °C / 2.97 V | 12.68 | 25.2 | 12.64 | 25.1 | 10.60 | 23.1 | +6.9 | in budget |
| sf / 125 °C / 2.97 V | 12.55 | 25.0 | 13.19 | 25.6 | 11.10 | 23.5 | +6.5 | in budget |
| fs / -40 °C / 2.97 V | 10.81 | 26.9 | 10.51 | 26.6 | 8.83 | 24.9 | +5.1 | in budget |
| fs / 27 °C / 2.97 V | 11.22 | 26.8 | 11.19 | 26.8 | 9.42 | 25.0 | +5.0 | in budget |
| fs / 125 °C / 2.97 V | 11.24 | 26.4 | 11.82 | 27.0 | 9.98 | 25.1 | +4.9 | in budget |
| ll / -40 °C / 2.97 V | 13.40 | 27.6 | 13.05 | 27.3 | 10.93 | 25.2 | +4.8 | in budget |
| ll / 27 °C / 2.97 V | 13.84 | 27.8 | 13.83 | 27.8 | 11.63 | 25.6 | +4.4 | in budget |
| ll / 125 °C / 2.97 V | 13.82 | 27.5 | 14.56 | 28.3 | 12.28 | 26.0 | +4.0 | in budget |
| hh / -40 °C / 2.97 V | 10.24 | 24.5 | 9.87 | 24.1 | 8.27 | 22.5 | +7.5 | in budget |
| hh / 27 °C / 2.97 V | 10.56 | 24.6 | 10.43 | 24.4 | 8.77 | 22.8 | +7.2 | in budget |
| hh / 125 °C / 2.97 V | 10.49 | 24.2 | 10.93 | 24.7 | 9.21 | 23.0 | +7.0 | in budget |
| tt / -40 °C / 3.30 V | 13.53 | 27.5 | 13.15 | 27.1 | 11.02 | 25.0 | +5.0 | in budget |
| tt / 27 °C / 3.30 V | 13.87 | 27.6 | 13.83 | 27.6 | 11.62 | 25.4 | +4.6 | in budget |
| tt / 125 °C / 3.30 V | 13.72 | 27.2 | 14.43 | 27.9 | 12.15 | 25.7 | +4.3 | in budget |
| ss / -40 °C / 3.30 V | 13.90 | 25.8 | 13.19 | 25.1 | 11.10 | 23.0 | +7.0 | in budget |
| ss / 27 °C / 3.30 V | 14.22 | 26.0 | 13.84 | 25.6 | 11.68 | 23.5 | +6.5 | in budget |
| ss / 125 °C / 3.30 V | 14.04 | 25.7 | 14.42 | 26.1 | 12.18 | 23.9 | +6.1 | in budget |
| ff / -40 °C / 3.30 V | 13.32 | 29.6 | 13.27 | 29.6 | 11.08 | 27.4 | +2.6 | in budget |
| ff / 27 °C / 3.30 V | 13.67 | 29.6 | 13.97 | 29.9 | 11.71 | 27.7 | +2.3 | in budget |
| ff / 125 °C / 3.30 V | 13.54 | 29.1 | 14.61 | **30.2** | 12.26 | 27.8 | +2.2 | caused |
| sf / -40 °C / 3.30 V | 14.41 | 26.7 | 14.00 | 26.3 | 11.71 | 24.0 | +6.0 | in budget |
| sf / 27 °C / 3.30 V | 14.68 | 26.9 | 14.64 | 26.8 | 12.28 | 24.5 | +5.5 | in budget |
| sf / 125 °C / 3.30 V | 14.44 | 26.6 | 15.19 | 27.3 | 12.77 | 24.9 | +5.1 | in budget |
| fs / -40 °C / 3.30 V | 12.72 | 28.6 | 12.36 | 28.2 | 10.38 | 26.3 | +3.7 | in budget |
| fs / 27 °C / 3.30 V | 13.11 | 28.5 | 13.07 | 28.5 | 11.01 | 26.4 | +3.6 | in budget |
| fs / 125 °C / 3.30 V | 13.04 | 28.0 | 13.73 | 28.7 | 11.57 | 26.5 | +3.5 | in budget |
| ll / -40 °C / 3.30 V | 15.69 | 29.7 | 15.29 | 29.3 | 12.80 | 26.8 | +3.2 | in budget |
| ll / 27 °C / 3.30 V | 16.10 | 29.8 | 16.09 | 29.8 | 13.51 | 27.3 | +2.7 | in budget |
| ll / 125 °C / 3.30 V | 15.96 | 29.5 | 16.84 | **30.3** | 14.17 | 27.7 | +2.3 | caused |
| hh / -40 °C / 3.30 V | 12.00 | 26.0 | 11.55 | 25.6 | 9.69 | 23.7 | +6.3 | in budget |
| hh / 27 °C / 3.30 V | 12.29 | 26.0 | 12.14 | 25.9 | 10.20 | 24.0 | +6.0 | in budget |
| hh / 125 °C / 3.30 V | 12.12 | 25.6 | 12.64 | 26.1 | 10.64 | 24.2 | +5.8 | in budget |
| tt / -40 °C / 3.63 V | 15.55 | 29.3 | 15.11 | 28.9 | 12.67 | 26.5 | +3.5 | in budget |
| tt / 27 °C / 3.63 V | 15.86 | 29.4 | 15.81 | 29.3 | 13.28 | 26.8 | +3.2 | in budget |
| tt / 125 °C / 3.63 V | 15.61 | 28.9 | 16.42 | 29.7 | 13.82 | 27.1 | +2.9 | in budget |
| ss / -40 °C / 3.63 V | 16.04 | 27.8 | 15.22 | 27.0 | 12.81 | 24.6 | +5.4 | in budget |
| ss / 27 °C / 3.63 V | 16.32 | 27.9 | 15.89 | 27.5 | 13.41 | 25.0 | +5.0 | in budget |
| ss / 125 °C / 3.63 V | 16.04 | 27.5 | 16.47 | 28.0 | 13.91 | 25.4 | +4.6 | in budget |
| ff / -40 °C / 3.63 V | 15.29 | **31.3** | 15.22 | **31.3** | 12.72 | 28.8 | +1.2 | pre-existing |
| ff / 27 °C / 3.63 V | 15.61 | **31.3** | 15.95 | **31.6** | 13.37 | 29.1 | +0.9 | pre-existing |
| ff / 125 °C / 3.63 V | 15.38 | **30.7** | 16.60 | **31.9** | 13.93 | 29.3 | +0.7 | pre-existing |
| sf / -40 °C / 3.63 V | 16.49 | 28.5 | 16.03 | 28.0 | 13.41 | 25.4 | +4.6 | in budget |
| sf / 27 °C / 3.63 V | 16.72 | 28.7 | 16.67 | 28.6 | 13.99 | 26.0 | +4.0 | in budget |
| sf / 125 °C / 3.63 V | 16.37 | 28.3 | 17.22 | 29.1 | 14.48 | 26.4 | +3.6 | in budget |
| fs / -40 °C / 3.63 V | 14.68 | **30.4** | 14.26 | 29.9 | 11.98 | 27.7 | +2.3 | in budget |
| fs / 27 °C / 3.63 V | 15.05 | **30.2** | 15.00 | **30.2** | 12.63 | 27.9 | +2.1 | pre-existing |
| fs / 125 °C / 3.63 V | 14.89 | 29.6 | 15.68 | **30.4** | 13.21 | 28.0 | +2.0 | caused |
| ll / -40 °C / 3.63 V | 18.03 | **31.8** | 17.56 | **31.3** | 14.71 | 28.5 | +1.5 | pre-existing |
| ll / 27 °C / 3.63 V | 18.40 | **31.9** | 18.38 | **31.9** | 15.45 | 29.0 | +1.0 | pre-existing |
| ll / 125 °C / 3.63 V | 18.16 | **31.4** | 19.15 | **32.4** | 16.12 | 29.4 | +0.6 | pre-existing |
| hh / -40 °C / 3.63 V | 13.79 | 27.6 | 13.28 | 27.0 | 11.14 | 24.9 | +5.1 | in budget |
| hh / 27 °C / 3.63 V | 14.05 | 27.6 | 13.88 | 27.4 | 11.67 | 25.2 | +4.8 | in budget |
| hh / 125 °C / 3.63 V | 13.80 | 27.1 | 14.39 | 27.7 | 12.10 | 25.4 | +4.6 | in budget |


## Cross-engine reproduction: same campaign against the committed ngspice-46 records

| design | points compared | max abs diff no-load (uA) | max abs diff full-load (uA) | points whose verdict flips |
|---|---|---|---|---|
| `record` | 63 | 0.0000 | 0.1 | 0 |
| `dr013` | 63 | 0.0049 | 0.1 | 0 |


## PSRR (45 PVT points x 2 loads), beside the DR-013 candidate

`python3 sim/bin/bias-retopo-pvt.py psrr --patch sim/bias-retopo/20261207-highvin-iq-968/candidate-k2h.patch --record-id 20261207-psrr-k2h-968`: the `sim/psrr-dc` deck
as translated by that driver (the DR-013 candidate's own `20261101-psrr-pvt-467` method), `ac lin 3 1e3 1e5`, graded against the unchanged bounds.


| load | frequency | DR-013 candidate (20261101-psrr-pvt-467) | issue #968 candidate (20261207-psrr-k2h-968) |
|---|---|---|---|
| 1ma | 1 kHz | 20.64 (fs/125C/2.97V) | 20.15 (fs/125C/2.97V) |
| 1ma | 100 kHz | 31.81 (fs/-40C/3.63V) | 31.84 (fs/-40C/3.63V) |
| 50ma | 1 kHz | 20.79 (fs/125C/2.97V) | 20.32 (fs/125C/2.97V) |
| 50ma | 100 kHz | 10.38 (fs/-40C/2.97V) | 10.20 (fs/-40C/2.97V) |

Per point (90 rows), candidate minus DR-013 candidate: PSRR at 1 kHz -0.52 to -0.43 dB, lower at every point (mean -0.47 dB); at 100 kHz -0.38 to +0.07 dB (mean -0.06 dB). Points failing `> 50 dB` at 1 kHz / `> 20 dB` at 100 kHz: candidate 90 / 45 of 90, DR-013 candidate 90 / 45 of 90. The DR-007 gaps are unchanged in kind: no point meets the 1 kHz bound and none the 50 mA 100 kHz bound; the 1 mA 100 kHz bound passes at every point for both. Failed submits: 0.

A bias change moves DR-007's budget: the candidate's bias is about 8 % below the design of record's at 27 C and 12 % at -40 C (2 to 3 % at 125 C), and the error
amplifier's `Gm` and the loop's unity-gain frequency move with it. The PSRR at 1 kHz is lower by about 0.5 dB at every point; at 100 kHz by 0.1 dB on average. No
DR-007 gap is closed or opened: the failing clauses are the same 90 of 90 and 45 of 90 points for both designs.

## Loop gain, 45 PVT points x 18 legs (`20261207-loop-k2h-968`), beside the DR-013 candidate (`20261101-loop-pvt-467`, same translation and legs):

`python3 sim/bin/bias-retopo-pvt.py loop --patch ... --record-id 20261207-loop-k2h-968`: the `sim/loop-gain` deck as translated by that driver (`ac dec 30 1e-2 1e9`, one
VCVS loop probe, PM / GM / fc from klt `transfer` metrics), 18 legs (C_out 0.33 / 4.7 uF x ESR 0 / 10 m / 500 m x load 0 / 1 mA / 50 mA) x 45 PVT points.


| C_out | ESR | load | DR-013 cand. worst PM (deg) (at) | #968 cand. worst PM (deg) (at) | PM<45 pts DR-013 / #968 | DR-013 worst GM (dB) | #968 worst GM (dB) | GM<10 pts DR-013 / #968 |
|---|---|---|---|---|---|---|---|---|
| c033 | esr0 | 0ma | 15.18 (ss/-40C/2.97V) | 14.79 (ss/-40C/2.97V) | 32 / 44 | 34 / 45 | 66.54 | 66.90 | 0 / 0 |
| c033 | esr0 | 1ma | 74.47 (sf/-40C/3.63V) | 75.80 (sf/-40C/3.63V) | 0 / 45 | 0 / 45 | 25.91 | 26.20 | 0 / 0 |
| c033 | esr0 | 50ma | 31.25 (ff/-40C/3.63V) | 32.35 (ff/-40C/3.63V) | 34 / 45 | 30 / 45 | 14.84 | 15.14 | 0 / 0 |
| c033 | esr10m | 0ma | 15.18 (ss/-40C/2.97V) | 14.79 (ss/-40C/2.97V) | 32 / 44 | 34 / 45 | 66.56 | 66.91 | 0 / 0 |
| c033 | esr10m | 1ma | 74.53 (sf/-40C/3.63V) | 75.86 (sf/-40C/3.63V) | 0 / 45 | 0 / 45 | 26.01 | 26.30 | 0 / 0 |
| c033 | esr10m | 50ma | 31.57 (ff/-40C/3.63V) | 32.66 (ff/-40C/3.63V) | 34 / 45 | 30 / 45 | 15.10 | 15.39 | 0 / 0 |
| c033 | esr500m | 0ma | 15.19 (ss/-40C/2.97V) | 14.80 (ss/-40C/2.97V) | 32 / 44 | 34 / 45 | 67.14 | 67.47 | 0 / 0 |
| c033 | esr500m | 1ma | 77.40 (sf/-40C/3.63V) | 78.61 (sf/-40C/3.63V) | 0 / 45 | 0 / 45 | 30.90 | 31.09 | 0 / 0 |
| c033 | esr500m | 50ma | 45.93 (sf/-40C/3.63V) | 46.83 (sf/-40C/3.63V) | 0 / 45 | 0 / 45 | 26.50 | 26.68 | 0 / 0 |
| c47 | esr0 | 0ma | 37.09 (ss/-40C/2.97V) | 36.00 (ss/-40C/2.97V) | 11 / 44 | 15 / 45 | 71.63 | 71.62 | 0 / 0 |
| c47 | esr0 | 1ma | 45.18 (fs/125C/2.97V) | 44.76 (fs/125C/2.97V) | 0 / 45 | 3 / 45 | 39.24 | 39.57 | 0 / 0 |
| c47 | esr0 | 50ma | 73.80 (ff/-40C/3.63V) | 75.23 (ff/-40C/3.63V) | 0 / 45 | 0 / 45 | 26.84 | 27.15 | 0 / 0 |
| c47 | esr10m | 0ma | 37.10 (ss/-40C/2.97V) | 36.00 (ss/-40C/2.97V) | 11 / 44 | 15 / 45 | 71.64 | 71.64 | 0 / 0 |
| c47 | esr10m | 1ma | 45.21 (fs/125C/2.97V) | 44.79 (fs/125C/2.97V) | 0 / 45 | 3 / 45 | 39.73 | 40.04 | 0 / 0 |
| c47 | esr10m | 50ma | 74.50 (ff/-40C/3.63V) | 75.89 (ff/-40C/3.63V) | 0 / 45 | 0 / 45 | 28.11 | 28.40 | 0 / 0 |
| c47 | esr500m | 0ma | 37.16 (ss/-40C/2.97V) | 36.06 (ss/-40C/2.97V) | 11 / 44 | 15 / 45 | 72.58 | 72.63 | 0 / 0 |
| c47 | esr500m | 1ma | 47.04 (fs/125C/2.97V) | 46.56 (fs/125C/2.97V) | 0 / 45 | 0 / 45 | n/a | n/a | 0 / 0 |
| c47 | esr500m | 50ma | 101.05 (sf/125C/3.63V) | 101.21 (sf/125C/3.63V) | 0 / 45 | 0 / 45 | 47.89 | 48.00 | 0 / 0 |

Rows returned: candidate 810 (failed submits 0), DR-013 candidate 810. Totals: PM < 45 deg at 213 points (DR-013 candidate 197); GM < 10 dB at 0 (DR-013 0); PM unavailable at 0 (DR-013 6) and GM unavailable at 45 (DR-013 51) points, reported, never counted as passes. Per point where both have a PM (804), candidate minus DR-013 candidate: -3.80 deg (c033/esr0/0ma tt/125C/3.30V) to +2.03 deg (c033/esr10m/50ma fs/125C/2.97V), mean +0.13 deg; GM -5.50 to +5.87 dB over 759 points (mean +0.21 dB).


Reading the movement: the worst PM per leg falls 0.4 to 1.1 deg on the nine 0 mA legs (0.33 uF: 15.2 -> 14.8 deg; 4.7 uF: 37.1 -> 36.0 deg) and rises 0.3 to 1.4 deg on
the 1 mA and 50 mA legs; the worst GM per leg rises 0.0 to 0.4 dB and stays far above 10 dB. Of the 24 points newly under 45 deg, 6 are at 0 mA where the DR-013
candidate's PM was unavailable (the candidate has a defined PM at all 810 points, the DR-013 candidate at 804), 12 more are at the 0 mA end within 1.6 deg of the bound,
and 6 are on the 4.7 uF / 1 mA legs at 125 C / 2.97 V (44.8 to 45.0 deg against 45.2 to 45.5 deg), which the DR-013 candidate passed by 0.2 to 0.5 deg. The 8 newly
over are on the 0.33 uF / 50 mA legs, whose PM rose. The DR-007 stability gap (PM < 45 deg at the 0 mA end and on the 0.33 uF / 50 mA legs) is unchanged in kind; the
4.7 uF / 1 mA legs gain three failing points each at ESR 0 and 10 mOhm. Reported as the issue asks; these rows are not required to pass here.

## EN=0 leakage (one corner)

The candidate adds no VIN-referenced branch (same devices; `R_BIAS` has twice the resistance on the one path `M_ENN` cuts), so the issue does not require this check.
For parity with #492 it was run by that record's method: the existing `sim/enable-shutdown` deck, graded by the runner, at the worst-leakage corner ff/125C/3.63V,
one unit locally (`corner-run.py sim/enable-shutdown --backend local --no-write --process ff --temp 125 --supply 3.63`, patch applied then reverted;
`enshut-ff125-3.63.console`): `iq_shutdown_static_ua` = 0.08645 uA (**86 pA**, #492 measured 86 pA for (a)), after-edge 0.0385 uA, VIN -> VOUT leakage 0.103 uA, PASS on
the deck's own bounds. Other corners are not established.

## Area (`layout/area-study/20261207-study-968/report.md`)

`layout/bin/ldo-area-budget-dr013-968.py`, the `ldo-area-budget-dr013.py` method (#467: #459 inputs, `R_BIAS` charged the full-width strip of the N=4 fold's height), new
append-only record. Rectangle 439.48 x 184.17 um = 83084 um^2 (0.0831 mm^2); with the capacitors overlaid 0.0831 mm^2 at the drawn stacked-MiM density (16.9 %
margin) and 0.0944 / 0.0962 mm^2 in the single-2fF counterfactuals (3.8 to 5.6 % margin). **`< 0.1 mm^2` without a fold waiver: YES** -- `R_BIAS` is one straight body
(371.28 um of the 439.48 um width), so no #263 fold gate applies. Geometric estimate only: no DRC/LVS/PEX on a full core; W=0.35 um is not DRC-checked for this device
here (nor was W=0.42 in #467).

## Model notes (resistor-only probe, `res-tcr-probe/`)

Four `R_BIAS` bodies at 1 uA, tt at -40 / 27 / 125 C, one local `klt sim --backend local` deck (`res-tcr-probe/tcr.spice`, `tcr.json`, `response.json`; a
single-unit probe, not a grid), read against the pinned combined library:

| body (W x L, um) | R at -40 C (Mohm) | R at 27 C (Mohm) | R at 125 C (Mohm) | 125 C / 27 C | -40 C / 27 C |
|---|---|---|---|---|---|
| `res_xhigh_po` 0.35 x 370 (this candidate) | 2.731 | 2.731 | 2.731 | 1.0000 | 1.0000 |
| `res_xhigh_po` 0.42 x 211 (DR-013 candidate) | 1.220 | 1.220 | 1.220 | 1.0000 | 1.0000 |
| `res_xhigh_po` 0.42 x 750 (alternative (a), #492) | 4.344 | 4.344 | 4.344 | 1.0000 | 1.0000 |
| `res_high_po` 0.42 x 1500 (design of record) | 1.181 | 1.215 | 1.290 | 1.0614 | 0.9715 |

- In the executed models `res_xhigh_po` has **no temperature dependence**, although its `resbody` model card declares `tc1 = -1.47e-3`: the body is an `r = {...}`
  instance of that model, and the declared coefficients do not reach the result. `res_high_po` follows its declared `tc1 = 0.514e-3` (+6.1 % at 125 C, -2.9 % at
  -40 C). That difference, not silicon, is the whole of the DR-013 candidate's +5.5 % hot bias shift at tt/fs/sf; the ff (+8.4 %) and ss (+2.8 %) ends add the
  `res_high_po` width term `rbody_dw = -0.001 + sw_polycd * 2e6`, which tracks the MOS corner's poly-CD parameter (+-2.8 %) while `res_xhigh_po`'s
  `weff = w - 0.056 + 2*sw_polycd` does not. Every figure here is against the models as executed.
- Consequence if the declared xhigh coefficients should apply: the candidate's bias share at 125 C would be about 13 % higher (1 / 0.88), about +1.7 uA at the hot
  3.63 V points. By the ledger's arithmetic the three caused points would still pass (27.8 -> about 29.4, 28.0 -> about 29.7, 27.7 -> about 29.3 uA), and the two hot
  pre-existing points ff/125C/3.63V and ll/125C/3.63V would be carried again (about 31 uA). The pass condition does not depend on it; the clearing of those two
  pre-existing points does. Not established either way here.
- `res_xhigh_po`'s voltco term is below 1e-4 at these voltages and `res_high_po`'s model card carries its voltage coefficients only as a commented-out
  "to be verified" block, so the width-crowding term is the only geometry effect beyond sheet resistance in play.

## Verdict

**Qualified under both gates.** The pass condition of the issue is met on the same-campaign 63-point grid: full-load Iq < 30 uA at ff/125C/3.30V (27.8), fs/125C/3.63V
(28.0) and ll/125C/3.30V (27.7), and no point in budget for the design of record or the DR-013 candidate fails (the candidate is lower at every point). The seven
pre-existing points are all cleared (28.5 to 29.4 uA): the candidate meets the ratified Iq row, `< 30 uA` at no load and full load, at all 63 points. The Area row is met
without a fold waiver by the DR-013 geometric method. No bound or record blocks it on those two rows.

What this does not claim: adoption (the two-key and operator step), PSRR or stability (the DR-007 gaps stand, 0.5 dB lower PSRR at 1 kHz), Monte Carlo (the corner matrix
is deterministic; a 1:2 mirror also moves ratio matching onto `M_BIASN1/N2`, DR-013's caveat on alternative (a), here with two unit devices in one model bin; not run),
the bias-scaled rows this issue does not re-run (current-limit window and soft-start ramp, both about 8 % lower at 27 C and 12 % at -40 C; the current-limit knee of
95 to 165 mA stays far above 50 mA), the temperature coefficient of `res_xhigh_po` as the executed model applies it (none; model notes), a drawn layout.

## Out-of-scope observation

`M_SENSE`'s replica current is the largest single term of the full-load Iq (12.5 to 14.3 uA, about half of the budget at the binding points) and 1.5 to 1.7 x its
geometric ratio. It is independent of the bias, so no bias candidate can move it. Resizing the sense replica is pass-device / current-limit design, outside this issue.

## Not established

- Margins of 0.6 to 1.5 uA at six hot / high-VIN points against a ~0.1 uA quantisation, and across engines beyond the reproduction shown above.
- Whether the declared `tc1`/`tc2` of `res_xhigh_po` should apply (the executed model shows none; model notes): the pass condition does not depend on it, the clearing of
  ff/125C/3.63V and ll/125C/3.63V does.
- Monte Carlo of the bias pair and of the 1:2 mirror; mismatch of W=0.35 um `res_xhigh_po` (the model's Pelgrom term improves with the longer body: 0.30 % vs 0.37 % at L=211, calculation).
- The current-limit window, soft-start ramp, thermal trip, line / load regulation and dropout under this bias (not re-run here; see the adoption boundary in #467's rev2 note).
- A drawn core (DRC/LVS/PEX), including W=0.35 um on `res_xhigh_po`.

## Reproduce

```bash
git apply sim/bias-retopo/20261207-highvin-iq-968/candidate-k2h.patch        # netlisting/run only; `git checkout design` afterwards
python3 sim/bin/bias-retopo-ledger.py --record-id <new>                        # ledger, all three designs
python3 sim/bin/bias-retopo-iq63.py --record-id <new>                          # 63-point Iq, three legs in one campaign
python3 sim/bin/bias-retopo-pvt.py psrr --patch sim/bias-retopo/20261207-highvin-iq-968/candidate-k2h.patch --record-id <new>
python3 sim/bin/bias-retopo-pvt.py loop --patch sim/bias-retopo/20261207-highvin-iq-968/candidate-k2h.patch --record-id <new>
python3 layout/bin/ldo-area-budget-dr013-968.py --record-id <new>
```

Note: the per-corner `ngspice.log` files klt kept are ignored by the repository; every value traces to `responses/<leg>/<request>/response.json`, the consoles and `summary.json`.
