# Work Log

Chronological record of merged pull requests and closed issues. Maintained by the Loom Guide role.

## Archives

- [2026-10](work_log/WORK_LOG_2026-10.md)
- [2026-09](work_log/WORK_LOG_2026-09.md)

## Entries

### 2026-12-31

- **PR #1083**: sim: refresh Stability and Load transient records on the current schematic (partial #1069)

### 2026-12-30

- **PR #1085**: refactor(sim): validate endpoint measurements once per batch step
- **PR #1088**: Grade batch startup ramps without reparsing rebuilt traces
- **PR #1084**: refactor(sim): share the saved worker metadata projection in the thermal point writers
- **PR #1087**: refactor(measurements): resolve each characterization record's store manifest once
- **PR #1086**: refactor(layout): use one grid check for qualification and production resistor folds
- **Issue #1074** (closed): Reuse the endpoint measurement validation result when building batch steps
- **Issue #1078** (closed): Grade batch startup ramps without reparsing rebuilt traces
- **Issue #1070** (closed): Share the saved worker metadata projection in the two thermal point writers
- **Issue #1077** (closed): Resolve each characterization record’s store manifest once
- **Issue #1075** (closed): Use one grid check for qualification and production resistor folds
- **PR #1079**: sim: refresh PSRR and current-limit records on the current schematic (partial #1069)
- **PR #1080**: feat(layout): larger split jobs for the folded-res n=4000 run; BLOCKED record (MC jobs never launched)

### 2026-12-29

- **PR #1081**: feat(sim): resume a partly failed corner-run batch (part of #1067)
- **PR #1047**: fix(layout): let the folded-res driver run the n=4000 matrix; BLOCKED record (fleet capacity)
- **PR #1076**: chore(loom): resync installed Loom to v0.20.203
- **PR #1071**: sim: follow-on R_CZ screen driver and candidate selection model (#1068)
- **PR #1072**: sim: refresh the Output (mismatch MC) record on the current schematic (partial #1067)
- **Issue #1067** (closed): Refresh the DC, Iq and output-accuracy records on the current schematic
- **Issue #1068** (closed): Screen the next loop-compensation candidate after the resistor-shelf trial
- **PR #1065**: chore(loom): resync installed Loom to v0.20.200
- **PR #1064**: chore(loom): resync installed Loom to v0.20.199
- **Issue #919** (closed): Finish the 15-corner staircase of the re-centred thermal comparator (ratio 1.85, M_TSPR 11 um)

### 2026-12-28

- **PR #1063**: chore(loom): resync installed Loom to v0.20.196

### 2026-12-27

- **PR #1061**: docs(sim): finish the 15-corner staircase of the re-centred thermal comparator (ratio 1.85, M_TSPR 11 um)

### 2026-12-26

- **Issue #1043** (closed): Remove the one-off guard fixture check scripts/check-guard-unresolved-var.sh (#235 deliverable)
- **PR #1058**: chore(scripts): remove the one-off guard fixture check (#1043)
- **PR #1057**: chore(loom): resync installed Loom to v0.20.187
- **Issue #1050** (closed): enable-shutdown: the five-clamp seed moves the #171 diagnostics to four new corners (record 20261226-102236-2fae481c7, 41/45)
- **PR #1056**: fix(sim): widen enable-shutdown's IC_SEED seed; 45/45 record and seed attribution (#1050)
- **Issue #1052** (closed): Reuse the validated corner index when grading chained batch responses
- **PR #1055**: refactor(sim): grade chained batch responses from the completion gate's corner index
- **Issue #1053** (closed): Read committed artifact manifests once per signoff pin check
- **PR #1054**: perf(signoff): read committed store manifests once per signoff pin check
- **Issue #1034** (closed): Enable/shutdown: clear the solver diagnostics that fail 9 of 45 corners while every measurement is in bounds
- **PR #1051**: feat(sim): record the seeded 45-corner enable/shutdown matrix and re-pin items 5 and 8 (#1034)
- **Issue #548** (closed): Downstream evidence: re-run the benches made stale by the integrated comparator (split from #231 AC3)
- **Issue #345** (closed): Load transient: mint the COUT/ESR window-grid x 45 PVT campaign via --backend batch (blocked on fleet runner update)
- **Issue #1046** (closed): Iq row pin (#503 ruling) suppresses a newer full-matrix record: revisit
- **PR #1049**: chore(loom): resync installed Loom to v0.20.186

### 2026-12-25

- **PR #1048**: chore(loom): resync installed Loom to v0.20.184
- **Issue #550** (closed): Re-run signoff-graded benches made stale by the integrated comparator (split from #548)
- **PR #561**: sim: re-run five batch benches on integrated comparator; refresh characterization and item 8 pin
- **Issue #629** (closed): characterization.md Output row reads PASS on light-load-only evidence; record 20261115-133911-1caff9b9 is full-load evidence against that same window
- **PR #633**: fix: qualify single-point-MC verdicts in the characterization rollup
- **Issue #691** (closed): Stability: screen a compensation candidate that closes the 10-300 uA band at both C_out endpoints and the 0.33 uF / 50 mA shortfall (follow-on to #370)
- **PR #1041**: Item 7: resistance-graph recheck on the compact core; VIN/VOUT still not graph-derived
- **Issue #1033** (closed): Item 7: re-run the resistance-graph recheck on the compact core with a klt build that carries both upstream changes
- **PR #1038**: sim/bin: remove three unread module-level names
- **PR #1039**: fix(sim): seed the disabled operating points in enable-shutdown
- **Issue #1036** (closed): Remove three unread names in sim/bin (_temp_of, HESR_BASELINE, duplicate DESIGN_LABEL)

### 2026-12-24

- **PR #1031**: chore(loom): resync installed Loom to v0.20.176
- **PR #1021**: Bump Repo Skills 0.29.20 -> 0.29.29

### 2026-12-23

- **PR #1030**: feat: name blocking baseline rows in the stability screen report
- **Issue #1015** (closed): Decide how GM ≥ 10 dB is evidenced where the loop gain has no −180° crossing

### 2026-12-22

