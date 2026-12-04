"""Translate the thermal-hysteresis staircase into `klt sim` requests (issue #511).

PDK-free, standard library only. `sim/thermal/run_hysteresis.py` walks a
temperature staircase of SEPARATE fixed-stimulus transients (ngspice has no
time-varying TEMP). Each point is one `tran 400n 170u uic` whose observations
are the comparator output sampled at fixed instants, so it fits a single-step
`klt sim` request:

* the stimulus (supply, disturbance current IX, EN dip) travels in the request
  netlist as `.param` cards -- the testbench already reads `vsup`, `ix_amp` and
  `en_dip`, exactly as `deck_text()` writes them for the local path;
* the process corner and temperature are klt corner axes (one process per
  request, a list of temperatures);
* the observations are `.meas tran ... find v(xldo.ts_cmp) at=<t>u` cards.
  Sampling is by interpolation (`find ... at`), where the local path uses the
  nearest saved sample; the 400 ns step keeps the two within a sample.

Issue #541 adds the dependent rounds (cold start, EN re-enable, disturbance
amplitude) after each corner's bracket is known; see `dependent_points()`.

Grading is local, from the raw card values. Adaptive bisection becomes ROUNDS:
`plan()` is a pure function of the recorded results, so a resumed run
reproduces the same next-round points.
"""

from __future__ import annotations

from itertools import pairwise

from _thermal_staircase import cold_enable_temps, tripped  # stdlib-only sibling: this module stays PDK-free

SCENARIOS = {  # name -> (disturbance amplitude A, want_lowest of the held predicate)
    "hot": (+0.5e-6, True),        # tripped state held?  -> T_reset
    "cold_exc": (-0.5e-6, False),  # untripped state held? -> T_trip
}
T_STOP_US, TSTEP = 170, "400n"
T_COLD, T_FORCED, T_HOLD, T_EN_LOW, T_REEN = 19, 39, 90, 108, 165
CARDS = {  # card name -> observation instant (us); the probe is the comparator output
    f"ts_cmp_{t}": t for t in (T_COLD, T_FORCED, T_HOLD)  # staircase / amplitude points (unchanged from #511)
}
CARDS_EXT = {f"ts_cmp_{t}": t for t in (T_COLD, T_FORCED, T_HOLD, T_EN_LOW, T_REEN)}  # cold / en points
IX_HOT = SCENARIOS["hot"][0]
AMPS_HOT, AMPS_COLD = (0.25e-6, 1.0e-6), (-0.25e-6, -1.0e-6)  # amplitude robustness (run_hysteresis.py [3])
PROBE = "v(xldo.ts_cmp)"
STEP_NAME = "tran1"
GRID = [130, 140, 150, 160, 170, 180, 190]
# Issue #231 operator ruling (option a): the ff deck does not converge at 190 C
# (timestep_too_small), so ff's bisection upper bound is lowered to the highest
# grid point at which it does (180 C).  A PDK-model extrapolation limit, not a
# spec change; other processes keep the full grid.
GRID_TOP_C = {"ff": 180}

# ---- Issue #908: load-aware VOUT turn-off and recovery grading -------------
# Ratified Output window (spec/target-spec.md, +/-2% of 1.800 V) and pre-declared
# output turn-off threshold (<= 10% of 1.800 V, strictly stronger than the DC
# deck's 0.9 V midpoint marker).  With COUT = 1 uF and RESR = 10 mOhm:
#   - 1.8 kOhm (~1 mA): passive discharge tau = 1.8 ms; 5*tau = 9.0 ms -> ~12 mV << 0.18 V.
#   - 36 Ohm (~50 mA):  passive discharge tau = 36 us;  1.5 ms = 41.7*tau -> < 1 mV << 0.18 V.
VOUT_REG_MIN_V = 1.764
VOUT_REG_MAX_V = 1.836
VOUT_OFF_MAX_V = 0.18
EN_MIN_FRAC = 0.9
DEFAULT_LIGHT_LOAD = "1.8k"
DEFAULT_RATED_LOAD = "36"

