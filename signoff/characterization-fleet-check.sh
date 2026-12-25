#!/usr/bin/env bash
#
# signoff/characterization-fleet-check.sh -- run the live, store-backed
# characterization check on the Spot batch fleet (issue #986).
#
#   signoff/characterization-fleet-check.sh [--commit <rev>] [--issue <n>]
#       [--out <dir>] [--tarball-out <path>] [--collect <group>]
#       [--dry-run] [--no-wait] [--wait <s>] [--timeout <s>]
#       [--capacity <type>] [--group <id>] [--profile <p>] [--max-launch-attempts <n>]
#     --commit <rev>        the commit to check (default HEAD)
#     --issue <n>           recorded with the job as loom.issue
#     --out <dir>           parent of a fresh run directory (default
#                          ${TMPDIR:-/tmp}/characterization-fleet)
#     --tarball-out <path>  also keep the submitted source tarball here
#     --collect <group>     collect an earlier group instead of submitting
#
# Options with values also accept --option=value. The wrapper sets the
# submitted source and job configuration; only the listed launch controls
# are passed through to repo-script-submit.py.
#
# `measurements/build_characterization_report.py --check` compares the
# committed measurements/characterization.md with a fresh run. It needs three
# things a GitHub-hosted runner does not have, which is why pdk-smoke.yml no
# longer runs it:
#
#   1. the pinned sky130 toolchain: a live xschem re-netlist of every cited
#      testbench schematic feeds the per-sim/ Freshness column (#220). That
#      is the fleet's `sim` image, where the job runs.
#   2. the schematic's git history: the layout section's Freshness column
#      compares each record's cited commit with the one that last touched
#      the schematic. See "The tarball" below.
#   3. the artifact broker: the record twins and netlist snapshots held only
#      in the store come through `klt artifact get`, which fails loud
#      without one (#503, #984). See "What this script cannot provide".
#
# The tarball
#
# A `repo-script` job travels as one tarball, and its runner makes the
# unpacked tree a git work tree with one synthetic commit (2am#6911). The
# submitter's own `git archive` carries no history, so on that tree the
# synthetic commit is the only one there is: the generator's
# `git log -1 -- <schematic>` answers with the synthetic id and a healthy
# report reads STALE. The tarball built here is therefore
#
#     git archive <commit>                    the tree, as the submitter cuts it
#   + .git/objects/pack/pack-*                every object reachable from it
#   + .git/refs/heads/source, .git/HEAD       one ref at it, HEAD on that ref
#   + .git/config                             bare = false, nothing else
#   + signoff/characterization-fleet-job.sh   this wrapper's own job script
#
# so the synthetic commit lands on top of the real history and the lookup
# answers as it does in a full checkout. No config, remote, hook, index or
# reflog of the checkout is shipped. The job script travels with the wrapper
# rather than with the checked commit, so a commit that predates both can be
# checked: main before this lands, or an older commit under suspicion.
#
# What this script cannot provide
#
# Whether a shard can reach the broker is the fleet's to decide, and as of
# 2026-12-10 it cannot: the broker admits the tailnet peers in its roster
# (2am infra/artifact-store/roster.yaml), a batch instance holds no tailnet
# identity, and the job kind passes no environment into the job, so
# $KLT_ARTIFACT_BROKER -- environment only, never committed
# (manifests/README.md) -- is unset there. Such a shard fails at its first
# store fetch. This script reports whatever the shard did as it is: it never
# retries a failed submit and never runs the check locally in its place.

set -euo pipefail

JOB_SCRIPT=signoff/characterization-fleet-job.sh
JOB_OUTPUT=signoff/characterization-fleet-check.log
IMAGE_PROFILE=sim
# The worker host rule (2am#7252): wait out a full shared Spot vCPU budget
# with backoff instead of failing the shard.
CAPACITY_WAIT=600
# The one ref the shipped .git carries.
SOURCE_REF=source

die() { echo "signoff/characterization-fleet-check.sh: $*" >&2; exit 2; }

usage() {
    sed -n '/^#   signoff\/characterization-fleet-check.sh \[--commit/,/^#$/p' "${BASH_SOURCE[0]}" | cut -c3-
}

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"

COMMIT=HEAD
ISSUE=""
OUT=""
COLLECT=""
TARBALL_OUT=""
FORWARD=()
while [ $# -gt 0 ]; do
    case "$1" in
        -h | --help) usage; exit 0 ;;
        --dry-run | --no-wait) FORWARD+=("$1"); shift; continue ;;
    esac
    option="${1%%=*}"
    case "$option" in
        --commit | --issue | --out | --tarball-out | --collect | \
        --wait | --timeout | --capacity | --group | --profile | --max-launch-attempts) ;;
        *) die "unsupported option '$option' (try --help)" ;;
    esac
    arg=("$1")
    if [[ "$1" == *=* ]]; then
        value="${1#*=}"
        shift
    else
        [[ $# -ge 2 && "$2" != --* ]] || die "$option needs a value"
        value="$2"
        arg+=("$2")
        shift 2
    fi
    [ -n "$value" ] || die "$option needs a value"
    case "$option" in
        --commit) COMMIT="$value" ;;
        --issue) ISSUE="$value" ;;
        --out) OUT="$value" ;;
        --tarball-out) TARBALL_OUT="$value" ;;
        --collect) COLLECT="$value" ;;
        *) FORWARD+=("${arg[@]}") ;;
    esac
