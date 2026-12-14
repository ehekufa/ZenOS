#!/usr/bin/env python3
"""Сборка архива с оболочкой LDE: dist/lde-<версия>.tar.gz.

Архив содержит только то, что нужно для установки: пакет ``lde``,
лаунчеры, ярлыки, документацию и тесты. Готовые скриншоты, build/ и
кеши не попадают.
"""

from __future__ import annotations

import argparse
import gzip
import io
import pathlib
import tarfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]

INCLUDE = (
    "lde",
    "bin",
    "packaging",
    "docs",
    "tools",
    "tests",
    "install.sh",
    "Makefile",
    "README.md",
    "LICENSE",
)

SKIP_DIRS = {"__pycache__", ".git", "build", "dist", "shots", ".mypy_cache"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".png", ".jpg", ".iso", ".img"}


def should_include(path: pathlib.Path) -> bool:
    if any(part in SKIP_DIRS for part in path.parts):
        return False
    if path.suffix in SKIP_SUFFIXES:
        return False
    return True


def version() -> str:
    text = (ROOT / "lde" / "__init__.py").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("__version__"):
            return line.split("=")[1].strip().strip('"\'')
    return "0.0.0"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=str(ROOT / "dist" / f"lde-{version()}.tar.gz"))
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    version_string = version()
    prefix = f"lde-{version_string}"
    output = pathlib.Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    files = []
    for entry in INCLUDE:
        path = ROOT / entry
        if not path.exists():
            continue
        if path.is_file():
            files.append(path)
            continue
        for item in path.rglob("*"):
            if item.is_file() and should_include(item.relative_to(ROOT)):
                files.append(item)

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for path in sorted(files):
            relative = path.relative_to(ROOT)
            info = archive.gettarinfo(str(path), arcname=f"{prefix}/{relative}")
            info.uid = info.gid = 0
            info.uname = info.gname = "root"
            info.mtime = int(time.time())
            with open(path, "rb") as handle:
                archive.addfile(info, handle)
    with open(output, "wb") as handle:
        handle.write(gzip.compress(buffer.getvalue(), 9))

    size = output.stat().st_size
    print(f"собрано: {output} ({size} байт, {len(files)} файлов)")
    if args.verbose:
        for path in sorted(files):
            print(f"  {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
