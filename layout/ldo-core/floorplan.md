# `layout/ldo-core/` floorplan and routing

The physical layout of the sky130 LDO's core regulation loop: one `klt gen`
block per active device in `design/ldo_3v3in_1v8out.sch` (a folded resistor is
one block), placed by `klt gen-compose`, wired net-for-net, and -- since
issue #461 -- covered by a stacked-MiM overlay that draws the schematic's four
capacitors over the routed core. The routed block measures **443.36 um x
189.77 um = 0.084136 mm^2**, inside the ratified `< 0.1 mm^2` Area row with
every capacitor drawn, and is DRC-clean under both decks and LVS-matched
against the whole schematic.

- Issue #15 built the first cut: a **placed floorplan skeleton**, no routing,
  no LVS, sized from a device table transcribed into
  `layout/bin/gen-ldo-blocks.py` by hand.
- Issue #17's first `klt lvs` run against that skeleton reported
  `status: mismatch` (0 of 28 reference devices matched), and root-caused it
  to three gaps: a device table that had gone stale against the schematic, a
  pass device drawn at `W` rather than `W * mult`, and no inter-block routing
  at all.
- Issue #33 closed all three, structurally: **the layout is now generated
  from the schematic's own netlist** rather than from a table, every device's
  drawn width is its schematic `W_total`, and the block is routed.
- Issue #461 replaced the single row (2453.88 um wide, 0.4519 mm^2, no
  capacitors) with the compact floorplan this document describes: the #459
  area study's plan, drawn against the DR-013 bias schematic.

Read the newest `reports/<record-id>/record.md` for the DRC evidence, the
newest `reports/<lvs-record-id>/record.md` (pointed to by
`reports/LATEST-LVS`) for the LVS verdict, `reports/LATEST-AREA` for the area
verdict, and `reports/<record-id>/floorplan.json` for the exact per-device
sizing, placement, bank, overlay and routed-net table each run produced.
Those files are the authority: every count and dimension quoted here is a
dated reading of one record, not a constant.

## Current layout record (as of 2026-12-15, issue #461)

Read from `reports/20261215-204213-e1483423/` (the record `reports/LATEST`
names at that date) -- its `floorplan.json` and its own
`xschem_out/ldo_3v3in_1v8out.spice`:

- **Drawn inventory**: 48 MOS blocks (29 `pfet_g5v0d10v5`, 19
  `nfet_g5v0d10v5`) + 5 resistor blocks (all `res_xhigh_po`; the three
  feedback units as 2-segment folds) = 53 `klt gen` blocks, plus the four
  schematic capacitors `C_COMP`, `C_CL`, `C_SS`, `C_TS` as a MiM overlay
  drawn by the router. Nothing in the schematic is undrawn.
