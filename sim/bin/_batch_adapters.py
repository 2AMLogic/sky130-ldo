"""The batch backend's adapter layer (issue #831).

Extracted verbatim from `_batch_backend.py`: everything that decides WHETHER a
manifest may use the batch backend and HOW its deck translates into klt
`analysis_steps[]` -- the per-adapter predicates (`is_*`), the deck / step
translators, the manifest shape gates (`check_*_batch_shape`,
`check_batch_supported`) with the shared stimulus-pin netlist gate, and the
adapter provenance helpers. Pure translation and validation over the
declarative pins in `_batch_allowlist.py`: nothing here submits a request or
reads a response; `_batch_backend.py` does that and re-exports every public
name below, so `corner_run.<name>` and `_batch_backend.<name>` keep resolving
unchanged.

Depends only on `_batch_allowlist`, `_corner_model`, `_record_common` and the
`batch_*` adapter modules; it never imports `_batch_backend`, so the sibling
chain stays acyclic.

Standard library only, matching every `sim/bin/*.py` script's own convention.
"""

from __future__ import annotations

import batch_current_limit as bcl
import batch_dropout
import batch_enable_shutdown as bes
import batch_iq as biq
import batch_loop_gain as blg
import batch_psrr_dc as bpd
import batch_line_regulation as blr
import batch_load_regulation as bld
import batch_startup_ramp as bsr
from batch_window_grid import TranslationError, leg_step, parse_leg_template
from _batch_allowlist import BATCH_ALLOWLIST, BATCH_REFUSAL_HINT
from _corner_model import Experiment, HarnessError, Measurement, leg_values, window_legs
from _record_common import pvt_input_sections

__all__ = [
    "ac_grid_deck",
    "batch_legs",
    "chained_deck",
    "chained_module",
    "chained_request_shape",
    "check_ac_leg_grid_batch_shape",
    "check_batch_supported",
    "check_chained_batch_shape",
    "check_cold_start_batch_shape",
    "check_endpoint_batch_shape",
    "check_window_grid_batch_shape",
    "cold_start_step",
    "endpoint_deck",
    "endpoint_module",
    "endpoint_step",
    "is_ac_leg_grid",
    "is_chained_steps",
    "is_cold_start_crossing",
    "is_enable_shutdown",
    "is_endpoint_adapter",
    "is_psrr_dc",
    "is_ramp_trace_grid",
    "leg_template_name",
    "loop_gain_adapter_info",
    "startup_ramp_adapter_info",
    "window_grid_step",
]


def is_cold_start_crossing(exp: Experiment) -> bool:
    """Whether the experiment runs through the issue #374 dropout adapter."""
    return bool(BATCH_ALLOWLIST.get(exp.slug, {}).get("cold_start_crossing"))


def cold_start_step(exp: Experiment) -> dict:
    """The klt `analysis_steps[]` entry for the cold-start crossing deck."""
    deck = batch_dropout.parse_deck((exp.raw.get("deck") or {}).get("analyses") or [])
    return batch_dropout.dropout_step(deck, [(m.name, m.expr, m.unit) for m in exp.measurements])


def _check_pinned_batch_shape(
    exp: Experiment, *, inner_shape: str, outer_shape: str, translate, err_types, step_noun: str,
) -> None:
    """The shared pinned-adapter manifest shape gate (issues #374 / #177 /
    #379): the structural translation must succeed AND the execution
    sections must still digest to the pinned values -- an intentional
    manifest change requires renewed validation, never a silent pass-through.
    `inner_shape` / `outer_shape` name the shape in the why-strings / the
    refusal, `translate` + `err_types` run and catch the adapter's deck
    translation, `step_noun` names what the deck fails to translate to."""
    allowed = BATCH_ALLOWLIST[exp.slug]
    why = None
    if exp.raw.get("window_grid") or any(m.leg is not None for m in exp.measurements):
        why = f"a window_grid / per_leg measurement is not part of the {inner_shape} shape"
    elif exp.raw.get("spread_checks"):
        why = f"spread_checks are not part of the validated {inner_shape} shape"
    else:
        try:
            translate(exp)
        except err_types as exc:
            why = f"deck does not translate to {step_noun} ({exc})"
    if why is None:
        got = pvt_input_sections(exp.raw, None)
        changed = [k for k, v in allowed["manifest_sections"].items() if got.get(k) != v]
        extra = sorted(set(got) - set(allowed["manifest_sections"]))
        if changed or extra:
            why = (
                f"manifest section(s) {changed + extra} changed since the adapter was validated "
                "(pinned digests in BATCH_ALLOWLIST); re-validate the translation and update "
                "the pins deliberately"
            )
    if why:
        raise HarnessError(
            f"--backend batch: {exp.slug!r} no longer has the validated {outer_shape} "
            f"shape ({why}): {BATCH_REFUSAL_HINT}"
        )


