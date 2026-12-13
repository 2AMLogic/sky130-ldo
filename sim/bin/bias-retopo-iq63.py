#!/usr/bin/env python3
"""Same-campaign 63-point Iq grid for the DR-013 high-VIN Iq candidate (issue #968).

Runs the `sim/iq` experiment on the batch fleet through the corner runner, once
per design, in one campaign so the three legs share one engine and one PDK pin:

  * `record`  the pre-adoption schematic of record, no patch;
  * `dr013`   `sim/bias-retopo/20261029-fullloop-467/candidate-R_BIAS.patch`;
  * `k2h`     `sim/bias-retopo/20261207-highvin-iq-968/candidate-k2h.patch`.

Each leg is `python3 sim/bin/corner-run.py sim/iq --backend batch --no-write
--process tt,ss,ff,sf,fs,ll,hh` over the 7-process x 3-temperature x 3-supply
matrix (63 points, 6 klt sim requests of 21 corners), exactly as #492's two legs
did in one. All legs run in a temporary Git worktree of the pinned pre-adoption
revision. Each candidate patch is applied and reverted there, and
`--no-write` keeps candidate numbers out of
`sim/iq/records/` (a record there would label them the design of record's). The
runner's own grading (`iq_no_load_ua` / `iq_full_load_ua`, `< 30 uA` strict, vout
1.764-1.836 V) is parsed from its console, so the figures here are the harness's,
not a re-implementation of its arithmetic. The klt request and response trees
are copied into the record beside the consoles. The per-corner timeout is 150 s
(about 7 s a corner on the fleet's ngspice-47) so that a 21-corner job's serial
bound stays under the fleet's whole-job ceiling.

Why the design of record is re-run rather than quoted: the attribution records
(`sim/iq/records/20261105-052332-05df7a01.md`, `20261110-223334-f66373a0.md`,
`../20261101-llhh-478/`) were minted on ngspice-46 at the previous PDK pin. The
issue's method note asks that a comparison across engines be replaced by the
design of record alongside in the same campaign; this driver does that at all
63 points and ALSO tabulates the committed figures beside, as a cross-engine
reproduction check rather than as the pass evidence.

The pass condition (issue #968) is graded here from the same-campaign legs:
  - `k2h` full-load Iq < 30 uA at ff/125C/3.30V, fs/125C/3.63V, ll/125C/3.30V;
  - no point where `record` or `dr013` is < 30 uA has `k2h` >= 30 uA;
  - the seven pre-existing exceedances are reported cleared or still carried.

Output: NEW append-only `sim/bias-retopo/<record-id>/` with each leg's console,
`requests/` and `responses/` per leg, `summary.json`, the generated `iq63.md`
(tables and verdict) and a `record.md` that carries the same tables for the
campaign's hand-written narrative to be added around. No local fallback.

Usage:
    python3 sim/bin/bias-retopo-iq63.py --record-id ID [--designs record,dr013,k2h]
                                         [--out-root sim/bias-retopo]
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

REPO = Path(__file__).resolve().parent.parent.parent
SIM = REPO / "sim"
# The base of the k2h adoption PR, with both qualification patches present.
BASELINE = "6ea8be6c3999a30a0cffddb2ff7053437dc6ae21"
DESIGNS = {
    "record": None,
    "dr013": "sim/bias-retopo/20261029-fullloop-467/candidate-R_BIAS.patch",
    "k2h": "sim/bias-retopo/20261207-highvin-iq-968/candidate-k2h.patch",
}
DESIGN_LABEL = {
    "record": "pre-adoption schematic of record (`R_BIAS` res_high_po W=0.42 L=1500)",
    "dr013": "DR-013 candidate (`R_BIAS` res_xhigh_po W=0.42 L=211)",
    "k2h": "issue #968 candidate (`R_BIAS` res_xhigh_po W=0.35 L=370, `M_BIASN2` mult=2)",
}
# The committed ngspice-46 figures the same-campaign legs are checked against.
COMMITTED = {
    "record": [
        SIM / "iq" / "records" / "20261105-052332-05df7a01.md",
        SIM / "iq" / "records" / "20261110-223334-f66373a0.md",
    ],
    "dr013": [SIM / "bias-retopo" / "20261101-llhh-478" / "record.md"],
}
PROCESS = ["tt", "ss", "ff", "sf", "fs", "ll", "hh"]
BOUND = 30.0
CAUSED = [("ff", 125, 3.30), ("fs", 125, 3.63), ("ll", 125, 3.30)]
# `corner-run.py` calls any matrix other than the manifest's 5-process one a
# subset; ll/hh are the ratified Iq row's resistor-skew corners (DR-013 #478).
MATRIX_REASON = (
    "the ratified Iq row's full 63-point matrix: the manifest's 5 MOS process corners plus the "
    "resistor-skew corners ll/hh (DR-013 #478), same sim/iq deck, grading and <30 uA bound"
)
LEG_ARGS = ["--process", "tt,ss,ff,sf,fs,ll,hh", "--subset-reason", MATRIX_REASON]
LEG_TIMEOUT_S = 150
CORNER_RE = re.compile(
    r"\[\s*\d+/\d+\]\s+(\w+?)_(-?\d+)c_([\d.]+)v\s+(PASS|FAIL)\s+"
    r"iq_no_load_ua=(-?[\d.]+), iq_full_load_ua=(-?[\d.]+), "
    r"vout_no_load_v=(-?[\d.]+), vout_full_load_v=(-?[\d.]+)"
)
RUNDIR_RE = re.compile(r"^scratch run dir\s*:\s*(\S+)", re.M)
# Files of the runner's klt trees that are evidence (everything except the
# per-corner engine logs, which the repo ignores, and raw files it never keeps).
KEEP = (".json", ".spice", ".cir", ".spiceinit")


def _engine_scratch(directory: str, names: list[str]) -> list[str]:
    """Files `copytree` leaves behind: engine logs and raw dumps. Only files
    are judged -- a request directory such as `v2.97-tran1` has a suffix too."""
    return [n for n in names if Path(directory, n).is_file() and Path(n).suffix and not n.endswith(KEEP)]


def run_leg(repo: Path, design: str, extra: list[str], out: Path, tag: str) -> tuple[str, Path]:
    """Run one corner-runner leg and archive its klt trees; returns the console
    text and the scratch run dir. Exit 2 (a graded FAIL) is a completed run."""
    cmd = [sys.executable, str(repo / "sim" / "bin" / "corner-run.py"), "sim/iq", "--backend", "batch",
           "--timeout", str(LEG_TIMEOUT_S), "--no-write", *extra]
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=repo)
    console = p.stdout + ("\n--- stderr ---\n" + p.stderr if p.stderr.strip() else "")
    (out / f"iq-{design}-{tag}.console").write_text(console)
    if p.returncode not in (0, 2):
        sys.exit(f"{design}/{tag}: corner-run exited {p.returncode} (harness error); console kept")
    m = RUNDIR_RE.search(console)
    if not m:
        sys.exit(f"{design}/{tag}: no scratch run dir in the console")
    run_dir = Path(m.group(1))
    req_out, resp_out = out / "requests" / f"iq{design}{tag}", out / "responses" / f"iq{design}{tag}-klt-out"
    for src, dst in ((run_dir / "klt-requests", req_out), (run_dir / "klt-out", resp_out)):
        if not src.is_dir():
            sys.exit(f"{design}/{tag}: {src} missing")
        shutil.copytree(src, dst, ignore=_engine_scratch)
    return console, run_dir


def parse_console(console: str) -> dict[tuple, dict]:
    rows = {}
    for m in CORNER_RE.finditer(console):
        p, t, v, st, nl, fl, vnl, vfl = m.groups()
        rows[(p, int(t), float(v))] = {
            "process": p, "temp_c": int(t), "supply_v": float(v), "pass": st == "PASS",
            "iq_no_load_ua": float(nl), "iq_full_load_ua": float(fl),
            "vout_no_load_v": float(vnl), "vout_full_load_v": float(vfl),
        }
    return rows


def parse_committed(paths: list[Path]) -> dict[tuple, dict]:
    """Full-load (and where present no-load) Iq from the committed records:
    the runner's `- **Result**` lines and the #478 merged table rows."""
    rows = {}
    for path in paths:
        for ln in path.read_text().splitlines():
            m = re.match(r"\s+- (\w+?)_(-?\d+)c_([\d.]+)v: (?:PASS|FAIL) \(iq_no_load_ua=([\d.]+)uA; iq_full_load_ua=([\d.]+)uA", ln)
            if m:
                p, t, v, nl, fl = m.groups()
                rows[(p, int(t), float(v))] = {"iq_no_load_ua": float(nl), "iq_full_load_ua": float(fl)}
                continue
            m = re.match(r"\| (\w+) \| (-?\d+) \| ([\d.]+) \| ([\d.]+) \| ([\d.]+) \|", ln)
            if m:
                p, t, v, nl, fl = m.groups()
                rows[(p, int(t), float(v))] = {"iq_no_load_ua": float(nl), "iq_full_load_ua": float(fl)}
    return rows