- **PR #1027**: refactor(sim): define the loop-gain AC vectors and crossing cards once
- **PR #1024**: chore(loom): resync installed Loom to v0.20.165
- **PR #1023**: refactor(sim): share the loop-gain AC leg card edits across drivers
- **PR #1020**: chore(loom): resync installed Loom to v0.20.164
- **Issue #1025** (closed): Define the loop-gain AC vectors and crossing cards once in the batch adapter
- **Issue #1022** (closed): Share the loop-gain AC netlist edits for COUT, HESR and RLOAD

### 2026-12-21

- **PR #1018**: refactor(sim): consolidate the fleet campaign request writers into the shared core
- **PR #1017**: docs: record item 7's upstream tool gaps closed, name the local recheck
- **PR #1014**: feat(sim): record the loop response where no gain margin exists
- **PR #1012**: docs(signoff): record item 7 tool gaps closed, fix item 5 count
- **PR #1008**: docs: refresh the roadmap to 2026-12-21
- **PR #1009**: feat(sim): run the R_CZ shelf stability screen on the batch fleet
- **Issue #1016** (closed): Consolidate the five fleet campaign request/deck writers
- **Issue #1013** (closed): sim/pex-post-layout/README.md still maps item 7's blocker to open upstream filings; all three closed as completed
- **Issue #1011** (closed): Establish how paired stability screens can verify gain margin when the baseline has no phase crossing
- **Issue #1010** (closed): signoff/README.md still describes item 7's two upstream tool gaps as open blockers; both closed as completed
- **Issue #261** (closed): Auditor Capability Request: Python runtime for local headless validation
- **Issue #554** (closed): Re-run local-only benches made stale by the integrated comparator: needs a batch route (split from #550)
- **Issue #786** (closed): Verify the graded PSRR batch adapter and publish its 45-corner fleet record

### 2026-12-19

- **Issue #899** (closed): Track upstream link checker diagnostic for the optional Loom AGENTS.md guide
- **Issue #665** (closed): WORK_PLAN.md has no section for loom:changes-requested PRs — #648 is now invisible in the snapshot

### 2026-12-16

- **PR #1006**: Bump Repo Skills 0.27.3 -> 0.29.20
- **PR #1005**: chore(loom): resync installed Loom to v0.20.144
- **PR #1003**: chore(loom): resync installed Loom to v0.20.136

### 2026-12-15

- **PR #1004**: feat(layout): compact LDO core with resistor bank and MiM overlay
- **PR #1002**: feat(design): adopt qualified k2h bias in LDO schematic
- **Issue #458** (closed): Track T1 item 5 area closure for the routed core under 0.1 mm² with all four capacitors
- **Issue #461** (closed): T1 item 5 area: compact routed ldo_core under 0.1 mm² with capacitors drawn, re-mint records (part of #458)
- **Issue #1001** (closed): DR-013: review and adopt the qualified k2h bias in the schematic of record

### 2026-12-13

- **PR #999**: chore(loom): resync installed Loom to v0.20.125

### 2026-12-10

- **PR #998**: feat(signoff): run the characterization --check on the batch fleet
- **PR #997**: refactor(area-study): share the DR-013 straight-body charge in one helper
- **PR #996**: ci: run the standalone spec-table check only for PRs and merge groups
- **PR #992**: ci(pdk-smoke): build ngspice 47 from the sha256-pinned release
- **PR #990**: fix(ci): stop label writes from superseding a red pdk-smoke run
- **PR #989**: fix(measurements): fetch store-held netlist snapshots for Freshness
- **PR #987**: ci(pdk-smoke): install pinned klt for the characterization check
- **Issue #995** (closed): Share the straight-body area budget method across the two DR-013 calculators
- **Issue #994** (closed): Remove the duplicate spec-table check on push, schedule and manual CI
- **Issue #984** (closed): characterization --check: five Freshness verdicts rest on untracked netlist snapshots and read "unverified" on a clean checkout
- **Issue #982** (closed): ci(pdk-smoke): skipped runs from Loom label writes supersede a real red smoke result on the same head
- **Issue #981** (closed): ci(pdk-smoke): characterization --check step fails, klt not installed in job
- **Issue #645** (closed): CI: pin ngspice 47 for pdk-smoke and the simulation evidence baseline
- **PR #980**: fix(sim): update declared ngspice version in sim/pdk.json to 45.2
- **PR #979**: refactor(signoff): link item 9 to attested pins, remove README pin parser
- **PR #810**: docs(spec): append DR-008 restart-evidence reconciliation for the fresh ratification review
- **Issue #972** (closed): Link Item 9 to the attested pins and remove the README pin parser
- **Issue #805** (closed): DR-008 ratification: reconcile the thermal-restart market escalation with integrated-comparator evidence

### 2026-12-08

- **PR #978**: chore(loom): resync installed Loom to v0.20.112

### 2026-12-07

- **PR #976**: fix: remove retired worktree:return npm script
- **PR #974**: chore(loom): resync installed Loom to v0.20.108
- **PR #971**: feat(bias-retopo): high-VIN Iq bias candidate meeting Iq < 30 uA at all 63 points without a fold waiver (#968)
- **PR #965**: refactor(signoff): select item 5 envelope sources from the rollup's citations
- **PR #970**: docs: link roadmap Item 5 to the characterization report
- **PR #967**: chore: replace per-campaign *.log re-includes with directory rules
- **PR #969**: chore(loom): resync installed Loom to v0.20.103
- **PR #641**: ci: source-build fleet-pinned xschem 3.4.7, drop apt 3.4.4 install
- **PR #956**: test: add hook-only guard fixture check for variable-derived writes
- **PR #960**: perf(ci): batch the JSON lint and source compile into one process
- **Issue #975** (closed): package.json `worktree:return` points at a script that does not exist
- **Issue #467** (closed): Bias re-topology so R_BIAS is not one long resistor: new DR, to meet the < 0.1 mm² Area row without a fold waiver (#461)
- **Issue #968** (closed): DR-013: design and measure the high-VIN Iq bias candidate to clear the 3 caused full-load Iq exceedances (#467)
- **Issue #962** (closed): Use characterization citations to select item 5 envelope sources
- **Issue #963** (closed): Remove the hand-copied item-5 verdict table from docs/ROADMAP.md: it contradicts measurements/characterization.md
- **Issue #964** (closed): Replace the 14 per-campaign `*.log` re-include rules in .gitignore with two directory rules (sim/*/diagnostics/, sim/tests/fixtures/)
- **Issue #639** (closed): xschem pin migration: migrate sky130-ldo to the fleet 3.4.7
- **Issue #235** (closed): Auditor guard review: worktree-write-confinement-unresolved-var
- **Issue #950** (closed): Correct three item 5 pin notes that call stale netlist snapshots fresh
- **Issue #948** (closed): Remove stale claims that headless CI regenerates the characterization report
- **Issue #945** (closed): characterization.md publishes Enable/shutdown PASS from a superseded August record; four rows need regeneration before item 8 can be current
- **Issue #503** (closed): measurements: characterization generator cannot see artifact-store-only sim records (iq 20261105-052332-05df7a01)
- **Issue #958** (closed): Remove the per-file `json.tool` spawn from `npm run lint`: 263 s of every CI run (87% of `check:ci`), and it grows with the evidence
- **PR #961**: chore(loom): resync installed Loom to v0.20.101
- **PR #957**: fix(signoff): cite the full-matrix Iq record, re-pin items 5 and 8