def check_cold_start_batch_shape(exp: Experiment) -> None:
    """Refuse a dropout manifest whose shape is not the validated one: the
    structural translation must succeed AND the execution sections must still
    digest to the pinned values (issue #374: an intentional manifest change
    requires renewed validation, never a silent pass-through)."""
    _check_pinned_batch_shape(
        exp,
        inner_shape="cold-start", outer_shape="cold-start crossing",
        translate=cold_start_step, err_types=batch_dropout.DropoutTranslationError,
        step_noun="a cold-start klt step",
    )


def is_endpoint_adapter(exp: Experiment) -> bool:
    """Whether the experiment runs through the issue #379 line-regulation
    endpoint adapter."""
    return bool(BATCH_ALLOWLIST.get(exp.slug, {}).get("endpoint_adapter"))


def is_chained_steps(exp: Experiment) -> bool:
    """Whether the experiment runs through the issue #177 current-limit
    chained-steps adapter."""
    return bool(BATCH_ALLOWLIST.get(exp.slug, {}).get("chained_steps"))


def is_enable_shutdown(exp: Experiment) -> bool:
    """Whether the chained-steps experiment is the issue #755 enable/shutdown
    bench (four steps, op-vector expressions) rather than #177's current-limit."""
    return BATCH_ALLOWLIST.get(exp.slug, {}).get("adapter_kind") == "enable-shutdown"


def is_psrr_dc(exp: Experiment) -> bool:
    """Whether the chained-steps experiment is the issue #786 PSRR bench."""
    return BATCH_ALLOWLIST.get(exp.slug, {}).get("adapter_kind") == "psrr-dc"


def chained_module(exp: Experiment):
    """The chained-steps adapter module for the experiment: psrr-dc (issue
    #786), enable-shutdown (issue #755), or, by default, current-limit (issue
    #177)."""
    if is_psrr_dc(exp):
        return bpd
    return bes if is_enable_shutdown(exp) else bcl


def chained_deck(exp: Experiment) -> list[bcl.Leg]:
    """The chained steps of the deck, parsed and with every graded
    expression checked against them (raises the adapter's translation error)."""
    mod = chained_module(exp)
    legs = mod.parse_deck((exp.raw.get("deck") or {}).get("analyses") or [])
    mod.check_measurements(legs, [(m.name, m.expr, m.unit) for m in exp.measurements])
    return legs


def chained_request_shape(exp: Experiment) -> dict:
    """The `analysis_steps[]` + derived-`measurements[]` shape of a chained
    request: the manifest's graded rows travel as `meas_<name>` results."""
    mod = chained_module(exp)
    legs = mod.parse_deck((exp.raw.get("deck") or {}).get("analyses") or [])
    meas = [(m.name, m.expr, m.unit) for m in exp.measurements]
    measurements = mod.request_measurements(legs, meas)
    return {
        "analysis_steps": mod.chained_steps(legs),
        "measurements": measurements,
    }


