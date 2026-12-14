# Shared Alpine package IDs for the live and installed ZenOS systems.
# Source from build-image.sh, mkimg.zz_c_os.sh, and c-os-install-root.
# Keep this file to assignments only so it is safe to source in Alpine ash.

C_OS_LIVE_PACKAGES="
alpine-base alpine-conf ca-certificates

iproute2-minimal blkid iw wireless-regdb

dbus dbus-openrc doas dialog zenity
networkmanager networkmanager-openrc networkmanager-cli networkmanager-tui networkmanager-wifi
eudev eudev-openrc udev-init-scripts udev-init-scripts-openrc
wpa_supplicant
foot xwayland
mesa-dri-gallium mesa-egl mesa-gl mesa-gles mesa-gbm
mesa-vulkan-swrast vulkan-loader
seatd seatd-openrc sway swayidle swaylock
python3 py3-cffi py3-pillow py3-wayland font-dejavu
"

# Installed desktop packages: Alpine's broad firmware set, usable Wi-Fi,
# NetworkManager controls, Mesa drivers, Flatpak, PipeWire, and wlroots portals.
C_OS_DESKTOP_PACKAGES="
alpine-conf ca-certificates doas
python3 py3-cffi py3-pillow py3-wayland font-dejavu

dbus dbus-openrc
networkmanager networkmanager-openrc networkmanager-cli networkmanager-tui networkmanager-wifi
eudev eudev-openrc udev-init-scripts udev-init-scripts-openrc
wpa_supplicant wireless-regdb iw linux-firmware
seatd seatd-openrc sway swayidle swaylock foot xwayland
mesa-dri-gallium mesa-egl mesa-gl mesa-gles mesa-gbm
mesa-vulkan-swrast mesa-vulkan-ati mesa-vulkan-intel mesa-vulkan-nouveau
mesa-vulkan-virtio vulkan-loader

greetd greetd-openrc greetd-agreety pam-rundir
thunar mousepad xarchiver
flatpak
pipewire pipewire-alsa pipewire-pulse wireplumber
xdg-desktop-portal xdg-desktop-portal-wlr xdg-desktop-portal-gtk
grim slurp
"

# Pinned third-party APKs providing the host glibc runtime and development files
# alongside musl. Do not install gcompat alongside them; it overlaps glibc ABI paths.
# The signed local repository is assembled from hash-pinned assets during image build.
C_OS_GLIBC_PACKAGES="glibc glibc-bin glibc-dev glibc-i18n"

C_OS_DISK_PACKAGES="sfdisk e2fsprogs linux-lts syslinux grub-efi dosfstools"

# Tools used only by the UEFI dual-boot path. blkid is also in the live image
# so the GUI can identify GPT Linux and EFI System partitions without changing
# any disk; efibootmgr is installed only when the user confirms this mode.
C_OS_DUALBOOT_PACKAGES="blkid efibootmgr"

C_OS_OPTIONAL_PACKAGES="
firefox falkon netsurf thunderbird aerc
dino nheko mumble weechat profanity irssi mpv wf-recorder
vulkan-tools
"
