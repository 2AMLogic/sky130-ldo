"""The batch backend's declarative allowlist (issue #831).

Extracted verbatim from `_batch_backend.py`: the pinned manifest-shape data
(`BATCH_ALLOWLIST`), the refusal text every batch refusal ends with
(`BATCH_REFUSAL_HINT`) and the request-group record (`BatchGroup`). Pure data
-- nothing here executes, netlists or validates; the gates that read it live
in `_batch_adapters.py` and the execution that groups by it in
`_batch_backend.py`. Keeping it apart isolates a manifest pin rotation (a
bench change) from the backend's execution and response-normalization logic.

`_batch_backend.py` re-exports every public name below, so
`corner_run.<name>` and `_batch_backend.<name>` keep resolving unchanged.

Standard library only, matching every `sim/bin/*.py` script's own convention.
"""

from __future__ import annotations

from dataclasses import dataclass

from _corner_model import Corner

__all__ = ["BATCH_ALLOWLIST", "BATCH_REFUSAL_HINT", "BatchGroup"]

#
# BOUNDED on purpose: only the unchanged `pdk-smoke` shape (one `op` analysis,
# two scalar measurements), the `load-transient` COUT/ESR window grid
# (issue #326: one single-step `tran` request per supply x leg, see
# sim/bin/batch_window_grid.py), the `dropout-vs-load` cold-start crossing
# (issue #374: one single-step `tran ... uic` request per supply, see
# sim/bin/batch_dropout.py) and the `startup` ramp-trace grid (issue #336:
# one scalar-`tran` request per supply x leg with `options.waveforms`, the
# ramp traces returned as waveform artifacts and graded locally, see
# sim/bin/batch_startup_ramp.py) may use it. Every other manifest is refused
# before any netlisting, submission or local ngspice -- see sim/README.md
# "Batch backend". The local path above is untouched; this section only adds a
# second way to obtain the same per-corner result dicts.

