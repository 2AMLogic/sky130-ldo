#!/usr/bin/env bash
#
# signoff/characterization-fleet-job.sh -- what a `repo-script` shard runs on
# the Spot batch fleet for signoff/characterization-fleet-check.sh (issue
# #986): the live, store-backed characterization check.
#
# The submitter cannot hand `measurements/build_characterization_report.py
# --check` to the fleet directly: every shard must declare an output, and
# --check writes nothing -- it compares the committed report with a fresh run
# and exits. So this script is the shard's script. It runs the check on the
# image's own toolchain, captures everything the generator prints -- on a
# mismatch, the report diff -- into the shard's declared output, repeats it on
# stdout for the job's harness.log, and exits with the generator's exit code.
#
#   script   ./signoff/characterization-fleet-job.sh, no arguments, from the
#            source root (repo-script-job-run.sh's contract)
#   output   signoff/characterization-fleet-check.log
#   exit     the generator's own: 0 the committed report matches a fresh run;
#            1 it is stale, or a store fetch failed (loud, never a fallback)
#
# It is the running wrapper's copy of this file that travels in the source
# tarball, so a commit that predates both scripts can still be checked.
#
# Nothing is installed and nothing is retried here. The toolchain is the
# image's and the store is the fleet's; whichever a job lacks is the job's
# result, and the log says which.

set -uo pipefail

GENERATOR_DIR=measurements
GENERATOR="$GENERATOR_DIR/build_characterization_report.py"
LOG=signoff/characterization-fleet-check.log

tool_version() {  # <name> <tool> [args...]: the tool's first output line, or "not found"
    local name="$1" tool="$2" out
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "$name: not found"
        return
    fi
    out="$(timeout 30 "$tool" "${@:3}" 2>&1)"
    echo "$name: ${out%%$'\n'*}"
}

mkdir -p "$(dirname "$LOG")"

{
    echo "# characterization fleet check"
    echo "RS_COMMIT=${RS_COMMIT:-unset}"
    echo "RS_SYNTHETIC_HEAD=${RS_SYNTHETIC_HEAD:-unset}"
    echo "git HEAD: $(git rev-parse HEAD 2>&1)"

    # What the generator's own lookup answers in this tree
    # (measurements/_layout_evidence.py, SCHEMATIC_FILE): the layout section's
    # Freshness column compares it with the commit each record cites. Read
    # through the generator so this line cannot drift from it; a tree whose
    # generator cannot be imported says so and the run goes on.
    schematic_sha="$(python3 -c "
import sys
sys.path.insert(0, '$GENERATOR_DIR')
import build_characterization_report as report
print(report.current_schematic_sha())
" 2>/dev/null)" || schematic_sha=""
    if [ -n "$schematic_sha" ]; then
        echo "schematic last-touching commit: $schematic_sha"
    else
        echo "schematic last-touching commit: unavailable (generator module not importable)"
    fi

    tool_version xschem xschem --version
    tool_version klt klt --version
    echo "PDK_ROOT: ${PDK_ROOT:-unset}"
    if [ -n "${KLT_ARTIFACT_BROKER:-}" ]; then
        echo "KLT_ARTIFACT_BROKER: set"
    else
        echo "KLT_ARTIFACT_BROKER: unset"
    fi
    echo
    echo "== python3 $GENERATOR --check"
    python3 "$GENERATOR" --check
    rc=$?
    echo "== exit_code=$rc"
} > "$LOG" 2>&1

cat "$LOG"
exit "$rc"
