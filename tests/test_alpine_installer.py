import base64
import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "tools/alpine/mkimg.zz_c_os.sh"
PACKAGES_FILE = ROOT / "tools/alpine/c-os-packages.sh"
OVERLAY = ROOT / "tools/alpine/genapkovl-cos.sh"
LAUNCHER = ROOT / "tools/alpine/c-os-launcher"
LIVE_SESSION = ROOT / "tools/alpine/c-os-live-session"
LDE_SESSION = ROOT / "tools/alpine/c-os-lde-session"
GUI_INSTALLER = ROOT / "tools/alpine/c-os-installer"
ROOT_HELPER = ROOT / "tools/alpine/c-os-install-root"
BUILD = ROOT / "tools/alpine/build-image.sh"
SMOKE = ROOT / "tools/alpine/qemu_smoke.py"


def package_set(name):
    text = PACKAGES_FILE.read_text()
    match = re.search(rf"^{name}=\"(.*?)\"$", text, re.MULTILINE | re.DOTALL)
    if match is None:
        raise AssertionError(f"{name} package list was not found")
    return set(match.group(1).split())


class AlpineGraphicalInstallerTests(unittest.TestCase):
    def test_qemu_smoke_decodes_separate_guest_log_marker(self):
        from tools.alpine.qemu_smoke import decode_guest_diagnostics

        error = b"C_OS_GRAPHICS_ERROR=LDE_session_not_ready details=exit=143"
        guest_log = b"RuntimeError: Wayland compositor connection failed"
        serial = (
            error
            + b"\nC_OS_LDE_LOG_B64="
            + base64.b64encode(guest_log)
            + b"\n"
        )

        error_text, decoded_log = decode_guest_diagnostics(serial, error)

        self.assertEqual(error_text, error.decode())
        self.assertEqual(decoded_log, guest_log.decode())

    def test_live_image_uses_the_shared_lde_package_manifest(self):
        profile = PROFILE.read_text()
        self.assertIn('. "$C_OS_REPO_ROOT/tools/alpine/c-os-packages.sh"', profile)
        self.assertIn('apks="$C_OS_LIVE_PACKAGES"', profile)

        live_packages = package_set("C_OS_LIVE_PACKAGES")
        for package in (
            "alpine-conf",
            "blkid",
            "dhcpcd",
            "ifupdown-ng",
            "iproute2-minimal",
            "zenity",
            "foot",
            "sway",
            "seatd",
            "py3-wayland",
            "py3-pillow",
            "font-dejavu",
        ):
            self.assertIn(package, live_packages)
        self.assertNotIn("waybar", live_packages)
        self.assertNotIn("wofi", live_packages)

    def test_overlay_installs_live_manifest_packages_at_boot(self):
        overlay = OVERLAY.read_text()
        self.assertIn('. "$REPO_ROOT/tools/alpine/c-os-packages.sh"', overlay)
        self.assertIn(
            'printf \'%s\\n\' $C_OS_LIVE_PACKAGES > "$tmp/etc/apk/world"',
            overlay,
        )
        live_packages = package_set("C_OS_LIVE_PACKAGES")
        for package in ("dbus", "foot", "seatd", "sway", "zenity"):
            self.assertIn(package, live_packages)

    def test_overlay_installs_existing_lde_and_generates_layer_shell_binding(self):
        overlay = OVERLAY.read_text()
        self.assertIn('sh "$REPO_ROOT/vendor/LDE/install.sh"', overlay)
        self.assertIn("python3 -m lde.cli --shortcuts", overlay)
        self.assertIn("wayland.xml", overlay)
        self.assertIn("stable/xdg-shell/xdg-shell.xml", overlay)
        self.assertIn('"$wayland_xml" "$xdg_shell_xml"', overlay)
        self.assertIn('"$REPO_ROOT/tools/alpine/vendor/wlr-layer-shell-unstable-v1.xml"', overlay)
        self.assertIn("python3 -m pywayland.scanner", overlay)
        self.assertIn("from pywayland.protocol.xdg_shell import XdgPopup", overlay)
        self.assertIn('"$protocol_stage_dir/xdg_shell"', overlay)
        self.assertIn("PYWAYLAND_PROTOCOL_STAGE", overlay)
        self.assertIn('rm -rf "$protocol_stage"', overlay)
        self.assertIn("ZwlrLayerShellV1", overlay)
        self.assertIn("ZwlrLayerSurfaceV1", overlay)
        self.assertIn('PYTHONPATH="$tmp/usr/lib/lde:$protocol_stage"', overlay)
        self.assertIn('assert _layer_value("top")', overlay)
        self.assertIn('assert _keyboard_interactivity_value(True) == 2', overlay)
        self.assertIn('assert _anchor_values()["all"] == 15', overlay)
        self.assertIn("c-os-lde-session", overlay)
        self.assertIn("c-os-user-session", overlay)
        self.assertNotIn("c-os-live-kde", overlay)
        self.assertNotIn("C_OS_KDE", overlay)

        sway_config = overlay.split("cat > \"$tmp/etc/sway/config\" <<'EOF'\n", 1)[1].split("\nEOF", 1)[0]
        self.assertIn("exec /usr/local/bin/c-os-lde-session", sway_config)
        self.assertIn("lde-shortcuts.conf", sway_config)
        self.assertNotIn("exec_always waybar", sway_config)
        self.assertNotIn("wofi --show", sway_config)

    def test_live_boot_runs_lde_instead_of_downloading_a_second_desktop(self):
        launcher = LAUNCHER.read_text()
        live_session = LIVE_SESSION.read_text()
        lde_session = LDE_SESSION.read_text()
        helper = ROOT_HELPER.read_text()

        self.assertIn("c-os-launcher --live-desktop", live_session)
        self.assertIn("lde-shell --doctor", launcher)
        self.assertIn("dbus-run-session sway --config", launcher)
        self.assertIn("WLR_RENDERER=pixman", launcher)
        self.assertIn("C_OS_LIVE_SESSION=1", launcher)
        self.assertIn("C_OS_GRAPHICS_READY", launcher)
        self.assertIn("C_OS_GRAPHICS_RENDERER_RETRY=software", launcher)
        self.assertIn("C_OS_LDE_SESSION_STARTED", lde_session)
        self.assertIn("C_OS_LDE_SESSION_READY", lde_session)
        self.assertIn("lde-control.sock", lde_session)
        self.assertIn("LDE_LOG=$runtime_dir/c-os-lde-session.log", lde_session)
        self.assertNotIn("LDE_LOG=/run/c-os-lde-session.log", lde_session)
        self.assertIn("LOG_B64=", lde_session)
        self.assertIn("C_OS_LDE_SESSION_READY", helper)
        self.assertIn("C_OS_LDE_LOG_B64=", helper)
        self.assertIn('doas "$ROOT_HELPER" --setup-alpine', launcher)
        self.assertIn("run_advanced_setup()", helper)
        self.assertIn("exec /usr/sbin/setup-alpine", helper)
        self.assertIn("[ -x /usr/sbin/setup-disk ]", helper)
        self.assertNotIn("KDE", launcher)
        self.assertNotIn("C_OS_KDE", helper)

    def test_qemu_smoke_waits_for_the_lde_session_marker(self):
        smoke = SMOKE.read_text()
        self.assertIn("C_OS_LDE_SESSION_READY", smoke)
        self.assertIn("C_OS_LDE_SESSION_STARTED", smoke)
        self.assertIn("Wayland control socket", smoke)
        self.assertIn("C_OS_GRAPHICS_MISSING=", smoke)
        self.assertIn("C_OS_GRAPHICS_ERROR=", smoke)
        self.assertIn("C_OS_LDE_LOG_B64=", smoke)
        self.assertIn("base64.b64decode", smoke)
        self.assertIn("validate=True", smoke)
        self.assertIn("guest log:", smoke)
        self.assertNotIn("C_OS_KDE", smoke)
        self.assertNotIn("KDE download", smoke)

    def test_gui_installer_describes_lde_and_confirms_before_erasing(self):
        installer = GUI_INSTALLER.read_text()
        self.assertIn("Установка C_OS — LDE", installer)
        self.assertIn("оболочкой LDE", installer)
        self.assertIn("greetd", installer)
        self.assertIn("zenity --list --radiolist", installer)
        self.assertIn("zenity --forms", installer)
        self.assertIn("zenity --password", installer)
        self.assertIn('doas "$ROOT_HELPER" --preflight', installer)
        self.assertIn('doas "$ROOT_HELPER" --install "$CONFIG_FILE"', installer)
        self.assertIn('doas "$ROOT_HELPER" --reboot', installer)
        self.assertIn("Все данные на выбранном диске будут удалены", installer)
        self.assertLess(
            installer.index("--text=\"Будет полностью очищен диск"),
            installer.index('doas "$ROOT_HELPER" --install "$CONFIG_FILE"'),
        )
        self.assertNotIn("KDE", installer)
        self.assertNotIn("setup-alpine", installer)

    def test_dualboot_gui_requires_a_prepared_linux_partition_and_explicit_confirmation(self):
        installer = GUI_INSTALLER.read_text()
        self.assertIn('dualboot)', installer)
        self.assertIn("select_dualboot_root", installer)
        self.assertIn("select_dualboot_esp", installer)
        self.assertIn('doas "$ROOT_HELPER" --preflight-dualboot', installer)
        self.assertIn('doas "$ROOT_HELPER" --install-dualboot "$CONFIG_FILE"', installer)
        self.assertIn("--ok-label=\"Отформатировать выбранный раздел\"", installer)
        self.assertIn("Будет отформатирован только Linux-раздел $root_partition", installer)
        self.assertIn("таблица разделов", installer)
        self.assertIn("EFI System Partition $esp_partition", installer)
        self.assertIn("EFI/Microsoft/Boot/bootmgfw.efi", installer)
        self.assertIn("EFI/BOOT/BOOTX64.EFI", installer)
        self.assertIn("Secure Boot", installer)
        self.assertLess(
            installer.index("--ok-label=\"Отформатировать выбранный раздел\""),
            installer.index('doas "$ROOT_HELPER" --install-dualboot "$CONFIG_FILE"'),
        )

    def test_dualboot_helper_formats_only_the_root_partition_and_keeps_windows_boot_paths(self):
        helper = ROOT_HELPER.read_text()
        dualboot = helper.split("install_dualboot_system() {", 1)[1].split(
            "\n}\n\nreboot_after_install()", 1
        )[0]
        self.assertIn("is_eligible_dualboot_root_partition", helper)
        self.assertIn("0fc63daf-8483-4772-8e79-3d69d8477de4", helper)
        self.assertIn("c12a7328-f81f-11d2-ba4b-00a0c93ec93b", helper)
        self.assertIn("[ \"$(partition_size_mib \"$partition\")\" -ge 12288 ]", helper)
        self.assertIn('mkfs.ext4 -F -L C_OS_ROOT "$install_root_partition"', dualboot)
        self.assertLess(dualboot.index("ensure_efi_variables_mounted"), dualboot.index("mkfs.ext4"))
        self.assertLess(dualboot.index("efibootmgr -v"), dualboot.index("mkfs.ext4"))
        self.assertIn('setup-disk -m sys -B none "$DUALBOOT_ROOT_MOUNT"', dualboot)
        self.assertIn('sfdisk --dump "$install_disk"', dualboot)
        self.assertIn('blkid -p "$install_root_partition"', dualboot)
        self.assertIn('blkid -p "$install_esp_partition"', dualboot)
        self.assertIn("root_uuid=$(printf", dualboot)
        self.assertIn("sed -n", dualboot)
        sed_program = 's/.*UUID="\\([^"]*\\)".*/\\1/p'
        cases = [
            (
                '/dev/vda2: LABEL="C_OS_ROOT" UUID="6bf716f7-8d92-4725-97e4-74c0ee241dd6" TYPE="ext4"',
                '6bf716f7-8d92-4725-97e4-74c0ee241dd6',
            ),
            ('/dev/vda1: UUID="B3B6-0940" TYPE="vfat"', 'B3B6-0940'),
        ]
        for metadata, expected_uuid in cases:
            result = subprocess.run(
                ["sed", "-n", sed_program],
                input=metadata,
                check=True,
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.stdout.strip(), expected_uuid)
        self.assertIn('root=\'$root_uuid\', EFI=\'$esp_uuid\'', dualboot)
        self.assertIn('EFI/Microsoft/Boot/bootmgfw.efi', helper)
        self.assertIn('EFI/C_OS/grubx64.efi', dualboot)
        self.assertIn('ensure_efi_variables_mounted', dualboot)
        self.assertIn('mount -t efivarfs', helper)
        self.assertIn('insmod search_fs_uuid', dualboot)
        self.assertIn('search --no-floppy --fs-uuid --set=root $esp_uuid', dualboot)
        self.assertIn('chainloader /EFI/Microsoft/Boot/bootmgfw.efi', dualboot)
        self.assertIn("--bootloader-id=C_OS --no-nvram", dualboot)
        self.assertIn(r"-L C_OS -l '\EFI\C_OS\grubx64.efi'", dualboot)
        self.assertIn('EFI/BOOT/BOOTX64.EFI', helper)
        self.assertIn("DUALBOOT_FALLBACK_HASH", helper)
        self.assertIn("verify_esp_integrity", dualboot)
        self.assertIn("Windows Boot Manager", dualboot)
        self.assertNotIn("ERASE_DISKS=", dualboot)
        self.assertNotIn("--removable", dualboot)
        self.assertNotIn('EFI/BOOT/BOOTX64.EFI"', dualboot)

    def test_build_and_install_preflight_share_all_package_sets(self):
        desktop_packages = package_set("C_OS_DESKTOP_PACKAGES")
        for package in (
            "py3-wayland",
            "py3-pillow",
            "font-dejavu",
            "sway",
            "networkmanager-openrc",
            "greetd",
            "greetd-openrc",
            "greetd-agreety",
            "pam-rundir",
            "firefox",
            "thunar",
            "mousepad",
            "xarchiver",
        ):
            self.assertIn(package, desktop_packages)
        for package in ("plasma-desktop-meta", "sddm", "discover", "waybar", "wofi"):
            self.assertNotIn(package, desktop_packages)

        dualboot_packages = package_set("C_OS_DUALBOOT_PACKAGES")
        self.assertTrue({"blkid", "efibootmgr"}.issubset(dualboot_packages))

        build_script = BUILD.read_text()
        self.assertIn('. "$ROOT_DIR/tools/alpine/c-os-packages.sh"', build_script)
        self.assertIn("$C_OS_LIVE_PACKAGES $C_OS_DESKTOP_PACKAGES", build_script)
        self.assertIn("$C_OS_DISK_PACKAGES $C_OS_DUALBOOT_PACKAGES $C_OS_OPTIONAL_PACKAGES", build_script)
        self.assertIn('add \\\n    --simulate --no-progress $C_OS_LIVE_PACKAGES $C_OS_DESKTOP_PACKAGES', build_script)

        helper = ROOT_HELPER.read_text()
        self.assertIn('. "$PACKAGE_LIST"', helper)
        self.assertIn("apk add --simulate --no-progress $C_OS_DESKTOP_PACKAGES $disk_packages", helper)
        self.assertIn("wayland-dev wayland-protocols", build_script)
        self.assertIn("for package in $C_OS_DESKTOP_PACKAGES", helper)
        self.assertNotIn("plasma-desktop-meta", helper)

    def test_installed_system_boots_to_greetd_and_preserves_the_lde_runtime(self):
        helper = ROOT_HELPER.read_text()
        session = (ROOT / "tools/alpine/c-os-user-session").read_text()
        for service in ("dbus", "networkmanager", "seatd", "greetd"):
            self.assertIn(service, helper)
        self.assertIn('before greetd', helper)
        self.assertIn('command = "agreety --cmd /usr/local/sbin/c-os-user-session"', helper)
        self.assertIn('exec dbus-run-session sway --config /etc/sway/config', session)
        self.assertIn("include_lbu_tree /usr/lib/lde", helper)
        self.assertIn("include_lbu_tree \"$layer_protocol_dir\"", helper)
        self.assertIn("include_lbu_tree \"$xdg_shell_protocol_dir\"", helper)
        self.assertIn("/usr/local/bin/c-os-lde-session", helper)
        self.assertIn("/usr/local/sbin/c-os-user-session", helper)
        self.assertIn("/etc/sway/lde-shortcuts.conf", helper)
        self.assertIn("ERASE_DISKS=\"$install_disk\" setup-disk -m sys \"$install_disk\"", helper)
        self.assertNotIn("sddm", helper)
        self.assertNotIn("KDE", helper)
        self.assertNotIn("rm -rf /etc/sway", helper)

    def test_installer_package_manifest_is_valid_shell_assignments(self):
        subprocess.run(
            ["/bin/sh", "-n", str(PACKAGES_FILE)],
            check=True,
            text=True,
            capture_output=True,
        )
        for variable in (
            "C_OS_LIVE_PACKAGES",
            "C_OS_DESKTOP_PACKAGES",
            "C_OS_DISK_PACKAGES",
            "C_OS_DUALBOOT_PACKAGES",
            "C_OS_OPTIONAL_PACKAGES",
        ):
            self.assertTrue(package_set(variable))


if __name__ == "__main__":
    unittest.main()
