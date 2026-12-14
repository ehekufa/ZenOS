"""Сочетания клавиш LDE и их регистрация в Sway.

Панели layer-shell не должны перехватывать клавиатуру (иначе текст не попадёт
в приложения), поэтому глобальные клавиши назначает композитор, а он вызывает
``lde-shell --ctl <команда>``. Модуль формирует точный список биндингов для
конфигурации Sway и подсказку для пользователя.

Функция ``register`` выполняет ``swaymsg bindsym`` во время работы оболочки,
если это разрешено настройкой ``behavior.bind_keys`` (по умолчанию выключено:
мы не меняем чужие настройки Sway без явного согласия).
"""

from __future__ import annotations

# (сочетание, команда --ctl, описание)
SHORTCUTS = (
    ("Mod4+space", "menu.toggle", "Меню приложений"),
    ("Mod4+Return", "menu.toggle", "Меню (альтернатива)"),
    ("Alt+Tab", "switcher.next", "Следующее окно"),
    ("Alt+Shift+Tab", "switcher.previous", "Предыдущее окно"),
    ("Mod4+Shift+e", "quick.toggle", "Быстрые настройки"),
    ("Mod4+Shift+c", "calendar.toggle", "Календарь"),
    ("Mod4+Shift+s", "settings.open", "Настройки LDE"),
    ("Mod4+Shift+a", "store.toggle", "Магазин приложений"),
    ("Mod4+Shift+t", "timezone.toggle", "Часовой пояс"),
    ("Print", "screenshot", "Снимок экрана (grim)"),
    ("XF86AudioRaiseVolume", "volume.up", "Громче"),
    ("XF86AudioLowerVolume", "volume.down", "Тише"),
    ("XF86AudioMute", "volume.mute", "Звук вкл/выкл"),
    ("XF86MonBrightnessUp", "brightness.up", "Ярче"),
    ("XF86MonBrightnessDown", "brightness.down", "Темнее"),
    ("Mod4+Shift+Left", "workspace.previous", "Предыдущий стол"),
    ("Mod4+Shift+Right", "workspace.next", "Следующий стол"),
)

CONFIG_MARKER_BEGIN = "# >>> LDE shortcuts (сгенерировано lde-shell)"
CONFIG_MARKER_END = "# <<< LDE shortcuts"


def sway_lines() -> list[str]:
    """Строки конфигурации Sway для всех сочетаний LDE."""
    lines = [CONFIG_MARKER_BEGIN]
    for keys, command, description in SHORTCUTS:
        lines.append(f"# {description}")
        lines.append(f"bindsym {keys} exec lde-shell --ctl {command}")
    lines.append(CONFIG_MARKER_END)
    return lines


def executable_for(command: str) -> str:
    return f"lde-shell --ctl {command}"
