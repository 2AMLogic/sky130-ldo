#!/usr/bin/env python3
"""Tests for signoff/characterization-fleet-check.sh, its job script and the
source tarball the former submits (issue #986).

    python3 -m unittest discover -s signoff/tests -t signoff/tests -v

Each case builds a throwaway Git repository and a stand-in submitter that
records its argv instead of touching AWS, so nothing here reaches the fleet,
`klt`, `xschem` or the PDK and `npm run check:ci` runs it on every push.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SIGNOFF_DIR = Path(__file__).resolve().parents[1]
WRAPPER = SIGNOFF_DIR / "characterization-fleet-check.sh"
JOB_SCRIPT = SIGNOFF_DIR / "characterization-fleet-job.sh"
WRAPPER_REL = "signoff/" + WRAPPER.name
JOB_SCRIPT_REL = "signoff/" + JOB_SCRIPT.name
JOB_OUTPUT_REL = "signoff/characterization-fleet-check.log"
SCHEMATIC = "design/ldo.sch"
HARNESS_LOG_REL = "s00/harness.log"

# Stands in for infra/aws/repo-script-submit.py: records its argv, optionally
# writes a collected harness.log where the real submitter would, exits as told.
STUB_SUBMIT = """\
#!/usr/bin/env python3
import argparse
import json
import os
import pathlib
import sys

pathlib.Path(os.environ["STUB_ARGV"]).write_text(json.dumps(sys.argv[1:]))
parser = argparse.ArgumentParser()
parser.add_argument("--out")
args, _ = parser.parse_known_args()
text = os.environ.get("STUB_HARNESS_TEXT")
if text:
    target = pathlib.Path(args.out, "s00/harness.log")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text + "\\n")
sys.exit(int(os.environ.get("STUB_RC", "0")))
"""

# Stands in for measurements/build_characterization_report.py: prints what the
# real --check prints on a stale report, and exits as told. Importing it (the
# job script's history lookup does, to read the generator's own answer) is
# silent and defines no current_schematic_sha().
STUB_GENERATOR = """\
import os
import sys

if __name__ == "__main__":
    print("FAIL: measurements/characterization.md is stale relative to a fresh run.", file=sys.stderr)
    print("-| Output | **PASS** |", file=sys.stderr)
    print("+| Output | **FAIL** |", file=sys.stderr)
    sys.exit(int(os.environ["STUB_GENERATOR_RC"]))
