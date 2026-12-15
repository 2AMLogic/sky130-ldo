"""The pre-adoption circuit and patches used by the bias qualification drivers."""

import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

# The base of the k2h adoption PR contains all three archived candidate patches.
BASELINE = "6ea8be6c3999a30a0cffddb2ff7053437dc6ae21"
DR013_PATCH = "sim/bias-retopo/20261029-fullloop-467/candidate-R_BIAS.patch"
K2H_PATCH = "sim/bias-retopo/20261207-highvin-iq-968/candidate-k2h.patch"
HISTORICAL_PATCHES = (
    DR013_PATCH,
    "sim/bias-retopo/20261104-ratio-a-492/candidate-ratio-a.patch",
    K2H_PATCH,
)


def git(repo: Path, *args: str) -> None:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if result.returncode:
        sys.exit(f"git {' '.join(args)} failed: {result.stderr.strip()}")


@contextmanager
def historical_worktree(repo: Path) -> Iterator[Path]:
    # A full checkout can outgrow a memory-backed system temporary directory.
    scratch = repo / "sim" / "build"
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bias-retopo-", dir=scratch) as tmp:
        checkout = Path(tmp) / "repo"
        git(repo, "worktree", "add", "--detach", str(checkout), BASELINE)
        try:
            yield checkout
        finally:
            # The temporary worktree can contain runner output or an applied patch.
            git(repo, "worktree", "remove", "--force", str(checkout))
