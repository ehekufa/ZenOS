"""Векторные иконки LDE.

Иконки рисуются линиями и дугами на сетке 24×24 — без внешних SVG-файлов,
без темы иконок и без сети. Каждая функция получает ``draw``-подобный объект
(Canvas) и цвет; результат кешируется по (имя, цвет, размер).
"""

from __future__ import annotations

import functools
import math

# Сетка иконок: все координаты задаются в единицах 0..24.
GRID = 24.0

_ICON_NAMES = (
    "logo",
    "menu",
    "search",
    "wifi",
    "wifi-off",
    "volume",
    "volume-mute",
    "battery",
    "battery-low",
    "battery-charging",
    "power",
    "settings",
    "palette",
    "display",
    "sun",
    "moon",
    "brightness",
    "terminal",
    "folder",
    "files",
    "browser",
    "globe",
    "text-editor",
    "image",
    "media",
    "app",
    "window",
    "minimize",
    "maximize",
    "close",
    "chevron-left",
    "chevron-right",
    "chevron-down",
    "plus",
    "minus",
    "check",
    "grid",
    "list",
    "refresh",
    "info",
    "warning",
    "lock",
    "logout",
    "reboot",
    "shutdown",
    "keyboard",
    "calendar",
    "music",
    "store",
)


def names() -> tuple[str, ...]:
    return _ICON_NAMES


def _p(canvas, points, color, width):
    """Ломаная линия по точкам сетки (сглаженная, через Canvas)."""
    canvas.line([(x, y) for x, y in points], color, width)


class IconPainter:
    """Рисует иконку в квадрат (x, y, size) на Canvas.

    Все примитивы идут через ``Canvas`` (субпиксельные маски), а не через
    ``ImageDraw`` напрямую: поэтому тонкие линии иконок такие же гладкие, как
    скругления панели, и одинаково выглядят при любом масштабе.
    """

    def __init__(self, canvas, x, y, size, color, width=2.0):
        self.c = canvas
        self.x = x
        self.y = y
        self.size = size
        self.color = color
        self.width = float(width) * size / GRID

    def pt(self, gx, gy):
        return (self.x + gx / GRID * self.size, self.y + gy / GRID * self.size)

    def line(self, points, width=None):
        w = max(1.0, self.width if width is None else float(width) * self.size / GRID)
        pts = [self.pt(x, y) for x, y in points]
        self.c.line(pts, self.color, w)

    def circle(self, cx, cy, r, fill=None, width=None):
        w = max(1.0, self.width if width is None else float(width) * self.size / GRID)
        x0, y0 = self.pt(cx - r, cy - r)
        x1, y1 = self.pt(cx + r, cy + r)
        self.c.ellipse((x0, y0, x1, y1), self.color, width=w)
        if fill:
            self.disc(cx, cy, max(0.0, r - w * GRID / max(1e-6, self.size)), fill)

    def disc(self, cx, cy, r, color=None):
        x0, y0 = self.pt(cx - r, cy - r)
        x1, y1 = self.pt(cx + r, cy + r)
        self.c.ellipse((x0, y0, x1, y1), color or self.color)

    def arc(self, cx, cy, r, start, end, width=None):
        w = max(1.0, self.width if width is None else float(width) * self.size / GRID)
        x0, y0 = self.pt(cx - r, cy - r)
        x1, y1 = self.pt(cx + r, cy + r)
        self.c.arc((x0, y0, x1, y1), start, end, self.color, w)

    def rrect(self, x0, y0, x1, y1, radius, fill=None, width=None):
        w = max(1.0, self.width if width is None else float(width) * self.size / GRID)
        a = self.pt(x0, y0)
        b = self.pt(x1, y1)
        if fill is None:
            self.c.rounded((a[0], a[1], b[0], b[1]), radius / GRID * self.size,
                           self.color, width=w)
        else:
            self.c.rounded((a[0], a[1], b[0], b[1]), radius / GRID * self.size, fill)


def _logo(i: IconPainter):
    # Три восходящих луча + круглая «поляра»: знак LDE.
    i.circle(12, 12, 8.4)
    i.line([(6.4, 15.6), (10.4, 10.2), (13.2, 13.0), (17.6, 7.6)])
    i.disc(17.6, 7.6, 1.9)


def _menu(i: IconPainter):
    for y in (7, 12, 17):
        i.line([(5, y), (19, y)])


def _search(i: IconPainter):
    i.circle(10.5, 10.5, 5.6)
    i.line([(14.8, 14.8), (19, 19)])


