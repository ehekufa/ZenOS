"""Тесты проверки выпусков и безопасного фонового обновления ZenOS."""

import io
import json
import pathlib
import tarfile
import tempfile
import unittest
from unittest import mock

from lde.system import updater


def release_archive(version="0.2.0", root_name="ehekufa-ZenOS-test"):
    """Small GitHub-style source archive containing the updater allow-list."""
    source = {
        "tools/alpine/zenos-version": version + "\n",
        "tools/alpine/c-os-lde-session": "#!/bin/sh\nexit 0\n",
        "tools/alpine/c-os-user-session": "#!/bin/sh\nexit 0\n",
        "tools/alpine/c-os-sway-session": "#!/bin/sh\nexit 0\n",
        "tools/alpine/c-os-update": "#!/usr/bin/env python3\n# fixed helper\n",
        "tools/alpine/defaults/sway-config": "new sway config\n",
        "tools/alpine/defaults/sway-shortcuts.conf": "new shortcuts\n",
        "tools/alpine/defaults/sway-portals.conf": "new portals\n",
        "vendor/LDE/lde/__init__.py": "__version__ = '1.1.0'\n",
        "vendor/LDE/lde/system/updater.py": "# updater source\n",
        "vendor/LDE/lde/data/zones.json": "{}\n",
        "vendor/LDE/bin/lde-shell": "#!/bin/sh\n",
        "vendor/LDE/bin/lde-preview": "#!/bin/sh\n",
        "vendor/LDE/bin/lde-settings": "#!/bin/sh\n",
        "vendor/LDE/bin/lde-timezone": "#!/bin/sh\n",
    }
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        for relative, text in source.items():
            data = text.encode("utf-8")
            item = tarfile.TarInfo(f"{root_name}/{relative}")
            item.size = len(data)
            item.mode = 0o755 if relative.startswith("vendor/LDE/bin/") or relative.startswith("tools/alpine/c-os-") else 0o644
            archive.addfile(item, io.BytesIO(data))
    return output.getvalue()


class VersionTests(unittest.TestCase):
    def test_normalizes_and_compares_semver(self):
        self.assertEqual(updater.normalize_version("v2.4.0"), "2.4.0")
        self.assertEqual(updater.compare_versions("1.0.0", "v1.0.0"), 0)
        self.assertLess(updater.compare_versions("1.0.0-rc.2", "1.0.0-rc.10"), 0)
        self.assertLess(updater.compare_versions("2.0.0-rc.1", "2.0.0"), 0)
        self.assertGreater(updater.compare_versions("1.0.1", "1.0.0"), 0)

    def test_rejects_invalid_or_unsafe_release_tags(self):
        for value in ("", "latest", "v1.2", "1.2.3/../../etc", "01.2.3", "v1.2.3-"):
            with self.subTest(value=value), self.assertRaises(updater.UpdateError):
                updater.normalize_version(value)

    def test_github_fetches_require_https_and_allowlisted_hosts(self):
        for url in (
            "http://api.github.com/repos/ehekufa/ZenOS/releases/latest",
            "https://github.com.example.invalid/repos/ehekufa/ZenOS/releases/latest",
        ):
            with self.subTest(url=url), self.assertRaises(updater.UpdateError):
                updater._open_github(url, timeout=1)
        with self.assertRaises(updater.UpdateError):
            updater._GitHubRedirect().redirect_request(
                None, None, 302, "Found", {}, "http://api.github.com/redirect-target"
            )

    def test_release_notes_are_short_plain_text(self):
        notes = updater.release_note_lines(
            "## Highlights\n- **New panel** with `updates`\n[Details](https://example.invalid)\n"
            "<script>bad()</script>\n- another"
        )
        self.assertEqual(notes[0], "Highlights")
        self.assertEqual(notes[1], "• New panel with updates")
        self.assertEqual(notes[2], "Details")
        self.assertNotIn("<script>", " ".join(notes))