LOAD_PROFILES = {
    "1.8k": {
        "rload_ohm": 1800.0,
        "rload_spice": "1.8k",
        "tau_us": 1800.0,
        "nominal_i_load_ma": 1.0,
        "scenarios": {
            "cold_exc": {
                "ix_t1_us": 10, "ix_t1_end_us": 11,
                "ix_t2_us": 2000, "ix_t2_end_us": 2001,
                "t_pre_us": 1990, "t_post_us": 2050,
                "t_obs_start_us": 11000, "t_obs_end_us": 12500,
                "t_stop_us": 12500, "tstep": "2u",
            },
            "hot": {
                "ix_t1_us": 10, "ix_t1_end_us": 11,
                "ix_t2_us": 6000, "ix_t2_end_us": 6001,
                "t_pre_us": 5990, "t_post_us": 6050,
                "t_obs_start_us": 8000, "t_obs_end_us": 10000,
                "t_stop_us": 10000, "tstep": "2u",
            },
        },
    },
    "36": {
        "rload_ohm": 36.0,
        "rload_spice": "36",
        "tau_us": 36.0,
        "nominal_i_load_ma": 50.0,
        "scenarios": {
            "cold_exc": {
                "ix_t1_us": 10, "ix_t1_end_us": 11,
                "ix_t2_us": 2000, "ix_t2_end_us": 2001,
                "t_pre_us": 1990, "t_post_us": 2050,
                "t_obs_start_us": 3500, "t_obs_end_us": 5000,
                "t_stop_us": 5000, "tstep": "2u",
            },
            "hot": {
                "ix_t1_us": 10, "ix_t1_end_us": 11,
                "ix_t2_us": 2000, "ix_t2_end_us": 2001,
                "t_pre_us": 1990, "t_post_us": 2050,
                "t_obs_start_us": 3500, "t_obs_end_us": 5000,
                "t_stop_us": 5000, "tstep": "2u",
            },
        },
    },
}

VOUT_CARD_NAMES = (
    "en_min",
    "ts_cmp_pre", "vout_pre",
    "ts_cmp_post", "vout_post",
    "ts_cmp_obs_min", "ts_cmp_obs_max",
    "vout_obs_min", "vout_obs_max",
    "vout_end", "ts_cmp_end",
)


def load_profile(load_label: str) -> dict:
    if load_label not in LOAD_PROFILES:
        raise ValueError(f"unknown load {load_label!r}; expected one of {sorted(LOAD_PROFILES)}")
    return LOAD_PROFILES[load_label]


def vout_timing(load_label: str, scenario: str) -> dict:
    prof = load_profile(load_label)
    if scenario not in prof["scenarios"]:
        raise ValueError(f"vout grading supports {sorted(prof['scenarios'])}, got {scenario!r}")
    return dict(prof["scenarios"][scenario])


def vout_step(timing: dict) -> dict:
    t_pre = timing["t_pre_us"]
    t_post = timing["t_post_us"]
    t_obs_s = timing["t_obs_start_us"]
    t_obs_e = timing["t_obs_end_us"]
    return {
        "name": STEP_NAME,
        "analysis": {"kind": "tran", "args": f"{timing['tstep']} {timing['t_stop_us']}u uic"},
        "measurements": [
            {"name": "en_min", "spice": f".meas tran en_min min v(en) from=10u to={t_obs_e}u", "unit": "V"},
            {"name": "ts_cmp_pre", "spice": f".meas tran ts_cmp_pre find {PROBE} at={t_pre}u", "unit": "V"},
            {"name": "vout_pre", "spice": f".meas tran vout_pre find v(vout) at={t_pre}u", "unit": "V"},
            {"name": "ts_cmp_post", "spice": f".meas tran ts_cmp_post find {PROBE} at={t_post}u", "unit": "V"},
            {"name": "vout_post", "spice": f".meas tran vout_post find v(vout) at={t_post}u", "unit": "V"},
            {"name": "ts_cmp_obs_min", "spice": f".meas tran ts_cmp_obs_min min {PROBE} from={t_obs_s}u to={t_obs_e}u", "unit": "V"},
            {"name": "ts_cmp_obs_max", "spice": f".meas tran ts_cmp_obs_max max {PROBE} from={t_obs_s}u to={t_obs_e}u", "unit": "V"},
            {"name": "vout_obs_min", "spice": f".meas tran vout_obs_min min v(vout) from={t_obs_s}u to={t_obs_e}u", "unit": "V"},
            {"name": "vout_obs_max", "spice": f".meas tran vout_obs_max max v(vout) from={t_obs_s}u to={t_obs_e}u", "unit": "V"},
            {"name": "vout_end", "spice": f".meas tran vout_end find v(vout) at={t_obs_e}u", "unit": "V"},
            {"name": "ts_cmp_end", "spice": f".meas tran ts_cmp_end find {PROBE} at={t_obs_e}u", "unit": "V"},
        ],
    }


def grid_for(proc: str, top_c: dict[str, float] | None = None) -> list[float]:
    """Coarse grid for `proc`, truncated at its lowered upper bound if any.  A bound
    that is not itself a grid point (`--grid-top ff:185`) is appended as the top
    point, so a crossing above the historical ceiling can still be bracketed."""
    top = (GRID_TOP_C if top_c is None else top_c).get(proc)
    if top is None:
        return list(GRID)
    grid = [T for T in GRID if T <= top]
    return grid if top in grid else grid + [top]


