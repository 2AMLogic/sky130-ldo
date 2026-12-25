"""Reproduce the nine failing #755 logs locally and check their manifest hashes."""

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BENCH = Path(__file__).resolve().parents[2]
PAIR = BENCH / "diagnostics/issue-755"
RECORD = "20261124-042548-d0bee518"
sys.path.insert(0, str(BENCH.parent / "bin"))

from _corner_local import load_experiment, parse_measurements
from _corner_model import (
    REPO_ROOT,
    SPICEINIT_FILE,
    detect_solver_diagnostic,
    grade_check,
)
from _pdk_env import load_pin, resolve_pdk
from _probe_common import sha
from batch_enable_shutdown import NODESET_CARD, OP_STEP_NAMES, TRAN_STEP_NAME


def simulate(work, netlist, log_name):
    (work / "netlist.cir").write_text(netlist)
    # Match klt's interleaving. Concatenating stdout and stderr would detach
    # solver diagnostics from their step markers and change the digest.
    subprocess.run(
        ["ngspice", "-b", "-o", log_name, "corner.cir"],
        cwd=work,
        check=True,
        timeout=300,
        stdout=subprocess.DEVNULL,
    )
    return (work / log_name).read_bytes()


def main():
    exp = load_experiment(BENCH)
    pdk = resolve_pdk(load_pin())
    if not pdk.matches_pin:
        sys.exit("Use the PDK pinned in sim/pdk.json")
    manifest = REPO_ROOT / f"manifests/artifacts/enable-shutdown-{RECORD}.manifest.json"
    hashes = {
        e["name"]: e["sha256"] for e in json.loads(manifest.read_text())["entries"]
    }

    def verify(name, data):
        if sha(data) != hashes[f"sim/enable-shutdown/{name}"]:
            sys.exit(f"{name} differs from the manifest, cannot confirm attribution")

    # The archived pair supplies both the pre-DR-013 circuit and klt's control block.
    local = (PAIR / "local/deck.spice").read_text()
    body = local[local.index("** sch_path:") : local.index(".control\n")]
    remote = (PAIR / "remote/corner.cir").read_text()
    remote = re.sub(r"^\.include .*", ".include netlist.cir", remote, flags=re.M)
    record = (BENCH / f"records/{RECORD}.md").read_text()
    points = re.findall(r"^  - (\w\w)_(-?\d+)c_([\d.]+)v: FAIL", record, re.M)
    if len(points) != 9:
        sys.exit("Expected nine failed corners in the original record")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copyfile(SPICEINIT_FILE, work / ".spiceinit")
        for process, temp, supply in points:
            name = f"{process}_{temp}c_{supply}v"
            net = f".param vsup={float(supply)}\n.option wnflag=1\n.save all\n{body}"
            verify(f"klt-request-netlists/{RECORD}.v{supply}.spice", net.encode())
            deck = re.sub(
                r"^\.lib .*", f'.lib "{pdk.lib_file}" {process}', remote, flags=re.M
            )
            (work / "corner.cir").write_text(
                deck.replace(".temp 27.0", f".temp {float(temp)}")
            )
            original = simulate(work, net, f"{name}.log")
            verify(f"corners/{RECORD}/{name}.log", original)
            text = original.decode()
            for index, step in enumerate((TRAN_STEP_NAME, *OP_STEP_NAMES)):
                block = text.split(f"klt_step_begin {index} ")[1]
                diagnostic = detect_solver_diagnostic(block.split("klt_step_end")[0])
                if diagnostic:
                    print(name, step, diagnostic)

            seeded = simulate(
                work, net + NODESET_CARD + "\n", f"{name}.seeded.log"
            ).decode()
            if diagnostic := detect_solver_diagnostic(seeded):
                sys.exit(f"{name} seeded: {diagnostic}")
            values = parse_measurements(seeded)
            for m in exp.measurements:
                check = grade_check(m, values.get(m.name))
                if not check["pass"]:
                    sys.exit(f"{name} seeded: {m.name} {check['reason']}")
    print("Nine logs matched. All nine seeded replays passed.")


if __name__ == "__main__":
    main()