def point_id(p: str, t: int, v: float) -> str:
    return f"{p} / {t} °C / {v:.2f} V"


def classify(point: tuple, committed: dict[str, dict]) -> str:
    """The #536 attribution's class of a point, on the figures passed in
    (`committed`: the ngspice-46 records, or a same-campaign leg pair).

    The attribution classifies the candidate's failing points only:
    `pre-existing` = the design of record is over the bound too; `caused` =
    the design of record is within it and the candidate is more than the
    0.1 uA quantisation above it. Everything the candidate keeps in budget is
    `in budget`, including a design-of-record failure it happens to clear.
    """
    base = committed["record"].get(point)
    cand = committed["dr013"].get(point)
    if base is None or cand is None:
        return "n/a"
    b, c = base["iq_full_load_ua"], cand["iq_full_load_ua"]
    if c < BOUND:
        return "in budget"
    if b >= BOUND:
        return "pre-existing"
    return "caused" if c > b + 0.1 else "in budget"


def verdict(legs: dict[str, dict], committed: dict[str, dict]) -> tuple[bool, list[str]]:
    notes = []
    ok = True
    for pt in CAUSED:
        x = legs["k2h"][pt]["iq_full_load_ua"]
        good = x < BOUND
        ok &= good
        notes.append(f"- caused point {point_id(*pt)}: `k2h` {x:.1f} uA -> {'PASS' if good else 'FAIL'} (margin {BOUND - x:+.1f} uA)")
    regressions = []
    for pt in sorted(legs["k2h"]):
        if pt not in legs["record"] or pt not in legs["dr013"]:
            continue
        passes_elsewhere = legs["record"][pt]["iq_full_load_ua"] < BOUND or legs["dr013"][pt]["iq_full_load_ua"] < BOUND
        if passes_elsewhere and legs["k2h"][pt]["iq_full_load_ua"] >= BOUND:
            regressions.append(pt)
    ok &= not regressions
    notes.append(
        "- regressions (a point in budget for `record` or `dr013` that `k2h` fails): "
        + ("none" if not regressions else ", ".join(point_id(*p) for p in regressions))
    )
    return ok, notes