def request_netlist(body: list[str], supply_v: float, ix_amp: float, en_dip: str = "vsup",
                    *, rload: str | None = None, ix_timing: dict | None = None) -> list[str]:
    """Request netlist: the same `.param`/`.option` header `deck_text()` emits,
    then the circuit body (the `.nodeset` card already dropped by the caller).
    Optional `rload` and `ix_timing` overrides are appended AFTER `body` so they
    override the testbench schematic's default `.param` card in ngspice."""
    lines = [
        f".param vsup={supply_v}",
        f".param ix_amp={ix_amp}",
        f".param en_dip={en_dip}",
        ".option wnflag=1",
        ".save all",
        *body,
    ]
    overrides = []
    if rload is not None:
        overrides.append(f"rload={rload}")
    if ix_timing is not None:
        overrides += [
            f"ix_t1={ix_timing['ix_t1_us']}u",
            f"ix_t1_end={ix_timing['ix_t1_end_us']}u",
            f"ix_t2={ix_timing['ix_t2_us']}u",
            f"ix_t2_end={ix_timing['ix_t2_end_us']}u",
        ]
    if overrides:
        lines.append(".param " + " ".join(overrides))
    return lines


def scenario_params(label: str) -> dict:
    """Stimulus of a point label: staircase `hot`/`cold_exc`, dependent `cold` / `en`,
    or an amplitude point `<hot|cold_exc>_ix<+-A>uA` (A in microamps, as the local run_id)."""
    if label in SCENARIOS:
        return {"base": label, "ix_amp": SCENARIOS[label][0], "en_dip": "vsup", "cards": CARDS}
    if label == "cold":  # EN rises from 0, no disturbance
        return {"base": "cold", "ix_amp": 0.0, "en_dip": "vsup", "cards": CARDS_EXT}
    if label == "en":  # `hot`, then EN dropped 101..115 us (DR-005 non-latching auto-restart)
        return {"base": "en", "ix_amp": IX_HOT, "en_dip": "0", "cards": CARDS_EXT}
    base, sep, amp = label.partition("_ix")
    if sep and base in SCENARIOS and amp.endswith("uA"):
        return {"base": base, "ix_amp": float(amp[:-2]) * 1e-6, "en_dip": "vsup", "cards": CARDS}
    raise ValueError(f"unknown point label {label!r}")


def amp_label(base: str, amp: float) -> str:
    return f"{base}_ix{amp * 1e6:+g}uA"


def dependent_points(reset: list[float], trip: list[float]) -> list[tuple[str, float]]:
    """(label, temperature) of the cold / en / amplitude points, a pure function of the
    recorded T_reset and T_trip brackets (run_hysteresis.py `[3]` and `[4]`), so a resumed
    run reproduces the same set.  The cold / en temperatures are the shared
    `_thermal_staircase.cold_enable_temps` schedule, the same one the local drivers use."""
    reset_mid, trip_mid = sum(reset) / 2, sum(trip) / 2
    pts = cold_enable_temps(reset_mid, trip_mid)
    out = [(lab, T) for lab in ("cold", "en") for T in pts]
    out += [(amp_label("hot", a), T) for a in AMPS_HOT for T in (reset[1], reset[0])]
    out += [(amp_label("cold_exc", a), T) for a in AMPS_COLD for T in (trip[0], trip[1])]
    return out


def step(cards: dict = CARDS) -> dict:
    return {
        "name": STEP_NAME,
        "analysis": {"kind": "tran", "args": f"{TSTEP} {T_STOP_US}u uic"},
        "measurements": [
            {"name": n, "spice": f".meas tran {n} find {PROBE} at={t}u", "unit": "V"} for n, t in cards.items()
        ],
    }


def build_request(netlist_path, process: str | list[str], temps: list[float], model: dict, spiceinit: list[str],
                  timeout_s: int, capacity_wait_s: int, cards: dict = CARDS,
                  *, step_spec: dict | None = None) -> dict:
    procs = [process] if isinstance(process, str) else list(process)
    return {
        "netlist": str(netlist_path),
        "engine": "ngspice",
        "models": model,
        "corners": {"process": procs, "temperature_c": list(temps)},
        "analysis_steps": [step_spec if step_spec is not None else step(cards)],
        "options": {"timeout_s": timeout_s, "keep_artifacts": True, "ngspice_init": spiceinit},
        "batch": {"capacity_wait_s": capacity_wait_s},
    }


def held(scenario: str, forced_v: float, hold_v: float, supply_v: float) -> bool:
    """The monotone hold predicate of run_hysteresis.Runner (tripped_held /
    untripped_held), from the two raw observations."""
    f, h = tripped(forced_v, supply_v), tripped(hold_v, supply_v)
    return (f and h) if scenario == "hot" else ((not f) and (not h))


