"""Attribute the four #1050 failures to the #1034 seed or to the DUT.

From the repository root, run
`python3 sim/enable-shutdown/diagnostics/issue-1050/controls.py`.

Every stored object of record 20261226-102236-2fae481c7 this script reads is
fetched from the artifact store and verified against the record's manifest
SHA-256 digests first. Each corner then runs four times on the record's own
request netlist (the current DUT, pinned PDK): with the record's five-clamp
card (which must reproduce the stored engine log byte for byte), with no
card, with the current `NODESET_CARD`, and with the current card plus the
wrong seed `v(VOUT)=1.8`. The per-step solver notes come from the
`klt_step_begin` index (0-3), and the eight measurements of the current card
are compared with the record's stored values (1 pA / 1 uV for the
operating-point rows; ngspice's own abstol/reltol and vntol/reltol for the
transient rows).
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BENCH = Path(__file__).resolve().parents[2]
RECORD = "20261226-102236-2fae481c7"
FAILING = ("tt_27c_2.97v", "ss_27c_3.30v", "ff_125c_2.97v", "fs_-40c_2.97v")
CONTROLS = ("tt_27c_3.30v", "ss_-40c_2.97v", "ff_125c_3.63v")
STEPS = ("tran1", "op1", "op2", "op3")
# The #1034 card as the stored netlists carry it.
RECORD_CARD = (
    ".nodeset v(xldo.EA_OUT)={vsup} v(xldo.BIASP)={vsup} v(xldo.CL_CMP)={vsup} "
    "v(xldo.TS_CMP)={vsup} v(xldo.PB)={vsup}"
)
WRONG_SEED = " v(VOUT)=1.8"
# Release tolerances against the record's stored values. An operating-point
# measurement must agree to 1 pA / 1 uV (the issue #1034 convention). The
# transient starts from the initial operating point, so two solves that reach
# it by different paths may differ within ngspice's own convergence tolerance,
# abstol + reltol*|i| and vntol + reltol*|v| (1 pA, 1 uV, 1e-3 by default).
ABSTOL, VNTOL, RELTOL = 1e-6, 1e-6, 1e-3  # uA, V, none
sys.path.insert(0, str(BENCH.parent / "bin"))

from _corner_local import load_experiment, parse_measurements  # noqa: E402
from _corner_model import (  # noqa: E402
    REPO_ROOT,
    SPICEINIT_FILE,
    detect_solver_diagnostic,
    grade_check,
)
from _pdk_env import load_pin, resolve_pdk  # noqa: E402
from _probe_common import sha  # noqa: E402
from batch_enable_shutdown import NODESET_CARD  # noqa: E402

MANIFEST = f"manifests/artifacts/enable-shutdown-{RECORD}.manifest.json"
NOTE_RE = re.compile(r"^(Note: Starting|Warning:|Error:)")


def stored(name: str, dest: Path, digests: dict[str, str]) -> bytes:
    """Fetch one stored object of the record and verify its digest."""
    subprocess.run(
        ["klt", "artifact", "get", f"{MANIFEST}#sim/enable-shutdown/{name}", "-o", str(dest)],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    data = dest.read_bytes()
    if sha(data) != digests[f"sim/enable-shutdown/{name}"]:
        sys.exit(f"{name} differs from the manifest, cannot confirm attribution")
    return data


def simulate(work: Path, netlist: str, log_name: str) -> str:
    (work / "netlist.cir").write_text(netlist)
    # Match klt's interleaving: stdout and stderr share one stream, so a
    # solver diagnostic stays next to its step marker.
    subprocess.run(
        ["ngspice", "-b", "-o", log_name, "corner.cir"],
        cwd=work,
        check=True,
        timeout=300,
        stdout=subprocess.DEVNULL,
    )
    return (work / log_name).read_text()


def step_notes(text: str) -> list[str]:
    """One summary per step: `clean`, or the homotopy notes it raised."""
    notes = []
    for index in range(len(STEPS)):
        block = text.split(f"klt_step_begin {index} ")[1].split("klt_step_end")[0]
        found = [
            line.strip()
            for line in block.splitlines()
            if NOTE_RE.match(line.strip()) or "stepping" in line
        ]
        notes.append("clean" if not found else " | ".join(found))
    return notes


def shorten(note: str) -> str:
    return (
        note.replace("Note: Starting ", "")
        .replace(" gmin stepping", "")
        .replace("Dynamic", "dyn")
        .replace("True", "true")
    )


def compare(exp, name: str, values: dict[str, float], reference: dict[str, float]) -> str:
    """Grade `values` against the manifest bounds and their distance from
    `reference`; exits naming the first row that fails or moves."""
    for m in exp.measurements:
        check = grade_check(m, values.get(m.name))
        if not check["pass"]:
            sys.exit(f"{name}: {m.name} {check['reason']}")
        delta = abs(values[m.name] - reference[m.name])
        absolute = ABSTOL if m.unit == "uA" else VNTOL
        relative = RELTOL if m.expr.startswith("tran1.") else 0.0
        if delta > absolute + relative * abs(reference[m.name]):
            sys.exit(
                f"{name}: {m.name} moved by {delta:g} {m.unit} "
                f"({values[m.name]!r} against {reference[m.name]!r})"
            )
    amps = max(
        (abs(values[m.name] - reference[m.name]) for m in exp.measurements if m.unit == "uA"),
        default=0.0,
    )
    volts = max(
        (abs(values[m.name] - reference[m.name]) for m in exp.measurements if m.unit == "V"),
        default=0.0,
    )
    moved = [
        f"{m.name} {values[m.name] - reference[m.name]:+g} {m.unit}"
        for m in exp.measurements
        if abs(values[m.name] - reference[m.name])
        > (ABSTOL if m.unit == "uA" else VNTOL)
    ]
    text = (
        f"eight bounds pass; max |delta| {amps * 1e6:.4f} pA, {volts * 1e6:.4f} uV"
    )
    if moved:
        text += f" (transient drift: {', '.join(moved)})"
    return text


def main():
    exp = load_experiment(BENCH)
    pdk = resolve_pdk(load_pin())
    if not pdk.matches_pin:
        sys.exit("Use the PDK pinned in sim/pdk.json")
    digests = {
        e["name"]: e["sha256"]
        for e in json.loads((REPO_ROOT / MANIFEST).read_text())["entries"]
    }
    template = (BENCH / "diagnostics/issue-755/remote/corner.cir").read_text()
    template = re.sub(r"^\.include .*", ".include netlist.cir", template, flags=re.M)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copyfile(SPICEINIT_FILE, work / ".spiceinit")
        netlists = {}
        for supply in ("2.97", "3.30", "3.63"):
            netlists[supply] = stored(
                f"klt-request-netlists/{RECORD}.v{supply}.spice",
                work / f"net.v{supply}.spice",
                digests,
            ).decode()
            if netlists[supply].count(RECORD_CARD) != 1:
                sys.exit("the stored netlist does not carry the #1034 card")
        for name in (*FAILING, *CONTROLS):
            process, temp, supply = re.match(r"(\w\w)_(-?\d+)c_([\d.]+)v", name).groups()
            record_log = stored(
                f"corners/{RECORD}/{name}.log", work / f"{name}.record.log", digests
            ).decode()
            record_values = parse_measurements(record_log)
            deck = re.sub(
                r"^\.lib .*", f'.lib "{pdk.lib_file}" {process}', template, flags=re.M
            )
            (work / "corner.cir").write_text(
                deck.replace(".temp 27.0", f".temp {float(temp)}")
            )
            variants = {
                "record card": netlists[supply],
                "no card": netlists[supply].replace(RECORD_CARD + "\n", ""),
                "current card": netlists[supply].replace(RECORD_CARD, NODESET_CARD),
                "current + wrong seed": netlists[supply].replace(
                    RECORD_CARD, NODESET_CARD + WRONG_SEED
                ),
            }
            print(f"== {name}")
            values = {}
            for variant, netlist in variants.items():
                text = simulate(work, netlist, f"{name}.{variant.replace(' ', '_')}.log")
                if variant == "record card" and text != record_log:
                    sys.exit(f"{name}: the record card does not reproduce the stored log")
                print(f"   {variant:20s} gate: {detect_solver_diagnostic(text) or '-'}")
                for step, note in zip(STEPS, step_notes(text)):
                    print(f"      {step}: {shorten(note)}")
                values[variant] = parse_measurements(text)
            current = values["current card"]
            for variant, reference in (
                ("current card", record_values),
                ("no card", current),
                ("current + wrong seed", current),
            ):
                print(f"   {variant:20s} {compare(exp, name, values[variant], reference)}")
    print(
        "Seven corners: the current card releases to the record's measurements, "
        "and no card and the wrong seed release to the current card's."
    )


if __name__ == "__main__":
    main()
