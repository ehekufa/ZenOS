#!/usr/bin/env python3
"""Exercise the ZenOS UEFI dual-boot installer against a disposable QEMU disk."""

from __future__ import annotations

import argparse
import io
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time


ESP_GUID = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
LINUX_GUID = "0fc63daf-8483-4772-8e79-3d69d8477de4"
WINDOWS_SENTINEL = b"ZENOS QEMU TEST WINDOWS BOOT MANAGER\n"
FALLBACK_SENTINEL = b"ZENOS QEMU TEST ORIGINAL EFI FALLBACK\n"

TEST_INSTALLER = r'''#!/bin/sh
set -eu

ROOT_HELPER=/usr/local/sbin/c-os-install-root
ESP_MOUNT=
ROOT_MOUNT=
CONFIG_FILE=
EFI_VARS_PATH=/sys/firmware/efi/efivars
EFIVARS_MOUNTED=0

serial() {
    [ -c /dev/ttyS0 ] || return 0
    printf '%s\n' "$1" > /dev/ttyS0
}

fail_test() {
    reason=$1
    if [ -f /run/c-os-qemu-dualboot-install.log ]; then
        {
            printf '%s\n' C_OS_DUALBOOT_TEST_INSTALL_LOG_BYTES
            wc -c < /run/c-os-qemu-dualboot-install.log
            printf '%s\n' C_OS_DUALBOOT_TEST_INSTALL_LOG_TAIL_BEGIN
            tail -c 2500 /run/c-os-qemu-dualboot-install.log
            printf '\n%s\n' C_OS_DUALBOOT_TEST_INSTALL_LOG_TAIL_END
        } > /dev/ttyS0 2>/dev/null || true
    fi
    serial "C_OS_DUALBOOT_TEST_FAIL=$reason"
    exit 1
}

cleanup() {
    [ -z "$ESP_MOUNT" ] || umount "$ESP_MOUNT" >/dev/null 2>&1 || true
    [ -z "$ROOT_MOUNT" ] || umount "$ROOT_MOUNT" >/dev/null 2>&1 || true
    [ -z "$CONFIG_FILE" ] || rm -f "$CONFIG_FILE"
    [ "$EFIVARS_MOUNTED" -eq 0 ] || umount "$EFI_VARS_PATH" >/dev/null 2>&1 || true
    [ -z "$ESP_MOUNT" ] || rmdir "$ESP_MOUNT" 2>/dev/null || true
    [ -z "$ROOT_MOUNT" ] || rmdir "$ROOT_MOUNT" 2>/dev/null || true
}
trap cleanup EXIT HUP INT TERM

serial C_OS_DUALBOOT_TEST_STARTED
[ -x "$ROOT_HELPER" ] || fail_test missing_root_helper
[ -b /dev/vda ] && [ -b /dev/vda1 ] && [ -b /dev/vda2 ] || fail_test missing_test_disk
id c-os-live >/dev/null 2>&1 || \
    adduser -D -h /home/c-os-live -s /bin/ash c-os-live || fail_test create_live_user

# Make sure the live image can resolve the requested dual-boot packages before
# seeding the disposable OVMF variables. efibootmgr is installed on demand by
# the real installer, not included in the production live package set.
if ! "$ROOT_HELPER" --preflight-dualboot > /run/c-os-qemu-dualboot-install.log 2>&1; then
    fail_test preflight
fi
apk add --no-progress efibootmgr >> /run/c-os-qemu-dualboot-install.log 2>&1 || \
    fail_test install_efibootmgr

# Alpine may leave efivarfs unmounted in a minimal live session. Mount it only
# for this disposable VM so efibootmgr can seed and verify its Windows entry.
if ! awk -v path="$EFI_VARS_PATH" \
    '$2 == path && $3 == "efivarfs" { mounted = 1 }
     END { exit mounted ? 0 : 1 }' /proc/mounts; then
    [ -d "$EFI_VARS_PATH" ] || fail_test missing_efivarfs_mountpoint
    mount -t efivarfs -o nosuid,nodev,noexec efivarfs "$EFI_VARS_PATH" || \
        fail_test mount_efivarfs
    EFIVARS_MOUNTED=1
fi

# Seed an existing Windows firmware entry. The installer must leave it intact
# while adding a separate ZenOS entry to this disposable OVMF variable store.
efibootmgr -c -d /dev/vda -p 1 -L 'Windows Boot Manager' \
    -l '\EFI\Microsoft\Boot\bootmgfw.efi' || fail_test seed_windows_nvram_entry

CONFIG_FILE=$(mktemp /run/c-os-installer-config.XXXXXX) || fail_test config_file
chmod 0600 "$CONFIG_FILE"
printf '%s\n' /dev/vda2 /dev/vda1 qemu-test 'QEMU Test' c-os-qemu 'QemuTestPass123' > "$CONFIG_FILE"
chown c-os-live "$CONFIG_FILE" || fail_test config_owner

if ! "$ROOT_HELPER" --install-dualboot "$CONFIG_FILE" > /run/c-os-qemu-dualboot-install.log 2>&1; then
    fail_test installer
fi
rm -f "$CONFIG_FILE"
CONFIG_FILE=

ESP_MOUNT=$(mktemp -d /run/c-os-qemu-test-esp.XXXXXX) || fail_test esp_mountpoint
mount -t vfat -o ro,nosuid,nodev,noexec /dev/vda1 "$ESP_MOUNT" || fail_test mount_esp
printf '%s\n' 'ZENOS QEMU TEST WINDOWS BOOT MANAGER' | \
    cmp - "$ESP_MOUNT/EFI/Microsoft/Boot/bootmgfw.efi" || fail_test windows_file_changed
printf '%s\n' 'ZENOS QEMU TEST ORIGINAL EFI FALLBACK' | \
    cmp - "$ESP_MOUNT/EFI/BOOT/BOOTX64.EFI" || fail_test fallback_file_changed
[ -s "$ESP_MOUNT/EFI/ZenOS/grubx64.efi" ] || fail_test missing_zenos_efi_loader
umount "$ESP_MOUNT" || fail_test unmount_esp
rmdir "$ESP_MOUNT"
ESP_MOUNT=

ROOT_MOUNT=$(mktemp -d /run/c-os-qemu-test-root.XXXXXX) || fail_test root_mountpoint
mount -t ext4 -o ro,noload /dev/vda2 "$ROOT_MOUNT" || fail_test mount_installed_root
[ -s "$ROOT_MOUNT/boot/grub/grub.cfg" ] || fail_test missing_grub_config
grep -Fq 'NAME="ZenOS"' "$ROOT_MOUNT/etc/os-release" || fail_test missing_zenos_os_release
grep -Fq 'PRETTY_NAME="ZenOS Linux' "$ROOT_MOUNT/etc/os-release" || fail_test wrong_zenos_pretty_name
grep -Fq 'GRUB_DISTRIBUTOR="ZenOS"' "$ROOT_MOUNT/etc/default/grub" || fail_test wrong_zenos_grub_branding
for package in glibc glibc-bin glibc-dev glibc-i18n; do
    grep -Fxq "$package" "$ROOT_MOUNT/etc/apk/world" || fail_test "missing_world_package_$package"
    grep -Fqx "P:$package" "$ROOT_MOUNT/lib/apk/db/installed" || \
        fail_test "missing_installed_package_$package"
done
[ -L "$ROOT_MOUNT/lib/ld-linux-x86-64.so.2" ] || fail_test missing_glibc_loader
[ -s "$ROOT_MOUNT/usr/glibc-compat/lib/ld-linux-x86-64.so.2" ] || \
    fail_test missing_glibc_loader_payload
glibc_loader_version=$(chroot "$ROOT_MOUNT" /lib/ld-linux-x86-64.so.2 --version 2>&1) || \
    fail_test cannot_execute_glibc_loader
printf '%s\n' "$glibc_loader_version" | grep -Fq '2.44' || fail_test wrong_glibc_loader_version
[ -s "$ROOT_MOUNT/usr/glibc-compat/lib/libc.so.6" ] || fail_test missing_glibc_libc
[ -s "$ROOT_MOUNT/usr/share/zenos/glibc-apk/x86_64/APKINDEX.tar.gz" ] || fail_test missing_glibc_repository
glibc_i18n_found=0
for glibc_i18n_apk in "$ROOT_MOUNT"/usr/share/zenos/glibc-apk/x86_64/glibc-i18n-2.44-r*.apk; do
    [ -s "$glibc_i18n_apk" ] || continue
    glibc_i18n_found=1
    break
done
[ "$glibc_i18n_found" -eq 1 ] || fail_test missing_glibc_i18n_apk
glibc_dev_found=0
for glibc_dev_apk in "$ROOT_MOUNT"/usr/share/zenos/glibc-apk/x86_64/glibc-dev-2.44-r*.apk; do
    [ -s "$glibc_dev_apk" ] || continue
    glibc_dev_found=1
    break
done
[ "$glibc_dev_found" -eq 1 ] || fail_test missing_glibc_dev_apk
[ -s "$ROOT_MOUNT/etc/apk/keys/alpine-packaging-rsa.pub" ] || fail_test missing_glibc_signing_key
grep -Fq 'file:///usr/share/zenos/glibc-apk' "$ROOT_MOUNT/etc/apk/repositories" || \
    fail_test missing_glibc_repository_config
grep -Fq 'ZenOS' "$ROOT_MOUNT/boot/grub/grub.cfg" || fail_test missing_zenos_grub_menuentry
grep -Fq 'vmlinuz-lts' "$ROOT_MOUNT/boot/grub/grub.cfg" || fail_test missing_linux_menuentry
grep -Fq "menuentry 'Windows Boot Manager'" "$ROOT_MOUNT/boot/grub/grub.cfg" || fail_test missing_windows_menuentry
grep -Fq 'chainloader /EFI/Microsoft/Boot/bootmgfw.efi' \
    "$ROOT_MOUNT/boot/grub/grub.cfg" || fail_test missing_windows_chainloader
grep -Fq '/boot/efi' "$ROOT_MOUNT/etc/fstab" || fail_test missing_esp_fstab_entry
umount "$ROOT_MOUNT" || fail_test unmount_root
rmdir "$ROOT_MOUNT"
ROOT_MOUNT=

efibootmgr -v > /run/c-os-qemu-dualboot-efibootmgr.log 2>&1 || fail_test read_uefi_entries
grep -Fq 'Windows Boot Manager' /run/c-os-qemu-dualboot-efibootmgr.log || fail_test lost_windows_nvram_entry
grep -Fq 'ZenOS' /run/c-os-qemu-dualboot-efibootmgr.log || fail_test missing_zenos_nvram_entry
grep -Fq '\EFI\ZenOS\grubx64.efi' /run/c-os-qemu-dualboot-efibootmgr.log || fail_test wrong_zenos_nvram_path
sfdisk --dump /dev/vda > /run/c-os-qemu-dualboot-partitions.after || fail_test read_partition_table
serial C_OS_DUALBOOT_TEST_PASS
exit 0
'''

