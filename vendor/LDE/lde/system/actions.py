"""Действия LDE: единая точка, где намерение интерфейса становится эффектом.

Компоненты UI не вызывают процессы напрямую — они передают имя действия и
данные. Здесь действие либо выполняется, либо возвращает причину отказа,
которую интерфейс показывает пользователю (toast/«недоступно»).
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from lde.i18n import current_language, locale_for_language
from . import proc, sysinfo
from .timezones import (can_apply_system_timezone, process_env,
                        set_system_timezone, validate_zone)
from .sway_ipc import SwayError
from .updater import SystemUpdater


@dataclass
class Result:
    ok: bool
    message: str = ""
    data: object = None

    @classmethod
    def success(cls, message="", data=None):
        return cls(True, message, data)

    @classmethod
    def failure(cls, message, data=None):
        return cls(False, message, data)


class Actions:
    def __init__(self, settings, sway, apps, on_settings_changed=None):
        self.settings = settings
        self.sway = sway
        self.apps = apps
        self.on_settings_changed = on_settings_changed
        self._volume = sysinfo.Reading(None, False)
        self._brightness = sysinfo.Reading(None, False)
        self.updater = SystemUpdater()
        self.refresh_readings()

    # --- данные ---------------------------------------------------------
    def refresh_readings(self) -> None:
        self._volume = sysinfo.volume()
        self._brightness = sysinfo.brightness()

    @property
    def volume(self):
        return self._volume

    @property
    def brightness(self):
        return self._brightness

    def indicators(self) -> dict:
        return {
            "volume": self._volume,
            "brightness": self._brightness,
            "network": sysinfo.network(),
            "battery": sysinfo.battery(),
        }

    def open_network_settings(self) -> Result:
        """Open the NetworkManager TUI in a terminal with administrator access."""
        missing = [name for name in ("foot", "doas", "nmtui") if not proc.which(name)]
        if missing:
            return Result.failure("Настройки сети недоступны: нет " + ", ".join(missing))
        if proc.spawn(["foot", "-e", "doas", "nmtui"]):
            return Result.success("Открываю настройки Ethernet и Wi-Fi")
        return Result.failure("Не удалось открыть настройки сети")

    def check_system_updates(self) -> Result:
        started, message = self.updater.start_check()
        return Result.success(message) if started else Result.failure(message)

    def install_system_update(self) -> Result:
        started, message = self.updater.start_install()
        return Result.success(message) if started else Result.failure(message)

    # --- окна -----------------------------------------------------------
    def focus_window(self, con_id) -> Result:
        if not self.sway.connected:
            return Result.failure("Композитор недоступен")
        if self.sway.command_ok(f"[con_id={con_id}] focus"):
            return Result.success()
        return Result.failure("Не удалось переключить окно")

    def close_window(self, con_id) -> Result:
        if not self.sway.connected:
            return Result.failure("Композитор недоступен")
        if self.sway.command_ok(f"[con_id={con_id}] kill"):
            return Result.success("Окно закрыто")
        return Result.failure("Не удалось закрыть окно")

    def minimize_window(self, con_id) -> Result:
        """Свернуть окно в «карман» (scratchpad) Sway — его можно вернуть."""
        if not self.sway.connected:
            return Result.failure("Композитор недоступен")
        if self.sway.command_ok(f"[con_id={con_id}] move scratchpad"):
            return Result.success("Окно свёрнуто")
        return Result.failure("Не удалось свернуть окно")

    def maximize_window(self, con_id) -> Result:
        """Развернуть окно на весь рабочий стол (или вернуть прежний размер)."""
        if not self.sway.connected:
            return Result.failure("Композитор недоступен")
        if self.sway.command_ok(f"[con_id={con_id}] fullscreen toggle"):
            return Result.success("Размер окна изменён")
        return Result.failure("Не удалось развернуть окно")

    def focus_workspace(self, number: int) -> Result:
        if not self.sway.connected:
            return Result.failure("Композитор недоступен")
        if self.sway.command_ok(f"workspace number {number}"):
            return Result.success()
        return Result.failure("Не удалось перейти на рабочий стол")

    def move_window_to_workspace(self, con_id, number: int) -> Result:
        if not self.sway.connected:
            return Result.failure("Композитор недоступен")
        if self.sway.command_ok(f"[con_id={con_id}] move container to workspace number {number}"):
            return Result.success(f"Окно перемещено на стол {number}")
        return Result.failure("Не удалось переместить окно")

    def next_window(self) -> Result:
        return self._cycle_window(+1)

    def previous_window(self) -> Result:
        return self._cycle_window(-1)

    def _cycle_window(self, direction: int) -> Result:
        if not self.sway.connected:
            return Result.failure("Композитор недоступен")
        command = "focus next" if direction > 0 else "focus prev"
        if self.sway.command_ok(command):
            return Result.success()
        return Result.failure("Нет других окон")

    # --- приложения -----------------------------------------------------
    # --- часовой пояс ---------------------------------------------------
    def launch_env(self) -> dict | None:
        """Pass the selected time zone and UI language to launched applications."""
        zone = self.settings.get("behavior", "timezone")
        env = process_env(zone) if zone and validate_zone(zone) else dict(os.environ)
        language = current_language()
        env["LANG"] = locale_for_language(language)
        env["LANGUAGE"] = language
        env["LC_MESSAGES"] = locale_for_language(language)
        return env

    def apply_timezone(self, zone: str) -> Result:
        """Сохраняет пояс в LDE и, если есть права, применяет ко всей системе."""
        zone = (zone or "").strip()
        if not validate_zone(zone):
            return Result.failure(f"Неизвестный часовой пояс: {zone}")
        self.settings.set("behavior", "timezone", zone)
        available, reason = can_apply_system_timezone()
        if not available:
            self.settings.set("behavior", "timezone_applied", False)
            return Result.failure(
                f"Пояс {zone} сохранён для LDE. {reason}")
        ok, message = set_system_timezone(zone)
        self.settings.set("behavior", "timezone_applied", bool(ok))
        if not ok:
            return Result.failure(f"Пояс сохранён для LDE, но не для системы: {message}")
        return Result.success(f"Часовой пояс {zone}: {message}")

    def launch(self, app_id: str) -> Result:
        app = self.apps.get(app_id)
        if app is None:
            return Result.failure(f"Приложение {app_id} не найдено")
        if app.launch(env=self.launch_env()):
            return Result.success(f"Запуск: {app.name}")
        return Result.failure(f"Не удалось запустить {app.name}")

    def launch_exec(self, command: str) -> Result:
        command = (command or "").strip()
        if not command:
            return Result.failure("Пустая команда")
        argv = command.split()
        if proc.spawn(argv, env=self.launch_env()):
            return Result.success(f"Запуск: {argv[0]}")
        return Result.failure(f"Команда не найдена: {argv[0]}")

    def open_url(self, url: str) -> Result:
        if not url:
            return Result.failure("Пустой адрес")
        if proc.open_url(url):
            return Result.success(f"Открываю {url}")
        return Result.failure("Браузер не найден")

    # --- настройки ------------------------------------------------------
    def set_setting(self, section: str, key: str, value) -> Result:
        try:
            changed = self.settings.set(section, key, value)
        except KeyError as error:
            return Result.failure(str(error))
        if changed and self.on_settings_changed:
            self.on_settings_changed()
        return Result.success() if changed else Result.success(data="unchanged")

    def cycle_theme(self) -> Result:
        mode = "light" if self.settings.get("theme", "mode") == "dark" else "dark"
        self.set_setting("theme", "mode", mode)
        return Result.success("Светлая тема" if mode == "light" else "Тёмная тема")

    def set_accent(self, accent: str) -> Result:
        return self.set_setting("theme", "accent", accent)

    def set_wallpaper(self, wallpaper: str) -> Result:
        return self.set_setting("theme", "wallpaper", wallpaper)

    def set_scale(self, scale: float) -> Result:
        return self.set_setting("theme", "scale", round(float(scale), 2))

    # --- звук/яркость ---------------------------------------------------
    def set_volume(self, percent: int) -> Result:
        if not self._volume.available and not self._volume.backend:
            return Result.failure("Нет звукового сервера (pactl/wpctl)")
        if sysinfo.set_volume(percent):
            self.refresh_readings()
            return Result.success(f"Громкость {int(percent)}%")
        return Result.failure("Не удалось изменить громкость")

    def set_muted(self, muted: bool) -> Result:
        if sysinfo.toggle_mute():
            self.refresh_readings()
            return Result.success("Звук выключен" if muted else "Звук включён")
        return Result.failure("Нет звукового сервера")

    def set_brightness(self, percent: int) -> Result:
        if not self._brightness.available:
            return Result.failure("Нет управления подсветкой")
        if sysinfo.set_brightness(percent, self._brightness):
            self.refresh_readings()
            return Result.success(f"Яркость {int(percent)}%")
        return Result.failure("Нужен root или утилита brightnessctl")

    # --- питание --------------------------------------------------------
    def power_actions(self):
        return sysinfo.power_actions()

    def power(self, action: str) -> Result:
        ok, detail = sysinfo.execute_power(action)
        if ok:
            return Result.success()
        return Result.failure(f"Не удалось: {detail}")

    # --- оболочка -------------------------------------------------------
    def restart_shell(self) -> Result:
        if not proc.spawn(["lde-shell", "--restart"]):
            return Result.failure("lde-shell не установлен")
        return Result.success("Оболочка перезапускается")

    def open_settings(self) -> Result:
        if proc.spawn(["lde-settings"]):
            return Result.success()
        return Result.failure("lde-settings не установлен")

    def open_installer(self) -> Result:
        if proc.spawn(["c-os-installer"]):
            return Result.success("Запускаю установщик ZenOS")
        return Result.failure("Установщик ZenOS не установлен в этой системе")

    def screenshot(self) -> Result:
        if not proc.which("grim"):
            return Result.failure("grim не установлен")
        import os
        import time

        target = os.path.expanduser(
            os.environ.get("LDE_SCREENSHOT_DIR", "~")) + f"/lde-{int(time.time())}.png"
        rc, _out, err = proc.run(["grim", target], timeout=8)
        if rc == 0:
            return Result.success(f"Скриншот: {target}")
        return Result.failure(f"grim: {err.strip()[:80]}")
