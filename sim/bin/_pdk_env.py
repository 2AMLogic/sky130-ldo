"""PDK resolution, toolchain checks, provenance and xschem netlisting for the
sky130-ldo sim harness (issue #827).

Extracted verbatim from `corner-run.py`, where the PDK resolution, tool
versions / `--check-env`, `.spiceinit` provenance, git provenance and
netlisting sections were library code inside a CLI script. Because that
filename has a hyphen it cannot be `import`ed, so `sim/bin/mc-run.py`,
`sim/bin/psrr-cap-sweep-run.py`, `sim/thermal/run_hysteresis.py`,
`sim/thermal-regen-cmp/run_demo.py` and `layout/cap-study/run-cap-study.py`
reached these helpers through `_record_common.load_corner_run_module()`'s
importlib-by-path shim -- executing the whole corner runner and, transitively,
the batch backend with its nine adapters, for the sake of a PDK lookup or a
netlist. This module has an importable filename, so they reach it with a plain
`import`.

`corner-run.py` re-exports every public name below, so `corner_run.<name>`
keeps resolving for the `load_corner_run_module()` consumers unchanged.
Depends only on the standard library, `_corner_model`, `_record_common` and
`xschem_exprs`: nothing here runs ngspice or knows about a backend.

Standard library only, matching every `sim/bin/*.py` script's own convention.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from pathlib import Path

from xschem_exprs import eval_xschem_exprs
from _corner_model import (
    HarnessError,
    PDK_PIN_FILE,
    Pdk,
    REPO_ROOT,
    SPICEINIT_FILE,
    XSCHEMRC_FILE,
    compare_tool_versions,
)
from _record_common import git, spiceinit_sha256


# --------------------------------------------------------------------------
# PDK resolution
# --------------------------------------------------------------------------


def load_pin() -> dict:
    if not PDK_PIN_FILE.exists():
        raise HarnessError(f"missing PDK pin file: {PDK_PIN_FILE}")
    return json.loads(PDK_PIN_FILE.read_text())


def ciel_path(pin: dict) -> Path | None:
    """Ask Ciel where the pinned build would live, even if it hasn't been fetched."""
    exe = shutil.which("ciel")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "path", "--pdk-family", pin["family"], pin["open_pdks_commit"]],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        ).stdout.strip()
    except (subprocess.SubprocessError, OSError, KeyError):
        return None
    return Path(out) if out else None


def resolve_pdk(pin: dict) -> Pdk:
    variant = os.environ.get("PDK", "").strip() or pin["variant"]
    root_env = os.environ.get("PDK_ROOT", "").strip()
    if root_env:
        root = Path(root_env).expanduser()
    else:
        root = ciel_path(pin)
        if root is None or not (root / variant).is_dir():
            root = Path(pin["default_pdk_root"]).expanduser()
    pdk_dir = root / variant
    if not pdk_dir.is_dir():
        raise HarnessError(
            f"no PDK at {pdk_dir}\n"
            f"  install the pinned version with: {pin['install_command']}\n"
            f"  (or set PDK_ROOT / PDK to an existing install)"
        )
    lib_file = pdk_dir / pin["ngspice_lib"]
    if not lib_file.is_file():
        raise HarnessError(f"no ngspice model library at {lib_file}")
    return Pdk(
        pin=pin,
        root=root,
        variant=variant,
        dir=pdk_dir,
        installed_commit=installed_commit(pdk_dir),
        lib_file=lib_file,
    )


def installed_commit(pdk_dir: Path) -> str:
    """Recover the open_pdks build hash (ciel- or volare-layout store) by
    resolving the PDK symlink."""
    parts = pdk_dir.resolve().parts
    if "versions" in parts:
        idx = parts.index("versions")
        if idx + 1 < len(parts):
            return parts[idx + 1]
    return "unknown"


