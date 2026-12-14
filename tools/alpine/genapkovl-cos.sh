#!/bin/sh
# Alpine mkimage apkovl generator for the ZenOS live system.
set -eu

HOSTNAME=${1:?usage: genapkovl-cos.sh hostname}
ALPINE_VERSION=${ALPINE_VERSION:-3.25}
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT HUP INT TERM

rc_add() {
    mkdir -p "$tmp/etc/runlevels/$2"
    ln -sf "/etc/init.d/$1" "$tmp/etc/runlevels/$2/$1"
}

mkdir -p \
    "$tmp/etc/apk" \
    "$tmp/etc/NetworkManager/system-connections" \
    "$tmp/etc/default" \
    "$tmp/etc/sway" \
    "$tmp/etc/xdg/xdg-desktop-portal" \
    "$tmp/etc/init.d" \
    "$tmp/etc/runlevels" \
    "$tmp/usr/local/bin" \
    "$tmp/usr/local/lib" \
    "$tmp/usr/local/sbin" \
    "$tmp/usr/share/applications" \
    "$tmp/usr/share/zenos/glibc-apk/x86_64"
chmod 0700 "$tmp/etc/NetworkManager/system-connections"

GLIBC_REPOSITORY=${C_OS_GLIBC_REPOSITORY:-}
[ -n "$GLIBC_REPOSITORY" ] && [ -d "$GLIBC_REPOSITORY" ] || {
    echo "error: C_OS_GLIBC_REPOSITORY must point to the prepared glibc APK repository" >&2
    exit 1
}
GLIBC_ARCH_REPOSITORY=$GLIBC_REPOSITORY/x86_64
[ -s "$GLIBC_ARCH_REPOSITORY/APKINDEX.tar.gz" ] || {
    echo "error: signed glibc APK index is missing: $GLIBC_ARCH_REPOSITORY/APKINDEX.tar.gz" >&2
    exit 1
}
install -m 0644 "$GLIBC_ARCH_REPOSITORY/APKINDEX.tar.gz" \
    "$tmp/usr/share/zenos/glibc-apk/x86_64/APKINDEX.tar.gz"
for glibc_package in glibc glibc-bin glibc-dev glibc-i18n; do
    glibc_file=
    for candidate in "$GLIBC_ARCH_REPOSITORY/$glibc_package"-2.44-r*.apk; do
        [ -s "$candidate" ] || continue
        glibc_file=$candidate
        break
    done
    [ -n "$glibc_file" ] || {
        echo "error: pinned glibc package is missing: $GLIBC_ARCH_REPOSITORY/$glibc_package" >&2
        exit 1
    }
    install -m 0644 "$glibc_file" \
        "$tmp/usr/share/zenos/glibc-apk/x86_64/$(basename "$glibc_file")"
done
cat > "$tmp/etc/NetworkManager/NetworkManager.conf" <<'EOF'
[main]
plugins=keyfile,ifupdown

[ifupdown]
managed=true

[device-ethernet]
match-device=type:ethernet
managed=1

[device-wifi]
match-device=type:wifi
managed=1
EOF
chmod 0644 "$tmp/etc/NetworkManager/NetworkManager.conf"

printf '%s\n' "$HOSTNAME" > "$tmp/etc/hostname"
cat > "$tmp/etc/os-release" <<EOF
NAME="ZenOS"
ID=alpine
ID_LIKE=alpine
VERSION_ID="$ALPINE_VERSION"
PRETTY_NAME="ZenOS Linux (Alpine Linux $ALPINE_VERSION)"
EOF
printf 'ZenOS Linux %s\n' "$ALPINE_VERSION" > "$tmp/etc/issue"
printf 'ZenOS Linux %s\n' "$ALPINE_VERSION" > "$tmp/etc/issue.net"
cat > "$tmp/etc/default/grub" <<'EOF'
GRUB_DISTRIBUTOR="ZenOS"
EOF
printf '%s\n' \
    "https://dl-cdn.alpinelinux.org/alpine/v${ALPINE_VERSION}/main" \
    "https://dl-cdn.alpinelinux.org/alpine/v${ALPINE_VERSION}/community" \
    "file:///usr/share/zenos/glibc-apk" \
    > "$tmp/etc/apk/repositories"
