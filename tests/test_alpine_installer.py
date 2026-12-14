import base64
import os
import re
import shlex
import subprocess
import sys
import tempfile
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
I18N_HELPER = ROOT / "tools/alpine/c-os-i18n"
ROOT_HELPER = ROOT / "tools/alpine/c-os-install-root"
BUILD = ROOT / "tools/alpine/build-image.sh"
BASE_SIZE_METER = ROOT / "tools/alpine/measure-base-size.py"
SMOKE = ROOT / "tools/alpine/qemu_smoke.py"


def package_text(name):
    text = PACKAGES_FILE.read_text()
    match = re.search(rf"^{name}=\"(.*?)\"$", text, re.MULTILINE | re.DOTALL)
    if match is None:
        raise AssertionError(f"{name} package list was not found")
    return match.group(1)


def package_set(name):
    return set(package_text(name).split())


class AlpineGraphicalInstallerTests(unittest.TestCase):
    def test_installer_i18n_helper_translates_dynamic_root_diagnostics(self):
        message = "disk installation failed (setup-disk exit code 9)"
        expected = {
            "ru": "Установка на диск завершилась с ошибкой (код завершения setup-disk: 9)",
            "es": "Falló la instalación en el disco (código de salida de setup-disk: 9)",
        }
        for language, translated in expected.items():
            with self.subTest(language=language):
                env = os.environ.copy()
                env["ZENOS_LANGUAGE"] = language
                result = subprocess.run(
                    [str(I18N_HELPER), message],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=True,
                )
                self.assertEqual(result.stdout.strip(), translated)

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
            "iproute2-minimal",
            "eudev",
            "eudev-openrc",
            "udev-init-scripts",
            "udev-init-scripts-openrc",
            "networkmanager",
            "networkmanager-openrc",
            "networkmanager-cli",
            "networkmanager-tui",
            "networkmanager-wifi",
            "wpa_supplicant",
            "wireless-regdb",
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
        self.assertNotIn("glibc", live_packages)

    def test_zenos_identity_is_used_by_live_and_installed_systems(self):
        profile = PROFILE.read_text()
        overlay = OVERLAY.read_text()
        helper = ROOT_HELPER.read_text()

        self.assertIn('title="ZenOS Linux"', profile)
        self.assertIn('image_name="zenos-alpine"', profile)
        self.assertIn('output_filename="zenos-alpine.iso"', profile)
        self.assertIn('hostname="zenos"', profile)
        self.assertIn('NAME="ZenOS"', overlay)
        self.assertIn('ID=alpine', overlay)
        self.assertIn('PRETTY_NAME="ZenOS Linux (Alpine Linux $ALPINE_VERSION)"', overlay)
        self.assertIn('GRUB_DISTRIBUTOR="ZenOS"', overlay)
        self.assertIn("/etc/os-release", helper)
        self.assertIn("/etc/default/grub", helper)
        self.assertIn("/etc/issue", helper)

    def test_overlay_installs_live_manifest_packages_at_boot(self):
        overlay = OVERLAY.read_text()
        self.assertIn('. "$REPO_ROOT/tools/alpine/c-os-packages.sh"', overlay)
        self.assertIn(
            'printf \'%s\\n\' $C_OS_LIVE_PACKAGES > "$tmp/etc/apk/world"',
            overlay,
        )
        live_packages = package_set("C_OS_LIVE_PACKAGES")
        for package in (
            "dbus", "foot", "seatd", "sway", "zenity", "networkmanager",
            "networkmanager-openrc", "networkmanager-tui", "networkmanager-wifi",
            "eudev", "eudev-openrc", "udev-init-scripts", "udev-init-scripts-openrc",
            "wpa_supplicant",
        ):
            self.assertIn(package, live_packages)
        self.assertIn("rc_add networkmanager default", overlay)
        self.assertIn("rc_add dbus default", overlay)
        self.assertIn("for service in devfs dmesg modloop udev udev-trigger udev-settle; do", overlay)
        self.assertIn("rc_add udev-postmount default", overlay)
        self.assertIn("Network Connections", overlay)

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

        self.assertIn('defaults/sway-config" \\\n    "$tmp/etc/sway/config"', overlay)
        sway_config = (ROOT / "tools/alpine/defaults/sway-config").read_text()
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
        self.assertIn("Установка ZenOS — LDE", installer)
        self.assertIn("оболочкой LDE", installer)
        self.assertIn("greetd", installer)
        self.assertIn("zenity --list --radiolist", installer)
        self.assertIn("zenity --forms", installer)
        self.assertIn("zenity --password", installer)
        self.assertIn('doas "$ROOT_HELPER" --preflight', installer)
        self.assertIn('doas "$ROOT_HELPER" --install "$CONFIG_FILE"', installer)
        self.assertIn('doas "$ROOT_HELPER" --reboot', installer)
        self.assertIn("Все данные на выбранном диске будут удалены", installer)
        self.assertIn('disk_warning=$(translate_text "Будет полностью очищен диск")', installer)
        self.assertIn('--text="$confirmation_text"', installer)
        self.assertLess(
            installer.index('disk_warning=$(translate_text "Будет полностью очищен диск")'),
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
        self.assertIn('--ok-label="$(translate_text "Отформатировать выбранный раздел")"', installer)
        self.assertIn('format_intro=$(translate_text "Будет отформатирован только Linux-раздел")', installer)
        self.assertIn('preserve_intro=$(translate_text "Без изменений останутся таблица разделов, остальные разделы, EFI System Partition")', installer)
        self.assertIn('"$format_intro" "$root_partition" "$format_note"', installer)
        self.assertIn('"$preserve_intro" "$esp_partition" "$preserve_note"', installer)
        self.assertIn("таблица разделов", installer)
        self.assertIn("EFI/Microsoft/Boot/bootmgfw.efi", installer)
        self.assertIn("EFI/BOOT/BOOTX64.EFI", installer)
        self.assertIn("Secure Boot", installer)
        self.assertLess(
            installer.index('--ok-label="$(translate_text "Отформатировать выбранный раздел")"'),
            installer.index('doas "$ROOT_HELPER" --install-dualboot "$CONFIG_FILE"'),
        )

    def test_setup_disk_defers_pinned_glibc_apks_until_after_base_install(self):
        helper = ROOT_HELPER.read_text()
        marker = "python3 - \"$ZENOS_SETUP_DISK\" <<'PY'\n"
        start = helper.index(marker) + len(marker)
        end = helper.index("\nPY\n    grep -Fq 'Defer pinned third-party glibc packages'", start)
        patch_script = helper[start:end]
        fixture = '''#!/bin/sh
install_mounted_root() {
    local pkgs="$(grep -h -v -w sfdisk "$mnt"/etc/apk/world \\
        "$mnt"/var/lib/apk/world 2>/dev/null)"
    apk add --root "$mnt" $pkgs
    local ret=$?
    cleanup_chroot_mounts "$mnt"
    return $ret
}

unmount_partitions() {
    :
}
'''
        with tempfile.TemporaryDirectory() as temp_dir:
            setup_disk = Path(temp_dir) / "setup-disk"
            setup_disk.write_text(fixture)
            subprocess.run(
                [sys.executable, "-c", patch_script, str(setup_disk)],
                check=True,
                capture_output=True,
                text=True,
            )
            patched = setup_disk.read_text()
            self.assertLess(
                patched.index("Defer pinned third-party glibc packages"),
                patched.index('local pkgs="$(grep -h -v -w sfdisk'),
            )
            self.assertLess(
                patched.index('cleanup_chroot_mounts "$mnt"'),
                patched.index('apk add --root "$mnt" --no-progress $repoflags $glibc_apks'),
            )
            self.assertIn('apk add --root "$mnt" --no-progress $repoflags $glibc_apks', patched)
            self.assertIn('"$mnt"/usr/share/zenos/glibc-apk/x86_64/', patched)
            self.assertIn(
                "echo 'file:///usr/share/zenos/glibc-apk' >> \"$mnt/etc/apk/repositories\"",
                patched,
            )
            self.assertIn('echo "$glibc_package" >> "$mnt/etc/apk/world.zenos"', patched)
            self.assertLess(
                patched.index('apk add --root "$mnt" --no-progress $repoflags $glibc_apks'),
                patched.index("echo 'file:///usr/share/zenos/glibc-apk'"),
            )
            subprocess.run(["sh", "-n", str(setup_disk)], check=True)

    def test_glibc_is_deferred_out_of_the_live_world_for_both_installer_modes(self):
        helper = ROOT_HELPER.read_text()
        self.assertNotIn("for package in $C_OS_GLIBC_PACKAGES", helper)
        self.assertIn("glibc is not part of the live apk world", helper.lower())

        full_disk = helper.split("install_system() {", 1)[1].split("\n}\n", 1)[0]
        dualboot = helper.split("install_dualboot_system() {", 1)[1].split(
            "\n}\n\nreboot_after_install()", 1
        )[0]
        for install_path in (full_disk, dualboot):
            self.assertLess(
                install_path.index("prepare_installed_system"),
                install_path.index("defer_glibc_for_setup_disk_overlay"),
            )
            self.assertLess(
                install_path.index("defer_glibc_for_setup_disk_overlay"),
                install_path.index("/bin/sh \"$ZENOS_SETUP_DISK\""),
            )

        defer = helper.split("defer_glibc_for_setup_disk_overlay() {", 1)[1].split("\n}\n", 1)[0]
        self.assertIn('awk -v package_list="$C_OS_GLIBC_PACKAGES"', defer)
        self.assertIn('file:///usr/share/zenos/glibc-apk', defer)

    def test_glibc_overlay_deferral_removes_only_glibc_world_entries_and_local_repo(self):
        helper = ROOT_HELPER.read_text()
        start = helper.index("defer_glibc_for_setup_disk_overlay() {")
        end = helper.index("\n}\n", start) + len("\n}")
        function = helper[start:end]

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            world = root / "world"
            repositories = root / "repositories"
            world.write_text(
                "alpine-base\n"
                "glibc\n"
                "glibc-bin=2.44-r0\n"
                "glibc-dev@testing\n"
                "glibc-i18n<2.44-r1\n"
                "glibc-compat\n"
                "musl\n"
            )
            repositories.write_text(
                "https://dl-cdn.alpinelinux.org/alpine/v3.25/main\n"
                "file:///usr/share/zenos/glibc-apk\n"
                "https://dl-cdn.alpinelinux.org/alpine/v3.25/community\n"
            )
            script = f"""#!/bin/sh
set -eu
BACKUP_DIR={shlex.quote(temp_dir)}
C_OS_GLIBC_PACKAGES='glibc glibc-bin glibc-dev glibc-i18n'
fail() {{ echo "$*" >&2; exit 1; }}
{function}
defer_glibc_for_setup_disk_overlay {shlex.quote(str(world))} {shlex.quote(str(repositories))}
"""
            subprocess.run(["sh", "-c", script], check=True, capture_output=True, text=True)
            self.assertEqual(world.read_text(), "alpine-base\nglibc-compat\nmusl\n")
            self.assertEqual(
                repositories.read_text(),
                "https://dl-cdn.alpinelinux.org/alpine/v3.25/main\n"
                "https://dl-cdn.alpinelinux.org/alpine/v3.25/community\n",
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
        self.assertIn('mkfs.ext4 -F -L ZENOS_ROOT "$install_root_partition"', dualboot)
        self.assertLess(dualboot.index("ensure_efi_variables_mounted"), dualboot.index("mkfs.ext4"))
        self.assertLess(dualboot.index("efibootmgr -v"), dualboot.index("mkfs.ext4"))
        self.assertIn("prepare_zenos_setup_disk", dualboot)
        self.assertIn('/bin/sh "$ZENOS_SETUP_DISK" -m sys -B none -k lts "$DUALBOOT_ROOT_MOUNT"', dualboot)
        self.assertIn("export C_OS_GLIBC_PACKAGES", helper)
        self.assertIn('local pkgs="$(grep -h -v -w sfdisk', helper)
        self.assertIn('apk add --root "$mnt" --no-progress $repoflags $glibc_apks', helper)
        self.assertIn('/usr/share/zenos/glibc-apk/x86_64/"$glibc_package"-2.44-r*.apk', helper)
        self.assertIn("vmlinuz-lts", dualboot)
        self.assertIn('sfdisk --dump "$install_disk"', dualboot)
        self.assertIn('blkid -p "$install_root_partition"', dualboot)
        self.assertIn('blkid -p "$install_esp_partition"', dualboot)
        self.assertIn("root_uuid=$(printf", dualboot)
        self.assertIn("sed -n", dualboot)
        sed_program = 's/.*UUID="\\([^"]*\\)".*/\\1/p'
        cases = [
            (
                '/dev/vda2: LABEL="ZENOS_ROOT" UUID="6bf716f7-8d92-4725-97e4-74c0ee241dd6" TYPE="ext4"',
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
        self.assertIn('EFI/ZenOS/grubx64.efi', dualboot)
        self.assertIn('ensure_efi_variables_mounted', dualboot)
        self.assertIn('mount -t efivarfs', helper)
        self.assertIn('insmod search_fs_uuid', dualboot)
        self.assertIn('search --no-floppy --fs-uuid --set=root $esp_uuid', dualboot)
        self.assertIn('chainloader /EFI/Microsoft/Boot/bootmgfw.efi', dualboot)
        self.assertIn("--bootloader-id=ZenOS --no-nvram", dualboot)
        self.assertIn(r"-L ZenOS -l '\EFI\ZenOS\grubx64.efi'", dualboot)
        self.assertIn('EFI/BOOT/BOOTX64.EFI', helper)
        self.assertIn("DUALBOOT_FALLBACK_HASH", helper)
        self.assertIn("verify_esp_integrity", dualboot)
        self.assertIn("Windows Boot Manager", dualboot)
        self.assertNotIn("ERASE_DISKS=", dualboot)
        self.assertNotIn("--removable", dualboot)
        self.assertNotIn('EFI/BOOT/BOOTX64.EFI"', dualboot)

    def test_build_and_install_preflight_share_all_package_sets(self):
        for variable in (
            "C_OS_LIVE_PACKAGES",
            "C_OS_DESKTOP_PACKAGES",
            "C_OS_GLIBC_PACKAGES",
            "C_OS_DISK_PACKAGES",
            "C_OS_DUALBOOT_PACKAGES",
            "C_OS_OPTIONAL_PACKAGES",
        ):
            self.assertNotIn(
                "#", package_text(variable),
                f"{variable} is word-split into apk args and cannot contain comments",
            )

        desktop_packages = package_set("C_OS_DESKTOP_PACKAGES")
        for package in (
            "py3-wayland",
            "py3-pillow",
            "font-dejavu",
            "sway",
            "eudev",
            "eudev-openrc",
            "udev-init-scripts",
            "udev-init-scripts-openrc",
            "networkmanager-openrc",
            "networkmanager-cli",
            "networkmanager-tui",
            "networkmanager-wifi",
            "wireless-regdb",
            "iw",
            "wpa_supplicant",
            "linux-firmware",
            "mesa-vulkan-ati",
            "mesa-vulkan-intel",
            "mesa-vulkan-nouveau",
            "mesa-vulkan-virtio",
            "greetd",
            "greetd-openrc",
            "greetd-agreety",
            "pam-rundir",
            "thunar",
            "mousepad",
            "xarchiver",
            "flatpak",
            "pipewire",
            "pipewire-alsa",
            "pipewire-pulse",
            "wireplumber",
            "xdg-desktop-portal",
            "xdg-desktop-portal-wlr",
            "xdg-desktop-portal-gtk",
            "grim",
            "slurp",
        ):
            self.assertIn(package, desktop_packages)
        self.assertNotIn("gcompat", desktop_packages)
        self.assertEqual(
            package_set("C_OS_GLIBC_PACKAGES"),
            {"glibc", "glibc-bin", "glibc-dev", "glibc-i18n"},
        )
        self.assertIn("linux-lts", package_set("C_OS_DISK_PACKAGES"))
        self.assertNotIn("iw", package_set("C_OS_OPTIONAL_PACKAGES"))
        self.assertNotIn("wpa_supplicant", package_set("C_OS_OPTIONAL_PACKAGES"))
        self.assertNotIn("firefox", desktop_packages)
        self.assertIn("firefox", package_set("C_OS_OPTIONAL_PACKAGES"))
        self.assertNotIn("obs-studio", package_set("C_OS_OPTIONAL_PACKAGES"))
        self.assertNotIn("steam", desktop_packages)
        self.assertNotIn("steam", package_set("C_OS_OPTIONAL_PACKAGES"))
        for package in ("plasma-desktop-meta", "sddm", "discover", "waybar", "wofi"):
            self.assertNotIn(package, desktop_packages)

        dualboot_packages = package_set("C_OS_DUALBOOT_PACKAGES")
        self.assertTrue({"blkid", "efibootmgr"}.issubset(dualboot_packages))

        build_script = BUILD.read_text()
        self.assertIn('. "$ROOT_DIR/tools/alpine/c-os-packages.sh"', build_script)
        self.assertIn("$C_OS_LIVE_PACKAGES $C_OS_DESKTOP_PACKAGES", build_script)
        self.assertIn("$C_OS_DISK_PACKAGES $C_OS_DUALBOOT_PACKAGES $C_OS_OPTIONAL_PACKAGES", build_script)
        self.assertIn('add \\\n    --simulate --no-progress $C_OS_LIVE_PACKAGES $C_OS_DESKTOP_PACKAGES', build_script)
        self.assertIn('C_OS_BASE_MAX_BYTES=${C_OS_BASE_MAX_BYTES:-2000000000}', build_script)
        self.assertIn('alpine-base $C_OS_DESKTOP_PACKAGES', build_script)
        self.assertIn('$C_OS_DISK_PACKAGES', build_script)
        self.assertIn('measure-base-size.py', build_script)
        self.assertIn('C_OS_BASE_MAX_BYTES', (ROOT / "Makefile").read_text())

        helper = ROOT_HELPER.read_text()
        self.assertIn('. "$PACKAGE_LIST"', helper)
        self.assertIn("apk add --simulate --no-progress $C_OS_DESKTOP_PACKAGES $disk_packages", helper)
        self.assertIn("apk add --simulate --no-progress $C_OS_GLIBC_PACKAGES", helper)
        self.assertIn("wayland-dev wayland-protocols", build_script)
        self.assertIn("for package in $C_OS_DESKTOP_PACKAGES", helper)
        self.assertIn("for glibc_package in $C_OS_GLIBC_PACKAGES", helper)
        self.assertNotIn("for package in $C_OS_GLIBC_PACKAGES", helper)
        self.assertIn("include_lbu_tree /usr/share/zenos/glibc-apk", helper)
        self.assertNotIn("plasma-desktop-meta", helper)

    def test_full_disk_setup_disk_uses_zenos_bootloader_identity(self):
        helper = ROOT_HELPER.read_text()
        install = helper.split("install_system() {", 1)[1].split(
            "\nhash_efi_microsoft_tree()", 1
        )[0]

        self.assertIn("prepare_zenos_setup_disk()", helper)
        self.assertIn("--bootloader-id=alpine", helper)
        self.assertIn("--bootloader-id=ZenOS", helper)
        self.assertIn("EFI/alpine", helper)
        self.assertIn("EFI/ZenOS", helper)
        self.assertIn('GRUB_DISTRIBUTOR="ZenOS"', helper)
        self.assertIn("menu title ZenOS Linux", helper)
        self.assertIn(
            'ERASE_DISKS="$install_disk" /bin/sh "$ZENOS_SETUP_DISK" -m sys -k lts "$install_disk"',
            install,
        )
        self.assertNotIn('ERASE_DISKS="$install_disk" setup-disk', install)

    def test_installed_system_boots_to_greetd_and_preserves_the_lde_runtime(self):
        helper = ROOT_HELPER.read_text()
        session = (ROOT / "tools/alpine/c-os-user-session").read_text()
        for service in ("dbus", "networkmanager", "seatd", "greetd"):
            self.assertIn(service, helper)
        self.assertIn('before greetd', helper)
        self.assertIn('command = "agreety --cmd /usr/local/sbin/c-os-user-session"', helper)
        self.assertIn("export XDG_CURRENT_DESKTOP=sway:LDE", session)
        self.assertIn("flatpak/exports/share", session)
        self.assertIn("exec dbus-run-session -- /usr/local/sbin/c-os-sway-session", session)
        session_services = (ROOT / "tools/alpine/c-os-sway-session").read_text()
        self.assertIn("start_daemon pipewire", session_services)
        self.assertIn("start_daemon wireplumber", session_services)
        self.assertIn("start_daemon pipewire-pulse", session_services)
        portal_config = "/etc/xdg/xdg-desktop-portal/sway-portals.conf"
        self.assertIn(portal_config, helper)
        self.assertIn("/usr/local/sbin/c-os-sway-session", helper)
        self.assertIn("include_lbu_tree /usr/lib/lde", helper)
        include_files = helper.split("include_lbu_files \\", 1)[1].split("\n    include_lbu_tree", 1)[0]
        self.assertIn("/usr/share/applications/zenos-network.desktop", include_files)
        self.assertIn("for group in wheel seat video audio input plugdev", helper)
        self.assertIn("include_lbu_tree \"$layer_protocol_dir\"", helper)
        self.assertIn("include_lbu_tree \"$xdg_shell_protocol_dir\"", helper)
        self.assertIn("/usr/local/bin/c-os-lde-session", helper)
        self.assertIn("/usr/local/sbin/c-os-user-session", helper)
        self.assertIn("/etc/sway/lde-shortcuts.conf", helper)
        self.assertIn(
            'ERASE_DISKS="$install_disk" /bin/sh "$ZENOS_SETUP_DISK" -m sys -k lts "$install_disk"',
            helper,
        )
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
            "C_OS_GLIBC_PACKAGES",
            "C_OS_DISK_PACKAGES",
            "C_OS_DUALBOOT_PACKAGES",
            "C_OS_OPTIONAL_PACKAGES",
        ):
            self.assertTrue(package_set(variable))


class AlpineBaseSizeMeterTests(unittest.TestCase):
    def test_meter_counts_payload_and_guard_band_and_enforces_limit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "root"
            root.mkdir()
            (root / "payload").write_bytes(b"12345")
            os.symlink("payload", root / "link")

            command = [
                sys.executable,
                str(BASE_SIZE_METER),
                "--root",
                str(root),
                "--guard-band-bytes",
                "11",
            ]
            passed = subprocess.run(
                [*command, "--limit-bytes", "23"],
                check=True,
                text=True,
                capture_output=True,
            )
            self.assertIn("12 package-tree bytes + 11 guard-band bytes = 23 bytes", passed.stdout)
            self.assertIn("ZenOS base size budget: passed", passed.stdout)

            rejected = subprocess.run(
                [*command, "--limit-bytes", "22"],
                text=True,
                capture_output=True,
            )
            self.assertEqual(rejected.returncode, 1)
            self.assertIn("estimate 23 exceeds the 22-byte limit", rejected.stderr)


if __name__ == "__main__":
    unittest.main()
