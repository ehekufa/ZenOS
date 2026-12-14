import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "tools/alpine/prepare-kernel-config.py"
SPEC = importlib.util.spec_from_file_location("prepare_kernel_config", MODULE_PATH)
assert SPEC and SPEC.loader
prepare_kernel_config = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(prepare_kernel_config)


class AlpineKernelConfigTests(unittest.TestCase):
    def test_adds_common_gpu_and_network_drivers_to_virt_baseline(self):
        base = "\n".join(
            [
                "CONFIG_DRM=m",
                "# CONFIG_DRM_I915 is not set",
                "# CONFIG_DRM_AMDGPU is not set",
                "# CONFIG_WLAN is not set",
                "# CONFIG_NET_VENDOR_REALTEK is not set",
                "# CONFIG_NET_VENDOR_BROADCOM is not set",
                "# CONFIG_NET_VENDOR_ATHEROS is not set",
                "# CONFIG_NET_VENDOR_MARVELL is not set",
                "CONFIG_VIRTIO_NET=m",
                "",
            ]
        )
        reference = "\n".join(
            [
                "CONFIG_DRM_I915=m",
                "CONFIG_DRM_AMDGPU=m",
                "CONFIG_DRM_AMDGPU_SI=y",
                "CONFIG_DRM_AMDGPU_CIK=y",
                "CONFIG_DRM_NOUVEAU=m",
                "CONFIG_DRM_RADEON=m",
                "CONFIG_CFG80211=m",
                "CONFIG_MAC80211=m",
                "CONFIG_R8169=m",
                "CONFIG_TIGON3=m",
                "CONFIG_ALX=m",
                "CONFIG_SKY2=m",
                "CONFIG_IWLWIFI=m",
                "CONFIG_IWLMVM=m",
                "CONFIG_ATH10K=m",
                "CONFIG_ATH11K=m",
                "CONFIG_RTW88=m",
                "CONFIG_RTW88_8822BE=m",
                "# CONFIG_ATH10K_DEBUG is not set",
                "",
            ]
        )

        generated, count = prepare_kernel_config.prepare_config(base, reference)
        settings = prepare_kernel_config.parse_config(generated)

        self.assertEqual(settings["CONFIG_DRM_I915"], "m")
        self.assertEqual(settings["CONFIG_DRM_AMDGPU"], "m")
        self.assertEqual(settings["CONFIG_DRM_NOUVEAU"], "m")
        self.assertEqual(settings["CONFIG_DRM_RADEON"], "m")
        self.assertEqual(settings["CONFIG_R8169"], "m")
        self.assertEqual(settings["CONFIG_TIGON3"], "m")
        self.assertEqual(settings["CONFIG_RTW88_8822BE"], "m")
        self.assertEqual(settings["CONFIG_WLAN"], "y")
        self.assertEqual(settings["CONFIG_CFG80211"], "m")
        self.assertEqual(settings["CONFIG_MAC80211"], "m")
        self.assertEqual(settings["CONFIG_VIRTIO_NET"], "m")
        self.assertNotIn("CONFIG_ATH10K_DEBUG", settings)
        self.assertEqual(count, len(settings) - 2)  # CONFIG_DRM and CONFIG_VIRTIO_NET come from the base

    def test_fails_if_a_required_kernel_option_is_missing(self):
        with self.assertRaisesRegex(ValueError, "CONFIG_DRM_I915"):
            prepare_kernel_config.prepare_config("CONFIG_DRM=m\n", "")


if __name__ == "__main__":
    unittest.main()
