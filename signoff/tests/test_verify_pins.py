"""Mutation coverage for signoff/verify-pins.py, stage 1 of signoff/check.sh.

The point of these tests is the one thing reading the script cannot establish:
that each half of a **compound** citation is verified against its *own* pin.
T1 item 11 ("Power delivery (structural)") cites two files -- the `klt erc`
supply-spec run and item 4's LVS report -- and both legitimately carry the
same `content_hash`, because both read the same GDS. Before issue #222 the
verification pooled an item's hashes into one set, so either half's pin
satisfied the other half's check and **deleting one of the two pins outright
still passed**. `test_deleting_item_11_lvs_half_pin_fails` is that exact
mutation; it fails (as it should) only because the correlation is now keyed on
the file each side names.

Runs against the repo's real signoff/block-manifest.json +
signoff/artifact-pins.json, mutating in-memory copies written to a tempdir --
the committed files are never touched. Needs nothing but python3: no `klt`, no
PDK, no network, so `npm run check:ci` runs it on every push even though
check.sh's later `klt signoff --manifest` stages cannot run there.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIGNOFF_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SIGNOFF_DIR.parent
SCRIPT = SIGNOFF_DIR / "verify-pins.py"
MANIFEST = SIGNOFF_DIR / "block-manifest.json"
PINS = SIGNOFF_DIR / "artifact-pins.json"

# Loaded by file path, not `import verify_pins`: the CLI convention in this
# repo keeps hyphenated script filenames (cf. sim/tests/test_corner_run.py).
_spec = importlib.util.spec_from_file_location("verify_pins", SCRIPT)
verify_pins = importlib.util.module_from_spec(_spec)
sys.modules["verify_pins"] = verify_pins
_spec.loader.exec_module(verify_pins)

# The compound-citation item this issue is about, and the half whose pin the
# mutation deletes.
COMPOUND_ITEM = "11"
# Item 5 (issue #449) is a list of per-bench `klt sim` citations, each with
# its own pin; the per-file correlation is covered by test_item5_envelopes.py.
MULTI_ITEMS = (COMPOUND_ITEM, "5")
LVS_HALF_SUFFIX = "lvs.json"


def _manifest() -> dict:
    return json.loads(MANIFEST.read_text())


def _pins() -> list[dict]:
    return json.loads(PINS.read_text())["pins"]


def _verify(manifest: dict, pins: list[dict]) -> list[str]:
    return verify_pins.verify(manifest, pins, REPO_ROOT)


class TestCommittedTreeIsClean(unittest.TestCase):
    """The unmutated tree must pass -- otherwise every mutation below is noise."""

    def test_committed_manifest_and_pins_verify(self):
        self.assertEqual(_verify(_manifest(), _pins()), [])

    def test_script_exits_zero_on_the_committed_tree(self):
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), str(MANIFEST), str(PINS)],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("pinned artifact(s) match their citations", proc.stdout)

    def test_the_premise_holds_item_11_is_compound_with_two_parts(self):
        """Guard the fixture the mutation tests depend on.

        Item 11 is a two-part citation, and each half must rest on its own
        pin, keyed by the file it cites. Before issue #461 both halves
        carried one content_hash (both read the same GDS) -- the pooled-hash
        shape #222 exploited. Since #461 the LVS half compares a pre-extracted
        netlist, so its hash is the netlist's and the ERC half's is the GDS's:
        two different hashes over two different files. Either way the
        mutations below delete or re-point one half's pin and must see the
        check fail, so the fixture is pinned as "two parts, two files, one
        ERC and one LVS", and the two halves are tied to one layout revision
        structurally: the hash the ERC half pins is the sha256 of the GDS
        copy the LVS half's record carries, and that record names the layout
        record it copied it from.
        """
        import hashlib

        entry = _manifest()["evidence"][COMPOUND_ITEM]
        self.assertIsInstance(entry, list)
        self.assertEqual(len(entry), 2)
        self.assertEqual(len({part["file"] for part in entry}), 2)
        lvs_part = next(p for p in entry if p["file"].endswith(LVS_HALF_SUFFIX))
        erc_part = next(p for p in entry if not p["file"].endswith(LVS_HALF_SUFFIX))
        lvs_dir = (REPO_ROOT / lvs_part["file"]).parent
        gds_copy = lvs_dir / "ldo_core.gds"
        self.assertTrue(
            gds_copy.is_file(),
            f"the LVS half's record must carry the GDS its netlist was extracted from ({gds_copy})",
        )
        gds_sha = "sha256:" + hashlib.sha256(gds_copy.read_bytes()).hexdigest()
        self.assertEqual(erc_part["content_hash"], gds_sha)
        layout_record = (lvs_dir / "layout-record-id.txt").read_text().strip()
        self.assertTrue((gds_copy.parent.parent / layout_record / "ldo_core.gds").is_file())


class TestCompoundCitationCorrelation(unittest.TestCase):
    """Each half of item 11's compound citation must rest on its own pin."""

    def _lvs_half_pins(self, pins: list[dict]) -> list[dict]:
        return [
            p for p in pins
            if str(p["item"]) == COMPOUND_ITEM
            and p.get("manifest_pinned")
            and str(p["cited_envelope"]).endswith(LVS_HALF_SUFFIX)
        ]

    def test_deleting_item_11_lvs_half_pin_fails(self):
        """The #222 regression: this silently passed before per-file correlation."""
        pins = _pins()
        doomed = self._lvs_half_pins(pins)
        self.assertEqual(
            len(doomed), 1,
            f"expected exactly one manifest_pinned item-{COMPOUND_ITEM} pin "
            f"citing *{LVS_HALF_SUFFIX}, found {len(doomed)}",
        )
        mutated = [p for p in pins if p is not doomed[0]]

        failures = _verify(_manifest(), mutated)
        self.assertTrue(
            failures,
            "deleting item 11's LVS-half pin must fail the check; it passed, "
            "which is exactly the pooled-hash gap in issue #222",
        )
        self.assertTrue(
            any(LVS_HALF_SUFFIX in f for f in failures),
            f"the failure must name the uncovered file; got {failures!r}",
        )

    def test_deleting_item_11_erc_half_pin_fails(self):
        """The other half, for symmetry -- neither may lean on its sibling."""
        pins = _pins()
        doomed = [
            p for p in pins
            if str(p["item"]) == COMPOUND_ITEM
            and p.get("manifest_pinned")
            and not str(p["cited_envelope"]).endswith(LVS_HALF_SUFFIX)
        ]
        self.assertEqual(len(doomed), 1)
        mutated = [p for p in pins if p is not doomed[0]]

        failures = _verify(_manifest(), mutated)
        self.assertTrue(failures)
        self.assertTrue(
            any("erc_supply.json" in f for f in failures),
            f"the failure must name the uncovered file; got {failures!r}",
        )

    def test_repointing_item_11_lvs_half_pin_at_the_erc_envelope_fails(self):
        """A pin may not cover a file the manifest does not cite for its item.

        The subtler shape of the same bug: keep both pins, but point the LVS
        half's `cited_envelope` at the *other* half's file. The hashes still
        all agree, so the pooled check saw nothing wrong; per-file correlation
        sees one manifest citation with no backing pin.
        """
        pins = _pins()
        erc_file = next(
            part["file"]
            for part in _manifest()["evidence"][COMPOUND_ITEM]
            if not part["file"].endswith(LVS_HALF_SUFFIX)
        )
        mutated = []
        for pin in pins:
            if (
                str(pin["item"]) == COMPOUND_ITEM
                and pin.get("manifest_pinned")
                and str(pin["cited_envelope"]).endswith(LVS_HALF_SUFFIX)
            ):
                pin = {**pin, "cited_envelope": erc_file}
            mutated.append(pin)

        failures = _verify(_manifest(), mutated)
        self.assertTrue(
            failures,
            "an item-11 pin re-pointed at its sibling's envelope must fail",
        )
        self.assertTrue(any(LVS_HALF_SUFFIX in f for f in failures), failures)

    def test_script_exit_status_reflects_the_mutation(self):
        """Drive the real CLI, the way signoff/check.sh stage 1 does."""
        pins = _pins()
        mutated = {
            "pins": [
                p for p in pins
                if not (
                    str(p["item"]) == COMPOUND_ITEM
                    and p.get("manifest_pinned")
                    and str(p["cited_envelope"]).endswith(LVS_HALF_SUFFIX)
                )
            ]
        }
        with tempfile.TemporaryDirectory() as tmp:
            pins_path = Path(tmp) / "artifact-pins.json"
            pins_path.write_text(json.dumps(mutated, indent=2))
            proc = subprocess.run(
                [
                    sys.executable, str(SCRIPT), str(MANIFEST), str(pins_path),
                    "--root", str(REPO_ROOT),
                ],
                cwd=tmp,
                capture_output=True,
                text=True,
            )
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("pinned-hash verification FAILED", proc.stderr)
        self.assertIn(LVS_HALF_SUFFIX, proc.stderr)