TEST_OPENRC = r'''#!/sbin/openrc-run
description="Run the disposable ZenOS dual-boot QEMU integration test"

depend() {
    after networkmanager c-os-network-status
}

start() {
    /usr/local/sbin/c-os-qemu-dualboot-test
}
'''


def run(
    command: list[str],
    *,
    input_text: str | None = None,
    timeout: int = 60,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        input=input_text,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
        check=False,
    )
    if check and result.returncode:
        raise RuntimeError(
            f"command failed with status {result.returncode}: {' '.join(command)}\n"
            f"{result.stdout[-5000:]}"
        )
    return result


def privileged_command(command: list[str]) -> list[str]:
    if os.geteuid() == 0:
        return command
    sudo = shutil.which("sudo")
    if not sudo:
        raise RuntimeError("sudo is required to prepare and inspect the QEMU test disk")
    return [sudo, "-n", *command]


def require_commands(args: argparse.Namespace) -> str:
    required = (
        "xorriso",
        "sfdisk",
        "losetup",
        "mkfs.vfat",
        "mount",
        "umount",
    )
    missing = [name for name in required if not shutil.which(name)]
    if missing:
        raise RuntimeError("missing QEMU dual-boot test tools: " + ", ".join(missing))
    qemu = shutil.which(args.qemu)
    if not qemu:
        raise RuntimeError(f"QEMU executable not found: {args.qemu}")
    return qemu


