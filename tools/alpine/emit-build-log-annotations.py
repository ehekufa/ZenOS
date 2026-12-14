#!/usr/bin/env python3
"""Emit a bounded batch of GitHub Actions notice annotations for a build log."""

from __future__ import annotations

import argparse
from pathlib import Path


CHUNK_LIMIT = 3800


def chunk_log(text: str) -> list[str]:
    return [text[offset : offset + CHUNK_LIMIT] for offset in range(0, len(text), CHUNK_LIMIT)] or [
        "[build log is empty]\n"
    ]


def escape_command_data(value: str) -> str:
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log_file", type=Path)
    parser.add_argument("--first-chunk", type=int, default=1)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--last-chunks", type=int, default=0, help="emit only the final N chunks")
    args = parser.parse_args()
    if args.first_chunk < 1 or args.count < 1 or args.last_chunks < 0:
        parser.error("--first-chunk and --count must be positive, and --last-chunks cannot be negative")

    if not args.log_file.is_file():
        if args.first_chunk == 1:
            print("::error title=Alpine diagnostics missing::The saved build log was not found.")
        return 0

    text = args.log_file.read_bytes().decode("utf-8", errors="backslashreplace")
    chunks = chunk_log(text)
    if args.last_chunks:
        first = max(0, len(chunks) - args.last_chunks)
        end = len(chunks)
    else:
        first = args.first_chunk - 1
        end = min(first + args.count, len(chunks))
    for index in range(first, end):
        message = escape_command_data(chunks[index])
        print(f"::notice title=Alpine build log chunk {index + 1}/{len(chunks)}::{message}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
