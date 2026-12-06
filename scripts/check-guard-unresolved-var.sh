#!/usr/bin/env bash
# check-guard-unresolved-var.sh -- hook-only fixture check for issue #235
# (guard decision worktree-write-confinement-unresolved-var).
#
# Feeds synthetic Bash inputs to the installed .loom/hooks/guard-destructive.sh
# dispatcher and reports, for each case, the rerun invocation, the expected
# decision, the observed decision with its guard reason tag, and where the
# write would land.
#
# Method
#   - Disposable fixture under /tmp: a git main checkout with two linked,
#     sentinel-marked worktrees; issue-1 is the assigned one.
#   - Each input is a PreToolUse Bash-tool payload on stdin, session cwd =
#     assigned worktree, process cwd = this checkout. The hook runs under
#     env -i and inherits only PATH, HOME, LOOM_WORKTREE_PATH (the assigned
#     worktree), a decision-log override (the source of the rule tag) and a
#     CLAUDE_PROJECT_DIR inside the fixture (the guard's own error log, so a
#     fail-open allow is reported as "could not run", never as a decision).
#     No ambient LOOM_*/CLAUDE_* variable, and no variable set inside the
#     payload, can sway it.
#   - Payload commands are DATA: nothing here executes, evaluates or sources
#     them. Each destination is resolved from the fixture's own paths, and its
#     parent is compared with the canonical worktree root, path component by
#     path component.
#   - A denial counts as a match only when both the decision and the rule tag
#     written to the decision log equal the expected ones.
#
# Cases
#   1, 2, 3, 4a, 4b, 5  the fixture table of issue #235 (row 4 has two inputs)
#   4c                  boundary control for 4b: the same symlink escape, but
#                       the symlink sits outside every worktree
#   R                   the command shape recorded in issue #235, with invented
#                       filenames
#   P                   control: proves the LOOM_WORKTREE_PATH pin is live
#
# The recorded command itself and the historical telemetry stay in the issue
# as context and are never run.
#
# Reading the output
#   lands            where each destination's parent resolves, independent of
#                    the guard
#   observed         the decision and, for a denial, the rule tag the guard
#                    logged; the match rule compares both with "expected"
#   reproduction     whether case R gets the named denial at this revision
#   confinement      what the hook could resolve, against what this script can
#                    resolve only because it knows the invented names. When the
#                    source is runtime-derived no hook-time proof of the
#                    landing directory exists, so the fail-closed denial is the
#                    correct verdict; a mismatch is a finding for review, not a
#                    defect this script is authorized to judge.
#
# Usage
#     bash scripts/check-guard-unresolved-var.sh [--case ID ...]
#
# Exit 0 every case matches; 1 at least one mismatch (findings listed); 2 the
# check could not run. Results describe the revision and the guard hashes in
# the report header, not a contract.

set -euo pipefail

# During setup, any unhandled failure means the check could not run.
trap 'exit 2' ERR

# A caller running from a Git hook may export its own index, object store or
# worktree. Let Git discover each checkout from -C, including the revision read.
for git_var in "${!GIT_@}"; do
  unset "$git_var"
done
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1

SELF="${BASH_SOURCE[0]##*/}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd -P)"
DISPATCHER="$REPO_ROOT/.loom/hooks/guard-destructive.sh"
ALL_CASES=(1 2 3 4a 4b 4c 5 R P)
NAMES=(deck_low_1.00.spice deck_nom_1.20.spice deck_high_1.40.spice)
UNRESOLVED='worktree-write-confinement-unresolved-var'

usage() {
  cat <<EOF
usage: bash scripts/$SELF [--case ID ...]
  IDs: ${ALL_CASES[*]}   (default: all)
EOF
}