class TestSingleObjectItemsStillVerify(unittest.TestCase):
    """The non-compound items (3, 4, 6, 7, 8) must not regress.

    `manifest_parts()` normalises the single-object shape into a one-element
    list, so the per-file correlation has to hold for them too -- each of them
    carries a `file` field today, and these tests keep it that way.
    """

    def test_every_non_compound_item_is_a_single_object_with_a_file(self):
        for item, entry in sorted(_manifest()["evidence"].items()):
            if item in MULTI_ITEMS:
                continue
            with self.subTest(item=item):
                self.assertIsInstance(entry, dict)
                self.assertIn("file", entry)

    def test_each_single_object_item_verifies_on_its_own(self):
        manifest = _manifest()
        pins = _pins()
        for item in sorted(manifest["evidence"]):
            if item in MULTI_ITEMS:
                continue
            with self.subTest(item=item):
                sliced = {
                    **manifest,
                    "evidence": {item: manifest["evidence"][item]},
                }
                self.assertEqual(
                    _verify(sliced, [p for p in pins if str(p["item"]) == item]),
                    [],
                )

    def test_dropping_a_single_object_item_manifest_pin_fails(self):
        """The same mutation applied to a non-compound item, e.g. item 3."""
        manifest = _manifest()
        pins = _pins()
        for item in sorted(manifest["evidence"]):
            if item == COMPOUND_ITEM:
                continue
            with self.subTest(item=item):
                mutated = [
                    p for p in pins
                    if not (str(p["item"]) == item and p.get("manifest_pinned"))
                ]
                self.assertTrue(_verify(manifest, mutated))

    def test_renaming_a_cited_file_breaks_its_own_pin(self):
        """A manifest citation re-pointed at an unpinned file must fail."""
        manifest = _manifest()
        manifest["evidence"]["3"] = {
            **manifest["evidence"]["3"],
            "file": "layout/ldo-core/reports/nope/drc.json",
        }
        failures = _verify(manifest, _pins())
        self.assertTrue(any("item 3" in f for f in failures), failures)