def print_env(pdk: Pdk) -> None:
    print(f"export PDK_ROOT={pdk.root}")
    print(f"export PDK={pdk.variant}")
    print(f"export SKY130_MODEL_LIB={pdk.lib_file}")
    print(f"export XSCHEM_RCFILE={XSCHEMRC_FILE}")


# --------------------------------------------------------------------------
# tool versions / --check-env
# --------------------------------------------------------------------------


def first_line(cmd: list[str]) -> str:
    exe = shutil.which(cmd[0])
    if not exe:
        return "not found"
    try:
        proc = subprocess.run(
            [exe, *cmd[1:]], capture_output=True, text=True, timeout=60
        )
    except (subprocess.SubprocessError, OSError) as exc:  # pragma: no cover
        return f"error: {exc}"
    for line in (proc.stdout + "\n" + proc.stderr).splitlines():
        line = line.strip().lstrip("*").strip()
        if line:
            return line
    return "unknown"


def declared_tool_versions(pin: dict) -> dict:
    """The `tools` block of sim/pdk.json (empty if the pin does not declare one)."""
    return dict(pin.get("tools") or {})


def tool_versions() -> dict:
    versions = {
        "ngspice": first_line(["ngspice", "-v"]),
        "xschem": first_line(["xschem", "--version"]),
        "platform": f"{platform.system()} {platform.release()} {platform.machine()}",
        "python": platform.python_version(),
    }
    # issue #291: say whether this run is on the declared baseline, so a reader
    # can tell "recorded on baseline" from "recorded on drifted tools".
    try:
        declared = declared_tool_versions(load_pin())
    except (HarnessError, ValueError):
        declared = {}
    if declared:
        versions["declared"] = declared
        versions["on_baseline"] = not compare_tool_versions(declared, versions)
    return versions


# --------------------------------------------------------------------------
# ngspice init settings (the deck is only half the input -- issue #190)
# --------------------------------------------------------------------------


def spiceinit_provenance() -> dict:
    """Identify the `.spiceinit` this run puts in front of ngspice.

    ngspice reads `.spiceinit` from its working directory at startup, so the
    deck is not the whole input: `sim/spiceinit` sets `option klu` (the KLU
    direct linear solver) among other settings, and a corner's solver
    diagnostics do not necessarily reproduce without it (issue #190). The
    hash lets a reader tell whether the settings a record was produced under
    are still the ones in the tree.
    """
    return {
        "spiceinit_file": str(SPICEINIT_FILE.relative_to(REPO_ROOT)),
        "spiceinit_sha256": spiceinit_sha256(SPICEINIT_FILE.read_text()),
    }


def spiceinit_log_section(run_dir: Path) -> list[str]:
    """The corner log's `.spiceinit` block: the second input, verbatim.

    Embeds the file that was actually in the run directory (not the one in
    the tree), so the log stays self-contained and honest even if
    `sim/spiceinit` changes later or never got copied.
    """
    header = "# ==== .spiceinit (2nd input: ngspice reads it from the run directory) ===="
    path = run_dir / ".spiceinit"
    if not path.is_file():
        return [
            header,
            "# NOT PRESENT in the run directory for this run — ngspice fell back to",
            "# whatever it found elsewhere (e.g. ~/.spiceinit) or to its built-in",
            "# defaults, so this corner's solver settings are NOT pinned by this log.",
        ]
    text = path.read_text()
    return [
        header,
        f"# sha256: {spiceinit_sha256(text)}",
        *[f"| {ln}" for ln in text.splitlines()],
    ]


TOOL_VERSION_FLAGS = {
    "ngspice": "-v",
    "xschem": "--version",
    "ciel": "--version",
}


