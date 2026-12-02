"""Thermal trip and release searches shared by the local drivers and batch planner."""

from __future__ import annotations

import datetime
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

__all__ = [
    "COARSE_GRID_C",
    "THERMAL_EXTRA_MARKERS",
    "THERMAL_PROGRESS_RE",
    "ThermalRunner",
    "at",
    "bisect",
    "coarse_bracket",
    "cold_enable_temps",
    "read_dat",
    "single_corner_campaign",
    "thermal_deck_frame",
    "thermal_scrub_log",
    "tripped",
]


def read_dat(path: Path, names):
    """Parse an ngspice `wrdata` file: (time, value) column pairs, one pair per
    vector in `names` order. Returns (time vector from column 0, {name: values})."""
    rows = [list(map(float, ln.split())) for ln in path.read_text().splitlines() if ln.strip()]
    t = [r[0] for r in rows]
    return t, {n: [r[2 * i + 1] for r in rows] for i, n in enumerate(names)}


def at(t, y, t_us):
    """Nearest-sample value of `y` at `t_us` microseconds (no interpolation;
    ties pick the first index, out-of-range targets pick an endpoint)."""
    target = t_us * 1e-6
    best = min(range(len(t)), key=lambda i: abs(t[i] - target))
    return y[best]


def tripped(v_cmp: float, supply_v: float) -> bool:
    """Comparator output counts as tripped when strictly below half-supply."""
    return v_cmp < supply_v / 2


def bisect(pred, lo, hi, tol, want_lowest):
    """pred is monotone: for want_lowest, False..False True..True over [lo,hi]
    (find the lowest True); otherwise True..True False..False (highest True)."""
    assert pred(hi) if want_lowest else pred(lo), "bracket end does not satisfy predicate"
    assert (not pred(lo)) if want_lowest else (not pred(hi)), "bracket other end already satisfies predicate"
    while hi - lo > tol:
        mid = round((lo + hi) / 2, 4)
        ok = pred(mid)
        if want_lowest:
            lo, hi = (lo, mid) if ok else (mid, hi)
        else:
            lo, hi = (mid, hi) if ok else (lo, mid)
    return lo, hi


# ---- cold-start / EN re-enable temperature schedule (issue #715) -------------
# The temperatures the cold-start and EN disable/re-enable checks run at,
# derived from the two bracket midpoints.  One definition shared by
# sim/thermal/run_hysteresis.py, sim/thermal-regen-cmp/run_demo.py and
# sim/bin/batch_thermal_staircase.py (previously three identical copies, so a
# schedule change needed three edits and a fourth copy lived on in a test).


def cold_enable_temps(reset_mid: float, trip_mid: float) -> list[int]:
    """Sorted whole-degree temperatures for the cold-start and EN re-enable
    checks: seven offsets around the two midpoints (-8/-1/+2 around
    `reset_mid`, the window middle, -2/+1/+8 around `trip_mid`), rounded to
    degrees C, de-duplicated and sorted.  A pure function of the midpoints,
    so a resumed batch run reproduces the same set."""
    return sorted({round(x) for x in (reset_mid - 8, reset_mid - 1, reset_mid + 2, (reset_mid + trip_mid) / 2,
                                      trip_mid - 2, trip_mid + 1, trip_mid + 8)})


# ---- thermal staircase runner frame (issue #597) -----------------------------
# The `deck_text`/`Runner` shell around the helpers above, which the two
# thermal drivers (run_hysteresis.py, run_demo.py) previously carried as two
# ~62-line copies, 41 of them byte-identical.


THERMAL_PROGRESS_RE = re.compile(r"\s*Reference value :\s*[-+0-9.eE]+")

# Marker net scanned when corner-run's `detect_solver_diagnostic` finds nothing.
# "Error:" is deliberately included for BOTH benches (issue #597): one copy had
# drifted without it, and a wider net can only surface a diagnostic sooner,
# never hide one the narrower net caught.
THERMAL_EXTRA_MARKERS = ("source stepping failed", "timestep too small", "Transient op", "Error:")


def thermal_scrub_log(raw: str, drop_prefixes: tuple = ()) -> str:
    """Normalised run log for a thermal staircase point: CR -> LF, the
    transient `Reference value :` progress lines blanked, blank lines dropped,
    and lines starting with any of `drop_prefixes` removed (the
    integrated-LDO bench filters its echoed `option SCALE` card)."""
    return "\n".join(
        ln
        for ln in (THERMAL_PROGRESS_RE.sub("", x).rstrip() for x in raw.replace("\r", "\n").splitlines())
        if ln and not ln.startswith(drop_prefixes)
    )