class TestAttestedItems(unittest.TestCase):
    """Items 1, 2, 9, 10 (issue #423): tool-produced envelopes stay pinned."""

    def test_attested_items_are_pinned_and_cited(self):
        for item in ("1", "2", "9", "10"):
            self.assertIn(item, _manifest()["evidence"])
            self.assertTrue([p for p in _pins() if p["item"] == item])

    def test_wrong_input_set_pin_fails(self):
        pins = _pins()
        for pin in pins:
            if pin["item"] == "1":
                pin["sha256"] = "sha256:" + "0" * 64
        self.assertTrue(_verify(_manifest(), pins))

    def test_drifted_input_set_member_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pin = next(p for p in _pins() if p["item"] == "1")
            env = json.loads((REPO_ROOT / pin["cited_envelope"]).read_text())
            (root / Path(pin["cited_envelope"])).parent.mkdir(parents=True)
            (root / pin["cited_envelope"]).write_text(json.dumps(env))
            for m in env["provenance"]["input"]["paths"]:
                dst = root / m["path"]["path"]
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes((REPO_ROOT / m["path"]["path"]).read_bytes())
            expected = verify_pins.normalize_sha256(pin["sha256"])
            self.assertEqual(
                verify_pins.verify_input_set(pin, "1", expected, root), [])
            (root / "design/ldo_3v3in_1v8out.sch").write_bytes(b"drift")
            self.assertTrue(
                verify_pins.verify_input_set(pin, "1", expected, root))


class TestManifestParts(unittest.TestCase):
    """The shape normaliser both loops depend on."""

    def test_single_object(self):
        entry = {"file": "a.json", "content_hash": "sha256:ab"}
        self.assertEqual(verify_pins.manifest_parts(entry), [entry])

    def test_list(self):
        entries = [{"file": "a.json"}, {"file": "b.json"}]
        self.assertEqual(verify_pins.manifest_parts(entries), entries)

    def test_non_objects_are_dropped(self):
        self.assertEqual(verify_pins.manifest_parts(None), [])
        self.assertEqual(verify_pins.manifest_parts(["a.json", 7]), [])


class TestDigestContract(unittest.TestCase):
    """This stage reads recorded hashes through the repo's ONE normalizer (#589).

    It used to carry its own `norm`, strictly weaker than
    `measurements/build_characterization_report.py`'s `normalize_sha256`
    despite that function's docstring claiming parity: `norm` passed
    `"sha256:TBD"` through as the comparable string `"TBD"`, and left an
    uppercase or whitespace-padded digest un-canonicalised -- inside the gate
    that is the verdict of record. The full case-by-case contract is pinned in
    `layout/tests/test_digest.py`; what matters here is that this stage uses
    that same function object and nothing else.
    """

    def test_stage_uses_the_shared_normalizer(self):
        sys.path.append(str(REPO_ROOT / "layout" / "bin"))
        import _digest

        self.assertIs(verify_pins.normalize_sha256, _digest.normalize_sha256)
        self.assertIs(verify_pins.sha256_file, _digest.sha256_file)

    def test_the_weaker_normalizer_is_gone(self):
        self.assertFalse(hasattr(verify_pins, "norm"))

    def test_both_spellings_still_read_as_the_same_digest(self):
        sha = "a" * 64
        self.assertEqual(verify_pins.normalize_sha256(sha), sha)
        self.assertEqual(verify_pins.normalize_sha256("sha256:" + sha), sha)

    def test_malformed_recorded_hashes_are_not_comparable(self):
        for bad in ("sha256:TBD", "sha256:", "deadbeef", None, 7):
            self.assertIsNone(verify_pins.normalize_sha256(bad), bad)