"""

_ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "KLT_", "REPO_SCRIPT_"))},
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_SYSTEM": "/dev/null",
}


def _git(root: Path, *args: str, env: dict | None = None) -> str:
    proc = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        env=env or _ENV,
        check=True,
    )
    return proc.stdout.strip()


def _git_init(root: Path) -> None:
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "t")
    _git(root, "config", "commit.gpgsign", "false")


def _runner_makes_git_root(src: Path) -> None:
    """The job runner's git step, as 2am's infra/aws/repo-script-job-run.sh
    performs it after unpacking (2am#6911): init, add, one synthetic commit."""
    _git(src, "init", "-q")
    _git(src, "add", "-A")
    subprocess.run(
        [
            "git", "-C", str(src),
            "-c", "user.name=repo-script-runner",
            "-c", "user.email=repo-script-runner@localhost",
            "-c", "commit.gpgsign=false",
            "commit", "-q", "--allow-empty", "--no-verify", "-m", "repo-script source tree",
        ],
        check=True,
        capture_output=True,
        env={**_ENV, "GIT_AUTHOR_DATE": "@0 +0000", "GIT_COMMITTER_DATE": "@0 +0000"},
    )


def _members(tarball: Path) -> set[str]:
    out = subprocess.run(
        ["tar", "-tzf", str(tarball)], check=True, capture_output=True, text=True
    ).stdout
    return {name.rstrip("/") for name in out.splitlines()}


def _unpack(tarball: Path, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["tar", "-xzf", str(tarball), "--no-same-owner", "-C", str(dest)], check=True
    )
    return dest


def _last_touch(root: Path) -> str:
    return _git(root, "log", "-1", "--format=%h", "--", SCHEMATIC)


def _with_placeholder(argv: list[str], flag: str) -> list[str]:
    """argv with the value of `flag` (a path that varies per run) replaced."""
    at = argv.index(flag) + 1
    return [*argv[:at], f"<{flag} value>", *argv[at + 1 :]]


def _submitted_out(argv: list[str]) -> Path:
    return Path(argv[argv.index("--out") + 1])


class Fixture:
    """A repo with an `origin` remote and three commits after a root commit
    that already holds the schematic: the schematic's last-touching commit is
    the root commit, two commits behind HEAD, and neither wrapper script
    exists at it. The working tree carries both, uncommitted, as the running
    wrapper and its job script."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.root = tmp / "repo"
        self.submit = tmp / "stub-submit.py"
        self.argv = tmp / "argv.json"
        self.out = tmp / "collected"
        self.submit.write_text(STUB_SUBMIT)
        (self.root / "design").mkdir(parents=True)
        (self.root / SCHEMATIC).write_text("** v1\n")
        (self.root / "README.md").write_text("fixture\n")
        _git_init(self.root)
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "root")
        self.touched = _last_touch(self.root)
        self.root_sha = _git(self.root, "rev-parse", "HEAD")
        for message in ("second", "third"):
            (self.root / "later.txt").write_text(f"{message}\n")
            _git(self.root, "add", "-A")
            _git(self.root, "commit", "-q", "-m", message)
        self.head = _git(self.root, "rev-parse", "HEAD")
        (self.root / "signoff").mkdir()
        for script in (WRAPPER, JOB_SCRIPT):
            shutil.copyfile(script, self.root / "signoff" / script.name)
        _git(self.root, "remote", "add", "origin", "https://github.com/example/block.git")

    def run(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        run_env = {**_ENV, "REPO_SCRIPT_SUBMIT": str(self.submit), "STUB_ARGV": str(self.argv)}
        run_env.update(env or {})
        return subprocess.run(
            ["bash", str(self.root / WRAPPER_REL), *args],
            cwd=self.root,
            env=run_env,
            capture_output=True,
            text=True,
        )

    def submitted_argv(self) -> list[str]:
        return json.loads(self.argv.read_text())


class TestSubmit(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.fx = Fixture(Path(self._tmp.name))
        self.tarball = self.fx.tmp / "source.tar.gz"

    def submit(self, *extra: str, env: dict | None = None) -> subprocess.CompletedProcess:
        return self.fx.run(
            "--out", str(self.fx.out), "--tarball-out", str(self.tarball), *extra, env=env
        )

    def test_submits_the_check_to_the_sim_image_under_the_host_rule(self):
        proc = self.submit("--issue", "986")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            _with_placeholder(_with_placeholder(self.fx.submitted_argv(), "--tarball"), "--out"),
            [
                "--tarball", "<--tarball value>",
                "--commit", self.fx.head,
                "--script", JOB_SCRIPT_REL,
                "--output", JOB_OUTPUT_REL,
                "--requirements", "",
                "--image-profile", "sim",
                "--wait-for-capacity", "600",
                "--out", "<--out value>",
                "--repo", "example/block",
                "--issue", "986",
            ],
        )

    def test_records_no_repo_and_no_issue_when_none_is_given(self):
        _git(self.fx.root, "remote", "remove", "origin")
        proc = self.fx.run("--out", str(self.fx.out))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        argv = self.fx.submitted_argv()
        self.assertNotIn("--repo", argv)
        self.assertNotIn("--issue", argv)

    def test_forwards_submitter_flags_and_checks_a_commit_other_than_head(self):
        proc = self.submit("--commit", "HEAD~2", "--no-wait", "--wait", "5")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        argv = self.fx.submitted_argv()
        self.assertEqual(argv[argv.index("--commit") + 1], self.fx.root_sha)
        self.assertEqual(argv[-3:], ["--no-wait", "--wait", "5"])

    def test_rejects_a_missing_commit_or_output_value_before_staging(self):
        for args in (("--commit", "--dry-run"), ("--out=", "--dry-run")):
            with self.subTest(args=args):
                proc = self.submit(*args)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertIn("needs a value", proc.stderr)
                self.assertFalse(self.tarball.exists())
                self.assertFalse(self.fx.argv.exists())

    def test_equals_commit_uses_the_same_revision_for_the_submitter_and_archive(self):
        proc = self.submit(f"--commit={self.fx.root_sha}", "--dry-run")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        argv = self.fx.submitted_argv()
        commit_options = [arg for arg in argv if arg == "--commit" or arg.startswith("--commit=")]
        self.assertEqual(commit_options, ["--commit"])
        tree = _unpack(self.tarball, self.fx.tmp / "older-tree")
        self.assertEqual(
            (tree / ".git/refs/heads/source").read_text().strip(),
            argv[argv.index("--commit") + 1],
        )
        self.assertEqual(_git(tree, "rev-parse", "HEAD"), self.fx.root_sha)
        self.assertFalse((tree / "later.txt").exists())

    def test_rejects_abbreviated_and_wrapper_managed_submitter_options(self):
        for flag in ("--comm", "--ou", "--coll", "--tarball", "--source-dir", "--script"):
            with self.subTest(flag=flag):
                proc = self.submit(f"{flag}=not-forwarded", "--dry-run")
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertIn(flag, proc.stderr)
                self.assertFalse(self.tarball.exists())
                self.assertFalse(self.fx.argv.exists())

    def test_tarball_is_the_tree_plus_history_plus_the_job_script(self):
        self.submit()
        members = _members(self.tarball)
        archive = self.fx.tmp / "plain.tar.gz"
        _git(self.fx.root, "archive", "--format=tar.gz", "-o", str(archive), self.fx.head)
        self.assertEqual(
            {m for m in members if m != ".git" and not m.startswith(".git/")},
            _members(archive) | {JOB_SCRIPT_REL},
        )
        git_members = {m for m in members if m.startswith(".git/")}
        pack_members = {m for m in git_members if m.startswith(".git/objects/pack/")}
        self.assertEqual(
            git_members - pack_members,
            {".git/HEAD", ".git/config", ".git/refs", ".git/refs/heads",
             ".git/refs/heads/source", ".git/objects", ".git/objects/pack"},
        )
        for member in pack_members:
            self.assertRegex(member, r"^\.git/objects/pack/pack-[0-9a-f]{40}\.(idx|pack|rev)$")

    def test_shipped_history_is_complete_and_holds_nothing_else_of_this_checkout(self):
        self.submit()
        gitdir = _unpack(self.tarball, self.fx.tmp / "jobtree") / ".git"
        self.assertEqual((gitdir / "HEAD").read_text(), "ref: refs/heads/source\n")
        self.assertEqual((gitdir / "refs" / "heads" / "source").read_text(), self.fx.head + "\n")
        config = (gitdir / "config").read_text()
        for absent in ("remote", "url", "hook", "credential", "insteadof"):
            self.assertNotIn(absent, config)
        pack = gitdir / "objects" / "pack"
        self.assertEqual(
            sorted(".git/objects/pack/" + p.name for p in pack.iterdir()),
            sorted(m for m in _members(self.tarball) if ".git/objects/pack/" in m),
        )
        self.assertEqual(
            sorted(p.name for p in (gitdir / "objects").iterdir()), ["pack"]
        )
        tree = self.fx.tmp / "jobtree"
        self.assertEqual(_git(tree, "rev-parse", "HEAD"), self.fx.head)
        self.assertEqual(_git(tree, "rev-list", "--count", "HEAD"), "3")
        _git(tree, "fsck", "--connectivity-only")

    def test_job_tree_answers_with_the_real_last_touching_commit(self):
        self.submit()
        tree = _unpack(self.tarball, self.fx.tmp / "jobtree")
        _runner_makes_git_root(tree)
        self.assertEqual(_git(tree, "log", "-1", "--format=%s"), "repo-script source tree")
        self.assertEqual(_last_touch(tree), self.fx.touched)

    def test_a_history_less_tree_answers_with_the_synthetic_commit(self):
        # Why the history ships: the same runner step on a bare `git archive`
        # of the same commit makes the schematic's lookup answer with the
        # synthetic id, so a healthy report would read STALE.
        plain = self.fx.tmp / "plain.tar.gz"
        _git(self.fx.root, "archive", "--format=tar.gz", "-o", str(plain), self.fx.head)
        tree = _unpack(plain, self.fx.tmp / "plaintree")
        _runner_makes_git_root(tree)
        self.assertEqual(_last_touch(tree), _git(tree, "rev-parse", "--short", "HEAD"))
        self.assertNotEqual(_last_touch(tree), self.fx.touched)

    def test_job_script_travels_with_the_wrapper_not_with_the_checked_commit(self):
        # The root commit predates both scripts, so checking it is only
        # possible because the running wrapper's own job script rides along.
        self.submit("--commit", self.fx.root_sha)
        members = _members(self.tarball)
        self.assertIn(JOB_SCRIPT_REL, members)
        self.assertNotIn(WRAPPER_REL, members)
        tree = _unpack(self.tarball, self.fx.tmp / "jobtree")
        self.assertEqual((tree / JOB_SCRIPT_REL).read_bytes(), JOB_SCRIPT.read_bytes())

    def test_exits_with_the_submitter_code_and_prints_the_collected_harness_log(self):
        proc = self.submit(env={"STUB_RC": "1", "STUB_HARNESS_TEXT": "stub harness marker"})
        self.assertEqual(proc.returncode, 1)
        log = _submitted_out(self.fx.submitted_argv()) / HARNESS_LOG_REL
        self.assertIn(str(log), proc.stdout)
        self.assertIn("stub harness marker", proc.stdout)

    def test_equals_out_controls_log_collection_in_both_modes(self):
        out = self.fx.tmp / "equals output"
        for args in (("--dry-run",), ("--collect", "first-group")):
            with self.subTest(args=args):
                proc = self.fx.run(f"--out={out}", *args, env={"STUB_HARNESS_TEXT": "fresh log"})
                self.assertEqual(proc.returncode, 0, proc.stderr)
                run_out = _submitted_out(self.fx.submitted_argv())
                self.assertEqual(run_out.parent, out)
                log = run_out / HARNESS_LOG_REL
                self.assertEqual(log.read_text(), "fresh log\n")
                self.assertIn(str(log), proc.stdout)
                self.assertIn("fresh log", proc.stdout)

    def test_reused_out_never_prints_a_previous_invocations_log(self):
        first = self.fx.run(
            "--collect", "first-group", "--out", str(self.fx.out),
            env={"STUB_HARNESS_TEXT": "previous harness marker"},
        )
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("previous harness marker", first.stdout)
        first_out = _submitted_out(self.fx.submitted_argv())
        for args, rc in (
            (("--dry-run",), 0),
            (("--no-wait",), 0),
            (("--collect", "second-group"), 3),
            (("--collect", "first-group"), 3),
            ((), 1),
        ):
            with self.subTest(args=args, rc=rc):
                proc = self.fx.run("--out", str(self.fx.out), *args, env={"STUB_RC": str(rc)})
                self.assertEqual(proc.returncode, rc, proc.stderr)
                self.assertNotIn("previous harness marker", proc.stdout)
                self.assertNotEqual(_submitted_out(self.fx.submitted_argv()), first_out)
        self.assertEqual((first_out / HARNESS_LOG_REL).read_text(), "previous harness marker\n")

    def test_a_passing_submitter_exit_code_is_passed_through(self):
        self.assertEqual(self.submit(env={"STUB_RC": "0"}).returncode, 0)

    def test_collect_forwards_without_staging_a_tarball(self):
        group = "rs-20260101T000000Z-abcdef12"
        proc = self.fx.run("--collect", group, "--out", str(self.fx.out))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        argv = self.fx.submitted_argv()
        self.assertEqual(_with_placeholder(argv, "--out"), ["--collect", group, "--out", "<--out value>"])
        self.assertEqual(_submitted_out(argv).parent, self.fx.out)
        self.assertFalse(self.tarball.exists())

    def test_shallow_checkout_cannot_submit_but_can_collect(self):
        complete = self.fx.root
        self.fx.root = self.fx.tmp / "shallow"
        _git(self.fx.tmp, "clone", "-q", "--depth=1", complete.as_uri(), str(self.fx.root))
        shutil.copytree(complete / "signoff", self.fx.root / "signoff")
        self.assertEqual(_git(self.fx.root, "rev-parse", "--is-shallow-repository"), "true")
        proc = self.submit("--dry-run")
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("git fetch --unshallow", proc.stderr)
        self.assertFalse(self.tarball.exists())
        self.assertFalse(self.fx.argv.exists())
        self.assertFalse(self.fx.out.exists())

        proc = self.fx.run("--collect", "earlier-group", "--out", str(self.fx.out))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.fx.submitted_argv()[:2], ["--collect", "earlier-group"])

    def test_refuses_without_a_submitter(self):
        proc = self.fx.run("--out", str(self.fx.out), env={"REPO_SCRIPT_SUBMIT": ""})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("REPO_SCRIPT_SUBMIT", proc.stderr)
        self.assertFalse(self.fx.argv.exists())

    def test_finds_the_submitter_beside_the_batch_launcher(self):
        infra = self.fx.tmp / "infra"
        infra.mkdir()
        shutil.copyfile(self.fx.submit, infra / "repo-script-submit.py")
        proc = self.fx.run(
            "--out", str(self.fx.out),
            env={
                "REPO_SCRIPT_SUBMIT": "",
                "KLT_BATCH_PROVISION_SCRIPT": str(infra / "batch-fleet-provision.sh"),
            },
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.fx.argv.exists())

    def test_refuses_a_commit_it_cannot_resolve(self):
        proc = self.submit("--commit", "no-such-rev")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("no-such-rev", proc.stderr)
        self.assertFalse(self.fx.argv.exists())

    def test_help_prints_the_whole_usage_block(self):
        proc = self.fx.run("--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for flag in ("--commit", "--issue", "--out", "--tarball-out", "--collect"):
            self.assertIn(flag, proc.stdout)


class TestJobScript(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tree = Path(self._tmp.name)
        (self.tree / "signoff").mkdir()
        shutil.copyfile(JOB_SCRIPT, self.tree / JOB_SCRIPT_REL)
        generator = self.tree / "measurements" / "build_characterization_report.py"
        generator.parent.mkdir()
        generator.write_text(STUB_GENERATOR)
        self.log = self.tree / JOB_OUTPUT_REL

    def run_job(self, rc: int, env: dict | None = None) -> subprocess.CompletedProcess:
        run_env = {**_ENV, "STUB_GENERATOR_RC": str(rc)}
        run_env.update(env or {})
        return subprocess.run(
            ["bash", JOB_SCRIPT_REL],
            cwd=self.tree,
            env=run_env,
            capture_output=True,
            text=True,
        )

    def test_exits_with_the_generator_code_and_captures_what_it_prints(self):
        proc = self.run_job(1)
        self.assertEqual(proc.returncode, 1)
        text = self.log.read_text()
        self.assertIn("FAIL: measurements/characterization.md is stale", text)
        self.assertIn("+| Output | **FAIL** |", text)
        self.assertIn("exit_code=1", text)
        self.assertEqual(proc.stdout, text)

    def test_a_matching_report_exits_zero(self):
        proc = self.run_job(0)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("exit_code=0", self.log.read_text())

    def test_log_says_whether_a_broker_is_configured_without_printing_its_url(self):
        self.run_job(0)
        self.assertIn("KLT_ARTIFACT_BROKER: unset", self.log.read_text())
        url = "http://broker.invalid:14351"
        self.run_job(0, env={"KLT_ARTIFACT_BROKER": url})
        text = self.log.read_text()
        self.assertIn("KLT_ARTIFACT_BROKER: set", text)
        self.assertNotIn(url, text)

    def test_log_names_the_submitted_commit_and_an_unavailable_history_lookup(self):
        self.run_job(0, env={"RS_COMMIT": "0123456789abcdef", "RS_SYNTHETIC_HEAD": "1"})
        text = self.log.read_text()
        self.assertIn("RS_COMMIT=0123456789abcdef", text)
        # The stand-in generator has no current_schematic_sha(), so the
        # lookup degrades to a named line and never fails the run.
        self.assertIn("schematic last-touching commit: unavailable", text)


if __name__ == "__main__":
    unittest.main()
