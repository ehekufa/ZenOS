#!/bin/sh
set -eu

ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
ALPINE_VERSION=${ALPINE_VERSION:-3.25}
ALPINE_BRANCH=${ALPINE_BRANCH:-${ALPINE_VERSION}-stable}
ISO_MAX_BYTES=${ISO_MAX_BYTES:-750000000}
C_OS_BASE_MAX_BYTES=${C_OS_BASE_MAX_BYTES:-2000000000}
BUILD_ROOT=${C_OS_ALPINE_BUILD_ROOT:-$ROOT_DIR/build/alpine-zenos-$ALPINE_VERSION}
export ALPINE_VERSION
APORTS_DIR=$BUILD_ROOT/aports
OUT_DIR=$BUILD_ROOT/out
WORK_DIR=$BUILD_ROOT/work
APK_CACHE_DIR=$BUILD_ROOT/apk-cache
GLIBC_APK_CACHE=$BUILD_ROOT/glibc-apks
GLIBC_REPOSITORY=$BUILD_ROOT/glibc-repository
# Keep the upstream basename: apk-tools matches it against APK signature IDs.
GLIBC_APK_KEY=$ROOT_DIR/tools/alpine/keys/alpine-packaging-rsa.pub
ISO=$OUT_DIR/zenos-alpine.iso

if [ "${C_OS_ALPINE_IN_CONTAINER:-0}" != 1 ]; then
    if [ -f /etc/alpine-release ] && command -v apk >/dev/null 2>&1; then
        C_OS_ALPINE_IN_CONTAINER=1
        export C_OS_ALPINE_IN_CONTAINER
    elif command -v docker >/dev/null 2>&1; then
        exec docker run --rm \
            --volume "$ROOT_DIR:/work" \
            --workdir /work \
            --env "ALPINE_VERSION=$ALPINE_VERSION" \
            --env "ALPINE_BRANCH=$ALPINE_BRANCH" \
            --env "ISO_MAX_BYTES=$ISO_MAX_BYTES" \
            --env "C_OS_BASE_MAX_BYTES=$C_OS_BASE_MAX_BYTES" \
            --env "C_OS_BUILD_UID=$(id -u)" \
            --env "C_OS_BUILD_GID=$(id -g)" \
            --env "C_OS_ALPINE_BUILD_ROOT=/work/build/alpine-zenos-$ALPINE_VERSION" \
            "alpine:$ALPINE_VERSION" \
            /bin/sh -ec 'C_OS_ALPINE_IN_CONTAINER=1 /work/tools/alpine/build-image.sh'
    else
        echo "error: build on Alpine Linux or install Docker; make alpine-iso uses Alpine $ALPINE_VERSION as the build environment" >&2
        exit 1
    fi
fi

if [ "$(id -u)" -ne 0 ]; then
    echo "error: Alpine build dependencies need root privileges; use Docker or run this script as root on Alpine" >&2
    exit 1
fi

mkdir -p "$BUILD_ROOT" "$OUT_DIR" "$WORK_DIR" "$APK_CACHE_DIR"
export APK_CACHE_DIR
repo_base="https://dl-cdn.alpinelinux.org/alpine/v$ALPINE_VERSION"
APK_REPOSITORIES=$BUILD_ROOT/build-repositories
printf '%s\n' "$repo_base/main" "$repo_base/community" > "$APK_REPOSITORIES"

# Keep package IDs in one manifest so the ISO profile, installer preflight,
# and disk-installed system resolve the same LDE/runtime stack.
. "$ROOT_DIR/tools/alpine/c-os-packages.sh"

# Cache package archives in the workspace so repeated image builds avoid
# downloading and unpacking the same Alpine packages. The extra packages are
# build-host helpers for generating the LDE shortcut config and layer-shell
# protocol; only the profile's apks list is placed in the ISO repository.
apk --cache-dir "$APK_CACHE_DIR" --repositories-file "$APK_REPOSITORIES" update
apk --cache-dir "$APK_CACHE_DIR" --repositories-file "$APK_REPOSITORIES" --cache-packages add \
    abuild alpine-conf apk-tools git python3 fakeroot grub-efi mtools mkinitfs squashfs-tools xorriso \
    pkgconf py3-pillow py3-wayland font-dejavu wayland-dev wayland-protocols

