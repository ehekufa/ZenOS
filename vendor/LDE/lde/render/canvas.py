"""Canvas — векторные примитивы поверх RGBA-изображения Pillow.

Компоненты интерфейса не рисуют напрямую через ``ImageDraw``: они говорят
«скруглённый прямоугольник с радиусом 16», а Canvas строит геометрию сам.
Благодаря этому оболочка выглядит как векторная, а не как пиксельный рисунок:

* скругления не ступенчатые — углы считаются в 4× разрешении и уменьшаются
  фильтром BOX (усреднение по площади, без «звона»), то есть получают
  настоящий альфа-сглаженный край;
* линии, дуги, эллипсы и полигоны тоже рисуются с суперсэмплингом;
* полная заливка больших прямоугольников при этом остаётся дешёвой: в 4×
  считаются только углы (кривизна), а прямые участки заливаются 1:1.

Почему не «просто отрисовать в 2× и уменьшить весь кадр»: панель, меню и
карточки — это в основном прямые края, которые должны оставаться пиксельно
резкими, а не размытыми. Сглаживается только то, что действительно кривое.

Pillow не смешивает полупрозрачный цвет с уже нарисованным пикселем при
прямом рисовании, поэтому каждый примитив собирается как маска (``L``) и
накладывается на кадр один раз через ``alpha_composite`` — так прозрачность
не «складывается» на пересечениях элементов.
"""

from __future__ import annotations

import functools
import math

from PIL import Image, ImageChops, ImageColor, ImageDraw

from . import fonts, icons
from lde.i18n import translate

# Коэффициент суперсэмплинга для кривых. 4 — заметно гладко при скромной цене;
# 8 почти не даёт выигрыша на глаз, но вчетверо дороже.
SS = 4


def _rgba(color) -> tuple:
    """Нормализует цвет к (r, g, b, a) с целыми компонентами."""
    if color is None:
        return (0, 0, 0, 0)
    if isinstance(color, str):
        color = ImageColor.getrgb(color)
    if len(color) == 3:
        color = (color[0], color[1], color[2], 255)
    return tuple(int(max(0, min(255, round(c)))) for c in color[:4])


def _corner(radius: int, inner: float = 0.0) -> Image.Image:
    """Маска четверти скругления radius×radius со сглаженным краем.

    ``inner`` > 0 превращает диск в кольцо — так рисуются контуры толщиной w
    (внешний радиус r, внутренний r - w). Результат кешируется: радиусы в
    интерфейсе повторяются десятками раз за кадр.
    """
    radius = max(1, int(radius))
    r = radius * SS
    big = Image.new("L", (r, r), 0)
    draw = ImageDraw.Draw(big)
    # Круг радиуса r с центром в правом нижнем углу: его левая верхняя четверть
    # и есть скругление, которое потом отражается в остальные три угла.
    draw.ellipse((0, 0, 2 * r, 2 * r), fill=255)
    if inner > 0:
        ri = max(0.0, (radius - float(inner)) * SS)
        draw.ellipse((r - ri, r - ri, r + ri, r + ri), fill=0)
    return big.resize((radius, radius), Image.BOX)


_corner = functools.lru_cache(maxsize=256)(_corner)


def _fill_rect(draw, box) -> None:
    """Прямоугольник только если он не вырожден (Pillow падает на пустом)."""
    x0, y0, x1, y1 = [round(v) for v in box]
    if x1 < x0 or y1 < y0:
        return
    draw.rectangle((x0, y0, x1, y1), fill=255)


