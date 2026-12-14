"""Переиспользуемые элементы интерфейса LDE.

Каждый элемент — «чистая» функция отрисовки плюс разметка зон нажатия.
Компоненты хранят список ``Hit`` (прямоугольник + идентификатор действия),
поэтому один и тот же кадр обслуживает и мышь, и клавиатуру.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from lde.i18n import translate


class Hit:
    """Прямоугольная область, реагирующая на нажатие."""

    __slots__ = ("x0", "y0", "x1", "y1", "action", "data", "cursor")

    def __init__(self, box, action, data=None, cursor="pointer"):
        self.x0, self.y0, self.x1, self.y1 = box
        self.action = action
        self.data = data
        self.cursor = cursor

    def contains(self, x, y) -> bool:
        return self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1

    @property
    def box(self):
        return (self.x0, self.y0, self.x1, self.y1)


@dataclass
class HitLayer:
    """Набор зон нажатия, собранный во время отрисовки."""

    hits: list = field(default_factory=list)

    def add(self, box, action, data=None, cursor="pointer") -> Hit:
        hit = Hit(box, action, data, cursor)
        self.hits.append(hit)
        return hit

    def clear(self) -> None:
        self.hits.clear()

    def hit_at(self, x, y):
        # Идём с конца: последние добавленные элементы рисуются поверх.
        for hit in reversed(self.hits):
            if hit.contains(x, y):
                return hit
        return None


# --- «светофор» управления окном ----------------------------------
TRAFFIC_ORDER = ("close", "min", "max")       # слева направо, как в macOS
TRAFFIC_COLOR = {"min": "light_min", "max": "light_max", "close": "light_close"}
TRAFFIC_GLYPH = {"min": "minus", "max": "plus", "close": "close"}


def traffic_lights(canvas, box, theme, hovered_index=None, dimmed=False) -> list:
    """Три кружка закрыть/свернуть/развернуть. Возвращает список центров.

    ``hovered_index`` — какая кнопка под курсором; тогда все три становятся
    насыщенными, а у наведённой проступает глиф (как в macOS).
    """
    x0, y0, x1, y1 = box
    cy = (y0 + y1) / 2
    radius = max(1.0, (y1 - y0) / 2)
    gap = radius * 3.1
    centers = []
    for index, key in enumerate(TRAFFIC_ORDER):
        cx = x0 + radius + index * gap
        color = theme.color(TRAFFIC_COLOR[key])
        if dimmed and hovered_index is None:
            # Неактивное окно: кружки приглушены до серо-пастельного тона.
            color = theme.mix(color, theme.color("text_faint"), 0.5)
        canvas.circle(cx, cy, radius, color)
        # Тонкий ободок: кружки читаются ровно и на тёмной, и на светлой панели.
        canvas.circle(cx, cy, radius + 0.5, theme.with_alpha("text", 26), 1)
        if hovered_index == index:
            glyph = TRAFFIC_GLYPH[key]
            size = radius * 1.5
            canvas.icon(glyph, cx - size / 2, cy - size / 2, size,
                        (10, 12, 16, 165), 1.6)
        centers.append((cx, cy))
    return centers


# --- фон под кнопкой --------------------------------------------------
def button_bg(canvas, box, theme, hovered=False, active=False, radius=None, accent=False):
    radius = theme.metric("radius_small") if radius is None else radius
    x0, y0, x1, y1 = box
    if accent:
        canvas.accent_gradient((x0, y0, x1, y1), radius, theme)
    elif active:
        canvas.rounded((x0, y0, x1, y1), radius, theme.color("surface_active"))
    elif hovered:
        canvas.rounded((x0, y0, x1, y1), radius, theme.color("surface_hover"))


def pill(canvas, box, theme, text, size=None, icon=None, active=False,
         hovered=False, accent=False, text_color=None, padding=10, gap=6):
    """Кнопка-«пилюля» с необязательной иконкой. Возвращает ширину текста."""
    size = size or theme.metric("font_small")
    x0, y0, x1, y1 = box
    padding = theme.px(padding)
    gap = theme.px(gap)
    button_bg(canvas, box, theme, hovered, active, radius=(y1 - y0) / 2, accent=accent)
    fg = text_color or (theme.on_accent() if accent else theme.color("text"))
    cy = (y0 + y1) / 2
    content_w = 0
    if icon:
        content_w += size + (gap if text else 0)
    if text:
        content_w += canvas.text_width(text, size)
    cursor = x0 + (x1 - x0 - content_w) / 2
    if icon:
        canvas.icon(icon, cursor, cy - size / 2, size, fg, 1.9)
        cursor += size + (gap if text else 0)
    if text:
        canvas.text((cursor, cy), text, size, fg, anchor="lm")
    return content_w


def toggle(canvas, box, theme, on: bool, label: str | None = None, size=None):
    """Переключатель с подписью справа."""
    size = size or theme.metric("font_ui")
    x0, y0, x1, y1 = box
    track_w = theme.px(44)
    track_h = theme.px(24)
    ty = (y0 + y1) / 2 - track_h / 2
    track = (x0, ty, x0 + track_w, ty + track_h)
    if on:
        canvas.accent_gradient(track, track_h / 2, theme)
    else:
        canvas.rounded(track, track_h / 2, theme.with_alpha("text", 40))
    inset = theme.px(3)
    knob_r = track_h / 2 - inset
    kx = x0 + track_w - knob_r - inset if on else x0 + knob_r + inset
    canvas.circle(kx, ty + track_h / 2, knob_r, (255, 255, 255, 244))
    if label:
        canvas.text((x0 + track_w + theme.px(12), (y0 + y1) / 2), label, size,
                    theme.color("text"), anchor="lm")


def slider(canvas, box, theme, value: float, enabled=True):
    """Горизонтальный ползунок 0..1 с точкой. Возвращает геометрию трека."""
    x0, y0, x1, y1 = box
    cy = (y0 + y1) / 2
    P = theme.px
    h = P(8)
    track = (x0, cy - h / 2, x1, cy + h / 2)
    canvas.rounded(track, h / 2, theme.with_alpha("text", 38 if enabled else 18))
    value = max(0.0, min(1.0, value))
    filled = (x0, cy - h / 2, x0 + (x1 - x0) * value, cy + h / 2)
    if value > 0:
        if enabled:
            canvas.accent_gradient(filled, h / 2, theme)
        else:
            canvas.rounded(filled, h / 2, theme.with_alpha("text", 34))
    if enabled:
        kx = x0 + (x1 - x0) * value
        knob = P(8.5)
        canvas.circle(kx, cy, knob, theme.color("surface_raised"))
        canvas.circle(kx, cy, knob, theme.color("border_strong"), width=1)
        canvas.circle(kx, cy, knob * 0.53, theme.color("accent"))
    else:
        kx = x0 + (x1 - x0) * value
        canvas.circle(kx, cy, P(7), theme.with_alpha("text", 40))
    return track


def card(canvas, box, theme, title=None, subtitle=None, radius=None):
    """Карточка настроек с заголовком; возвращает внутреннюю область."""
    radius = theme.metric("radius") if radius is None else radius
    canvas.glass(box, theme, radius)
    x0, y0, x1, y1 = box
    pad = theme.px(16)
    inner_y = y0 + pad
    if title:
        canvas.text((x0 + pad, inner_y), title, theme.metric("font_title"),
                    theme.color("text"), bold=True)
        inner_y += theme.metric("font_title") + 4
    if subtitle:
        canvas.text((x0 + pad, inner_y), subtitle, theme.metric("font_small"),
                    theme.color("text_dim"))
        inner_y += theme.metric("font_small") + 6
    return (x0 + pad, inner_y, x1 - pad, y1 - pad)


def section_label(canvas, xy, theme, text):
    canvas.text(xy, translate(text).upper(), theme.metric("font_small"),
                theme.color("text_faint"), bold=True)


def icon_button(canvas, box, theme, icon, hovered=False, active=False, size=None,
                color=None, tooltip_hint=False):
    x0, y0, x1, y1 = box
    size = size or int(min(x1 - x0, y1 - y0) * 0.55)
    radius = (y1 - y0) / 2
    button_bg(canvas, box, theme, hovered, active, radius=radius)
    fg = color or theme.color("text")
    canvas.icon(icon, (x0 + x1) / 2 - size / 2, (y0 + y1) / 2 - size / 2, size, fg, 1.9)


def badge(canvas, box, theme, text, accent=True):
    x0, y0, x1, y1 = box
    r = (y1 - y0) / 2
    if accent:
        canvas.accent_gradient(box, r, theme)
        fg = theme.on_accent()
    else:
        canvas.rounded(box, r, theme.with_alpha("text", 26))
        fg = theme.color("text_dim")
    canvas.text(((x0 + x1) / 2, (y0 + y1) / 2), text, theme.metric("font_small"),
                fg, bold=True, anchor="mm")


def scrollbar(canvas, box, theme, offset, visible_ratio, thumb_ratio):
    """Тонкий индикатор прокрутки (не перехватывает ввод)."""
    x0, y0, x1, y1 = box
    canvas.rounded(box, (x1 - x0) / 2, theme.with_alpha("text", 18))
    h = (y1 - y0) * max(0.06, thumb_ratio)
    top = y0 + (y1 - y0 - h) * max(0.0, min(1.0, offset))
    canvas.rounded((x0, top, x1, top + h), (x1 - x0) / 2, theme.with_alpha("text", 70))
