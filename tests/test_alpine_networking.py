import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def package_set(variable):
    manifest = (ROOT / "tools/alpine/c-os-packages.sh").read_text()
    match = re.search(
        rf'^{variable}="(.*?)"$', manifest, re.MULTILINE | re.DOTALL
    )
    if match is None:
        raise AssertionError(f"{variable} package list was not found")
    return set(match.group(1).split())


class AlpineNetworkingTests(unittest.TestCase):
    def test_live_image_uses_networkmanager_and_wifi_support(self):
        packages = package_set("C_OS_LIVE_PACKAGES")

        for package in (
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
            "iw",
        ):
            self.assertIn(package, packages)
        self.assertNotIn("dhcpcd", packages)
        self.assertNotIn("ifupdown-ng", packages)

        desktop_packages = package_set("C_OS_DESKTOP_PACKAGES")
        self.assertIn("eudev", desktop_packages)
        self.assertIn("eudev-openrc", desktop_packages)
        self.assertIn("udev-init-scripts", desktop_packages)
        self.assertIn("udev-init-scripts-openrc", desktop_packages)
        self.assertIn("networkmanager-wifi", desktop_packages)
        self.assertIn("wpa_supplicant", desktop_packages)

        profile = (ROOT / "tools/alpine/mkimg.zz_c_os.sh").read_text()
        self.assertIn('apks="$C_OS_LIVE_PACKAGES"', profile)
        self.assertIn('kernel_flavors="lts"', profile)
        self.assertIn('linux-$_f linux-firmware wireless-regdb', profile)

    def test_live_overlay_uses_eudev_for_networkmanager_device_discovery(self):
        overlay = (ROOT / "tools/alpine/genapkovl-cos.sh").read_text()

        self.assertIn("rc_add dbus default", overlay)
        self.assertIn("rc_add networkmanager default", overlay)
        self.assertIn("for service in devfs dmesg modloop udev udev-trigger udev-settle; do", overlay)
        self.assertIn("rc_add udev-postmount default", overlay)
        self.assertIn("rc_add c-os-network-status default", overlay)
        self.assertIn("rc-update delete mdev sysinit", overlay)
        self.assertIn("rc-update delete hwdrivers sysinit", overlay)
        inittab = overlay.split(
            'cat > "$tmp/etc/inittab" <<\'EOF\'\n', 1
        )[1].split("\nEOF\n", 1)[0]
        self.assertLess(
            inittab.index("rc-update delete mdev sysinit"),
            inittab.index("/sbin/openrc sysinit"),
        )
        self.assertIn("after networkmanager udev-postmount", overlay)
        self.assertIn("udev_info=", overlay)
        self.assertIn("plugins=keyfile,ifupdown", overlay)
        self.assertIn("managed=true", overlay)
        self.assertIn("match-device=type:ethernet", overlay)
        self.assertIn("match-device=type:wifi", overlay)
        self.assertIn("id=ZenOS Ethernet", overlay)
        self.assertIn("autoconnect=true", overlay)
        self.assertIn("method=auto", overlay)
        self.assertIn("C_OS_NETWORK_IPV4=", overlay)
        self.assertIn("nmcli -t -f STATE,CONNECTIVITY general", overlay)
        self.assertIn("nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status", overlay)
        self.assertIn("links=$links", overlay)
        self.assertIn("kernel_net=$kernel_net", overlay)
        self.assertNotIn("rc_add mdev sysinit", overlay)
        self.assertNotIn("rc_add hwdrivers sysinit", overlay)
        self.assertNotIn("c-os-networkmanager", overlay)
        self.assertNotIn('"$tmp/etc/network/interfaces"', overlay)

    def test_network_status_service_has_valid_shell_syntax(self):
        overlay = (ROOT / "tools/alpine/genapkovl-cos.sh").read_text()
        marker = "cat > \"$tmp/etc/init.d/c-os-network-status\" <<'EOF'\n"
        service = overlay.split(marker, 1)[1].split("\nEOF\n", 1)[0]

        subprocess.run(
            ["/bin/sh", "-n"],
            input=service,
            text=True,
            capture_output=True,
            check=True,
        )

    def test_network_settings_are_available_from_launcher_and_lde(self):
        launcher = (ROOT / "tools/alpine/c-os-launcher").read_text()
        overlay = (ROOT / "tools/alpine/genapkovl-cos.sh").read_text()
        helper = (ROOT / "tools/alpine/c-os-install-root").read_text()
        lde_actions = (ROOT / "vendor/LDE/lde/system/actions.py").read_text()
        lde_context = (ROOT / "vendor/LDE/lde/shell/context.py").read_text()

        self.assertIn("Configure Ethernet or Wi-Fi", launcher)
        self.assertIn("doas nmtui", launcher)
        self.assertIn("--configure-network", launcher)
        self.assertIn("Exec=foot -e doas nmtui", overlay)
        self.assertIn("permit nopass c-os-live cmd /usr/bin/nmtui", overlay)
        self.assertIn("Use nmtui to connect to Ethernet or Wi-Fi", helper)
        self.assertIn("/etc/NetworkManager/NetworkManager.conf", helper)
        self.assertIn("plugins=keyfile,ifupdown", helper)
        self.assertIn("managed=true", helper)
        self.assertIn("match-device=type:ethernet", helper)
        self.assertIn("match-device=type:wifi", helper)
        self.assertIn("/etc/NetworkManager/system-connections/zenos-wired.nmconnection", helper)
        self.assertIn("/etc/runlevels/sysinit/udev", helper)
        self.assertIn("/etc/runlevels/sysinit/udev-trigger", helper)
        self.assertIn("/etc/runlevels/sysinit/udev-settle", helper)
        self.assertIn("/etc/runlevels/default/udev-postmount", helper)
        self.assertIn("autoconnect=true", helper)
        self.assertIn("method=auto", helper)
        self.assertIn("/usr/share/applications/zenos-network.desktop", overlay)
        include_files = helper.split("include_lbu_files \\", 1)[1].split("\n    include_lbu_tree", 1)[0]
        self.assertIn("/usr/share/applications/zenos-network.desktop", include_files)
        self.assertIn("/etc/NetworkManager/NetworkManager.conf", include_files)
        self.assertIn("/etc/NetworkManager/system-connections/zenos-wired.nmconnection", include_files)
        self.assertIn("/etc/runlevels/sysinit/udev", include_files)
        self.assertIn("/etc/runlevels/sysinit/udev-trigger", include_files)
        self.assertIn("/etc/runlevels/sysinit/udev-settle", include_files)
        self.assertIn("/etc/runlevels/default/udev-postmount", include_files)
        self.assertNotIn("c-os-networkmanager", helper)
        self.assertNotIn("rc-service networking", helper)
        self.assertNotIn("ifupdown-ng", helper)
        self.assertIn("def open_network_settings(self)", lde_actions)
        self.assertIn('self.actions.open_network_settings()', lde_context)

    def test_qemu_smoke_requires_dhcp_after_networkmanager_boot(self):
        smoke_test = (ROOT / "tools/alpine/qemu_smoke.py").read_text()

        self.assertIn("C_OS_NETWORK_NO_IPV4", smoke_test)
        self.assertIn("C_OS_NETWORK_IPV4=", smoke_test)
        self.assertIn("NetworkManager status", smoke_test)
        self.assertIn("C_OS_GRAPHICS_MISSING=", smoke_test)
        self.assertIn("C_OS_GRAPHICS_READY", smoke_test)
        self.assertIn("C_OS_LDE_SESSION_READY", smoke_test)

    def test_local_apk_repository_root_does_not_duplicate_the_architecture(self):
        for relative_path in (
            "tools/alpine/c-os-launcher",
            "tools/alpine/c-os-app-center",
        ):
            with self.subTest(script=relative_path):
                script = (ROOT / relative_path).read_text()
                self.assertIn('"$mount/apks/$arch/APKINDEX.tar.gz"', script)
                self.assertIn("printf '%s\\n' \"$mount/apks\"", script)
                self.assertNotIn(
                    'printf \'%s\\n\' "$mount/apks/$arch"', script
                )


if __name__ == "__main__":
    unittest.main()
