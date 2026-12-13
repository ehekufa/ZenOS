"""Тема LDE «Aurora».

Все цвета, радиусы и размеры интерфейса собраны здесь. Тема намеренно
самостоятельная: спокойные холодные тона, крупные радиусы, тонкие контуры,
акцент — «полярное сияние» (бирюза → индиго). Ничего не копируется из KDE.

Тема умеет переключаться в светлый и тёмный варианты и менять акцент;
все компоненты читают значения через ``Theme.color()`` и ``Theme.metric()``.
"""

from __future__ import annotations

import copy

# Базовые палитры. Значения — RGBA.
_DARK = {
    "surface": (22, 26, 37, 244),
    "surface_raised": (34, 40, 56, 250),
    "surface_sunken": (14, 17, 25, 235),
    "surface_hover": (52, 62, 84, 255),
    "surface_active": (64, 78, 104, 255),
    "border": (255, 255, 255, 26),
    "border_strong": (255, 255, 255, 44),
    "text": (236, 241, 250, 255),
    "text_dim": (162, 175, 198, 255),
    "text_faint": (118, 130, 152, 255),
    "shadow": (0, 0, 0, 90),
    "window_bg": (17, 20, 29, 255),
    "chip": (255, 255, 255, 18),
    "danger": (238, 108, 118, 255),
    "ok": (108, 214, 168, 255),
    "warn": (245, 190, 110, 255),
    # «Светофор» управления окном (в духе macOS): закрыть / свернуть / развернуть.
    "light_close": (255, 95, 86, 255),
    "light_min": (255, 189, 46, 255),
    "light_max": (39, 201, 63, 255),
}

_LIGHT = {
    "surface": (250, 251, 254, 244),
    "surface_raised": (255, 255, 255, 250),
    "surface_sunken": (238, 241, 247, 235),
    "surface_hover": (228, 233, 243, 255),
    "surface_active": (212, 221, 238, 255),
    "border": (16, 24, 40, 28),
    "border_strong": (16, 24, 40, 52),
    "text": (24, 31, 46, 255),
    "text_dim": (84, 97, 120, 255),
    "text_faint": (128, 140, 162, 255),
    "shadow": (24, 32, 52, 56),
    "window_bg": (244, 246, 251, 255),
    "chip": (16, 24, 40, 14),
    "danger": (198, 62, 84, 255),
    "ok": (24, 138, 100, 255),
    "warn": (172, 116, 26, 255),
    "light_close": (227, 74, 66, 255),
    "light_min": (230, 162, 26, 255),
    "light_max": (38, 172, 58, 255),
}

# Акценты: (имя, начало градиента, конец градиента)
ACCENTS = {
    "aurora": ((64, 210, 198), (86, 118, 236)),
    "lagoon": ((56, 176, 224), (94, 92, 220)),
    "sage": ((112, 206, 154), (54, 170, 190)),
    "ember": ((240, 154, 108), (216, 96, 152)),
    "violet": ((166, 124, 240), (98, 120, 232)),
}

# Метрики интерфейса в логических пикселях. scale применяется рендерером.
_BASE_METRICS = {
    "panel_height": 44,
    "panel_pad": 10,
    "radius_small": 10,
    "radius": 16,
    "radius_large": 22,
    "gap": 8,
    "font_ui": 14,
    "font_small": 12,
    "font_title": 17,
    "font_large": 22,
    "menu_width": 520,
    "menu_row": 56,
    "settings_width": 760,
    "settings_height": 560,
    "quick_width": 340,
    "store_width": 720,
    "timezone_width": 940,
    "calendar_width": 360,
    "switcher_width": 560,
}

WALLPAPERS = ("aurora", "dusk", "mist", "dune")

THEMES = ("dark", "light")
SHELL_POSITIONS = ("top", "bottom")


class Theme:
    """Набор токенов оформления и вспомогательные методы цвета."""

    def __init__(
        self,
        mode: str = "dark",
        accent: str = "aurora",
        scale: float = 1.0,
        wallpaper: str = "aurora",
    ) -> None:
        self.mode = mode if mode in THEMES else "dark"
        self.accent = accent if accent in ACCENTS else "aurora"
        self.scale = max(0.75, min(3.0, float(scale)))
        self.wallpaper = wallpaper if wallpaper in WALLPAPERS else "aurora"
        self._palette = copy.deepcopy(_DARK if self.mode == "dark" else _LIGHT)

    # --- токены ---------------------------------------------------------
    def color(self, name: str):
        if name == "accent":
            return (*ACCENTS[self.accent][0], 255)
        if name == "accent_end":
            return (*ACCENTS[self.accent][1], 255)
        if name in self._palette:
            return self._palette[name]
        raise KeyError(f"unknown theme color: {name}")

    def metric(self, name: str) -> int:
        return int(round(_BASE_METRICS[name] * self.scale))

    def px(self, value: float) -> int:
        """Логические пиксели → физические с учётом масштаба интерфейса.

        Отступы, размеры иконок и радиусы внутри панелей заданы в логических
        пикселях и проходят через эту функцию, поэтому при масштабе 1.5×
        разъезжается не только шрифт, но и вся геометрия.
        """
        return int(round(float(value) * self.scale))

    def accent_pair(self):
        return ACCENTS[self.accent]

    # --- производные цвета ---------------------------------------------
    @staticmethod
    def mix(fg, bg, amount: float):
        """Линейное смешивание двух RGBA-цветов (amount=0 → bg)."""
        amount = max(0.0, min(1.0, amount))
        fg = _rgba(fg)
        bg = _rgba(bg)
        return tuple(
            int(round(bg[i] + (fg[i] - bg[i]) * amount)) for i in range(4)
        )

    def with_alpha(self, name: str, alpha: int):
        r, g, b, _ = self.color(name)
        return (r, g, b, max(0, min(255, alpha)))

    def gradient(self, start_alpha: int = 255, end_alpha: int = 255):
        a, b = ACCENTS[self.accent]
        return (*a, start_alpha), (*b, end_alpha)

    def on_accent(self):
        """Цвет текста поверх акцентного фона: тёмный на светлом акценте."""
        r, g, b, _ = self.color("accent")
        luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
        return (16, 20, 30, 255) if luminance > 0.62 else (255, 255, 255, 255)

    def to_dict(self) -> dict:
        return {
            "mode": self.mode,
            "accent": self.accent,
            "scale": self.scale,
            "wallpaper": self.wallpaper,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Theme":
        data = data or {}
        return cls(
            mode=data.get("mode", "dark"),
            accent=data.get("accent", "aurora"),
            scale=data.get("scale", 1.0),
            wallpaper=data.get("wallpaper", "aurora"),
        )


def _rgba(color):
    if len(color) == 3:
        return (*color, 255)
    return tuple(color)