class TestMalformedProvenanceIsUnverified(unittest.TestCase):
    """A hash that is not a digest must be reported as such, not compared.

    Both halves of the pin/manifest correlation are covered: a malformed pin
    (`artifact-pins.json`) and a malformed manifest citation. Under `norm`
    these did not pass silently -- `norm("sha256:TBD")` returned the truthy
    string `"TBD"`, which then failed some *other* comparison -- but they were
    diagnosed as drift or as a missing backing pin, which sends a reader
    looking for the wrong defect. The assertions below pin the diagnosis, not
    just the exit status.
    """

    def test_a_pin_whose_sha256_is_a_placeholder_fails(self):
        pins = _pins()
        target = next(p for p in pins if not p.get("input_set"))
        target["sha256"] = "sha256:TBD"
        failures = _verify(_manifest(), pins)
        self.assertTrue(
            any("not a sha256 digest" in f for f in failures), failures)

    def test_a_pin_whose_sha256_is_truncated_fails(self):
        pins = _pins()
        target = next(p for p in pins if not p.get("input_set"))
        target["sha256"] = target["sha256"][:20]
        self.assertTrue(_verify(_manifest(), pins))

    def test_a_manifest_citation_with_a_malformed_hash_fails(self):
        manifest = _manifest()
        item = next(
            i for i, e in sorted(manifest["evidence"].items())
            if isinstance(e, dict) and "content_hash" in e
        )
        manifest["evidence"][item] = {
            **manifest["evidence"][item],
            "content_hash": "sha256:TBD",
        }
        failures = _verify(manifest, _pins())
        self.assertTrue(
            any("not a sha256 digest" in f for f in failures), failures)

    def test_an_uppercase_pin_still_matches_its_artifact(self):
        """Canonicalisation, not weakening: same bytes, different typing.

        `norm` compared an uppercase pin verbatim against a lowercase
        `hexdigest()`, so this spelling used to be reported as drift.
        """
        pins = _pins()
        for pin in pins:
            pin["sha256"] = pin["sha256"].upper().replace("SHA256:", "sha256:")
        manifest = _manifest()
        self.assertEqual(_verify(manifest, pins), [])


class TestStoreHeldPins(unittest.TestCase):
    """A pin whose artifact bytes live in the artifact store only.

    The batch backend's evidence (netlist snapshots, record JSON twins)
    keeps its bytes in the store: committing a copy is exactly what
    scripts/check_artifact_manifests.py rejects, so such a pin has no file
    to re-hash and must verify against the sha256 the committed
    manifests/artifacts store manifest records instead. These mutations
    prove the fallback compares that digest rather than waving an absent
    file through.
    """

    def _store_held_pins(self, pins: list[dict]) -> list[dict]:
        # Only the batch-backend shape counts: the artifact is absent from
        # the tree AND a committed store manifest lists it. Local-backend
        # snapshots are legitimately committed on disk and verify by re-hash.
        index = verify_pins._store_manifest_index(REPO_ROOT)
        return [
            p for p in pins
            if "/netlist-snapshots/" in str(p.get("artifact", ""))
            and not (REPO_ROOT / str(p["artifact"])).is_file()
            and str(p["artifact"]) in index
        ]

    def test_the_premise_holds_snapshots_are_store_held(self):
        """Guard the fixture the mutations below depend on.

        The item-5 netlist-snapshot pins must name files that are absent
        from the tree yet listed in a committed store manifest -- otherwise
        the mutations stop exercising the fallback and silently pass for
        the on-disk reason instead.
        """
        index = verify_pins._store_manifest_index(REPO_ROOT)
        pins = self._store_held_pins(_pins())
        self.assertTrue(
            pins, "no pin names a netlist snapshot -- the store-held "
                  "mutation tests no longer exercise the fallback",
        )
        for pin in pins:
            rel = str(pin["artifact"])
            self.assertFalse(
                (REPO_ROOT / rel).is_file(),
                f"{rel} is committed again -- committed bytes duplicating a "
                f"stored object is what check-artifact-manifests forbids",
            )
            self.assertIn(
                rel, index,
                f"{rel} is not on disk and no committed store manifest lists "
                f"it, so its pin cannot verify at all",
            )

    def test_a_store_held_pin_with_a_wrong_digest_fails(self):
        """The fallback must compare the manifest digest, not skip it."""
        pins = _pins()
        store_held = self._store_held_pins(pins)
        self.assertTrue(store_held, "fixture drained: no store-held pins")
        mutated = []
        flipped = False
        for pin in pins:
            if not flipped and pin in store_held:
                good = verify_pins.normalize_sha256(pin["sha256"])
                # A different but well-formed digest: 64 hex chars, not the
                # recorded one.
                bad = ("0" * 64) if good != "0" * 64 else ("1" * 64)
                pin = {**pin, "sha256": f"sha256:{bad}"}
                flipped = True
            mutated.append(pin)
        self.assertTrue(flipped, "no store-held pin found to mutate")

        failures = _verify(_manifest(), mutated)
        self.assertTrue(
            failures,
            "a store-held pin whose digest disagrees with the committed "
            "store manifest must fail the check",
        )
        self.assertTrue(
            any("netlist-snapshots" in f for f in failures), failures)

    def test_a_pin_absent_everywhere_fails(self):
        """Absent on disk AND unlisted in any store manifest is still an error.

        This is the no-weakening half: the fallback may verify a store-held
        pin, never dissolve the existence requirement.
        """
        pins = _pins()
        store_held = self._store_held_pins(pins)
        self.assertTrue(store_held, "fixture drained: no store-held pins")
        mutated = []
        retargeted = False
        for pin in pins:
            if not retargeted and pin in store_held:
                pin = {**pin, "artifact": "sim/no-such-bench/netlist-snapshots/deadbeef.spice"}
                retargeted = True
            mutated.append(pin)
        self.assertTrue(retargeted)

        failures = _verify(_manifest(), mutated)
        self.assertTrue(
            any("does not exist" in f for f in failures), failures)

    def test_script_exit_status_reflects_a_bad_store_digest(self):
        """Drive the real CLI the way signoff/check.sh stage 1 does."""
        import hashlib
        import tempfile

        pins = _pins()
        store_held = self._store_held_pins(pins)
        self.assertTrue(store_held, "fixture drained: no store-held pins")
        mutated = []
        flipped = False
        for pin in pins:
            if not flipped and pin in store_held:
                bad = hashlib.sha256(b"not the recorded digest").hexdigest()
                pin = {**pin, "sha256": f"sha256:{bad}"}
                flipped = True
            mutated.append(pin)
        self.assertTrue(flipped)

        with tempfile.TemporaryDirectory() as tmp:
            pins_path = Path(tmp) / "artifact-pins.json"
            pins_path.write_text(json.dumps({"pins": mutated}, indent=2))
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), str(MANIFEST), str(pins_path)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("netlist-snapshots", proc.stderr)