def check_chained_batch_shape(exp: Experiment) -> None:
    """Refuse a current-limit manifest whose shape is not the validated one:
    the structural translation must succeed AND the execution sections must
    still digest to the pinned values (issue #177, same discipline as the
    endpoint adapters)."""
    _check_pinned_batch_shape(
        exp,
        inner_shape="chained-steps", outer_shape="chained-steps",
        translate=chained_deck,
        err_types=(bcl.CurrentLimitTranslationError, bes.EnableShutdownTranslationError,
                   bpd.PsrrDcTranslationError, blr.EndpointTranslationError),
        step_noun="the chained klt steps",
    )


def is_ac_leg_grid(exp: Experiment) -> bool:
    """Whether the experiment runs through the issue #754 loop-gain adapter."""
    return bool(BATCH_ALLOWLIST.get(exp.slug, {}).get("ac_leg_grid"))


def ac_grid_deck(exp: Experiment) -> list[blg.Leg]:
    """The eighteen legs of the loop-gain deck, replayed against the
    manifest's `ac_leg_grid` and with every graded expression checked against
    them (raises LoopGainTranslationError)."""
    grid = exp.raw.get("ac_leg_grid")
    legs = blg.parse_deck((exp.raw.get("deck") or {}).get("analyses") or [], grid)
    blg.check_measurements(legs, [(m.name, m.expr, m.unit) for m in exp.measurements], grid)
    return legs


def check_ac_leg_grid_batch_shape(exp: Experiment) -> None:
    """Refuse a loop-gain manifest whose shape is not the validated one: the
    structural translation (deck replayed against `ac_leg_grid`) must succeed
    AND the execution sections must still digest to the pinned values (issue
    #754, same discipline as the other pinned adapters)."""
    _check_pinned_batch_shape(
        exp,
        inner_shape="ac-leg-grid", outer_shape="ac-leg-grid",
        translate=ac_grid_deck, err_types=blg.LoopGainTranslationError,
        step_noun="the 18-leg AC klt steps",
    )


def endpoint_module(exp: Experiment):
    """The endpoint-adapter module for the experiment: load-regulation (issue
    #381) or, by default, line-regulation (issue #379). Both raise
    blr.EndpointTranslationError."""
    kind = BATCH_ALLOWLIST.get(exp.slug, {}).get("adapter_kind")
    if kind == "iq":
        return biq
    return bld if kind == "load-regulation" else blr


def _endpoint_translation(exp: Experiment) -> tuple[list[blr.Endpoint], dict[str, str]]:
    """The parsed endpoints of the deck and the card -> unit map, from one
    validation pass over the graded expressions."""
    endpoints = endpoint_module(exp).parse_deck(
        (exp.raw.get("deck") or {}).get("analyses") or [], BATCH_ALLOWLIST[exp.slug]["baseline_iload"]
    )
    units = blr.check_measurements(endpoints, [(m.name, m.expr, m.unit) for m in exp.measurements])
    return endpoints, units


def endpoint_deck(exp: Experiment) -> list[blr.Endpoint]:
    """The endpoints of the deck (four line-regulation, two load-regulation),
    parsed and with every graded expression checked against them (raises
    EndpointTranslationError)."""
    return _endpoint_translation(exp)[0]


def endpoint_step(exp: Experiment, endpoint_id: str) -> dict:
    """The klt `analysis_steps[]` entry for one endpoint request."""
    endpoints, units = _endpoint_translation(exp)
    ep = next(e for e in endpoints if e.step_name == endpoint_id)
    return blr.endpoint_step(ep, units)


def check_endpoint_batch_shape(exp: Experiment) -> None:
    """Refuse a line-regulation manifest whose shape is not the validated one:
    the structural translation must succeed AND the execution sections must
    still digest to the pinned values (issue #379)."""
    _check_pinned_batch_shape(
        exp,
        inner_shape="endpoint", outer_shape=f"{exp.slug} endpoint",
        translate=endpoint_deck, err_types=blr.EndpointTranslationError,
        step_noun="cold-start endpoint steps",
    )


def batch_legs(exp: Experiment) -> list[str] | None:
    """Per-request leg ids a batch run splits into: window-grid legs, or the
    line-regulation endpoint ids; None for any other allowlisted experiment."""
    if is_endpoint_adapter(exp):
        return [e.step_name for e in endpoint_deck(exp)]
    if is_ac_leg_grid(exp):
        return list(blg.GROUP_KEYS)
    if not BATCH_ALLOWLIST.get(exp.slug, {}).get("window_grid"):
        return None
    return [leg["id"] for leg in window_legs(exp.raw)]