### 2026-12-06

- **PR #949**: docs: stop claiming headless CI regenerates the characterization report
- **PR #952**: fix(signoff): stop item 5 pin notes calling stale snapshots fresh
- **PR #947**: fix(signoff): regenerate rollup and item 5 on four November records
- **Issue #943** (closed): Track the published Loom release containing the consumer migration test fix

### 2026-12-05

- **PR #940**: chore(loom): resync installed Loom to v0.20.92

### 2026-12-04

- **PR #929**: fix(sim): report thermal interval bounds for floor-limited resets
- **Issue #937** (closed): Use the declared PSRR limits to grade and label the bias PVT report
- **PR #938**: fix(sim): drive bias PVT PSRR headings and grading from PSRR_MEAS
- **Issue #933** (closed): Keep the bias PVT candidate patch local to each run
- **PR #936**: fix(sim): keep bias PVT patch selection local to each run
- **PR #934**: refactor(sim): translate measurements once in chained_request_shape
- **Issue #930** (closed): Translate measurements once per chained batch request
- **PR #931**: fix(sim): name the bias PVT report circuit from the netlisted patch
- **Issue #928** (closed): Derive the bias PVT report header from the patch used for netlisting
- **PR #932**: chore(loom): resync installed Loom to v0.20.87
- **PR #927**: chore(loom): resync installed Loom to v0.20.86
- **PR #922**: test(sim): give the thermal batch tests ownership of their temp dirs
- **Issue #920** (closed): Clean up the thermal batch tests’ temporary point records
- **PR #914**: feat(sim): couple the held short to a self-heating die and grade VOUT recovery
- **Issue #909** (closed): Qualify pass-current cycling during a self-heating short and VOUT recovery after release
- **PR #924**: feat(sim): measure comparator sizing against the DR-005 targets
- **Issue #907** (closed): Evaluate comparator sizing against the DR-005 trip, reset and 15 °C interval targets
- **PR #917**: feat(thermal): grade VOUT turn-off/recovery at two loads, 15 corners
- **Issue #908** (closed): Grade thermal shutdown and automatic VOUT recovery across 15 corners through rated load
- **PR #923**: refactor(sim): reuse recorded brackets in the thermal batch summary
- **Issue #921** (closed): Reuse the recorded trip and reset brackets in the thermal batch summary
- **PR #916**: chore(loom): resync installed Loom to v0.20.84

### 2026-12-03

- **PR #910**: refactor(sim): publish runner records through EvidenceRun
- **Issue #906** (closed): Share the evidence commit and Markdown write across the three simulation runners
- **Issue #698** (closed): .loom/account-ranking.codex is not in the loom-managed .gitignore block, so check-main-clean.sh reports a false contamination on every role
- **PR #569**: docs: propose DR-014 binding capacitor condition for the PSRR row
- **Issue #314** (closed): PSRR: decide and evidence the binding output-capacitor/ESR condition
- **PR #903**: refactor: reuse baseline strip, rectangle and scenarios in DR-013 area budget
- **Issue #902** (closed): Reuse baseline capacitor scenarios in the DR-013 area budget
- **PR #901**: refactor: read stacked MiM measurements directly from cap-rail sections
- **Issue #900** (closed): Simplify the seven cap-rail measurement lookups in cs_drawn_evidence
- **PR #896**: refactor: extract the local PVT runner and share grid grading
- **PR #894**: refactor: extract batch response normalization and finalization
- **PR #889**: refactor(measurements): move layout evidence into _layout_evidence.py and drop the corner-runner shim
- **Issue #892** (closed): Split sim/bin/corner-run.py: extract _corner_local.py, trim main(), and drop enp-soft-release-709's importlib shim
- **Issue #891** (closed): Split sim/bin/_batch_backend.py: extract _batch_normalize.py for response normalization and finalization
- **Issue #885** (closed): Split measurements/build_characterization_report.py: extract _layout_evidence.py and drop load_corner_run_module
- **PR #890**: refactor(sim): extract _yield_negative_control from yield-run.py
- **PR #887**: refactor(sim): share baseline netlist, netlist gate and record provenance across batch adapter suites
- **Issue #888** (closed): Split sim/bin/yield-run.py: extract _yield_negative_control.py and deduplicate campaign metadata
- **Issue #886** (closed): Extend shared NetlistGate, SiblingBenchGate, baseline_netlist, and RecordProvenance across batch adapter tests

### 2026-12-02

