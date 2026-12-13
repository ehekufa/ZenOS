import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class AlpinePrebuiltKernelTests(unittest.TestCase):
    def test_iso_profile_uses_the_prebuilt_virt_kernel(self):
        profile = (ROOT / "tools/alpine/mkimg.zz_c_os.sh").read_text()
        build_script = (ROOT / "tools/alpine/build-image.sh").read_text()

        self.assertIn('kernel_flavors="virt"', profile)
        self.assertIn("Using Alpine's prebuilt linux-virt kernel", build_script)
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

    def test_workflow_caches_aports_apk_packages_and_mkimage_sections(self):
        workflow = (ROOT / ".github/workflows/build-iso.yml").read_text()

        self.assertIn('      - "vendor/LDE/**"', workflow)
        self.assertIn("make lde-test PYTHON=", workflow)
        self.assertIn("build/alpine-c-os-3.25/aports", workflow)
        self.assertIn("build/alpine-c-os-3.25/apk-cache", workflow)
        self.assertIn("build/alpine-c-os-3.25/work", workflow)
        for image_input in (
            "tools/alpine/c-os-installer",
            "tools/alpine/c-os-install-root",
            "tools/alpine/c-os-live-session",
            "tools/alpine/c-os-lde-session",
            "tools/alpine/c-os-user-session",
            "tools/alpine/c-os-packages.sh",
            "tools/alpine/vendor/wlr-layer-shell-unstable-v1.xml",
            "vendor/LDE/**",
            "tools/alpine/c-os-launcher",
        ):
            self.assertIn(image_input, workflow)
        self.assertNotIn(".ccache", workflow)


if __name__ == "__main__":
    unittest.main()