# Fetch a fixed third-party glibc release. The download helper checks GitHub's
# pinned asset sizes and SHA-256 digests; apk-tools verifies APK signatures later.
python3 "$ROOT_DIR/tools/alpine/fetch-glibc-apks.py" \
    --output-dir "$GLIBC_APK_CACHE" \
    --repository-dir "$GLIBC_REPOSITORY"

# Resolve the complete live and installed LDE package sets, disk tools, and
# optional App Center choices against the selected repositories before build.
# Intentional word splitting: these are fixed package IDs from the manifest.
# shellcheck disable=SC2086
apk --cache-dir "$APK_CACHE_DIR" --repositories-file "$APK_REPOSITORIES" add \
    --simulate --no-progress $C_OS_LIVE_PACKAGES $C_OS_DESKTOP_PACKAGES \
    $C_OS_DISK_PACKAGES $C_OS_DUALBOOT_PACKAGES $C_OS_OPTIONAL_PACKAGES

# Resolve and extract a separate target-root package set, then measure the
# unpacked base rather than repository/download sizes. It includes the desktop,
# kernel/boot tools, and dual-boot bootloader as a conservative package upper
# bound; no user Flatpak apps or runtimes are installed here. The guard band in
# the meter covers generated LDE files/configuration and filesystem metadata.
case "$C_OS_BASE_MAX_BYTES" in
    ''|*[!0-9]*)
        echo "error: C_OS_BASE_MAX_BYTES must be a positive integer" >&2
        exit 1
        ;;
