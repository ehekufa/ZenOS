import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def live_packages():
    manifest = (ROOT / "tools/alpine/c-os-packages.sh").read_text()
    match = re.search(
        r'^C_OS_LIVE_PACKAGES="(.*?)"$', manifest, re.MULTILINE | re.DOTALL
    )
    if match is None:
        raise AssertionError("C_OS_LIVE_PACKAGES was not found")
    return set(match.group(1).split())


class AlpineNetworkingTests(unittest.TestCase):
    def test_live_image_keeps_a_real_dhcp_stack(self):
        packages = live_packages()

        self.assertIn("ifupdown-ng", packages)
        self.assertIn("iproute2-minimal", packages)
        self.assertIn("dhcpcd", packages)
        # network-extras pulls vlan, which conflicts with Alpine's preferred
        # ifupdown-ng provider required by OpenRC's networking service.
        self.assertNotIn("network-extras", packages)

        profile = (ROOT / "tools/alpine/mkimg.zz_c_os.sh").read_text()
        self.assertIn('apks="$C_OS_LIVE_PACKAGES"', profile)

    def test_live_overlay_enables_dhcp_for_the_virtual_ethernet_interface(self):
        overlay = (ROOT / "tools/alpine/genapkovl-cos.sh").read_text()

        self.assertIn("auto eth0", overlay)
        self.assertIn("iface eth0 inet dhcp", overlay)
        self.assertIn("rc_add networking default", overlay)
        self.assertIn("rc_add c-os-network-status default", overlay)
        self.assertIn("C_OS_NETWORK_IPV4=", overlay)

    def test_qemu_smoke_requires_the_guest_to_receive_a_dhcp_lease(self):
        smoke_test = (ROOT / "tools/alpine/qemu_smoke.py").read_text()

        self.assertIn("C_OS_NETWORK_NO_IPV4", smoke_test)
        self.assertIn("C_OS_NETWORK_IPV4=", smoke_test)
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

    def test_launcher_reports_dhcp_without_restarting_a_live_connection(self):
        launcher = (ROOT / "tools/alpine/c-os-launcher").read_text()

        self.assertIn("current_ipv4_addresses()", launcher)
        self.assertIn("ip -o -4 addr show scope global", launcher)
        self.assertIn("Не удалось получить IPv4-адрес", launcher)
        self.assertIn('doas "$ROOT_HELPER" --configure-network', launcher)
        self.assertNotIn("Wired DHCP was requested", launcher)
        self.assertNotIn("rc-service dhcpcd restart", launcher)
        network_config = launcher.split("configure_network() {", 1)[1].split(
            "run_system_setup() {", 1
        )[0]
        self.assertLess(
            network_config.index("addresses=$(current_ipv4_addresses || true)"),
            network_config.index("--configure-network"),
        )


if __name__ == "__main__":
    unittest.main()