- **PR #883**: refactor(sim): share chained batch Leg and step helpers across adapters
- **Issue #882** (closed): Consolidate duplicated Leg/step-builder/result-name helpers across the three chained batch adapters
- **PR #878**: refactor(sim): extract KLT and thermal staircase helpers from record code
- **PR #881**: refactor(sim): move mc-run.py renderer into _mc_report.py
- **PR #877**: refactor(sim): move yield-run.py renderer into _yield_report.py
- **Issue #872** (closed): Split sim/bin/_record_common.py: extract _klt_sim.py and _thermal_staircase.py
- **Issue #880** (closed): Extract the Markdown renderer from sim/bin/mc-run.py into _mc_report.py
- **Issue #876** (closed): Extract the Markdown renderer from the yield runner
- **PR #875**: refactor(sim): extract _batch_test_harness.py and split test_corner_run.py into focused suites
- **Issue #837** (closed): Confirm the front-loaded ratify:key template actually takes effect on the next lane run (pin re-point + posted-review check)
- **Issue #871** (closed): Extract BatchHarness/FakeKlt into _batch_test_harness.py and split test_corner_run.py
- **Issue #131** (closed): Thermal shutdown: track regenerative auto-restart hysteresis design, integration, and qualification
- **PR #870**: refactor: share the thermal single-corner staircase campaign across both local drivers
- **PR #866**: Bump Repo Skills 0.26.1 -> 0.27.3
- **PR #867**: refactor(sim): share one FakeKlt response skeleton across the batch test fakes
- **Issue #869** (closed): Share the single-corner local staircase campaign across run_demo.py and run_hysteresis.py
- **Issue #863** (closed): Share FakeKlt.__call__ response framing across six batch test fakes and fold FakeStepKlt onto FakeSingleStepKlt
- **PR #861**: docs(sim): make the --negative-control yield example reproducible from a clean checkout
- **PR #860**: refactor(sim): share BatchHarness helpers and a NetlistGate mixin across batch adapter tests
- **PR #858**: docs(sim): show yield-run outputs as stored objects pinned by the artifact manifest
- **PR #855**: docs: point yield-run storage wording at the artifact manifest
- **Issue #859** (closed): Document how to supply a fresh MC campaign to the negative-control example
- **Issue #856** (closed): Promote shared BatchHarness helpers and NetlistGate mixin across batch adapter tests
- **Issue #854** (closed): monte-carlo-mismatch.md still shows yield-run outputs in the committed experiment tree
- **Issue #853** (closed): Shorten yield-run guidance and point readers to the artifact manifest
- **PR #852**: refactor(sim): share paired-comparator engine and CLI test scaffolding
- **PR #850**: docs: point paired-comparator docstrings at --help
- **PR #848**: refactor(sim): share the chained KLT response fixture across batch tests
- **Issue #851** (closed): Share paired-comparator remote-engine and CLI validation test scaffolding
- **Issue #849** (closed): Use argparse help for the four paired simulation comparators
- **Issue #847** (closed): Share the chained KLT response fixture across three batch adapter tests
- **Issue #841** (closed): Guide docs tick hand-writes the WORK_PLAN check receipt line, so every plan-body PR misses the docs-only fast path

### 2026-11-30

- **PR #836**: fix(ratification): front-load key-review verdict and requested changes ahead of the 4000-char clamp
- **Issue #835** (closed): ratify:key reviews post truncated and pinned to a stale head, blocking DR ratification review
- **PR #834**: refactor(sim): split _batch_backend.py into _batch_allowlist.py and _batch_adapters.py
- **Issue #831** (closed): Simplify and split sim/bin/_batch_backend.py: deduplicate netlist/normalizer/finalizer boilerplate and extract allowlist and adapter-shape modules
- **PR #826**: chore(loom): resync installed Loom to v0.20.59
- **PR #832**: refactor: rename layout _record_common to avoid sim/bin import clash
- **Issue #829** (closed): Two different _record_common.py modules share one import name, so layout/ and sim/ modules cannot coexist in one test process
- **PR #828**: refactor(sim): split corner-run.py into _pdk_env.py and _corner_report.py
- **Issue #827** (closed): Split sim/bin/corner-run.py into PDK/netlist environment and record-rendering modules

### 2026-11-29

- **PR #777**: migrate sky130 PDK pin from volare c6d73a35 to ciel f6eeac7 (DR-015)
- **Issue #767** (closed): sim/pdk.json pins a volare sky130A build while every worker run uses the ciel store (--allow-pdk-mismatch on every record)
- **PR #824**: chore: resync installed Loom surfaces

### 2026-11-26

- **Issue #812** (closed): Resync Loom so large private defaults no longer abort create-pr.sh and create-issue.sh
- **PR #816**: chore(loom): resync installed Loom to v0.20.37
- **Issue #821** (closed): compare_dropout_paired.py discards the remote's own reported dropout.dropout_v
- **PR #822**: fix: cross-check the fleet-reported dropout_v instead of overwriting it
- **Issue #818** (closed): Reuse the batch step validator in compare_dropout_paired.py
- **PR #820**: fix: validate dropout remote readings through the shared step validator
- **Issue #813** (closed): Reuse the batch measurement validator so startup cannot pass an errored peak-voltage reading
- **PR #817**: fix: grade startup batch card readings through the shared step validator
- **Issue #795** (closed): run_hysteresis records drop the worker PDK stamp the #791 guard now checks
- **PR #815**: fix: keep the executed worker PDK stamp in thermal staircase records
- **Issue #808** (closed): Remove the second corner lookup that loses chained batch diagnostics
- **PR #811**: fix: keep chained batch corner diagnostics on the validated pairing
- **Issue #791** (closed): Batch-mode PDK provenance: the pinned-PDK guard and the record's PDK line are blind to the fleet worker's own stamp
- **PR #794**: fix: verify the executed worker PDK before publishing simulation records
- **Issue #804** (closed): Remove obsolete MOS model-substitution warning from generated PEX decks
- **PR #806**: fix: replace obsolete 01v8 substitution note in PEX deck generator

### 2026-11-25

- **PR #735**: docs(spec): reconcile DR-008 status text with its ratification path
- **Issue #802** (closed): Use the shared bounds grader for the window-grid campaign recheck
- **PR #803**: fix: honor strict bounds in window-grid campaign verdicts
- **Issue #799** (closed): Use the shared thermal trip threshold in the batch staircase
- **PR #800**: refactor: import the shared trip predicate in the batch staircase
- **Issue #797** (closed): Use the batch endpoint validator in paired line- and load-regulation comparisons
- **PR #801**: fix: validate fleet endpoint measurements in paired regulation reports
- **PR #790**: feat: publish graded 45-corner psrr-dc fleet campaign with paired local/fleet check
- **PR #793**: docs: clarify batch support for PSRR and loop-gain campaigns
- **Issue #792** (closed): psrr-dc issue-786 diagnostics README cites a `models_lib_comparison: match` verdict the report records as `null`
- **Issue #788** (closed): Stale 'batch refuses psrr-dc' claims in sim/README.md and bias-retopo-pvt.py after #786
- **PR #787**: feat: admit the graded psrr-dc campaign to the batch backend
- **Issue #754** (closed): Sim: strictly-admitted batch adapter for the loop-gain bench (ac_leg_grid), then re-run (split from #554)

