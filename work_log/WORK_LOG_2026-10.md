# Work Log Archive — 2026-10

Sections moved byte-for-byte from [WORK_LOG.md](../WORK_LOG.md) by `loom-daemon work-docs archive`.

### 2026-10-10

- **PR #317**: layout: PDK-free verdict tests for cap-rail, folded-res, trivial-cell and official-DRC scripts
- **PR #316**: layout: refresh erc-supply-spec.json; mint ERC record 20261010-225954-95dca45
- **PR #315**: sim/thermal: deduplicate trip-search helpers and add PDK-free tests (#297)
- **PR #312**: sim: atomically reserve evidence record IDs before concurrent runs
- **PR #311**: startup: measure ramp monotonicity per cold-enable leg (#309)
- **PR #308**: PEX: retain batch-mismatch evidence for 45-corner schematic leg (Part of #277)
- **PR #307**: sim: opt-in klt sim batch backend for corner-run.py (smoke-only)
- **PR #305**: measurements: verify DRC freshness against the checked GDS bytes (#304)
- **PR #303**: spec: decision-record status index and CI consistency lint
- **PR #302**: sim: fix PEX schematic-side xschem expr() drift; retain failed-run evidence (#277)
- **PR #300**: sim: PDK-free unit tests for PEX bench generator and record renderer
- **PR #299**: ci: pinned ruff F-class lint gate for tracked Python (#293)
- **PR #295**: ci: pin and gate the ngspice/xschem versions the way the PDK is pinned
- **Issue #306** (closed): layout: PDK-free verdict tests for the cap-rail, folded-resistor and trivial-cell evidence scripts
- **Issue #276** (closed): layout: refresh erc-supply-spec.json so run-ldo-erc-flow.sh pre-flight matches the current layout
- **Issue #297** (closed): sim/thermal: deduplicate the copy-pasted trip-search helpers and add PDK-free tests
- **Issue #310** (closed): sim: atomically reserve evidence record IDs before concurrent runs
- **Issue #309** (closed): startup: measure ramp monotonicity instead of relying on peak and settled floor
- **Issue #298** (closed): sim: add an opt-in klt sim batch backend to corner-run.py for PVT grids
- **Issue #304** (closed): Characterization: verify DRC geometry against the cited input hash
- **Issue #292** (closed): spec: add a decision-record status index and CI consistency lint
- **Issue #296** (closed): sim: PDK-free unit tests for the post-layout PEX bench generator and record renderer
- **Issue #293** (closed): ci: add a pyflakes-class static lint to check:ci (py_compile misses dead imports and unused locals)
- **Issue #291** (closed): ci: pin and gate the ngspice/xschem versions the way the PDK is pinned
- **PR #290**: fix(sim): pdk-smoke fails on xschem 3.4.4 expr() params; retain diagnostics (#288)
- **PR #289**: report: content-based GDS freshness for LVS and dependent PEX
- **PR #286**: docs: split sim/README.md into harness reference plus sim/docs (#284)
- **PR #285**: ci: fail PRs that modify/rename/delete committed sim records (#283)
- **PR #282**: ci: lint every tracked shell script with bash -n
- **PR #281**: layout: PDK-free verdict tests for ERC/LVS/area renderers
- **Issue #288** (closed): Build/runtime failure on main: nightly PDK smoke fails all three corners
- **Issue #287** (closed): Characterization: invalidate LVS and PEX freshness when routed GDS changes
- **Issue #284** (closed): Split the 3,400-line sim/README.md into a harness reference plus per-experiment docs
- **Issue #283** (closed): CI guard: fail PRs that modify or delete committed sim records (append-only evidence)
- **Issue #280** (closed): ci: lint every tracked shell script with bash -n (4 flow scripts are missing from the hardcoded list)
- **Issue #278** (closed): layout: PDK-free verdict tests for the ERC/LVS/area evidence renderers
- **PR #274**: layout: consolidate git() and run_klt_json() helpers (#273)
- **Issue #273** (closed): layout: consolidate duplicated subprocess helpers in record-producing scripts
- **PR #270**: layout: folded-resistor PVT/mismatch qualification matrix, driver and BLOCKED record (#263)
- **PR #269**: test(layout): PDK-free unit tests for gen-ldo-blocks placement and track planners
- **PR #268**: layout: dual-deck (curated + official sky130A_mr) DRC gate and rule-family diagnosis for ldo-core (#260)
- **PR #266**: docs(readme): remove superseded verdicts and yield-control claim (#264)
- **PR #262**: Core area: MiM capacitor + supply-rail overlay demonstrator (feasible on plan, 0.0768 mm^2) (#254)
- **PR #259**: Folded resistors: resistor-only series-compaction qualification (#253)
- **Issue #265** (closed): layout: PDK-free unit tests for gen-ldo-blocks.py's placement and track planners
- **Issue #264** (closed): README: remove superseded measurement verdicts and yield-control claims
- **Issue #260** (closed): Routed ldo_core layout is not clean under the PDK's own sky130A_mr.drc (curated klt deck passes)
- **Issue #254** (closed): Core area: prove a MiM capacitor and supply-rail overlay plan
- **Issue #253** (closed): Folded resistors: validate series compaction before changing the LDO floorplan