- **Pass device**: `M_PASS`, schematic `W=100 nf=25 mult=50`, so
  `W_total` = 5000 um (DR-011, issue #116), drawn as 50 parallel 100 um units
  at `L` = 0.5 um.
- **Routed footprint**: 443.36 um x 189.77 um = **0.084136 mm^2** (area
  record `reports/20261215-204251-e1483423/`, `reports/LATEST-AREA`),
  **PASS** against the unchanged `< 0.1 mm^2` Area row (15.9 % margin),
  cross-checked against `klt stats`.
- **DRC**: clean under the curated `klt drc --deck sky130` deck and under the
  PDK's own `sky130A_mr.drc` (0 markers across 244 rule categories).
- **LVS**: `match`, 27/27 nets, 59/59 devices (48 MOS + 5 resistors + the 8
  MiM elements), 4/4 pins, against a reference translated from the same
  netlist (`reports/20261215-204244-e1483423/`).
- **ERC (T1 item 11)**: met; `VIN` and `0` are one island each
  (`reports/20261215-204247-e1483423/`).

## Two-deck DRC gate (issue #260)

`run-ldo-layout-flow.sh` checks the routed `ldo_core.gds` under two decks,
reported separately in each record:

1. the curated `klt drc --deck sky130` (a hand-transcribed subset), and
2. the PDK's own `sky130A_mr.drc` run through `klayout -b` with FEOL/BEOL/
   offgrid on and floating-metal/seal off (same switches as
   `run-cap-rail-demo-flow.sh`). The `.lyrdb`, a `mr-drc.run.json` run record
   (deck sha256, switches, exit status) and
   `official-drc-diagnosis.json` (per-family attribution, produced by
   `layout/bin/diagnose-official-drc.py`) are kept in the record.

A record is PASS only if both are clean *and* the device/capacitor/routing
checks hold. A missing deck, missing `klayout`, nonzero KLayout exit, or an
absent / empty / truncated / structurally empty report is an ERROR rendered
as FAIL -- exit status 0 and an empty marker list are not trusted on their
own (`layout/bin/_official_drc.py`, tests in `layout/tests/test_ldo_record.py`).
The driver always renders the record, then exits nonzero on FAIL.
`reports/LATEST` names the **newest** record, PASS or FAIL; no earlier record
is rewritten.

The official deck matters more, not less, with the overlay: the curated deck
lists the two-adjacent-edge via enclosures (`m2.5`, `via.5a`, `via2.5`,
`via3.5`) and several `capm` rules under `unmodeled_rules`; the official run
checks them, and the overlay's via stacks were drawn to its enclosure rules
(`ADJ_ENCLOSURE_UM`). The first compact-core record is clean on both.

## Where the device set comes from

`layout/bin/run-ldo-layout-flow.sh` netlists `design/ldo_3v3in_1v8out.sch`
headlessly with `klt netlist` and hands that netlist to
`layout/bin/gen-ldo-blocks.py`, which reads every MOS, resistor and
capacitor element out of it. There is no device table in this repository to
keep in sync: the layout cannot describe a different device set than the
schematic, because it reads the same file the LVS reference netlist is
translated from (`layout/bin/gen-ldo-reference-netlist.py`).

That is the direct, structural fix for the failure mode that produced #17's
mismatch. The old hand-maintained table did not merely fall behind by the 11
devices issue #22 added -- by the time #33 was picked up it was also missing
the rail-to-rail output stage and the whole thermal-shutdown comparator, and
any hand-edited replacement would have started decaying again on the next
schematic commit.

| Schematic element | `klt gen` block | Params (schematic -> generator) |
|---|---|---|
| any `nfet_g5v0d10v5` instance | `mos_array`, `flavor: "nfet"` | `l_um`=`L`, `fingers=1`, `rows=1`, `cols`=units, `w_um`=`W * mult / units`, `dummy=0`, `gate_contact=true` |
| any `pfet_g5v0d10v5` instance | `mos_array`, `flavor: "pfet"` | same mapping; the `pfet` flavor draws the well sky130's PMOS devices need |
| `R_BIAS`, `R_CZ` (one body) | `res_array`, `flavor: "xhigh"` | `length_um`=`L`, `width_um`=`W`, `num=1`, `rows=1`, `dummy=0` |
| `R_FB_A/B/C` (folded, #461) | `res_array`, `flavor: "xhigh"` | `length_um`=`L / N`, `width_um`=`W`, `num=N`, `rows=N` with `N` the qualified segment count (2) |
| `C_COMP`, `C_CL`, `C_SS`, `C_TS` | *(drawn by `_ldo_caps.py`, not `klt gen`)* | stacked-MiM unit arrays sized to the schematic value |

### Width: `W_total = W * mult`, and why `fingers` is not used

`design/README.md`'s "Pass-device width correction" note is load-bearing:
the xschem symbol's `W` is a per-`mult`-group width, so a device's real total
width is `W * mult`. The pass device is currently `W=100 mult=50` -- 5000um,
not 100um. (It was `mult=25`, 2500um, until DR-011 / issue #116 re-sized it;
records minted before that change draw 25 units.)

Two generator parameters could nominally reach that total, and only one of
them survives extraction:

- **`fingers=N` does not work.** `klt gen`'s multi-finger unit device leaves
  the interior diffusions unstrapped and each finger's gate unconnected, so
  `klt extract` reads an N-finger device as N devices in *series*, each with
  a floating gate. That is neither the schematic's topology nor something
  `combine_devices` can fold. (The pre-#33 layout drew every device with the
  schematic's `nf` as `fingers`, which is part of why not one device matched.)
- **`cols=N` parallel units does.** A device wider than 100um is drawn as
  `ceil(W_total / 100)` equal unit devices whose S/D/G terminals the router
  straps together, which is exactly what `mult` means physically. `klt lvs`'s
  `options.combine_devices` folds the strapped units back into one device of
  the summed width, so the reference's single `W_total` element matches. In
  the current record only the pass device is wide enough to split (50 x
  100um); `floorplan.json`'s per-device `units` is authoritative.

Drawing the pass device as one 5000um-wide single-finger device would also
extract with the right width, but it would make the block 5000um tall for no
benefit; a parallel-unit array is both the physically sensible construction
and the smaller one.

### Resistors: the folded bank and the straight strip (issue #461)

`_resistor_bank.py` decides how each resistor is drawn, and refuses to
improvise: a resistor is folded only at a segment count the #263 record
qualified (`RESISTOR_FOLDS`: `R_FB_A/B/C` at N=2, EQUIVALENT on the
deterministic, M1 and M2 gates) and only when the split is exact on the
manufacturing grid, so the segment lengths sum to the schematic `L`. A
resistor longer than the bank row with no qualified fold is a hard error.

- **The bank column** (`x 0.9..96.4`, `y 0..21.2`) holds the four feedback
  and compensation resistors, stacked bottom to top `R_CZ` (one 52 um body),
  `R_FB_B`, `R_FB_C`, `R_FB_A`. Each folded unit is one `res_array
  num=2 rows=2` block: two 90 um segments in the generator's boustrophedon
  order, joined by an li1 series strap at one end. The per-row
  psdm/urpm/npc markers are merged into one rectangle over each folded block
  (issue #253's finding: drawn per row they leave a slot the PDK deck flags).
- **Chain ends.** A resistor's two schematic terminals are its chain ends. A
  chain end drops straight down on li1 to its net's trunk when nothing sits
  below it; otherwise it jogs into a lane beside the bank and drops there
  (`R_FB_B`/`R_FB_A`'s `N_FBB`/`FB` ends on the right, `R_FB_C`'s on the
  left), with higher rows taking the outer lanes so no drop crosses a jog.
  A chain end on a load-current net rises instead: `R_FB_A`'s `VOUT` end
  (the block is rotated so that end is on its top row) rises on met1 to the
  VOUT rail's sense tail.
- **`R_BIAS`** is one straight 370 um `res_xhigh_po` body (DR-013; the
  2026-10-29 ruling on #461 rejects any fold), laid across the core above
  the rails (`x 0.5..371.8`, `y 164.0..166.6`), mirrored so its `VIN` end
  sits over the pass device's rail band and its `NB` end sits at the core's
  left edge. The `VIN` end descends on met1 onto the VIN band's top edge
  through a via1; the `NB` end drops on **met1** down the left edge to its
  trunk -- the one drop in the block drawn on met1, because a 160 um li1 run
  would put ~10 kOhm in series with a bias node where met1 puts ~70 Ohm, and
  the router checks that path crosses no other trunk before drawing it.

The MOS row keeps the #33 placement untouched, shifted right to sit beside
the bank: `x 98.4..442.9`, with the substrate tie at `x 106.4`, the n-well
tie at `x 221.0`, and `M_PASS` at `x 356.0..442.9`.

## Capacitors: the stacked-MiM overlay (issue #461)

`_ldo_caps.py` draws the schematic's four capacitors as parallel arrays of
*stacked* sky130 MiM units -- a `cap_mim_m3_1` (met3 bottom / `capm` top,
via3 array to met4) directly under a `cap_mim_m3_2` (met4 bottom / `capm2`
top, via4 array to met5) of the same footprint, so the two are in parallel
-- the structure `layout/cap-rail-demo/` (issue #254) proved DRC/LVS clean
in isolation. Sizing uses `_cap_rail_plan.py` unchanged: the unit side is
solved so the deck's extraction law reproduces the schematic value, and every
unit stays inside the PDK's 2..30 um range. The drawn values match the
schematic to within 0.032 % (grid rounding); LVS compares them to 0.1 %.

| Instance | Nets (outer / inner) | Value | Array | Block (um) | Placed at |
|---|---|---|---|---|---|
| `C_COMP` | `VOUT` / `EA_CZ` | 150 pF | 5 x 9 | 275.1 x 149.2 | over the MOS row and channel, `x 64.7..339.8`, `y -22.2..127.1` |
| `C_SS` | `0` / `SS` | 10 pF | 2 x 2 | 58.2 x 51.8 | over the bank column, `x 1.0..59.2`, `y 22.2..74.0` |
| `C_CL` | `VIN` / `CL_CMP` | 1 pF | 1 x 1 | 23.0 x 16.6 | straddling the VIN tail, `x 1.0..24.0`, `y 137.8..154.4` |
| `C_TS` | `VIN` / `TS_CMP` | 1 pF | 1 x 1 | 23.0 x 16.6 | straddling the VIN tail, `x 27.0..50.0` |

**Plate assignment rule** (from the demonstrator): the low-impedance terminal
(supply, ground, regulated output) takes the outer plates (met3 + met5); the
high-impedance node takes the inner plate (met4), sandwiched between its own
capacitor's other terminal instead of facing the circuitry under it.

**Every plate reaches a real conductor of its net** -- the part the
demonstrator left out:

- `C_COMP`'s outer plate drops through via stacks (via2 -> met2 pad -> via1)
  onto the met1-only VOUT tail in 7 of its 8 column gaps (one pad would touch
  a VIN sense riser and is skipped); its inner plate taps at the block's
  bottom-right corner into a met2 column that rises through the channel onto
  the `EA_CZ` trunk.
- `C_SS`'s outer plate hangs a met3 tab below its strap island into a met2
  column down to the `0` trunk; its inner plate taps on the right edge into a
  column to the `SS` trunk.
- `C_CL` and `C_TS` drop one via2 each onto the met2-only VIN tail they
  straddle; their inner plates tap below the tail into columns to the
  `CL_CMP` and `TS_CMP` trunks.
- Every column lands through a via1 on a met1 landing pad on its trunk, and
  the trunks (and the VIN and VOUT tails) are extended to reach those
  landings.

**Metal assignment** (`layout/cap-rail-demo/README.md`'s proposal, drawn in
the core): met3 is the MiM outer plate everywhere except the pass-device
rail column, where the VIN rail's upper level and its risers keep it (the
keep-out is `x 354.1..442.9`, `y 101.7..163.0`, and every overlay block is
checked against it). To make that possible the two rail **sense tails became
single-level** -- VOUT's met1 only (0.30 -> 0.60 um), VIN's met2 only (0.32
-> 1.175 um), each widened so its ohms per micron are no worse than the
two-level tail it replaced -- and the **non-pass VIN risers rise on met2**
(crossing the met1-only VOUT tail on the level it does not occupy) instead of
met3. The wide rail segments keep their levels and widths, so the drawn IR
drop per rail is unchanged at the ratified 5 %-of-dropout share.

**Clearance is checked before it is drawn.** `gen-ldo-blocks.py` hands the
overlay planner every met2 and via1 rectangle the core draws above the
channel (gate risers and both their via1 landings, each VIN terminal's
transition pad and sense riser, the hot rail bands' met2); every overlay
shape must clear every earlier one by 0.2 um, and C_COMP is nudged right in
grid steps until its strap clears the sense risers under it. No two nets can
share drawn metal by construction; `klt drc` is the authority either way.

**What the overlay does not claim.** Coupling between the plates and the
routing under them (the extractor models adjacent levels only), the antenna
behaviour of the large plates (`klt erc` has no sky130 limit for met3+), and
any electrical effect on the loop are not measured by any record on the
compact core. The ERC supply spec carves the `capm`/`capm2` top plates out as
device bodies so `klt erc` reads each capacitor as two terminals, not a
short (see `erc-supply-spec.json`'s `devices` section).

## Placement

One bottom-aligned MOS row, blocks packed left to right with a 2um gap
(6um between the NMOS and PMOS super-groups), preceded by the resistor bank
column and capped by the straight bias strip:

1. **resistor bank** -- `R_CZ`, the folded `R_FB_A/B/C` (section above);
2. **every NMOS block**, preceded by a reserved slot for the substrate tie;
3. **every PMOS block**, preceded by a reserved slot for the n-well tie;
4. **R_BIAS** above the rails.

Within the MOS spans, blocks are grouped by function (bias/enable, error
amplifier, current limit, soft start, thermal shutdown, output pass),
mirroring `design/README.md`'s own grouping of the schematic.

**The flavor split is load-bearing, not cosmetic.** The PMOS bodies are tied
through a single n-well drawn across the whole PMOS span, and `klt extract`
decides a device's flavor by n-well containment (`pfet_active = active &
nwell`): a well drawn over an interleaved NMOS block would re-type that
device. Keeping every PMOS contiguous is what makes one shared well -- and
therefore one drawn `VIN` body tie instead of one per PMOS block (29 in the
current record) -- possible at all. The cost is that a function group with
both flavors occupies two x ranges; `record.md`'s group table shows both.

Before #461 every resistor sat in the row too, which made the block as wide
as `R_BIAS` (1500 um as `res_high_po`, 2453.88 um overall). The bank and the
strip remove that width: the row is now 346.5 um wide and the core 443 um.

## Routing

`klt gen-compose`'s own `connectivity[]` router is not used. It draws
**two-pin** point-to-point nets only, and rejects any route whose backbone
crosses another block's bounding box; this schematic's nets fan out to
between 1 and 78 terminals each in the current record (`VIN` alone reaches
every PMOS source, the well tie, the bias strip and two capacitor plates;
`EA_OUT` fans out to 57), across the
row. `layout/bin/gen-ldo-blocks.py` therefore draws the wiring itself, as a
single-channel two-layer channel route. That gap was already tracked upstream
and is cross-confirmed rather than re-filed -- see `layout/README.md`'s "What
routing the LDO core hit" section, which also records that `klayout-tools`
has since added bundle routing on a commit *newer* than this repo's pin.

There are two topologies, because the block has two kinds of net (issue
#154). Within each, the topology is deliberately uniform, so that no two nets
can share drawn metal by construction rather than by inspection.

### Signal nets

- **One met1 trunk per signal net**, in a routing channel below the device
  row, on a 0.8um track pitch. Each trunk owns a unique y.
- **Source/drain terminals drop straight down** from their own li1 pad (the
  pads already run the full device height) onto their net's trunk, through an
  mcon. Each drop owns a unique x -- ports within a block are >=0.46um apart
  and blocks are gapped -- so parallel drops never touch each other, and a
  drop crossing an unrelated trunk is a li1-over-met1 crossing, not a short.
- **Resistor chain ends** drop the same way from the bank; one whose straight
  drop would cross a block below it jogs into a lane beside the bank first
  (`_ldo_router.py`'s `lane_drop`). `R_BIAS`'s `NB` end drops on met1
  (`met1_drop`), the only met1 drop in the channel.
- **Gate terminals rise** out of the top of their block on li1, transfer to
  met2 (mcon -> met1 landing pad -> via1), run back down *over their own
  block* on met2, and land on their trunk through a second via1. The second
  routing level exists precisely so a gate can reach the channel without
  crossing the met1 trunks stacked in it.
- **Capacitor plate columns** land on their trunks through a via1 on a met1
  landing pad (`land_only` terminals: they extend the trunk, and draw no
  drop of their own).
- **Every trunk is labelled** on `met1.pin` with its schematic net name, so
  the extracted netlist reads in schematic terms and `klt lvs` has no net
  name/identity conflict to report. `klt extract --pins VOUT,VREF,EN,VIN`
  keeps the block's interface to the schematic's own four ports; every other
  labelled net stays an internal node.

All drawn dimensions sit at or above the sky130 deck's own minimums (li1
0.19um wide vs. a 0.17um rule; met1/met2 trunks 0.30um wide vs. 0.14um;
mcon/via1 at the deck's own contact size with >=0.055um enclosure), chosen
with enough margin that the first routed run came back DRC-clean rather than
needing a violation-driven iteration loop.

### Load-current nets (issue #154)

The two nets that carry the block's full load current are **not** drawn as
channel trunks at all. A 0.30um trunk is a signal conductor, and applying it
to the pass device's own drain and source was the defect issue #154 was filed
for. They are identified mechanically -- the widest drawn MOS's drain and
source, with an error rather than a guess if that device is not decisively
the widest -- and drawn as rails above the device row:

- **Two strapped metal levels over the pass device** (the hot segment),
  stitched by a via array on a 1um pitch along the segment's whole length,
  each rail in its own y band above the gate risers. The lower band is
  met1+met2 and the upper met2+met3, offset by one level so the upper band's
  risers can cross the lower band on a level it does not occupy.
- **Single-level sense tails** (issue #461): past the pass device each rail
  drops to one level at signal scale -- VOUT's tail on met1, 0.60um wide;
  VIN's on met2, 1.175um -- widened so each tail's resistance per micron is
  no worse than the two-level tail it replaced. The tail reaches the
  feedback divider, the bias resistor and the capacitor plates, which draw
  microamps or no current at all: it is a sense connection, not a power
  conductor.
- **The width is computed from the ratified spec, not chosen**:
  `W = rho_sheet * L / R_budget`, with `R_budget` the rail's share of the
  ratified `Dropout @ 50 mA` budget at the ratified full-load current, both
  parsed out of `spec/target-spec.md` by `layout/bin/_spec_constants.py`, and
  `rho_sheet` the parallel combination of the two levels' sheet resistances
  as declared by `klt`'s own parasitics deck. The resulting widths, the
  required-vs-drawn comparison and the implied IR drop are recorded in each
  layout record's `floorplan.json` under `routing.power_rails`.
- **Wide only where the current flows.** The hot segment spans the pass
  device's own terminals; everything else is the tail.
- **Each load-current terminal's li1 pad is strapped over its full height**
  by met1 with an mcon every 2um, then rises to its rail. Contacting a
  100um-tall pad at a single point would leave that unit's whole share of the
  load current running up to half a device height along ~12.8 ohm/square
  local interconnect.
- **Risers**: a VOUT (band 0) terminal rises on met1 into its rail; a VIN
  (band 1) terminal over the pass device crosses band 0 on met3 (met1 ->
  via1 -> met2 -> via2 -> met3), while every other VIN terminal rises on
  met2 to the met2-only tail (issue #461), keeping met3 free for the MiM
  overlay outside the pass-device column. `R_BIAS`'s `VIN` end descends from
  above onto the band's top edge.
- **Each rail is labelled** on its own lower level (met1.pin for the lower
  band, met2.pin for the upper), on the wide segment -- i.e. physically at
  the pass device, where the block's power pin is, not out at the sense tap.

`layout/README.md`'s "Power routing for the load-current nets" section states
what this is and is not verified against; in particular `klt extract
--parasitics` at this repo's pin cannot measure the difference between this
and the 0.30um trunks it replaced.

### Body ties

Both body nets are drawn and extracted, not left on the deck's synthesized
fallback:

- an **n-well tie** (`tap.drawing` inside the shared n-well, licon + li1)
  rises to the `VIN` rail the same way a source terminal does, so every PMOS
  body terminal extracts as `VIN`;
- a **substrate tie** (`tap.drawing` outside every well) drops onto the `0`
  trunk, so every NMOS body -- and every poly resistor's `bulk_to_substrate`
  bulk terminal -- extracts as the schematic's own `0` rail rather than the
  deck's `vsubs` global.

This is why the LVS record no longer carries the `device.body_unverified`
warning that `layout/README.md`'s "no NMOS substrate-tap extraction" note
predicted: the deck *does* resolve a real drawn tie, and this layout draws
one.

## Still out of scope here

- **Parasitic extraction / post-layout simulation** (`klt pex`) -- issue #20.
  A DRC-clean, LVS-matched layout certifies topology and geometry rules; it
  says nothing about the li1 trunk resistance this deliberately simple
  channel route puts in series with, e.g., the pass device's source. No PEX
  record has been cut on the compact core or its overlay.
- **Electrical requalification of the overlay and the bank.** The li1
  resistance of the lane drops (a few kilohms against the 857 kOhm divider
  arms), the coupling of ~40 000 um^2 of MiM plates to the routing beneath
  them, and the loop's behaviour with those parasitics are not measured.
- **Electromigration.** Issue #154 sized the `VIN`/`VOUT` rails from an
  IR-drop budget (above), which is one of the two acceptance criteria a power
  conductor needs. The other -- a current-density/electromigration limit --
  is not checked: the curated sky130 deck this flow runs `klt drc` against
  declares no current-density rule to check it with, so "no new DRC
  violation" is not the same statement as "the rail carries 50 mA
  indefinitely". The drawn widths are far above any plausible EM minimum at
  this current, but that is an argument, not a check.
- **A measurement of the drawn rails.** `klt extract --parasitics` at this
  repo's pin cannot distinguish these rails from the 0.30um trunks they
  replaced -- see `layout/README.md`'s "Power routing for the load-current
  nets" and the two `klayout-tools` issues it cites. So the IR-drop claim
  above is computed from the deck's constants and the drawn geometry, and is
  unit-tested as arithmetic, but is not re-measured from the stream by
  anything in this repo.
- **Matching-aware placement.** Blocks are packed in schematic order within
  their function group; the differential pairs and current mirrors are not
  common-centroid placed or interdigitated, and `klt gen`'s own
  `matched_group_id` hints are not yet used to check symmetry.