### 2026-11-24

- **PR #783**: refactor: extract power-rail sizing and klayout router out of gen-ldo-blocks
- **PR #782**: signoff: gate item 9's PDK/tools pins against sim/pdk.json
- **PR #779**: test: pin the unsupported-suffix refusal on _num directly in the es/lg suites
- **PR #776**: fix: paired comparators importable under python3 -I
- **PR #774**: refactor: share one SPICE-number parser across batch adapters via _meas_expr.parse_number
- **PR #773**: refactor(sim): share corner-part collection and assembly between endpoint and loop-gain batch adapters
- **PR #772**: fix: share one fleet engine-version rule across the paired comparators
- **PR #766**: sim: loop-gain batch adapter live verification — paired equivalence and 45-corner fleet record
- **PR #765**: sim: enable-shutdown 45-corner batch record, paired comparison and alter carry-over
- **PR #764**: docs: write the #702 rev2 adoption review — recommendation revise, disposition pending (#763)
- **PR #762**: sim: add PDK-free paired loop-gain comparator
- **PR #760**: sim: admit enable-shutdown to the batch backend via a pinned four-step adapter
- **PR #726**: sim: share the cold-start/EN re-enable schedule via _record_common
- **Issue #781** (closed): Split layout/bin/gen-ldo-blocks.py into power-rail sizing and router modules
- **Issue #780** (closed): T1 item 9's PDK pin evidence went stale when sim/pdk.json re-pinned, and no check notices
- **Issue #778** (closed): Two of the three #769 unsupported-suffix refusal cases are insensitive to the suffix table
- **Issue #775** (closed): chore: gitignore daemon account-ranking state so check-main-clean.sh stops flagging it
- **Issue #771** (closed): Paired-comparison reproduce commands fail on Python 3.11+: python3 -I drops the script directory
- **Issue #770** (closed): Share corner provenance assembly between endpoint and loop-gain batch adapters
- **Issue #769** (closed): Consolidate duplicate SPICE-number parsers in batch translators into _meas_expr
- **Issue #768** (closed): Share fleet engine-version checks across paired simulation comparators
- **Issue #763** (closed): Rev2 dropout candidate: write the adoption review and recommendation (split from #702)
- **Issue #757** (closed): Sim: loop-gain batch adapter live verification — paired single-corner comparison and full 45-corner re-run (follow-up to #754)
- **Issue #755** (closed): Sim: strictly-admitted batch adapter for the enable-shutdown bench, then re-run (split from #554)
- **Issue #715** (closed): Share the cold-start and re-enable temperature schedule across the three thermal paths
- **Issue #702** (closed): Production-adoption review: low-headroom amplifier/clamp dropout candidate (rev2) — loop gain, PM/GM, load transient, PSRR, start-up, MC accuracy

### 2026-11-23

- **PR #761**: layout: drop unused flow_require_klt hint arg and fix floorplan pin wording
- **PR #758**: sim: admit loop-gain's AC leg grid to the batch backend (ESR-group requests)
- **PR #756**: layout: fold ERC and cap-rail flows onto the single klt pin
- **PR #753**: sim: paired rev2 qualification of startup, line/load regulation and MC output accuracy
- **PR #752**: test: cover enp-soft-release-709 deck-delta patcher
- **PR #749**: sim: measure and reject the 100us EA_OUT/PB soft-release wake shaping (#709)
- **PR #748**: docs(ci): replace the ci.yml check-inventory header with a check:ci pointer plus PDK gating rationale
- **PR #747**: refactor: drop uncalled load_results() helper from probe scaffolding
- **Issue #759** (closed): layout/: two live references still name the deleted per-flow requirements files, and flow_require_klt's hint arg is now unused
- **Issue #751** (closed): sim/tests: cover enp-soft-release-709.py's deck-delta patcher (convention gap)
- **Issue #709** (closed): Qualify R_CZ L=180 for startup charge reduction and land a verified compensation change
- **Issue #705** (closed): Qualify rev2 start-up, line/load regulation and mismatch accuracy
- **Issue #595** (closed): Remove load_results() from sim/bin/_probe_common.py: the one advertised probe helper with no caller
- **Issue #591** (closed): Shorten the CI workflow header to a check:ci pointer and the PDK rationale
- **Issue #576** (closed): Collapse layout/'s three klt pins into one: the main pin now descends from both the ERC and cap-rail pins
- **Issue #565** (closed): item-5 envelopes cannot wrap the batch-fleet records from PR #561 (no .json record emitted)
- **PR #710**: docs: attribute the startup enable-edge drawdown to the C_COMP charge packet; screen R_CZ
- **Issue #693** (closed): Startup: attribute the enable-edge charge packet behind the 0.016-66 uV pre-ramp drawdown and remove its cause
- **PR #714**: sim: record R_CZ L=180 loop-gain rejection; compensation adoption stays open (#709)
- **PR #711**: sim: add paired rev2-vs-production Iq, clamp and thermal-hysteresis campaign (i706)
- **Issue #706** (closed): Characterize rev2 quiescent current, clamp knee and thermal hysteresis

### 2026-11-22

