#!/usr/bin/env python3
"""Batch-only stability screen of two follow-on R_CZ networks against one fresh baseline (#1068).

`run` mints a new record; `report` regenerates its tables from the saved responses.
The grid, limits, operating-point check and stage gates are #691's, imported unchanged.
"""

import argparse
import importlib
import json
import math
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
screen = importlib.import_module("rcz-shelf-691")
report691 = importlib.import_module("rcz-shelf-691-report")
fc = screen.fc

# name: (series length, bypassed length) in um of 0.42 um xhigh_po, bypass capacitance in pF.
CANDIDATES = {"c143": (39, 104, 27), "c286": (78, 208, 27)}
DESIGNS = ("baseline", *CANDIDATES)
ORIGINAL = "XR_CZ EA_CZ EA_OUT 0 sky130_fd_pr__res_xhigh_po W=0.42 L=52 mult=1 m=1"
C_COMP = 150e-12
# Nominal ohm/um of the 0.42 um body, from #370's measured 832 um = 4811 kohm.
OHM_PER_UM = 4811e3 / 832


def variant(body, design):
    if design == "baseline":
        return body
    series, bypassed, cap = CANDIDATES[design]
    if body.splitlines().count(ORIGINAL) != 1:
        raise ValueError("production R_CZ has changed; recheck the candidate")
    return fc.sub_line(
        body,
        "XR_CZ",
        "\n".join(
            (
                ORIGINAL.replace("EA_OUT", "RZ_MID").replace("L=52", f"L={series}"),
                ORIGINAL.replace("XR_CZ EA_CZ", "XR_EXT RZ_MID").replace(
                    "L=52", f"L={bypassed}"
                ),
                f"C_BYP RZ_MID EA_OUT {cap}p",
            )
        ),
    )


def poles_zeros(design):
    """Nominal corner frequencies (Hz) of the series network R1 + R2||Cb + C_COMP.

    Ideal R and C, no resistor parasitics. These are the zeros and the pole of the
    branch impedance, not of the closed loop.
    """
    if design == "baseline":
        return {"zeros": [1 / (2 * math.pi * 52 * OHM_PER_UM * C_COMP)], "pole": None}
    series, bypassed, cap = CANDIDATES[design]
    r1, r2, cb = series * OHM_PER_UM, bypassed * OHM_PER_UM, cap * 1e-12
    a = r1 * r2 * cb * C_COMP
    b = r2 * cb + C_COMP * (r1 + r2)
    root = math.sqrt(b * b - 4 * a)
    return {
        "zeros": sorted((b + s * root) / (2 * a) / (2 * math.pi) for s in (-1, 1)),
        "pole": 1 / (2 * math.pi * r2 * cb),
    }


def submit_design(out, pdk, body, stage, design, env, workers):
    jobs = screen.ac_requests(out, pdk, body, stage, design, variant)
    jobs += screen.op_requests(out, pdk, body, stage, design, variant)
    return screen.submit(jobs, out, env, workers)


def pair_rows(out, stage, meta, cand):
    return screen.ac_rows(out, stage, meta, ("baseline", cand))


