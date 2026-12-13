# Shared Alpine package IDs for the live and installed C_OS systems.
# Source from build-image.sh, mkimg.zz_c_os.sh, and c-os-install-root.
# Keep this file to assignments only so it is safe to source in Alpine ash.

C_OS_LIVE_PACKAGES="
alpine-base alpine-conf ca-certificates

dhcpcd ifupdown-ng iproute2-minimal blkid

dbus dbus-openrc doas dialog zenity
foot xwayland
mesa-dri-gallium mesa-egl mesa-gl mesa-gles mesa-gbm
mesa-vulkan-swrast vulkan-loader
seatd seatd-openrc sway swayidle swaylock
python3 py3-cffi py3-pillow py3-wayland font-dejavu
"

C_OS_DESKTOP_PACKAGES="
alpine-conf ca-certificates doas
python3 py3-cffi py3-pillow py3-wayland font-dejavu

dbus dbus-openrc
networkmanager networkmanager-openrc
seatd seatd-openrc sway swayidle swaylock foot xwayland
mesa-dri-gallium mesa-egl mesa-gl mesa-gles mesa-gbm
mesa-vulkan-swrast vulkan-loader

greetd greetd-openrc greetd-agreety pam-rundir
thunar mousepad xarchiver

# Flatpak uses isolated runtimes; gcompat provides a separate but partial
# glibc ABI compatibility layer for selected native binaries.
flatpak gcompat

# Audio, PulseAudio compatibility, Sway portals, and wlroots screen capture.
pipewire pipewire-alsa pipewire-pulse wireplumber
xdg-desktop-portal xdg-desktop-portal-wlr xdg-desktop-portal-gtk
# xdg-desktop-portal-wlr invokes grim for screenshots and slurp for selection.
grim slurp
"

C_OS_DISK_PACKAGES="sfdisk e2fsprogs linux-virt syslinux grub-efi dosfstools"

# Tools used only by the UEFI dual-boot path. blkid is also in the live image
# so the GUI can identify GPT Linux and EFI System partitions without changing
# any disk; efibootmgr is installed only when the user confirms this mode.
C_OS_DUALBOOT_PACKAGES="blkid efibootmgr"

C_OS_OPTIONAL_PACKAGES="
firefox falkon netsurf thunderbird aerc
dino nheko mumble weechat profanity irssi mpv wf-recorder
mesa-vulkan-ati mesa-vulkan-intel mesa-vulkan-nouveau mesa-vulkan-virtio
vulkan-tools
linux-firmware-amdgpu linux-firmware-intel linux-firmware-nvidia
linux-firmware-realtek linux-firmware-brcm linux-firmware-ath10k
linux-firmware-ath11k linux-firmware-ath12k linux-firmware-mediatek
iw wpa_supplicant
"