def _wifi(i: IconPainter):
    i.disc(12, 18.4, 1.5)
    for r, (a, b) in ((5.0, (215, 325)), (9.2, (212, 328))):
        i.arc(12, 19.4, r, a, b)


def _wifi_off(i: IconPainter):
    i.disc(12, 18.4, 1.5)
    i.arc(12, 19.4, 5.0, 215, 325)
    i.line([(5, 5), (19, 19)])


def _volume(i: IconPainter):
    i.line([(4, 10), (7.6, 10), (11.6, 6.2), (11.6, 17.8), (7.6, 14), (4, 14), (4, 10)])
    i.arc(12.6, 12, 3.6, 300, 60)
    i.arc(12.6, 12, 6.6, 305, 55)


def _volume_mute(i: IconPainter):
    i.line([(4, 10), (7.6, 10), (11.6, 6.2), (11.6, 17.8), (7.6, 14), (4, 14), (4, 10)])
    i.line([(15.5, 9.5), (20.5, 14.5)])
    i.line([(20.5, 9.5), (15.5, 14.5)])


def _battery(i: IconPainter, level=0.7, charging=False):
    i.rrect(3, 8, 19.5, 16, 3)
    i.rrect(19.8, 10.4, 21.6, 13.6, 1, fill=i.color)
    inner = 4.9 + (16.3 - 4.9) * max(0.0, min(1.0, level)) - 2.0
    if level > 0:
        i.rrect(5.2, 10.0, 5.2 + inner, 14.0, 1.6, fill=i.color)
    if charging:
        i.line([(11.4, 6.4), (9.4, 12.0), (12.4, 12.0), (10.4, 17.6)], width=2)


def _battery_charging(i: IconPainter):
    _battery(i, 0.5, charging=True)


def _power(i: IconPainter):
    i.arc(12, 13.2, 6.6, 300, 240)
    i.line([(12, 4.6), (12, 11.8)])


def _settings(i: IconPainter):
    i.circle(12, 12, 3.2)
    for k in range(8):
        a = k * math.pi / 4
        x1, y1 = 12 + math.cos(a) * 6.4, 12 + math.sin(a) * 6.4
        x2, y2 = 12 + math.cos(a) * 8.8, 12 + math.sin(a) * 8.8
        i.line([(x1, y1), (x2, y2)])


def _palette(i: IconPainter):
    i.arc(12, 12, 8.2, 20, 340)
    i.line([(12, 3.8), (12, 8.0)])
    for x, y in ((8.2, 8.6), (15.8, 8.6), (6.8, 14.0)):
        i.disc(x, y, 1.3)


def _display(i: IconPainter):
    i.rrect(3, 4.4, 21, 15.6, 2.4)
    i.line([(9, 20.4), (15, 20.4)])
    i.line([(12, 15.6), (12, 20.4)])


def _sun(i: IconPainter):
    i.circle(12, 12, 4.2)
    for k in range(8):
        a = k * math.pi / 4
        i.line([
            (12 + math.cos(a) * 6.6, 12 + math.sin(a) * 6.6),
            (12 + math.cos(a) * 9.0, 12 + math.sin(a) * 9.0),
        ])


def _moon(i: IconPainter):
    i.arc(12.6, 12, 7.0, 300, 120)
    i.arc(16.0, 8.6, 5.6, 250, 330)


def _brightness(i: IconPainter):
    i.circle(12, 12, 4.0)
    for k in range(8):
        a = k * math.pi / 4
        i.line([
            (12 + math.cos(a) * 6.2, 12 + math.sin(a) * 6.2),
            (12 + math.cos(a) * 8.6, 12 + math.sin(a) * 8.6),
        ])


def _terminal(i: IconPainter):
    i.rrect(3, 4.4, 21, 19.6, 2.6)
    i.line([(6.6, 9.4), (10.0, 12.4), (6.6, 15.4)])
    i.line([(11.6, 15.6), (16.6, 15.6)])


def _folder(i: IconPainter):
    i.line([(3, 7.5), (9.5, 7.5), (11.5, 9.8), (21, 9.8)])
    i.rrect(3, 7.5, 21, 18.4, 2.2)


def _files(i: IconPainter):
    _folder(i)
    i.line([(7, 13.0), (7, 21.4)])
    i.line([(7, 21.4), (20, 21.4)])


def _browser(i: IconPainter):
    i.circle(12, 12, 8.2)
    i.line([(3.8, 12), (20.2, 12)])
    i.arc(12, 12, 8.2, 250, 290)
    i.arc(12, 12, 8.2, 70, 110)