def run(args):
    out = args.outdir.resolve()
    pdk, root, env = fc.preamble(args.workers, out)
    sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=fc.REPO, text=True
    ).strip()
    subprocess.run(
        ["git", "diff", "--quiet", sha, "--", "design", "sim/bin",
         "sim/loop-gain/testbench", "sim/pdk.json", "sim/xschemrc"],
        cwd=fc.REPO,
        check=True,
    )
    scratch = out / "preflight"
    scratch.mkdir(parents=True)
    probe = subprocess.run(
        [sys.executable, str(HERE / "batch-preflight.py"), "--keep", "--json"],
        env={**env, "TMPDIR": str(scratch)},
        capture_output=True,
        text=True,
    )
    text = probe.stdout + probe.stderr
    (scratch / "probe.txt").write_text(
        "\n".join(line.rstrip() for line in text.splitlines()) + "\n"
    )
    info = next(
        (
            json.loads(s)
            for s in probe.stdout.splitlines()
            if s.startswith("{") and s.endswith("}")
        ),
        {"exit": probe.returncode or 1, "reason": "missing preflight report"},
    )
    meta = {
        "dut_sha": sha,
        "klt": subprocess.check_output(["klt", "--version"], text=True).strip(),
        "candidates": CANDIDATES,
        "preflight": info,
        "errors": {},
    }

    def checkpoint():
        (out / "campaign.json").write_text(json.dumps(meta, indent=2) + "\n")

    checkpoint()
    if probe.returncode or info["exit"] or not info.get("job_id"):
        print(info.get("reason"), file=sys.stderr)
        return 1
    (out / "requests").mkdir()
    body = fc.netlist("tb_loop_gain", out / "requests", root)
    for design in DESIGNS:
        meta["errors"].update(
            submit_design(out, pdk, body, "tt", design, env, args.workers)
        )
        checkpoint()
    survivors = [
        c for c in CANDIDATES if screen.advance(pair_rows(out, "tt", meta, c), "tt")
    ]
    if survivors:
        for design in ("baseline", *survivors):
            meta["errors"].update(
                submit_design(out, pdk, body, "pvt", design, env, args.workers)
            )
            checkpoint()
        survivors = [
            c for c in survivors if screen.advance(pair_rows(out, "pvt", meta, c), "pvt")
        ]
    if survivors:
        for design in ("baseline", *survivors):
            jobs = screen.survivor_requests(out, pdk, body, design, variant)
            meta["errors"].update(screen.submit(jobs, out, env, args.workers))
            checkpoint()
    return int(bool(meta["errors"]))


def passes(row):
    return not row["reason"] and row["pm"] >= fc.PM_MIN and row["gm"] >= fc.GM_MIN


def counts(rows):
    invalid = sum(1 for r in rows if r["reason"])
    passed = sum(1 for r in rows if passes(r))
    return {"pass": passed, "fail": len(rows) - invalid - passed, "invalid": invalid}


def compare(base, cand):
    """Paired changes at matching conditions; an invalid side is never graded."""
    out = {"improvements": [], "regressions": [], "unpaired": []}
    for b, c in zip(base, cand, strict=True):
        where = report691.condition(b)
        if b["reason"] or c["reason"]:
            out["unpaired"].append(where)
        elif passes(c) and not passes(b):
            out["improvements"].append(where)
        elif passes(b) and not passes(c):
            out["regressions"].append(where)
    return out


def required_requests(stage, design):
    """Each request a stage submits for one design, with the corners it must return."""
    if stage == "survivor":
        keys = (f"{c}__{design}" for c in ("iq", "r1to50mA", "f50to1mA"))
        return {k: screen.adaptive.OP_CORNERS for k in keys}
    keys = [screen.key_for(stage, design, *p) for p in screen.grid(stage)]
    return {k: screen.CORNERS[stage] for k in (*keys, screen.op_key(stage, design))}


def unreturned(out, meta, stage, design):
    """Request keys that are refused or not fully answered by the fleet.

    A returned corner counts as an attempt even when its measurement is invalid
    (e.g. no phase crossing); a submit refusal or a batch runner fault does not.
    """
    missing = []
    for key, corners in required_requests(stage, design).items():
        resp = screen.response(out, key)
        for process, temp in corners:
            c, job, _ = screen.corner_data(resp, process, temp)
            refused = any(
                str(d.get(k, "")).startswith("batch_")
                for d in c.get("diagnostics", [])
                for k in ("code", "runner_code")
            )
            if key in meta["errors"] or not c or not job or refused:
                missing.append(key)
                break
    return missing


def disposition(base, cand, complete_pass, missing=()):
    """ADOPT needs every gate. REJECT: no net gain over matched valid pairs, else REVISE."""
    if missing:
        return "INCOMPLETE"
    if complete_pass:
        return "ADOPT for full qualification"
    if len(cand) != len(base) or counts(cand)["invalid"] == len(cand):
        return "INCOMPLETE"
    pair = compare(base, cand)
    net = len(pair["improvements"]) - len(pair["regressions"])
    return "REVISE" if net > 0 else "REJECT"