def find_ovmf_pair() -> tuple[pathlib.Path, pathlib.Path]:
    roots = (pathlib.Path("/usr/share/OVMF"), pathlib.Path("/usr/share/edk2/ovmf"))
    pairs = (
        ("OVMF_CODE_4M.fd", "OVMF_VARS_4M.fd"),
        ("OVMF_CODE.fd", "OVMF_VARS.fd"),
        ("OVMF_CODE.secboot.fd", "OVMF_VARS.fd"),
        ("OVMF_CODE.ms.fd", "OVMF_VARS.fd"),
    )
    for root in roots:
        for code_name, vars_name in pairs:
            code = root / code_name
            variables = root / vars_name
            if code.is_file() and variables.is_file():
                return code, variables
    raise RuntimeError("OVMF UEFI firmware not found; install the ovmf package")


def normalize_tar_name(name: str) -> str:
    return name[2:] if name.startswith("./") else name.lstrip("/")


def minimal_test_manifest(content: bytes) -> bytes:
    pattern = re.compile(rb'(?ms)^C_OS_DESKTOP_PACKAGES=".*?^"\n')
    replacement = b'C_OS_DESKTOP_PACKAGES="\nalpine-conf ca-certificates\n"\n'
    updated, count = pattern.subn(replacement, content, count=1)
    if count != 1:
        raise RuntimeError("could not make the QEMU test package manifest minimal")
    return updated


