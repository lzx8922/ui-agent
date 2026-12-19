#!/usr/bin/env python3
# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""Extract the changelog section for a version into GitHub Release notes.

Usage:
    python .github/scripts/release_notes.py 1.3.1 -o release_notes.md

Reads CHANGELOG.md, finds the ``## [VERSION]`` heading, and writes that
section (without the version heading itself) plus a full-changelog compare
link to the output file. Exits with code 3 if the version has no changelog
entry, so the caller can fall back to GitHub's auto-generated notes.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def extract(version: str) -> str | None:
    path = ROOT / "CHANGELOG.md"
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    # 匹配 ## [1.3.1] - 2026-xx-xx 或 ## [1.3.1]
    head = re.compile(r"^##\s+\[" + re.escape(version) + r"\]")
    start = None
    for i, line in enumerate(lines):
        if head.match(line):
            start = i
            break
    if start is None:
        return None
    # 段落到下一个 ## 标题为止
    body: list[str] = []
    for line in lines[start + 1:]:
        if re.match(r"^##\s+", line):
            break
        body.append(line)
    while body and not body[0].strip():
        body.pop(0)
    while body and not body[-1].strip():
        body.pop()
    return "\n".join(body).strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("version", help="version number, e.g. 1.3.1")
    ap.add_argument("-o", "--output", default="release_notes.md")
    args = ap.parse_args()

    section = extract(args.version)
    if section is None:
        sys.stderr.write(
            f"no CHANGELOG entry for v{args.version}; "
            "caller should fall back to --generate-notes\n"
        )
        return 3

    prev_tag = f"v{_prev_version(args.version)}"
    notes = (
        f"{section}\n\n"
        f"---\n\n"
        f"**Full Changelog**: "
        f"https://github.com/lzx8922/ui-agent/compare/{prev_tag}...v{args.version}\n"
    )
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(notes, encoding="utf-8")
    sys.stdout.write(f"wrote {out} ({len(notes)} chars) from CHANGELOG v{args.version}\n")
    return 0


def _prev_version(version: str) -> str:
    """Best-effort previous version for the compare link (patch -1)."""
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version)
    if not m:
        return version
    major, minor, patch = map(int, m.groups())
    if patch > 0:
        return f"{major}.{minor}.{patch - 1}"
    if minor > 0:
        return f"{major}.{minor - 1}.0"
    return f"{max(0, major - 1)}.0.0"


if __name__ == "__main__":
    raise SystemExit(main())
