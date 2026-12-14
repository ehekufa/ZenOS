import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class AlpinePrebuiltKernelTests(unittest.TestCase):
    def test_iso_profile_uses_the_prebuilt_lts_kernel_and_hardware_firmware(self):
        profile = (ROOT / "tools/alpine/mkimg.zz_c_os.sh").read_text()
        build_script = (ROOT / "tools/alpine/build-image.sh").read_text()

        self.assertIn('kernel_flavors="lts"', profile)
        self.assertIn('title="ZenOS Linux"', profile)
        self.assertIn('profile_abbrev="zenos"', profile)
        self.assertIn('image_name="zenos-alpine"', profile)
        self.assertIn('output_filename="zenos-alpine.iso"', profile)
        self.assertIn('hostname="zenos"', profile)
        self.assertIn('ISO=$OUT_DIR/zenos-alpine.iso', build_script)
        self.assertIn("Using Alpine's prebuilt linux-lts kernel with full firmware", build_script)
        self.assertIn('for cached_apkovl in "$WORK_DIR"/apkovl_zenos_*; do', build_script)
        self.assertIn('rm -rf "$cached_apkovl"', build_script)
        self.assertIn("verify_apkovl() {", build_script)
        self.assertIn("grep -Fq 'LOG_B64='", build_script)
        self.assertIn("./usr/share/applications/zenos-network.desktop", build_script)
        self.assertIn("NetworkManager.conf", build_script)
        self.assertIn("does not tell NetworkManager to manage Ethernet devices", build_script)
        self.assertIn("automatic Ethernet DHCP profile", build_script)
        self.assertIn("disable mdev before starting eudev", build_script)
        self.assertIn("does not enable the eudev $verify_service service", build_script)
        self.assertIn("udev-init-scripts-openrc", build_script)
        self.assertIn('networkmanager-wifi', build_script)
        self.assertIn("dbus eudev eudev-openrc udev-init-scripts udev-init-scripts-openrc", build_script)
        self.assertIn("networkmanager-cli networkmanager-tui networkmanager-wifi", build_script)
        self.assertIn('verify_apkovl "$apkovl_archive" "ZenOS boot overlay"', build_script)
        self.assertIn("does not identify the operating system as ZenOS", build_script)
        self.assertIn("does not brand the installed GRUB menu as ZenOS", build_script)
        self.assertIn(
            'xorriso -osirrox on -indev "$ISO" -extract /zenos.apkovl.tar.gz "$iso_apkovl"',
            build_script,
        )
        self.assertIn('verify_apkovl "$iso_apkovl" "generated ISO overlay"', build_script)
        self.assertIn('--env "C_OS_BUILD_UID=$(id -u)"', build_script)
        self.assertIn(
            'chown -R "${C_OS_BUILD_UID:-0}:${C_OS_BUILD_GID:-0}" "$BUILD_ROOT"',
            build_script,
        )
        self.assertIn(
            'git -c "safe.directory=$APORTS_DIR" -C "$APORTS_DIR"', build_script
        )
        self.assertNotIn("abuild -F", build_script)
        self.assertNotIn("ccache", build_script)

    def test_apkovl_cache_key_tracks_the_files_copied_into_the_overlay(self):
        profile = (ROOT / "tools/alpine/mkimg.zz_c_os.sh").read_text()

        self.assertIn("section_apkovl() {", profile)
        self.assertIn('"$C_OS_REPO_ROOT/tools/alpine"', profile)
        self.assertIn('"$C_OS_REPO_ROOT/vendor/LDE/lde"', profile)
        self.assertIn('"$C_OS_REPO_ROOT/vendor/LDE/bin"', profile)
        self.assertIn('"$C_OS_REPO_ROOT/vendor/LDE/install.sh"', profile)
        self.assertIn('build_section apkovl "$hostname" "$_inputs_hash"', profile)

    def test_workflow_caches_aports_apk_packages_and_mkimage_sections(self):
        workflow = (ROOT / ".github/workflows/build-iso.yml").read_text()

        self.assertIn('      - "vendor/LDE/**"', workflow)
        self.assertIn("make lde-test PYTHON=", workflow)
        self.assertIn("C_OS_BASE_MAX_BYTES=2000000000", workflow)
        self.assertIn("Installed ZenOS base estimate:", workflow)
        self.assertIn("ISO_MAX_BYTES=750000000", workflow)
        self.assertIn("Base APK package-tree estimate", workflow)
        self.assertIn("build/alpine-zenos-3.25/aports", workflow)
        self.assertIn("build/alpine-zenos-3.25/apk-cache", workflow)
        self.assertIn("build/alpine-zenos-3.25/glibc-apks", workflow)
        self.assertIn("build/alpine-zenos-3.25/glibc-repository", workflow)
        self.assertIn("build/alpine-zenos-3.25/work", workflow)
        for image_input in (
            "tools/alpine/fetch-glibc-apks.py",
            "tools/alpine/keys/alpine-packaging-rsa.pub",
            "tools/alpine/measure-base-size.py",
            "tools/alpine/c-os-installer",
            "tools/alpine/c-os-install-root",
            "tools/alpine/c-os-live-session",
            "tools/alpine/c-os-lde-session",
            "tools/alpine/c-os-user-session",
            "tools/alpine/c-os-sway-session",
            "tools/alpine/c-os-packages.sh",
            "tools/alpine/vendor/wlr-layer-shell-unstable-v1.xml",
            "vendor/LDE/**",
            "tools/alpine/c-os-launcher",
        ):
            self.assertIn(image_input, workflow)
        self.assertNotIn(".ccache", workflow)


if __name__ == "__main__":
    unittest.main()