done
[ -z "$COLLECT" ] || [ -z "$TARBALL_OUT" ] || die "--tarball-out does not apply to --collect"

# The submitter lives in the 2am checkout beside the batch launcher the worker
# spec already names; REPO_SCRIPT_SUBMIT overrides that guess.
SUBMIT="${REPO_SCRIPT_SUBMIT:-}"
if [ -z "$SUBMIT" ] && [ -n "${KLT_BATCH_PROVISION_SCRIPT:-}" ]; then
    SUBMIT="$(dirname "$KLT_BATCH_PROVISION_SCRIPT")/repo-script-submit.py"
fi
if [ -z "$SUBMIT" ] || [ ! -f "$SUBMIT" ]; then
    die "repo-script-submit.py (2am, infra/aws/) not found at '${SUBMIT:-}'; set REPO_SCRIPT_SUBMIT to its path"
fi

[ -n "$OUT" ] || OUT="${TMPDIR:-/tmp}/characterization-fleet"

make_run_dir() {
    mkdir -p -- "$OUT" && CDPATH='' cd -P -- "$OUT" && mktemp -d -- "$PWD/run.XXXXXX"
}

print_shard_logs() {
    local log found=""
    for log in "$RUN_OUT"/s*/harness.log; do
        [ -f "$log" ] || continue
        found="$log"
        echo "=== $log ==="
        cat -- "$log" || continue
    done
    [ -n "$found" ] || echo "no collected harness.log under $RUN_OUT (not launched, still running, or nothing collected yet)"
}

if [ -n "$COLLECT" ]; then
    RUN_OUT="$(make_run_dir)" || die "cannot create a run directory under '$OUT'"
    rc=0
    python3 "$SUBMIT" --collect "$COLLECT" --out "$RUN_OUT" ${FORWARD[@]+"${FORWARD[@]}"} || rc=$?
    print_shard_logs
    exit "$rc"
fi

SHALLOW="$(git -C "$REPO_ROOT" rev-parse --is-shallow-repository)" \
    || die "cannot check Git history in $REPO_ROOT"
[ "$SHALLOW" = false ] || die "shallow checkout in $REPO_ROOT; run git fetch --unshallow or use a full clone before submitting"
SHA="$(git -C "$REPO_ROOT" rev-parse --verify --quiet --end-of-options "$COMMIT^{commit}")" \
    || die "cannot resolve commit '$COMMIT' in $REPO_ROOT"
[ -f "$REPO_ROOT/$JOB_SCRIPT" ] || die "$JOB_SCRIPT is missing beside this script"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/characterization-fleet-source.XXXXXX")"
trap 'rm -rf -- "$TMP"' EXIT
APPEND="$TMP/append"
mkdir -p "$APPEND/.git/refs/heads" "$APPEND/.git/objects/pack" "$APPEND/$(dirname "$JOB_SCRIPT")"

git -C "$REPO_ROOT" archive --format=tar --output="$TMP/source.tar" "$SHA"
git -C "$REPO_ROOT" rev-list --objects "$SHA" \
    | git -C "$REPO_ROOT" pack-objects --quiet --delta-base-offset "$APPEND/.git/objects/pack/pack" \
    > "$TMP/pack"
printf '%s\n' "$SHA" > "$APPEND/.git/refs/heads/$SOURCE_REF"
printf 'ref: refs/heads/%s\n' "$SOURCE_REF" > "$APPEND/.git/HEAD"
cat > "$APPEND/.git/config" <<'EOF'
[core]
	repositoryformatversion = 0
	filemode = true
	bare = false
	logallrefupdates = true
EOF
cp "$REPO_ROOT/$JOB_SCRIPT" "$APPEND/$JOB_SCRIPT"
tar -r -f "$TMP/source.tar" -C "$APPEND" .git "$JOB_SCRIPT"
gzip -n -c "$TMP/source.tar" > "$TMP/source.tar.gz"
[ -z "$TARBALL_OUT" ] || cp "$TMP/source.tar.gz" "$TARBALL_OUT"

# owner/name of this repo, read from the origin remote the way the submitter
# reads it from a --source-dir; empty when there is none to read.
REPO_SLUG="$(git -C "$REPO_ROOT" remote get-url origin 2>/dev/null \
    | grep -oE '[A-Za-z0-9._-]+/[A-Za-z0-9._-]+(/)?$' | sed -E 's/(\.git)?\/?$//' || true)"

RUN_OUT="$(make_run_dir)" || die "cannot create a run directory under '$OUT'"
ARGS=(
    --tarball "$TMP/source.tar.gz"
    --commit "$SHA"
    --script "$JOB_SCRIPT"
    --output "$JOB_OUTPUT"
    --requirements ""
    --image-profile "$IMAGE_PROFILE"
    --wait-for-capacity "$CAPACITY_WAIT"
    --out "$RUN_OUT"
)
[ -z "$REPO_SLUG" ] || ARGS+=(--repo "$REPO_SLUG")
[ -z "$ISSUE" ] || ARGS+=(--issue "$ISSUE")

echo "signoff/characterization-fleet-check.sh: checking $SHA from $REPO_ROOT on the fleet's $IMAGE_PROFILE image; collecting under $RUN_OUT"
rc=0
python3 "$SUBMIT" "${ARGS[@]}" ${FORWARD[@]+"${FORWARD[@]}"} || rc=$?
print_shard_logs
exit "$rc"