def is_ramp_trace_grid(exp: Experiment) -> bool:
    """A window-grid experiment whose per-leg ramp traces must come back from
    the batch run (issue #336 startup): each leg is a scalar-`tran` request
    with `options.waveforms`, and the ramp condition is graded locally from
    the returned waveform artifact."""
    return bool(
        BATCH_ALLOWLIST.get(exp.slug, {}).get("ramp_traces") and exp.raw.get("ramp_monotonicity")
    )


def leg_template_name(m: Measurement) -> str:
    """The manifest template name of an expanded per-leg measurement."""
    suffix = "__" + str(m.leg)
    return m.name[: -len(suffix)] if m.name.endswith(suffix) else m.name


def window_grid_step(exp: Experiment, leg_id: str) -> dict:
    """The klt `analysis_steps[]` entry for one window-grid leg (issue #326)."""
    grid = exp.raw["window_grid"]
    leg = next(x for x in grid["legs"] if x["id"] == leg_id)
    template = parse_leg_template(grid["leg_analyses"])
    meas = [(leg_template_name(m), m.expr, m.unit) for m in exp.measurements if m.leg == leg_id]
    return leg_step(template, leg_id, leg_values(grid, leg), meas)


def check_window_grid_batch_shape(exp: Experiment) -> None:
    grid = exp.raw.get("window_grid")
    why = None
    if not grid or not window_legs(exp.raw):
        why = "no window_grid legs declared"
    elif any(
        ln.strip() and not ln.strip().startswith("*")
        for ln in (exp.raw.get("deck") or {}).get("analyses") or []
    ):
        why = "deck.analyses carries commands outside the leg block"
    elif any(m.leg is None for m in exp.measurements):
        why = "a measurement is not per-leg (it would need a deck-level analysis)"
    elif exp.raw.get("spread_checks"):
        why = "spread_checks are not defined for per-leg batch requests"
    else:
        try:
            for leg in window_legs(exp.raw):
                window_grid_step(exp, leg["id"])
        except (TranslationError, KeyError, StopIteration) as exc:
            why = f"window_grid leg block does not translate to a klt step ({exc})"
    if why:
        raise HarnessError(
            f"--backend batch: {exp.slug!r} no longer has the supported window-grid "
            f"shape ({why}): {BATCH_REFUSAL_HINT}"
        )


def check_batch_supported(exp: Experiment) -> None:
    """Refuse an experiment outside the batch allowlist, before any work."""
    allowed = BATCH_ALLOWLIST.get(exp.slug)
    if allowed is None:
        raise HarnessError(
            f"--backend batch does not support experiment {exp.slug!r}: {BATCH_REFUSAL_HINT}"
        )
    deck = exp.raw.get("deck") or {}
    if exp.raw.get("ramp_monotonicity") and not allowed.get("ramp_traces"):
        raise HarnessError(
            f"--backend batch does not support {exp.slug!r}: waveform post-processing "
            f"(ramp_monotonicity) is local-only: {BATCH_REFUSAL_HINT}"
        )
    if allowed.get("ramp_traces") and not exp.raw.get("ramp_monotonicity"):
        # The ratified startup method grades a ramp condition on every leg;
        # a startup manifest without the block would qualify nothing.
        raise HarnessError(
            f"--backend batch: {exp.slug!r} declares no ramp_monotonicity block; "
            f"the trace-returning shape requires it: {BATCH_REFUSAL_HINT}"
        )
    if allowed.get("window_grid"):
        check_window_grid_batch_shape(exp)
        if allowed.get("ramp_traces"):
            try:
                bsr.check_ramp_trace_shape(exp)
            except bsr.StartupRampError as exc:
                raise HarnessError(
                    f"--backend batch: {exp.slug!r} does not have the supported "
                    f"ramp-trace shape ({exc}): {BATCH_REFUSAL_HINT}"
                ) from exc
        return
    if allowed.get("cold_start_crossing"):
        check_cold_start_batch_shape(exp)
        return
    if allowed.get("endpoint_adapter"):
        check_endpoint_batch_shape(exp)
        return
    if allowed.get("chained_steps"):
        check_chained_batch_shape(exp)
        return
    if allowed.get("ac_leg_grid"):
        check_ac_leg_grid_batch_shape(exp)
        return
    analyses = list(deck.get("analyses") or ["op"])
    meas = [(m.name, m.expr) for m in exp.measurements]
    if analyses != allowed["analyses"] or meas != allowed["measurements"]:
        raise HarnessError(
            f"--backend batch: {exp.slug!r} no longer has the supported smoke shape "
            f"(analyses {analyses}, measurements {meas}): {BATCH_REFUSAL_HINT}"
        )


