import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "tools/alpine/mkimg.zz_c_os.sh"
OVERLAY = ROOT / "tools/alpine/genapkovl-cos.sh"
LAUNCHER = ROOT / "tools/alpine/c-os-launcher"
GUI_INSTALLER = ROOT / "tools/alpine/c-os-installer"
ROOT_HELPER = ROOT / "tools/alpine/c-os-install-root"
BUILD = ROOT / "tools/alpine/build-image.sh"


class AlpineGraphicalInstallerTests(unittest.TestCase):
    def test_live_image_contains_the_small_graphical_installer_stack(self):
        profile = PROFILE.read_text()
        match = re.search(r'\tapks="\n(.*?)\n\t"', profile, re.DOTALL)
        self.assertIsNotNone(match, "C_OS profile APK list was not found")
        packages = set(match.group(1).split())

        self.assertIn("alpine-conf", packages)
        self.assertIn("zenity", packages)
        self.assertIn("sway", packages)

        overlay = OVERLAY.read_text()
        self.assertIn("tty1::respawn:/sbin/getty -n -l /usr/local/sbin/c-os-live-session", overlay)
        self.assertIn("tools/alpine/c-os-live-session", overlay)
        self.assertIn("tools/alpine/c-os-live-kde", overlay)
        self.assertIn("c-os-launcher --live-desktop", (ROOT / "tools/alpine/c-os-live-session").read_text())
        self.assertIn("c-os-live-kde.conf", overlay)
        self.assertIn("c-os-installer.desktop", overlay)
        self.assertIn("c-os-installer.conf", overlay)
        self.assertIn("tools/alpine/c-os-installer", overlay)
        self.assertIn("tools/alpine/c-os-install-root", overlay)
        self.assertIn("permit nopass c-os-live cmd /usr/local/sbin/c-os-install-root", overlay)

    def test_small_iso_downloads_kde_before_opening_the_live_desktop(self):
        live_loader = (ROOT / "tools/alpine/c-os-live-kde").read_text()
        helper = ROOT_HELPER.read_text()
        launcher = LAUNCHER.read_text()
        live_session = (ROOT / "tools/alpine/c-os-live-session").read_text()

        self.assertIn('/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin', launcher)
        self.assertIn('/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin', live_session)
        self.assertIn("missing_graphics", launcher)
        self.assertIn("C_OS_GRAPHICS_MISSING=", launcher)
        self.assertIn("C_OS_GRAPHICS_READY", launcher)
        self.assertIn("C_OS_GRAPHICS_RENDERER_RETRY=software", launcher)
        self.assertIn("live_sway_error_details()", launcher)
        self.assertIn("live_sway_error_log_b64()", launcher)
        self.assertIn('sway_log="/run/c-os-live-sway-$renderer.log"', launcher)
        self.assertIn("install_packages $SWAY_PACKAGES", launcher)
        self.assertIn('mkdir -p /home "/home/$LIVE_INSTALL_USER"', launcher)
        self.assertIn('chmod 0755 / /bin /bin/ash /bin/busybox /usr /usr/bin /usr/local /usr/local/bin /home', launcher)
        self.assertIn('WLR_LIBINPUT_NO_DEVICES=1', launcher)
        self.assertIn('su -s /bin/ash "$LIVE_INSTALL_USER" -c "$command"', launcher)
        sway_packages = re.search(r'SWAY_PACKAGES="([^"]+)"', launcher)
        self.assertIsNotNone(sway_packages)
        self.assertIn("zenity", sway_packages.group(1).split())
        self.assertIn('doas "$ROOT_HELPER" --prepare-live-kde', live_loader)
        self.assertIn("zenity --progress --pulsate", live_loader)
        self.assertIn("swaymsg -t get_tree", live_loader)
        self.assertIn('attempts" -lt 60', live_loader)
        self.assertIn('progress-ui.log', live_loader)
        self.assertIn('WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-unset}', live_loader)
        self.assertIn("C_OS_KDE_DOWNLOAD_SESSION_READY", live_loader)
        self.assertIn("C_OS_KDE_DOWNLOAD_SCRIPT_STARTED", live_loader)
        self.assertIn("C_OS_GRAPHICS_ERROR=", live_loader)
        self.assertIn('doas "$ROOT_HELPER" --report-live-status "$@"', live_loader)
        self.assertIn("--report-live-status)", helper)
        self.assertIn("C_OS_KDE_DOWNLOAD_SESSION_READY", helper)
        self.assertIn("tr -cd '[:print:]'", helper)
        self.assertIn("swaymsg exit", live_loader)
        self.assertIn('Повторить загрузку', live_loader)
        self.assertIn('Открыть установщик', live_loader)
        self.assertIn("if [ \"${1:-}\" = --live-desktop ]", launcher)
        self.assertIn("apk add --no-progress $C_OS_DESKTOP_PACKAGES", helper)
        self.assertIn("[Autologin]", helper)
        self.assertIn("Session=$plasma_session", helper)
        self.assertIn("rc-service networking stop", helper)
        self.assertIn('for service in dbus elogind networkmanager sddm; do', helper)
        self.assertIn('rc-update add "$service" default', helper)
        self.assertLess(
            helper.index('rc-update add "$service" default'),
            helper.index('rc-service networking stop'),
        )
        self.assertIn("/run/c-os-live-kde-ready", helper)
        self.assertIn('if [ -L /etc/runlevels/default/networkmanager ]; then', helper)
        self.assertIn("rc-service networkmanager restart", helper)
        self.assertIn("NetworkManager has not obtained IPv4", helper)
        self.assertIn("configure_live_network()", helper)
        self.assertIn("--configure-network)", helper)
        self.assertIn("rc-service sddm start", launcher)
        self.assertIn('for service in elogind networkmanager; do', launcher)
        self.assertIn('rc-service "$service" start', launcher)
        self.assertIn("restore_live_wired_networking()", launcher)
        self.assertIn("Restoring wired networking and opening the graphical disk installer", launcher)

    def test_qemu_smoke_requires_the_visible_kde_download_session(self):
        smoke = (ROOT / "tools/alpine/qemu_smoke.py").read_text()

        self.assertIn("C_OS_KDE_DOWNLOAD_SESSION_READY", smoke)
        self.assertIn('"virtio"', smoke)
        self.assertIn("base64.b64decode", smoke)
        self.assertIn("C_OS_GRAPHICS_MISSING=", smoke)
        self.assertIn("C_OS_GRAPHICS_ERROR=", smoke)
        self.assertIn("C_OS_KDE_DOWNLOAD_SCRIPT_STARTED", smoke)
        self.assertIn("did not become visible", smoke)

    def test_launcher_offers_the_graphical_kde_install_before_legacy_setup(self):
        launcher = LAUNCHER.read_text()
        self.assertIn('install "Install C_OS with KDE (graphical installer)"', launcher)
        self.assertIn("install) start_graphical_installer", launcher)
        self.assertIn('sway_config=${2:-/etc/sway/c-os-installer.conf}', launcher)
        self.assertIn('exec sway -c \\"$sway_config\\"', launcher)
        self.assertIn('"$APP_INSTALLER"', launcher)

    def test_gui_wizard_uses_zenity_and_confirms_before_wiping_a_disk(self):
        installer = GUI_INSTALLER.read_text()
        self.assertIn("zenity --list --radiolist", installer)
        self.assertIn("zenity --forms", installer)
        self.assertIn("zenity --password", installer)
        self.assertIn("doas \"$ROOT_HELPER\" --preflight", installer)
        self.assertIn('doas "$ROOT_HELPER" --install "$CONFIG_FILE"', installer)
        self.assertIn('doas "$ROOT_HELPER" --reboot', installer)
        self.assertIn("Все данные на выбранном диске будут удалены", installer)
        self.assertLess(
            installer.index("--text=\"Будет полностью очищен диск"),
            installer.index('doas "$ROOT_HELPER" --install "$CONFIG_FILE"'),
        )
        self.assertNotIn("setup-alpine", installer)

    def test_kde_packages_and_apk_store_backend_are_preflighted(self):
        helper = ROOT_HELPER.read_text()
        package_match = re.search(r'C_OS_DESKTOP_PACKAGES="(.*?)"', helper, re.DOTALL)
        self.assertIsNotNone(package_match, "installer package list was not found")
        packages = set(package_match.group(1).split())
        for package in (
            "plasma-desktop-meta",
            "discover",
            "discover-backend-apk",
            "plasma-setup",
            "plasma-welcome",
            "networkmanager-openrc",
            "sddm-openrc",
            "firefox",
            "dolphin",
        ):
            self.assertIn(package, packages)

        build_script = BUILD.read_text()
        preflight = build_script.split("add --simulate --no-progress", 1)[1].split(
            "# Keep modloop", 1
        )[0]
        for package in packages:
            self.assertIn(package, preflight, f"{package} is missing from build preflight")
        for package in (
            "sfdisk",
            "e2fsprogs",
            "linux-virt",
            "syslinux",
            "grub-efi",
            "dosfstools",
        ):
            self.assertIn(package, build_script)
            self.assertIn(package, helper)
        self.assertIn('disk_packages="$disk_packages grub-efi dosfstools"', helper)
        self.assertIn('disk_packages="$disk_packages syslinux"', helper)
        self.assertIn("zenity", build_script)
        self.assertIn("apk add --simulate --no-progress", helper)
        self.assertIn("apk update --no-progress", helper)

    def test_disk_install_is_explicit_and_boots_into_kde_services(self):
        helper = ROOT_HELPER.read_text()
        self.assertIn('ERASE_DISKS="$install_disk" setup-disk -m sys "$install_disk"', helper)
        self.assertIn("permit persist :wheel", helper)
        for service in ("dbus", "elogind", "networkmanager", "sddm"):
            self.assertIn(service, helper)
        self.assertIn('ln -snf "/etc/init.d/$service"', helper)
        self.assertIn("discover-backend-apk", helper)
        self.assertIn("rm -f /etc/network/interfaces", helper)
        self.assertIn("etc/inittab", helper)
        self.assertIn("etc/sddm.conf.d/c-os-live.conf", helper)
        self.assertIn("/etc/sddm.conf.d/c-os-live.conf", helper)
        self.assertIn("/usr/local/bin/c-os-live-kde", helper)
        self.assertIn("/usr/local/sbin/c-os-live-session", helper)
        self.assertIn('s@^tty1::respawn:/sbin/getty -n -l /usr/local/sbin/c-os-live-session 38400 tty1$@tty1::respawn:/sbin/getty 38400 tty1@', helper)
        self.assertIn("remove_live_account", helper)
        self.assertLess(
            helper.index('rm -rf /home/c-os\n', helper.index('if [ "$install_user" = c-os ]')),
            helper.index('adduser -D -h "/home/$install_user"'),
        )
        self.assertNotIn("home/c-os-live", helper)
        self.assertIn('home_dir=/home/$install_user', helper)
        self.assertIn('find "$home_dir" \\( -type f -o -type l \\', helper)
        self.assertIn('before sddm', helper)
        self.assertIn('chown -R "\\$C_OS_HOME_UID:\\$C_OS_HOME_GID"', helper)
        self.assertIn("lbu include", helper)
        self.assertIn("etc/apk/protected_paths.d/lbu.list", helper)
        self.assertIn("if ! has_global_ipv4; then", helper)
        self.assertIn("rc-service networking restart", helper)
        self.assertLess(helper.index("preflight"), helper.index("setup-disk -m sys"))
        self.assertIn("SUCCESS_MARKER", helper)


if __name__ == "__main__":
    unittest.main()
