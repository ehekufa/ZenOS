"""Мировая карта часовых поясов для формы выбора пояса.

Рисуется тем же сглаженным канвасом, что и остальной интерфейс, но география
растеризуется один раз и кешируется маской: границы стран не меняются, поэтому
перерисовка карты при движении мыши стоит один ``alpha_composite``.
Ночь считается по реальному положению Солнца (``subsolar_point``) и кешируется
на полчаса игрового времени. Сеть не нужна: границы лежат в
``lde/data/world.json``.
"""

from __future__ import annotations

import datetime as _dt

from PIL import Image, ImageChops, ImageDraw

from lde.render.canvas import Canvas
from lde.system import timezones as tz

# Широта обрезана: Антарктику в 2/3 высоты карты не размазываем.
LAT_TOP = 85.0
LAT_BOTTOM = -60.0

_RADIUS = 14  # радиус скругления карты, в пикселях

# (ширина, высота) → (маска суши, маска контуров, маска скругления)
_GEO_CACHE: dict = {}
_NIGHT_CACHE: dict = {}


# --- проекция -----------------------------------------------------------
def project(lon: float, lat: float, box) -> tuple[float, float]:
    x0, y0, x1, y1 = box
    x = x0 + (lon + 180.0) / 360.0 * (x1 - x0)
    y = y0 + (LAT_TOP - lat) / (LAT_TOP - LAT_BOTTOM) * (y1 - y0)
    return x, y


def unproject(x: float, y: float, box) -> tuple[float, float]:
    x0, y0, x1, y1 = box
    lon = (x - x0) / max(1.0, (x1 - x0)) * 360.0 - 180.0
    lat = LAT_TOP - (y - y0) / max(1.0, (y1 - y0)) * (LAT_TOP - LAT_BOTTOM)
    return max(-180.0, min(180.0, lon)), max(LAT_BOTTOM, min(LAT_TOP, lat))


def _ring_points(ring, box):
    return [(project(ring[i], ring[i + 1], box))
            for i in range(0, len(ring) - 1, 2)]


# --- кеш географии ------------------------------------------------------
def _geo_masks(width: int, height: int, countries) -> tuple:
    """Маски суши и контуров в локальных координатах карты.

    Растеризация идёт в 3× и уменьшается LANCZOS — поэтому береговая линия
    гладкая, без «лесенки», а стоит это один раз на размер окна.
    """
    key = (width, height)
    cached = _GEO_CACHE.get(key)
    if cached is not None:
        return cached

    ss = 3
    big_w, big_h = width * ss, height * ss
    land = Image.new("L", (big_w, big_h), 0)
    lines = Image.new("L", (big_w, big_h), 0)
    land_draw = ImageDraw.Draw(land)
    line_draw = ImageDraw.Draw(lines)
    box = (0.0, 0.0, float(width), float(height))
    line_width = max(1, int(round(ss * 1.1)))

    for rings in countries.values():
        for ring in rings:
            pts = [(int(round(px * ss)), int(round(py * ss)))
                   for px, py in _ring_points(ring, box)]
            if len(pts) < 3:
                continue
            land_draw.polygon(pts, fill=255)
            line_draw.line(pts + [pts[0]], fill=255, width=line_width,
                           joint="curve")

    land_small = land.resize((width, height), Image.LANCZOS)
    lines_small = lines.resize((width, height), Image.LANCZOS)
    clip = Image.new("L", (width, height), 0)
    ImageDraw.Draw(clip).rounded_rectangle(
        (0, 0, width - 1, height - 1), radius=_RADIUS, fill=255)
    _GEO_CACHE[key] = (land_small, lines_small, clip)
    return _GEO_CACHE[key]


def invalidate_cache() -> None:
    _GEO_CACHE.clear()
    _NIGHT_CACHE.clear()


# --- ночь ---------------------------------------------------------------
def night_mask(width: int, height: int, now: _dt.datetime | None) -> "object":
    """Маска ночи (L-изображение) для карты указанного размера."""
    sun_lon, sun_lat = tz.subsolar_point(now)
    key = (width, height, round(sun_lon * 2) / 2, round(sun_lat * 2) / 2)
    cached = _NIGHT_CACHE.get(key)
    if cached is not None:
        return cached

    step = 3.0
    cols, rows = max(8, int(360 / step)), max(8, int(145 / step))
    small = Image.new("L", (cols, rows), 0)
    draw = ImageDraw.Draw(small)
    for row in range(rows):
        lat = LAT_TOP - (row + 0.5) * (LAT_TOP - LAT_BOTTOM) / rows
        for col in range(cols):
            lon = -180 + (col + 0.5) * 360 / cols
            if not tz.is_daylight(lon, lat, now):
                draw.point((col, row), fill=255)
    mask = small.resize((width, height), Image.BILINEAR)
    _NIGHT_CACHE[key] = mask
    if len(_NIGHT_CACHE) > 64:
        _NIGHT_CACHE.pop(next(iter(_NIGHT_CACHE)))
    return mask


