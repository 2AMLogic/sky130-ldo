#!/usr/bin/env python3
"""Stage 1 of signoff/check.sh: pinned hashes vs. the artifacts they cover.

`klt signoff` compares a manifest's pin against the *cited envelope's own*
`provenance.input.content_hash` -- it never opens the underlying artifact, and
klt 0.6.0 says so on every pinned citation it prints ("input: not re-hashed
... the artifact itself was not read"). Two hand-written files agreeing with
each other proves nothing on its own, so this stage re-hashes every artifact
named in signoff/artifact-pins.json and cross-checks it against the envelope's
own claim and against the manifest's pin. A store-held artifact (the batch
backend's evidence, which keeps its bytes in the artifact store only --
committing a copy is what scripts/check_artifact_manifests.py forbids) is
verified against the sha256 its committed manifests/artifacts store manifest
records instead, the same claim `klt artifact get` sha-verifies a fetch
against.

Split out of the `python3 - <<'PY'` heredoc that used to live inside
signoff/check.sh so that signoff/tests/test_verify_pins.py can drive it
directly -- the mutation coverage issue #222 asks for needs to run the real
verification stage against a *mutated* pin file, which a heredoc can only
offer to a test willing to `sed` it back out of the shell script.

Every pin/manifest correlation here is keyed on **the file each side names**,
never on "this hash appears somewhere under this item" (issue #222). T1 item
11 ("Power delivery (structural)") is graded from a compound citation -- a
LIST of ordinary entries, the `klt erc` run plus the LVS report -- and both of
its halves legitimately carry the *same* content_hash, because both read the
same GDS. Pooling an item's hashes into one set therefore made either half's
pin satisfy the other half's check, and deleting one of the two pins outright
still passed. Correlating `manifest entry["file"]` with `pin["cited_envelope"]`
is what makes each half stand on its own.

Usage:
    python3 signoff/verify-pins.py <manifest.json> <artifact-pins.json> [--root DIR]

`--root` is the directory the `artifact` / `cited_envelope` paths are resolved
against; it defaults to the current working directory (signoff/check.sh cds to
the repo root before calling this).

Exit status: 0 = every pin agrees with what it claims to cover, 1 = at least
one disagreement (each printed on its own line), 2 = usage error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys

# The repo's one content-digest contract (issue #589): `normalize_sha256` is
# what "a recorded sha256" means on the read side, and `sha256_file` is the
# hasher every write side used. This stage is the verdict of record, so it
# must not carry a second, weaker opinion about either -- the `norm` that used
# to live here passed `"sha256:TBD"` through as `"TBD"` and compared an
# uppercase or whitespace-padded digest verbatim. Appended to sys.path, never
# inserted, so layout/bin's helpers stay behind any tree the calling process
# already put on sys.path (its former `_record_common`, which could shadow
# another tree's, is `_layout_record_common`, #829).
sys.path.append(str(pathlib.Path(__file__).resolve().parents[1] / "layout" / "bin"))
from _digest import normalize_sha256, sha256_file  # noqa: E402
from _store_manifest import manifest_entries  # noqa: E402 -- one manifest-read contract (#671)


def manifest_parts(entry):
    """A manifest evidence entry as a list of citation objects.

    An entry is normally one object; T1 item 11 ("Power delivery
    (structural)") is graded from a compound entry -- a LIST of ordinary
    entries (the `klt erc` run plus the LVS report) -- so both shapes are read
    the same way here. Anything that is not an object is dropped, so a
    malformed entry cannot masquerade as a citation.
    """
    parts = entry if isinstance(entry, list) else [entry]
    return [p for p in parts if isinstance(p, dict)]


def dotted(doc, path):
    cur = doc
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _store_manifest_index(root: pathlib.Path) -> dict[str, tuple[str, str]]:
    """`{artifact name: (manifest_relpath, sha256)}` over the committed store manifests.

    Store-held evidence (the batch backend's netlist snapshots and record
    JSON twins) intentionally has no committed bytes -- a tracked file that
    duplicates a stored object is what scripts/check_artifact_manifests.py
    exists to reject -- so offline verification reads the digest from the
    committed manifests/artifacts/*.manifest.json entry naming the object,
    the same claim `klt artifact get` sha-verifies a fetch against.

    One verification run asks about every store-held pin, so the manifest
    directory is walked and each manifest parsed exactly once per run
    (issue #1053) rather than once per pin. An artifact keeps the FIRST
    entry that names it with a well-formed digest -- manifests in sorted
    order, each manifest's entries in order, which is the entry the per-pin
    scan used to stop at -- so a later manifest never overrides an earlier
    claim and an entry with a malformed digest is skipped as before. The
    manifest's own path travels with the digest so failure reports can name
    where the digest came from rather than implying a re-hash. An unreadable
    manifest contributes nothing (`_store_manifest.manifest_entries`'s
    contract); no manifests directory yields an empty index, which leaves
    every store-held pin unverified exactly as before.
    """
    manifests_dir = root / "manifests" / "artifacts"
    if not manifests_dir.is_dir():
        return {}
    index: dict[str, tuple[str, str]] = {}
    for manifest in sorted(manifests_dir.glob("*.manifest.json")):
        manifest_relpath = manifest.relative_to(root).as_posix()
        for entry in manifest_entries(manifest):
            name = entry.get("name")
            if not isinstance(name, str):
                continue
            digest = normalize_sha256(entry.get("sha256"))
            if digest is not None:
                index.setdefault(name, (manifest_relpath, digest))
    return index


def verify_input_set(pin, item: str, expected: str, root: pathlib.Path) -> list[str]:
    """Stage-1 check for a pin whose envelope binds an input *set* (item 1)."""
    envelope_path = root / pin["cited_envelope"]
    if not envelope_path.is_file():
        return [f"item {item}: cited envelope {pin['cited_envelope']!r} does not exist"]
    envelope = json.loads(envelope_path.read_text())
    members = dotted(envelope, "provenance.input.paths")
    if not isinstance(members, list) or not members:
        return [f"item {item}: {pin['cited_envelope']!r} records no provenance.input.paths"]
    failures: list[str] = []
    rehashed: list[tuple[str, str]] = []
    names: set[str] = set()
    for member in members:
        name = dotted(member, "path.path")
        recorded = (normalize_sha256(member.get("content_hash"))
                    if isinstance(member, dict) else None)
        if not isinstance(name, str) or recorded is None:
            failures.append(f"item {item}: malformed provenance.input.paths member {member!r}")
            continue
        names.add(name)
        path = root / name
        if not path.is_file():
            failures.append(f"item {item}: input-set member {name!r} does not exist")
            continue
        actual = sha256_file(path)
        if actual != recorded:
            failures.append(
                f"item {item}: input-set member {name!r} hashes to sha256:{actual} "
                f"today, but {pin['cited_envelope']!r} recorded sha256:{recorded}"
            )
        rehashed.append((name, actual))
    if pin["artifact"] not in names:
        failures.append(
            f"item {item}: pinned artifact {pin['artifact']!r} is not a member of "
            f"{pin['cited_envelope']!r}'s input set"
        )
    if failures:
        return failures
    ordered = sorted(rehashed, key=lambda pair: pair[0].encode("utf-8"))
    body = "".join(f"{h}  {n}\n" for n, h in ordered)
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    if digest != expected:
        failures.append(
            f"item {item}: input set digests to sha256:{digest} today, but "
            f"signoff/artifact-pins.json pins sha256:{expected}"
        )
    raw_claim = dotted(envelope, "provenance.input.content_hash")
    if normalize_sha256(raw_claim) != expected:
        failures.append(
            f"item {item}: {pin['cited_envelope']!r} claims provenance.input.content_hash="
            f"{raw_claim!r}, but the pin is sha256:{expected}"
        )
    return failures


def verify(manifest, pins, root: pathlib.Path, *, counts=None) -> list[str]:
    """Every way this block's pins can disagree with what they claim to cover.

    `counts`, when a dict, is filled with how many pins were verified by
    re-hashing committed bytes (`counts["disk"]`) versus against their
    committed store manifest (`counts["store"]`) -- the split the success
    summary reports, so stdout cannot claim every match was a re-hash.
    Missing keys are seeded to 0, so a fresh `counts={}` is accepted.
    """
    if counts is not None:
        counts.setdefault("disk", 0)
        counts.setdefault("store", 0)
    failures: list[str] = []
    evidence = manifest.get("evidence") or {}
    # The committed store manifests, read once per run on the first pin that
    # needs the store fallback: a run whose pinned artifacts are all
    # committed never opens the manifest directory at all (#1053).
    store_index: dict[str, tuple[str, str]] | None = None

    # Every item the manifest cites must appear in the pin file, so a new
    # citation cannot be added without also declaring what artifact it is
    # really about.
    cited_items = set(evidence)
    pinned_items = {str(p["item"]) for p in pins}
    for item in sorted(cited_items - pinned_items):
        failures.append(
            f"manifest item {item}: cited, but signoff/artifact-pins.json declares "
            f"no artifact for it -- a citation with no re-hashable artifact behind "
            f"it cannot be freshness-checked by CI"
        )
    for item in sorted(pinned_items - cited_items):
        failures.append(
            f"artifact-pins.json item {item}: pinned, but the manifest cites no "
            f"evidence for that item -- a stale pin for a dropped citation"
        )

    for pin in pins:
        item = str(pin["item"])
        artifact = root / pin["artifact"]
        expected = normalize_sha256(pin["sha256"])
        if expected is None:
            failures.append(
                f"item {item}: signoff/artifact-pins.json pins {pin['sha256']!r} "
                f"for {pin['artifact']!r}, which is not a sha256 digest -- "
                f"malformed provenance cannot be freshness-checked against "
                f"anything, so this citation is unverified"
            )
            continue

        if pin.get("input_set"):
            # Item 1 (`klt signoff --attest 1`) binds a SET of files: the
            # envelope's provenance.input.content_hash is klt's input_set_digest
            # over every member (sha256 of "<hex>  <path>" lines, sorted
            # bytewise by path). Re-hash every member on disk and recompute it,
            # so a drifted source or netlist fails here rather than only in klt.
            item_failures = verify_input_set(pin, item, expected, root)
            failures.extend(item_failures)
            if not item_failures and counts is not None:
                counts["disk"] += 1
            continue

        actual = None
        store_manifest = None
        if artifact.is_file():
            actual = sha256_file(artifact)
        else:
            # A store-held artifact (the batch backend's evidence) keeps its
            # bytes in the artifact store only: committing a copy is exactly
            # what scripts/check_artifact_manifests.py forbids, so "re-hash
            # the artifact" reads the digest from the committed store
            # manifest naming it -- the same committed claim `klt artifact
            # get` sha-verifies every fetch against.
            if store_index is None:
                store_index = _store_manifest_index(root)
            found = store_index.get(pin["artifact"])
            if found is None:
                failures.append(
                    f"item {item}: artifact {pin['artifact']!r} does not exist "
                    f"(neither committed nor listed in a manifests/artifacts "
                    f"store manifest)"
                )
                continue
            store_manifest, actual = found
        if actual != expected:
            if store_manifest is not None:
                # No bytes were hashed on this path: the digest is a committed
                # store manifest's claim, and the message must say so rather
                # than implying a fresh re-hash (#654).
                failures.append(
                    f"item {item}: the committed {store_manifest} digests "
                    f"{pin['artifact']!r} as sha256:{actual}, but "
                    f"signoff/artifact-pins.json pins {pin['sha256']} -- the "
                    f"cited evidence moved and the citation was not re-pinned"
                )
            else:
                failures.append(
                    f"item {item}: {pin['artifact']!r} hashes to sha256:{actual} today, "
                    f"but signoff/artifact-pins.json pins {pin['sha256']} -- the cited "
                    f"evidence moved and the citation was not re-pinned"
                )
            continue
        if counts is not None:
            counts["store" if store_manifest is not None else "disk"] += 1

        envelope_path = root / pin["cited_envelope"]
        if not envelope_path.is_file():
            failures.append(
                f"item {item}: cited envelope {pin['cited_envelope']!r} does not exist"
            )
            continue
        envelope = json.loads(envelope_path.read_text())

        field = pin.get("envelope_field")
        if field:
            claimed = normalize_sha256(dotted(envelope, field))
            if claimed != expected:
                failures.append(
                    f"item {item}: {pin['cited_envelope']!r} claims {field}="
                    f"{dotted(envelope, field)!r}, but {pin['artifact']!r} is "
                    f"sha256:{expected} -- the envelope is about a different "
                    f"revision than the artifact committed here"
                )

        # A manifest pin is graded by `klt signoff` against the envelope's own
        # claim; re-pinning only one of the two files must not pass silently.
        #
        # Correlated by file, not by hash-set membership (#222): this pin is
        # about ONE envelope, so it is graded against the manifest citation
        # that names that same envelope -- never against whatever else the
        # same item happens to cite.
        if not pin.get("manifest_pinned"):
            continue

        cited = pin.get("cited_envelope")
        parts = manifest_parts(evidence.get(item))
        own = [p for p in parts if p.get("file") == cited]
        if not own:
            named = ", ".join(repr(p.get("file")) for p in parts) or "nothing"
            failures.append(
                f"item {item}: artifact-pins.json says manifest_pinned for "
                f"{cited!r}, but the manifest's evidence for that item cites "
                f"{named} -- no manifest citation names this pin's envelope, so "
                f"nothing the manifest pins is actually backed by this artifact"
            )
            continue
        if any(normalize_sha256(p.get("content_hash")) is None for p in own):
            failures.append(
                f"item {item}: artifact-pins.json says manifest_pinned for "
                f"{cited!r}, but the manifest's citation of that file pins no "
                f"usable content_hash (absent, or not a sha256 digest)"
            )
            continue
        wrong = sorted({
            h for h in (normalize_sha256(p.get("content_hash")) for p in own)
            if h != expected
        })
        if wrong:
            failures.append(
                f"item {item}: the manifest's {cited!r} citation pins "
                + ", ".join(f"sha256:{h}" for h in wrong)
                + f"; artifact-pins.json pins sha256:{expected} for that same file"
            )

    # Conversely: a manifest pin must be backed by a pin declared
    # `manifest_pinned` for the same item AND naming the same file, so the
    # manifest cannot pin a hash nothing on disk covers -- and a compound
    # citation cannot lean on its sibling half's pin (#222).
    for item, entry in sorted(evidence.items()):
        for part in manifest_parts(entry):
            part_file = part.get("file")
            raw_hash = part.get("content_hash")
            if raw_hash is None:
                # This citation pins no hash, so there is nothing to back.
                continue
            manifest_hash = normalize_sha256(raw_hash)
            if manifest_hash is None:
                # Present but malformed is NOT the absent case: skipping it
                # would let a citation carry an unverifiable hash unchallenged.
                failures.append(
                    f"manifest item {item}: its {part_file!r} citation records "
                    f"content_hash={raw_hash!r}, which is not a sha256 digest -- "
                    f"malformed provenance is unverified, never a match"
                )
                continue
            backing = [
                p for p in pins
                if str(p["item"]) == item and p.get("manifest_pinned")
                and p.get("cited_envelope") == part_file
                and normalize_sha256(p["sha256"]) == manifest_hash
            ]
            if not backing:
                failures.append(
                    f"manifest item {item}: its {part_file!r} citation pins "
                    f"sha256:{manifest_hash}, which no manifest_pinned entry in "
                    f"signoff/artifact-pins.json covers for that same file"
                )

    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Re-hash each committed pinned artifact and cross-check it "
                    "against the envelope and manifest citation that name it; "
                    "a store-held artifact is verified against the digest its "
                    "committed store manifest records instead.",
    )
    parser.add_argument("manifest", type=pathlib.Path)
    parser.add_argument("pins", type=pathlib.Path)
    parser.add_argument(
        "--root",
        type=pathlib.Path,
        default=None,
        help="directory the pinned artifact/envelope paths resolve against "
             "(default: the current working directory)",
    )
    args = parser.parse_args(argv)

    root = (args.root or pathlib.Path.cwd()).resolve()
    manifest = json.loads(args.manifest.read_text())
    pins = json.loads(args.pins.read_text())["pins"]

    counts = {"disk": 0, "store": 0}
    failures = verify(manifest, pins, root, counts=counts)
    if failures:
        print("signoff/check.sh: pinned-hash verification FAILED", file=sys.stderr)
        for line in failures:
            print(f"  - {line}", file=sys.stderr)
        return 1

    summary = (
        f"signoff/check.sh: {len(pins)} pinned artifact(s) match their citations "
        f"({counts['disk']} re-hashed on disk, {counts['store']} verified "
        f"against their committed store manifest)"
    )
    if counts["store"]:
        summary += (
            " -- only a host with klt + store access can confirm those "
            "byte-for-byte"
        )
    print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