def extract_values(measurements: list[dict], cards: dict = CARDS) -> tuple[dict[str, float], list[str]]:
    """Raw card values (V) from a klt corner's `measurements`, plus the reasons
    the point cannot count (missing, duplicate, non-finite, unexpected)."""
    got: dict[str, float] = {}
    reasons: list[str] = []
    for m in measurements:
        name = str(m.get("name", "")).rsplit(".", 1)[-1]
        if name not in cards:
            reasons.append(f"unexpected measurement {m.get('name')!r}")
            continue
        v = m.get("value")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or abs(v) == float("inf"):
            reasons.append(f"card {name} has no finite value ({v!r})")
        elif name in got:
            reasons.append(f"duplicate card {name}")
        else:
            got[name] = float(v)
    reasons += [f"card {n} missing" for n in cards if n not in got and not any(n in r for r in reasons)]
    return got, reasons


def plan(results: dict[float, bool], scenario: str, tol: float, grid: list[float] = GRID) -> dict:
    """Next step of one (corner, scenario) search, a pure function of the
    recorded `results` (temperature -> held). Mirrors the local flow: a coarse
    grid, then bisection of the bracket the grid implies until `tol`.

    Returns {"pending": [T...]} (points still to run this round), or
    {"done": True, "bracket": [lo, hi]}, or {"error": why}.
    """
    want_lowest = SCENARIOS[scenario][1]
    missing = [T for T in grid if T not in results]
    if missing:
        return {"pending": missing}
    flags = [results[T] for T in grid]
    if want_lowest:  # F..F T..T : lowest True
        ok = [i for i in range(len(grid)) if not any(flags[: i + 1])]
        if not ok:
            return {"error": f"{scenario}: held already at the coldest grid point {grid[0]} C (bracket start)"}
        lo_i = ok[-1]
        hi = next((grid[i] for i in range(lo_i + 1, len(grid)) if flags[i]), None)
    else:  # T..T F..F : highest True
        ok = [i for i in range(len(grid)) if all(flags[: i + 1])]
        if not ok:
            return {"error": f"{scenario}: not held at the coldest grid point {grid[0]} C (bracket start)"}
        lo_i = ok[-1]
        hi = next((grid[i] for i in range(lo_i + 1, len(grid)) if not flags[i]), None)
    if hi is None:
        return {"error": f"{scenario}: predicate never flips above {grid[lo_i]} C within the grid"}
    lo = grid[lo_i]
    while hi - lo > tol:
        mid = round((lo + hi) / 2, 4)
        if mid not in results:
            return {"pending": [mid]}
        ok_mid = results[mid]
        if want_lowest:
            lo, hi = (lo, mid) if ok_mid else (mid, hi)
        else:
            lo, hi = (mid, hi) if ok_mid else (lo, mid)
    return {"done": True, "bracket": [lo, hi]}


# ---- Issue #908: VOUT turn-off and recovery grading ------------------------

def _is_finite(v) -> bool:
    return not isinstance(v, bool) and isinstance(v, (int, float)) and v == v and abs(v) != float("inf")


def vout_in_window(v_min: float, v_max: float) -> bool:
    """True when the entire observation interval [v_min, v_max] lies within the
    ratified Output window [1.764, 1.836] V."""
    return (
        _is_finite(v_min) and _is_finite(v_max)
        and v_min <= v_max
        and VOUT_REG_MIN_V <= v_min
        and v_max <= VOUT_REG_MAX_V
    )


def vout_is_off(v_max: float) -> bool:
    """True when VOUT is at or below the declared output turn-off threshold."""
    return _is_finite(v_max) and v_max <= VOUT_OFF_MAX_V


def en_held(en_min: float, supply_v: float) -> bool:
    """True when EN stayed asserted (>= 90% of supply) across the full run."""
    return _is_finite(en_min) and _is_finite(supply_v) and en_min >= EN_MIN_FRAC * supply_v


def _extract_vout_fields(point: dict | None) -> tuple[dict | None, list[str]]:
    """Validate that `point` is a diagnostic-clean VOUT-graded record with all
    required finite scalar fields. Legacy comparator-only points are rejected."""
    if not isinstance(point, dict):
        return None, ["point record missing"]
    reasons: list[str] = []
    if point.get("grading_mode") != "vout" or not isinstance(point.get("vout_v"), dict):
        return None, ["legacy comparator-only point (missing VOUT measurements)"]
    if point.get("solver_diagnostic") is not None:
        reasons.append(f"solver diagnostic present: {point['solver_diagnostic']!r}")
    vsup = point.get("supply_v")
    en_min = point.get("en_min_v")
    rload = point.get("rload_ohm")
    ts_cmp = point.get("ts_cmp_v")
    vout = point.get("vout_v")
    if not _is_finite(vsup) or vsup <= 0:
        reasons.append(f"invalid supply_v ({vsup!r})")
    if not _is_finite(rload) or rload <= 0:
        reasons.append(f"invalid rload_ohm ({rload!r})")
    if not _is_finite(en_min):
        reasons.append(f"missing/non-finite en_min_v ({en_min!r})")
    if not isinstance(ts_cmp, dict):
        reasons.append("missing ts_cmp_v map")
        ts_cmp = {}
    required_keys = ("pre", "post", "obs_min", "obs_max", "end")
    for k in required_keys:
        if not _is_finite(ts_cmp.get(k)):
            reasons.append(f"missing/non-finite ts_cmp_v.{k}")
        if not _is_finite(vout.get(k)):
            reasons.append(f"missing/non-finite vout_v.{k}")
    if reasons:
        return None, reasons
    return {
        "supply_v": float(vsup),
        "rload_ohm": float(rload),
        "en_min_v": float(en_min),
        "ts_cmp": {k: float(ts_cmp[k]) for k in required_keys},
        "vout": {k: float(vout[k]) for k in required_keys},
        "temp_c": point.get("temp_c"),
    }, []


