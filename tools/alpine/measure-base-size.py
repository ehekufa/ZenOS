#!/usr/bin/env python3
"""Measure an extracted Alpine package root against the ZenOS base-size budget.

The package tree is measured by logical file lengths. A fixed guard band is
added for the generated LDE overlay, installer configuration, APK state, and
filesystem metadata that are not part of the temporary package-only root.
"""

from __future__ import annotations

import argparse
import os
import stat
import sys
from pathlib import Path

DEFAULT_GUARD_BAND_BYTES = 64 * 1024 * 1024


def _raise_walk_error(error: OSError) -> None:
    raise RuntimeError(f"could not scan {error.filename}: {error}") from error


def tree_payload_bytes(root: Path) -> int:
    """Count regular-file contents and symlink payloads under *root*."""
    total = 0
    for directory, child_dirs, files in os.walk(
        root, followlinks=False, onerror=_raise_walk_error
    ):
        for name in (*child_dirs, *files):
            path = Path(directory, name)
            try:
                metadata = path.lstat()
            except OSError as error:
                raise RuntimeError(f"could not inspect {path}: {error}") from error
            if stat.S_ISREG(metadata.st_mode) or stat.S_ISLNK(metadata.st_mode):
                total += metadata.st_size
    return total


def positive_integer(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be an integer") from error
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return parsed


def non_negative_integer(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be an integer") from error
    if parsed < 0:
        raise argparse.ArgumentTypeError("must not be negative")
    return parsed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path,
                        help="temporary root populated by apk add")
    parser.add_argument("--limit-bytes", required=True, type=positive_integer)
    parser.add_argument("--guard-band-bytes", type=non_negative_integer,
                        default=DEFAULT_GUARD_BAND_BYTES)
    args = parser.parse_args(argv)

    if not args.root.is_dir():
        parser.error(f"package root is not a directory: {args.root}")

    try:
        package_bytes = tree_payload_bytes(args.root)
    except RuntimeError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    estimate = package_bytes + args.guard_band_bytes
    print(
        "Installed ZenOS base estimate: "
        f"{package_bytes} package-tree bytes + "
        f"{args.guard_band_bytes} guard-band bytes = {estimate} bytes "
        f"(limit {args.limit_bytes} bytes)."
    )
    if estimate > args.limit_bytes:
        print(
            f"error: installed ZenOS base estimate {estimate} exceeds "
            f"the {args.limit_bytes}-byte limit",
            file=sys.stderr,
        )
        return 1
    print("ZenOS base size budget: passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