def check_env(require_pdk: bool = False) -> int:
    """Print a short toolchain/PDK liveness report. 0 if everything is usable.

    A tool version that differs from sim/pdk.json's `tools` block is a named
    WARN (exit unchanged) -- or a FAIL when `require_pdk` is set (issue #291).
    """
    status = 0
    versions: dict = {}
    for tool, flag in TOOL_VERSION_FLAGS.items():
        exe = shutil.which(tool)
        if exe:
            versions[tool] = first_line([tool, flag])
            print(f"{tool:<8}: OK   {versions[tool]}")
        else:
            print(f"{tool:<8}: MISSING (not on PATH)")
            status = 1
    try:
        pin = load_pin()
    except HarnessError as exc:
        print(f"PDK     : MISSING\n{exc}")
        return 1
    declared = declared_tool_versions(pin)
    for tool, want, got in compare_tool_versions(
        {t: v for t, v in declared.items() if t in versions}, versions
    ):
        level = "FAIL" if require_pdk else "WARN"
        print(f"{tool:<8}: {level} {tool} drifted from declared {want} to {got} "
              "(sim/pdk.json tools)")
        if require_pdk:
            status = 1
    try:
        pdk = resolve_pdk(pin)
    except HarnessError as exc:
        print(f"PDK     : MISSING\n{exc}")
        return 1
    match_note = "matches sim/pdk.json pin" if pdk.matches_pin else "MISMATCH vs sim/pdk.json pin"
    print(f"PDK     : OK   {pdk.dir} (open_pdks {pdk.installed_commit}, {match_note})")
    print(f"  models: {pdk.lib_file}")
    if not pdk.matches_pin:
        status = 1
    return status


# --------------------------------------------------------------------------
# git provenance
# --------------------------------------------------------------------------


def git_state() -> dict:
    sha = git(REPO_ROOT, "rev-parse", "--short", "HEAD") or "nogit"
    dirty = bool(git(REPO_ROOT, "status", "--porcelain"))
    return {
        "sha": sha,
        "branch": git(REPO_ROOT, "rev-parse", "--abbrev-ref", "HEAD") or "unknown",
        "dirty": dirty,
    }


def default_author() -> str:
    for var in ("SIM_AUTHOR", "LOOM_AGENT"):
        val = os.environ.get(var, "").strip()
        if val:
            return val
    return git(REPO_ROOT, "config", "user.email") or "unknown"


# --------------------------------------------------------------------------
# netlisting
# --------------------------------------------------------------------------


def netlist_with_xschem(schematic: Path, out_dir: Path, pdk: Pdk) -> Path:
    if not shutil.which("xschem"):
        raise HarnessError("xschem not found on PATH; cannot netlist the testbench")
    out_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["PDK_ROOT"] = str(pdk.root)
    env["PDK"] = pdk.variant
    cmd = [
        "xschem",
        "-n",  # netlist
        "-q",  # quit when done
        "-x",  # no X11 / no GUI
        "-s",  # spice netlist format
        "-o",
        str(out_dir),
        "--rcfile",
        str(XSCHEMRC_FILE),
        str(schematic),
    ]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, env=env, timeout=300, stdin=subprocess.DEVNULL
    )
    produced = out_dir / (schematic.stem + ".spice")
    if proc.returncode != 0 or not produced.is_file():
        raise HarnessError(
            "xschem netlisting failed\n"
            f"  cmd: {' '.join(cmd)}\n"
            f"  rc: {proc.returncode}\n"
            f"  stdout: {proc.stdout.strip()}\n"
            f"  stderr: {proc.stderr.strip()}"
        )
    return produced


def netlist_body(netlist: Path, eval_exprs: bool = True) -> list[str]:
    """Strip the trailing .end so the deck can wrap the netlist.

    Also rewrites the absolute path xschem stamps into its `** sch_path:`
    comment to a repo-relative one, so netlist snapshots are byte-comparable
    across machines and checkouts, and (unless eval_exprs=False) evaluates
    un-evaluated `expr('...')` parameters from older xschem releases.
    """
    text = netlist.read_text().replace(str(REPO_ROOT) + os.sep, "")
    if eval_exprs:
        text, _ = eval_xschem_exprs(text)
    return [ln for ln in text.splitlines() if ln.strip().lower() != ".end"]