### 2026-10-10

- **Issue #255** (closed): Characterization: reject malformed campaign verdicts instead of coercing truthiness
- **PR #257**: Characterization: reject malformed campaign verdicts (#255)
- **Issue #252** (closed): Share duplicated X-card token parsing between layout and LVS generators
- **PR #256**: refactor(layout): share X-card token parsing between generators
- **Issue #249** (closed): layout: add PDK-free unit tests with negative controls for check-erc-supply-spec.py
- **PR #251**: test(layout): PDK-free unit tests for check-erc-supply-spec.py

### 2026-10-09

- **Issue #246** (closed): Area: quantify compaction feasibility under the ratified core footprint limit
- **PR #248**: Area budget and compaction-feasibility study (#246)
- **Issue #245** (closed): Characterization: propagate schematic staleness through PEX source provenance
- **PR #247**: Characterization: propagate schematic staleness through PEX source provenance

### 2026-10-08

- **Issue #230** (closed): Thermal hysteresis: integrate the demonstrated regenerative comparator into the LDO
- **PR #242**: feat(thermal): integrate regenerative trip comparator into the LDO; tt/3.30V hysteresis 13.1 C (#230)
- **Issue #236** (closed): Measure routed core area against the ratified 0.1 mm² limit
- **PR #240**: Measure routed core area against the ratified 0.1 mm² limit
- **Issue #229** (closed): Thermal hysteresis: develop and demonstrate a standalone regenerative comparator
- **Issue #237** (closed): Extend simulation freshness to experiment and solver inputs
- **PR #234**: Standalone regenerative thermal comparator, tt/3.30V hysteresis demonstration (#229)
- **PR #238**: Extend simulation freshness to experiment and solver inputs

### 2026-10-08

- **Issue #145** (closed): sim/enable-shutdown: decide whether the near-zero max-only shutdown-current bounds need a noise-safe physicality floor
- **PR #232**: docs(sim/enable-shutdown): shutdown-current bounds stay max-only, deliberately (#145)

### 2026-10-07

- **PR #227**: ci: run on GitHub-hosted runners; the shared self-hosted runner is retired

### 2026-10-02

- **Issue #150** (closed): Follow-on: Work identified in PR #148
- **Issue #138** (closed): dropout-vs-load: #116's pass-device resize widens mechanism-4 DC-solution-multiplicity fragility at 125C (more corners, larger excursions)

### 2026-10-01

- **Issue #224** (closed): Remove duplicate klt_binary() in sim/bin/mc-run.py and yield-run.py
- **PR #226**: sim: dedup klt_binary() into _record_common.py