def thermal_deck_frame(
    netlist_body: list[str], pdk, temp_c: float, dist_param: str, dist_val, en_dip: str, dat: str,
    *, vectors: list[str], banner: str, process: str, vsup, tstep: str, t_stop_us,
    extra_options: tuple = (),
) -> str:
    """The deck head/`.control` frame shared by the two thermal staircase
    benches: the `vsup` / disturbance / `en_dip` `.param`s, `.temp`, `.lib`,
    then `tran ... uic` + `wrdata`.  Bench-specific: `banner`, the disturbance
    `.param` name, any `extra_options` `.option` cards, the wrdata `vectors`
    and the corner/`tran` values."""
    head = [
        banner,
        f"* corner: {process} / {vsup} V / {temp_c} C",
        f".param vsup={vsup}",
        f".param {dist_param}={dist_val}",
        f".param en_dip={en_dip}",
        *extra_options,
        f".temp {temp_c}",
        f'.lib "{pdk.lib_file}" {process}',
    ]
    ctl = [
        ".control",
        "save all",
        f"tran {tstep} {t_stop_us}u uic",
        f"wrdata {dat} " + " ".join(vectors),
        "quit",
        ".endc",
        ".end",
        "",
    ]
    return "\n".join(head + netlist_body + ctl)


class ThermalRunner:
    """The local single-corner ngspice staircase runner shared by the two
    thermal benches (sim/thermal/run_hysteresis.py `--backend local` and
    sim/thermal-regen-cmp/run_demo.py): deck write, the `ngspice -b`
    invocation, log scrub + solver-diagnostic fallback, the missing-`.dat`
    error, the per-run `.log`/`.csv` writers, the run counter / `runs` list,
    the progress line and the two monotone hold predicates.

    Subclasses declare their bench constants as class attributes, bind their
    module-level `deck_text` (so it late-binds the module's PROCESS/VSUP),
    and return the bench-specific half of each per-run record from
    `measure(t, v)` (merged after the shared id/corner/tripped-flags frame).
    """

    KEYS: list = []     # read_dat vector names, in wrdata order
    AMP_KEY = ""        # per-run record key carrying the disturbance amplitude
    HOT_AMP = 0.0       # default disturbance amplitudes for the hold predicates
    COLD_AMP = 0.0
    # amplitude-robustness points of the local campaign's stage [3] (issue #869), in bench units
    AMPS_HOT: tuple = ()
    AMPS_COLD: tuple = ()
    T_COLD = T_FORCED = T_HOLD = T_EN_LOW = T_REEN = 0.0  # observation instants (us)
    # Deliberately ONE decimation target for both benches (issue #597): the
    # pre-refactor copies had drifted to 220 vs 260 rows.  The CSV is a
    # human-inspection convenience artifact, not graded evidence, so the
    # unified value carries no bench-specific meaning.
    CSV_ROWS = 260
    # Log-line prefixes dropped before the diagnostic scan; per-bench (the
    # integrated-LDO bench echoes its `option SCALE` card into the log).
    LOG_DROP_PREFIXES: tuple = ()
    EXTRA_MARKERS = THERMAL_EXTRA_MARKERS

    def __init__(self, out: Path, pdk, body, supply_v, detect_diag, work_prefix: str):
        self.out, self.pdk, self.body = out, pdk, body
        self.supply_v, self.detect_diag = supply_v, detect_diag
        self.n = 0
        self.runs: list[dict] = []
        self.work = Path(tempfile.mkdtemp(prefix=work_prefix))
        shutil.copy(Path(__file__).resolve().parents[1] / "spiceinit", self.work / ".spiceinit")
        (out / "runs").mkdir(parents=True, exist_ok=True)

    def rid_suffix(self, amp: float) -> str:
        """Disturbance tag in the run id, in bench units; empty when amp == 0."""
        return ""

    def amp_label(self, amp: float) -> str:  # pragma: no cover - overridden by both benches
        """Disturbance amplitude as the `amplitude_robustness` keys spell it, in bench units."""
        raise NotImplementedError

    def measure(self, t, v) -> dict:  # pragma: no cover - overridden by both benches
        raise NotImplementedError

    def run(self, scenario: str, temp_c: float, amp: float = 0.0, en_dip: str = "vsup") -> dict:
        self.n += 1
        rid = f"{self.n:03d}_{scenario}_{temp_c:g}C" + self.rid_suffix(amp)
        dat = self.work / f"{rid}.dat"
        deck = self.work / f"{rid}.cir"
        deck.write_text(self.deck_text(self.body, self.pdk, temp_c, amp, en_dip, str(dat)))
        proc = subprocess.run(
            ["ngspice", "-b", str(deck)],
            cwd=self.work, capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL,
        )
        log = thermal_scrub_log(proc.stdout + "\n" + proc.stderr, self.LOG_DROP_PREFIXES)
        diag = self.detect_diag(log) or next(
            (ln.strip() for ln in log.splitlines() if any(m in ln for m in self.EXTRA_MARKERS)), None
        )
        if not dat.is_file():
            raise RuntimeError(f"{rid}: ngspice produced no data (rc={proc.returncode})\n{log[-800:]}")
        t, v = read_dat(dat, self.KEYS)
        res = {
            "id": rid, "scenario": scenario, "temp_c": temp_c, self.AMP_KEY: amp, "en_dip": en_dip,
            "ngspice_rc": proc.returncode, "solver_diagnostic": diag,
            "cold_start_tripped": tripped(at(t, v["ts_cmp"], self.T_COLD), self.supply_v),
            "forced_tripped": tripped(at(t, v["ts_cmp"], self.T_FORCED), self.supply_v),
            "hold_tripped": tripped(at(t, v["ts_cmp"], self.T_HOLD), self.supply_v),
            **self.measure(t, v),
        }
        (self.out / "runs" / f"{rid}.log").write_text(log + "\n")
        with (self.out / "runs" / f"{rid}.csv").open("w") as f:
            f.write("t_us," + ",".join(self.KEYS) + "\n")
            for i in range(0, len(t), max(1, len(t) // self.CSV_ROWS)):
                f.write(f"{t[i]*1e6:.3f}," + ",".join(f"{v[k][i]:.5f}" for k in self.KEYS) + "\n")
        self.runs.append(res)
        print(f"  {rid}: forced={'T' if res['forced_tripped'] else 'u'} hold={'T' if res['hold_tripped'] else 'u'}"
              f" cold={'T' if res['cold_start_tripped'] else 'u'} diag={diag}", flush=True)
        return res

    # ---- monotone hold predicates -------------------------------------
    def tripped_held(self, temp, amp=None):
        r = self.run("hot", temp, self.HOT_AMP if amp is None else amp)
        return r["forced_tripped"] and r["hold_tripped"]

    def untripped_held(self, temp, amp=None):
        r = self.run("cold_exc", temp, self.COLD_AMP if amp is None else amp)
        return (not r["forced_tripped"]) and (not r["hold_tripped"])


# ---- single-corner staircase campaign (issue #869) ---------------------------
# The four-stage local campaign around the runner above, which the two thermal
# drivers previously carried as two ~70-line copies, together with the
# result.json assembly, the three-line bracket summary and the workdir cleanup.

COARSE_GRID_C = (130, 140, 150, 160, 170, 180, 190)  # stage [1]: the 10 C grid


def coarse_bracket(held: dict, below) -> tuple:
    """(lo, hi) bracket that a coarse-grid hold map implies: `lo` is the highest
    grid point with every point at or below it evaluating to `below`, `hi` the
    next grid point.  The tripped-held map runs F..F T..T (`below` False), the
    untripped-held map T..T F..F (`below` True)."""
    grid = sorted(held)
    lo = max(T for T in grid if all(held[x] == below for x in grid if x <= T))
    return lo, min(T for T in grid if T > lo and held[T] != below)


def single_corner_campaign(r, tol: float, *, rec_id: str, issue: int, process: str, command: str,
                           tools: dict, git: dict, extra: dict | None = None,
                           banner_suffix: str = "") -> dict:
    """Run the local single-corner staircase campaign on `r` (a ThermalRunner)
    and write its `result.json` into `r.out` -- the one campaign behind both
    drivers' local routes (sim/thermal-regen-cmp/run_demo.py and
    sim/thermal/run_hysteresis.py --backend local):

      [1] the coarse COARSE_GRID_C grid -> the monotone bracket of each hold predicate
      [2] bisection: T_reset (falling; tripped state held) and T_trip (rising; untripped held)
      [3] amplitude robustness at the flip points (r.AMPS_HOT / r.AMPS_COLD, spelled by r.amp_label)
      [4] cold start and EN disable/re-enable on the cold_enable_temps schedule

    then the three-line bracket summary, and `r.work` removed.  The provenance
    (`rec_id`, `issue`, `process`, `command`, `tools`, `git` -> `repo`) is
    written through verbatim, the corner being `process` / `r.supply_v`;
    `extra` holds the top-level keys one bench adds between
    `runs_with_solver_diagnostic` and `runs`, and `banner_suffix` extends the
    first stdout line.  Returns the written result."""
    print(f"record {rec_id}: {process} / {r.supply_v} V, bisection tol {tol} C{banner_suffix}", flush=True)

    print("[1] coarse bracket (10 C grid)", flush=True)
    held_t = {T: r.tripped_held(T) for T in COARSE_GRID_C}
    held_u = {T: r.untripped_held(T) for T in COARSE_GRID_C}
    t_lo_reset, t_hi_reset = coarse_bracket(held_t, False)
    t_lo_trip, t_hi_trip = coarse_bracket(held_u, True)

    print("[2] bisect T_reset (falling) and T_trip (rising)", flush=True)
    reset_lo, reset_hi = bisect(r.tripped_held, t_lo_reset, t_hi_reset, tol, True)
    trip_lo, trip_hi = bisect(r.untripped_held, t_lo_trip, t_hi_trip, tol, False)
    reset_mid, trip_mid = (reset_lo + reset_hi) / 2, (trip_lo + trip_hi) / 2

    print("[3] amplitude robustness at the flip points", flush=True)
    robust = {}
    for amp in r.AMPS_HOT:
        robust[f"tripped_held_{r.amp_label(amp)}_at_{reset_hi:g}C"] = r.tripped_held(reset_hi, amp)
        robust[f"tripped_held_{r.amp_label(amp)}_at_{reset_lo:g}C"] = r.tripped_held(reset_lo, amp)
    for amp in r.AMPS_COLD:
        robust[f"untripped_held_{r.amp_label(amp)}_at_{trip_lo:g}C"] = r.untripped_held(trip_lo, amp)
        robust[f"untripped_held_{r.amp_label(amp)}_at_{trip_hi:g}C"] = r.untripped_held(trip_hi, amp)

    print("[4] cold start and EN disable/re-enable inside and outside the window", flush=True)
    pts = cold_enable_temps(reset_mid, trip_mid)
    cold = {T: r.run("cold", T) for T in pts}
    en = {T: r.run("en", T, r.HOT_AMP, "0") for T in pts}

    diag_runs = [x["id"] for x in r.runs if x["solver_diagnostic"]]
    result = {
        "record_id": rec_id,
        "issue": issue,
        "corner": {"process": process, "supply_v": r.supply_v, "note": "single corner; NOT PVT qualification"},
        "bisection_tol_c": tol,
        "t_reset_falling_c": {"bracket": [reset_lo, reset_hi], "midpoint": reset_mid,
                              "def": "lowest T at which the tripped state is still held"},
        "t_trip_rising_c": {"bracket": [trip_lo, trip_hi], "midpoint": trip_mid,
                            "def": "highest T at which the untripped state is still held"},
        "hysteresis_c": {
            "midpoint": trip_mid - reset_mid,
            "min": trip_lo - reset_hi, "max": trip_hi - reset_lo,
            "grid_resolution_c": 2.0,
            "exceeds_grid_resolution": (trip_lo - reset_hi) > 2.0,
        },
        "amplitude_robustness": robust,
        "cold_start_by_temp": {str(T): {"tripped": x["cold_start_tripped"], "sns_minus_ref_mv": x["sns_minus_ref_mv_at_hold"]}
                               for T, x in cold.items()},
        "en_reenable_from_tripped_by_temp": {
            str(T): {
                "tripped_before_dip": x["hold_tripped"], "ts_cmp_while_en_low_v": x["ts_cmp_while_en_low_v"],
                # only the integrated bench's measure() observes EN itself
                **({"en_while_low_v": x["en_while_low_v"]} if "en_while_low_v" in x else {}),
                "tripped_after_reenable": x["after_en_reenable_tripped"],
            } for T, x in en.items()},
        "n_runs": len(r.runs),
        "runs_with_solver_diagnostic": diag_runs,
        **(extra or {}),
        "runs": r.runs,
        "tools": tools,
        "pdk": {"variant": r.pdk.variant, "installed_commit": r.pdk.installed_commit,
                "pinned_commit": r.pdk.pin["open_pdks_commit"], "lib": str(r.pdk.lib_file)},
        "repo": git,
        "command": command,
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    }
    (r.out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    h = result["hysteresis_c"]
    print(f"T_reset(falling) = {reset_mid:.3f} C [{reset_lo:g},{reset_hi:g}]")
    print(f"T_trip(rising)   = {trip_mid:.3f} C [{trip_lo:g},{trip_hi:g}]")
    print(f"hysteresis = {h['midpoint']:.3f} C (min {h['min']:.3f}, max {h['max']:.3f}); solver-diagnostic runs: {diag_runs}")
    shutil.rmtree(r.work, ignore_errors=True)
    return result
