"""Static integration checks for ZenOS's GitHub release updater."""

import pathlib
import re
import subprocess
import sys
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "tools/alpine/genapkovl-cos.sh"
INSTALLER = ROOT / "tools/alpine/c-os-install-root"
UPDATER = ROOT / "tools/alpine/c-os-update"
VERSION = ROOT / "tools/alpine/zenos-version"
DEFAULTS = ROOT / "tools/alpine/defaults"
WORKFLOW = ROOT / ".github/workflows/release.yml"


class AlpineUpdaterIntegrationTests(unittest.TestCase):
    def test_updater_helper_and_version_are_installed_and_persisted(self):
        overlay = OVERLAY.read_text(encoding="utf-8")
        installer = INSTALLER.read_text(encoding="utf-8")
        helper = UPDATER.read_text(encoding="utf-8")

        self.assertTrue(re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\n", VERSION.read_text()))
        self.assertIn('install -m 0755 "$REPO_ROOT/tools/alpine/c-os-update"', overlay)
        self.assertIn('install -m 0644 "$REPO_ROOT/tools/alpine/zenos-version"', overlay)
        self.assertIn("usr/local/sbin/c-os-update", installer)
        self.assertIn("/usr/local/sbin/c-os-update", installer)
        self.assertIn("permit nopass :wheel cmd /usr/local/sbin/c-os-update", installer)
        self.assertIn("include_lbu_tree /usr/share/zenos/update-defaults", installer)
        self.assertIn("/usr/share/zenos/version", installer)
        self.assertIn('from lde.system.updater import helper_main', helper)

    def test_shipped_sway_defaults_are_versioned_for_safe_merging(self):
        overlay = OVERLAY.read_text(encoding="utf-8")
        installer = INSTALLER.read_text(encoding="utf-8")
        updater = (ROOT / "vendor/LDE/lde/system/updater.py").read_text(encoding="utf-8")

        for filename in ("sway-config", "sway-shortcuts.conf", "sway-portals.conf"):
            self.assertTrue((DEFAULTS / filename).is_file())
        self.assertIn("update-defaults/etc/sway/config", overlay)
        self.assertIn("update-defaults/etc/sway/lde-shortcuts.conf", overlay)
        self.assertIn("update-defaults/etc/xdg/xdg-desktop-portal/sway-portals.conf", overlay)
        self.assertIn("include_lbu_tree /usr/share/zenos/update-defaults", installer)
        self.assertIn("_update_default_file", updater)
        self.assertIn(".zenos-new-", updater)
        self.assertIn("$HOME/.config", updater)
        self.assertIn("home/alice/.config", (ROOT / "vendor/LDE/tests/test_lde_updater.py").read_text())

    def test_default_shortcuts_match_the_lDE_generated_binding_list(self):
        env = {
            "PATH": "/usr/bin:/bin",
            "PYTHONPATH": str(ROOT / "vendor/LDE"),
        }
        generated = subprocess.run(
            [sys.executable, "-m", "lde.cli", "--shortcuts"],
            cwd=ROOT,
            env=env,
            text=True,
            capture_output=True,
            check=True,
        ).stdout
        shipped = (DEFAULTS / "sway-shortcuts.conf").read_text(encoding="utf-8")
        self.assertEqual(shipped, generated)

    def test_release_workflow_publishes_tagged_stable_release_notes(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn('tags:', workflow)
        self.assertIn('"v*"', workflow)
        self.assertIn("contents: write", workflow)
        self.assertIn("tools/alpine/zenos-version", workflow)
        self.assertIn("--generate-notes", workflow)
        self.assertIn("gh release create", workflow)

    def test_helper_cli_is_fixed_to_release_apply_command(self):
        helper = UPDATER.read_text(encoding="utf-8")
        module = (ROOT / "vendor/LDE/lde/system/updater.py").read_text(encoding="utf-8")
        self.assertIn('args[0] != "apply"', module)
        self.assertIn("apply_release(args[1])", module)
        self.assertNotIn("eval ", helper)
        self.assertNotIn("shell=True", module)
        self.assertIn("/etc/apk/repositories", module)
        self.assertIn("GLIBC_REPOSITORY", module)


if __name__ == "__main__":
    unittest.main()
