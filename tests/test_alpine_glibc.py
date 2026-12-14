import hashlib
import importlib.util
import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "tools/alpine/fetch-glibc-apks.py"
PACKAGES_FILE = ROOT / "tools/alpine/c-os-packages.sh"
BUILD = ROOT / "tools/alpine/build-image.sh"
OVERLAY = ROOT / "tools/alpine/genapkovl-cos.sh"
PROFILE = ROOT / "tools/alpine/mkimg.zz_c_os.sh"
INSTALLER = ROOT / "tools/alpine/c-os-install-root"
PUBLIC_KEY = ROOT / "tools/alpine/keys/alpine-packaging-rsa.pub"


def load_fetcher():
    spec = importlib.util.spec_from_file_location("fetch_glibc_apks", HELPER)
    if spec is None or spec.loader is None:
        raise AssertionError("could not load the pinned glibc fetch helper")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AlpineGlibcTests(unittest.TestCase):
    def test_assets_are_pinned_to_the_amd64_glibc_release(self):
        fetcher = load_fetcher()

        self.assertEqual(fetcher.RELEASE_TAG, "2.44-amd64-r1")
        self.assertEqual(
            set(fetcher.APK_ASSETS),
            {"glibc", "glibc-bin", "glibc-dev", "glibc-i18n"},
        )
        self.assertEqual(
            {name: item["sha256"] for name, item in fetcher.APK_ASSETS.items()},
            {
                "glibc": "71dd8ef83211a74a0ebc14a7967200c274d611cc12f9473702e9cf88a79f6880",
                "glibc-bin": "e6c623ae772534c93437db89b0667c829f44102f81255577282ab7e69c11e483",
                "glibc-dev": "d4c29083d68cac202cd6e0215568b4372446237db6f22180d0caaea26da5e525",
                "glibc-i18n": "8e91625f8a12fc7e674432c01d862c3d4d08db6c7b6e4a636580745422266b5a",
            },
        )
        self.assertEqual(
            {name: item["size"] for name, item in fetcher.APK_ASSETS.items()},
            {
                "glibc": 2_925_081,
                "glibc-bin": 1_265_390,
                "glibc-dev": 11_870_585,
                "glibc-i18n": 8_041_598,
            },
        )
        self.assertEqual(fetcher.APK_ASSETS["glibc-dev"]["arch"], "x86_64")
        self.assertEqual(fetcher.APK_ASSETS["glibc-i18n"]["arch"], "noarch")

    def test_download_checks_hash_archive_metadata_and_architecture(self):
        fetcher = load_fetcher()
        package = "glibc"
        pkginfo = b"pkgname = glibc\npkgver = 2.44-r0\narch = x86_64\n"
        apk_buffer = io.BytesIO()
        with tarfile.open(fileobj=apk_buffer, mode="w:gz") as archive:
            member = tarfile.TarInfo(".PKGINFO")
            member.size = len(pkginfo)
            archive.addfile(member, io.BytesIO(pkginfo))
        payload = apk_buffer.getvalue()
        pinned = {
            "filename": "glibc-2.44.apk",
            "size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "arch": "x86_64",
        }

        with tempfile.TemporaryDirectory() as temporary:
            with patch.dict(fetcher.APK_ASSETS, {package: pinned}):
                with patch.object(
                    fetcher.urllib.request,
                    "urlopen",
                    side_effect=lambda _request, timeout: io.BytesIO(payload),
                ) as urlopen, patch("builtins.print"):
                    output = fetcher.download_apk(Path(temporary), package)
                self.assertEqual(output.read_bytes(), payload)
                urlopen.assert_called_once()
                fetcher.verify_apk(output, package)
                repository = Path(temporary) / "repository"
                with patch.dict(fetcher.APK_ASSETS, {package: pinned}, clear=True):
                    with patch("builtins.print"):
                        fetcher.prepare_repository(Path(temporary), repository)
                staged = repository / "x86_64" / "glibc-2.44-r0.apk"
                self.assertTrue(staged.is_file())
                self.assertFalse((repository / "APKINDEX.tar.gz").exists())

                bad_hash = dict(pinned, sha256="0" * 64)
                with patch.dict(fetcher.APK_ASSETS, {package: bad_hash}):
                    with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                        fetcher.verify_apk(output, package)

    def test_glibc_replaces_gcompat_only_in_the_installed_package_set(self):
        manifest = PACKAGES_FILE.read_text()
        desktop = manifest.split('C_OS_DESKTOP_PACKAGES="', 1)[1].split('"', 1)[0].split()
        live = manifest.split('C_OS_LIVE_PACKAGES="', 1)[1].split('"', 1)[0].split()
        glibc = manifest.split('C_OS_GLIBC_PACKAGES="', 1)[1].split('"', 1)[0].split()

        self.assertNotIn("gcompat", desktop)
        self.assertNotIn("glibc", live)
        self.assertEqual(glibc, ["glibc", "glibc-bin", "glibc-dev", "glibc-i18n"])
        installer = INSTALLER.read_text()
        self.assertIn("apk add --simulate --no-progress $C_OS_GLIBC_PACKAGES", installer)
        self.assertNotIn("for package in $C_OS_GLIBC_PACKAGES", installer)
        self.assertIn('apk add --root "$mnt" --no-progress $repoflags $glibc_apks', installer)
        self.assertIn('echo "$glibc_package" >> "$mnt/etc/apk/world.zenos"', installer)

    def test_signed_local_repository_survives_setup_disk(self):
        build = BUILD.read_text()
        overlay = OVERLAY.read_text()
        installer = INSTALLER.read_text()
        profile = PROFILE.read_text()

        self.assertIn("fetch-glibc-apks.py", build)
        self.assertIn("abuild-sign \"$GLIBC_REPOSITORY/x86_64/APKINDEX.tar.gz\"", build)
        self.assertIn('apk --keys-dir "$glibc_index_key_dir" index', build)
        self.assertIn('[ -L "$glibc_verify_root/lib/ld-linux-x86-64.so.2" ]', build)
        self.assertIn("glibc-dev-2.44.apk", build)
        self.assertIn("glibc-i18n-2.44.apk", build)
        self.assertIn(
            "for verify_glibc_package in glibc glibc-bin glibc-dev glibc-i18n;",
            build,
        )
        self.assertIn(
            "for glibc_package in glibc glibc-bin glibc-dev glibc-i18n;",
            overlay,
        )
        self.assertIn('"file:///usr/share/zenos/glibc-apk"', overlay)
        self.assertIn('"$tmp/usr/share/zenos/glibc-apk/x86_64/$(basename "$glibc_file")"', overlay)
        self.assertIn("alpine-packaging-rsa.pub", overlay)
        self.assertIn("include_lbu_tree /usr/share/zenos/glibc-apk", installer)
        self.assertIn("/etc/apk/repositories", installer)
        self.assertIn("/etc/apk/keys/alpine-packaging-rsa.pub", installer)
        self.assertIn("--root \"$glibc_verify_root\"", build)
        self.assertIn('"file://$GLIBC_REPOSITORY"', build)
        self.assertIn('apks="$C_OS_LIVE_PACKAGES"', profile)
        self.assertNotIn("$C_OS_GLIBC_PACKAGES", profile)

    def test_upstream_public_key_is_pinned(self):
        self.assertEqual(
            hashlib.sha256(PUBLIC_KEY.read_bytes()).hexdigest(),
            "a14b57143989380b1e6a0716e4351a788f870db164ea0d6a02098aeddf3f4fdb",
        )


if __name__ == "__main__":
    unittest.main()