def summarize(base, cand):
    """One AC stage's counts, paired changes, baseline blocks and controlling rows.

    `controlling` lists what holds the stage gate shut: an invalid baseline row, or a
    candidate row that is invalid or fails.
    """
    controlling = []
    for b, c in zip(base, cand, strict=True):
        where = report691.condition(b)
        if b["reason"]:
            controlling.append(f"{where}: baseline invalid")
        if c["reason"]:
            controlling.append(f"{where}: candidate invalid")
        elif not passes(c):
            controlling.append(f"{where}: candidate fails")
    return {
        "counts": {"baseline": counts(base), "candidate": counts(cand)},
        **compare(base, cand),
        "blocking_baseline_rows": report691.blocking_baseline(base),
        "controlling": controlling,
    }


def cell(row):
    pm, gm = report691.fmt(row["pm"]), report691.fmt(row["gm"])
    if row["reason"]:
        # A rejected GM is never published as a number.
        return f"{pm} / — INVALID"
    return f"{pm} / {gm}" + ("" if passes(row) else " FAIL")


def render(out):
    meta = json.loads((out / "campaign.json").read_text())
    rows = {
        d: [r for r in screen.ac_rows(out, "tt", meta, (d,))] for d in DESIGNS
    }
    preflight = meta["preflight"]
    missing = [] if not preflight["exit"] and preflight.get("job_id") else ["preflight"]
    missing += [k for d in DESIGNS for k in unreturned(out, meta, "tt", d)]
    verdict = {
        "counts": {d: counts(rows[d]) for d in DESIGNS},
        "blocking_baseline_rows": report691.blocking_baseline(rows["baseline"]),
        "network": {d: poles_zeros(d) for d in DESIGNS},
        "candidates": {},
        "not_run": [],
    }
    lines = [
        "# Follow-on R_CZ screen (#1068): tt / 27 °C / 3.30 V",
        "",
        f"Cells are PM (°) / GM (dB). A valid point passes at PM ≥ {fc.PM_MIN:g}° and GM ≥ {fc.GM_MIN:g} dB.",
        "",
        "| C_OUT / ESR / load / PVT | " + " | ".join(DESIGNS) + " |",
        "|---|" + "---|" * len(DESIGNS),
    ]
    for i, row in enumerate(rows["baseline"]):
        cells = " | ".join(cell(rows[d][i]) for d in DESIGNS)
        lines.append(f"| {report691.condition(row)} | {cells} |")
    lines += ["", "## Counts", "", "| Design | Pass | Fail | Invalid |", "|---|---:|---:|---:|"]
    for d, n in verdict["counts"].items():
        lines.append(f"| {d} | {n['pass']} | {n['fail']} | {n['invalid']} |")
    lines += ["", "## Invalid rows", "", "| Design | Condition | Readable PM (°) | Reason |", "|---|---|---:|---|"]
    for d in DESIGNS:
        for r in rows[d]:
            if r["reason"]:
                lines.append(
                    f"| {d} | {report691.condition(r)} | {report691.fmt(r['pm'])} | {' '.join(r['reason'].split())} |"
                )
    lines.append("")
    report691.blocking_table(lines, "tt", verdict["blocking_baseline_rows"])
    for cand in CANDIDATES:
        reached = {"tt": (rows["baseline"], rows[cand])}
        survivor = {}
        complete_pass = False
        gaps = [k for k in missing if k == "preflight"]
        for d in ("baseline", cand):
            gaps += unreturned(out, meta, "tt", d)
        if screen.advance(rows["baseline"] + rows[cand], "tt"):
            pvt = pair_rows(out, "pvt", meta, cand)
            reached["pvt"] = (pvt[: len(pvt) // 2], pvt[len(pvt) // 2 :])
            lines += [f"## {cand} ss/ff", "", f"In the tables below, the column headed Shelf is {cand}.", ""]
            report691.ac_table(lines, f"{cand} pvt", pvt)
            for d in ("baseline", cand):
                gaps += unreturned(out, meta, "pvt", d)
            if screen.advance(pvt, "pvt"):
                for d in ("baseline", cand):
                    gaps += unreturned(out, meta, "survivor", d)
                lines += [f"## {cand} Iq and load steps", ""]
                iq, tran = report691.survivor_tables(out, lines, cand)
                complete_pass = all(r["passed"] for r in iq + tran)
                survivor = {"iq": iq, "transients": tran}
            else:
                verdict["not_run"].append(f"{cand}: Iq and load steps (ss/ff AC gate not cleared)")
        else:
            verdict["not_run"].append(
                f"{cand}: ss/ff AC, Iq and load steps (tt paired AC gate not cleared)"
            )
        stages = {name: summarize(*r) for name, r in reached.items()}
        # Net gain and the lists below span every AC stage this candidate reached.
        base_all = [r for b, _ in reached.values() for r in b]
        cand_all = [r for _, c in reached.values() for r in c]
        pair = {**compare(base_all, cand_all), **survivor, "stages": stages}
        state = disposition(base_all, cand_all, complete_pass, gaps)
        # A reached stage with no valid candidate row has measured nothing about it.
        if any(counts(c)["invalid"] == len(c) for _, c in reached.values()):
            state = "INCOMPLETE"
        pair["disposition"] = state
        pair["missing_requests"] = gaps
        missing += [k for k in gaps if k not in missing]
        verdict["candidates"][cand] = pair
        if "pvt" in stages:
            blocks = stages["pvt"]["blocking_baseline_rows"]
            verdict["blocking_baseline_rows"] += [
                b for b in blocks if b not in verdict["blocking_baseline_rows"]
            ]
            report691.blocking_table(lines, "pvt", blocks)
        lines += [f"## {cand} paired against baseline: {state}", ""]
        lines += [
            "| AC stage | Design | Pass | Fail | Invalid | Improvements | Regressions | Unpaired | Baseline blocks |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for name, st in stages.items():
            changes = " | ".join(
                str(len(st[k]))
                for k in ("improvements", "regressions", "unpaired", "blocking_baseline_rows")
            )
            for role, design in (("baseline", "baseline"), ("candidate", cand)):
                n = st["counts"][role]
                lines.append(
                    f"| {name} | {design} | {n['pass']} | {n['fail']} | {n['invalid']} | {changes} |"
                )
        lines.append("")
        last = list(stages)[-1]
        lines += [f"### {cand} rows controlling the {last} gate", ""]
        lines += [f"- {w}" for w in stages[last]["controlling"]] or ["- none"]
        lines.append("")
        for kind in ("improvements", "regressions", "unpaired"):
            lines.append(f"### {cand} {kind} ({len(pair[kind])})")
            lines.append("")
            lines += [f"- {where}" for where in pair[kind]] or ["- none"]
            lines.append("")
    verdict["missing_requests"] = missing
    ungraded = [
        c for c, v in verdict["candidates"].items() if v["disposition"] == "INCOMPLETE"
    ]
    verdict["measurement_complete"] = not missing and not ungraded
    if missing:
        lines += ["## INCOMPLETE: refused or unanswered requests", ""]
        lines += [f"- {k}" for k in missing] + [""]
    if ungraded:
        lines += ["## INCOMPLETE candidates", "", *[f"- {c}" for c in ungraded], ""]
    lines += ["## NOT run", "", *[f"- {s}" for s in verdict["not_run"]], ""]
    (out / "tables.md").write_text("\n".join(lines))
    (out / "verdict.json").write_text(json.dumps(verdict, indent=2) + "\n")
    return verdict


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("--outdir", type=Path, required=True)
    r.add_argument("--workers", type=int, choices=range(1, fc.MAX_WORKERS + 1), default=2)
    p = sub.add_parser("report")
    p.add_argument("record", type=Path)
    args = ap.parse_args()
    if args.command == "run":
        return run(args)
    verdict = render(args.record.resolve())
    for d, v in verdict["candidates"].items():
        print(d, v["disposition"], verdict["counts"][d])
    return int(not verdict["measurement_complete"])


if __name__ == "__main__":
    sys.exit(main())