class ReleaseCheckTests(unittest.TestCase):
    def test_background_check_reports_available_version_and_changelog(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = pathlib.Path(temp_dir)
            version_file = root / "version"
            version_file.write_text("0.1.0\n", encoding="utf-8")
            release = updater.Release(
                tag="v0.2.0",
                version="0.2.0",
                title="ZenOS 0.2.0",
                body="- Safer updates\n- Better LDE",
                url="https://github.com/ehekufa/ZenOS/releases/tag/v0.2.0",
            )
            manager = updater.SystemUpdater(
                version_file=version_file,
                helper_path=root / "c-os-update",
                status_file=root / "status.json",
                live_session=False,
                release_fetcher=lambda _repo: release,
            )

            started, _message = manager.start_check()
            self.assertTrue(started)
            manager.wait_for_worker(2)

            state = manager.snapshot()
            self.assertEqual(state["phase"], "available")
            self.assertEqual(state["current_version"], "0.1.0")
            self.assertEqual(state["latest_version"], "v0.2.0")
            self.assertEqual(state["notes"], ["• Safer updates", "• Better LDE"])
            self.assertFalse(state["can_install"])

    def test_no_release_is_reported_without_treating_it_as_an_error(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            manager = updater.SystemUpdater(
                version_file=pathlib.Path(temp_dir) / "version",
                live_session=False,
                release_fetcher=lambda _repo: None,
            )
            self.assertTrue(manager.start_check()[0])
            manager.wait_for_worker(2)
            self.assertEqual(manager.snapshot()["phase"], "no_release")

    def test_install_runs_off_thread_then_requests_soft_shell_restart(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = pathlib.Path(temp_dir)
            helper = root / "c-os-update"
            helper.touch()
            calls = []
            restarts = []
            release = updater.Release(
                tag="v0.2.0", version="0.2.0", title="ZenOS 0.2.0",
                body="- update", url="https://github.com/ehekufa/ZenOS/releases/tag/v0.2.0",
            )

            def runner(argv, timeout):
                calls.append((argv, timeout))
                return 0, "ok", ""

            manager = updater.SystemUpdater(
                version_file=root / "version",
                helper_path=helper,
                status_file=root / "status.json",
                live_session=False,
                release_fetcher=lambda _repo: release,
                command_runner=runner,
                restart_shell=lambda: restarts.append(True) or True,
            )
            with mock.patch("lde.system.updater.shutil.which", return_value="/usr/bin/doas"):
                manager.start_check()
                manager.wait_for_worker(2)
                self.assertEqual(manager.snapshot()["phase"], "available")
                self.assertTrue(manager.start_install()[0])
                manager.wait_for_worker(2)

            self.assertEqual(calls[0][0], ["doas", str(helper), "apply", "v0.2.0"])
            self.assertEqual(restarts, [True])
            self.assertEqual(manager.snapshot()["phase"], "restarting")
            self.assertIn("окна останутся открыты", manager.snapshot()["message"])

    def test_live_session_never_offers_system_update(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            manager = updater.SystemUpdater(
                version_file=pathlib.Path(temp_dir) / "version", live_session=True,
                release_fetcher=lambda _repo: None,
            )
            self.assertFalse(manager.start_check()[0])
            self.assertFalse(manager.snapshot()["can_install"])
            self.assertIn("live", manager.snapshot()["install_reason"].lower())


class ArchiveAndInstallTests(unittest.TestCase):
    def test_archive_extracts_only_allowlisted_files(self):
        payload = updater.extract_release_payload(release_archive())
        self.assertEqual(payload.version, "0.2.0")
        self.assertIn("usr/lib/lde/lde/system/updater.py", payload.files)
        self.assertIn("usr/local/sbin/c-os-update", payload.files)
        self.assertEqual(payload.defaults["etc/sway/config"], b"new sway config\n")
        self.assertNotIn("etc/passwd", payload.files)

    def test_archive_path_traversal_and_symlinks_are_rejected(self):
        for symlink in (False, True):
            with self.subTest(symlink=symlink):
                content = io.BytesIO()
                with tarfile.open(fileobj=content, mode="w:gz") as archive:
                    item = tarfile.TarInfo("root/../../etc/passwd")
                    if symlink:
                        item.type = tarfile.SYMTYPE
                        item.linkname = "../../etc/passwd"
                        archive.addfile(item)
                    else:
                        item.size = 1
                        archive.addfile(item, io.BytesIO(b"x"))
                with self.assertRaises(updater.UpdateError):
                    updater.extract_release_payload(content.getvalue())

    def test_updated_defaults_preserve_custom_sway_and_home_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = pathlib.Path(temp_dir)
            default_path = root / "etc/sway/config"
            baseline_path = root / "usr/share/zenos/update-defaults/etc/sway/config"
            default_path.parent.mkdir(parents=True)
            baseline_path.parent.mkdir(parents=True)
            default_path.write_bytes(b"old default\n")
            baseline_path.write_bytes(b"old default\n")

            custom_path = root / "etc/xdg/xdg-desktop-portal/sway-portals.conf"
            custom_path.parent.mkdir(parents=True)
            custom_path.write_bytes(b"custom portal choice\n")
            home_config = root / "home/alice/.config/lde/theme.json"
            home_config.parent.mkdir(parents=True)
            home_config.write_bytes(b"custom theme\n")
            home_sway = root / "home/alice/.config/sway/config"
            home_sway.parent.mkdir(parents=True)
            home_sway.write_bytes(b"custom sway config\n")
            bytecode = root / "usr/lib/lde/lde/system/__pycache__/updater.cpython-311.pyc"
            bytecode.parent.mkdir(parents=True)
            bytecode.write_bytes(b"stale bytecode")

            payload = updater.UpdatePayload(
                version="0.2.0",
                files={
                    "usr/share/zenos/version": (b"0.2.0\n", 0o644),
                    "usr/lib/lde/lde/system/updater.py": (b"new updater source\n", 0o644),
                },
                defaults={
                    "etc/sway/config": b"new default\n",
                    "etc/sway/lde-shortcuts.conf": b"new shortcuts\n",
                    "etc/xdg/xdg-desktop-portal/sway-portals.conf": b"new portals\n",
                },
            )
            conflicts = updater.install_update_payload(payload, root=root)

            self.assertEqual(default_path.read_bytes(), b"new default\n")
            self.assertEqual(custom_path.read_bytes(), b"custom portal choice\n")
            self.assertEqual(
                pathlib.Path(str(custom_path) + ".zenos-new-0.2.0").read_bytes(),
                b"new portals\n",
            )
            self.assertEqual(home_config.read_bytes(), b"custom theme\n")
            self.assertEqual(home_sway.read_bytes(), b"custom sway config\n")
            self.assertFalse(bytecode.exists(), "stale .pyc files must not shadow updated LDE source")
            self.assertIn("/etc/xdg/xdg-desktop-portal/sway-portals.conf.zenos-new-0.2.0", conflicts)
            self.assertEqual(baseline_path.read_bytes(), b"new default\n")
            self.assertEqual((root / "usr/share/zenos/version").read_text(), "0.2.0\n")

    def test_unknown_existing_config_is_preserved_and_gets_new_template(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = pathlib.Path(temp_dir)
            target = root / "etc/sway/config"
            target.parent.mkdir(parents=True)
            target.write_text("administrator config\n", encoding="utf-8")
            sidecar = updater._update_default_file(root, "etc/sway/config", b"new\n", "0.2.0")
            self.assertEqual(target.read_text(encoding="utf-8"), "administrator config\n")
            self.assertTrue(sidecar.endswith(".zenos-new-0.2.0"))

    def test_symlinked_system_config_is_never_followed_or_replaced(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = pathlib.Path(temp_dir)
            home_config = root / "home/alice/.config/sway/config"
            home_config.parent.mkdir(parents=True)
            home_config.write_text("user sway config\n", encoding="utf-8")
            target = root / "etc/sway/config"
            target.parent.mkdir(parents=True)
            target.symlink_to(home_config)

            sidecar = updater._update_default_file(root, "etc/sway/config", b"new default\n", "0.2.0")

            self.assertTrue(target.is_symlink())
            self.assertEqual(home_config.read_text(encoding="utf-8"), "user sway config\n")
            self.assertEqual((root / sidecar).read_text(encoding="utf-8"), "new default\n")

    def test_alpine_update_repository_excludes_only_the_pinned_glibc_source(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            repositories = pathlib.Path(temp_dir) / "repositories"
            original = (
                "https://dl-cdn.alpinelinux.org/alpine/v3.25/main\n"
                "https://dl-cdn.alpinelinux.org/alpine/v3.25/community\n"
                "file:///usr/share/zenos/glibc-apk\n"
            )
            repositories.write_text(original, encoding="utf-8")
            result = updater.alpine_repositories_without_pinned_glibc(repositories)
            self.assertEqual(len(result), 2)
            self.assertTrue(all("glibc-apk" not in item for item in result))
            self.assertEqual(repositories.read_text(encoding="utf-8"), original)

    def test_root_worker_updates_packages_and_files_without_glibc_repo(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = pathlib.Path(temp_dir)
            (root / "usr/share/zenos").mkdir(parents=True)
            (root / "usr/share/zenos/version").write_text("0.1.0\n", encoding="utf-8")
            (root / "etc/apk").mkdir(parents=True)
            (root / "etc/apk/repositories").write_text(
                "https://dl-cdn.alpinelinux.org/alpine/v3.25/main\n"
                "file:///usr/share/zenos/glibc-apk\n", encoding="utf-8"
            )
            (root / "sbin").mkdir()
            (root / "sbin/apk").touch()
            calls = []
            archive = release_archive("0.2.0")
            latest = updater.Release(
                tag="v0.2.0", version="0.2.0", title="ZenOS 0.2.0",
                body="release notes", url="https://github.com/ehekufa/ZenOS/releases/tag/v0.2.0",
            )

            def runner(argv, timeout):
                calls.append(argv)
                repo_file = pathlib.Path(argv[argv.index("--repositories-file") + 1])
                self.assertNotIn("glibc-apk", repo_file.read_text(encoding="utf-8"))
                return 0, "ok", ""

            with mock.patch("lde.system.updater.os.geteuid", return_value=0), \
                    mock.patch("lde.system.updater.os.chown"), \
                    mock.patch("lde.system.updater.os.fchown"), \
                    mock.patch.dict("os.environ", {"C_OS_LIVE_SESSION": "0"}):
                conflicts = updater.apply_release(
                    "v0.2.0",
                    root=root,
                    status_path=root / "run/zenos-update/status.json",
                    lock_path=root / "run/zenos-update.lock",
                    command_runner=runner,
                    release_fetcher=lambda _repo: latest,
                    archive_downloader=lambda _tag, _repo, progress: archive,
                )

            self.assertEqual(conflicts, [])
            self.assertEqual(len(calls), 2)
            self.assertIn("update", calls[0])
            self.assertIn("upgrade", calls[1])
            self.assertEqual((root / "usr/share/zenos/version").read_text(), "0.2.0\n")
            self.assertEqual(
                (root / "etc/sway/config").read_text(encoding="utf-8"),
                "new sway config\n",
            )
            self.assertIn(
                "file:///usr/share/zenos/glibc-apk",
                (root / "etc/apk/repositories").read_text(encoding="utf-8"),
            )
            status = json.loads((root / "run/zenos-update/status.json").read_text(encoding="utf-8"))
            self.assertEqual(status["phase"], "complete")


if __name__ == "__main__":
    unittest.main()