def build_test_overlay(source: pathlib.Path, destination: pathlib.Path) -> None:
    with tarfile.open(source, "r:gz") as archive:
        entries: list[tuple[tarfile.TarInfo, bytes | None]] = []
        manifest_found = False
        existing_names: set[str] = set()
        for member in archive.getmembers():
            normalized = normalize_tar_name(member.name)
            existing_names.add(normalized)
            payload = None
            if member.isfile():
                stream = archive.extractfile(member)
                if stream is None:
                    raise RuntimeError(f"could not read overlay member {member.name}")
                payload = stream.read()
                if normalized == "usr/local/lib/c-os-packages.sh":
                    payload = minimal_test_manifest(payload)
                    member.size = len(payload)
                    manifest_found = True
            entries.append((member, payload))

    if not manifest_found:
        raise RuntimeError("live ISO overlay is missing c-os-packages.sh")
    new_paths = {
        "etc/init.d/c-os-qemu-dualboot-test",
        "etc/runlevels/default/c-os-qemu-dualboot-test",
        "usr/local/sbin/c-os-qemu-dualboot-test",
    }
    if new_paths & existing_names:
        raise RuntimeError("the ISO overlay already contains QEMU test-only files")

    def file_member(name: str, content: bytes, mode: int) -> tuple[tarfile.TarInfo, bytes]:
        member = tarfile.TarInfo("./" + name)
        member.mode = mode
        member.uid = member.gid = 0
        member.uname = member.gname = "root"
        member.size = len(content)
        member.mtime = 0
        return member, content

    service_link = tarfile.TarInfo("./etc/runlevels/default/c-os-qemu-dualboot-test")
    service_link.type = tarfile.SYMTYPE
    service_link.linkname = "/etc/init.d/c-os-qemu-dualboot-test"
    service_link.mode = 0o777
    service_link.uid = service_link.gid = 0
    service_link.mtime = 0
    entries.extend(
        (
            file_member(
                "etc/init.d/c-os-qemu-dualboot-test",
                TEST_OPENRC.encode(),
                0o755,
            ),
            (service_link, None),
            file_member(
                "usr/local/sbin/c-os-qemu-dualboot-test",
                TEST_INSTALLER.encode(),
                0o755,
            ),
        )
    )
    with tarfile.open(destination, "w:gz", format=tarfile.PAX_FORMAT) as updated:
        for member, payload in entries:
            stream = io.BytesIO(payload) if payload is not None else None
            updated.addfile(member, stream)