esac
[ "$C_OS_BASE_MAX_BYTES" -gt 0 ] || {
    echo "error: C_OS_BASE_MAX_BYTES must be greater than zero" >&2
    exit 1
}
base_measure_root=$(mktemp -d "$WORK_DIR/c-os-base-measure.XXXXXX")
cleanup_base_measure() {
    [ -z "${base_measure_root:-}" ] || rm -rf "$base_measure_root"
}
trap cleanup_base_measure EXIT
mkdir -p "$base_measure_root/etc/apk/keys"
cp "$APK_REPOSITORIES" "$base_measure_root/etc/apk/repositories"
for apk_key in /etc/apk/keys/* /usr/share/apk/keys/x86_64/*; do
    [ -f "$apk_key" ] || continue
    cp -f "$apk_key" "$base_measure_root/etc/apk/keys/"
done
install -m 0644 "$GLIBC_APK_KEY" \
    "$base_measure_root/etc/apk/keys/$(basename "$GLIBC_APK_KEY")"
# Intentional word splitting: these are fixed package IDs from the reviewed
# manifest. --no-scripts prevents post-install hooks touching the build host.
# shellcheck disable=SC2086
apk --arch x86_64 --root "$base_measure_root" \
    --cache-dir "$APK_CACHE_DIR" add --initdb --no-scripts --no-progress \
    alpine-base $C_OS_DESKTOP_PACKAGES $C_OS_DISK_PACKAGES \
    $C_OS_DUALBOOT_PACKAGES
# Include all glibc runtime/development packages in the installed-system size
# estimate and resolve their Alpine dependencies without running triggers.
apk --arch x86_64 --root "$base_measure_root" \
    --cache-dir "$APK_CACHE_DIR" add --no-scripts --no-progress \
    "$GLIBC_APK_CACHE"/glibc-2.44.apk \
    "$GLIBC_APK_CACHE"/glibc-bin-2.44.apk \
    "$GLIBC_APK_CACHE"/glibc-dev-2.44.apk \
    "$GLIBC_APK_CACHE"/glibc-i18n-2.44.apk
# The installed system retains these compressed archives as its pinned local
# APK source; count them in addition to the extracted runtime payload.
mkdir -p "$base_measure_root/usr/share/zenos/glibc-apk"
cp -a "$GLIBC_REPOSITORY/x86_64" \
    "$base_measure_root/usr/share/zenos/glibc-apk/"
python3 "$ROOT_DIR/tools/alpine/measure-base-size.py" \
    --root "$base_measure_root" --limit-bytes "$C_OS_BASE_MAX_BYTES"
cleanup_base_measure
base_measure_root=
trap - EXIT

# Keep modloop xz compression parallel on CI runners.
MKSQUASHFS_PROCESSORS=$(getconf _NPROCESSORS_ONLN 2>/dev/null || \
    awk '/^processor[[:space:]]*:/ {n++} END {print n+0}' /proc/cpuinfo)
case "$MKSQUASHFS_PROCESSORS" in
    ''|*[!0-9]*|0) MKSQUASHFS_PROCESSORS=1 ;;
esac
MKSQUASHFS_OPTS="-processors $MKSQUASHFS_PROCESSORS"
export MKSQUASHFS_OPTS

if [ -d "$APORTS_DIR/.git" ]; then
    # Cached bind-mount files belong to the host runner, so allow this exact
    # checkout explicitly when root refreshes it inside the Alpine container.
    git -c "safe.directory=$APORTS_DIR" -C "$APORTS_DIR" \
        checkout -- scripts/mkimage.sh
fi
if [ ! -d "$APORTS_DIR/.git" ]; then
    git clone --depth 1 --branch "$ALPINE_BRANCH" \
        https://github.com/alpinelinux/aports.git "$APORTS_DIR"
else
    git -c "safe.directory=$APORTS_DIR" -C "$APORTS_DIR" \
        fetch --depth 1 origin "$ALPINE_BRANCH"
    git -c "safe.directory=$APORTS_DIR" -C "$APORTS_DIR" \
        checkout -B "$ALPINE_BRANCH" FETCH_HEAD
fi

install -m 0644 "$ROOT_DIR/tools/alpine/mkimg.zz_c_os.sh" \
    "$APORTS_DIR/scripts/mkimg.zz_c_os.sh"

# apk-tools 3 maps --no-chown to --usermode and rejects it as root. The
# container build owns APKROOT, so let apk create a normal root-owned database.
mkimage_script=$APORTS_DIR/scripts/mkimage.sh
mkimage_initdb='apk --arch "$ARCH" --root "$APKROOT" add --initdb --no-chown'
if [ "$(grep -F -c "$mkimage_initdb" "$mkimage_script")" -ne 1 ]; then
    echo "error: expected mkimage.sh APKROOT initialization command was not found" >&2
    exit 1
fi
sed -i '/apk --arch "\$ARCH" --root "\$APKROOT" add --initdb/s/ --no-chown$//' \
    "$mkimage_script"
python3 - "$mkimage_script" <<'PY'
from pathlib import Path
import sys

script = Path(sys.argv[1])
text = script.read_text()
needle = '\tapk update --root "$APKROOT"\n'
replacement = (
    '\t# A restored APKROOT may contain prior keys; add this run\'s key too.\n'
    '\tif [ -n "$_abuild_pubkey" ]; then\n'
    '\t\tcp "$_abuild_pubkey" "$APKROOT/etc/apk/keys/"\n'
    '\tfi\n'
    + needle
)
if text.count(needle) != 1:
    raise SystemExit("expected one mkimage APKROOT update command")
script.write_text(text.replace(needle, replacement, 1))
PY

# update-kernel otherwise always appends linux-firmware, which pulls the full
# firmware catalog even when this profile explicitly requests linux-firmware-none.
update_kernel=/usr/sbin/update-kernel
update_kernel_firmware_line='PACKAGES="$PACKAGES linux-$FLAVOR linux-firmware"'
if [ "$(grep -F -c "$update_kernel_firmware_line" "$update_kernel")" -ne 1 ]; then
    echo "error: expected update-kernel firmware package line was not found" >&2
    exit 1
fi
sed -i 's@^PACKAGES=.* linux-firmware"$@PACKAGES="$PACKAGES linux-$FLAVOR"; case " $PACKAGES " in *" linux-firmware-none "*) ;; *) PACKAGES="$PACKAGES linux-firmware";; esac@' \
    "$update_kernel"

# mkimage embeds this public key in initramfs so its boot APK repository can
# verify the generated index. Keep only the private key outside the cache.
HOME=$BUILD_ROOT/home
export HOME
mkdir -p "$HOME/.abuild"
key_name=zenos-builder@example.invalid
key_path=$(find "$HOME/.abuild" -maxdepth 1 -type f \
    -name "$key_name-*.rsa" -print | sort | tail -n 1)
if [ -z "$key_path" ]; then
    PACKAGER="ZenOS image builder <$key_name>" SUDO= \
        abuild-keygen -a -n -q
    key_path=$(find "$HOME/.abuild" -maxdepth 1 -type f \
        -name "$key_name-*.rsa" -print | sort | tail -n 1)
fi
[ -n "$key_path" ] && [ -f "$key_path" ] || {
    echo "error: abuild-keygen did not create a key for $key_name" >&2
    exit 1
}
export PACKAGER="ZenOS image builder <$key_name>"
export PACKAGER_PRIVKEY=$key_path
export PACKAGER_PUBKEY=$key_path.pub

# Keep a small, signed local APK repository in the live/installed overlay so
# setup-disk can resolve the pinned glibc packages without replacing Alpine's
# official musl-based repositories.
# apk index verifies every signed APK while reading package metadata. Give it
# the pinned upstream key through a private key directory instead of adding a
# third-party trust key to the build host's global /etc/apk/keys.
glibc_index_key_dir=$(mktemp -d "$WORK_DIR/glibc-index-keys.XXXXXX")
(
    trap 'rm -rf "$glibc_index_key_dir"' EXIT
    install -m 0644 "$GLIBC_APK_KEY" "$glibc_index_key_dir/"
    apk --keys-dir "$glibc_index_key_dir" index \
        --description "ZenOS pinned glibc 2.44 x86_64" \
        --output "$GLIBC_REPOSITORY/x86_64/APKINDEX.tar.gz" \
        "$GLIBC_REPOSITORY"/x86_64/*.apk
)
abuild-sign "$GLIBC_REPOSITORY/x86_64/APKINDEX.tar.gz"

# Exercise the actual Alpine 3.25 apk-tools resolver against the same local
# file:// repository layout used by the installer. This isolated root also
# verifies both the locally signed index and the third-party APK signatures.
(
    glibc_verify_root=$(mktemp -d "$WORK_DIR/glibc-repository-verify.XXXXXX")
    trap 'rm -rf "$glibc_verify_root"' EXIT
    mkdir -p "$glibc_verify_root/etc/apk/keys"
    for glibc_verify_key in /etc/apk/keys/*; do
        [ -f "$glibc_verify_key" ] || continue
        install -m 0644 "$glibc_verify_key" "$glibc_verify_root/etc/apk/keys/"
    done
    install -m 0644 "$PACKAGER_PUBKEY" "$glibc_verify_root/etc/apk/keys/"
    install -m 0644 "$GLIBC_APK_KEY" "$glibc_verify_root/etc/apk/keys/"
    printf '%s\n' \
        "$repo_base/main" \
        "$repo_base/community" \
        "file://$GLIBC_REPOSITORY" \
        > "$glibc_verify_root/etc/apk/repositories"
    echo "Pinned glibc APK signature entries:"
    python3 - "$GLIBC_REPOSITORY"/x86_64/*.apk <<'PY'
import sys
import tarfile
from pathlib import Path

for filename in sys.argv[1:]:
    with tarfile.open(filename, mode="r:gz") as archive:
        signatures = [member.name for member in archive if ".SIGN." in member.name]
    print(f"{Path(filename).name}: {', '.join(signatures) or 'no APK signature member found'}")
PY
    echo "APK trust keys staged in verification root:"
    find "$glibc_verify_root/etc/apk/keys" -maxdepth 1 -type f -print | sort
    # Intentional word splitting: the fixed glibc package IDs are reviewed.
    # shellcheck disable=SC2086
    apk --arch x86_64 --root "$glibc_verify_root" \
        --cache-dir "$APK_CACHE_DIR" \
        add --initdb --no-scripts --no-progress $C_OS_GLIBC_PACKAGES
    # The /lib interpreter is an absolute symlink, so test it with -L while
    # inspecting the staged root from outside its namespace.
    [ -L "$glibc_verify_root/lib/ld-linux-x86-64.so.2" ] || {
        echo "error: Alpine apk-tools did not install the glibc ELF interpreter symlink" >&2
        exit 1
    }
    [ -s "$glibc_verify_root/usr/glibc-compat/lib/ld-linux-x86-64.so.2" ] || {
        echo "error: Alpine apk-tools did not install the glibc ELF interpreter payload" >&2
        exit 1
    }
    [ -s "$glibc_verify_root/usr/glibc-compat/lib/libc.so.6" ] || {
        echo "error: Alpine apk-tools did not install the pinned glibc runtime" >&2
        exit 1
    }
)

# Alpine mkimage keys apkovl sections from the generator script alone; that
# script also copies ZenOS helpers and vendored LDE files. Discard cached ZenOS
# overlays so a restored work cache can never embed stale desktop code.
for cached_apkovl in "$WORK_DIR"/apkovl_zenos_*; do
    [ -e "$cached_apkovl" ] || continue
    rm -rf "$cached_apkovl"
done

echo "Using Alpine's prebuilt linux-lts kernel with full firmware; no kernel compilation is performed."

(
    cd "$ROOT_DIR"
    C_OS_REPO_ROOT=$ROOT_DIR
    C_OS_GLIBC_REPOSITORY=$GLIBC_REPOSITORY
    export C_OS_REPO_ROOT C_OS_GLIBC_REPOSITORY
    "$APORTS_DIR/scripts/mkimage.sh" \
        --arch x86_64 \
        --profile c_os \
        --tag "$ALPINE_VERSION" \
        --outdir "$OUT_DIR" \
        --workdir "$WORK_DIR" \
        --repository "$repo_base/main" \
        --repository "$repo_base/community"
)

# Assert that the generated boot overlay contains current session code and the
# packages requested by /etc/apk/world before spending time on a QEMU boot.
apkovl_archive=
for cached_apkovl in "$WORK_DIR"/apkovl_zenos_*; do
    [ -f "$cached_apkovl/zenos.apkovl.tar.gz" ] || continue
    apkovl_archive=$cached_apkovl/zenos.apkovl.tar.gz
    break
done
[ -n "$apkovl_archive" ] || {
    echo "error: mkimage did not create the ZenOS boot overlay cache section" >&2
    exit 1
}
verify_apkovl() {
    verify_archive=$1
    verify_label=$2
    if ! tar -xOzf "$verify_archive" ./usr/local/bin/c-os-lde-session | \
        grep -Fq 'LOG_B64='; then
        echo "error: $verify_label does not contain the current LDE session helper" >&2
        return 1
    fi
    for verify_glibc_file in \
        ./etc/apk/keys/alpine-packaging-rsa.pub \
        ./usr/share/zenos/glibc-apk/x86_64/APKINDEX.tar.gz; do
        if ! tar -tzf "$verify_archive" | grep -Fxq "$verify_glibc_file"; then
            echo "error: $verify_label is missing pinned glibc repository input $verify_glibc_file" >&2
            return 1
        fi
    done
    for verify_glibc_package in glibc glibc-bin glibc-dev glibc-i18n; do
        if ! tar -tzf "$verify_archive" | \
            grep -Eq "^./usr/share/zenos/glibc-apk/x86_64/${verify_glibc_package}-2\\.44-r[0-9]+\\.apk$"; then
            echo "error: $verify_label is missing pinned glibc package $verify_glibc_package" >&2
            return 1
        fi
    done
    if ! tar -xOzf "$verify_archive" ./etc/apk/repositories | \
        grep -Fxq 'file:///usr/share/zenos/glibc-apk'; then
        echo "error: $verify_label does not configure the pinned local glibc APK repository" >&2
        return 1
    fi
    if ! tar -tzf "$verify_archive" | \
        grep -Fxq './usr/share/applications/zenos-network.desktop'; then
        echo "error: $verify_label is missing the Ethernet/Wi-Fi settings launcher" >&2
        return 1
    fi
    if ! tar -xOzf "$verify_archive" \
        ./etc/NetworkManager/NetworkManager.conf | \
        grep -Fq 'plugins=keyfile,ifupdown'; then
        echo "error: $verify_label does not enable the NetworkManager keyfile and ifupdown plugins" >&2
        return 1
    fi
    if ! tar -xOzf "$verify_archive" \
        ./etc/NetworkManager/NetworkManager.conf | \
        grep -Fq 'managed=true'; then
        echo "error: $verify_label does not enable NetworkManager management of ifupdown devices" >&2
        return 1
    fi
    if ! tar -xOzf "$verify_archive" \
        ./etc/NetworkManager/NetworkManager.conf | \
        grep -Fq 'match-device=type:ethernet'; then
        echo "error: $verify_label does not tell NetworkManager to manage Ethernet devices" >&2
        return 1
    fi
    if ! tar -xOzf "$verify_archive" \
        ./etc/NetworkManager/NetworkManager.conf | \
        grep -Fq 'match-device=type:wifi'; then
        echo "error: $verify_label does not tell NetworkManager to manage Wi-Fi devices" >&2
        return 1
    fi
    if ! tar -xOzf "$verify_archive" \
        ./etc/NetworkManager/system-connections/zenos-wired.nmconnection | \
        grep -Fq 'method=auto'; then
        echo "error: $verify_label is missing its automatic Ethernet DHCP profile" >&2
        return 1
    fi
    if ! tar -xOzf "$verify_archive" ./etc/inittab | \
        grep -Fq 'rc-update delete mdev sysinit'; then
        echo "error: $verify_label does not disable mdev before starting eudev" >&2
        return 1
    fi
    for verify_service in udev udev-trigger udev-settle; do
        if ! tar -tzf "$verify_archive" | \
            grep -Fxq "./etc/runlevels/sysinit/$verify_service"; then
            echo "error: $verify_label does not enable the eudev $verify_service service" >&2
            return 1
        fi
    done
    if ! tar -tzf "$verify_archive" | \
        grep -Fxq './etc/runlevels/default/udev-postmount'; then
        echo "error: $verify_label does not enable the eudev postmount service" >&2
        return 1
    fi
    for verify_package in \
        dbus eudev eudev-openrc udev-init-scripts udev-init-scripts-openrc \
        foot seatd sway zenity networkmanager networkmanager-openrc \
        networkmanager-cli networkmanager-tui networkmanager-wifi \
        wpa_supplicant wireless-regdb; do
        if ! tar -xOzf "$verify_archive" ./etc/apk/world | \
            grep -Fxq "$verify_package"; then
            echo "error: $verify_label world list does not install $verify_package" >&2
            return 1
        fi
    done
    if ! tar -xOzf "$verify_archive" ./usr/local/sbin/c-os-sway-session | \
        grep -Fq 'start_daemon pipewire-pulse'; then
        echo "error: $verify_label is missing the installed PipeWire session helper" >&2
        return 1
    fi
    if ! tar -xOzf "$verify_archive" \
        ./etc/xdg/xdg-desktop-portal/sway-portals.conf | \
        grep -Fq 'org.freedesktop.impl.portal.ScreenCast=wlr'; then
        echo "error: $verify_label is missing the Sway portal backend configuration" >&2
        return 1
    fi
    if ! tar -xOzf "$verify_archive" ./etc/os-release | \
        grep -Fq 'NAME="ZenOS"'; then
        echo "error: $verify_label does not identify the operating system as ZenOS" >&2
        return 1
    fi
    if ! tar -xOzf "$verify_archive" ./etc/default/grub | \
        grep -Fq 'GRUB_DISTRIBUTOR="ZenOS"'; then
        echo "error: $verify_label does not brand the installed GRUB menu as ZenOS" >&2
        return 1
    fi
}
verify_apkovl "$apkovl_archive" "ZenOS boot overlay"

[ -s "$ISO" ] || {
    echo "error: mkimage did not create $ISO" >&2
    exit 1
}

# Checking only the mkimage section cache is insufficient: stale output files
# or a profile merge bug could still leave an older overlay inside the ISO.
iso_check_dir=$(mktemp -d "$WORK_DIR/c-os-iso-overlay.XXXXXX")
iso_apkovl=$iso_check_dir/zenos.apkovl.tar.gz
if ! xorriso -osirrox on -indev "$ISO" -extract /zenos.apkovl.tar.gz "$iso_apkovl"; then
    rm -rf "$iso_check_dir"
    echo "error: could not extract the ZenOS boot overlay from the generated ISO" >&2
    exit 1
fi
if ! verify_apkovl "$iso_apkovl" "generated ISO overlay"; then
    rm -rf "$iso_check_dir"
    exit 1
fi
rm -rf "$iso_check_dir"

size=$(wc -c < "$ISO" | tr -d ' ')
if [ "$size" -gt "$ISO_MAX_BYTES" ]; then
    printf 'error: Alpine ISO is %s bytes; limit is %s bytes (%s MB).\n' \
        "$size" "$ISO_MAX_BYTES" "$((ISO_MAX_BYTES / 1000000))" >&2
    exit 1
fi
printf 'Built %s (%s bytes; limit %s bytes).\n' "$ISO" "$size" "$ISO_MAX_BYTES"

# Docker builds as root on the host bind mount; return the cache/output tree to
# the invoking user so later QEMU, upload, and cache-save steps can write/read it.
if [ -n "${C_OS_BUILD_UID:-}" ] || [ -n "${C_OS_BUILD_GID:-}" ]; then
    case "${C_OS_BUILD_UID:-}:${C_OS_BUILD_GID:-}" in
        *[!0-9:]*|:|*:)
            echo "error: invalid host build ownership: ${C_OS_BUILD_UID:-}:${C_OS_BUILD_GID:-}" >&2
            exit 1
            ;;
    esac
    chown -R "${C_OS_BUILD_UID:-0}:${C_OS_BUILD_GID:-0}" "$BUILD_ROOT"
fi
