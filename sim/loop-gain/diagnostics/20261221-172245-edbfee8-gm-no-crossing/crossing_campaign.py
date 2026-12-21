#!/usr/bin/env python3
"""Issue #1011 -- batch-only campaign: complex loop response of the baseline
4.7 uF / 500 mOhm light-load legs that have no gain margin to read.

Every leg is one `klt sim --backend batch` request (no local fallback; a refused
submit is recorded and left as a gap). The decks are the paired screen's baseline
decks (`sim/bin/rcz-shelf-691.py`), unchanged, with `options.complex_vectors`
added so the fleet returns the complex `v(xldo.fb)` and `v(xldo.lg_den)` of the AC
sweep as `complex_vectors.json` -- data, not a git-ignored rawfile.

The run directory is this script's own directory. It is append-only: a leg whose
`responses/<key>/` already exists is never submitted again, and the script refuses
to run once the record is tracked by git.

    python3 crossing_campaign.py --only tt__baseline__4.7u_10m_10uA__prod   # canary
    python3 crossing_campaign.py                                            # the rest
    python3 -I crossing_report.py                                           # tables
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import importlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
BIN = REPO / "sim" / "bin"
sys.path.insert(0, str(BIN))
import _fleet_campaign as fc  # noqa: E402

screen = importlib.import_module("rcz-shelf-691")

ISSUE = 1011
DESIGN, STAGE, CAP = "baseline", "tt", "4.7u"
CORNER = [("tt", 27.0)]
BAND = ("10uA", "30uA", "100uA", "300uA", "1mA")
# The five legs the 2026-12-21 screen recorded as `no_downward_phase_crossing`.
SUBJECT = [(CAP, "500m", load) for load in BAND]
# Controls with a finite GM in that record: the same loads at 10 mOhm (ESR is the
# only difference from the subject legs), and the same ESR either side of the band.
CONTROL_ESR = [(CAP, "10m", load) for load in BAND]
CONTROL_LOAD = [(CAP, "500m", "0mA"), (CAP, "500m", "50mA")]
# `prod` is the paired screen's sweep. `ext` adds three decades so a crossing past
# the 1e9 Hz limit cannot hide (the #360 method).
SWEEPS = {"prod": "dec 30 1e-2 1e9", "ext": "dec 30 1e-2 1e12"}
VECTORS = ["v(xldo.fb)", "v(xldo.lg_den)"]
PRIOR = "20261221-150121-05f0458-rcz-shelf"
PRIOR_DUT = "05f045819c7834650d89ff04c2995509a04b009e"
DUT_PATHS = [
    "design",
    "sim/loop-gain/testbench",
    "sim/loop-gain/experiment.json",
    "sim/pdk.json",
    "sim/xschemrc",
]
EXTRACTOR = HERE.parent / "20261011-170000-3a48429-missing-crossing" / "crossing_extract.py"
MIN_CAPACITY_WAIT_S = 600


def legs():
    """(key, role, cap, esr, load, sweep) for every AC leg, in submission order."""
    out = []
    for role, group, sweeps in (
        ("control_esr", CONTROL_ESR, ("prod",)),
        ("subject", SUBJECT, ("prod", "ext")),
        ("control_load", CONTROL_LOAD, ("prod",)),
    ):
        for sweep in sweeps:
            for cap, esr, load in group:
                key = f"{screen.key_for(STAGE, DESIGN, cap, esr, load)}__{sweep}"
                out.append((key, role, cap, esr, load, sweep))
    return out


def ac_deck(body, cap, esr, load):
    """The paired screen's baseline AC deck body for one (cap, esr, load)."""
    probed = fc.insert_loop_gain_probe(screen.variant(body, DESIGN))
    b = fc.sub_line(probed, "COUT", f"COUT VOUT VESR {cap} m=1")
    b = fc.sub_line(b, "HESR", f"HESR VESRS 0 VESRSENSE {screen.ESRS[esr]:g}")
    return fc.sub_line(b, "RLOAD", f"RLOAD VOUT 0 {screen.LOADS[load]} m=1")


def ac_shape(sweep, wait_s):
    return {
        "analysis": {"kind": "ac", "args": SWEEPS[sweep]},
        "measurements": fc.LOOP_TRANSFER_MEAS,
        "options": {"timeout_s": 300, "keep_artifacts": True, "complex_vectors": VECTORS},
        "batch": {"capacity_wait_s": wait_s},
    }


def op_shape(wait_s):
    """The screen's companion operating point: VOUT at every load the AC legs use."""
    steps = [
        {
            "name": "op_" + load,
            "reset": True,
            "analysis": {"kind": "op", "args": ""},
            "alter": {"RLOAD": screen.ohms(screen.LOADS[load])},
            "measurements": [{"name": "vout", "expr": "v(vout)", "unit": "V"}],
        }
        for load in screen.LOADS
    ]
    return {"analysis_steps": steps, "batch": {"capacity_wait_s": wait_s}}


