#!/usr/bin/env python3
"""Fetch the pinned, signed x86_64 glibc APKs used by the ZenOS build.

The asset hashes and byte lengths are pinned from the GitHub release API. APK
signatures are verified separately by apk-tools using the checked-in public key.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

RELEASE_TAG = "2.44-amd64-r1"
RELEASE_URL = (
    "https://github.com/dalet-oss/alpine-glibc/releases/download/"
    f"{RELEASE_TAG}"
)
PKG_VERSION_PREFIX = "2.44-r"

# Values are pinned from the release asset metadata API. Keep this list in sync
# only when deliberately updating the glibc release and its trust key.
APK_ASSETS = {
    "glibc": {
        "filename": "glibc-2.44.apk",
        "size": 2_925_081,
        "sha256": "71dd8ef83211a74a0ebc14a7967200c274d611cc12f9473702e9cf88a79f6880",
        "arch": "x86_64",
    },
    "glibc-bin": {
        "filename": "glibc-bin-2.44.apk",
        "size": 1_265_390,
        "sha256": "e6c623ae772534c93437db89b0667c829f44102f81255577282ab7e69c11e483",
        "arch": "x86_64",
    },
    "glibc-dev": {
        "filename": "glibc-dev-2.44.apk",
        "size": 11_870_585,
        "sha256": "d4c29083d68cac202cd6e0215568b4372446237db6f22180d0caaea26da5e525",
        "arch": "x86_64",
    },
    "glibc-i18n": {
        "filename": "glibc-i18n-2.44.apk",
        "size": 8_041_598,
        "sha256": "8e91625f8a12fc7e674432c01d862c3d4d08db6c7b6e4a636580745422266b5a",
        "arch": "noarch",
    },
}


def _pkginfo(path: Path) -> dict[str, str]:
    try:
        with tarfile.open(path, mode="r:gz") as archive:
            member = next(
                (item for item in archive.getmembers() if item.name in (".PKGINFO", "./.PKGINFO")),
                None,
            )
            if member is None:
                raise ValueError("APK has no .PKGINFO metadata")
            stream = archive.extractfile(member)
            if stream is None:
                raise ValueError("APK .PKGINFO metadata cannot be read")
            lines = stream.read().decode("utf-8").splitlines()
    except (OSError, tarfile.TarError, UnicodeError) as error:
        raise ValueError(f"invalid APK archive: {error}") from error

    metadata: dict[str, str] = {}
    for line in lines:
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        metadata[key.strip()] = value.strip()
    return metadata


def verify_apk(path: Path, package: str) -> None:
    spec = APK_ASSETS[package]
    actual_size = path.stat().st_size
    if actual_size != spec["size"]:
        raise ValueError(
            f"{path.name} has {actual_size} bytes; expected {spec['size']}"
        )

    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != spec["sha256"]:
        raise ValueError(f"SHA-256 mismatch for {path.name}")

    metadata = _pkginfo(path)
    if metadata.get("pkgname") != package:
        raise ValueError(
            f"{path.name} contains package {metadata.get('pkgname')!r}, "
            f"expected {package!r}"
        )
    if not metadata.get("pkgver", "").startswith(PKG_VERSION_PREFIX):
        raise ValueError(
            f"{path.name} has unexpected package version {metadata.get('pkgver')!r}"
        )
    if metadata.get("arch") != spec["arch"]:
        raise ValueError(
            f"{path.name} has architecture {metadata.get('arch')!r}; "
            f"expected {spec['arch']!r}"
        )


def download_apk(output_dir: Path, package: str) -> Path:
    spec = APK_ASSETS[package]
    destination = output_dir / spec["filename"]
    if destination.is_file():
        try:
            verify_apk(destination, package)
        except (OSError, ValueError):
            destination.unlink()
        else:
            print(f"Verified cached {destination.name}")
            return destination

    url = f"{RELEASE_URL}/{spec['filename']}"
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "ZenOS-glibc-build/1", "Accept": "application/octet-stream"},
    )
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{spec['filename']}.", suffix=".download", dir=output_dir
    )
    temporary = Path(temporary_name)
    actual_size = 0
    digest = hashlib.sha256()
    try:
        with os.fdopen(descriptor, "wb") as target:
            with urllib.request.urlopen(request, timeout=120) as response:
                while chunk := response.read(1024 * 1024):
                    actual_size += len(chunk)
                    if actual_size > spec["size"]:
                        raise ValueError(f"{spec['filename']} exceeds its pinned size")
                    digest.update(chunk)
                    target.write(chunk)
            target.flush()
            os.fsync(target.fileno())

        if actual_size != spec["size"]:
            raise ValueError(
                f"{spec['filename']} has {actual_size} bytes; expected {spec['size']}"
            )
        if digest.hexdigest() != spec["sha256"]:
            raise ValueError(f"SHA-256 mismatch for downloaded {spec['filename']}")
        verify_apk(temporary, package)
        os.replace(temporary, destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise

    print(f"Downloaded and verified {destination.name}")
    return destination


def prepare_repository(apk_dir: Path, repository_dir: Path) -> None:
    """Stage APKs in apk-tools' standard <repo>/<arch>/<name>-<version> layout."""
    arch_dir = repository_dir / "x86_64"
    arch_dir.mkdir(parents=True, exist_ok=True)
    (arch_dir / "APKINDEX.tar.gz").unlink(missing_ok=True)
    for stale in arch_dir.glob("*.apk"):
        stale.unlink()

    for package in APK_ASSETS:
        source = apk_dir / APK_ASSETS[package]["filename"]
        verify_apk(source, package)
        metadata = _pkginfo(source)
        destination = arch_dir / f"{package}-{metadata['pkgver']}.apk"
        shutil.copyfile(source, destination)
        os.chmod(destination, 0o644)
        print(f"Staged {destination.name} in the signed glibc repository")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path,
                        help="cache for the original GitHub release assets")
    parser.add_argument("--repository-dir", type=Path,
                        help="also stage a standard x86_64 local APK repository here")
    args = parser.parse_args(argv)

    try:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        for package in APK_ASSETS:
            download_apk(args.output_dir, package)
        if args.repository_dir is not None:
            prepare_repository(args.output_dir, args.repository_dir)
    except (OSError, ValueError, urllib.error.URLError) as error:
        print(f"error: could not prepare pinned glibc APKs: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