def _globe(i: IconPainter):
    i.circle(12, 12, 8.2)
    i.line([(3.8, 12), (20.2, 12)])
    i.line([(12, 3.8), (12, 20.2)])


def _text_editor(i: IconPainter):
    i.rrect(4.4, 3.4, 19.6, 20.6, 2.4)
    for y in (8.2, 12.0, 15.8):
        i.line([(7.6, y), (16.4, y)])


def _image(i: IconPainter):
    i.rrect(3, 4.4, 21, 19.6, 2.6)
    i.circle(8.6, 9.4, 1.7)
    i.line([(4.4, 17.4), (9.8, 12.0), (13.4, 15.6), (16.4, 12.6), (20.4, 16.6)])


def _media(i: IconPainter):
    i.circle(12, 12, 8.4)
    i.line([(10.0, 8.6), (15.6, 12.0), (10.0, 15.4), (10.0, 8.6)])


def _app(i: IconPainter):
    i.rrect(4, 4.4, 20, 20, 4.0)
    i.disc(12, 12, 3.0)


def _window(i: IconPainter):
    i.rrect(3.2, 4.6, 20.8, 19.4, 2.4)
    i.line([(3.2, 8.6), (20.8, 8.6)])


def _minimize(i: IconPainter):
    i.line([(6, 12), (18, 12)])


def _maximize(i: IconPainter):
    i.rrect(6.4, 6.4, 17.6, 17.6, 2.0)


def _close(i: IconPainter):
    i.line([(7, 7), (17, 17)])
    i.line([(17, 7), (7, 17)])


def _chevron_left(i: IconPainter):
    i.line([(14.6, 6.4), (9.0, 12.0), (14.6, 17.6)])


def _chevron_right(i: IconPainter):
    i.line([(9.4, 6.4), (15.0, 12.0), (9.4, 17.6)])


def _chevron_down(i: IconPainter):
    i.line([(6.4, 9.4), (12.0, 15.0), (17.6, 9.4)])


def _plus(i: IconPainter):
    i.line([(12, 5.6), (12, 18.4)])
    i.line([(5.6, 12), (18.4, 12)])


def _minus(i: IconPainter):
    i.line([(5.6, 12), (18.4, 12)])


def _check(i: IconPainter):
    i.line([(5.4, 12.6), (10.0, 17.2), (18.6, 7.0)])


def _store(i: IconPainter):
    """Магазин: сумка с ручкой — узнаваемый знак «приложения»."""
    i.rrect(5.0, 8.2, 19.0, 20.0, 2.6)
    i.arc(12, 8.4, 3.6, 180, 360)


def _grid(i: IconPainter):
    for x in (4, 13.2):
        for y in (4, 13.2):
            i.rrect(x, y, x + 6.8, y + 6.8, 1.6)


def _list(i: IconPainter):
    for y in (6.4, 12.0, 17.6):
        i.disc(6.0, y, 1.4)
        i.line([(9.4, y), (19.4, y)])


def _refresh(i: IconPainter):
    i.arc(12, 12, 7.2, 40, 320)
    i.line([(15.8, 3.4), (17.0, 8.2), (12.4, 8.0)])


def _info(i: IconPainter):
    i.circle(12, 12, 8.2)
    i.line([(12, 11.0), (12, 16.4)])
    i.disc(12, 8.0, 1.2)


def _warning(i: IconPainter):
    i.line([(12, 4.0), (21.2, 19.6), (2.8, 19.6), (12, 4.0)])
    i.line([(12, 9.4), (12, 14.2)])
    i.disc(12, 17.0, 1.1)


def _lock(i: IconPainter):
    i.rrect(5.2, 10.6, 18.8, 20.0, 2.4)
    i.arc(12, 10.6, 4.2, 190, 350)


def _logout(i: IconPainter):
    i.line([(10.4, 5.0), (5.0, 5.0), (5.0, 19.0), (10.4, 19.0)])
    i.line([(10.6, 12.0), (20.2, 12.0)])
    i.line([(16.4, 8.0), (20.4, 12.0), (16.4, 16.0)])


def _reboot(i: IconPainter):
    i.arc(12, 12, 7.0, 40, 320)
    i.line([(15.8, 3.4), (17.0, 8.2), (12.4, 8.0)])


def _shutdown(i: IconPainter):
    _power(i)


def _keyboard(i: IconPainter):
    i.rrect(2.6, 6.4, 21.4, 17.6, 2.6)
    for x in (6.0, 9.4, 12.8, 16.2):
        i.disc(x, 10.2, 0.9)
    i.line([(7.6, 14.0), (16.4, 14.0)])


