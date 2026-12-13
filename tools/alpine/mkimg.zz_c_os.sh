# Custom Alpine mkimage profile for the ZenOS live system.
profile_c_os() {
	profile_base
	# Use Alpine's prebuilt virt kernel to keep the ISO build free of
	# per-run kernel compilation. This favors VM/virtio devices and software
	# rendering over bundled Wi-Fi and physical GPU modules.
	kernel_flavors="virt"
	title="ZenOS Linux"
	desc="ZenOS Linux x86_64 live desktop on Alpine with LDE and a graphical installer."
	profile_abbrev="zenos"
	image_name="zenos-alpine"
	output_filename="zenos-alpine.iso"
	image_ext="iso"
	output_format="iso"
	arch="x86_64"
	hostname="zenos"
	apkovl="tools/alpine/genapkovl-cos.sh"
	kernel_addons=

	[ -n "${C_OS_REPO_ROOT:-}" ] || {
		echo "error: C_OS_REPO_ROOT must point to the ZenOS checkout" >&2
		return 1
	}
	. "$C_OS_REPO_ROOT/tools/alpine/c-os-packages.sh"
	apks="$C_OS_LIVE_PACKAGES"
	# Mirror kernel boot messages to serial for headless diagnostics. Keep tty0
	# last so a normal screen remains the primary console on real hardware.
	kernel_cmdline="console=ttyS0,115200n8 console=tty0 loglevel=7"

	# Keep the boot repository compact: ship the LDE runtime and lightweight
	# desktop stack, but no browsers, office suites, optional Vulkan ICDs, or
	# full linux-firmware bundle. Mesa includes llvmpipe; hardware acceleration
	# still depends on a kernel flavor with matching physical-device drivers.
	# Keep the real ifupdown-ng/DHCP stack; network-extras pulls vlan, which
	# conflicts with Alpine's ifupdown-ng provider.
}

# The base mkimage cache keys apkovl only by the generator script itself, but
# this overlay also copies session helpers and the vendored LDE tree. Include
# those inputs in the section key so restored work caches cannot ship stale code.
section_apkovl() {
	[ -n "$apkovl" -a -n "$hostname" ] || return 0
	local _file _inputs_hash
	_inputs_hash=$(
		{
			find "$C_OS_REPO_ROOT/tools/alpine" \
				"$C_OS_REPO_ROOT/vendor/LDE/lde" \
				"$C_OS_REPO_ROOT/vendor/LDE/bin" \
				-type d -name __pycache__ -prune -o -type f -print
			printf '%s\n' "$C_OS_REPO_ROOT/vendor/LDE/install.sh"
		} | sort | while IFS= read -r _file; do
			sha1sum "$_file"
		done | checksum
	)
	build_section apkovl "$hostname" "$_inputs_hash"
}

# Avoid the full linux-firmware meta-package, which contains firmware for many
# unrelated devices and defeats the 300 MB ISO budget. linux-firmware-none
# satisfies linux-firmware-any; physical devices may also need a kernel flavor
# with a matching driver, not just a firmware package.
section_kernels() {
	local _f _a _pkgs _id
	for _f in $kernel_flavors; do
		_pkgs="linux-$_f linux-firmware-none $modloop_addons"
		for _a in $kernel_addons; do
			_pkgs="$_pkgs $_a-$_f"
		done
		# The generated boot-repository signing key changes between runs. Include
		# it in the kernel section key so initramfs always trusts the current index.
		_id=$( (printf '%s\n' "$initfs_features::$_hostkeys::$_abuild_pubkey"; \
			apk fetch --root "$APKROOT" --simulate alpine-base $_pkgs | sort) | checksum)
		build_section kernel "$ARCH" "$_f" "$_id" $_pkgs
	done
}