def _onset_order(cmp_crossed: bool, vout_left_initial: bool) -> str:
    """The samples can establish threshold crossings, but do not time their onsets."""
    if cmp_crossed and vout_left_initial:
        return "unresolved_both_moved_before_post"
    return "unresolved_from_samples"


def grade_turn_off_point(point: dict | None) -> dict:
    """Grade one heating-branch (`cold_exc`, above T_trip) point for VOUT turn-off.

    A point PASSES (class `transition`) only when the trace shows the whole
    regulated-to-off transition: EN held asserted throughout; initial state
    untripped AND VOUT regulated inside [1.764, 1.836] V before preparation
    removal; after removal, comparator trips and stays tripped over the
    observation window AND VOUT discharges to <= VOUT_OFF_MAX_V (0.18 V) over
    the observation window.

    Class `shutdown_from_power_up` requires a tripped comparator at `pre`, EN
    held asserted, and a tripped comparator and off output throughout the
    observation window. VOUT may still exceed its off limit at `pre`.
    `vout_pre_off_before_removal` reports that sample separately. The class
    records a hold. A passing transition requires a regulated start.
    Any other outcome is class `invalid`.
    """
    f, errs = _extract_vout_fields(point)
    if f is None:
        return {"passed": False, "verdict": "FAIL", "class": "invalid", "reasons": errs}
    vsup, rload = f["supply_v"], f["rload_ohm"]
    tc, vo = f["ts_cmp"], f["vout"]
    pre_tripped = tripped(tc["pre"], vsup)
    pre_regulated = vout_in_window(vo["pre"], vo["pre"])
    after: list[str] = []  # what must hold once the preparation is removed, transition or not
    if not en_held(f["en_min_v"], vsup):
        after.append(f"EN not held asserted (en_min={f['en_min_v']:.4f} V < {EN_MIN_FRAC * vsup:.4f} V)")
    if not tripped(tc["obs_max"], vsup):
        after.append(f"comparator did not stay tripped in observation window (ts_cmp_obs_max={tc['obs_max']:.4f} V)")
    if not vout_is_off(vo["obs_max"]):
        after.append(
            f"VOUT failed turn-off criterion in observation window "
            f"(vout_obs_max={vo['obs_max']:.4f} V > {VOUT_OFF_MAX_V} V)"
        )
    reasons: list[str] = []
    if pre_tripped:
        reasons.append(f"comparator already tripped before stimulus removal (ts_cmp_pre={tc['pre']:.4f} V)")
    if not pre_regulated:
        reasons.append(
            f"VOUT not initially regulated before stimulus removal "
            f"(vout_pre={vo['pre']:.4f} V outside [{VOUT_REG_MIN_V}, {VOUT_REG_MAX_V}] V)"
        )
    reasons += after
    if not reasons:
        cls = "transition"
    elif pre_tripped and not after:
        cls = "shutdown_from_power_up"
    else:
        cls = "invalid"
    passed = cls == "transition"
    post_tripped = tripped(tc["post"], vsup)
    left_regulation = pre_regulated and not vout_in_window(vo["post"], vo["post"])
    return {
        "passed": passed,
        "verdict": "PASS" if passed else "FAIL",
        "class": cls,
        "reasons": reasons,
        "temp_c": f["temp_c"],
        "initial_vout_v": vo["pre"],
        "initial_i_load_ma": round(vo["pre"] / rload * 1e3, 4),
        "settled_off_v": vo["end"],
        "vout_obs_max_v": vo["obs_max"],
        "ts_cmp_pre_v": tc["pre"],
        "ts_cmp_post_v": tc["post"],
        "vout_post_v": vo["post"],
        "ts_cmp_end_v": tc["end"],
        "en_min_v": f["en_min_v"],
        "cmp_tripped_at_post": post_tripped,
        "vout_above_off_limit_at_post": vo["post"] > VOUT_OFF_MAX_V,  # VOUT has not reached its FINAL (off) threshold
        "vout_left_regulation_window_at_post": left_regulation,
        "vout_pre_off_before_removal": vout_is_off(vo["pre"]),
        "onset_order_at_post": _onset_order(not pre_tripped and post_tripped, left_regulation),
    }