def _calendar(i: IconPainter):
    i.rrect(3.4, 5.4, 20.6, 20.2, 2.4)
    i.line([(3.4, 9.6), (20.6, 9.6)])
    i.line([(8.0, 3.4), (8.0, 7.2)])
    i.line([(16.0, 3.4), (16.0, 7.2)])
    i.disc(8.4, 14.2, 1.2)
    i.disc(12.0, 14.2, 1.2)


def _music(i: IconPainter):
    i.line([(10.0, 17.0), (10.0, 6.4), (18.4, 4.6), (18.4, 15.2)])
    i.circle(7.6, 17.0, 2.6)
    i.circle(16.0, 15.2, 2.6)


_PAINTERS = {
    "logo": _logo,
    "menu": _menu,
    "search": _search,
    "wifi": _wifi,
    "wifi-off": _wifi_off,
    "volume": _volume,
    "volume-mute": _volume_mute,
    "battery": _battery,
    "battery-low": lambda i: _battery(i, 0.18),
    "battery-charging": _battery_charging,
    "power": _power,
    "settings": _settings,
    "palette": _palette,
    "display": _display,
    "sun": _sun,
    "moon": _moon,
    "brightness": _brightness,
    "terminal": _terminal,
    "folder": _folder,
    "files": _files,
    "browser": _browser,
    "globe": _globe,
    "text-editor": _text_editor,
    "image": _image,
    "media": _media,
    "app": _app,
    "window": _window,
    "minimize": _minimize,
    "maximize": _maximize,
    "close": _close,
    "chevron-left": _chevron_left,
    "chevron-right": _chevron_right,
    "chevron-down": _chevron_down,
    "plus": _plus,
    "minus": _minus,
    "check": _check,
    "grid": _grid,
    "list": _list,
    "refresh": _refresh,
    "info": _info,
    "warning": _warning,
    "lock": _lock,
    "logout": _logout,
    "reboot": _reboot,
    "shutdown": _shutdown,
    "keyboard": _keyboard,
    "calendar": _calendar,
    "music": _music,
    "store": _store,
}

# Отображение категорий .desktop и имён иконочных тем на иконки LDE.
_ALIASES = {
    "utilities-terminal": "terminal",
    "terminal": "terminal",
    "system-file-manager": "files",
    "folder": "folder",
    "folder-open": "folder",
    "web-browser": "browser",
    "firefox": "browser",
    "browser": "browser",
    "text-editor": "text-editor",
    "accessories-text-editor": "text-editor",
    "image-viewer": "image",
    "media": "media",
    "store": "store",
    "c-os-app-center": "store",
    "multimedia": "media",
    "audio": "music",
    "settings": "settings",
    "preferences-system": "settings",
    "system-software-install": "app",
    "display": "display",
    "video-display": "display",
    "network-wireless": "wifi",
    "network": "globe",
    "calendar": "calendar",
}


def resolve(icon_name: str) -> str:
    """Возвращает имя поддерживаемой иконки для произвольного имени темы."""
    if not icon_name:
        return "app"
    key = icon_name.strip().lower()
    for prefix in ("applications-", "preferences-", "system-"):
        if key in _PAINTERS:
            return key
        del prefix
    if key in _PAINTERS:
        return key
    if key in _ALIASES:
        return _ALIASES[key]
    # Частичное совпадение по ключевым словам.
    for needle, mapped in (
        ("term", "terminal"),
        ("file", "files"),
        ("browser", "browser"),
        ("net", "globe"),
        ("folder", "folder"),
        ("edit", "text-editor"),
        ("image", "image"),
        ("video", "media"),
        ("music", "music"),
        ("audio", "music"),
        ("calendar", "calendar"),
        ("setting", "settings"),
        ("display", "display"),
    ):
        if needle in key:
            return mapped
    return "app"


def draw(canvas, name: str, x, y, size, color, width=2.0) -> None:
    painter = _PAINTERS.get(name)
    if painter is None:
        painter = _PAINTERS[resolve(name)]
    painter(IconPainter(canvas, x, y, size, color, width))


@functools.lru_cache(maxsize=256)
def cached(names_key: str, size: int, color: tuple, width: float):
    """Возвращает готовое RGBA-изображение иконки (для панели и профилей)."""
    from PIL import Image

    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    from .canvas import Canvas

    draw(Canvas(image), names_key, 0, 0, size, color, width)
    return image


def clear_cache() -> None:
    cached.cache_clear()