- **PR #743**: refactor(sim): consolidate pinned batch-adapter shape/netlist gates and dedupe #177 test scaffolding
- **PR #742**: sim(current-limit): seed leg 2's dc sweep and run it first — 45/45 PASS under the #171 gate (#647)
- **PR #739**: docs: disclose rev2 dc extraction bias and correct report citations in issue-704 diagnostic
- **PR #648**: sim(current-limit): batch adapter for the three chained legs; 45-corner fleet re-run supersedes the pre-gate record (#177)
- **Issue #741** (closed): Consolidate pinned batch-adapter shape/netlist gates and deduplicate #177 adapter test scaffolding
- **Issue #738** (closed): Report-precision follow-ups on the #704 dynamic-response diagnostic (DC-gain extraction disclosure, .ic citation, PSRR invalid list, docstring)
- **Issue #647** (closed): Current limit: leg 2's dc vforce sweep trips the solver-diagnostic gate at 4 corners, all at Vin_max (3.63 V)
- **Issue #177** (closed): Seed sim/current-limit's leg-1 operating point to conform to the initial-condition contract
- **PR #737**: refactor: share the measurement-check, ramp-check and batch corner-result builders
- **PR #734**: sim: add issue-704 paired loop/load-step/PSRR evidence for rev2
- **PR #733**: docs(sim): move Iq testbench header to fresh-ratification wording
- **PR #732**: refactor: fetch store-held item-5 record bytes once per artifact
- **PR #731**: fix: refuse JSON error envelopes in fleet submit, drop rcz-shelf-691 duplicate pool
- **PR #727**: fix: require exactly one remote response in the dropout paired loader
- **PR #725**: test: stage only experiment inputs in BatchHarness scratch fixture
- **PR #724**: ci: extend the append-only guard to sim diagnostics run directories
- **PR #681**: Clarify DR-012’s proposed status and fresh ratification requirement
- **Issue #736** (closed): Share measurement-check, ramp-check, and batch corner-result builders across corner-run.py and _batch_backend.py
- **Issue #729** (closed): Stop double-fetching store-held records and drop redundant hashing in signoff/make_item5_envelope.py
- **Issue #728** (closed): Reject error envelopes in _fleet_campaign.submit() and drop rcz-shelf-691.py's duplicate submit loop
- **Issue #720** (closed): Remove multi-response merging from the single-request dropout comparison
- **Issue #719** (closed): Stage only experiment inputs in BatchHarness to avoid copying 392 MiB of dropout diagnostics
- **Issue #716** (closed): Extend the sim append-only CI check to archived diagnostic runs
- **Issue #704** (closed): Measure rev2 loop stability, load-step response and supply rejection

### 2026-11-21

- **PR #722**: signoff: cover pdk-smoke.yml in the T1 item 10 hygiene inventory
- **PR #703**: sim(#692): paired 45-point PVT dropout campaign — rev2 holds < 300 mV at every corner (ADOPT-REVIEW)
- **Issue #717** (closed): signoff: item 10 hygiene inventory no longer covers the CI smoke steps after the pdk-smoke.yml split
- **Issue #692** (closed): Dropout: run the paired 45-point PVT campaign for the #357 rev1 amplifier/clamp candidate (0.163 V at tt/27C; ratified row < 300 mV)
- **PR #713**: ci: stop re-running CI on PR label writes; split smoke into pdk-smoke.yml
- **Issue #707** (closed): ci.yml triggers a full CI run on every label change (pull_request: types includes 'labeled')
- **PR #712**: fix: derive the rcz-shelf report's possible-request inventory from the driver's builders
- **Issue #700** (closed): Diagnostic record states 118 dry-run-validated batch requests; the #691 screen now generates 122
- **PR #701**: refactor: share the engine-log check across the batch response handlers
- **PR #695**: feat(sim): screen a frequency-dependent compensation resistor on the batch fleet
- **Issue #699** (closed): Share the engine-log check across the three batch response handlers
- **Issue #697** (closed): Correct the klayout-tools#5894 cross-confirmation comment: it swaps which graph_too_large net hit which cap

### 2026-11-20

- **PR #696**: pex: measure per-net resistance-graph fallback reasons; map rails' graph_too_large to klayout-tools#6964 (item 7)
- **Issue #690** (closed): Item 7: re-run the resistance-graph recheck with per-net fallback reasons and file the upstream gap that actually blocks VIN/VOUT
- **PR #686**: docs(sim): align iq manifest claim with the #301 fresh-ratification ruling
- **Issue #683** (closed): docs(sim): reconcile sim/iq/experiment.json's DR-009 ratifying-act claim with the #301 ruling
- **PR #682**: docs: move live DR-009 citations to the fresh-ratification wording (split from #681)

### 2026-11-19

- **PR #573**: docs(spec): reconcile DR-009's ratifying-act wording with the #301 ruling
- **PR #630**: docs: align DR-009 status wording with the #301 ruling across CLAUDE.md and target spec
- **Issue #624** (closed): CLAUDE.md:35 still claims DR-009 'ratifies on its own PR merge' — the same stale claim #607 removed from README
- **Issue #609** (closed): docs: four prose copies still instruct a raw headless `xschem -n -q -x -s` where `klt netlist` is the decided path

### 2026-11-18

- **PR #677**: test: pin the shared store-manifest read contract in layout/tests
- **Issue #675** (closed): Add layout/tests/test_store_manifest.py for the shared store-manifest read contract
- **PR #673**: refactor: one shared artifact-store manifest read/fetch helper
- **Issue #671** (closed): Consolidate duplicated artifact-store manifest read/fetch helpers
- **PR #670**: ci: report the spec-table gate on merge_group commits (merge queue step)
- **Issue #668** (closed): Merge queue: add the merge_group trigger and adapt the PR-metadata gates
- **PR #667**: refactor: consolidate the two batch adapters' measurement-expression evaluators
- **Issue #666** (closed): Consolidate duplicate measurement-expression evaluators in sim batch adapters
- **Issue #663** (closed): WORK_PLAN.md 'In Progress' still lists closed #336 (no loom:building label)
- **PR #661**: docs(signoff): qualify the gate's "re-hashes every artifact" claims in --help, README and ci.yml
- **Issue #659** (closed): verify-pins "--help", signoff/README.md and ci.yml still claim the gate "re-hashes every artifact" (post-#658 residual)
- **PR #658**: docs(signoff): scope check.sh re-hash claim to committed artifacts; seed verify() counts keys
- **Issue #657** (closed): signoff/check.sh header still claims the gate "re-hashes every artifact" (post-#654 residual)
- **PR #656**: fix(signoff): report store-manifest-verified pins as such, not as re-hashed
- **Issue #654** (closed): verify-pins: a store-manifest-verified pin is reported as if its bytes were re-hashed
- **PR #652**: sim(startup): mint the 12-leg ESR-grid x 45-PVT campaign on the batch fleet
- **Issue #336** (closed): Startup: extend cold-enable coverage to the ratified ESR boundaries
- **PR #651**: evidence: pex-post-layout batch legs run as ceiling-split shards (#623)
- **Issue #623** (closed): pex-post-layout batch runs: serial job-ceiling estimate can exceed the fleet's 3600 s max_job_seconds (shard via request.remote.hosts)

### 2026-11-17

- **PR #643**: ci: declare repo-local run-pdk-smoke label in labels.yml
- **Issue #642** (closed): CI: documented 'run-pdk-smoke' PR opt-in label does not exist
- **PR #637**: chore(loom): resync installed Loom to v0.19.1306