. "$REPO_ROOT/tools/alpine/c-os-packages.sh"
# The ISO contains these APKs in its local boot repository; list them in
# /etc/apk/world as well so Alpine actually installs the desktop on startup.
# Intentional word splitting: this manifest is a fixed list of APK package IDs.
# shellcheck disable=SC2086
printf '%s\n' $C_OS_LIVE_PACKAGES > "$tmp/etc/apk/world"
cat > "$tmp/etc/NetworkManager/system-connections/zenos-wired.nmconnection" <<'EOF'
[connection]
id=ZenOS Ethernet
uuid=058a74ce-8780-47a8-b1e7-225d75e37ac6
type=ethernet
autoconnect=true
autoconnect-priority=-100

[ethernet]

[ipv4]
method=auto

[ipv6]
method=auto
EOF
chmod 0600 "$tmp/etc/NetworkManager/system-connections/zenos-wired.nmconnection"
if [ -n "${PACKAGER_PUBKEY:-}" ] && [ -f "$PACKAGER_PUBKEY" ]; then
    mkdir -p "$tmp/etc/apk/keys"
    install -m 0644 "$PACKAGER_PUBKEY" \
        "$tmp/etc/apk/keys/$(basename "$PACKAGER_PUBKEY")"
fi
mkdir -p "$tmp/etc/apk/keys"
install -m 0644 "$REPO_ROOT/tools/alpine/keys/alpine-packaging-rsa.pub" \
    "$tmp/etc/apk/keys/alpine-packaging-rsa.pub"

# NetworkManager owns wired and wireless links in both live and installed sessions.
cat > "$tmp/etc/inittab" <<'EOF'
# /etc/inittab

# Disable Alpine's default BusyBox device manager before starting eudev.
::sysinit:/bin/sh -c '/sbin/rc-update delete mdev sysinit >/dev/null 2>&1 || :; /sbin/rc-update delete hwdrivers sysinit >/dev/null 2>&1 || :'
::sysinit:/sbin/openrc sysinit
::sysinit:/sbin/openrc boot
::wait:/sbin/openrc default

# Start the graphical ZenOS live session without a login prompt on the main console.
tty1::respawn:/sbin/getty -n -l /usr/local/sbin/c-os-live-session 38400 tty1
# Keep recovery consoles available to experienced users.
tty2::respawn:/sbin/getty 38400 tty2
tty3::respawn:/sbin/getty 38400 tty3
tty4::respawn:/sbin/getty 38400 tty4
tty5::respawn:/sbin/getty 38400 tty5
tty6::respawn:/sbin/getty 38400 tty6

# Serial console remains available for diagnostics; no serial login by default.
#ttyS0::respawn:/sbin/getty -L 115200 ttyS0 vt100

::ctrlaltdel:/sbin/reboot
::shutdown:/sbin/openrc shutdown
EOF

install -m 0644 "$REPO_ROOT/tools/alpine/defaults/sway-config" \
    "$tmp/etc/sway/config"
install -m 0644 "$REPO_ROOT/tools/alpine/defaults/sway-shortcuts.conf" \
    "$tmp/etc/sway/lde-shortcuts.conf"

cat > "$tmp/etc/sway/c-os-installer.conf" <<'EOF'
include /etc/sway/config
exec c-os-installer
EOF

# Prefer the wlroots portal for screen capture and GTK for file chooser and
# other interfaces. c-os-user-session exports XDG_CURRENT_DESKTOP=sway:LDE.
install -m 0644 "$REPO_ROOT/tools/alpine/defaults/sway-portals.conf" \
    "$tmp/etc/xdg/xdg-desktop-portal/sway-portals.conf"

