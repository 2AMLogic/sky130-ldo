"""Self-heating held-short coupling: the PDK-free core shared by the driver
(`sim/current-limit/self_heating_short.py`) and its tests (issue #909).

ngspice has no time-varying temperature, so the coupled electro-thermal
experiment samples independent fixed-temperature `tran ... uic` segments.
The heating grid shares the ambient start seed. The cooling grid shares the
tripped-edge seed. Bisections start from the conducting (rising) or tripped
(falling) bracket endpoint. Each seed is a measured end state supplied via
klt's `options.nodeset`. Python then integrates the branch power curves to
obtain the thermal trajectory.

Three segment kinds, all on the current-limit bench's own fixture
(`sim/current-limit/testbench/tb_current_limit.sch`: xldo, C_OUT 1 uF + 10 mOhm
ESR, 36 Ohm rated load, the VFORCE/RFORCE switchable short):

  start    cold start at the ambient: EN ramps at 100 us and the LDO regulates
           the 36 Ohm load itself (the fault branch is an open switch to
           ground), the short lands at 1.0 ms (1 us edge) and is held; read
           the pre-fault window and the settled clamp state.
  hold     the short held at one temperature, seeded from a branch end
           state; read the settled clamp (or tripped) state over its tail.
  release  the forcing branch opened at t = 0 (fault removed, EN high) at one
           temperature, seeded from the selected branch state; grade VOUT.

Standard library only, matching every other `sim/bin/` script's convention.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right

from _thermal_staircase import tripped  # noqa: F401  (re-exported for the driver)

__all__ = [
    "BISECT_TOL_C",
    "C_TH_J_PER_K",
    "CASES",
    "COOL_SPAN_C",
    "COOL_STEP_C",
    "DIE_AREA_MM2",
    "DIE_THICKNESS_UM",
    "DUT_INSTANCE",
    "EN_EDGE_US",
    "GRID_STEP_C",
    "GRID_TOP_C",
    "INTERRUPTION_FRACTION",
    "KINDS",
    "PRE_WIN_US",
    "REC_WIN_US",
    "REAPPLY_FRACTION",
    "RELEASE_MODES",
    "RELEASE_TRIPPED_OFFSET_C",
    "RELEASED_COOL_SPAN_C",
    "RLOAD_OHM",
    "SEG_HOLD_US",
    "SEG_RELEASE_US",
    "SEG_START_US",
    "SETTLE_DK",
    "SILICON_VOLUMETRIC_HEAT_J_CM3K",
    "START_TAIL_FROM_US",
    "START_WIN_US",
    "SUBCKT_NAME",
    "TA_C",
    "THETA_REF_C_PER_W",
    "THETA_TRIP_C_PER_W",
    "TSTEP",
    "T_SHORT_US",
    "VOUT_HI",
    "VOUT_LO",
    "VSUP",
    "build_request",
    "build_trace",
    "cards",
    "cool_grid",
    "curves",
    "dissipation_at",
    "dTdt",
    "extra_lines",
    "equilibrium_temp",
    "extract_values",
    "grade_release",
    "heat_balance_w",
    "heat_grid",
    "instrument_pass_drain",
    "interruption",
    "kind_args",
    "nearest",
    "nodeset_rule",
    "plan_chain",
    "point_id",
    "release_plan",
    "released_cool_plan",
    "request_netlist",
    "resample",
    "reset_bracket",
    "seed_from_values",
    "seed_nodes",
    "source_lines",
    "summarize",
    "traverse_time",
    "trip_bracket",
]


# ---------------------------------------------------------------------------
# Conditions. Every number here is either cited to a ratified row / decision
# record or declared an ASSUMPTION; the record restates which is which.
# ---------------------------------------------------------------------------

VSUP = 3.63            # Vin_max: the issue asks for the short at maximum input voltage
RLOAD_OHM = 36.0       # the bench's own rated load (~50 mA at 1.8 V), Load row ceiling
VOUT_LO, VOUT_HI = 1.764, 1.836   # ratified Output row, 1.8 V +-2 %
TA_C = 85.0            # ASSUMED ambient: DR-008(B)'s illustrative 85 C (no ambient is ratified)
# Thermal resistances, C/W: the assembly's contribution to the model.
THETA_REF_C_PER_W = 90.0    # DR-008(B)'s illustrative 90 C/W reference assembly
THETA_TRIP_C_PER_W = 200.0  # a small-package assembly: meets DR-008(A) at 85 C, exceeds (B)
# Heat capacity, J/K: ASSUMED, not from any assembly. A 1 mm^2 x 250 um silicon die
# (volumetric heat capacity 1.63 J/(cm^3 K)) is 4.1e-4 J/K; 0.4 mJ/K is used.
DIE_AREA_MM2 = 1.0
DIE_THICKNESS_UM = 250.0
SILICON_VOLUMETRIC_HEAT_J_CM3K = 1.63
C_TH_J_PER_K = 0.4e-3

# Segment timing (us) and read windows (us). Every read window follows a
# settling dwell so the value is the segment's settled state, not its seed
# transient.
TSTEP = "500n"
T_SHORT_US = 1000                      # the bench's own short time (1 us edge)
EN_EDGE_US = 100                       # the bench's own EN edge (soft start from a cold start)
SEG_START_US, START_WIN_US, START_TAIL_FROM_US = 1300, (1200, 1300), 1100
PRE_WIN_US = (900, 1000)
SEG_HOLD_US, HOLD_WIN_US, HOLD_TAIL_FROM_US = 300, (200, 300), 50
SEG_RELEASE_US, REC_WIN_US = 1000, (500, 1000)
SETTLE_DK = 0.25                       # equilibrium identified within 0.25 K of the balance point

# Temperature sampling. 2 C on the heating grid (P(T) is smooth: the November
# record's short current moves 0.19 mA/K), 1 C on the cooling grid, 0.5 C
# bisection on the two comparator crossings. The top (179 C, the last odd
# step from 85 C) stays under the ff 180 C search ceiling the staircase records
# carry (190 C aborts); the highest light-load trip at 3.63 V is fs at 174.2 C.
GRID_STEP_C, GRID_TOP_C = 2.0, 179.0
COOL_STEP_C, COOL_SPAN_C = 1.0, 25.0
BISECT_TOL_C = 0.5
RELEASE_TRIPPED_OFFSET_C = 5.0   # the tripped-release point, below the trip
RELEASED_COOL_SPAN_C = 20.0        # how far below it the released cooling grid runs

# Interruption / reapplication identification (stated before grading): the
# settled pass current below 10% / above 90% of the untripped clamp current at
# the same temperature, with the comparator state (TS_CMP < VIN/2) alongside.
INTERRUPTION_FRACTION = 0.10
REAPPLY_FRACTION = 0.90

KINDS = ("start", "hold", "release")
RELEASE_MODES = ("eq", "reset", "tripped", "cool", "conducting_limit", "tripped_limit")
# The assemblies every corner is evaluated against. `trip85_200_c10` is the
# heat-capacity sensitivity: the same electrical data, a 10x larger die.
CASES = {
    "ref85_90": {"ta_c": TA_C, "theta_c_per_w": THETA_REF_C_PER_W, "cth_j_per_k": C_TH_J_PER_K,
                 "mode": "eq", "cycles": 0},
    "trip85_200": {"ta_c": TA_C, "theta_c_per_w": THETA_TRIP_C_PER_W, "cth_j_per_k": C_TH_J_PER_K,
                   "mode": "reset", "cycles": 2},
    "trip85_200_c10": {"ta_c": TA_C, "theta_c_per_w": THETA_TRIP_C_PER_W, "cth_j_per_k": 10 * C_TH_J_PER_K,
                       "mode": "reset", "cycles": 2},
    "trip85_200_tripped": {"ta_c": TA_C, "theta_c_per_w": THETA_TRIP_C_PER_W, "cth_j_per_k": C_TH_J_PER_K,
                           "mode": "tripped", "cycles": 2},
}

SUBCKT_NAME = "ldo_3v3in_1v8out"
DUT_INSTANCE = "xldo"
_NODES_PER_DEVICE = {"X": 4, "R": 2, "C": 2, "V": 2, "I": 2, "L": 2, "B": 2, "E": 3, "G": 3}


# ---------------------------------------------------------------------------
# Netlist edits and request shape
# ---------------------------------------------------------------------------

def instrument_pass_drain(body: list[str]) -> list[str]:
    """Insert an ideal ammeter in series with the production pass drain."""
    out = []
    probes = 0
    for line in body:
        fields = line.split()
        if fields and fields[0].upper() == "XM_PASS":
            if fields[1].upper() != "VOUT":
                raise ValueError("XM_PASS drain is not connected to VOUT")
            # VOUT -> drain makes the raw source current negative on delivery.
            out.append("VPASS VOUT PASS_D 0")
            fields[1] = "PASS_D"
            line = " ".join(fields)
            probes += 1
        out.append(line)
    if probes != 1:
        raise ValueError(f"expected one XM_PASS drain, found {probes}")
    return out


def source_lines(kind: str) -> dict[str, str]:
    """Per-kind rewrites of the bench's three stimulus cards (prefix -> card).

    The DUT, C_OUT/ESR, the 36 Ohm load and the forcing branch are the bench's
    own, untouched. `hold` and `release` start with EN already high (a flat
    source: under `uic` the PWL's 0 V start would re-disable the block)."""
    if kind == "start":   # the LDO regulates the load; the fault is a switch to ground, open until 1.0 ms
        return {"VFORCE": "SFORCE VF 0 FCTL 0 SWFAULT", "RFORCE": "RFORCE VOUT VF 1m m=1"}
    if kind == "hold":    # short still applied: forcing branch at 1 mOhm to 0 V
        return {
            "VEN": "VEN EN 0 dc 'vsup'",
            "VFORCE": "VFORCE VF 0 0",
            "RFORCE": "RFORCE VOUT VF 1m m=1",
        }
    if kind == "release":  # fault removed at t = 0: forcing branch open, EN high
        return {
            "VEN": "VEN EN 0 dc 'vsup'",
            "VFORCE": "VFORCE VF 0 0",
            "RFORCE": "RFORCE VOUT VF 1e12 m=1",
        }
    raise ValueError(f"unknown segment kind {kind!r}")


def extra_lines(kind: str) -> list[str]:
    """Cards a segment kind adds to the bench body (no bench card to rewrite).

    `start` adds the fault switch's control ramp and model: 1 TOhm open before
    the 1.0 ms fault edge (no current from the fault branch while the LDO
    settles), 1 uOhm closed behind the bench's 1 mOhm RFORCE after it."""
    if kind == "start":
        t = T_SHORT_US
        return [
            f"VFCTL FCTL 0 pwl(0 0 {t}u 0 {t + 1}u 1 10 1)",
            ".model SWFAULT SW(vt=0.5 vh=0.1 ron=1u roff=1e12)",
        ]
    return []


def request_netlist(body: list[str], kind: str, vsup: float) -> list[str]:
    """The request netlist of one segment kind: the bench body with its IC_SEED
    `.nodeset` card dropped (the seed travels as `options.nodeset`, and under
    `uic` a body card would pre-charge the cold start) and the stimulus cards
    rewritten by `source_lines`."""
    out, replaced = [], set()
    want = source_lines(kind)
    for ln in body:
        s = ln.strip()
        low = s.lower()
        if low.startswith(".nodeset") or low == ".end" or low.startswith(".end "):
            continue
        prefix = s.split(" ")[0].upper() if s else ""
        if prefix in want:
            out.append(want[prefix])
            replaced.add(prefix)
        else:
            out.append(ln)
    if set(want) - replaced:
        raise ValueError(f"bench body lacks card(s) {sorted(set(want) - replaced)} for kind {kind!r}")
    return [f".param vsup={vsup}", ".option wnflag=1", ".save all", *out, *extra_lines(kind)]


def seed_nodes(body: list[str]) -> list[str]:
    """Every node whose voltage is the circuit's state, as ngspice names it:
    the top-level nodes bare, the DUT subcircuit's internal ones as
    `xldo.<node>`. Node order follows the netlist (top-level first)."""
    top: list[str] = []
    sub: list[str] = []
    ports: list[str] = []
    in_sub = False
    for ln in body:
        s = ln.strip()
        if not s or s.startswith("+"):
            continue
        if s.startswith("."):
            low = s.lower()
            if low.startswith(f".subckt {SUBCKT_NAME}"):
                in_sub, ports = True, s.split()[2:]
            elif low.startswith(".ends"):
                in_sub = False
            continue
        if s.startswith("*"):
            continue
        t = s.split()
        up = t[0].upper()
        n = 2 if up.startswith("XR_") else _NODES_PER_DEVICE.get(up[0])
        if n is None:
            continue
        nodes = [x for x in t[1:1 + n] if x != "0"]
        if in_sub:
            sub.extend(x for x in nodes if x not in ports and x not in sub)
        else:
            top.extend(x for x in nodes if x not in top)
    return [x.lower() for x in top] + [f"{DUT_INSTANCE}.{x.lower()}" for x in sub]


def kind_args(kind: str) -> str:
    """The `tran` of one segment kind: `uic` (no operating-point solve, the
    contract's accepted shape) with an explicit maximum step."""
    stop = {"start": SEG_START_US, "hold": SEG_HOLD_US, "release": SEG_RELEASE_US}[kind]
    return f"{TSTEP} {stop}u 0 {TSTEP} uic"


def _find(name, expr, at_us, unit="V"):
    return {"name": name, "unit": unit, "spice": f".meas tran {name} find {expr} at={at_us}u"}


def _win(name, func, expr, lo, hi, unit="V"):
    return {"name": name, "unit": unit, "spice": f".meas tran {name} {func} {expr} from={lo}u to={hi}u"}


def _instants(prefix, expr, times, unit="V"):
    return [_find(f"{prefix}_{t}", expr, t, unit) for t in times]


# Positive reported current flows from the drain to VOUT. The RC accounts
# only for pass-device heat, including when the rest of the LDO draws bias.
I_PASS_EXPR = "i(v.xldo.vpass)"
P_PASS_EXPR = f"par('-(v(vin)-v(vout))*{I_PASS_EXPR}')"


def _window(kind: str):
    if kind == "start":
        return START_WIN_US, START_TAIL_FROM_US
    if kind == "hold":
        return HOLD_WIN_US, HOLD_TAIL_FROM_US
    return REC_WIN_US, REC_WIN_US[0]


def cards(kind: str, nodes: list[str]) -> list[dict]:
    """The `.meas tran` cards of one segment kind: comparator/pass witnesses at
    fixed instants, settled-window averages, and the END state (`n_<i>`,
    `find ... at=` the last instant) that seeds the next segment."""
    (lo, hi), tail_from = _window(kind)
    out: list[dict] = []
    if kind == "start":
        plo, phi = PRE_WIN_US
        out += [
            _win("vout_pre_avg", "avg", "v(vout)", plo, phi),
            _win("vout_pre_min", "min", "v(vout)", plo, phi),
            _win("vout_pre_max", "max", "v(vout)", plo, phi),
            _win("ipre_avg", "avg", I_PASS_EXPR, plo, phi, "A"),
            _win("ppre_avg", "avg", P_PASS_EXPR, plo, phi, "W"),
            _find("ish_1010", I_PASS_EXPR, T_SHORT_US + 10, "A"),
        ]
        out += _instants("ts_cmp", "v(xldo.ts_cmp)", (T_SHORT_US, 1100, 1200, 1300))
    elif kind == "hold":
        out += _instants("ts_cmp", "v(xldo.ts_cmp)", (10, 50, 100, 200, 300))
    else:
        out += _instants("ts_cmp", "v(xldo.ts_cmp)", (1, 100, 500))
        out += _instants("vout", "v(vout)", (50, 100, 200, 300, 400, 500))
    out += [
        _win("ish_avg", "avg", I_PASS_EXPR, lo, hi, "A"),
        _win("ish_min", "min", I_PASS_EXPR, lo, hi, "A"),
        _win("ish_max", "max", I_PASS_EXPR, lo, hi, "A"),
        _win("vin_avg", "avg", "v(vin)", lo, hi),
        _win("vout_avg", "avg", "v(vout)", lo, hi),
        _win("vout_min", "min", "v(vout)", lo, hi),
        _win("vout_max", "max", "v(vout)", tail_from, hi),
        _win("p_avg", "avg", P_PASS_EXPR, lo, hi, "W"),
        _win("ts_sns_avg", "avg", "v(xldo.ts_sns)", lo, hi),
        _win("ts_ref_avg", "avg", "v(xldo.ts_ref)", lo, hi),
        _win("ea_out_avg", "avg", "v(xldo.ea_out)", lo, hi),
        _win("cl_cmp_avg", "avg", "v(xldo.cl_cmp)", lo, hi),
        _win("ts_cmp_avg", "avg", "v(xldo.ts_cmp)", lo, hi),
        _win("ts_cmp_min", "min", "v(xldo.ts_cmp)", lo, hi),
        _win("ts_cmp_max", "max", "v(xldo.ts_cmp)", lo, hi),
    ]
    out += [{**_find(f"n_{i}", f"v({n})", hi), "node": n} for i, n in enumerate(nodes)]
    return out


def nodeset_rule(process: str, seed: dict[str, float]) -> dict:
    """One `options.nodeset` rule: the end state of the previous segment,
    keyed by ngspice node name, applied to every point of `process`."""
    return {"match": {"process": process}, "values": {k.lower(): v for k, v in seed.items()}}


def build_request(netlist_path, kind: str, vsup: float, procs: list[str], temps: list[float],
                  nodes: list[str], model: dict, spiceinit: list[str], capacity_wait_s: int,
                  rules: list[dict] | None = None, timeout_s: int = 900) -> dict:
    """One `klt sim` corner request: one segment kind, every `procs` x `temps`
    point, the kind's `tran` and cards, and (unless `rules` is None) the
    per-process end-state seeds."""
    req = {
        "netlist": str(netlist_path),
        "engine": "ngspice",
        "models": model,
        "corners": {"process": list(procs), "temperature_c": list(temps)},
        "analysis": {"kind": "tran", "args": kind_args(kind)},
        "measurements": cards(kind, nodes),
        "options": {"timeout_s": timeout_s, "keep_artifacts": True, "ngspice_init": spiceinit},
        "batch": {"capacity_wait_s": capacity_wait_s},
    }
    if rules is not None:
        req["options"]["nodeset"] = rules
    return req


def extract_values(measurements: list, kind: str, nodes: list[str]) -> tuple[dict, list[str]]:
    """Raw card values of one corner, keyed by card name (`n_<i>` by node),
    plus every reason the point cannot count (missing, duplicate, non-finite)."""
    want = {c["name"] for c in cards(kind, nodes)}
    got: dict = {}
    reasons: list[str] = []
    for m in measurements or []:
        name = str(m.get("name", "")).rsplit(".", 1)[-1]
        if name not in want:
            reasons.append(f"unexpected measurement {m.get('name')!r}")
            continue
        v = m.get("value")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            reasons.append(f"card {name} has no finite value ({v!r})")
        elif name in got:
            reasons.append(f"duplicate card {name}")
        else:
            got[name] = float(v)
    missing = sorted(want - set(got))
    if missing:
        reasons.append("card(s) missing: " + ", ".join(missing))
    return got, reasons


def seed_from_values(values: dict, nodes: list[str]) -> dict[str, float]:
    """The end state as a nodeset map: node -> volts."""
    return {n: values[f"n_{i}"] for i, n in enumerate(nodes)}


# ---------------------------------------------------------------------------
# Per-point derived quantities
# ---------------------------------------------------------------------------

def summarize(kind: str, values: dict, vsup: float = VSUP) -> dict:
    """The physical reading of one settled segment, in SI units. `tripped` is
    the staircase's predicate on the window-averaged comparator output."""
    i_del = -values["ish_avg"]
    out = {
        "i_delivered_a": i_del,
        "i_span_a": values["ish_max"] - values["ish_min"],
        "vin_v": values["vin_avg"],
        "vout_avg_v": values["vout_avg"],
        "vout_min_v": values["vout_min"],
        "vout_max_v": values["vout_max"],
        "p_pass_w": values["p_avg"],
        "p_from_avg_w": (values["vin_avg"] - values["vout_avg"]) * i_del,
        "ts_cmp_avg_v": values["ts_cmp_avg"],
        "ts_cmp_span_v": values["ts_cmp_max"] - values["ts_cmp_min"],
        "ts_sns_v": values["ts_sns_avg"],
        "ts_ref_v": values["ts_ref_avg"],
        "ea_out_v": values["ea_out_avg"],
        "cl_cmp_v": values["cl_cmp_avg"],
    }
    out["tripped"] = tripped(out["ts_cmp_avg_v"], vsup)
    if kind == "start":
        out.update({
            "vout_pre_v": values["vout_pre_avg"],
            "vout_pre_span_v": values["vout_pre_max"] - values["vout_pre_min"],
            "i_pre_a": -values["ipre_avg"],
            "p_pre_w": values["ppre_avg"],
            "i_10us_after_short_a": -values["ish_1010"],
            "ts_cmp_pre_v": values["ts_cmp_1000"],
        })
    if kind == "release":
        out["release"] = grade_release(values)
    return out


def grade_release(values: dict) -> dict:
    """Grade VOUT recovery against the ratified window throughout the whole
    post-settling window at the stated load. A failed recovery is a measured
    result, never a missing one."""
    vmin, vmax, vavg = values["vout_min"], values["vout_max"], values["vout_avg"]
    return {
        "vout_avg_v": vavg,
        "vout_min_v": vmin,
        "vout_max_v": vmax,
        "inside_window": vmin >= VOUT_LO and vmax <= VOUT_HI,
        "i_delivered_a": -values["ish_avg"],
        "ts_cmp_avg_v": values["ts_cmp_avg"],
        "tripped": tripped(values["ts_cmp_avg"], values["vin_avg"]),
        "vout_instants_v": {str(t): values[f"vout_{t}"] for t in (50, 100, 200, 300, 400, 500)},
    }


def interruption(s: dict, i_clamp_a: float) -> str:
    """`"interrupted"`, `"reapplied"` or `"conducting"` from the settled pass
    current against the untripped clamp current at that temperature."""
    if i_clamp_a <= 0:
        return "unknown"
    f = abs(s["i_delivered_a"]) / i_clamp_a
    if f < INTERRUPTION_FRACTION:
        return "interrupted"
    if s["i_delivered_a"] > REAPPLY_FRACTION * i_clamp_a:
        return "reapplied"
    return "conducting"


# ---------------------------------------------------------------------------
# Thermal model: one node, C_th dT/dt = P(T) - (T - Ta)/theta
# ---------------------------------------------------------------------------

def heat_balance_w(t_c: float, p_w: float, ta_c: float, theta: float) -> float:
    """Net heating power at junction temperature `t_c` under dissipation `p_w`."""
    return p_w - (t_c - ta_c) / theta


def dTdt(t_c: float, p_w: float, cth: float, ta_c: float, theta: float) -> float:
    """K/s."""
    return heat_balance_w(t_c, p_w, ta_c, theta) / cth


def dissipation_at(curve, t_c: float) -> float:
    """Piecewise-linear P(T) through measured `(T, P)` points; flat beyond the
    measured range."""
    pts = sorted(curve)
    if not pts:
        raise ValueError("empty dissipation curve")
    if t_c <= pts[0][0]:
        return pts[0][1]
    for (t0, p0), (t1, p1) in zip(pts, pts[1:]):
        if t_c <= t1:
            return p0 + (p1 - p0) * (t_c - t0) / (t1 - t0)
    return pts[-1][1]


def equilibrium_temp(curve, ta_c: float, theta: float) -> float | None:
    """The powered equilibrium: the lowest T where P(T) = (T - Ta)/theta, or
    None when the balance is not crossed inside the measured range (the die
    would heat past the last measured point: an unresolved equilibrium)."""
    pts = sorted(curve)
    if not pts:
        return None

    def f(T: float) -> float:
        return heat_balance_w(T, dissipation_at(curve, T), ta_c, theta)

    if f(pts[0][0]) <= 0:
        return pts[0][0]
    for (t0, _), (t1, _) in zip(pts, pts[1:]):
        if f(t1) <= 0:
            lo, hi = t0, t1
            for _ in range(60):
                mid = 0.5 * (lo + hi)
                lo, hi = (mid, hi) if f(mid) > 0 else (lo, mid)
            return 0.5 * (lo + hi)
    return None


def traverse_time(t0: float, t1: float, curve, ta_c: float, theta: float, cth: float, n: int = 2000) -> float:
    """Seconds for the single-node RC to go from `t0` to `t1` along the
    measured P(T): the midpoint rule on dT/dt with `n` substeps. `math.inf`
    when the balance point lies between the two (the die never gets there
    unaided)."""
    if t1 == t0:
        return 0.0
    h = (t1 - t0) / n
    total = 0.0
    for k in range(n):
        tm = t0 + (k + 0.5) * h
        rate = dTdt(tm, dissipation_at(curve, tm), cth, ta_c, theta)
        if (h > 0 and rate <= 0) or (h < 0 and rate >= 0):
            return math.inf
        total += abs(h / rate)
    return total


def heat_grid(ta: float, step: float = GRID_STEP_C, top: float = GRID_TOP_C) -> list[float]:
    """Heating-grid temperatures above `ta`, up by `step`, not past `top`."""
    out, t = [], ta
    while t + step <= top:
        t += step
        out.append(round(t, 4))
    return out


def cool_grid(start: float, step: float = COOL_STEP_C, span: float = COOL_SPAN_C) -> list[float]:
    """Cooling-grid temperatures below `start`, down by `step`, within `span`."""
    out, t = [], start
    while start - t < span - 1e-9 and len(out) < 500:
        t -= step
        out.append(round(t, 4))
    return out


def nearest(temps, target: float):
    """The element of `temps` closest to `target` (ties: the lower)."""
    return min(temps, key=lambda t: (abs(t - target), t))


def trip_bracket(held: dict[float, bool]) -> tuple[float, float] | None:
    """[lo, hi] of the crossing of a monotone map T -> tripped?: `lo` the
    highest sampled T that is not tripped, `hi` the next one. None when no
    sampled point is tripped."""
    grid = sorted(held)
    untripped = [t for t in grid if not held[t]]
    if not untripped or untripped[-1] == grid[-1]:
        return None
    lo = untripped[-1]
    return lo, min(t for t in grid if t > lo)


def reset_bracket(held: dict[float, bool]) -> tuple[float, float] | None:
    """[lo, hi] of the falling crossing on a cooling grid (temperatures run
    DOWN from the trip, tripped at the top): `hi` the lowest sampled T that is
    still tripped, `lo` the next one below. None when no sampled point
    released (the reset lies below the grid) or nothing is tripped."""
    grid = sorted(held)
    tripped_pts = [t for t in grid if held[t]]
    if not tripped_pts or tripped_pts[0] == grid[0]:
        return None
    hi = tripped_pts[0]
    return max(t for t in grid if t < hi), hi


# ---------------------------------------------------------------------------
# Round planning: a pure function of the recorded points (resume-safe)
# ---------------------------------------------------------------------------

def point_id(kind: str, temp_c: float, mode: str = "") -> str:
    """The file stem of one point record."""
    return f"{kind}_{temp_c:g}C" + (f"_{mode}" if mode else "")


def _temp_of(pid: str) -> float:
    return float(pid.split("_")[1].rstrip("C"))


def plan_chain(rec: dict, ta: float, grid_top: float = GRID_TOP_C, tol: float = BISECT_TOL_C) -> dict:
    """Next points of one corner's electrical campaign.

    `rec` maps `point_id(kind, temp, mode)` -> the recorded point (with
    `temp_c`, `derived.tripped`). Returns `{"phase", "pending", "summary"}`,
    a pure function of `rec`, so a resumed run asks for the same points. Every
    pending point is `(kind, temp, mode, seed_point_id)`: its seed is the end
    state of a recorded point on the branch it must start from (untripped for
    the heating side, tripped for the cooling side)."""
    start_id = point_id("start", ta)
    if start_id not in rec:
        return {"phase": "start", "pending": [("start", ta, "", "")], "summary": None}

    grid = heat_grid(ta, GRID_STEP_C, grid_top)
    missing = [t for t in grid if point_id("hold", t) not in rec]
    if missing:
        return {"phase": "heat", "pending": [("hold", t, "", start_id) for t in missing], "summary": None}

    heat = {t: rec[point_id("hold", t)]["derived"]["tripped"] for t in grid}
    summary: dict = {"heat_grid_tripped": heat}
    tb = trip_bracket({ta: rec[start_id]["derived"]["tripped"], **heat})
    if tb is None:
        summary.update(curves(rec, ta), t_trip_c=None, t_reset_c=None)
        return {"phase": "no_trip", "pending": [], "summary": summary}
    lo, hi = tb
    lo_id = start_id if lo == ta else point_id("hold", lo)
    hi_id = point_id("hold", hi)
    # Rising crossing: each bisection point is seeded from the untripped state
    # at the highest known untripped temperature.
    while hi - lo > tol:
        mid = round(0.5 * (lo + hi), 4)
        pid = point_id("hold", mid, "trip")
        if pid not in rec:
            return {"phase": "trip_bisect", "pending": [("hold", mid, "trip", lo_id)], "summary": None}
        if rec[pid]["derived"]["tripped"]:
            hi, hi_id = mid, pid
        else:
            lo, lo_id = mid, pid
    summary.update({"t_trip_c": 0.5 * (lo + hi), "t_trip_bracket_c": [lo, hi], "t_trip_hi_id": hi_id})

    cool = cool_grid(hi)
    missing = [t for t in cool if point_id("hold", t, "cool") not in rec]
    if missing:
        return {"phase": "cool", "pending": [("hold", t, "cool", hi_id) for t in missing], "summary": None}

    cooling = {t: rec[point_id("hold", t, "cool")]["derived"]["tripped"] for t in cool}
    summary["cool_grid_tripped"] = cooling
    trip_hi, trip_hi_id = hi, hi_id
    rb = reset_bracket({trip_hi: True, **cooling})
    if rb is None:
        summary.update(curves(rec, ta), t_reset_c=None)
        return {"phase": "no_reset", "pending": [], "summary": summary}
    lo, hi = rb
    lo_id = point_id("hold", lo, "cool")
    hi_id = trip_hi_id if hi == trip_hi else point_id("hold", hi, "cool")
    # Falling crossing: each bisection point is seeded from the tripped state
    # at the lowest known tripped temperature.
    while hi - lo > tol:
        mid = round(0.5 * (lo + hi), 4)
        pid = point_id("hold", mid, "reset")
        if pid not in rec:
            return {"phase": "reset_bisect", "pending": [("hold", mid, "reset", hi_id)], "summary": None}
        if rec[pid]["derived"]["tripped"]:
            hi, hi_id = mid, pid
        else:
            lo, lo_id = mid, pid
    summary["reset_point"] = {"id": lo_id, "temp_c": lo, **rec[lo_id]["derived"]}
    summary.update({"t_reset_c": 0.5 * (lo + hi), "t_reset_bracket_c": [lo, hi]})
    summary.update(curves(rec, ta))
    return {"phase": "electrical_done", "pending": [], "summary": summary}


def curves(rec: dict, ta: float) -> dict:
    """The two measured dissipation branches of one corner.

    heat: the untripped clamp dissipation (and delivered current) vs T, from
    the start point and every untripped heating-side hold point below the trip.
    cool: the tripped dissipation vs T, from every recorded tripped point.
    One point per temperature; the comparator's settled output on each branch."""
    branches = {"heat": {}, "cool": {}}
    for pid, p in rec.items():
        if not pid.startswith(("start_", "hold_")):
            continue
        d = p["derived"]
        if not d["tripped"] and p["mode"] in ("cool", "reset"):
            continue  # cooling-side measurements are graded against this independent clamp curve
        branch = branches["cool" if d["tripped"] else "heat"]
        branch[p["temp_c"]] = d
    fields = {"curve": "p_pass_w", "current_curve": "i_delivered_a",
              "ts_cmp_curve": "ts_cmp_avg_v", "vout_curve": "vout_avg_v"}
    return {
        f"{branch}_{name}": [(t, measurements[t][field]) for t in sorted(measurements)]
        for branch, measurements in branches.items() for name, field in fields.items()
    }


def release_plan(summary: dict, rec: dict, modes: set[str]) -> list[tuple[str, float, str, str]]:
    """The release points a corner needs once its electrical campaign is done:
    (kind, temp, mode, seed_point_id), each seeded from a recorded point on the
    branch the die is on when the fault is removed."""
    out = set()
    for case in CASES.values():
        if case["mode"] not in modes:
            continue
        start = rec[point_id("start", case["ta_c"])]
        trace = build_trace(summary, case, start)
        mode, temp = trace["release_target"]
        off = mode in ("tripped", "tripped_limit")
        seeds = {p["temp_c"]: pid for pid, p in rec.items()
                 if p["kind"] in ("start", "hold") and p["derived"]["tripped"] == off}
        seed = summary["reset_point"]["id"] if mode == "reset" else seeds[nearest(seeds, temp)]
        out.add(("release", temp, mode, seed))
    return sorted(out)


def released_cool_plan(rec: dict, modes: set[str]) -> list[tuple[str, float, str, str]]:
    """The released-but-still-tripped cooling grid: after a tripped release,
    `release` segments at 1 K steps down from its temperature over
    `RELEASED_COOL_SPAN_C`, all seeded from that tripped-release end state (one
    branch: the comparator stays tripped until it releases, then the output
    recovers inside the segment). Pending = the points not yet recorded, so the
    whole grid is one round and a resumed run asks for the same points. It
    belongs to the `tripped` release mode and is planned only when that mode
    is among the cases."""
    if "tripped" not in modes:
        return []
    rel = next(((pid, p) for pid, p in rec.items() if pid.startswith("release_") and pid.endswith("_tripped")), None)
    if rel is None:
        return []
    rel_id, rel_point = rel
    out = []
    t = rel_point["temp_c"]
    while rel_point["temp_c"] - t < RELEASED_COOL_SPAN_C - 1e-9:
        t = round(t - COOL_STEP_C, 4)
        if point_id("release", t, "cool") not in rec:
            out.append(("release", t, "cool", rel_id))
    return out


# ---------------------------------------------------------------------------
# The thermal trajectory: the measured branches driven by the thermal RC
# ---------------------------------------------------------------------------

def build_trace(summary: dict, case: dict, start_point: dict, release_point: dict | None = None, *,
                n_sub: int = 400, recorded_points: dict | None = None) -> dict:
    """One case's aligned trajectory from a corner's measured branches.

    The release target (mode and temperature) follows the last reached state.
    The planner uses it to request a point. Assembly looks it up in
    `recorded_points` or uses a supplied matching `release_point`.
    Every sample carries the common
    time axis and all recorded quantities: `t_s`, `t_c` (pass and sensor
    temperature: one node), `p_w`, `i_a`, `ts_cmp_v` (the branch's settled
    comparator output), `vout_v`, `fault` ("none"/"short"/"released") and
    `phase`. Events mark, in time order, the short, each trip and interruption,
    each reset and reapplication, and the release."""
    ta, theta, cth = case["ta_c"], case["theta_c_per_w"], case["cth_j_per_k"]
    heat_c, cool_c = summary["heat_curve"], summary["cool_curve"]
    heat_i, cool_i = summary["heat_current_curve"], summary["cool_current_curve"]
    pre = start_point["derived"]
    samples: list[dict] = []
    events: list[dict] = []

    en_v = pre["vin_v"]

    def push(t, T, P, I, cmp_v, vout, fault, phase, en=None):
        samples.append({"t_s": t, "t_c": T, "p_w": P, "i_a": I, "ts_cmp_v": cmp_v, "vout_v": vout,
                        "fault": fault, "phase": phase, "en_v": en_v if en is None else en})

    def push_held(t, T, branch, phase, measurement_c):
        power, current, cmp_v, vout = (
            dissipation_at(summary[f"{branch}_{field}"], measurement_c)
            for field in ("curve", "current_curve", "ts_cmp_curve", "vout_curve")
        )
        push(t, T, power, current, cmp_v, vout, "short", phase)

    def walk(t, t0, t1, branch, phase):
        """Advance from `t0` to `t1` along `curve` in `n_sub` substeps. Returns
        (time, reached?): the die stops at its balance point otherwise."""
        curve = summary[f"{branch}_curve"]
        if abs(t1 - t0) < 1e-12:
            push_held(t, t0, branch, phase, t0)
            return t, True
        h = (t1 - t0) / n_sub
        T = t0
        for k in range(n_sub):
            next_T = t1 if k == n_sub - 1 else T + h
            # On a piecewise-linear branch a zero anywhere in this interval is
            # an equilibrium. Midpoint quadrature alone can step across it.
            knots = [x for x, _ in curve if min(T, next_T) < x < max(T, next_T)]
            if any(h * heat_balance_w(x, dissipation_at(curve, x), ta, theta) <= 0
                   for x in (T, *knots, next_T)):
                return t, False
            mid = (T + next_T) / 2
            rate = dTdt(mid, dissipation_at(curve, mid), cth, ta, theta)
            T = next_T
            t += abs(h / rate)
            push_held(t, T, branch, phase, T)
        return t, True

    t = 0.0
    # EN low at t = 0, the bench's EN edge at 100 us; from there the whole
    # pre-fault second is one state (the settled pre-fault window's values; the
    # soft-start ramp itself is not resolved and the pre-fault dissipation is
    # ~30 uW, so the die sits at the ambient). A sample at the fault instant
    # keeps the resampler from inventing a ramp between regulation and the short.
    push(0.0, ta, 0.0, 0.0, pre["ts_cmp_pre_v"], 0.0, "none", "regulating", en=0.0)
    for t in (EN_EDGE_US * 1e-6, T_SHORT_US * 1e-6):
        push(t, ta, pre["p_pre_w"], pre["i_pre_a"], pre["ts_cmp_pre_v"], pre["vout_pre_v"], "none", "regulating")
    t = T_SHORT_US * 1e-6
    push(t, ta, pre["p_pass_w"], pre["i_delivered_a"], pre["ts_cmp_avg_v"], pre["vout_avg_v"], "short", "short_applied")
    events.append({"event": "short_applied", "t_s": t, "t_c": ta})
    T = ta
    t_trip, t_reset = summary.get("t_trip_c"), summary.get("t_reset_c")
    t_eq = equilibrium_temp(heat_c, ta, theta)
    verdict: dict = {"equilibrium_c": t_eq, "theta_c_per_w": theta, "cth_j_per_k": cth,
                     "tau_s": theta * cth}
    problems = []
    release_mode = "conducting_limit"
    release_temp = None

    def record_problem(name):
        last = samples[-1]
        events.append({"event": name, "t_s": last["t_s"], "t_c": last["t_c"]})
        samples.append({**last, "phase": name})
        problems.append(name)

    trips = 0
    if pre["tripped"]:
        # There is no conducting start state from which to integrate a rising edge.
        record_problem("already_tripped_at_start")
        release_mode = "tripped_limit"
        outcome = "already_tripped_at_start"
    elif t_trip is not None and (t_eq is None or t_eq > t_trip):
        first_heat_s = reheat_s = cool_s = period = valley = None
        for cyc in range(max(1, case["cycles"])):
            t0 = t
            release_mode = "conducting_limit"
            t, reached = walk(t, T, t_trip, "heat", "heating")
            if not reached:
                record_problem("trip_unreachable")
                break
            if cyc == 0:
                first_heat_s = t - t0
            else:
                reheat_s = t - t0
                period = cool_s + reheat_s
            T = t_trip
            off_T = summary["t_trip_bracket_c"][1]
            i_off = dissipation_at(cool_i, off_T)
            i_ref = dissipation_at(heat_i, off_T)
            grade = interruption({"i_delivered_a": i_off}, i_ref)
            release_mode = "tripped_limit"
            push_held(t, T, "cool", "tripped", off_T)
            events.append({"event": "trip", "cycle": cyc, "t_s": t, "t_c": T})
            if grade == "interrupted":
                event = "current_interrupted"
            else:
                event = "interruption_unknown" if grade == "unknown" else "interruption_failed"
                samples[-1]["phase"] = event
                problems.append(event)
            events.append({"event": event, "cycle": cyc, "t_s": t, "i_a": i_off, "reference_a": i_ref,
                           "measurement_c": off_T})
            trips += 1
            mid_cooling = case["mode"] == "tripped" and (cyc == case["cycles"] - 1 or t_reset is None)
            target = round(T - RELEASE_TRIPPED_OFFSET_C, 4) if mid_cooling else t_reset
            if target is None:
                target = cool_c[0][0]  # the lowest measured tripped state
            passed_reset = mid_cooling and t_reset is not None and target <= t_reset
            if passed_reset:
                target = min(T, summary["t_reset_bracket_c"][1])
            t0 = t
            t, reached = walk(t, T, target, "cool", "cooling")
            if not reached:
                record_problem("tripped_release_unreachable" if mid_cooling else "reset_unreachable")
                break
            T = target
            if mid_cooling:
                release_mode = "tripped"
                if passed_reset:
                    record_problem("tripped_release_unreachable")
                break
            if t_reset is None:
                valley = T
                record_problem("reset_unbracketed")
                break
            cool_s, valley = t - t0, T
            events.append({"event": "reset", "cycle": cyc, "t_s": t, "t_c": T})
            reset = summary["reset_point"]
            i_on = reset["i_delivered_a"]
            i_ref = dissipation_at(heat_i, reset["temp_c"])
            grade = interruption(reset, i_ref)
            if grade == "reapplied":
                phase, event = "reapplied", "current_reapplied"
            else:
                event = "reapplication_unknown" if grade == "unknown" else "reapplication_failed"
                phase = event
                problems.append(event)
            push(t, T, reset["p_pass_w"], i_on, reset["ts_cmp_avg_v"], reset["vout_avg_v"], "short", phase)
            events.append({"event": event, "cycle": cyc, "t_s": t, "i_a": i_on, "reference_a": i_ref,
                           "measurement_c": reset["temp_c"]})
            release_mode = "reset"
            if grade != "reapplied":
                break
        verdict.update({"first_heat_time_s": first_heat_s, "cool_time_s": cool_s, "reheat_time_s": reheat_s,
                        "period_s": None if problems else period, "valley_t_c": valley})
        outcome = "trips, cycles" if period is not None else "trip reached"
    else:
        target = max(ta, t_eq - SETTLE_DK) if t_eq is not None else heat_c[-1][0]
        t, reached = walk(t, T, target, "heat", "heating")
        settled = reached and t_eq is not None
        verdict["settled"] = settled
        if not settled:
            record_problem("trip_unbracketed" if t_trip is None else "equilibrium_unresolved")
        else:
            release_mode = "eq"
            release_temp = t_eq
            if case["mode"] != "eq":
                record_problem("trip_unreachable")
        outcome = "powered equilibrium"
    verdict.update({"n_trips": trips, "tripped": trips > 0 or pre["tripped"], "peak_t_c": max(s["t_c"] for s in samples),
                    "outcome": ", ".join(dict.fromkeys(problems)) if problems else outcome})
    release_temp = round(samples[-1]["t_c"] if release_temp is None else release_temp, 2)
    target_id = point_id("release", release_temp, release_mode)
    if recorded_points is not None:
        release_point = recorded_points.get(target_id)
    if release_point is not None and point_id("release", release_point["temp_c"], release_point["mode"]) == target_id:
        verdict["release_t_c"] = samples[-1]["t_c"]
        verdict["release_t_s"] = t
        rel = release_point["derived"]["release"]
        t_rel, T_rel = t, samples[-1]["t_c"]
        # From the release instant the dissipation is the release segment's window value (the
        # recovery transient's own current is not resolved); VOUT is the pre-release level at the
        # instant, then the segment's measured instants, then the graded window.
        p_rel = release_point["derived"]["p_pass_w"]
        push(t_rel, T_rel, p_rel, rel["i_delivered_a"], rel["ts_cmp_avg_v"], samples[-1]["vout_v"],
             "released", "released")
        for us, v in sorted((float(k), v) for k, v in rel.get("vout_instants_v", {}).items()):
            push(t_rel + us * 1e-6, T_rel, p_rel, rel["i_delivered_a"], rel["ts_cmp_avg_v"], v, "released", "recovering")
        final = "recovered" if rel["inside_window"] else "not_recovered"
        push(t_rel + REC_WIN_US[0] * 1e-6, T_rel, p_rel, rel["i_delivered_a"], rel["ts_cmp_avg_v"], rel["vout_min_v"],
             "released", final)
        push(t_rel + REC_WIN_US[1] * 1e-6, T_rel, p_rel, rel["i_delivered_a"], rel["ts_cmp_avg_v"], rel["vout_avg_v"],
             "released", final)
        events.append({"event": "released", "t_s": t_rel, "t_c": T_rel, "mode": release_point["mode"]})
        verdict["release"] = {"mode": release_point["mode"], "t_c": release_point["temp_c"], **rel}
    return {"samples": samples, "events": events, "verdict": verdict, "release_target": (release_mode, release_temp)}


def resample(samples: list[dict], n: int = 600) -> list[dict]:
    """Uniform-time resampling of a trajectory to about `n` rows, keeping the
    measured recovery samples and both sides of each state transition in order.
    Interpolate temperature, power, current and the held-short voltages
    between samples. Hold the measured post-release voltage instants."""
    if len(samples) <= n:
        return samples
    t0, t1 = samples[0]["t_s"], samples[-1]["t_s"]
    times = {t0, t1}
    times.update(t0 + (t1 - t0) * k / (n - 1) for k in range(1, n - 1))
    times.update(s["t_s"] for s in samples if s["fault"] == "released")
    for a, b in zip(samples, samples[1:]):
        if a["phase"] != b["phase"] or a.get("en_v") != b.get("en_v") or a["t_s"] == b["t_s"]:
            times.update((a["t_s"], b["t_s"]))

    source_times = [s["t_s"] for s in samples]
    out = []
    for t in sorted(times):
        j = bisect_left(source_times, t)
        if source_times[j] == t:
            # A reset can end cooling, reapply the clamp and release the fault at one instant.
            out.extend(samples[j:bisect_right(source_times, t, lo=j)])
            continue
        a, b = samples[j - 1], samples[j]
        row = {**a, "t_s": t}
        f = (t - a["t_s"]) / (b["t_s"] - a["t_s"])
        quantities = ("t_c", "p_w", "i_a")
        if a["fault"] == b["fault"] == "short":
            quantities += ("ts_cmp_v", "vout_v")
        for k in quantities:
            row[k] = a[k] + f * (b[k] - a[k])
        out.append(row)
    return out