def night_grid(box, now=None, step: float = 3.0):
    """Совместимость: (колонки, строки, маска строк, размер) по солнцу."""
    x0, y0, x1, y1 = box
    width, height = max(1, int(x1 - x0)), max(1, int(y1 - y0))
    cols, rows = max(8, int(360 / step)), max(8, int(145 / step))
    mask = []
    for row in range(rows):
        lat = LAT_TOP - (row + 0.5) * (LAT_TOP - LAT_BOTTOM) / rows
        line = bytearray()
        for col in range(cols):
            lon = -180 + (col + 0.5) * 360 / cols
            line.append(0 if tz.is_daylight(lon, lat, now) else 1)
        mask.append(bytes(line))
    return cols, rows, mask, (width, height)


def terminator(box, now=None, samples: int = 96):
    """Точки линии терминатора для мягкой подсветки границы дня и ночи."""
    points = []
    for lon, lat in tz.terminator_lons(now):
        points.append(project(lon, lat, box))
    return points


# --- отрисовка ----------------------------------------------------------
def draw(canvas: Canvas, box, theme, zone_index, *,
         selected_country: str | None = None,
         hover_country: str | None = None,
         now: _dt.datetime | None = None,
         show_night: bool = True) -> None:
    """Рисует карту в прямоугольнике ``box`` (экранные координаты)."""
    x0, y0, x1, y1 = [float(v) for v in box]
    width, height = int(round(x1 - x0)), int(round(y1 - y0))
    if width < 8 or height < 8:
        return
    dark = theme.mode == "dark"
    countries = zone_index.world["countries"]

    # Карта рисуется в собственный канвас и накладывается по скруглённой
    # маске — так ни ночь, ни подсветка не вылезают за рамку.
    region = Canvas.create(width, height)
    inner = (0.0, 0.0, float(width), float(height))
    ocean = (23, 31, 45, 255) if dark else (206, 220, 234, 255)
    region.rounded(inner, _RADIUS, ocean)

    land_mask, line_mask, clip_mask = _geo_masks(width, height, countries)

    # Суша чуть светлее океана, чтобы карта читалась и без подсветки.
    region._paint(land_mask, (0, 0),
                  (44, 56, 74, 255) if dark else (236, 242, 249, 255))

    # Ночь кладётся поверх суши тоже — иначе день и ночь не различить.
    if show_night:
        mask = night_mask(width, height, now)
        region._paint(mask, (0, 0), (2, 5, 14, 165) if dark else (24, 42, 92, 110))
        region.line(terminator(inner, now),
                    theme.with_alpha("warn", 80 if dark else 120), 1)

    region._paint(line_mask, (0, 0), theme.with_alpha("text", 80 if dark else 74))

    if hover_country and hover_country != selected_country:
        _paint_country(region, inner, countries, hover_country,
                       theme.with_alpha("accent", 80))
    if selected_country:
        _paint_country(region, inner, countries, selected_country,
                       theme.with_alpha("accent", 200))

    grid = theme.with_alpha("text", 16 if dark else 22)
    for lon in range(-150, 180, 30):
        gx, _ = project(lon, 0, inner)
        region.line([(gx, 2), (gx, height - 2)], grid, 1)
    for lat in (-30, 0, 30, 60):
        _, gy = project(0, lat, inner)
        region.line([(2, gy), (width - 2, gy)], grid, 1)
    region.rounded(inner, _RADIUS,
                   theme.with_alpha("text", 46 if dark else 56), width=1)

    region.image.putalpha(ImageChops.multiply(region.image.getchannel("A"),
                                              clip_mask))
    canvas.image.alpha_composite(region.image, (int(round(x0)), int(round(y0))))


def _paint_country(canvas: Canvas, box, countries, code, color) -> None:
    for ring in countries.get(code, []):
        points = _ring_points(ring, box)
        if len(points) >= 3:
            canvas.polygon(points, color)