def grade_recovery_point(point: dict | None) -> dict:
    """Grade one cooling-branch (`hot`, below T_reset) point for automatic VOUT recovery.

    Requires: EN held asserted throughout; initial state previously tripped AND
    VOUT discharged (<= VOUT_OFF_MAX_V) before preparation removal; after removal,
    comparator releases and stays released over the observation window AND VOUT
    returns to and stays continuously within [1.764, 1.836] V across the entire
    observation window.
    """
    f, errs = _extract_vout_fields(point)
    if f is None:
        return {"passed": False, "verdict": "FAIL", "reasons": errs}
    vsup, rload = f["supply_v"], f["rload_ohm"]
    tc, vo = f["ts_cmp"], f["vout"]
    reasons: list[str] = []
    if not en_held(f["en_min_v"], vsup):
        reasons.append(f"EN not held asserted (en_min={f['en_min_v']:.4f} V < {EN_MIN_FRAC * vsup:.4f} V)")
    pre_tripped = tripped(tc["pre"], vsup)
    pre_off = vout_is_off(vo["pre"])
    if not pre_tripped:
        reasons.append(f"DUT was not tripped before stimulus removal (ts_cmp_pre={tc['pre']:.4f} V)")
    if not pre_off:
        reasons.append(
            f"VOUT was not discharged before stimulus removal "
            f"(vout_pre={vo['pre']:.4f} V > {VOUT_OFF_MAX_V} V)"
        )
    if tripped(tc["obs_min"], vsup):
        reasons.append(f"comparator did not stay released in observation window (ts_cmp_obs_min={tc['obs_min']:.4f} V)")
    if not vout_in_window(vo["obs_min"], vo["obs_max"]):
        reasons.append(
            f"VOUT did not stay within regulated window [{VOUT_REG_MIN_V}, {VOUT_REG_MAX_V}] V "
            f"over observation interval (min={vo['obs_min']:.4f} V, max={vo['obs_max']:.4f} V)"
        )
    passed = not reasons
    post_released = not tripped(tc["post"], vsup)
    left_off_range = pre_off and not vout_is_off(vo["post"])
    return {
        "passed": passed,
        "verdict": "PASS" if passed else "FAIL",
        "reasons": reasons,
        "temp_c": f["temp_c"],
        "initial_vout_v": vo["pre"],
        "recovered_vout_min_v": vo["obs_min"],
        "recovered_vout_max_v": vo["obs_max"],
        "recovered_vout_end_v": vo["end"],
        "recovered_i_load_ma": round(vo["end"] / rload * 1e3, 4),
        "ts_cmp_pre_v": tc["pre"],
        "ts_cmp_post_v": tc["post"],
        "vout_post_v": vo["post"],
        "ts_cmp_end_v": tc["end"],
        "en_min_v": f["en_min_v"],
        "cmp_released_at_post": post_released,
        "vout_below_regulation_at_post": vo["post"] < VOUT_REG_MIN_V,  # VOUT has not reached its FINAL (regulated) threshold
        "vout_left_off_range_at_post": left_off_range,
        "onset_order_at_post": _onset_order(pre_tripped and post_released, left_off_range),
    }


def _select_vout_points(points: dict, proc: str, vsup: float, load_label: str, scen: str) -> dict[float, dict]:
    """Filter `points` strictly to VOUT-graded points matching (proc, vsup, load_label, scen).
    Legacy comparator-only points (no grading_mode=='vout' or wrong load) are excluded."""
    out: dict[float, dict] = {}
    for p in points.values():
        if not isinstance(p, dict):
            continue
        if (
            p.get("grading_mode") == "vout"
            and p.get("load_label") == load_label
            and p.get("process") == proc
            and p.get("supply_v") == vsup
            and p.get("scenario") == scen
            and _is_finite(p.get("temp_c"))
        ):
            out[float(p["temp_c"])] = p
    return out


def plan_vout_branch(samples: dict[float, dict], scenario: str, tol: float, grid: list[float]) -> dict:
    """Plan from measured comparator states. An invalid saved point cannot be overwritten on resume."""
    states = {}
    for temp, point in samples.items():
        fields, errors = _extract_vout_fields(point)
        if fields is None:
            return {"error": f"incomplete: {scenario} at {temp:g} C: " + "; ".join(errors)}
        cmp_v = fields["ts_cmp"]
        state = held(scenario, cmp_v["pre"], cmp_v["end"], fields["supply_v"])
        if point.get("held") is not state:
            return {"error": f"incomplete: {scenario} at {temp:g} C: held flag disagrees with measurements"}
        states[temp] = state
    # Bisection assumes a single crossing. Check every measured temperature,
    # including points outside the first coarse bracket and between its endpoints.
    high_temp_held = SCENARIOS[scenario][1]
    for (lo, lo_held), (hi, hi_held) in pairwise(sorted(states.items())):
        if lo_held == high_temp_held and hi_held != high_temp_held:
            return {
                "error": (f"{scenario}: hold state reverses between {lo} C (held={lo_held}) "
                          f"and {hi} C (held={hi_held})"),
                "verdict": "FAIL",
            }
    return plan(states, scenario, tol, grid)


