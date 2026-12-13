#!/usr/bin/env python3
"""Generate a compact Alpine kernel config with common desktop hardware support."""

from __future__ import annotations

import argparse
import re
from pathlib import Path


REQUIRED_SETTINGS = {
    # Keep Alpine's small virtual-machine baseline for storage, USB, and boot.
    "CONFIG_WLAN": "y",
    "CONFIG_CFG80211": "m",
    "CONFIG_MAC80211": "m",
    # Common PCI Ethernet adapters missing from Alpine's virt flavor.
    "CONFIG_NET_VENDOR_REALTEK": "y",
    "CONFIG_R8169": "m",
    "CONFIG_NET_VENDOR_BROADCOM": "y",
    "CONFIG_TIGON3": "m",
    "CONFIG_NET_VENDOR_ATHEROS": "y",
    "CONFIG_ALX": "m",
    "CONFIG_NET_VENDOR_MARVELL": "y",
    "CONFIG_SKY2": "m",
    # Mesa hardware rendering, while retaining the virt flavor's simpledrm
    # and virtual GPUs for software-rendered and virtual-machine fallback.
    "CONFIG_DRM_I915": "m",
    "CONFIG_DRM_AMDGPU": "m",
    "CONFIG_DRM_AMDGPU_SI": "y",
    "CONFIG_DRM_AMDGPU_CIK": "y",
    "CONFIG_DRM_NOUVEAU": "m",
    "CONFIG_DRM_RADEON": "m",
}

# Bring across the selected wireless module families and their chipset splits
# from Alpine's full LTS config. Firmware is supplied separately by the image's
# linux-firmware package rather than being built into the kernel config.
WIRELESS_PREFIXES = (
    "CONFIG_IWLWIFI",
    "CONFIG_IWLMVM",
    "CONFIG_ATH9K",
    "CONFIG_ATH10K",
    "CONFIG_ATH11K",
    "CONFIG_ATH12K",
    "CONFIG_BRCMFMAC",
    "CONFIG_MT76",
    "CONFIG_RTL8XXXU",
    "CONFIG_RTW88",
    "CONFIG_RTW89",
)

_OPTION_RE = re.compile(r"^(CONFIG_[A-Za-z0-9_]+)=(.*)$")
_DISABLED_RE = re.compile(r"^# (CONFIG_[A-Za-z0-9_]+) is not set$")


def parse_config(text: str) -> dict[str, str]:
    settings: dict[str, str] = {}
    for line in text.splitlines():
        match = _OPTION_RE.match(line)
        if match:
            settings[match.group(1)] = match.group(2)
            continue
        match = _DISABLED_RE.match(line)
        if match:
            settings[match.group(1)] = "n"
    return settings


def render_config(base_text: str, updates: dict[str, str]) -> str:
    rendered: list[str] = []
    seen: set[str] = set()

    for line in base_text.splitlines():
        match = _OPTION_RE.match(line)
        if not match:
            match = _DISABLED_RE.match(line)
        if match and match.group(1) in updates:
            key = match.group(1)
            rendered.append(f"{key}={updates[key]}")
            seen.add(key)
        else:
            rendered.append(line)

    if rendered and rendered[-1] != "":
        rendered.append("")
    rendered.extend(f"{key}={value}" for key, value in sorted(updates.items()) if key not in seen)
    return "\n".join(rendered) + "\n"


def prepare_config(base: str, reference: str) -> tuple[str, int]:
    base_settings = parse_config(base)
    reference_settings = parse_config(reference)
    updates = dict(REQUIRED_SETTINGS)

    optional_exact = (
        "CONFIG_DRM_XE",
    )
    for key in optional_exact:
        if reference_settings.get(key, "n") != "n":
            updates[key] = reference_settings[key]

    for key, value in reference_settings.items():
        if value != "n" and key.startswith(WIRELESS_PREFIXES):
            updates[key] = value

    missing = [key for key in REQUIRED_SETTINGS if key not in base_settings and key not in reference_settings]
    if missing:
        raise ValueError("required kernel config options are absent from Alpine configs: " + ", ".join(missing))

    return render_config(base, updates), len(updates)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, type=Path, help="Alpine virt x86_64 kernel config")
    parser.add_argument("--reference", required=True, type=Path, help="Alpine LTS x86_64 config")
    parser.add_argument("--output", required=True, type=Path, help="generated ZenOS kernel config")
    args = parser.parse_args()

    try:
        result, option_count = prepare_config(args.base.read_text(), args.reference.read_text())
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    args.output.write_text(result)
    print(f"Prepared compact ZenOS kernel config ({option_count} enabled hardware options).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
