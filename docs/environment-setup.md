# Environment setup

Reproducible bring-up for this repo's open-source flow: xschem (schematic
capture / netlisting) + ngspice (simulation) against the sky130 PDK (fetched
via [ciel](https://pypi.org/project/ciel/), the maintained successor to
[volare](https://github.com/efabless/volare) — same open_pdks build format
and CLI shape; the pin moved volare → ciel by DR-015 / issue #767), plus
[klayout-tools](https://github.com/2AMLogic/klayout-tools) (`klt`) for the
layout / DRC / LVS flow. Follow this doc verbatim from a fresh checkout on a
machine that already has `xschem`/`ngspice`/`ciel`/`python3` on `PATH` (see
"Toolchain versions" below for what a from-scratch install looks like).

This doc is issue #2's deliverable: a fresh checkout can run the env check,
the sim selftest, and the trivial-cell DRC/LVS flow by following the steps
below.

## Toolchain versions (recorded 2026-08-13)

| Tool | Version | Install path |
|---|---|---|
| xschem | `XSCHEM V3.4.7` | `/opt/homebrew/bin/xschem` (Homebrew) |
| ngspice | `ngspice-47` | `/opt/homebrew/bin/ngspice` (Homebrew) |
| ciel | `2.6.1` | `pip install ciel==2.6.1` (PyPI; same pin as the fleet's `eda-sim` image) |
| klt (via `layout/bin/setup-venv.sh`) | `klt 0.2.0` | `layout/.venv/bin/klt`, pinned by `layout/requirements.txt` |

Same shared-machine toolchain the sibling
[`sky130-bandgap`](https://github.com/2AMLogic/sky130-bandgap) repo bootstrapped
(its `docs/environment-setup.md` has the from-scratch install notes if
`xschem`/`ngspice`/`ciel` are genuinely absent — this is a shared
machine-level resource, not sky130-ldo-specific, so **do not reinstall
speculatively**; verify first):

```sh
xschem --version   # expect: XSCHEM V3.4.7 ...
ngspice --version  # expect: ngspice-47 ...
ciel --version       # expect: ciel, version 2.6.1
```

## 1. Fetch + enable the sky130 PDK via ciel

```sh
pip install ciel==2.6.1
ciel ls-remote --pdk-family sky130   # lists open_pdks build commits, newest first
ciel enable --pdk-family sky130 -l sky130_fd_pr f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7
```

`ciel enable` both fetches and enables (it runs `fetch` first when the
version is not yet in the store), so the single command above reproduces the
pin. Leaving `PDK_ROOT` unset is load-bearing: ciel installs to
`~/.ciel/<variant>` — the store `sim/pdk.json`'s `default_pdk_root` names —
but would install to `$PDK_ROOT` instead if it were set.

**Pinned PDK version** (see `sim/pdk.json`, the single source of truth this
repo's harness reads back):

- PDK family: `sky130`
- open_pdks build commit: `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`
- Variant: `sky130A`
- Chosen because: this is the same open_pdks commit the sibling
  `sky130-bandgap` repo pins and the fleet's `eda-sim` PDK manifest
  (`2AMLogic/klayout-tools`, `docker/eda-sim/pdk-versions.json)`, so PVT/model
  provenance stays consistent across the 2AM Logic canary ports and the batch
  fleet's own workers. ciel is the maintained successor to volare (whose PDK
  release feed stopped in Aug 2025); the same-engine two-PDK measurement
  behind the move is `sim/loop-gain/diagnostics/issue-767/` (DR-015).

**Pinned tool versions** (`tools` block of the same `sim/pdk.json`, issue #291):
ngspice `47` (the upstream `ngspice-47` release, which CI source-builds from a sha256-verified tarball via
`.github/scripts/install-ngspice`, issue #645 — the version the batch workers ran the 2026-12-04 campaign on;
Ubuntu 26.04's apt `ngspice` is `45.2+ds-1`, off the pin), xschem `3.4.7` (the fleet pin, per 2AMLogic/2am#7275; CI
source-builds it via `.github/scripts/install-xschem`, issue #639).
To put the pinned ngspice on a Debian/Ubuntu host yourself: `bash .github/scripts/install-ngspice` builds the
same release into `$RUNNER_TEMP/ngspice` (else `$TMPDIR/ngspice`, else `/tmp/ngspice`) and prints the `bin`
directory to add to `PATH`; `bash .github/scripts/install-ngspice --check` then verifies the install.
`--check-env` prints a named
`WARN <tool> drifted from declared X to Y` when the installed tool differs;
`--check-env --require-pdk` (and so `sim/selftest.sh --require-pdk`, as the CI
`pdk-smoke` job runs it) turns that into a FAIL. Every evidence record's
`tools` block carries the declared versions and an `on_baseline` flag. Bumping
the baseline is a deliberate edit to `sim/pdk.json`, never a side effect.

After `ciel enable`, confirm the variant resolved:

```sh
ls -la ~/.ciel | grep sky130
# sky130A -> ciel/sky130/versions/f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7/sky130A
```

## 2. Environment check

```sh
python3 sim/bin/corner-run.py --check-env
```

Expected output: `ngspice`, `xschem`, `ciel` each report `OK` with a
version string, and `PDK` reports `OK` with the resolved path and
`matches sim/pdk.json pin`. Exit code `0`. If anything reports `MISSING`,
fix that specific piece (missing tool on `PATH`, or PDK not enabled per step
1) before continuing — `--check-env` never touches the toolchain, it only
diagnoses it.

`PDK_ROOT`/`PDK` resolution order (same for `--check-env`, the corner runner,
and interactive use): `$PDK_ROOT` env → `ciel path --pdk-family sky130 <pinned
commit>` → `default_pdk_root` in `sim/pdk.json`; `$PDK` env → `variant` in
`sim/pdk.json`. A host carrying a legacy volare store alongside ciel's never
has it consulted implicitly: the volare root is not a search root, so the
first-match-wins ambiguity `klt` warns about cannot arise here.

## 3. Sim harness selftest (end-to-end xschem + ngspice)

```sh
sim/selftest.sh --quick
```

Runs, in order: (1) `sim/tests/`'s PDK-free unit tests for the corner
runner's pure helpers, (2) the environment check from step 2 — skips stage 3
gracefully if the toolchain/PDK are unavailable, unless `--require-pdk` is
passed, and (3) a real 3-point PVT subset of `sim/pdk-smoke` — actual
`xschem` netlisting and `ngspice` simulation, not a stub, run with
`--no-write` so it does not mint new append-only evidence on every
invocation. Expect `PASS: harness is functional end to end.` and exit `0`.

To run the full 45-point PVT matrix and mint a real evidence record instead:

```sh
python3 sim/bin/corner-run.py sim/pdk-smoke
```

This writes `sim/pdk-smoke/records/<record-id>.{md,json}`, a netlist
snapshot, and 45 per-corner logs — see `sim/README.md` for the full record
format and the append-only rule.

### Driving the tools by hand

```sh
source sim/bin/pdk-env.sh      # exports PDK_ROOT, PDK, SKY130_MODEL_LIB, XSCHEM_RCFILE
xschem --rcfile "$XSCHEM_RCFILE" sim/pdk-smoke/testbench/tb_pdk_smoke.sch
cp sim/spiceinit ./.spiceinit  # ngspice needs these settings to read PDK libs
```

## 4. Layout: klt DRC/LVS trivial-cell flow

**Start with the trivial cell** — this step proves the `klt` layout/DRC/LVS
driver works on this repo, on a trivial known-good cell, before you point it
at the real block. The LDO's own layout does exist: `layout/ldo-core/` holds
a placed-and-routed layout generated from `design/ldo_3v3in_1v8out.sch`'s own
xschem netlist, with its own DRC-clean and LVS-match records (newest ids in
`layout/ldo-core/reports/LATEST` and `LATEST-LVS`). Its drivers are
`layout/bin/run-ldo-layout-flow.sh` and `layout/bin/run-ldo-lvs-flow.sh` —
see `layout/README.md` § "Extending to the LDO core".

```sh
layout/bin/setup-venv.sh          # once, or after bumping layout/requirements.txt
layout/bin/run-trivial-cell-flow.sh
```

Writes a fresh, timestamped record under
`layout/trivial-cell/reports/<record-id>/` and updates
`layout/trivial-cell/reports/LATEST`. Read that record's `record.md` — expect
`## Overall verdict: PASS` with all four checkboxes checked (DRC clean, LVS
match on the known-good reference, LVS mismatch on both negative controls).
See `layout/README.md` for the full flow explanation and directory layout.

## 5. Full repo check (headless, no PDK)

```sh
npm run check:ci
```

Runs JSON syntax checks on every `sim/**/*.json`, shell syntax checks
(`bash -n`) on the harness scripts, `py_compile` over every tracked Python
file under `sim/`/`layout/`, `sim/tests/`'s unit suite, and the embedded-quote
xschem authoring check. Headless — does not need the PDK or `klt` installed,
so this is what CI runs on every push (see `.github/workflows/ci.yml`); steps
2-4 above (which do need the toolchain and PDK) run in CI's separate
PDK-gated `pdk-smoke` job (nightly / manual dispatch / opt-in via the
`run-pdk-smoke` PR label).

## Troubleshooting

- **`SKYWATER_MODELS: unable to resolve variable`** / the `.lib` path in a
  netlisted deck is literally `$::SKYWATER_MODELS/...` (not expanded to a
  real path): `PDK_ROOT`/`PDK` aren't exported in the shell running
  `xschem`, or the `--rcfile sim/xschemrc` flag was omitted.
- **`Warning: PDK_ROOT environment variable is set but path not found`**
  (printed by the PDK's own `xschemrc`): `$PDK_ROOT`/`$PDK` don't resolve to
  a real install, or `ciel enable` hasn't been run for the pinned hash
  above.
- **xschem opens a GUI window instead of running headless**: pass `-x`
  (no X) in addition to `-n -q` when driving `xschem` by hand — the corner
  runner already does this.
- **`corner-run.py: error: installed PDK ... but sim/pdk.json pins ...`**:
  a different open_pdks commit is enabled than the one pinned in
  `sim/pdk.json`. Either `ciel enable` the pinned commit (step 1), or pass
  `--allow-pdk-mismatch` if a deliberate mismatch run is intended (the
  record will say so).
- **`run-trivial-cell-flow.sh: ... klt not found`**: run
  `layout/bin/setup-venv.sh` first (it installs the pinned `klt` build into
  `layout/.venv`, gitignored).