def write_request(out, pdk, key, body, shape):
    net = out / "requests" / f"{key}.spice"
    net.write_text(fc.deck(body, screen.adaptive.VSUP))
    req = fc.base_request(net.resolve(), pdk, CORNER, shape=shape)
    path = net.with_suffix(".json")
    path.write_text(json.dumps(req, indent=2) + "\n")
    return path


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def git(*args):
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True)


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_requests(out, pdk, root, wait_s):
    """Netlist once, write every request, and return the deck-identity table."""
    (out / "requests").mkdir()
    body = fc.netlist("tb_loop_gain", out / "requests", root)
    decks = {}
    for key, _role, cap, esr, load, sweep in legs():
        write_request(out, pdk, key, ac_deck(body, cap, esr, load), ac_shape(sweep, wait_s))
        prior = (
            HERE.parent / PRIOR / "requests"
            / f"{screen.key_for(STAGE, DESIGN, cap, esr, load)}.spice"
        )
        mine = sha256(out / "requests" / f"{key}.spice")
        decks[key] = {
            "netlist_sha256": mine,
            "prior_netlist_sha256": sha256(prior) if prior.exists() else None,
            "identical_to_prior_deck": prior.exists() and sha256(prior) == mine,
        }
    op = fc.sub_line(
        fc.insert_loop_gain_probe(screen.variant(body, DESIGN)), "RLOAD", "RLOAD VOUT 0 1800 m=1"
    )
    write_request(out, pdk, screen.op_key(STAGE, DESIGN), op, op_shape(wait_s))
    return decks


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--workers", type=int, choices=range(1, fc.MAX_WORKERS + 1), default=2)
    ap.add_argument("--capacity-wait", type=int, default=1800, metavar="SECONDS")
    ap.add_argument("--only", nargs="+", metavar="KEY", help="submit only these request keys")
    args = ap.parse_args()
    if args.capacity_wait < MIN_CAPACITY_WAIT_S:
        sys.exit(f"host rule: capacity wait must be at least {MIN_CAPACITY_WAIT_S} s")
    out = HERE
    if git("ls-files", "--error-unmatch", str(out / "campaign.json")).returncode == 0:
        sys.exit("this record is committed (append-only); copy the driver to a new run directory")
    pdk, root, env = fc.preamble(args.workers, out, allow_existing=True)
    keys = [leg[0] for leg in legs()] + [screen.op_key(STAGE, DESIGN)]
    meta_path = out / "campaign.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text())
    else:
        head = git("rev-parse", "HEAD").stdout.strip()
        if git("diff", "--quiet", head, "--", *DUT_PATHS).returncode:
            sys.exit("uncommitted change under the DUT paths; refusing to measure")
        same = git("diff", "--quiet", PRIOR_DUT, head, "--", *DUT_PATHS).returncode == 0
        meta = {
            "issue": ISSUE,
            "dut_sha": head,
            "dut_paths": DUT_PATHS,
            "dut_tree_sha": {p: git("rev-parse", f"{head}:{p}").stdout.strip() for p in DUT_PATHS},
            "dut_paths_identical_to": {"sha": PRIOR_DUT, "record": PRIOR, "identical": same},
            "klt": subprocess.check_output(["klt", "--version"], text=True).strip(),
            "thresholds": {"pm_min_deg": fc.PM_MIN, "gm_min_db": fc.GM_MIN},
            "condition": {"process": "tt", "temperature_c": 27.0, "supply_v": screen.adaptive.VSUP},
            "sweeps": SWEEPS,
            "complex_vectors": VECTORS,
            "capacity_wait_s": args.capacity_wait,
            "extractor_sha256": {str(EXTRACTOR.relative_to(REPO)): sha256(EXTRACTOR)},
            "legs": [
                dict(zip(("key", "role", "cap", "esr", "load", "sweep"), leg, strict=True))
                for leg in legs()
            ],
            "op_key": screen.op_key(STAGE, DESIGN),
            "decks": build_requests(out, pdk, root, args.capacity_wait),
            "invocations": [],
            "errors": {},
        }
    wanted = args.only or keys
    unknown = sorted(set(wanted) - set(keys))
    if unknown:
        sys.exit(f"unknown request key(s): {unknown}")
    todo = [k for k in keys if k in wanted and not (out / "responses" / k).exists()]
    invocation = {
        "started_utc": now(),
        "submitted": todo,
        "argv": sys.argv[1:],
        "driver_sha256": sha256(__file__),
    }
    meta["invocations"].append(invocation)

    def checkpoint():
        meta_path.write_text(json.dumps(meta, indent=2) + "\n")

    checkpoint()
    errors = []
    jobs = [(k, {}, out / "requests" / f"{k}.json") for k in todo]
    for _ in fc.submit_all(jobs, out, env, args.workers, errors):
        pass
    meta["errors"].update({e["key"]: e["error"] for e in errors})
    invocation["finished_utc"] = now()
    checkpoint()
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