class TestVerificationStrengthReporting(unittest.TestCase):
    """Issue #654: stdout must not claim a stronger check than was performed.

    A store-held pin's digest came out of a committed store manifest, not out
    of hashing bytes, so the mismatch message must name that manifest -- "hashes
    to ... today" is reserved for the branch that actually re-hashed a file --
    and the success summary must split the count by strength instead of
    reporting all pins as re-hashed.
    """

    def _flip_sha(self, pins: list[dict], target: dict) -> list[dict]:
        good = verify_pins.normalize_sha256(target["sha256"])
        bad = ("0" * 64) if good != "0" * 64 else ("1" * 64)
        return [
            p if p is not target else {**p, "sha256": f"sha256:{bad}"}
            for p in pins
        ]

    def test_a_store_held_mismatch_names_the_manifest_not_a_rehash(self):
        pins = _pins()
        target = next(
            p for p in pins
            if "/netlist-snapshots/" in str(p.get("artifact", ""))
            and not (REPO_ROOT / str(p["artifact"])).is_file()
        )
        failures = _verify(_manifest(), self._flip_sha(pins, target))
        msg = next(f for f in failures if str(target["artifact"]) in f)
        self.assertNotIn(
            "hashes to", msg,
            f"nothing was hashed for a store-held pin: {msg}",
        )
        self.assertIn(".manifest.json", msg)

    def test_an_on_disk_mismatch_keeps_the_rehash_wording(self):
        pins = _pins()
        target = next(
            p for p in pins
            if not p.get("input_set")
            and (REPO_ROOT / str(p["artifact"])).is_file()
        )
        failures = _verify(_manifest(), self._flip_sha(pins, target))
        msg = next(f for f in failures if str(target["artifact"]) in f)
        self.assertIn("hashes to", msg)
        self.assertIn(" today", msg)

    def test_summary_splits_the_count_on_the_real_pin_set(self):
        """Mixed set: N re-hashed + M store-verified, plus the caveat."""
        pins = _pins()
        n_store = sum(
            1 for p in pins if not (REPO_ROOT / str(p["artifact"])).is_file()
        )
        self.assertGreater(
            n_store, 0,
            "fixture drained: every pin's artifact is committed, so the "
            "split summary is untested",
        )
        n_disk = len(pins) - n_store
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), str(MANIFEST), str(PINS)],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(
            f"({n_disk} re-hashed on disk, {n_store} verified against "
            f"their committed store manifest",
            proc.stdout,
        )
        self.assertIn("klt + store access", proc.stdout)

    def _scratch_run(self, *, artifact_committed: bool):
        """The real CLI over a minimal fabricated one-pin set in a tempdir."""
        import hashlib

        content = b"evidence bytes"
        digest = hashlib.sha256(content).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "env.json").write_text("{}")
            manifest_path = root / "block-manifest.json"
            manifest_path.write_text(
                json.dumps({"evidence": {"1": {"file": "env.json"}}})
            )
            if artifact_committed:
                (root / "snap.spice").write_bytes(content)
            else:
                store = root / "manifests" / "artifacts"
                store.mkdir(parents=True)
                (store / "bench-rid.manifest.json").write_text(json.dumps(
                    {"entries": [
                        {"name": "snap.spice", "sha256": digest,
                         "size": len(content)},
                    ]}
                ))
            pins_path = root / "artifact-pins.json"
            pins_path.write_text(json.dumps({"pins": [{
                "item": 1,
                "artifact": "snap.spice",
                "sha256": f"sha256:{digest}",
                "cited_envelope": "env.json",
            }]}))
            return subprocess.run(
                [
                    sys.executable, str(SCRIPT),
                    str(manifest_path), str(pins_path),
                    "--root", str(root),
                ],
                capture_output=True,
                text=True,
            )

    def test_all_on_disk_summary_reports_zero_store(self):
        proc = self._scratch_run(artifact_committed=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(
            "(1 re-hashed on disk, 0 verified against their committed "
            "store manifest)",
            proc.stdout,
        )
        self.assertNotIn("klt + store access", proc.stdout)

    def test_all_store_summary_carries_the_caveat(self):
        proc = self._scratch_run(artifact_committed=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(
            "(0 re-hashed on disk, 1 verified against their committed "
            "store manifest)",
            proc.stdout,
        )
        self.assertIn("klt + store access", proc.stdout)


class TestStoreManifestIndex(unittest.TestCase):
    """Unit coverage for the one-read-per-run lookup the fallback rests on.

    `verify()` builds the index on the first store-held pin and answers
    every later one from it (#1053), so each rule the retired per-pin scan
    applied has to hold for the index as a whole: exact-name keying, the
    shared digest normalizer, and first-*usable*-entry precedence in sorted
    manifest and entry order.
    """

    NAME = "sim/bench/netlist-snapshots/rid.spice"
    GOOD = "a" * 64
    OTHER = "b" * 64
    MANIFEST = "bench-rid.manifest.json"

    def _root(self, *manifests: tuple[str, object]) -> Path:
        """A temp root holding `manifests/artifacts/<filename>` per pair.

        A list body is written as the manifest's `entries`; a str or bytes
        body is written verbatim (malformed manifests); `None` makes a
        directory wearing the manifest suffix.
        """
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        d = root / "manifests" / "artifacts"
        d.mkdir(parents=True)
        for filename, body in manifests:
            path = d / filename
            if body is None:
                path.mkdir()
            elif isinstance(body, list):
                path.write_text(json.dumps({"entries": body}))
            elif isinstance(body, bytes):
                path.write_bytes(body)
            else:
                path.write_text(body)
        return root

    def _lookup(self, root: Path, name: str | None = None):
        return verify_pins._store_manifest_index(root).get(name or self.NAME)

    def test_returns_the_recorded_digest_and_the_manifest_it_came_from(self):
        root = self._root((self.MANIFEST, [
            {"name": self.NAME, "sha256": self.GOOD, "size": 100},
        ]))
        self.assertEqual(
            self._lookup(root),
            (f"manifests/artifacts/{self.MANIFEST}", self.GOOD),
        )

    def test_the_prefixed_spelling_normalises_to_the_same_digest(self):
        root = self._root((self.MANIFEST, [
            {"name": self.NAME, "sha256": f"sha256:{self.GOOD}", "size": 100},
        ]))
        self.assertEqual(self._lookup(root)[1], self.GOOD)

    def test_an_uppercase_padded_spelling_normalises_too(self):
        root = self._root((self.MANIFEST, [
            {"name": self.NAME, "sha256": f"  sha256:{self.GOOD.upper()} "},
        ]))
        self.assertEqual(self._lookup(root)[1], self.GOOD)

    def test_unknown_path_is_not_in_the_index(self):
        root = self._root((self.MANIFEST, [
            {"name": "sim/bench/netlist-snapshots/other.spice",
             "sha256": self.GOOD, "size": 100},
        ]))
        self.assertIsNone(self._lookup(root))

    def test_a_malformed_digest_is_not_indexed(self):
        """Absent or malformed is unverified, never a comparable value."""
        for bad in ("TBD", "sha256:TBD", "sha256:", 7, None, self.GOOD[:32]):
            with self.subTest(sha256=bad):
                root = self._root((self.MANIFEST, [
                    {"name": self.NAME, "sha256": bad, "size": 100},
                ]))
                self.assertIsNone(self._lookup(root))
        root = self._root((self.MANIFEST, [{"name": self.NAME, "size": 100}]))
        self.assertIsNone(self._lookup(root))

    def test_a_malformed_digest_does_not_hide_a_later_usable_entry(self):
        """First *usable* entry wins: a malformed digest is skipped, not final."""
        root = self._root(
            ("a-first.manifest.json", [{"name": self.NAME, "sha256": "TBD"}]),
            ("b-second.manifest.json", [{"name": self.NAME, "sha256": self.GOOD}]),
        )
        self.assertEqual(
            self._lookup(root),
            ("manifests/artifacts/b-second.manifest.json", self.GOOD),
        )

    def test_duplicate_names_within_a_manifest_keep_the_first_entry(self):
        root = self._root((self.MANIFEST, [
            {"name": self.NAME, "sha256": self.GOOD},
            {"name": self.NAME, "sha256": self.OTHER},
        ]))
        self.assertEqual(self._lookup(root)[1], self.GOOD)

    def test_duplicate_names_across_manifests_keep_the_sorted_first(self):
        """Written in reverse on purpose: the glob's sorted order decides."""
        root = self._root(
            ("z-later.manifest.json", [{"name": self.NAME, "sha256": self.OTHER}]),
            ("a-earlier.manifest.json", [{"name": self.NAME, "sha256": self.GOOD}]),
        )
        self.assertEqual(
            self._lookup(root),
            ("manifests/artifacts/a-earlier.manifest.json", self.GOOD),
        )

    def test_names_are_matched_exactly_and_only_strings_are_indexed(self):
        suffix_only = "netlist-snapshots/rid.spice"
        backup = self.NAME + ".bak"
        root = self._root((self.MANIFEST, [
            {"name": suffix_only, "sha256": self.GOOD},
            {"name": backup, "sha256": self.GOOD},
            {"name": [self.NAME], "sha256": self.GOOD},
            {"name": 7, "sha256": self.GOOD},
            {"name": None, "sha256": self.GOOD},
        ]))
        where = f"manifests/artifacts/{self.MANIFEST}"
        self.assertEqual(verify_pins._store_manifest_index(root), {
            suffix_only: (where, self.GOOD),
            backup: (where, self.GOOD),
        })
        self.assertIsNone(self._lookup(root))

    def test_no_manifests_dir_gives_an_empty_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(verify_pins._store_manifest_index(Path(tmp)), {})

    def test_an_empty_manifests_dir_gives_an_empty_index(self):
        self.assertEqual(verify_pins._store_manifest_index(self._root()), {})

    def test_unreadable_manifests_contribute_nothing(self):
        """The shared parser's whole "unreadable" union, plus non-object
        members: none of them stops the readable manifest from being read."""
        root = self._root(
            ("a-invalid-json.manifest.json", '{"entries": ['),
            ("b-not-utf8.manifest.json", b"\xff\xfe\x00manifest"),
            ("c-not-an-object.manifest.json", "[1, 2]"),
            ("d-entries-not-a-list.manifest.json", '{"entries": {"name": "x"}}'),
            ("e-directory.manifest.json", None),
            ("f-readable.manifest.json",
             ["stray", 7, None, {"name": self.NAME, "sha256": self.GOOD}]),
        )
        self.assertEqual(
            self._lookup(root),
            ("manifests/artifacts/f-readable.manifest.json", self.GOOD),
        )

    def test_only_files_with_the_manifest_suffix_are_read(self):
        root = self._root(
            ("other.json", [{"name": self.NAME, "sha256": self.GOOD}]),
            ("bench-rid.manifest.json.bak", [{"name": self.NAME, "sha256": self.GOOD}]),
            ("bench-rid.manifest.json", [{"name": self.NAME, "sha256": self.OTHER}]),
        )
        self.assertEqual(self._lookup(root)[1], self.OTHER)
        with mock.patch.object(
            verify_pins, "manifest_entries", wraps=verify_pins.manifest_entries,
        ) as parser:
            verify_pins._store_manifest_index(root)
        self.assertEqual(
            parser.call_args_list,
            [mock.call(root / "manifests" / "artifacts" / "bench-rid.manifest.json")],
        )


class TestStoreManifestsAreReadOncePerRun(unittest.TestCase):
    """Issue #1053: the fallback consults ONE index per verification run.

    The per-pin scan re-walked and re-parsed the manifest directory for
    every store-held pin -- 117 parses across 22 manifests on the tree this
    was filed against. The index is built on the first pin that needs it, so
    a run parses each manifest exactly once, and a run whose pinned artifacts
    are all committed never builds it at all.
    """

    def test_each_manifest_is_parsed_exactly_once_per_run(self):
        pins = _pins()
        store_held = [p for p in pins if not (REPO_ROOT / str(p["artifact"])).is_file()]
        self.assertGreaterEqual(
            len(store_held), 2,
            "fixture drained: with a single store-held pin the retired "
            "per-pin scan would also parse each manifest at most once, so "
            "this test would no longer catch the regression",
        )
        parsed: list[Path] = []
        real = verify_pins.manifest_entries

        def counting(path):
            parsed.append(path)
            return real(path)

        with mock.patch.object(verify_pins, "manifest_entries", counting):
            self.assertEqual(_verify(_manifest(), pins), [])

        manifests = sorted(
            (REPO_ROOT / "manifests" / "artifacts").glob("*.manifest.json")
        )
        self.assertTrue(manifests, "fixture drained: no committed store manifests")
        self.assertEqual(
            parsed, manifests,
            "every store manifest parsed exactly once, in sorted order, for "
            "the whole run",
        )

    def _scratch(self, store_digest: str, *, committed: bool) -> tuple[dict, list[dict], Path]:
        """A one-pin scratch root whose artifact is listed in a store
        manifest recording `store_digest` for it, and is committed on disk
        only when `committed`."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        content = b"evidence bytes"
        digest = hashlib.sha256(content).hexdigest()
        root = Path(tmp.name)
        (root / "env.json").write_text("{}")
        if committed:
            (root / "snap.spice").write_bytes(content)
        store = root / "manifests" / "artifacts"
        store.mkdir(parents=True)
        (store / "bench-rid.manifest.json").write_text(json.dumps({"entries": [
            {"name": "snap.spice", "sha256": store_digest, "size": len(content)},
        ]}))
        manifest = {"evidence": {"1": {"file": "env.json"}}}
        pins = [{
            "item": 1, "artifact": "snap.spice",
            "sha256": f"sha256:{digest}", "cited_envelope": "env.json",
        }]
        return manifest, pins, root

    def test_an_all_on_disk_run_never_builds_the_index(self):
        """Committed bytes win (#1053's on-disk precedence): the manifests
        are present, they list the artifact, and they disagree -- and none
        of that is read."""
        forbidden = AssertionError(
            "an all-on-disk run must not touch the store manifests"
        )
        manifest, pins, root = self._scratch("0" * 64, committed=True)
        with mock.patch.object(
            verify_pins, "_store_manifest_index", side_effect=forbidden,
        ) as index, mock.patch.object(
            verify_pins, "manifest_entries", side_effect=forbidden,
        ) as parser:
            counts: dict = {}
            self.assertEqual(
                verify_pins.verify(manifest, pins, root, counts=counts), [],
            )
            index.assert_not_called()
            parser.assert_not_called()
        self.assertEqual(counts, {"disk": 1, "store": 0})

    # Lists the pinned artifact, but the whole file is past the decoder's
    # integer-conversion limit, so none of it is readable.
    OVER_LIMIT = (
        '{"entries": [{"name": "snap.spice", "sha256": "' + "0" * 64 + '"}], '
        '"size": ' + "9" * 5000 + "}"
    )

    def test_an_unreadable_trailing_manifest_does_not_abort_the_run(self):
        good = hashlib.sha256(b"evidence bytes").hexdigest()
        manifest, pins, root = self._scratch(good, committed=False)
        (root / "manifests" / "artifacts" / "z-trailing.manifest.json").write_text(
            self.OVER_LIMIT
        )
        counts: dict = {}
        self.assertEqual(
            verify_pins.verify(manifest, pins, root, counts=counts), [],
        )
        self.assertEqual(counts, {"disk": 0, "store": 1})

    def test_evidence_held_only_by_an_unreadable_manifest_is_missing(self):
        good = hashlib.sha256(b"evidence bytes").hexdigest()
        manifest, pins, root = self._scratch(good, committed=False)
        (root / "manifests" / "artifacts" / "bench-rid.manifest.json").write_text(
            self.OVER_LIMIT
        )
        self.assertEqual(
            verify_pins.verify(manifest, pins, root),
            ["item 1: artifact 'snap.spice' does not exist (neither committed "
             "nor listed in a manifests/artifacts store manifest)"],
        )

    def test_the_index_is_local_to_one_run(self):
        """Nothing survives a run: a manifest edited between two
        verifications is re-read, so no run answers from a stale index."""
        good = hashlib.sha256(b"evidence bytes").hexdigest()
        manifest, pins, root = self._scratch(good, committed=False)
        counts: dict = {}
        self.assertEqual(
            verify_pins.verify(manifest, pins, root, counts=counts), [],
        )
        self.assertEqual(counts, {"disk": 0, "store": 1})
        (root / "manifests" / "artifacts" / "bench-rid.manifest.json").write_text(
            json.dumps({"entries": [
                {"name": "snap.spice", "sha256": "0" * 64, "size": 14},
            ]})
        )
        failures = verify_pins.verify(manifest, pins, root)
        self.assertTrue(failures, failures)
        self.assertTrue(
            any("bench-rid.manifest.json" in f and "0" * 64 in f for f in failures),
            failures,
        )


if __name__ == "__main__":
    unittest.main()
