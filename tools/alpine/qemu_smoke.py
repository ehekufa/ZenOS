#!/usr/bin/env python3
"""Boot the generated Alpine ISO under QEMU and capture its display/serial output."""

from __future__ import annotations

import argparse
import base64
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time


def read_monitor_prompt(monitor: socket.socket, timeout: float = 8.0) -> bytes:
    monitor.settimeout(timeout)
    data = bytearray()
    prompt = b"(qemu) "
    while prompt not in data:
        chunk = monitor.recv(4096)
        if not chunk:
            raise RuntimeError("QEMU monitor closed before returning a prompt")
        data.extend(chunk)
    return bytes(data)


def connect_monitor(
    process: subprocess.Popen[bytes], socket_path: pathlib.Path, qemu_log: pathlib.Path
) -> socket.socket:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                f"QEMU exited early with status {process.returncode}; see {qemu_log}"
            )
        monitor = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            monitor.connect(str(socket_path))
            read_monitor_prompt(monitor)
            return monitor
        except (FileNotFoundError, ConnectionRefusedError, TimeoutError):
            monitor.close()
            time.sleep(0.1)
    raise RuntimeError(f"QEMU monitor did not become ready; see {qemu_log}")


def decode_guest_diagnostics(serial: bytes, error: bytes) -> tuple[str, str]:
    """Return the serial error line and decoded LDE log for a failed boot."""
    error_text = error.decode("utf-8", "replace")
    encoded_log = None
    log_line = next(
        (line for line in serial.splitlines() if b"C_OS_LDE_LOG_B64=" in line),
        None,
    )
    if log_line is not None:
        encoded_parts = log_line.split(b"C_OS_LDE_LOG_B64=", 1)[1].split()
        encoded_log = encoded_parts[0] if encoded_parts else b""
    elif b" LOG_B64=" in error:
        encoded_parts = error.split(b" LOG_B64=", 1)[1].split()
        encoded_log = encoded_parts[0] if encoded_parts else b""
        error_text = error_text.split(" LOG_B64=", 1)[0]

    if encoded_log is None:
        guest_log = "guest log payload was not captured on serial"
    elif not encoded_log:
        guest_log = "guest log payload is empty"
    else:
        try:
            guest_log = base64.b64decode(encoded_log, validate=True).decode(
                "utf-8", "replace"
            )
        except (ValueError, UnicodeError):
            guest_log = (
                "could not decode the guest log attached by the live session "
                f"(base64 bytes: {len(encoded_log)})"
            )
    guest_log = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", guest_log)
    guest_log = " | ".join(
        "".join(character for character in line if character.isprintable()).strip()
        for line in guest_log.splitlines()
    )
    return error_text, guest_log


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iso", required=True, type=pathlib.Path)
    parser.add_argument("--output-dir", required=True, type=pathlib.Path)
    parser.add_argument("--seconds", type=int, default=90)
    parser.add_argument("--qemu", default="qemu-system-x86_64")
    args = parser.parse_args()

    if not 15 <= args.seconds <= 90:
        parser.error("--seconds must be between 15 and 90")
    iso = args.iso.resolve()
    if not iso.is_file() or iso.stat().st_size == 0:
        parser.error(f"ISO is missing or empty: {iso}")
    qemu = shutil.which(args.qemu)
    if not qemu:
        parser.error(f"QEMU executable not found: {args.qemu}")

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    screenshot = output_dir / "screenshot.ppm"
    serial_log = output_dir / "serial.log"
    qemu_log = output_dir / "qemu.log"
    for artifact in (screenshot, serial_log, qemu_log):
        try:
            artifact.unlink()
        except FileNotFoundError:
            pass

    with tempfile.TemporaryDirectory(prefix="zenos-alpine-qemu-") as temp_dir:
        monitor_path = pathlib.Path(temp_dir) / "monitor.sock"
        command = [
            qemu,
            "-machine",
            "pc",
            "-accel",
            "tcg",
            "-m",
            "2048",
            "-smp",
            "2",
            "-vga",
            "virtio",
            "-cdrom",
            str(iso),
            "-boot",
            "order=d",
            "-display",
            "vnc=127.0.0.1:99",
            "-monitor",
            f"unix:{monitor_path},server,nowait",
            "-serial",
            f"file:{serial_log}",
            "-netdev",
            "user,id=net0",
            "-device",
            "e1000,netdev=net0",
            "-no-reboot",
            "-no-shutdown",
        ]
        with qemu_log.open("wb") as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
            monitor = None
            try:
                monitor = connect_monitor(process, monitor_path, qemu_log)
                print(
                    f"QEMU started; waiting up to {args.seconds} seconds for the live LDE session.",
                    flush=True,
                )
                deadline = time.monotonic() + args.seconds
                while time.monotonic() < deadline and process.poll() is None:
                    try:
                        serial = serial_log.read_bytes()
                    except FileNotFoundError:
                        serial = b""
                    if (
                        b"C_OS_LDE_SESSION_READY" in serial
                        or b"C_OS_GRAPHICS_MISSING=" in serial
                        or b"C_OS_GRAPHICS_ERROR=" in serial
                    ):
                        break
                    time.sleep(0.5)
                monitor.sendall(f"screendump {screenshot}\n".encode("utf-8"))
                response = read_monitor_prompt(monitor)
                if b"Wrote" not in response and not screenshot.exists():
                    raise RuntimeError(
                        "QEMU screendump failed: " + response.decode("utf-8", "replace")
                    )
                monitor.sendall(b"quit\n")
                monitor.close()
                monitor = None
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
            finally:
                if monitor is not None:
                    monitor.close()
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)

    if not screenshot.is_file() or screenshot.stat().st_size < 100:
        raise RuntimeError(f"QEMU did not create a valid screenshot: {screenshot}")
    if screenshot.read_bytes()[:1] != b"P":
        raise RuntimeError(f"Unexpected screenshot format: {screenshot}")
    if not serial_log.is_file():
        raise RuntimeError(f"QEMU did not create a serial log: {serial_log}")
    serial = serial_log.read_bytes()
    if b"Linux version" not in serial:
        raise RuntimeError(
            f"Linux kernel banner was not captured on serial; see {serial_log} and {qemu_log}"
        )
    if b"Kernel panic" in serial:
        raise RuntimeError(f"Linux kernel panic detected; see {serial_log} and {qemu_log}")
    if b"C_OS_NETWORK_NO_IPV4" in serial:
        network_status = next(
            (line.decode("utf-8", "replace") for line in serial.splitlines()
             if b"C_OS_NETWORK_NO_IPV4" in line),
            "NetworkManager status was not captured",
        )
        raise RuntimeError(
            f"QEMU guest booted but did not receive a DHCP IPv4 address "
            f"({network_status}); see {serial_log}"
        )
    if b"C_OS_NETWORK_IPV4=" not in serial:
        raise RuntimeError(
            f"ZenOS DHCP status was not reported on serial; see {serial_log} and {qemu_log}"
        )
    if not any(
        marker in serial
        for marker in (b"Run /init as init process", b"Run /sbin/init as init process")
    ):
        raise RuntimeError(
            f"Linux did not reach its init process within {args.seconds} seconds; "
            f"see {serial_log} and {qemu_log}"
        )
    if b"C_OS_GRAPHICS_MISSING=" in serial:
        missing = next(
            line for line in serial.splitlines() if b"C_OS_GRAPHICS_MISSING=" in line
        )
        raise RuntimeError(
            f"The live ISO could not prepare its graphical bootstrap: "
            f"{missing.decode('utf-8', 'replace')}; see {serial_log}"
        )
    if b"C_OS_GRAPHICS_ERROR=" in serial:
        error = next(
            line for line in serial.splitlines() if b"C_OS_GRAPHICS_ERROR=" in line
        )
        error_text, guest_log = decode_guest_diagnostics(serial, error)
        details = f"; guest log: {guest_log}" if guest_log else ""
        raise RuntimeError(
            f"The live graphical bootstrap failed: "
            f"{error_text}{details}; see {serial_log}"
        )
    if b"C_OS_GRAPHICS_READY" not in serial:
        raise RuntimeError(
            f"The live session did not report its graphical bootstrap commands "
            f"within {args.seconds} seconds; see {serial_log} and {qemu_log}"
        )
    if b"C_OS_LDE_SESSION_READY" not in serial:
        if b"C_OS_LDE_SESSION_STARTED" in serial:
            problem = "LDE started, but its Wayland control socket did not become ready"
        else:
            problem = "The live Sway session did not start the LDE shell"
        serial_tail = " | ".join(
            line.decode("utf-8", "replace") for line in serial.splitlines()[-16:]
        )
        raise RuntimeError(
            f"{problem} within {args.seconds} seconds. Recent guest serial output: "
            f"{serial_tail}; see {serial_log} and {qemu_log}"
        )

    print(f"Screenshot: {screenshot}")
    print(f"Serial log: {serial_log}")
    print(f"QEMU log: {qemu_log}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError) as error:
        message = f"QEMU smoke test failed: {error}"
        print(message, file=sys.stderr)
        annotation = (
            message.replace("%", "%25")
            .replace("\r", "%0D")
            .replace("\n", "%0A")
        )
        print(f"::error title=QEMU smoke test::{annotation}", file=sys.stderr)
        raise SystemExit(1)
