# Resistance-graph recheck on the compact core (issue #1033)

Re-run of the `klt pex --resistance-graph` recheck with a release that carries
both 2AMLogic/klayout-tools#6964 (build caps) and #6899
(`--resistance-network`), on the compact-core GDS.

## Result

**`VIN` and `VOUT` are not graph-derived, so the re-mint condition is not met
and item 7 stays `unmet`.** No bench was run, no record was minted and no
citation moved.

| leg | caps raised | finished | graph-derived | `VIN` | `VOUT` |
|---|---|---|---|---|---|
| `default-caps/` (control) | none | yes, 95 s | 19 of 31 | `graph_too_large` | `graph_too_large` |
| `terminals-only-caps/` | terminals | yes, 182 s | 19 of 31 | `graph_too_large` | `graph_too_large` |
| `cells-default-caps/` | terminals, nodes, edges | yes, 2352 s | 20 of 31 | `graph_too_large` | `graph_too_large` |
| `raised-caps/` | all four | **no**, killed at 6000 s | unknown | no result | no result |

Every net is listed in [`per-net-results.md`](per-net-results.md).

### `VIN` and `VOUT`

The caps each rail exceeds (messages from the `extract-*` legs):

| net | default caps | terminal cap raised |
|---|---|---|
| `VIN` | 77 terminals exceed the 64 cap | `metal2` polygon needs up to 26,730 mesh cells, `metal3` 16,060 (cap 4096) |
| `VOUT` | `metal1` polygon needs up to 89,180 mesh cells, `metal2` 12,629 (cap 4096) | same |

With the mesh-cell cap raised too, neither has a result, graph-derived or
fallback, because the run does not finish. The side probe (`probe/`) shows
where the time goes on `VOUT`: the graph does build (113,808 nodes, 211,646
edges, about 13 minutes), and then a single injection solve ran for more than
31 minutes without returning. `VOUT` has 51 terminals, so it needs about 50
such solves. `VIN` (91,754 mesh pieces, 77 terminals in the sizes probe) is of
the same order. Its graph was not built to completion in any observed run.

Filed generically as
[2AMLogic/klayout-tools#11173](https://github.com/2AMLogic/klayout-tools/issues/11173),
with the reproduction in `upstream-repro/`.

### What the raised caps moved

Against the default-cap control, `cells-default-caps` moves **one** net:
`EA_OUT`, from `graph_too_large` (5242 nodes over the 5000 cap) to a reduced
network. Raising the terminal cap alone moves none. How many nets all four caps
would move is not known.

## Comparison with November

The 2026-11-20 diagnostic found 1 of 28 nets graph-derived. The layout, the PDK
pin, the tool release and the netlist mode (`--resistance-network`) have all
changed since, so the two counts are not a measure of any one of them.

## Method

See [`provenance.txt`](provenance.txt). `--extract-only` throughout: no ngspice,
no corner grid, no batch job. `sim/pex-post-layout/bin/run-pex.sh` still passes
neither `--resistance-network` nor the cap flags. A future 45-corner run must
add them, with the same values as the diagnostic that justifies it.
