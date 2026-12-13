import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class AlpinePrebuiltKernelTests(unittest.TestCase):
    def test_iso_profile_uses_the_prebuilt_virt_kernel(self):
        profile = (ROOT / "tools/alpine/mkimg.zz_c_os.sh").read_text()
        build_script = (ROOT / "tools/alpine/build-image.sh").read_text()

        self.assertIn('kernel_flavors="virt"', profile)
        self.assertIn("Using Alpine's prebuilt linux-virt kernel", build_script)
        self.assertIn('for cached_apkovl in "$WORK_DIR"/apkovl_c_os_*; do', build_script)
        self.assertIn('rm -rf "$cached_apkovl"', build_script)
        self.assertIn("verify_apkovl() {", build_script)
        self.assertIn("grep -Fq 'LOG_B64='", build_script)
        self.assertIn('for verify_package in dbus foot seatd sway zenity; do', build_script)
        self.assertIn('verify_apkovl "$apkovl_archive" "C_OS boot overlay"', build_script)
        self.assertIn(
            'xorriso -osirrox on -indev "$ISO" -extract /c-os.apkovl.tar.gz "$iso_apkovl"',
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
        self.assertIn("C_OS_BASE_MAX_BYTES=1000000000", workflow)
        self.assertIn("Installed C_OS base estimate:", workflow)
        self.assertIn("Base APK package-tree estimate", workflow)
        self.assertIn("build/alpine-c-os-3.25/aports", workflow)
        self.assertIn("build/alpine-c-os-3.25/apk-cache", workflow)
        self.assertIn("build/alpine-c-os-3.25/work", workflow)
        for image_input in (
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