def create_test_iso(iso: pathlib.Path, work_dir: pathlib.Path) -> pathlib.Path:
    xorriso = shutil.which("xorriso")
    if not xorriso:
        raise RuntimeError("xorriso is required to create the test-only ISO overlay")
    original_overlay = work_dir / "zenos.apkovl.original.tar.gz"
    updated_overlay = work_dir / "zenos.apkovl.test.tar.gz"
    test_iso = work_dir / "zenos-dualboot-test.iso"
    run(
        [
            xorriso,
            "-osirrox",
            "on",
            "-indev",
            str(iso),
            "-extract",
            "/zenos.apkovl.tar.gz",
            str(original_overlay),
        ]
    )
    build_test_overlay(original_overlay, updated_overlay)
    run(
        [
            xorriso,
            "-indev",
            str(iso),
            "-outdev",
            str(test_iso),
            "-boot_image",
            "any",
            "replay",
            "-map",
            str(updated_overlay),
            "/zenos.apkovl.tar.gz",
            "-commit",
        ],
        timeout=180,
    )
    if not test_iso.is_file() or test_iso.stat().st_size < iso.stat().st_size // 2:
        raise RuntimeError("xorriso did not create a complete bootable test ISO")
    return test_iso


def prepare_test_disk(disk_image: pathlib.Path, work_dir: pathlib.Path) -> str:
    with disk_image.open("wb") as stream:
        stream.truncate(16 * 1024**3)
    sfdisk = shutil.which("sfdisk")
    assert sfdisk
    partition_script = (
        "label: gpt\n"
        "unit: sectors\n"
        "\n"
        f"start=2048, size=1048576, type={ESP_GUID}, name=\"Windows ESP\"\n"
        f"start=1050624, type={LINUX_GUID}, name=\"ZENOS_ROOT\"\n"
    )
    run([sfdisk, "--wipe", "always", "--wipe-partitions", "always", str(disk_image)], input_text=partition_script)
    table_before = run([sfdisk, "--dump", str(disk_image)]).stdout

    loop_device = run(
        privileged_command([shutil.which("losetup") or "losetup", "--find", "--show", "--partscan", str(disk_image)])
    ).stdout.strip().splitlines()[-1]
    mounted = False
    mount_dir = work_dir / "host-esp"
    mount_dir.mkdir()
    try:
        esp_device = pathlib.Path(loop_device + "p1")
        root_device = pathlib.Path(loop_device + "p2")
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not (esp_device.exists() and root_device.exists()):
            time.sleep(0.1)
        if not esp_device.exists() or not root_device.exists():
            raise RuntimeError(f"loop partition devices were not created for {loop_device}")
        run(privileged_command([shutil.which("mkfs.vfat") or "mkfs.vfat", "-F", "32", str(esp_device)]))
        uid = os.getuid()
        gid = os.getgid()
        run(
            privileged_command(
                [
                    shutil.which("mount") or "mount",
                    "-t",
                    "vfat",
                    "-o",
                    f"uid={uid},gid={gid},umask=022",
                    str(esp_device),
                    str(mount_dir),
                ]
            )
        )
        mounted = True
        windows_dir = mount_dir / "EFI" / "Microsoft" / "Boot"
        fallback_dir = mount_dir / "EFI" / "BOOT"
        windows_dir.mkdir(parents=True)
        fallback_dir.mkdir(parents=True)
        (windows_dir / "bootmgfw.efi").write_bytes(WINDOWS_SENTINEL)
        (fallback_dir / "BOOTX64.EFI").write_bytes(FALLBACK_SENTINEL)
        run(privileged_command([shutil.which("sync") or "sync"]))
    finally:
        if mounted:
            run(privileged_command([shutil.which("umount") or "umount", str(mount_dir)]), check=False)
        run(privileged_command([shutil.which("losetup") or "losetup", "-d", loop_device]), check=False)
        try:
            mount_dir.rmdir()
        except OSError:
            pass
    return table_before