def grade_corner_load(points: dict, proc: str, vsup: float, load_label: str, tol: float,
                      grid_top_c: dict[str, float] | None = None,
                      corner_err: dict | None = None) -> dict:
    """Compute comparator brackets plus SEPARATE turn-off and recovery grades for one
    (process, supply, load) combination from recorded VOUT-mode points."""
    prof = load_profile(load_label)
    grid = grid_for(proc, grid_top_c)
    top_c = grid[-1]
    c: dict = {
        "process": proc,
        "supply_v": vsup,
        "load_label": load_label,
        "rload_ohm": prof["rload_ohm"],
        "grid_top_c": top_c,
    }
    by_scen = {
        "hot": _select_vout_points(points, proc, vsup, load_label, "hot"),
        "cold_exc": _select_vout_points(points, proc, vsup, load_label, "cold_exc"),
    }
    plans = {}
    for scen, key in (("hot", "t_reset_falling_c"), ("cold_exc", "t_trip_rising_c")):
        p = plan_vout_branch(by_scen[scen], scen, tol, grid)
        plans[scen] = p
        if p.get("done"):
            lo, hi = p["bracket"]
            c[key] = {"bracket": [lo, hi], "midpoint": (lo + hi) / 2}
        else:
            err = (corner_err or {}).get((proc, vsup, load_label, scen))
            if err is None:
                err = p.get("error") or f"incomplete: pending {p.get('pending')}"
            c[key] = {"error": err}
    if "midpoint" in c["t_reset_falling_c"] and "midpoint" in c["t_trip_rising_c"]:
        c["hysteresis_c"] = {
            "midpoint": c["t_trip_rising_c"]["midpoint"] - c["t_reset_falling_c"]["midpoint"],
            "min": c["t_trip_rising_c"]["bracket"][0] - c["t_reset_falling_c"]["bracket"][1],
            "max": c["t_trip_rising_c"]["bracket"][1] - c["t_reset_falling_c"]["bracket"][0],
        }

    # --- Turn-off verdict (heating / cold_exc branch) ---
    p_cold = plans["cold_exc"]
    if not p_cold.get("done"):
        err = c["t_trip_rising_c"]["error"]
        unresolved = "never flips" in err or "bracket start" in err
        c["turn_off"] = {
            "passed": False,
            "verdict": p_cold.get("verdict", "UNRESOLVED" if unresolved else "INCOMPLETE"),
            "reasons": [err],
            "at_search_ceiling": ("never flips" in err),
        }
    else:
        lo, hi = p_cold["bracket"]
        edge_grade = grade_turn_off_point(by_scen["cold_exc"].get(hi))
        tripped_temps = sorted(T for T, pt in by_scen["cold_exc"].items() if T >= hi and pt.get("held") is False)
        # The regulated-to-off transition is graded at the bracket edge.  Further above
        # T_trip the fixed preparation pulse may no longer hold the DUT in regulation, so
        # those points are classified: a held shutdown from power-up is reported (not a
        # failed transition); anything else that is not a transition fails the case.
        transitions, power_up, invalid = [], [], []
        for T in tripped_temps:
            g = grade_turn_off_point(by_scen["cold_exc"][T])
            if g["passed"]:
                transitions.append(T)
            elif g["class"] == "shutdown_from_power_up":
                power_up.append(T)
            else:
                invalid.append(f"{T:g}C: " + "; ".join(g["reasons"]))
        all_reasons = [] if edge_grade["passed"] else list(edge_grade["reasons"])
        if not edge_grade["passed"] and edge_grade["class"] == "shutdown_from_power_up":
            all_reasons.append(
                "turn-off transition not demonstrated at the bracket edge: the comparator is "
                "already tripped at the pre-removal sample and VOUT is off in the observation window"
            )
        all_reasons += [x for x in invalid if not x.startswith(f"{hi:g}C:")]  # the edge's own are already listed
        passed = edge_grade["passed"] and not invalid
        untripped_pt = by_scen["cold_exc"].get(lo)
        reg_i_ma = None
        if isinstance(untripped_pt, dict) and isinstance(untripped_pt.get("i_load_ma"), dict):
            reg_i_ma = untripped_pt["i_load_ma"].get("end")
        c["turn_off"] = {
            **edge_grade,
            "passed": passed,
            "verdict": "PASS" if passed else "FAIL",
            "class": edge_grade["class"],
            "reasons": all_reasons,
            "tripped_points_checked": len(tripped_temps),
            "transition_temps_c": transitions,
            "shutdown_from_power_up_temps_c": power_up,
            "regulated_below_trip_temp_c": lo,
            "regulated_below_trip_i_load_ma": reg_i_ma,
            "touches_search_ceiling": (hi == top_c),
        }

    # --- Recovery verdict (cooling / hot branch) ---
    p_hot = plans["hot"]
    if not p_hot.get("done"):
        err = c["t_reset_falling_c"]["error"]
        unresolved = "never flips" in err or "bracket start" in err
        c["recovery"] = {
            "passed": False,
            "verdict": p_hot.get("verdict", "UNRESOLVED" if unresolved else "INCOMPLETE"),
            "reasons": [err],
        }
    else:
        lo, hi = p_hot["bracket"]
        edge_grade = grade_recovery_point(by_scen["hot"].get(lo))
        released_temps = sorted(T for T, pt in by_scen["hot"].items() if T <= lo and pt.get("held") is False)
        extra_fails = []
        for T in released_temps:
            g = grade_recovery_point(by_scen["hot"][T])
            if not g["passed"]:
                extra_fails.append(f"{T:g}C: " + "; ".join(g["reasons"]))
        all_reasons = list(edge_grade["reasons"])
        for ef in extra_fails:
            if not ef.startswith(f"{lo:g}C:"):
                all_reasons.append(ef)
        passed = edge_grade["passed"] and not extra_fails
        c["recovery"] = {
            **edge_grade,
            "passed": passed,
            "verdict": "PASS" if passed else "FAIL",
            "reasons": all_reasons,
            "released_points_checked": len(released_temps),
        }

    return c