BATCH_ALLOWLIST = {
    "pdk-smoke": {
        "analyses": ["op"],
        "measurements": [("vgs", "v(vg)"), ("isup", "-i(v1)")],
    },
    # Shape: a `window_grid` whose leg_analyses translate to a klt step, every
    # measurement per-leg, and no deck-level analysis (comments only).
    "load-transient": {"window_grid": True},
    # Shape (issue #336): a `window_grid` + `ramp_monotonicity` whose leg
    # block translates to a scalar per-leg `tran` request (one request per
    # supply x leg; leg element values baked into the request netlist, the
    # leg's wrdata trace returned as the corner's waveform artifact via
    # `options.waveforms` and rebuilt/graded locally by
    # sim/bin/ramp_monotonicity.py). The manifest shape the translation
    # relies on is pinned by `check_ramp_trace_shape`, not by digests: the
    # wrdata signal, the leg ids and the checker settings must match the
    # ramp block exactly, or the backend refuses before any submission.
    "startup": {"window_grid": True, "ramp_traces": True},
    # Shape (issue #374): one cold-start `tran ... uic`, td-delayed crossing /
    # window-avg `meas tran` cards, graded expressions over those cards, and
    # the stimulus below sent verbatim in the netlist. RENEWAL: the manifest
    # is pinned by the record input-fingerprint digests of its execution
    # sections (analyses, measurements incl. bounds/inclusivity, matrix), so
    # ANY intentional change to them refuses the batch backend until the
    # translation is re-validated (sim/tests/test_batch_dropout_374.py) and
    # these digests are updated deliberately.
    "dropout-vs-load": {
        "cold_start_crossing": True,
        "manifest_sections": {
            "analyses": "bce00b423fb13bf2c527284fcf14780e6bcbfbc0417eaf652f54f538407a71c8",
            "measurements": "9c84c875c74b59ddf3bd20af49497817d30c0c250ade790ca1778949f22d7b19",
            "matrix": "639e50d5a920cef70120de11fefa3ffc5bf53f0446c56a853f87c39e95976b21",
        },
        "stimulus": [
            "VVIN VIN 0 PWL(0 0 100u 'vsup' 6m 'vsup' 14m 'vsup-2.13')",
            "VEN EN 0 PULSE(0 'vsup' 100u 1u 1u 100 200)",
            "ILOAD VOUT 0 PWL(0 0 2.5m 0 2.6m 50m)",
        ],
    },
    # Shape (issue #379): four independent cold-start endpoint points, each its
    # own single-step `tran ... uic` request (the per-point VIN / EN PWL / load
    # state travels in the request netlist; see sim/bin/batch_line_regulation.py).
    # RENEWAL: pinned exactly like dropout-vs-load, by the record
    # input-fingerprint digests (sim/tests/test_batch_line_regulation_379.py).
    "line-regulation": {
        "endpoint_adapter": True,
        "manifest_sections": {
            "analyses": "0cfeeac0f4e21500b2c5cca10b68e5d15ebc0e8a1c70a24fb917bd99d9938c48",
            "measurements": "6eae44b4f597147dc34d973ba0c061c5418708fef80a14a43d525dac2ed300fb",
            "matrix": "639e50d5a920cef70120de11fefa3ffc5bf53f0446c56a853f87c39e95976b21",
        },
        # the baseline (pre-`alter`) source lines each request rewrites
        "stimulus": [
            "VVIN VIN 0 3.3",
            "VEN EN 0 dc 0 pwl(0 0 100u 0 101u 3.3 10 3.3)",
            "ILOAD VOUT 0 1m",
        ],
        "baseline_iload": "1m",
    },
    # Shape (issue #381): TWO independent cold-start endpoints (no load, then
    # 50 mA), each its own single-step `tran ... uic` request. VIN and full-rail
    # EN stay the corner supply (`'vsup'`); only the load differs per request
    # (see sim/bin/batch_load_regulation.py). RENEWAL: pinned like
    # line-regulation, by the record input-fingerprint digests
    # (sim/tests/test_batch_load_regulation_381.py).
    "load-regulation": {
        "endpoint_adapter": True,
        "adapter_kind": "load-regulation",
        "manifest_sections": {
            "analyses": "e9064e2b26967ccb49de8a1b37e684c2a3cc4c44b0f83d12f01559ad04f7cfdb",
            "measurements": "1637b3f8f570b4f7cc458b2d82d3cdb8268cf1fea8f7db7a3dbbccf64ef25f76",
            "matrix": "639e50d5a920cef70120de11fefa3ffc5bf53f0446c56a853f87c39e95976b21",
        },
        # the baseline (pre-`alter`) source lines each request rewrites
        "stimulus": [
            "VVIN VIN 0 'vsup'",
            "VEN EN 0 dc 0 pwl(0 0 100u 0 101u 'vsup' 10 'vsup')",
            "ILOAD VOUT 0 0",
        ],
        "baseline_iload": "0",
    },
    # Shape (issue #213): the same TWO cold-start endpoints as load-regulation
    # (no load, then 50 mA; VIN and full-rail EN on the corner supply), each
    # with an `avg v(vout)` and an `avg i(vvin)` card (sim/bin/batch_iq.py).
    # RENEWAL: pinned like load-regulation (sim/tests/test_batch_iq_213.py).
    "iq": {
        "endpoint_adapter": True,
        "adapter_kind": "iq",
        "manifest_sections": {
            "analyses": "f3dba2c7ad5486123fbfddb60fcc5d731eb31a72dc4545cbbd699c239c3a263a",
            "measurements": "b9fb2b2a0068ef936c8b669deb20ec0ce4878f51fffcd8aefb766aa0d1fe2dc1",
            "matrix": "639e50d5a920cef70120de11fefa3ffc5bf53f0446c56a853f87c39e95976b21",
        },
        "stimulus": [
            "VVIN VIN 0 'vsup'",
            "VEN EN 0 dc 0 pwl(0 0 100u 0 101u 'vsup' 10 'vsup')",
            "ILOAD VOUT 0 0",
        ],
        "baseline_iload": "0",
    },
    # Shape (issue #177, reordered by #647): the THREE chained legs of the
    # current-limit bench as ONE three-step `analysis_steps[]` request per
    # supply group (sim/bin/batch_current_limit.py) -- leg 2 FIRST (the
    # seeded dc leg leads the deck, issue #647): `alter rload = 1e12` +
    # `alter rforce = 1m` + the `dc vforce 0 1.75 0.125` sweep + find cards;
    # then leg 1, `alter rload = 36` + `alter rforce = 1e12` (baseline
    # restored) + cold-start `tran 5u 1.0m uic` + window cards; then leg 3,
    # `alter rforce = 1m` (the short is applied through the forcing branch)
    # + cold-start `tran 500n 3.0m uic` whose VFORCE PWL applies and holds
    # the short -- the alters are cumulative, which is why the legs are one
    # request, not three. The manifest's graded expressions are already
    # plot-qualified (`tran1.vout_50ma`, `1000*dc1.ilim_short`, ...) and
    # travel verbatim as klt derived measurements; step names follow content
    # (dc1, tran1, tran2), not position. RENEWAL: pinned like the endpoint
    # adapters, by the record input-fingerprint digests
    # (sim/tests/test_batch_current_limit_177.py).
    "current-limit": {
        "chained_steps": True,
        "manifest_sections": {
            "analyses": "cf6ad58bd847ff0db131daf23d6a2ed644a1ec54723054fd82472c57e2589789",
            "measurements": "356180bb130fc6adbb882cfce66ffa7d021e5fc3854eb9cf4894001275c92eb5",
            "matrix": "639e50d5a920cef70120de11fefa3ffc5bf53f0446c56a853f87c39e95976b21",
        },
        # the stimulus / load elements each request's netlist must declare
        # (leg 1 runs at exactly these baseline values; legs 2/3 alter from
        # here -- leg 2 first, then leg 1 restores, then leg 3 re-alters
        # rforce, issue #647). The IC_SEED `.nodeset` card the seeded dc leg
        # depends on is pinned separately by the adapter
        # (batch_current_limit.NODESET_CARD), verbatim like these lines.
        "stimulus": [
            "VVIN VIN 0 'vsup'",
            "VEN EN 0 dc 'vsup' pwl(0 0 100u 0 101u 'vsup' 10 'vsup')",
            "RLOAD VOUT 0 36 m=1",
            "RFORCE VOUT VF 1e12 m=1",
            "VFORCE VF 0 dc 1.8 pwl(0 1.8 1m 1.8 1.001m 0 10 0)",
        ],
    },
    # Shape (issue #755): the enable -> shutdown cycle plus three EN = 0
    # operating points as ONE four-step `analysis_steps[]` request per supply
    # group (sim/bin/batch_enable_shutdown.py): `tran 5u 4.5m` + four
    # `meas tran` cards (tran1), then op1 (output free), op2 (`alter rforce =
    # 1m`) and op3 (`alter vforce = 1.8`, rforce kept). The manifest's op
    # plot-vector expressions travel as op-step `expr` measurements with
    # `meas_<name>` derived rows over them. RENEWAL: pinned like the other
    # adapters (sim/tests/test_batch_enable_shutdown_755.py).
    "enable-shutdown": {
        "chained_steps": True,
        "adapter_kind": "enable-shutdown",
        "manifest_sections": {
            "analyses": "d6150860fa2d9794127310ccd6a971ce484092f72674030d8b826ba05cae2ef9",
            "measurements": "167b59c9baf58ce4562520f114444ca6599ee9d4392762cc7c0aa5d1ea93bc33",
            "matrix": "639e50d5a920cef70120de11fefa3ffc5bf53f0446c56a853f87c39e95976b21",
        },
        "stimulus": [
            "VVIN VIN 0 'vsup'",
            "VEN EN 0 dc 0 pwl(0 0 100u 0 101u 'vsup' 2m 'vsup' 2.001m 0 10 0)",
            "VVREF VREF 0 1.2",
            "COUT VOUT VESR 1u m=1",
            "RESR VESR 0 10m m=1",
            "RLOAD VOUT 0 1e12 m=1",
            "RFORCE VOUT VF 1e12 m=1",
            "VFORCE VF 0 0",
        ],
    },
    # Shape (issue #754): the 18-leg closed-loop-injection `ac_leg_grid`,
    # translated to ONE `analysis_steps[]` request per supply x ESR group
    # (`esr10m` / `esr500m` / `esr0`, six legs each; sim/bin/batch_loop_gain.py).
    # `HESR` (a CCVS klt's step `alter` cannot retarget) is rewritten in each
    # group's request netlist; C_out and R_load are explicit step `alter`s; PM /
    # GM / fc / dcgain / vout_seed are graded locally from the returned step
    # cards. RENEWAL: pinned like the other adapters, by the record
    # input-fingerprint digests -- which do NOT hash `ac_leg_grid`, so the
    # adapter additionally replays the deck against it
    # (sim/tests/test_batch_loop_gain_754.py).
    "loop-gain": {
        "ac_leg_grid": True,
        "manifest_sections": {
            "analyses": "11991d09a5e99ac6fe50988a4fc82b7185821841524d538e8e23ca2aa7fd8b38",
            "measurements": "23e68cf3de6b78e431d8325d3c276936f3355ac2f1d7cc106fe5c035b2ec95cc",
            "matrix": "639e50d5a920cef70120de11fefa3ffc5bf53f0446c56a853f87c39e95976b21",
        },
        # the baseline top-level cards each request starts from (HESR's gain is
        # rewritten per ESR group; the `.nodeset` seed is pinned verbatim by
        # batch_loop_gain.NODESET_CARD)
        "stimulus": [
            "VVIN VIN 0 'vsup'",
            "VEN EN 0 'vsup'",
            "VVREF VREF 0 DC 1.2 AC 1",
            "COUT VOUT VESR 0.33u m=1",
            "VESRSENSE VESR VESRS 0",
            "HESR VESRS 0 VESRSENSE 10m",
            "RLOAD VOUT 0 36 m=1",
        ],
    },
    # Shape (issue #786): the graded two-load PSRR campaign as ONE four-step
    # `analysis_steps[]` request per supply group (sim/bin/batch_psrr_dc.py):
    # `op1` + `ac1` (`ac lin 3 1e3 1e5`) at the schematic's 1.8 kOhm load, then
    # `alter rload = 36` with `op2` + `ac2`. The deck's `let` vectors travel as
    # ac-step `expr` measurements; the six manifest rows are `meas_<name>`
    # derived results, graded locally. The AC stimulus (VVIN AC 1; EN carries
    # none), the output network and the IC_SEED `.nodeset` are pinned in the
    # netlist. RENEWAL: pinned like the other chained adapters, by the record
    # input-fingerprint digests (sim/tests/test_batch_psrr_dc_786.py).
    "psrr-dc": {
        "chained_steps": True,
        "adapter_kind": "psrr-dc",
        "manifest_sections": {
            "analyses": "d551358174b77f05918cca07ca2e0d266c6bc48aea26c1fe513c0e4498c1b38a",
            "measurements": "76b7faf3b26ef53e9e52a223e5fff63a3e044ab1d3c3a005a18652d631f67a0e",
            "matrix": "639e50d5a920cef70120de11fefa3ffc5bf53f0446c56a853f87c39e95976b21",
        },
        "stimulus": [
            "VVIN VIN 0 DC 'vsup' AC 1",
            "VEN EN 0 'vsup'",
            "VVREF VREF 0 1.2",
            "COUT VOUT VESR 1u m=1",
            "RESR VESR 0 10m m=1",
            "RLOAD VOUT 0 1.8k m=1",
        ],
    },
}