# Install the existing upstream LDE source tree and verify the checked-in
# default Sway shortcuts against the command list from this exact LDE version.
PREFIX=/usr DESTDIR="$tmp" sh "$REPO_ROOT/vendor/LDE/install.sh"
PYTHONPATH="$tmp/usr/lib/lde" PYTHONDONTWRITEBYTECODE=1 \
    python3 -m lde.cli --shortcuts > "$tmp/etc/sway/lde-shortcuts.generated"
cmp -s "$tmp/etc/sway/lde-shortcuts.generated" \
    "$REPO_ROOT/tools/alpine/defaults/sway-shortcuts.conf" || {
    echo "error: the checked-in Sway shortcuts are stale; refresh defaults/sway-shortcuts.conf" >&2
    exit 1
}
mv "$tmp/etc/sway/lde-shortcuts.generated" "$tmp/etc/sway/lde-shortcuts.conf"

# Keep the shipped defaults so updates can distinguish untouched system
# templates from administrator edits and offer .zenos-new files on conflicts.
install -d \
    "$tmp/usr/share/zenos/update-defaults/etc/sway" \
    "$tmp/usr/share/zenos/update-defaults/etc/xdg/xdg-desktop-portal"
cp -p "$tmp/etc/sway/config" \
    "$tmp/usr/share/zenos/update-defaults/etc/sway/config"
cp -p "$tmp/etc/sway/lde-shortcuts.conf" \
    "$tmp/usr/share/zenos/update-defaults/etc/sway/lde-shortcuts.conf"
cp -p "$tmp/etc/xdg/xdg-desktop-portal/sway-portals.conf" \
    "$tmp/usr/share/zenos/update-defaults/etc/xdg/xdg-desktop-portal/sway-portals.conf"
install -m 0644 "$REPO_ROOT/tools/alpine/zenos-version" \
    "$tmp/usr/share/zenos/version"