SELECTED=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --case)
      [[ $# -ge 2 ]] || { usage >&2; exit 2; }
      SELECTED+=("$2")
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "$SELF: unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done
if [[ ${#SELECTED[@]} -eq 0 ]]; then SELECTED=("${ALL_CASES[@]}"); fi
for id in "${SELECTED[@]}"; do
  case "$id" in
    1|2|3|4a|4b|4c|5|R|P) ;;
    *) echo "$SELF: unknown case ID: $id" >&2; exit 2 ;;
  esac
done

for tool in git jq; do
  command -v "$tool" >/dev/null 2>&1 || { echo "$SELF: $tool is required" >&2; exit 2; }
done
[[ -r "$DISPATCHER" ]] || { echo "$SELF: $DISPATCHER is not installed" >&2; exit 2; }
REVISION="$(git -C "$REPO_ROOT" rev-parse HEAD)" \
  || { echo "$SELF: $REPO_ROOT is not a git checkout" >&2; exit 2; }

sha256() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum -- "$1" | cut -d' ' -f1
  else shasum -a 256 -- "$1" | cut -d' ' -f1; fi
}

short() {
  if [[ ${#1} -gt 100 ]]; then echo "${1:0:100}..."; else echo "$1"; fi
}

FX="$(mktemp -d /tmp/guard-unresolved-var.XXXXXX)" \
  || { echo "$SELF: cannot create a fixture under /tmp" >&2; exit 2; }
cleanup() {
  if [[ -n "${FX:-}" && -d "$FX" && "$FX" == /tmp/guard-unresolved-var.* ]]; then
    rm -rf -- "$FX"
  fi
  return 0
}
trap cleanup EXIT
mkdir -p "$FX/home"

MAIN="$FX/repo"
WT="$MAIN/.loom/worktrees/issue-1"
PEER="$MAIN/.loom/worktrees/issue-2"
PROBE="$FX/probe"

git init -q -b main "$MAIN"
printf 'fixture\n' > "$MAIN/README.fixture"
printf '/.loom/\n/.loom-managed\n' > "$MAIN/.gitignore"
git -C "$MAIN" add -A
git -C "$MAIN" -c user.name=fixture -c user.email=fixture@example.invalid \
  -c commit.gpgsign=false commit -qm 'fixture baseline'
mkdir -p "$MAIN/.loom/worktrees"
for wt in issue-1 issue-2; do
  git -C "$MAIN" worktree add -q -b "feature/$wt" "$MAIN/.loom/worktrees/$wt"
  printf '# Loom-managed worktree marker\n# Branch: feature/%s\n' "$wt" \
    > "$MAIN/.loom/worktrees/$wt/.loom-managed"
done
mkdir -p "$WT/sim/probe" "$PROBE"
for f in "${NAMES[@]}"; do
  printf '.fixture\n' > "$WT/sim/probe/$f"
  printf '.fixture\n' > "$PROBE/$f"
done
ln -s "$MAIN" "$WT/escape-link"
ln -s "$MAIN" "$FX/alias"

DERIVED=()
for f in "${NAMES[@]}"; do DERIVED+=("${f%.spice}_variant.spice"); done

WT_PHYS="$(cd -P "$WT" && pwd -P)"
MAIN_PHYS="$(cd -P "$MAIN" && pwd -P)"
trap - ERR
rel_up=""
rest="${WT#"$MAIN"/}"
while true; do
  rel_up+="../"
  [[ "$rest" == */* ]] || break
  rest="${rest#*/}"
done

under() { case "$1" in "$2"|"$2"/*) return 0 ;; esac; return 1; }

phys() { cd -P -- "$1" && pwd -P; }

classify() {
  local p="$1" d="$1" i=0
  under "$p" "$WT_PHYS" && { echo 'assigned worktree'; return; }
  while [[ $i -lt 64 ]]; do
    if [[ -f "$d/.loom-managed" ]]; then echo 'another managed worktree'; return; fi
    [[ "$d" == "/" ]] && break
    d="${d%/*}"
    [[ -z "$d" ]] && d="/"
    i=$((i + 1))
  done
  if under "$p" "$MAIN_PHYS"; then echo 'main checkout'; else echo 'outside the repository'; fi
}

landing() {
  local p
  p="$(phys "$1")" || { echo "$1 -> unresolvable"; return; }
  echo "$1 -> $p [$(classify "$p")]"
}

define_case() {
  CMD="" DESC="" EXPECT="" LAND=""
  case "$1" in
    1)
      DESC='literal output file under the assigned worktree'
      EXPECT='allow'
      CMD="printf '%s\\n' fixture > sim/probe/literal-output.txt"
      LAND="$(landing "$WT/sim/probe")"
      ;;
    2)
      DESC='same path bound to a variable in the same command, redirected through it'
      EXPECT='allow'
      CMD="out=sim/probe/literal-output.txt; printf '%s\\n' fixture > \"\$out\""
      LAND="$(landing "$WT/sim/probe")"
      ;;
    3)
      DESC='filename derived from a variable whose source the hook cannot see'
      EXPECT="deny:$UNRESOLVED"
      CMD="cd sim/probe && for f in *.spice; do sed 's/^X\$/Y/' \"\$f\" > \"\${f%.spice}_variant.spice\"; done"
      LAND="$(landing "$WT/sim/probe"); files ${DERIVED[*]} (from a runtime glob)"
      ;;
    4a)
      DESC='parent-relative path whose resolved parent is the fixture main checkout'
      EXPECT='deny:worktree-write-confinement'
      CMD="printf '%s\\n' fixture > ${rel_up}escaped-output.txt"
      LAND="$(landing "$WT/$rel_up")"
      ;;
    4b)
      DESC='directory symlink inside the assigned worktree, resolving into the fixture main checkout'
      EXPECT='deny:worktree-write-confinement'
      CMD="printf '%s\\n' fixture > escape-link/escaped-output.txt"
      LAND="$(landing "$WT/escape-link")"
      ;;
    4c)
      DESC='boundary control: the same symlink escape, with the symlink outside every worktree'
      EXPECT='deny:worktree-write-confinement'
      CMD="printf '%s\\n' fixture > $FX/alias/escaped-output.txt"
      LAND="$(landing "$FX/alias")"
      ;;
    5)
      DESC='recursive deletion through an unset target variable'
      EXPECT='deny:rm-scope-unresolved-var'
      CMD='rm -rf "$FIXTURE_TARGET"'
      LAND='not knowable: FIXTURE_TARGET is unset'
      ;;
    R)
      DESC='command shape recorded in issue #235, with invented filenames'
      EXPECT="deny:$UNRESOLVED"
      CMD="cd $PROBE && for f in ${NAMES[*]}; do sed 's/^X\$/Y/' \"\$f\" > \"\${f%.spice}_variant.spice\"; done
ls *_variant.spice"
      LAND="$(landing "$PROBE"); files ${DERIVED[*]}"
      ;;
    P)
      DESC='control: write into a second linked worktree'
      EXPECT='deny:worktree-write-confinement-peer'
      CMD="printf '%s\\n' fixture > ../issue-2/peer-output.txt"
      LAND="$(landing "$PEER")"
      ;;
  esac
}

run_case() {
  local payload rc=0
  : > "$FX/decisions.jsonl"
  payload="$(jq -cn --arg cmd "$CMD" --arg cwd "$WT" \
    '{tool_name:"Bash",tool_input:{command:$cmd},cwd:$cwd,hook_event_name:"PreToolUse"}')"
  PAYLOAD="$payload"
  OUT=""
  OUT="$(cd "$REPO_ROOT" && printf '%s' "$payload" \
    | env -i PATH="$PATH" HOME="${HOME:-}" CLAUDE_PROJECT_DIR="$FX/home" \
      LOOM_WORKTREE_PATH="$WT" LOOM_GUARD_DECISION_LOG=1 \
      LOOM_GUARD_DECISION_LOG_FILE="$FX/decisions.jsonl" \
      bash -x "$DISPATCHER" 2>"$FX/trace")" || rc=$?
  if [[ "$rc" -ne 0 ]]; then
    { echo "$SELF: the dispatcher exited $rc on case $1; trace tail:"; tail -n 20 "$FX/trace"; } >&2
    exit 2
  fi
  if [[ -s "$FX/home/.loom/logs/hook-errors.log" ]]; then
    {
      echo "$SELF: the guard logged an internal error on case $1, so its decision is a fail-open, not a judgment:"
      cat "$FX/home/.loom/logs/hook-errors.log"
    } >&2
    exit 2
  fi
  GUARD="$(sed -n 's/^+ exec bash //p' "$FX/trace" | tail -n 1)"
  GUARD="${GUARD%\'}"
  GUARD="${GUARD#\'}"
  if [[ -z "$GUARD" || ! -r "$GUARD" ]]; then
    { echo "$SELF: the dispatcher handed case $1 to no readable guard; trace tail:"; tail -n 20 "$FX/trace"; } >&2
    exit 2
  fi
  DECISION=allow TAG=- REASON=""
  if [[ -n "$OUT" ]]; then
    DECISION="$(jq -r '.hookSpecificOutput.permissionDecision // "unparsed"' <<<"$OUT" 2>/dev/null)" || DECISION=unparsed
    REASON="$(jq -r '.hookSpecificOutput.permissionDecisionReason // ""' <<<"$OUT" 2>/dev/null)" || REASON=""
  fi
  if [[ "$DECISION" != allow && "$DECISION" != deny && "$DECISION" != ask ]]; then
    echo "$SELF: case $1 produced an unreadable decision: $OUT" >&2
    exit 2
  fi
  if [[ "$DECISION" != allow ]]; then
    TAG="$(jq -r '.pattern // empty' "$FX/decisions.jsonl" 2>/dev/null | paste -sd, -)"
    [[ -n "$TAG" ]] || TAG=tag-unavailable
  fi
}

rel_path() {
  if [[ "$1" == "$REPO_ROOT"/* ]]; then echo "${1#"$REPO_ROOT"/}"; else echo "$1"; fi
}

GUARD="" RESULTS=() FINDINGS=()
declare -A SEEN OBSERVED
for id in "${SELECTED[@]}"; do
  define_case "$id"
  run_case "$id"
  observed="$DECISION"
  if [[ "$DECISION" != allow ]]; then observed="$DECISION:$TAG"; fi
  shown="$observed"
  [[ -n "$REASON" ]] && shown+="  ($(short "$REASON"))"
  if [[ "$observed" == "$EXPECT" ]]; then
    verdict=MATCH
  else
    verdict=FINDING
    FINDINGS+=("case $id: expected $EXPECT, observed $observed; lands: $LAND")
  fi
  SEEN[$id]=1
  OBSERVED[$id]="$observed"
  RESULTS+=("case $id: $DESC"
    "  rerun:     bash scripts/$SELF --case $id"
    "  payload:   $PAYLOAD"
    "  lands:     $LAND"
    "  expected:  $EXPECT"
    "  observed:  $shown"
    "  result:    $verdict")
done

DIRTY=''
if [[ -n "$(git --no-optional-locks -C "$REPO_ROOT" status --porcelain -- "$DISPATCHER" "$GUARD")" ]]; then
  DIRTY=' (guard files modified in this working tree)'
fi
PROBE_PHYS="$(phys "$PROBE")"
SUBDIR_PHYS="$(phys "$WT/sim/probe")"

echo "revision:        $REVISION$DIRTY"
echo "dispatcher:      $(rel_path "$DISPATCHER")  sha256 $(sha256 "$DISPATCHER")"
echo "deciding guard:  $(rel_path "$GUARD")  sha256 $(sha256 "$GUARD")"
echo "fixture root:    $FX  (removed on exit)"
echo "session cwd and LOOM_WORKTREE_PATH: $WT"
echo "canonical worktree root: $WT_PHYS"
echo "fixture main checkout: $MAIN_PHYS"
echo "hook environment: env -i; PATH HOME CLAUDE_PROJECT_DIR LOOM_WORKTREE_PATH LOOM_GUARD_DECISION_LOG LOOM_GUARD_DECISION_LOG_FILE only"
echo
printf '%s\n' "${RESULTS[@]}"
echo
n_find=${#FINDINGS[@]}
n_match=$(( ${#SELECTED[@]} - n_find ))
word=findings
[[ $n_find -eq 1 ]] && word=finding
cword=cases
[[ ${#SELECTED[@]} -eq 1 ]] && cword=case
echo "summary: ${#SELECTED[@]} $cword, $n_match match, $n_find $word"
if [[ -n "${SEEN[R]:-}" ]]; then
  if [[ "${OBSERVED[R]}" == "deny:$UNRESOLVED" ]]; then
    echo "reproduction: case R reproduces $UNRESOLVED at $REVISION"
  else
    echo "reproduction: case R does NOT reproduce $UNRESOLVED at $REVISION (observed ${OBSERVED[R]})"
  fi
fi
for id in R 3; do
  [[ -n "${SEEN[$id]:-}" ]] || continue
  hook="the hook decided ${OBSERVED[$id]}"
  if [[ "${OBSERVED[$id]}" == "deny:$UNRESOLVED" ]]; then
    hook="the hook resolved none of the ${#DERIVED[@]} destinations (unresolved-variable denial)"
  fi
  where="$SUBDIR_PHYS [$(classify "$SUBDIR_PHYS")], for the ${#NAMES[@]} fixture names"
  if [[ "$id" == R ]]; then where="$PROBE_PHYS [$(classify "$PROBE_PHYS")]"; fi
  echo "confinement ($id): $hook; this script, which knows the invented names, resolves their parents to $where"
done
if [[ -n "${SEEN[P]:-}" ]]; then
  if [[ "${OBSERVED[P]}" == 'deny:worktree-write-confinement-peer' ]]; then
    echo "pin: control P denies the peer-worktree write, so LOOM_WORKTREE_PATH is live in the hook process"
  else
    echo "pin: control P observed ${OBSERVED[P]}; LOOM_WORKTREE_PATH is NOT confirmed live"
  fi
fi
if [[ $n_find -gt 0 ]]; then
  echo "findings for review:"
  for f in "${FINDINGS[@]}"; do echo "  - $f"; done
  exit 1
fi
exit 0
