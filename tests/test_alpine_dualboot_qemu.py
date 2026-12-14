import io
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from tools.alpine.qemu_dualboot_smoke import (
    ESP_GUID,
    FALLBACK_SENTINEL,
    LINUX_GUID,
    TEST_INSTALLER,
    TEST_OPENRC,
    WINDOWS_SENTINEL,
    build_test_overlay,
    minimal_test_manifest,
)


class AlpineDualBootQemuTests(unittest.TestCase):
    def test_qemu_disk_uses_gpt_windows_esp_and_linux_partition_types(self):
        self.assertEqual(ESP_GUID, "c12a7328-f81f-11d2-ba4b-00a0c93ec93b")
        self.assertEqual(LINUX_GUID, "0fc63daf-8483-4772-8e79-3d69d8477de4")
        self.assertIn(b"WINDOWS BOOT MANAGER", WINDOWS_SENTINEL)
        self.assertIn(b"EFI FALLBACK", FALLBACK_SENTINEL)

    def test_qemu_host_inspection_reads_installed_files_with_privileged_cat(self):
        harness = (Path(__file__).parents[1] / "tools/alpine/qemu_dualboot_smoke.py").read_text()
        self.assertIn(
            'privileged_command([shutil.which("cat") or "cat", str(grub_cfg)])',
            harness,
        )
        self.assertIn(
            'privileged_command([shutil.which("cat") or "cat", str(fstab_path)])',
            harness,
        )

    def test_qemu_test_scripts_have_valid_shell_syntax_and_check_both_loaders(self):
        for script in (TEST_INSTALLER, TEST_OPENRC):
            subprocess.run(
                ["/bin/sh", "-n"],
                input=script,
                check=True,
                text=True,
                capture_output=True,
            )
        self.assertIn("--preflight-dualboot", TEST_INSTALLER)
        self.assertIn("apk add --no-progress efibootmgr", TEST_INSTALLER)
        self.assertIn("mount -t efivarfs", TEST_INSTALLER)
        self.assertIn("--install-dualboot", TEST_INSTALLER)
        self.assertIn("C_OS_DUALBOOT_TEST_PASS", TEST_INSTALLER)
        self.assertIn("C_OS_DUALBOOT_TEST_INSTALL_LOG_TAIL_BEGIN", TEST_INSTALLER)
        self.assertIn("tail -c 2500", TEST_INSTALLER)
        fail_test = TEST_INSTALLER.split("fail_test() {", 1)[1].split("\n}", 1)[0]
        self.assertLess(
            fail_test.index("C_OS_DUALBOOT_TEST_INSTALL_LOG_TAIL_END"),
            fail_test.index('serial "C_OS_DUALBOOT_TEST_FAIL=$reason"'),
        )
        self.assertIn("EFI/Microsoft/Boot/bootmgfw.efi", TEST_INSTALLER)
        self.assertIn("EFI/BOOT/BOOTX64.EFI", TEST_INSTALLER)
        self.assertIn("chainloader /EFI/Microsoft/Boot/bootmgfw.efi", TEST_INSTALLER)
        self.assertIn("efibootmgr", TEST_INSTALLER)
        self.assertIn(r"-l '\EFI\Microsoft\Boot\bootmgfw.efi'", TEST_INSTALLER)
        self.assertIn(r"grep -Fq '\EFI\ZenOS\grubx64.efi'", TEST_INSTALLER)
        self.assertIn("NAME=\"ZenOS\"", TEST_INSTALLER)
        self.assertIn("PRETTY_NAME=\"ZenOS Linux", TEST_INSTALLER)
        self.assertIn("GRUB_DISTRIBUTOR=\"ZenOS\"", TEST_INSTALLER)
        self.assertIn("missing_glibc_loader", TEST_INSTALLER)
        self.assertIn('[ -L "$ROOT_MOUNT/lib/ld-linux-x86-64.so.2" ]', TEST_INSTALLER)
        self.assertIn("missing_glibc_loader_payload", TEST_INSTALLER)
        self.assertIn("cannot_execute_glibc_loader", TEST_INSTALLER)
        self.assertIn("wrong_glibc_loader_version", TEST_INSTALLER)
        self.assertIn("missing_glibc_repository", TEST_INSTALLER)
        self.assertIn("glibc-dev", TEST_INSTALLER)
        self.assertIn("missing_installed_package_$package", TEST_INSTALLER)
        self.assertIn("glibc-dev-2.44-r*.apk", TEST_INSTALLER)
        self.assertIn("glibc-i18n", TEST_INSTALLER)
        self.assertIn("file:///usr/share/zenos/glibc-apk", TEST_INSTALLER)
        self.assertIn("missing_zenos_grub_menuentry", TEST_INSTALLER)
        self.assertIn("vmlinuz-lts", TEST_INSTALLER)
        self.assertIn("after networkmanager c-os-network-status", TEST_OPENRC)

    def test_test_manifest_avoids_downloading_the_full_desktop(self):
        manifest = (
            b'C_OS_DESKTOP_PACKAGES="\n'
            b'firefox thunar mousepad xarchiver\n'
            b'"\n'
            b'C_OS_DUALBOOT_PACKAGES="blkid efibootmgr"\n'
        )
        updated = minimal_test_manifest(manifest)
        self.assertIn(b"alpine-conf ca-certificates", updated)
        self.assertNotIn(b"firefox", updated)
        self.assertIn(b'C_OS_DUALBOOT_PACKAGES="blkid efibootmgr"', updated)

    def test_test_iso_overlay_adds_only_a_separate_qemu_boot_service(self):
        manifest = (
            'C_OS_DESKTOP_PACKAGES="\nfirefox thunar\n"\n'
            'C_OS_DUALBOOT_PACKAGES="blkid efibootmgr"\n'
        ).encode()
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "source.tar.gz"
            destination = Path(temp_dir) / "test.tar.gz"
            with tarfile.open(source, "w:gz") as archive:
                member = tarfile.TarInfo("./usr/local/lib/c-os-packages.sh")
                member.mode = 0o644
                member.size = len(manifest)
                archive.addfile(member, io.BytesIO(manifest))
                for name in (
                    "./etc/init.d",
                    "./etc/runlevels",
                    "./etc/runlevels/default",
                    "./usr/local/sbin",
                ):
                    directory = tarfile.TarInfo(name)
                    directory.type = tarfile.DIRTYPE
                    directory.mode = 0o755
                    archive.addfile(directory)

            build_test_overlay(source, destination)

            with tarfile.open(destination, "r:gz") as archive:
                names = {member.name.removeprefix("./"): member for member in archive.getmembers()}
                manifest_member = names["usr/local/lib/c-os-packages.sh"]
                updated_manifest = archive.extractfile(manifest_member).read()
                self.assertIn(b"alpine-conf ca-certificates", updated_manifest)
                self.assertNotIn(b"firefox", updated_manifest)
                self.assertIn("etc/init.d/c-os-qemu-dualboot-test", names)
                self.assertIn("usr/local/sbin/c-os-qemu-dualboot-test", names)
                link = names["etc/runlevels/default/c-os-qemu-dualboot-test"]
                self.assertEqual(link.type, tarfile.SYMTYPE)
                self.assertEqual(link.linkname, "/etc/init.d/c-os-qemu-dualboot-test")
                helper = archive.extractfile(names["usr/local/sbin/c-os-qemu-dualboot-test"]).read()
                self.assertIn(b"--install-dualboot", helper)


if __name__ == "__main__":
    unittest.main()