def inspect_installed_test_disk(
    disk_image: pathlib.Path,
    work_dir: pathlib.Path,
    table_before: str,
) -> None:
    sfdisk = shutil.which("sfdisk")
    assert sfdisk
    table_after = run([sfdisk, "--dump", str(disk_image)]).stdout
    if table_after != table_before:
        raise RuntimeError("the QEMU installer modified the test disk partition table")

    loop_device = run(
        privileged_command([shutil.which("losetup") or "losetup", "--find", "--show", "--partscan", str(disk_image)])
    ).stdout.strip().splitlines()[-1]
    esp_mount = work_dir / "verify-esp"
    root_mount = work_dir / "verify-root"
    esp_mount.mkdir()
    root_mount.mkdir()
    esp_mounted = root_mounted = False
    try:
        esp_device = pathlib.Path(loop_device + "p1")
        root_device = pathlib.Path(loop_device + "p2")
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not (esp_device.exists() and root_device.exists()):
            time.sleep(0.1)
        if not esp_device.exists() or not root_device.exists():
            raise RuntimeError(f"loop partition devices were not recreated for {loop_device}")
        run(
            privileged_command(
                [
                    shutil.which("mount") or "mount",
                    "-t",
                    "vfat",
                    "-o",
                    "ro,nosuid,nodev,noexec",
                    str(esp_device),
                    str(esp_mount),
                ]
            )
        )
        esp_mounted = True
        windows_loader = esp_mount / "EFI" / "Microsoft" / "Boot" / "bootmgfw.efi"
        fallback_loader = esp_mount / "EFI" / "BOOT" / "BOOTX64.EFI"
        zenos_loader = esp_mount / "EFI" / "ZenOS" / "grubx64.efi"
        if windows_loader.read_bytes() != WINDOWS_SENTINEL:
            raise RuntimeError("the Windows Boot Manager file changed on the ESP")
        if fallback_loader.read_bytes() != FALLBACK_SENTINEL:
            raise RuntimeError("the existing EFI/BOOT fallback loader changed")
        if not zenos_loader.is_file() or zenos_loader.stat().st_size == 0:
            raise RuntimeError("the ZenOS EFI loader was not installed in EFI/ZenOS")
        run(privileged_command([shutil.which("umount") or "umount", str(esp_mount)]))
        esp_mounted = False

        run(
            privileged_command(
                [
                    shutil.which("mount") or "mount",
                    "-t",
                    "ext4",
                    "-o",
                    "ro,noload",
                    str(root_device),
                    str(root_mount),
                ]
            )
        )
        root_mounted = True
        grub_cfg = root_mount / "boot" / "grub" / "grub.cfg"
        if not grub_cfg.is_file():
            raise RuntimeError("the installed root partition has no GRUB configuration")
        grub_text = run(
            privileged_command([shutil.which("cat") or "cat", str(grub_cfg)])
        ).stdout
        for expected in (
            "vmlinuz-lts",
            "Windows Boot Manager",
            "chainloader /EFI/Microsoft/Boot/bootmgfw.efi",
        ):
            if expected not in grub_text:
                raise RuntimeError(f"the generated GRUB menu is missing {expected!r}")
        fstab_path = root_mount / "etc" / "fstab"
        fstab = run(
            privileged_command([shutil.which("cat") or "cat", str(fstab_path)])
        ).stdout
        if "/boot/efi" not in fstab:
            raise RuntimeError("the installed system does not mount the existing ESP")
    finally:
        if root_mounted:
            run(privileged_command([shutil.which("umount") or "umount", str(root_mount)]), check=False)
        if esp_mounted:
            run(privileged_command([shutil.which("umount") or "umount", str(esp_mount)]), check=False)
        run(privileged_command([shutil.which("losetup") or "losetup", "-d", loop_device]), check=False)
        for mount_dir in (esp_mount, root_mount):
            try:
                mount_dir.rmdir()
            except OSError:
                pass


