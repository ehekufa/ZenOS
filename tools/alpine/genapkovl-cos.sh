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
    "$tmp/usr/share/applications"
chmod 0700 "$tmp/etc/NetworkManager/system-connections"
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

# NetworkManager owns wired and wireless links in both live and installed sessions.
cat > "$tmp/etc/inittab" <<'EOF'
# /etc/inittab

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

cat > "$tmp/etc/sway/config" <<'EOF'
set $mod Mod4
font monospace 10
# LDE draws the panel, application menu, and wallpaper; do not start Waybar or Wofi.

bindsym $mod+Shift+Return exec foot
bindsym $mod+Shift+Escape exec swaymsg exit
bindsym $mod+Shift+q kill

exec dbus-update-activation-environment --all
exec /usr/local/bin/c-os-lde-session
include /etc/sway/lde-shortcuts.conf
EOF

cat > "$tmp/etc/sway/c-os-installer.conf" <<'EOF'
include /etc/sway/config
exec c-os-installer
EOF

# Prefer the wlroots portal for screen capture and GTK for file chooser and
# other interfaces. c-os-user-session exports XDG_CURRENT_DESKTOP=sway:LDE.
cat > "$tmp/etc/xdg/xdg-desktop-portal/sway-portals.conf" <<'EOF'
[preferred]
default=gtk
org.freedesktop.impl.portal.Screenshot=wlr
org.freedesktop.impl.portal.ScreenCast=wlr
EOF

# Install the existing upstream LDE source tree and its generated Sway bindings.
PREFIX=/usr DESTDIR="$tmp" sh "$REPO_ROOT/vendor/LDE/install.sh"
PYTHONPATH="$tmp/usr/lib/lde" PYTHONDONTWRITEBYTECODE=1 \
    python3 -m lde.cli --shortcuts > "$tmp/etc/sway/lde-shortcuts.conf"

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

cat > "$tmp/usr/share/applications/c-os-launcher.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=ZenOS Launcher
Comment=Open the ZenOS launcher, configure networking, or install the system
Exec=foot -e c-os-launcher
Icon=preferences-system
Terminal=false
Categories=System;Settings;
EOF

cat > "$tmp/usr/share/applications/c-os-app-center.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=ZenOS App Center
Comment=Install applications and graphics support from Alpine repositories
Exec=foot -e c-os-app-center
Icon=system-software-install
Terminal=false
Categories=System;Settings;
EOF

# Some hardware discovery paths initially report Ethernet/Wi-Fi as unmanaged.
# Hand every physical network device to NetworkManager before the desktop starts.
cat > "$tmp/etc/init.d/c-os-networkmanager" <<'EOF'
#!/sbin/openrc-run
description="Ensure NetworkManager manages ZenOS Ethernet and Wi-Fi devices"

depend() {
    after networkmanager
}

start() {
    local devices device attempts output
    attempts=0
    devices=
    : > /run/c-os-networkmanager.status
    while [ "$attempts" -lt 10 ]; do
        devices=$(nmcli -t -f DEVICE,TYPE device status 2>/dev/null | \
            awk -F: '$2 == "ethernet" || $2 == "wifi" {print $1}' || true)
        [ -n "$devices" ] && break
        attempts=$((attempts + 1))
        sleep 1
    done
    if [ -z "$devices" ]; then
        printf '%s\n' 'No Ethernet or Wi-Fi devices detected by NetworkManager.' \
            > /run/c-os-networkmanager.status
        return 0
    fi

    ebegin "Enabling NetworkManager control of Ethernet and Wi-Fi devices"
    nmcli networking on >/dev/null 2>&1 || {
        printf '%s\n' 'nmcli networking on failed' > /run/c-os-networkmanager.status
        eend 1
        return 1
    }
    while IFS= read -r device; do
        [ -n "$device" ] || continue
        if output=$(nmcli device set "$device" managed yes 2>&1); then
            printf '%s=managed %s\n' "$device" "$output" >> /run/c-os-networkmanager.status
        else
            printf '%s=error %s\n' "$device" "$output" >> /run/c-os-networkmanager.status
            eerror "Could not mark $device as managed by NetworkManager: $output"
            eend 1
            return 1
        fi
    done <<DEVICE_LIST
$devices
DEVICE_LIST
    nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status 2>&1 | \
        tr '\n' ';' >> /run/c-os-networkmanager.status || true
    eend 0
}
EOF
chmod 0755 "$tmp/etc/init.d/c-os-networkmanager"

# Emit a machine-readable DHCP result on serial when a serial console is
# present. The QEMU smoke test uses this to verify NetworkManager connectivity.
cat > "$tmp/etc/init.d/c-os-network-status" <<'EOF'
#!/sbin/openrc-run
description="Report ZenOS guest IPv4 status"

depend() {
    after networkmanager c-os-networkmanager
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
        manager_service=$(rc-service c-os-networkmanager status 2>&1 | \
            tr '\n' ';' | cut -c 1-120 || true)
        manager_status=missing
        if [ -r /run/c-os-networkmanager.status ]; then
            manager_status=$(tr '\n' ';' < /run/c-os-networkmanager.status | \
                cut -c 1-360 || true)
        fi
        nm_general=$(nmcli -t -f STATE,CONNECTIVITY general 2>&1 | \
            tr '\n' ';' | cut -c 1-160 || true)
        nm_devices=$(nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status 2>&1 | \
            tr '\n' ';' | cut -c 1-320 || true)
        links=$(ip -o link show 2>&1 | tr '\n' ';' | cut -c 1-320 || true)
        kernel_net=$(dmesg 2>/dev/null | \
            grep -E -i 'e1000|eth[0-9]|enp[0-9]|link is|firmware' | \
            tail -n 5 | tr '\n' ';' | cut -c 1-400 || true)
        status="C_OS_NETWORK_NO_IPV4 nm_service=$nm_service manager_service=$manager_service manager_status=$manager_status nm_general=$nm_general nm_devices=$nm_devices links=$links kernel_net=$kernel_net"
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
Comment=Настроить Ethernet и Wi-Fi
Comment[en]=Configure Ethernet and Wi-Fi connections
Exec=foot -e doas nmtui
Icon=network-wireless
Terminal=false
Categories=Network;Settings;
EOF

# NetworkManager handles Ethernet and Wi-Fi from the first live boot.
for service in devfs dmesg mdev hwdrivers modloop; do
    rc_add "$service" sysinit
done
for service in hwclock modules sysctl hostname bootmisc syslog; do
    rc_add "$service" boot
done
rc_add dbus default
rc_add networkmanager default
rc_add c-os-networkmanager default
rc_add c-os-network-status default
for service in mount-ro killprocs savecache; do
    rc_add "$service" shutdown
done

# mkimage runs this generator from its staging directory and expects the
# archive to be written there as <hostname>.apkovl.tar.gz.
tar -czf "$HOSTNAME.apkovl.tar.gz" -C "$tmp" .