BATCH_REFUSAL_HINT = (
    "the batch backend is bounded to the unchanged sim/pdk-smoke shape (one `op` "
    "analysis, scalar measurements), the sim/load-transient COUT/ESR window "
    "grid (one `tran` step per leg) and the validated sim/dropout-vs-load "
    "cold-start crossing (one `tran ... uic` step per supply) and the validated "
    "sim/line-regulation endpoints (four single-step `tran ... uic` requests per "
    "supply) and the validated sim/load-regulation endpoints (two single-step "
    "`tran ... uic` requests per supply) and sim/iq's two cold-start endpoints "
    "(two single-step `tran ... uic` requests per supply) and sim/current-limit's "
    "three chained legs (one three-step `analysis_steps[]` request per supply) "
    "and sim/enable-shutdown's enable cycle + three EN = 0 operating points "
    "(one four-step `analysis_steps[]` request per supply) "
    "and the sim/startup ramp-trace grid "
    "(one scalar `tran` request per leg with `options.waveforms`, issue #336) "
    "and the sim/loop-gain 18-leg AC grid (one `analysis_steps[]` request per "
    "supply x ESR group, issue #754) "
    "and sim/psrr-dc's two-load op + AC pairs "
    "(one four-step `analysis_steps[]` request per supply, issue #786); "
    "every other "
    "experiment, including the other transient/AC/DC-sweep and mc-* manifests, "
    "stays on the local backend (see sim/README.md, \"Batch backend\")"
)


@dataclass
class BatchGroup:
    key: str
    supply_v: float
    corners: list[Corner]  # the selected points this request covers
    process: list[str]
    temperature_c: list[float]
    leg: str | None = None  # window-grid leg this request runs (issue #326)
