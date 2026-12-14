"""Настройки LDE.

Файл ``~/.config/lde/settings.json`` (или путь из ``LDE_CONFIG``).
Неизвестные и битые значения игнорируются и заменяются значениями по
умолчанию, чтобы оболочка не падала из-за ручной правки файла.
"""

from __future__ import annotations

import json
import os
import pathlib
import tempfile

from . import i18n
from .theme import ACCENTS, SHELL_POSITIONS, THEMES, WALLPAPERS, Theme

DEFAULTS = {
    "theme": {"mode": "dark", "accent": "aurora", "scale": 1.0, "wallpaper": "aurora"},
    "panel": {
        "position": "top",
        "show_tasks": True,
        "show_indicators": True,
        "show_clock": True,
        "clock_24h": True,
        "show_seconds": False,
    },
    "behavior": {
        "timezone": "UTC",
        "timezone_applied": False,
        "language": i18n.DEFAULT_LANGUAGE,
        "first_run": True,
        "autohide_menu": True,
        "super_opens_menu": True,
        "workspace_count": 4,
        "show_window_titles": True,
    },
}

CONFIG_ENV = "LDE_CONFIG"


def config_path() -> pathlib.Path:
    override = os.environ.get(CONFIG_ENV)
    if override:
        return pathlib.Path(override)
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config"
    )
    return pathlib.Path(base) / "lde" / "settings.json"


def _merge(defaults, data):
    """Рекурсивное слияние: неизвестные ключи отбрасываются, типы проверяются."""
    result = {}
    for key, default in defaults.items():
        value = data.get(key, default) if isinstance(data, dict) else default
        if isinstance(default, dict):
            result[key] = _merge(default, value)
        elif isinstance(default, bool):
            result[key] = value if isinstance(value, bool) else default
        elif isinstance(default, (int, float)) and not isinstance(default, bool):
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                result[key] = value
            else:
                result[key] = default
        else:
            result[key] = value if isinstance(value, type(default)) else default
    return result


def _validate(settings: dict) -> dict:
    theme = settings["theme"]
    if theme["mode"] not in THEMES:
        theme["mode"] = DEFAULTS["theme"]["mode"]
    if theme["accent"] not in ACCENTS:
        theme["accent"] = DEFAULTS["theme"]["accent"]
    if theme["wallpaper"] not in WALLPAPERS:
        theme["wallpaper"] = DEFAULTS["theme"]["wallpaper"]
    theme["scale"] = max(0.75, min(3.0, float(theme["scale"])))
    panel = settings["panel"]
    if panel["position"] not in SHELL_POSITIONS:
        panel["position"] = DEFAULTS["panel"]["position"]
    behavior = settings["behavior"]
    if behavior["language"] not in i18n.LANGUAGES:
        behavior["language"] = i18n.DEFAULT_LANGUAGE
    behavior["workspace_count"] = max(1, min(8, int(behavior["workspace_count"])))
    # Пояс проверяется по tzdata: битая строка не должна ломать оболочку.
    from .system.timezones import system_timezone, validate_zone

    if not validate_zone(str(behavior.get("timezone", ""))):
        behavior["timezone"] = system_timezone()[0] if validate_zone(system_timezone()[0]) else "UTC"
    return settings


class Settings:
    """Загруженные настройки с подписчиками на изменение."""

    def __init__(self, path: pathlib.Path | None = None) -> None:
        self.path = pathlib.Path(path) if path else config_path()
        self.data = jsonable_defaults()
        self._listeners = []
        self.load()

    # --- чтение ---------------------------------------------------------
    def get(self, section: str, key: str):
        return self.data[section][key]

    def set(self, section: str, key: str, value) -> bool:
        if section not in self.data or key not in self.data[section]:
            raise KeyError(f"unknown setting {section}.{key}")
        if self.data[section][key] == value:
            return False
        self.data[section][key] = value
        self.data = _validate(self.data)
        if section == "behavior" and key == "language":
            i18n.set_language(self.data["behavior"]["language"])
        self.save()
        for listener in list(self._listeners):
            listener(self)
        return True

    def theme(self) -> Theme:
        return Theme.from_dict(self.data["theme"])

    # --- подписки -------------------------------------------------------
    def subscribe(self, callback) -> None:
        self._listeners.append(callback)

    def unsubscribe(self, callback) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)

    # --- диск -----------------------------------------------------------
    def load(self) -> None:
        data = {}
        first_run = not self.path.exists()
        try:
            with open(self.path, encoding="utf-8") as handle:
                loaded = json.load(handle)
            if isinstance(loaded, dict):
                data = loaded
        except FileNotFoundError:
            pass
        except (OSError, json.JSONDecodeError) as error:
            # Повреждённый файл не должен мешать запуску оболочки.
            print(f"lde: ignoring unreadable settings ({error})", file=__import__("sys").stderr)
        self.data = _validate(_merge(jsonable_defaults(), data))
        if first_run:
            # Первый запуск: пояс берём из системы, а не из «UTC» — иначе часы
            # LDE показывали бы чужое время до первого выбора.
            from .system.timezones import system_timezone, validate_zone

            zone = system_timezone()[0]
            if zone and validate_zone(zone):
                self.data["behavior"]["timezone"] = zone
        i18n.set_language(self.data["behavior"]["language"])

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".lde-settings-")
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            os.replace(tmp, self.path)
        except OSError as error:
            print(f"lde: cannot save settings ({error})", file=__import__("sys").stderr)

    def reset(self) -> None:
        self.data = jsonable_defaults()
        i18n.set_language(self.data["behavior"]["language"])
        self.save()
        for listener in list(self._listeners):
            listener(self)


def jsonable_defaults() -> dict:
    return json.loads(json.dumps(DEFAULTS))
