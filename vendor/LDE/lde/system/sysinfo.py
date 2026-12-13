"""Источники данных о системе для панели и быстрых настроек.

Всё читается из /sys, /proc и необязательных утилит. Каждый источник
возвращает объект с полем ``available``; недоступность показывается в UI
как «недоступно», а не скрывается.
"""

from __future__ import annotations

import glob
import os
import pathlib
import shutil

from . import proc


class Reading:
    __slots__ = ("value", "available", "detail", "backend")

    def __init__(self, value=None, available=False, detail="", backend=""):
        self.value = value
        self.available = available
        self.detail = detail
        self.backend = backend

    def __repr__(self):  # pragma: no cover
        return f"Reading({self.value!r}, available={self.available}, {self.backend})"


# --- звук ---------------------------------------------------------------
def _pactl_get(what: str):
    for backend, argv in (
        ("pactl", ["pactl", "get-" + what]),
        ("wpctl", ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"]),
    ):
        if not proc.which(backend if backend != "pactl" else "pactl"):
            continue
        rc, out, _err = proc.run(argv, timeout=2)
        if rc != 0 or not out.strip():
            continue
        return backend, out
    return None, None


def volume() -> Reading:
    backend, out = _pactl_get("sink-volume")
    if backend == "pactl" and out:
        # "Volume: front-left: 45875 / 70% / -9.29 dB, ..." → берём первый процент
        import re

        match = re.search(r"(\d+)%", out)
        muted = proc.run(["pactl", "get-sink-mute"], timeout=2)[1]
        is_muted = "yes" in muted
        if match:
            return Reading(int(match.group(1)), True,
                           "выключен" if is_muted else "", backend)
    if backend == "wpctl" and out:
        import re

        match = re.search(r"Volume:\s*([0-9.]+)", out)
        if match:
            level = int(round(float(match.group(1)) * 100))
            return Reading(level, True, "выключен" if "[MUTED]" in out else "", backend)
    return Reading(None, False, "нет pactl/wpctl", "")


def set_volume(percent: int) -> bool:
    percent = max(0, min(150, int(percent)))
    if proc.which("pactl"):
        return proc.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{percent}%"],
                        timeout=3)[0] == 0
    if proc.which("wpctl"):
        return proc.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{percent/100:.2f}"],
                        timeout=3)[0] == 0
    return False


def toggle_mute() -> bool:
    if proc.which("pactl"):
        return proc.run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"],
                        timeout=3)[0] == 0
    if proc.which("wpctl"):
        return proc.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"],
                        timeout=3)[0] == 0
    return False


# --- сеть ---------------------------------------------------------------
def _read(path: str) -> str:
    try:
        return pathlib.Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def network() -> Reading:
    interfaces = sorted(glob.glob("/sys/class/net/*"))
    wired = None
    wireless = None
    for path in interfaces:
        name = os.path.basename(path)
        if name == "lo":
            continue
        if os.path.exists(os.path.join(path, "wireless")):
            wireless = name
        elif name.startswith(("e", "en")):
            wired = name
    state = ""
    name = wireless or wired
    if name:
        state = _read(f"/sys/class/net/{name}/operstate")
    connected = state == "up"
    if wireless:
        detail = f"Wi-Fi {wireless}" if connected else f"Wi-Fi {wireless} (нет связи)"
    elif wired:
        detail = f"Ethernet {wired}" if connected else f"Ethernet {wired} (нет связи)"
    else:
        detail = "нет сетевых интерфейсов"
    ip = _first_ipv4(wired or wireless or "")
    if ip:
        detail += f" · {ip}"
    return Reading(connected, connected, detail, "sysfs")


def _first_ipv4(interface: str) -> str:
    if not interface:
        return ""
    out = proc.run(["ip", "-4", "-o", "addr", "show", interface, "scope", "global"],
                   timeout=2)[1]
    for token in out.split():
        if "/" in token and token[0].isdigit():
            return token.split("/")[0]
    return ""


# --- батарея ------------------------------------------------------------
def battery() -> Reading:
    for path in sorted(glob.glob("/sys/class/power_supply/BAT*")):
        capacity = _read(os.path.join(path, "capacity"))
        status = _read(os.path.join(path, "status"))
        if capacity.isdigit():
            return Reading(int(capacity), True, status.lower(), os.path.basename(path))
    return Reading(None, False, "нет батареи", "")


