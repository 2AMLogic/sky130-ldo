#!/usr/bin/env python3
"""JSON syntax check for every JSON file in the lint scope (issue #958).

`npm run lint` used to run `python3 -m json.tool` once per file, so the check
paid one interpreter start-up per file (263 s for 9,532 files in CI) and the
cost grew with the append-only `sim/` evidence. This is the same check in one
process: it reads NUL-separated paths from stdin (`find -print0`), or takes
them as arguments, parses each file exactly as `json.tool` does (`json.load`
on a UTF-8 text stream, so a BOM, invalid UTF-8 or UTF-16 is rejected just as
it is today), and exits 1 when any file fails to read or parse -- naming
every failing path on stderr.

Usage:
    { find ... -print0; find ... -print0; } | python3 scripts/check_json.py
    python3 scripts/check_json.py a.json b.json
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterable


def read_paths(argv: list[str]) -> list[str]:
    """The paths given as arguments, or else the NUL-separated list on stdin."""
    if argv:
        return argv
    return [os.fsdecode(p) for p in sys.stdin.buffer.read().split(b"\0") if p]


def check(paths: Iterable[str]) -> list[str]:
    """Parse each path like `json.tool` does; return one `path: error` per failure."""
    errors: list[str] = []
    for path in paths:
        try:
            with open(path, encoding="utf-8") as stream:
                json.load(stream)
        except (OSError, ValueError, RecursionError) as err:
            errors.append(f"{path}: {err}")
    return errors


def main(argv: list[str]) -> int:
    if not argv and (sys.stdin is None or sys.stdin.isatty()):
        print(
            f"usage: {sys.argv[0]} [FILE ...]  (or NUL-separated paths on stdin)",
            file=sys.stderr,
        )
        return 2
    errors = check(read_paths(argv))
    for line in errors:
        print(line, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