def stop_process(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def run_qemu_install(
    qemu: str,
    iso: pathlib.Path,
    disk_image: pathlib.Path,
    output_dir: pathlib.Path,
    timeout_seconds: int,
) -> None:
    code, vars_template = find_ovmf_pair()
    vars_copy = output_dir / "OVMF_VARS.test.fd"
    shutil.copyfile(vars_template, vars_copy)
    serial_log = output_dir / "serial.log"
    qemu_log = output_dir / "qemu.log"
    for path in (serial_log, qemu_log):
        path.unlink(missing_ok=True)

    command = [
        qemu,
        "-machine",
        "q35,accel=kvm:tcg",
        "-cpu",
        "max",
        "-m",
        "4096",
        "-smp",
        "4",
        "-drive",
        f"if=pflash,format=raw,unit=0,readonly=on,file={code}",
        "-drive",
        f"if=pflash,format=raw,unit=1,file={vars_copy}",
        "-drive",
        f"file={disk_image},if=virtio,format=raw",
        "-drive",
        f"file={iso},media=cdrom,readonly=on",
        "-boot",
        "order=d",
        "-display",
        "none",
        "-monitor",
        "none",
        "-serial",
        f"file:{serial_log}",
        "-netdev",
        "user,id=net0",
        "-device",
        "e1000,netdev=net0",
    ]
    with qemu_log.open("wb") as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        try:
            print(
                f"Booting the UEFI installer in QEMU; waiting up to {timeout_seconds} seconds for the test result.",
                flush=True,
            )
            deadline = time.monotonic() + timeout_seconds
            last_report = time.monotonic()
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(
                        f"QEMU exited with status {process.returncode} before the installer test completed; "
                        f"see {serial_log} and {qemu_log}"
                    )
                serial = serial_log.read_bytes() if serial_log.exists() else b""
                if b"C_OS_DUALBOOT_TEST_PASS" in serial:
                    print(f"Guest integration test passed; serial log: {serial_log}", flush=True)
                    return
                if b"C_OS_DUALBOOT_TEST_FAIL=" in serial:
                    tail = " | ".join(
                        line.decode("utf-8", "replace")
                        for line in serial.splitlines()[-30:]
                    )
                    raise RuntimeError(
                        f"guest dual-boot installer test failed: {tail}; see {serial_log} and {qemu_log}"
                    )
                if time.monotonic() - last_report >= 60:
                    last_line = serial.splitlines()[-1].decode("utf-8", "replace") if serial else "waiting for guest"
                    print(f"QEMU is still running: {last_line[:180]}", flush=True)
                    last_report = time.monotonic()
                time.sleep(2)
            serial = serial_log.read_bytes() if serial_log.exists() else b""
            tail = " | ".join(
                line.decode("utf-8", "replace") for line in serial.splitlines()[-30:]
            )
            raise RuntimeError(
                f"dual-boot installer test timed out after {timeout_seconds} seconds: "
                f"{tail}; see {serial_log} and {qemu_log}"
            )
        finally:
            stop_process(process)
            vars_copy.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iso", required=True, type=pathlib.Path)
    parser.add_argument("--output-dir", required=True, type=pathlib.Path)
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--qemu", default="qemu-system-x86_64")
    args = parser.parse_args()
    if not 60 <= args.timeout <= 3600:
        parser.error("--timeout must be between 60 and 3600 seconds")
    iso = args.iso.resolve()
    if not iso.is_file() or iso.stat().st_size == 0:
        parser.error(f"ISO is missing or empty: {iso}")
    qemu = require_commands(args)
    find_ovmf_pair()
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="c-os-dualboot-qemu-") as temp_name:
        work_dir = pathlib.Path(temp_name)
        disk_image = work_dir / "dualboot-test-disk.img"
        table_before = prepare_test_disk(disk_image, work_dir)
        test_iso = create_test_iso(iso, work_dir)
        run_qemu_install(qemu, test_iso, disk_image, output_dir, args.timeout)
        inspect_installed_test_disk(disk_image, work_dir, table_before)

    print("QEMU dual-boot test passed: the GPT table, Windows loader, and EFI fallback were preserved.")
    print(f"Serial log: {output_dir / 'serial.log'}")
    print(f"QEMU log: {output_dir / 'qemu.log'}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        message = f"QEMU dual-boot test failed: {error}"
        print(message, file=sys.stderr)
        annotation = (
            message.replace("%", "%25")
            .replace("\r", "%0D")
            .replace("\n", "%0A")
        )
        print(f"::error title=QEMU dual-boot test::{annotation}", file=sys.stderr)
        raise SystemExit(1)
