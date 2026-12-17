#!/usr/bin/env python3
# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""Bump (or set) the ui-agent version in every versioned file.

Usage:
    python .github/scripts/bump_version.py patch
    python .github/scripts/bump_version.py minor
    python .github/scripts/bump_version.py major
    python .github/scripts/bump_version.py --set 1.3.0 --dry-run

Files updated:
    scripts/uiagent/__init__.py   __version__ = "x.y.z"
    scripts/mcp_server.py         SERVER = {"name": "uiagent", "version": "x.y.z"}
    SKILL.md                      version: "x.y.z"  (frontmatter, first match)
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

FILES = {
    "scripts/uiagent/__init__.py": r'(__version__\s*=\s*")([^"]+)(")',
    "scripts/mcp_server.py": r'(SERVER\s*=\s*\{"name":\s*"uiagent",\s*"version":\s*")([^"]+)(")',
    "SKILL.md": r'(^\s*version:\s*")([^"]+)(")',
}


def read_version() -> str:
    text = (ROOT / "scripts/uiagent/__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    if not m:
        raise SystemExit("cannot find __version__ in scripts/uiagent/__init__.py")
    return m.group(1)


def parse_version(v: str) -> tuple[int, int, int]:
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", v.strip())
    if not m:
        raise SystemExit(f"invalid version (expected MAJOR.MINOR.PATCH): {v!r}")
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def next_version(current: str, part: str) -> str:
    major, minor, patch = parse_version(current)
    if part == "major":
        return f"{major + 1}.0.0"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    if part == "patch":
        return f"{major}.{minor}.{patch + 1}"
    raise SystemExit(f"unknown part: {part}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("part", nargs="?", choices=["patch", "minor", "major"])
    g.add_argument("--set", dest="explicit", metavar="X.Y.Z")
    ap.add_argument("--dry-run", action="store_true", help="print changes without writing")
    args = ap.parse_args()

    current = read_version()
    if args.explicit:
        parse_version(args.explicit)
        new = args.explicit.strip()
    else:
        new = next_version(current, args.part)

    if new == current:
        print(f"version unchanged: {current}")
        return 0

    print(f"bump {current} -> {new}" + (" (dry-run)" if args.dry_run else ""))
    remaining = set(FILES)
    for rel, pat in FILES.items():
        p = ROOT / rel
        text = p.read_text(encoding="utf-8")
        new_text, n = re.subn(pat, lambda m: m.group(1) + new + m.group(3), text, count=1,
                              flags=re.MULTILINE)
        if n != 1:
            raise SystemExit(f"version pattern not found in {rel}")
        remaining.discard(rel)
        if not args.dry_run:
            p.write_text(new_text, encoding="utf-8", newline="\n")
        # show old -> new context line
        for line in new_text.splitlines():
            if new in line:
                print(f"  {rel}: {line.strip()[:100]}")
                break
    print("done" if not args.dry_run else "dry-run only, no files changed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