### 2026-11-16

- **PR #632**: fix(sim): make the bias grid's unusable-point guard a real disjunction on status
- **Issue #625** (closed): bias-retopo-grid.py's unusable-point guard: the status test is dead code (operator precedence), so a non-pass corner is graded
- **PR #627**: chore(loom): resync installed Loom to v0.19.1302
- **PR #626**: feat: pin README's ratified spec table with a DR-gated lock guard
- **Issue #618** (closed): Port gf180-ldo's spec-table guard so README's ratified mirror cannot drift again
- **PR #621**: fix(signoff): check attested hygiene exactly against the tree, not the branch diff
- **Issue #588** (closed): check-attested-hygiene.sh: detect stale re-mints, not just absent ones (+ a --self-test)
- **PR #617**: docs: point netlist prose at klt netlist instead of raw xschem
- **PR #616**: evidence: standalone 45-corner pex-post-layout schematic leg completes on the batch fleet (#327)
- **Issue #327** (closed): sim(pex): run the 45-corner schematic-side PEX leg once the batch fleet runner accepts klt 0.7.x clients (split from #277)
- **PR #628**: sim/pex-post-layout: shard batch jobs via job_ceiling_check split
- **PR #622**: refactor: collapse the triplicated PM/GM spec thresholds onto _fleet_campaign.py
- **Issue #596** (closed): Collapse the triplicated PM/GM spec thresholds in sim/bin onto _fleet_campaign.py
- **PR #593**: refactor(sim): build the bias grid's requests and submits on _fleet_campaign
- **Issue #586** (closed): Fold sim/bin/bias-retopo-grid.py onto _fleet_campaign.py: the one batch-fleet driver #574's dedup missed

### 2026-11-15

- **PR #620**: refactor(signoff): collapse duplicated item-5 envelope literal into one _envelope() helper
- **Issue #606** (closed): Collapse the duplicated 51-line item-5 envelope literal in signoff/make_item5_envelope.py
- **PR #619**: docs: make README's ratified spec-table mirror faithful to the gate
- **Issue #607** (closed): README.md's 16-row spec table is a second copy of the ratified gate and has drifted in four rows
- **PR #614**: refactor(sim): derive hysteresis observation instants from batch_thermal_staircase
- **Issue #613** (closed): Thermal observation instants (T_COLD..T_REEN) are duplicated between run_hysteresis.py and batch_thermal_staircase.py
- **PR #603**: refactor(sim): extract one shared batch endpoint-adapter test contract
- **Issue #587** (closed): Deduplicate the batch adapter test scaffolding: 113 identical lines across three test files
- **PR #602**: refactor(sim): use _record_common.spiceinit_sha256 in corner-run.py
- **Issue #598** (closed): Remove corner-run.py's spiceinit_digest: byte-identical duplicate of _record_common.spiceinit_sha256
- **PR #600**: docs(signoff): correct "What would move the needle" for items 11 and 1/2/9/10
- **Issue #582** (closed): README and signoff/README still say T1 5/11; the verdict of record says 9/11
- **PR #584**: feat(signoff): catch item-10 hygiene drift and T1 headline staleness in check:ci
- **Issue #579** (closed): Docs PRs touching README.md always fail signoff stage 1b (item 10 attestation drift)
- **PR #612**: sim: paired dropout local/fleet baseline check passes (equivalent, ngspice-47 both sides)
- **Issue #375** (closed): Dropout: run the paired local/remote baseline check for the cold-start batch adapter once the fleet preflight accepts
- **PR #611**: refactor(sim): share the thermal staircase Runner and deck frame in _record_common
- **Issue #597** (closed): Collapse the duplicated thermal Runner and deck frame onto _record_common.py's #297 block
- **PR #610**: sim: remove six dead module-level constants in sim/bin
- **Issue #605** (closed): Remove six dead module-level constants in sim/bin: the residue pyflakes cannot see
- **PR #608**: diagnostics: re-measure the pex resistance-graph blocker on the regenerated core
- **Issue #583** (closed): Item 7: re-measure the extraction blocker on the regenerated core (extraction only, no corner grid)
- **PR #594**: refactor(sim): extract the klt sim batch backend into _batch_backend.py
- **Issue #580** (closed): Split sim/bin/corner-run.py: extract the 845-line klt sim batch backend into an importable sibling module

### 2026-11-14

- **PR #601**: refactor(layout): one shared preamble for the five run-*-flow.sh drivers
- **Issue #599** (closed): layout/bin: the five run-*-flow.sh drivers duplicate their preamble, and two copies have drifted
- **PR #590**: refactor: drop never-called owner_of and grade_ac helpers
- **Issue #585** (closed): Remove two never-called helpers: owner_of in diagnose-official-drc.py and grade_ac in rcz-adaptive-370.py
- **PR #592**: refactor: one shared file-SHA-256 helper and one strict digest normalizer
- **Issue #589** (closed): Consolidate five file-SHA-256 helpers and two divergent digest normalizers into one contract
- **PR #581**: docs: roadmap as of 2026-11-13

### 2026-11-13

- **PR #575**: refactor(sim): extract the batch-fleet campaign core into _fleet_campaign.py
- **Issue #574** (closed): Deduplicate the batch-fleet driver core copied across bias-retopo-pvt / rcz-fleet-confirm / rcz-adaptive-370
- **Issue #267** (closed): layout: fix locally-routed official-DRC families (via.1a_b, m2.5, via2.5, nwell.9) found by #260

### 2026-11-12