def _pinned_netlist_spec(exp: Experiment) -> tuple[type, str, str, tuple[str, ...]] | None:
    """What the shared stimulus-pin gate runs `blr.check_netlist` with for
    `exp`'s adapter shape -- `(error_cls, context, baseline label,
    pinned_extra)`, the only thing the pinned adapters differ in -- or None
    for a shape with no pinned stimulus (pdk-smoke, the window grids). The
    branches keep the precedence the gate has always applied: an endpoint
    kind is read off `adapter_kind`, a chained one off `chained_steps`."""
    if is_cold_start_crossing(exp):
        return (batch_dropout.DropoutTranslationError, "a cold-start crossing request",
                "cold-start shape", ())
    if is_endpoint_adapter(exp):
        return (blr.EndpointTranslationError, "an endpoint request",
                f"{exp.slug} endpoint baseline", ())
    if is_ac_leg_grid(exp):
        return (blg.LoopGainTranslationError, "an AC leg-grid request", "ac-leg-grid baseline",
                (blg.NODESET_CARD,))
    if is_psrr_dc(exp):
        return (bpd.PsrrDcTranslationError, "a psrr-dc chained-step request",
                "chained-steps baseline", (bpd.NODESET_CARD,))
    if is_chained_steps(exp) and is_enable_shutdown(exp):
        return (bes.EnableShutdownTranslationError, "an enable/shutdown chained-step request",
                "chained-steps baseline", (bes.NODESET_CARD,))
    if is_chained_steps(exp):
        return (bcl.CurrentLimitTranslationError, "a current-limit chained-step request",
                "chained-steps baseline", (bcl.NODESET_CARD,))
    return None


def _check_pinned_netlist(exp: Experiment, body: list[str]) -> None:
    """The shared stimulus-pin netlist gate for every pinned batch adapter:
    `blr.check_netlist` (issue #379) over the adapter's pinned stimulus, and
    -- where the adapter seeds a solve -- its IC_SEED `.nodeset` card pinned
    verbatim (issue #647, `pinned_extra`). The spec is
    `_pinned_netlist_spec`'s; the refusal names the adapter's own baseline."""
    allowed = BATCH_ALLOWLIST[exp.slug]
    spec = _pinned_netlist_spec(exp)
    if spec is None:
        return
    error_cls, context, baseline, pinned_extra = spec
    try:
        blr.check_netlist(body, allowed["stimulus"], error_cls, context, pinned_extra=pinned_extra)
    except error_cls as exc:
        raise HarnessError(
            f"--backend batch: {exp.slug!r} netlist is not the validated {baseline} "
            f"({exc}): {BATCH_REFUSAL_HINT}"
        ) from exc


def loop_gain_adapter_info(exp: Experiment) -> dict:
    """Provenance of the issue #754 adapter for a batch record / dry run."""
    return blg.adapter_info(
        exp.raw, ac_grid_deck(exp), BATCH_ALLOWLIST[exp.slug], [m.name for m in exp.measurements]
    )


def startup_ramp_adapter_info(exp: Experiment) -> dict:
    """Provenance of the issue #336 trace-return adapter for a batch record."""
    return bsr.adapter_info(exp)