# Alpine's py3-wayland package ships core Wayland bindings; generate the
# wlroots layer-shell protocol used by LDE from the pinned upstream XML.
python_site=$(python3 -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
wayland_xml_dir=$(pkg-config --variable=pkgdatadir wayland-scanner 2>/dev/null || true)
[ -n "$wayland_xml_dir" ] || wayland_xml_dir=/usr/share/wayland
wayland_xml=$wayland_xml_dir/wayland.xml
[ -f "$wayland_xml" ] || {
    echo "error: Wayland core protocol XML was not found: $wayland_xml" >&2
    exit 1
}
wayland_protocols_dir=$(pkg-config --variable=pkgdatadir wayland-protocols 2>/dev/null || true)
[ -n "$wayland_protocols_dir" ] || wayland_protocols_dir=/usr/share/wayland-protocols
xdg_shell_xml=$wayland_protocols_dir/stable/xdg-shell/xdg-shell.xml
[ -f "$xdg_shell_xml" ] || {
    echo "error: stable xdg-shell protocol XML was not found: $xdg_shell_xml" >&2
    exit 1
}

# Generate in a private staging directory: do not overwrite py3-wayland's
# packaged core modules. The layer-shell XML refers to both wl_surface and
# xdg_popup, so scan core Wayland and stable xdg-shell alongside it.
protocol_stage=$tmp/protocol-stage
protocol_stage_dir=$protocol_stage/pywayland/protocol
mkdir -p "$protocol_stage_dir"
python3 -m pywayland.scanner \
    --output-dir "$protocol_stage_dir" \
    --input "$wayland_xml" "$xdg_shell_xml" \
    "$REPO_ROOT/tools/alpine/vendor/wlr-layer-shell-unstable-v1.xml"
# Exercise the generated protocols against py3-wayland's packaged core
# bindings, exactly as the live image will load them.
rm -rf "$protocol_stage_dir/wayland"
PYTHONDONTWRITEBYTECODE=1 \
    PYWAYLAND_PROTOCOL_STAGE=$protocol_stage_dir \
    PYTHONPATH="$tmp/usr/lib/lde:$protocol_stage" \
    python3 - <<'PY'
import os
import pywayland.protocol

pywayland.protocol.__path__.insert(0, os.environ["PYWAYLAND_PROTOCOL_STAGE"])
from pywayland.protocol.wlr_layer_shell_unstable_v1 import (
    ZwlrLayerShellV1,
    ZwlrLayerSurfaceV1,
)
from pywayland.protocol.xdg_shell import XdgPopup
from lde.backends.wayland import (
    _anchor_values,
    _keyboard_interactivity_value,
    _layer_value,
)

assert ZwlrLayerShellV1.name == "zwlr_layer_shell_v1"
assert ZwlrLayerSurfaceV1.anchor.top.value == 1
assert _layer_value("top") == ZwlrLayerShellV1.layer.top.value == 2
assert _keyboard_interactivity_value(False) == 0
assert _keyboard_interactivity_value(True) == 2
assert _anchor_values()["all"] == 15
assert XdgPopup.name == "xdg_popup"
print("Generated wlroots enums and LDE layer-shell bindings are ready")
PY
install -d "$tmp$python_site/pywayland/protocol"
cp -R \
    "$protocol_stage_dir/wlr_layer_shell_unstable_v1" \
    "$protocol_stage_dir/xdg_shell" \
    "$tmp$python_site/pywayland/protocol/"
rm -rf "$protocol_stage"

install -m 0644 "$REPO_ROOT/tools/alpine/c-os-packages.sh" \
    "$tmp/usr/local/lib/c-os-packages.sh"
install -m 0755 "$REPO_ROOT/tools/alpine/c-os-launcher" \
    "$tmp/usr/local/bin/c-os-launcher"
install -m 0755 "$REPO_ROOT/tools/alpine/c-os-app-center" \
    "$tmp/usr/local/bin/c-os-app-center"
install -m 0755 "$REPO_ROOT/tools/alpine/c-os-installer" \
    "$tmp/usr/local/bin/c-os-installer"
install -m 0755 "$REPO_ROOT/tools/alpine/c-os-i18n" \
    "$tmp/usr/local/bin/c-os-i18n"
install -m 0755 "$REPO_ROOT/tools/alpine/c-os-lde-session" \
    "$tmp/usr/local/bin/c-os-lde-session"
install -m 0755 "$REPO_ROOT/tools/alpine/c-os-install-root" \
    "$tmp/usr/local/sbin/c-os-install-root"
install -m 0755 "$REPO_ROOT/tools/alpine/c-os-live-session" \
    "$tmp/usr/local/sbin/c-os-live-session"
install -m 0755 "$REPO_ROOT/tools/alpine/c-os-user-session" \
    "$tmp/usr/local/sbin/c-os-user-session"
install -m 0755 "$REPO_ROOT/tools/alpine/c-os-sway-session" \
    "$tmp/usr/local/sbin/c-os-sway-session"
install -m 0755 "$REPO_ROOT/tools/alpine/c-os-update" \
    "$tmp/usr/local/sbin/c-os-update"

cat > "$tmp/usr/share/applications/c-os-launcher.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=ZenOS Launcher
Name[ru]=Средство запуска ZenOS
Name[es]=Lanzador de ZenOS
Comment=Open the ZenOS launcher, configure networking, or install the system
Comment[ru]=Запуск инструментов ZenOS, настройка сети и установка системы
Comment[es]=Abre las herramientas de ZenOS, configura la red o instala el sistema
Exec=foot -e c-os-launcher
Icon=preferences-system
Terminal=false
Categories=System;Settings;
EOF

cat > "$tmp/usr/share/applications/c-os-app-center.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=ZenOS App Center
Name[ru]=Центр приложений ZenOS
Name[es]=Centro de aplicaciones de ZenOS
Comment=Install applications and graphics support from Alpine repositories
Comment[ru]=Установка приложений и графических компонентов из репозиториев Alpine
Comment[es]=Instala aplicaciones y componentes gráficos desde los repositorios de Alpine
Exec=foot -e c-os-app-center
Icon=system-software-install
Terminal=false
Categories=System;Settings;
EOF

# NetworkManager needs eudev for complete device discovery and management.
# Emit a machine-readable DHCP result on serial when a serial console is
# present. The QEMU smoke test uses this to verify NetworkManager connectivity.
cat > "$tmp/etc/init.d/c-os-network-status" <<'EOF'
#!/sbin/openrc-run
description="Report ZenOS guest IPv4 status"

depend() {
    after networkmanager udev-postmount
}

start() {
    local addresses attempts
    attempts=0
    addresses=
    while [ "$attempts" -lt 20 ]; do
        addresses=$(ip -o -4 addr show scope global 2>/dev/null | \
            awk '{printf "%s=%s ", $2, $4}' || true)
        [ -n "$addresses" ] && break
        attempts=$((attempts + 1))
        sleep 1
    done

    if [ -n "$addresses" ]; then
        status="C_OS_NETWORK_IPV4=$addresses"
    else
        nm_service=$(rc-service networkmanager status 2>&1 | \
            tr '\n' ';' | cut -c 1-120 || true)
        udev_service=$(rc-service udev status 2>&1 | \
            tr '\n' ';' | cut -c 1-120 || true)
        udev_trigger=$(rc-service udev-trigger status 2>&1 | \
            tr '\n' ';' | cut -c 1-120 || true)
        udev_info=$(udevadm info --query=property --path=/sys/class/net/eth0 2>&1 | \
            tr '\n' ';' | cut -c 1-280 || true)
        nm_general=$(nmcli -t -f STATE,CONNECTIVITY general 2>&1 | \
            tr '\n' ';' | cut -c 1-160 || true)
        nm_devices=$(nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status 2>&1 | \
            tr '\n' ';' | cut -c 1-320 || true)
        links=$(ip -o link show 2>&1 | tr '\n' ';' | cut -c 1-320 || true)
        kernel_net=$(dmesg 2>/dev/null | \
            grep -E -i 'e1000|eth[0-9]|enp[0-9]|link is|firmware' | \
            tail -n 5 | tr '\n' ';' | cut -c 1-400 || true)
        status="C_OS_NETWORK_NO_IPV4 nm_service=$nm_service udev_service=$udev_service udev_trigger=$udev_trigger udev_info=$udev_info nm_general=$nm_general nm_devices=$nm_devices links=$links kernel_net=$kernel_net"
    fi
    if [ -c /dev/ttyS0 ]; then
        printf '%s\n' "$status" > /dev/ttyS0
    fi
    ebegin "$status"
    eend 0
}
EOF
chmod 0755 "$tmp/etc/init.d/c-os-network-status"

cat > "$tmp/etc/doas.conf" <<'EOF'
permit nopass c-os-live cmd /usr/local/sbin/c-os-install-root
permit nopass c-os-live cmd /usr/bin/nmtui
permit nopass c-os-live cmd /sbin/apk
permit nopass c-os-live cmd /sbin/reboot
permit nopass c-os-live cmd /sbin/poweroff
permit persist :wheel
EOF
chmod 0600 "$tmp/etc/doas.conf"

cat > "$tmp/usr/share/applications/zenos-network.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Сетевые подключения
Name[en]=Network Connections
Name[es]=Conexiones de red
Comment=Настроить Ethernet и Wi-Fi
Comment[en]=Configure Ethernet and Wi-Fi connections
Comment[es]=Configurar conexiones Ethernet y Wi-Fi
Exec=foot -e doas nmtui
Icon=network-wireless
Terminal=false
Categories=Network;Settings;
EOF

# Run eudev before NetworkManager; mdev and hwdrivers are disabled in inittab.
for service in devfs dmesg modloop udev udev-trigger udev-settle; do
    rc_add "$service" sysinit
done
for service in hwclock modules sysctl hostname bootmisc syslog; do
    rc_add "$service" boot
done
rc_add dbus default
rc_add udev-postmount default
rc_add networkmanager default
rc_add c-os-network-status default
for service in mount-ro killprocs savecache; do
    rc_add "$service" shutdown
done

# mkimage runs this generator from its staging directory and expects the
# archive to be written there as <hostname>.apkovl.tar.gz.
tar -czf "$HOSTNAME.apkovl.tar.gz" -C "$tmp" .