- **PR #570**: test: share FakeSingleStepKlt across batch-adapter tests
- **Issue #568** (closed): Dedupe FakeKlt subclasses in batch-adapter tests (~120 LOC of copy-paste)
- **PR #566**: fix: repo-relative GDS path for layout-flow DRC and re-pin signoff item 3
- **Issue #564** (closed): signoff/README: item 3/4/11 narrative sections still describe pre-#553 records
- **PR #563**: sim: mint PSRR C_eff x ESR reduced-sweep evidence record
- **PR #559**: feat(signoff): wrap thermal hysteresis record as the item-5 envelope
- **Issue #558** (closed): signoff: item-5 Thermal envelope still wraps legacy record; Thermal row now grades the hysteresis record
- **PR #557**: layout: regenerate core from integrated-comparator netlist and re-pin signoff items 3, 4, 11
- **Issue #553** (closed): Layout evidence: regenerate and re-run DRC/LVS/ERC/area for the integrated comparator netlist (split from #548)
- **PR #556**: sim: re-run mc-output-accuracy on batch after comparator change; mark screening benches stale-by-design
- **Issue #552** (closed): Screening benches: decide and re-run those stale after the integrated comparator (split from #548)
- **PR #555**: feat(report): grade Thermal row from the 15-corner integrated-comparator hysteresis record
- **Issue #551** (closed): Thermal row: re-grade against the integrated comparator record (split from #548)
- **PR #549**: sim(thermal): dependent round at all 15 corners, ff brackets planned on the lowered grid
- **Issue #231** (closed): Thermal hysteresis: qualify the integrated comparator across PVT and refresh downstream evidence
- **PR #545**: feat: add cold-start, EN re-enable and amplitude points to the thermal batch route
- **Issue #541** (closed): sim(thermal): cold-start, EN-reenable and disturbance-amplitude runs at 15 corners (not on batch route)
- **PR #542**: sim(thermal): complete 15-corner staircase with ff bound lowered to 180 C
- **PR #539**: Bump Repo Skills 0.25.10 -> 0.26.1

### 2026-11-10

- **PR #537**: sim: baseline Iq attribution of DR-013 exceedances (7 pre-existing, 3 caused)
- **Issue #536** (closed): DR-013: baseline Iq run on the 63-point matrix to attribute the candidate's 10 Iq failures (#467)
- **PR #534**: refactor: share verdict and report logic between paired comparison scripts
- **PR #531**: refactor: share deck-line filter and meas-card loop across sim batch adapters
- **Issue #530** (closed): Dedupe parse_deck across sim batch scripts and drop unused re-exports
- **Issue #529** (closed): Consolidate duplicated compare()/main() in the paired line/load-regulation comparison scripts
- **Issue #446** (closed): Dedupe batch_iq/batch_load_regulation parse_deck and drop unused re-exports
- **PR #500**: docs(spec): DR-012 stays proposed; point to fresh-ratification path

### 2026-11-07

- **PR #523**: fix(sim): use shared is_finite_number in psrr-cap-sweep-run
- **Issue #522** (closed): Dedupe: fold six copies of the finite-number predicate into _record_common
- **PR #518**: Bump Repo Skills 0.25.1 -> 0.25.10

### 2026-11-06

- **PR #505**: sim(load-regulation): record paired local/fleet check and add comparator
- **PR #504**: fix(measurements): select store-only sim records in latest_sim_record
- **Issue #381** (closed): Sim: admit load-regulation cold-start endpoints to the batch backend

### 2026-11-05

- **PR #512**: sim(thermal): batch route for the hysteresis staircase
- **PR #510**: sim(loop-gain): fleet screen of a sub-mA load-sensed adaptive R_CZ
- **PR #509**: signoff: re-cite item 3 DRC to the clean 3e7f504b envelope
- **PR #507**: sim(loop-gain): fleet-confirm #365 baseline and R_CZ x16 AC pairs
- **PR #506**: signoff: grade T1 items 1, 2, 9, 10 from klt --attest envelopes (klt 0.9.0)
- **PR #502**: sim(iq): mint superseding 45-corner record on batch backend (40/45 PASS)
- **Issue #511** (closed): sim: batch backend for corner-run.py so the thermal-staircase PVT qualification can run on the Spot fleet
- **Issue #508** (closed): Follow-on from PR #506: align the GDS cited by signoff items 2, 3, 4 and 11
- **Issue #423** (closed): T1 items 1, 2, 9, 10: bump the signoff grading pin and attest with artifact-anchored envelopes (klt signoff --attest)
- **Issue #370** (closed): Stability: confirm zero-load lever on fleet and screen sub-mA adaptive resistance
- **Issue #213** (closed): sim(iq): mint the 45-corner record under #173's seeded deck + #133's regulation gate

### 2026-11-04

- **PR #501**: sim: record paired line-regulation local/fleet check (engine mismatch, not equivalent)
- **PR #499**: refactor: drop dead sha256_file and dedupe _sha256_of
- **PR #498**: refactor(cap-study): remove caller-less rel_path, mim_cap_f, vpp_name_dims
- **PR #496**: docs(sim): simulate DR-013 alternative (a) mirror-ratio candidate
- **PR #494**: refactor(sim): share one klt sim runner across record scripts
- **PR #493**: docs(spec): amend DR-013/DR-010 status and provenance, qualify Iq row's DR-009 cite
- **PR #490**: docs(spec): DR-011 stays proposed; point to fresh-ratification path
- **PR #486**: docs(spec): DR-010 stays proposed; point to fresh-ratification path
- **PR #482**: docs(spec): add ll/hh Iq corners and DR-0033 departure to DR-013 record
- **Issue #497** (closed): Remove dead sha256_file from _official_drc.py and dedupe _sha256_of
- **Issue #495** (closed): Remove dead helpers from _cap_study.py: rel_path, mim_cap_f, vpp_name_dims
- **Issue #492** (closed): DR-013 alternative (a): simulate smaller R_BIAS plus mirror ratio
- **Issue #491** (closed): Consolidate five duplicated klt sim subprocess wrappers in sim/bin into _record_common
- **Issue #489** (closed): DR-010/DR-013 record hygiene from the #486/#482 key reviews
- **Issue #478** (closed): DR-013 follow-ups: ll/hh resistor-skew corners missing from the full-loop sweep
- **Issue #384** (closed): Line regulation: complete the unperformed numerical-equivalence handoff

### 2026-11-01

- **PR #483**: feat: PVT PSRR/stability grid and minted Iq record for the DR-013 R_BIAS candidate
- **PR #481**: refactor: share one two-endpoint deck parser between iq and load-regulation adapters
- **Issue #479** (closed): Consolidate duplicated parse_deck in batch_iq and batch_load_regulation
- **Issue #475** (closed): Remove superseded ldo-area-budget.py (#246): replaced by 4cap budget (#459), helpers duplicated
- **PR #470**: docs(spec): propose DR-013 bias re-topology (straight res_xhigh_po R_BIAS) with area and PVT evidence
- **PR #474**: chore: remove superseded #246 area-budget generator
- **Issue #472** (closed): Remove superseded ldo-area-budget.py (#246 generator); keep study record