def compare_with_historical(new_light_corners: dict, historical_result: dict) -> dict:
    """Like-for-like comparison of new light-load (1.8k) comparator brackets
    against the historical light-load record (`20261105-202028-97cd9a9e-qual-15corner`)."""
    hist_corners = historical_result.get("corners") or {}
    per_corner = {}
    max_abs_dtrip = 0.0
    max_abs_dreset = 0.0
    for key, hc in hist_corners.items():
        nc = new_light_corners.get(key)
        entry: dict = {
            "historical_trip_bracket": (hc.get("t_trip_rising_c") or {}).get("bracket"),
            "historical_trip_mid": (hc.get("t_trip_rising_c") or {}).get("midpoint"),
            "historical_reset_bracket": (hc.get("t_reset_falling_c") or {}).get("bracket"),
            "historical_reset_mid": (hc.get("t_reset_falling_c") or {}).get("midpoint"),
            "historical_hyst_mid": (hc.get("hysteresis_c") or {}).get("midpoint"),
        }
        if not nc:
            entry["status"] = "missing_in_new"
        else:
            nt = nc.get("t_trip_rising_c") or {}
            nr = nc.get("t_reset_falling_c") or {}
            nh = nc.get("hysteresis_c") or {}
            entry["new_trip_bracket"] = nt.get("bracket")
            entry["new_trip_mid"] = nt.get("midpoint")
            entry["new_reset_bracket"] = nr.get("bracket")
            entry["new_reset_mid"] = nr.get("midpoint")
            entry["new_hyst_mid"] = nh.get("midpoint")
            if nt.get("midpoint") is not None and entry["historical_trip_mid"] is not None:
                dt = round(nt["midpoint"] - entry["historical_trip_mid"], 6)
                entry["delta_trip_mid_c"] = dt
                max_abs_dtrip = max(max_abs_dtrip, abs(dt))
            if nr.get("midpoint") is not None and entry["historical_reset_mid"] is not None:
                dr = round(nr["midpoint"] - entry["historical_reset_mid"], 6)
                entry["delta_reset_mid_c"] = dr
                max_abs_dreset = max(max_abs_dreset, abs(dr))
            if nh.get("midpoint") is not None and entry["historical_hyst_mid"] is not None:
                entry["delta_hyst_mid_c"] = round(nh["midpoint"] - entry["historical_hyst_mid"], 6)
            entry["status"] = (
                "compared" if ("delta_trip_mid_c" in entry and "delta_reset_mid_c" in entry)
                else "partial_or_unresolved"
            )
        per_corner[key] = entry
    return {
        "historical_record_id": historical_result.get("record_id"),
        "historical_pdk_commit": (historical_result.get("pdk") or {}).get("pinned_commit"),
        "max_abs_delta_trip_mid_c": max_abs_dtrip,
        "max_abs_delta_reset_mid_c": max_abs_dreset,
        "corners": per_corner,
    }