# --- яркость ------------------------------------------------------------
def brightness() -> Reading:
    best = None
    for path in sorted(glob.glob("/sys/class/backlight/*")):
        current = _read(os.path.join(path, "brightness"))
        maximum = _read(os.path.join(path, "max_brightness"))
        if current.isdigit() and maximum.isdigit() and int(maximum) > 0:
            percent = int(round(int(current) / int(maximum) * 100))
            best = Reading(percent, True, os.path.basename(path), path)
            break
    if best is not None:
        return best
    if proc.which("brightnessctl"):
        rc, out, _ = proc.run(["brightnessctl", "-m"], timeout=2)
        if rc == 0 and out.strip():
            parts = out.strip().split(",")
            if len(parts) >= 4 and parts[3].endswith("%"):
                return Reading(int(parts[3].rstrip("%")), True, parts[0], "brightnessctl")
    return Reading(None, False, "нет управления подсветкой", "")


def set_brightness(percent: int, source: Reading | None = None) -> bool:
    percent = max(1, min(100, int(percent)))
    source = source or brightness()
    if source.backend.startswith("/sys/class/backlight"):
        base = source.backend
        maximum = _read(os.path.join(base, "max_brightness"))
        if maximum.isdigit():
            value = max(1, int(int(maximum) * percent / 100))
            target = os.path.join(base, "brightness")
            try:
                with open(target, "w", encoding="ascii") as handle:
                    handle.write(str(value))
                return True
            except OSError:
                return False
    if proc.which("brightnessctl"):
        return proc.run(["brightnessctl", "set", f"{percent}%"], timeout=3)[0] == 0
    return False


# --- система ------------------------------------------------------------
def memory() -> dict:
    info = {}
    try:
        with open("/proc/meminfo", encoding="ascii") as handle:
            for line in handle:
                key, _, value = line.partition(":")
                if key in ("MemTotal", "MemAvailable"):
                    info[key] = int(value.strip().split()[0]) // 1024
    except OSError:
        return {}
    total = info.get("MemTotal", 0)
    available = info.get("MemAvailable", 0)
    return {
        "total_mb": total,
        "available_mb": available,
        "used_mb": max(0, total - available),
        "percent": int(round((total - available) / total * 100)) if total else 0,
    }


def uptime() -> str:
    try:
        seconds = int(float(pathlib.Path("/proc/uptime").read_text().split()[0]))
    except (OSError, ValueError, IndexError):
        return "—"
    hours, minutes = divmod(seconds // 60, 60)
    days, hours = divmod(hours, 24)
    if days:
        return f"{days} д {hours} ч"
    return f"{hours} ч {minutes:02d} мин"


def hostname() -> str:
    return _read("/proc/sys/kernel/hostname") or "zenos"


def kernel() -> str:
    return _read("/proc/sys/kernel/osrelease") or "—"


def os_release() -> dict:
    data = {}
    for line in _read("/etc/os-release").splitlines():
        key, _, value = line.partition("=")
        if key and value:
            data[key] = value.strip().strip('"')
    return data


# --- питание ------------------------------------------------------------
def power_actions():
    """Доступные действия питания с признаком поддержки и пояснением."""
    def usable(action):
        attempts = power_plan(action)
        for argv in attempts:
            if shutil.which(argv[0]) or os.path.exists(f"/sbin/{argv[0]}"):
                return True
        return False

    entries = [
        ("lock", "Заблокировать экран", "lock"),
        ("logout", "Выйти из сеанса", "logout"),
        ("reboot", "Перезагрузить", "reboot"),
        ("shutdown", "Выключить", "shutdown"),
    ]
    result = []
    for action, label, icon in entries:
        supported = usable(action)
        hint = "" if supported else "команда не установлена"
        result.append((action, label, icon, supported, hint))
    return result


def power_plan(action: str):
    """Порядок команд для действия питания: список попыток по приоритету."""
    elogind = proc.which("loginctl")
    plans = {
        "logout": [["swaymsg", "exit"]],
        "lock": [["swaylock", "-f"]],
        "reboot": ([["loginctl", "reboot"]] if elogind else []) + [["doas", "-n", "reboot"],
                                                                   ["reboot"]],
        "shutdown": ([["loginctl", "poweroff"]] if elogind else []) + [
            ["doas", "-n", "poweroff"], ["poweroff"]],
    }
    return plans.get(action, [])


def execute_power(action: str) -> tuple[bool, str]:
    """Выполняет действие питания. Возвращает (успех, пояснение).

    Команды пробуются по порядку; используется первая, которая завершилась
    успешно. Ничего не «делается вид», что сработало: результат честный.
    """
    attempts = power_plan(action)
    if not attempts:
        return False, f"действие {action} не поддерживается"
    last = ""
    for argv in attempts:
        executable = argv[0]
        if not (shutil.which(executable) or os.path.exists(f"/sbin/{executable}")):
            last = f"{executable} не найден"
            continue
        rc, _out, err = proc.run(argv, timeout=6)
        if rc == 0 and action in ("reboot", "shutdown", "logout"):
            # Успех: сеанс завершается, следующий код может не выполниться.
            return True, "выполняется"
        if rc == 0:
            return True, ""
        last = err.strip() or f"код {rc}"
    return False, last or "команда недоступна"