def pre_existing(committed: dict[str, dict]) -> list[tuple]:
    """The #536 pre-existing points, in table order: the design of record and
    the DR-013 candidate both over the bound in the committed records."""
    return [q for q in sorted(committed["record"], key=lambda q: (q[2], PROCESS.index(q[0]), q[1]))
            if classify(q, committed) == "pre-existing"]


def render(rid: str, designs: list[str], legs: dict, committed: dict, engines: dict) -> str:
    pts = sorted(legs["k2h"], key=lambda q: (q[2], PROCESS.index(q[0]), q[1]))
    L = [f"# Iq, 63 points, same campaign: {rid}", ""]
    L += ["| design | same-campaign full-load Iq > 30 uA | worst full-load (uA) | at | no-load max (uA) |",
          "|---|---|---|---|---|"]
    for d in designs:
        rows = legs[d]
        bad = [q for q in pts if q in rows and rows[q]["iq_full_load_ua"] >= BOUND]
        w = max((q for q in pts if q in rows), key=lambda q: rows[q]["iq_full_load_ua"])
        nl = max(rows[q]["iq_no_load_ua"] for q in pts if q in rows)
        L.append(f"| `{d}` | {len(bad)} of {sum(q in rows for q in pts)} | {rows[w]['iq_full_load_ua']:.1f} | "
                 f"{point_id(*w)} | {nl:.2f} |")
    L += ["", "## Pass condition (issue #968), graded on the same-campaign legs", ""]
    ok, notes = verdict(legs, committed)
    L += notes
    pre = pre_existing(committed)
    L += ["", f"**Pass condition: {'MET' if ok else 'NOT MET'}.**", "", "## The seven pre-existing points", "",
          "| point | `record` (ngspice-46 record) | `dr013` (ngspice-46 record) | `k2h` same campaign | status |",
          "|---|---|---|---|---|"]
    for pt in pre:
        if pt not in legs["k2h"]:
            continue
        x = legs["k2h"][pt]["iq_full_load_ua"]
        L.append(f"| {point_id(*pt)} | {committed['record'][pt]['iq_full_load_ua']:.1f} | "
                 f"{committed['dr013'][pt]['iq_full_load_ua']:.1f} | {x:.1f} | "
                 f"{'cleared' if x < BOUND else 'still carried'} |")
    L += ["", "## 63-point table", "",
          "Same campaign (one engine, one PDK pin). `nl` = no load, `fl` = 50 mA, uA; `record` / `dr013` / `k2h` columns are the "
          "same-campaign legs; `k2h margin` = 30 uA minus `k2h fl`. `class` is the #536 attribution's class of the point on the "
          "committed ngspice-46 figures: the three `caused` points, the seven `pre-existing` ones, or in budget.", "",
          "| point | record nl | record fl | dr013 nl | dr013 fl | k2h nl | k2h fl | k2h margin | class |",
          "|---|---|---|---|---|---|---|---|---|"]
    for q in pts:
        if any(q not in legs[d] for d in designs):
            L.append(f"| {point_id(*q)} | " + " | ".join("n/a" for _ in range(8)) + " |")
            continue
        r, c, k = (legs[d][q] for d in ("record", "dr013", "k2h"))
        mark = lambda x: f"**{x:.1f}**" if x >= BOUND else f"{x:.1f}"
        L.append(f"| {point_id(*q)} | {r['iq_no_load_ua']:.2f} | {mark(r['iq_full_load_ua'])} | {c['iq_no_load_ua']:.2f} | "
                 f"{mark(c['iq_full_load_ua'])} | {k['iq_no_load_ua']:.2f} | {mark(k['iq_full_load_ua'])} | "
                 f"{BOUND - k['iq_full_load_ua']:+.1f} | {classify(q, committed)} |")
    L += ["", "## Cross-engine reproduction: same campaign against the committed ngspice-46 records", "",
          "| design | points compared | max abs diff no-load (uA) | max abs diff full-load (uA) | points whose verdict flips |",
          "|---|---|---|---|---|"]
    for d in ("record", "dr013"):
        if d not in legs or not committed.get(d):
            continue
        common = [q for q in pts if q in legs[d] and q in committed[d]]
        dn = max(abs(legs[d][q]["iq_no_load_ua"] - committed[d][q]["iq_no_load_ua"]) for q in common)
        df = max(abs(legs[d][q]["iq_full_load_ua"] - committed[d][q]["iq_full_load_ua"]) for q in common)
        flips = [q for q in common if (legs[d][q]["iq_full_load_ua"] >= BOUND) != (committed[d][q]["iq_full_load_ua"] >= BOUND)]
        L.append(f"| `{d}` | {len(common)} | {dn:.4f} | {df:.1f} | {len(flips)}"
                 + (f" ({', '.join(point_id(*q) for q in flips)})" if flips else "") + " |")
    L += ["", "## Engine and pin of this campaign", ""]
    for d, e in engines.items():
        L.append(f"- `{d}`: {e}")
    L += ["", "## Reproduce", "", "```bash",
          f"python3 sim/bin/bias-retopo-iq63.py --record-id {rid} --designs {','.join(designs)}", "```", ""]
    return "\n".join(L)


