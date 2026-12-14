# Custom Alpine mkimage profile for the ZenOS live system.
profile_c_os() {
	profile_base
	# Use Alpine's prebuilt LTS kernel for broad PC hardware support without
	# compiling a kernel in CI. Include firmware in the boot modloop below.
	kernel_flavors="lts"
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

	# Ship a hardware-ready desktop baseline. Larger firmware and LTS modules
	# are deliberate; optional apps stay out of the live boot repository.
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

# Include Alpine's full split firmware set in the LTS module loop so common
# Wi-Fi, GPU, and other devices work from the live ISO without a firmware download.
section_kernels() {
	local _f _a _pkgs _id
	for _f in $kernel_flavors; do
		_pkgs="linux-$_f linux-firmware wireless-regdb $modloop_addons"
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