class Canvas:
    def __init__(self, image: Image.Image):
        self.image = image.convert("RGBA")
        self.draw = ImageDraw.Draw(self.image, "RGBA")

    # --- жизненный цикл ------------------------------------------------
    @classmethod
    def create(cls, width: int, height: int, fill=(0, 0, 0, 0)) -> "Canvas":
        return cls(Image.new("RGBA", (max(1, int(width)), max(1, int(height))), fill))

    def size(self):
        return self.image.size

    def copy(self) -> "Canvas":
        return Canvas(self.image.copy())

    def resized(self, width: int, height: int) -> "Canvas":
        return Canvas(self.image.resize((max(1, int(width)), max(1, int(height))), Image.LANCZOS))

    def to_png(self, path) -> None:
        self.image.save(path, "PNG")

    def to_rgba_bytes(self) -> bytes:
        return self.image.tobytes("raw", "RGBA")

    # --- наложение масок ------------------------------------------------
    def _paint(self, mask: Image.Image, origin, color) -> None:
        """Накладывает цвет по маске (значение 255 = полный цвет)."""
        rgba = _rgba(color)
        if rgba[3] == 0 or mask is None:
            return
        if rgba[3] < 255:
            mask = mask.point(lambda v: (v * rgba[3]) // 255)
        patch = Image.new("RGBA", mask.size, (rgba[0], rgba[1], rgba[2], 255))
        patch.putalpha(mask)
        self.image.alpha_composite(patch, (int(origin[0]), int(origin[1])))

    def _clip(self, box):
        """Целые границы слоя, обрезанные по изображению."""
        x0 = max(0, int(math.floor(box[0])))
        y0 = max(0, int(math.floor(box[1])))
        x1 = min(self.image.width, int(math.ceil(box[2])))
        y1 = min(self.image.height, int(math.ceil(box[3])))
        if x1 <= x0 or y1 <= y0:
            return None
        return (x0, y0, x1, y1)

    def _ss_layer(self, box, ss=SS):
        """Пустой слой в ss× разрешении: (x0, y0, ss, draw, image)."""
        clip = self._clip(box)
        if clip is None:
            return None
        x0, y0, x1, y1 = clip
        big = Image.new("L", ((x1 - x0) * ss, (y1 - y0) * ss), 0)
        return (x0, y0, ss, ImageDraw.Draw(big), big)

    def _ss_finish(self, layer, color) -> None:
        if layer is None:
            return
        x0, y0, ss, _draw, big = layer
        small = big.resize((big.width // ss, big.height // ss), Image.BOX)
        self._paint(small, (x0, y0), color)

    # --- базовые примитивы ---------------------------------------------
    def fill(self, color) -> None:
        """Полная заливка: заменяет содержимое (в том числе непрозрачно)."""
        self.image.paste(Image.new("RGBA", self.image.size, _rgba(color)), (0, 0))
        self.draw = ImageDraw.Draw(self.image, "RGBA")

    def rect(self, box, color, width=0) -> None:
        x0, y0, x1, y1 = _box(box)
        rgba = _rgba(color)
        if x1 - x0 < 1 or y1 - y0 < 1 or rgba[3] == 0:
            return
        clip = self._clip((x0 - width - 1, y0 - width - 1, x1 + width + 1, y1 + width + 1))
        if clip is None:
            return
        cx0, cy0, cx1, cy1 = clip
        mask = Image.new("L", (cx1 - cx0, cy1 - cy0), 0)
        d = ImageDraw.Draw(mask)
        a = (round(x0) - cx0, round(y0) - cy0,
             round(x1) - 1 - cx0, round(y1) - 1 - cy0)
        if width:
            d.rectangle(a, outline=255, width=max(1, int(round(width))))
        else:
            _fill_rect(d, (a[0], a[1], a[2], a[3]))
        self._paint(mask, (cx0, cy0), rgba)

    def rounded(self, box, radius, color, width=0) -> None:
        """Скруглённый прямоугольник с векторным (сглаженным) краем."""
        x0, y0, x1, y1 = _box(box)
        w, h = x1 - x0, y1 - y0
        if w < 1 or h < 1:
            return
        rgba = _rgba(color)
        if rgba[3] == 0:
            return
        r = max(0.0, min(float(radius), w / 2.0, h / 2.0))
        stroke = max(0.0, float(width))
        if r < 1.0:
            self.rect((x0, y0, x1, y1), rgba, width=int(round(stroke)))
            return

        pad = int(math.ceil(stroke)) + 2
        clip = self._clip((x0 - pad, y0 - pad, x1 + pad, y1 + pad))
        if clip is None:
            return
        cx0, cy0, cx1, cy1 = clip
        mask = Image.new("L", (cx1 - cx0, cy1 - cy0), 0)

        X0, Y0 = round(x0) - cx0, round(y0) - cy0
        X1, Y1 = round(x1) - 1 - cx0, round(y1) - 1 - cy0
        ri = int(round(r))
        ri = max(1, min(ri, (X1 - X0 + 1) // 2, (Y1 - Y0 + 1) // 2))

        corner = _corner(ri, stroke)
        # Прямые участки — 1:1, без суперсэмплинга: они и так резкие.
        d = ImageDraw.Draw(mask)
        if stroke:
            t = max(1, int(round(stroke)))
            _fill_rect(d, (X0 + ri, Y0, X1 - ri, Y0 + t - 1))          # верх
            _fill_rect(d, (X0 + ri, Y1 - t + 1, X1 - ri, Y1))          # низ
            _fill_rect(d, (X0, Y0 + ri, X0 + t - 1, Y1 - ri))          # лево
            _fill_rect(d, (X1 - t + 1, Y0 + ri, X1, Y1 - ri))          # право
        else:
            _fill_rect(d, (X0, Y0 + ri, X1, Y1 - ri))
            _fill_rect(d, (X0 + ri, Y0, X1 - ri, Y1))
        # Углы — маска четверти окружности, отражённая в четыре стороны.
        mask.paste(corner, (X0, Y0))
        mask.paste(corner.transpose(Image.FLIP_LEFT_RIGHT), (X1 - ri + 1, Y0))
        mask.paste(corner.transpose(Image.FLIP_TOP_BOTTOM), (X0, Y1 - ri + 1))
        mask.paste(corner.transpose(Image.ROTATE_180), (X1 - ri + 1, Y1 - ri + 1))
        self._paint(mask, (cx0, cy0), rgba)

    def ellipse(self, box, color, width=0) -> None:
        x0, y0, x1, y1 = _box(box)
        if x1 - x0 < 1 or y1 - y0 < 1:
            return
        stroke = max(0.0, float(width))
        pad = stroke + 2
        layer = self._ss_layer((x0 - pad, y0 - pad, x1 + pad, y1 + pad))
        if layer is None:
            return
        ox, oy, ss, d, _big = layer
        a = ((x0 - ox) * ss, (y0 - oy) * ss, (x1 - ox) * ss, (y1 - oy) * ss)
        if stroke:
            d.ellipse(a, outline=255, width=max(1, int(round(stroke * ss))))
        else:
            d.ellipse(a, fill=255)
        self._ss_finish(layer, color)

    def circle(self, cx, cy, r, color, width=0) -> None:
        self.ellipse((cx - r, cy - r, cx + r, cy + r), color, width)

    def line(self, points, color, width=1) -> None:
        if len(points) < 2:
            return
        w = max(1.0, float(width))
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        pad = w / 2 + 2
        layer = self._ss_layer((min(xs) - pad, min(ys) - pad,
                                max(xs) + pad, max(ys) + pad))
        if layer is None:
            return
        ox, oy, ss, d, _big = layer
        d.line([((p[0] - ox) * ss, (p[1] - oy) * ss) for p in points],
               fill=255, width=max(1, int(round(w * ss))), joint="curve")
        if w >= 1.6:  # скруглённые торцы: без них толстая линия выглядит обрубленной
            r = w / 2 * ss
            for p in (points[0], points[-1]):
                px, py = (p[0] - ox) * ss, (p[1] - oy) * ss
                d.ellipse((px - r, py - r, px + r, py + r), fill=255)
        self._ss_finish(layer, color)

    def arc(self, box, start, end, color, width=1) -> None:
        x0, y0, x1, y1 = _box(box)
        w = max(1.0, float(width))
        pad = w + 2
        layer = self._ss_layer((x0 - pad, y0 - pad, x1 + pad, y1 + pad))
        if layer is None:
            return
        ox, oy, ss, d, _big = layer
        d.arc(((x0 - ox) * ss, (y0 - oy) * ss, (x1 - ox) * ss, (y1 - oy) * ss),
              start=start, end=end, fill=255, width=max(1, int(round(w * ss))))
        self._ss_finish(layer, color)

    def polygon(self, points, color, outline=None, width=1) -> None:
        """Залитый многоугольник; контур рисуется отдельным проходом."""
        if not points:
            return
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        pad = max(2.0, float(width)) + 1
        if color is not None:
            layer = self._ss_layer((min(xs) - pad, min(ys) - pad,
                                    max(xs) + pad, max(ys) + pad))
            if layer is not None:
                ox, oy, ss, d, _big = layer
                d.polygon([((p[0] - ox) * ss, (p[1] - oy) * ss) for p in points], fill=255)
                self._ss_finish(layer, color)
        if outline:
            self.line(list(points) + [points[0]], outline, width)

    # --- градиенты ------------------------------------------------------
    def vertical_gradient(self, box, start, end, radius: float = 0.0) -> None:
        self._gradient(box, start, end, radius, vertical=True)

    def horizontal_gradient(self, box, start, end, radius: float = 0.0) -> None:
        self._gradient(box, start, end, radius, vertical=False)

    def _gradient(self, box, start, end, radius, vertical):
        x0, y0, x1, y1 = _box(box)
        clip = self._clip((x0, y0, x1, y1))
        if clip is None:
            return
        cx0, cy0, cx1, cy1 = clip
        w, h = cx1 - cx0, cy1 - cy0
        a, b = _rgba(start), _rgba(end)
        n = h if vertical else w
        # Одномерная растяжка + resize: без попиксельного цикла по всей площади.
        ramp = Image.new("RGBA", (1, n) if vertical else (n, 1))
        px = ramp.load()
        for i in range(n):
            t = i / max(1, n - 1)
            color = tuple(int(round(a[c] + (b[c] - a[c]) * t)) for c in range(4))
            if vertical:
                px[0, i] = color
            else:
                px[i, 0] = color
        grad = ramp.resize((w, h), Image.NEAREST)
        if radius:
            mask = Image.new("L", (w, h), 0)
            d = ImageDraw.Draw(mask)
            X0, Y0 = round(x0) - cx0, round(y0) - cy0
            X1, Y1 = round(x1) - 1 - cx0, round(y1) - 1 - cy0
            ri = int(round(min(float(radius), w / 2, h / 2)))
            if ri >= 1:
                corner = _corner(ri)
                _fill_rect(d, (X0, Y0 + ri, X1, Y1 - ri))
                _fill_rect(d, (X0 + ri, Y0, X1 - ri, Y1))
                mask.paste(corner, (X0, Y0))
                mask.paste(corner.transpose(Image.FLIP_LEFT_RIGHT), (X1 - ri + 1, Y0))
                mask.paste(corner.transpose(Image.FLIP_TOP_BOTTOM), (X0, Y1 - ri + 1))
                mask.paste(corner.transpose(Image.ROTATE_180), (X1 - ri + 1, Y1 - ri + 1))
            else:
                _fill_rect(d, (X0, Y0, X1, Y1))
            grad.putalpha(ImageChops.multiply(grad.getchannel("A"), mask))
        self.image.alpha_composite(grad, (cx0, cy0))

    # --- текст ----------------------------------------------------------
    def text(self, xy, text, size, color, bold=False, anchor="la") -> tuple:
        text = translate(text)
        if not text:
            return (0, 0, 0, 0)
        f = fonts.font(size, bold)
        width = max(2, int(self.draw.textlength(text, font=f)) + 8)
        height = max(2, int(size * 1.8))
        # Ограничивающий слой с запасом по всем направлениям от точки привязки.
        clip = self._clip((xy[0] - width, xy[1] - height, xy[0] + width, xy[1] + height))
        if clip is None:
            return (0, 0, 0, 0)
        ox, oy, _cx1, _cy1 = clip
        layer = Image.new("RGBA", (clip[2] - ox, clip[3] - oy), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer, "RGBA")
        d.text((float(xy[0]) - ox, float(xy[1]) - oy), text, font=f,
               fill=_rgba(color), anchor=anchor)
        self.image.alpha_composite(layer, (ox, oy))
        try:
            return self.draw.textbbox((float(xy[0]), float(xy[1])), text, font=f, anchor=anchor)
        except ValueError:
            return (0, 0, 0, 0)

    def text_width(self, text, size, bold=False) -> int:
        return fonts.text_width(translate(text), size, bold)

    def ellipsized(self, xy, text, size, color, max_width, bold=False, anchor="la"):
        localized = translate(text)
        return self.text(xy, fonts.ellipsize(localized, max_width, size, bold),
                         size, color, bold, anchor)

    # --- изображения и иконки -------------------------------------------
    def paste(self, image, xy) -> None:
        self.image.alpha_composite(image.convert("RGBA"), (int(xy[0]), int(xy[1])))

    def paste_rounded(self, image, box, radius) -> None:
        """Вставляет изображение по прямоугольнику со скруглёнными углами.

        Нужно для миниатюр обоев: квадратный растр не должен выглядывать из
        скруглённой рамки.
        """
        x0, y0, x1, y1 = [int(round(v)) for v in _box(box)]
        w, h = x1 - x0, y1 - y0
        if w < 1 or h < 1:
            return
        source = image.convert("RGBA")
        if source.size != (w, h):
            source = source.resize((w, h), Image.LANCZOS)
        r = max(0.0, min(float(radius), w / 2.0, h / 2.0))
        if r >= 1:
            mask = Image.new("L", (w, h), 0)
            d = ImageDraw.Draw(mask)
            ri = max(1, min(int(round(r)), w // 2, h // 2))
            corner = _corner(ri)
            _fill_rect(d, (0, ri, w - 1, h - ri))
            _fill_rect(d, (ri, 0, w - ri, h - 1))
            mask.paste(corner, (0, 0))
            mask.paste(corner.transpose(Image.FLIP_LEFT_RIGHT), (w - ri, 0))
            mask.paste(corner.transpose(Image.FLIP_TOP_BOTTOM), (0, h - ri))
            mask.paste(corner.transpose(Image.ROTATE_180), (w - ri, h - ri))
            source.putalpha(ImageChops.multiply(source.getchannel("A"), mask))
        self.image.alpha_composite(source, (x0, y0))

    def icon(self, name, x, y, size, color, width=2.0) -> None:
        icons.draw(self, name, x, y, size, color, width)

    # --- тени -----------------------------------------------------------
    def soft_shadow(self, box, radius, color, spread: int = 14, offset: int = 4) -> None:
        """Мягкая тень: считается в 1/4 разрешения и растягивается.

        Такой способ в 10–20 раз дешевле десятков вложенных скруглений и на
        глаз неотличим: тень и должна быть размытой.
        """
        x0, y0, x1, y1 = _box(box)
        r, g, b, a = _rgba(color)
        pad = int(spread)
        width = int(x1 - x0) + pad * 2
        height = int(y1 - y0) + pad * 2
        if width <= 0 or height <= 0 or a <= 0:
            return
        factor = 4 if max(width, height) > 120 else 2
        small_size = (max(2, width // factor), max(2, height // factor))
        small = Image.new("RGBA", small_size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(small)
        scale = small_size[0] / width
        draw.rounded_rectangle(
            (
                (pad * scale),
                (pad * scale) + offset * scale * 0.5,
                (pad + (x1 - x0)) * scale,
                (pad + (y1 - y0)) * scale + offset * scale * 0.5,
            ),
            radius=max(1, int(radius * scale)),
            fill=(r, g, b, a),
        )
        from PIL import ImageFilter

        small = small.filter(ImageFilter.GaussianBlur(radius=max(1, spread * scale * 0.5)))
        big = small.resize((width, height), Image.BILINEAR)
        self.image.alpha_composite(big, (int(x0) - pad, int(y0) - pad))

    def draw_rounded(self, box, radius, color) -> None:
        self.rounded(box, radius, color)

    # --- составные элементы оболочки ------------------------------------
    def panel_surface(self, box, radius, theme, border=True) -> None:
        x0, y0, x1, y1 = _box(box)
        self.rounded((x0, y0, x1, y1), radius, theme.color("surface"))
        if border:
            self.rounded((x0 + 0.5, y0 + 0.5, x1 - 0.5, y1 - 0.5), radius,
                         theme.color("border"), width=1)

    def accent_gradient(self, box, radius, theme, start_alpha=255, end_alpha=255) -> None:
        start, end = theme.gradient(start_alpha, end_alpha)
        self.horizontal_gradient(box, start, end, radius)

    def separator(self, x0, y, x1, theme) -> None:
        self.line([(x0, y), (x1, y)], theme.color("border"), 1)

    def glass(self, box, theme, radius=None) -> None:
        """Стеклянная карточка: подложка + контур + блик сверху."""
        x0, y0, x1, y1 = _box(box)
        radius = theme.metric("radius_large") if radius is None else radius
        self.panel_surface((x0, y0, x1, y1), radius, theme)
        self.rounded(
            (x0 + 1, y0 + 1, x1 - 1, y0 + 1 + radius),
            radius,
            theme.with_alpha("text", 12 if theme.mode == "dark" else 20),
        )


def _box(box):
    x0, y0, x1, y1 = box
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    return (float(x0), float(y0), float(x1), float(y1))


def rotate_point(x, y, angle):
    ca, sa = math.cos(angle), math.sin(angle)
    return x * ca - y * sa, x * sa + y * ca