def engine_summary(resp_dir: Path) -> str:
    vers, stamps, hosts = set(), set(), set()
    for f in sorted(resp_dir.glob("*/response.json")):
        r = json.loads(f.read_text())
        e = r.get("environment", {})
        rem = e.get("remote", {}) if isinstance(e.get("remote"), dict) else {}
        vers.add(str(e.get("engine_version")))
        stamps.add(str((rem.get("worker_environment") or {}).get("pdk", {}).get("stamp_text")))
        hosts.add(str(e.get("engine_host")))
    return f"ngspice-{','.join(sorted(vers))} on the {','.join(sorted(hosts))}; worker PDK stamp {', '.join(sorted(stamps))}"


def git(repo: Path, *args: str) -> None:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if result.returncode:
        sys.exit(f"git {' '.join(args)} failed: {result.stderr.strip()}")


@contextmanager
def campaign_worktree() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(prefix="bias-retopo-iq63-") as tmp:
        repo = Path(tmp) / "repo"
        git(REPO, "worktree", "add", "--detach", str(repo), BASELINE)
        try:
            yield repo
        finally:
            # The temporary worktree can also contain the runner's scratch trees.
            git(REPO, "worktree", "remove", "--force", str(repo))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--record-id", required=True)
    ap.add_argument("--designs", default=",".join(DESIGNS))
    ap.add_argument("--out-root", default="sim/bias-retopo")
    args = ap.parse_args()
    designs = [d for d in args.designs.split(",") if d]
    unknown = [d for d in designs if d not in DESIGNS]
    if unknown:
        sys.exit(f"unknown design(s) {unknown}; choose from {sorted(DESIGNS)}")
    if sorted(designs) != sorted(DESIGNS):
        sys.exit(f"the pass condition is graded against both other legs; run all of {sorted(DESIGNS)}")
    out = REPO / args.out_root / args.record_id
    # The record directory may already hold the candidate patch; campaign output may not.
    if (out / "summary.json").exists() or list(out.glob("iq-*.console")):
        sys.exit(f"{out} already holds an Iq campaign; campaign records are append-only (pick a new --record-id)")
    legs: dict[str, dict] = {}
    with campaign_worktree() as repo:
        for patch in DESIGNS.values():
            if patch is not None:
                git(repo, "apply", "--check", patch)
        out.mkdir(parents=True, exist_ok=True)
        for d in designs:
            patch = DESIGNS[d]
            if patch is not None:
                git(repo, "apply", patch)
            try:
                console, _ = run_leg(repo, d, LEG_ARGS, out, "63")
            finally:
                if patch is not None:
                    git(repo, "apply", "-R", patch)
            legs[d] = parse_console(console)
            if len(legs[d]) != 63:
                sys.exit(f"{d}: {len(legs[d])} graded corners, expected 63")
    committed = {d: parse_committed(paths) for d, paths in COMMITTED.items()}
    engines = {d: engine_summary(out / "responses" / f"iq{d}63-klt-out") for d in designs}
    ok, _ = verdict(legs, committed)
    (out / "summary.json").write_text(json.dumps(
        {"record_id": args.record_id, "designs": designs, "bound_ua": BOUND, "caused_points": [list(q) for q in CAUSED],
         "legs": {d: [legs[d][q] for q in sorted(legs[d], key=lambda q: (q[2], PROCESS.index(q[0]), q[1]))] for d in designs},
         "engines": engines, "pass_condition_met": ok}, indent=1) + "\n")
    text = render(args.record_id, designs, legs, committed, engines)
    (out / "iq63.md").write_text(text)
    rp = out / "record.md"
    if not rp.exists():
        rp.write_text(text)
    print(text.split("## 63-point table")[0])
    print(f"record: {out}")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
