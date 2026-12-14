"""Быстрые настройки LDE.

Громкость, яркость, тема, обои, часы с текущим поясом (клик открывает
выбор пояса), переход в полные настройки и питание. Недоступные функции
показаны серым с пояснением — без «мёртвых» кнопок.
"""

from __future__ import annotations

import datetime as _dt

from lde.render import icons, widgets
from lde.render.canvas import Canvas
from lde.shell import wallpaper
from lde.system import timezones as tz_mod
from lde.theme import ACCENTS, WALLPAPERS

# Вертикальный ритм панели в логических пикселях. GAPS — «воздух» между
# блоками (его можно сжать), FIXED — сами элементы (ползунки, переключатель,
# кнопки: их высота задаётся содержимым и не сжимается).
_GAPS = (58, 4, 40, 38, 40, 66, 12)
_FIXED = (56, 56, 34, 36)
# Высота ползунка, под которым показано пояснение «почему недоступно».
_SLIDER_DETAIL_EXTRA = 14
_BLOCKS_TOTAL = sum(_GAPS) + sum(_FIXED)


class QuickSettings:
    KEY = "quick"

    def __init__(self, ctx):
        self.ctx = ctx

    def rect(self, width, height):
        theme = self.ctx.theme
        w = theme.metric("quick_width")
        margin = theme.metric("panel_height") + 8
        # Высота = сумма блоков в логических пикселях × масштаб. Если экран
        # ниже, карточка всё равно влезает: интервалы сжимаются (см. render).
        # +14 — место под строку «Sway не подключён» внизу карточки.
        h = theme.px(16) * 2 + theme.px(_BLOCKS_TOTAL) + theme.px(16)
        x1 = width - 12
        x0 = x1 - w
        if self.ctx.settings.get("panel", "position") == "top":
            y0 = margin
        else:
            y0 = height - margin - h
        return (max(8, x0), max(8, y0), max(8, x0) + w, min(height - 8, y0 + h))

    def render(self, canvas: Canvas, box, hits=None) -> None:
        ctx = self.ctx
        theme = ctx.theme
        state = ctx.state
        layer = hits if hits is not None else ctx.hits
        x0, y0, x1, y1 = [int(v) for v in box]
        radius = theme.metric("radius_large")
        # Локальный коэффициент «влезания»: на низком экране содержимое
        # панели уменьшается целиком (и отступы, и шрифты), а не наезжает
        # друг на друга. При обычном размере коэффициент равен 1.
        indicators = state.indicators or {}
        volume = indicators.get("volume")
        brightness = indicators.get("brightness")
        volume_ready = bool(volume and volume.available)
        brightness_ready = bool(brightness and brightness.available)
        needed = theme.px(_BLOCKS_TOTAL + 32) + sum(
            theme.px(_SLIDER_DETAIL_EXTRA)
            for ready in (volume_ready, brightness_ready) if not ready)
        fit = max(0.6, min(1.0, (y1 - y0) / max(1, needed)))
        self._fit = fit
        P = lambda value: int(round(theme.px(value) * fit))  # noqa: E731
        T = lambda name: max(9, int(round(theme.metric(name) * fit)))  # noqa: E731
        pad = P(16)

        canvas.soft_shadow((x0, y0, x1, y1), radius, theme.color("shadow"), 22, 8)
        canvas.glass((x0, y0, x1, y1), theme, radius)

        # --- шапка: хост и питание ---
        canvas.text((x0 + pad, y0 + pad + P(4)), _host(), T("font_title"),
                    theme.color("text"), bold=True)
        canvas.text((x0 + pad, y0 + pad + P(28)), _session_line(), T("font_small"),
                    theme.color("text_faint"))

        power_x = x1 - pad - P(30)
        for icon, action, supported in _power_row(ctx):
            btn = (power_x, y0 + pad, power_x + P(30), y0 + pad + P(30))
            hovered = _hover(ctx, "power", action) and supported
            if hovered:
                canvas.rounded(btn, P(10), theme.with_alpha("danger" if action in ("shutdown", "reboot") else "text", 50))
            color = theme.color("text") if supported else theme.with_alpha("text", 55)
            glyph = P(16)
            canvas.icon(icon, btn[0] + P(7), btn[1] + P(7), glyph, color, 1.8)
            if supported:
                ctx.hit(btn, "power", action, hits=layer)
            else:
                ctx.hit(btn, "power.unsupported", (action, icon), hits=layer)
            power_x -= P(34)

        top = y0 + pad + P(58)
        # --- громкость ---
        top = self._render_slider(canvas, layer, x0 + pad, x1 - pad, top,
                                  "Громкость", "volume",
                                  (volume.value or 0) / 100 if volume and volume.value is not None else 0.0,
                                  volume.available if volume else False,
                                  detail=None if (volume and volume.available) else
                                  "pactl/wpctl не найдены")
        # --- яркость ---
        top = self._render_slider(canvas, layer, x0 + pad, x1 - pad, top,
                                  "Яркость", "brightness",
                                  (brightness.value or 0) / 100 if brightness and brightness.value is not None else 0.5,
                                  brightness.available if brightness else False,
                                  detail=None if (brightness and brightness.available)
                                  else "нет подсветки в /sys/class/backlight")

        # --- переключатели ---
        # --- часы и часовой пояс -------------------------------------------
        top = self._render_clock_block(canvas, layer, x0 + pad, x1 - pad, top,
                                       T, P)

        top += P(4)
        dark = ctx.settings.get("theme", "mode") == "dark"
        row = (x0 + pad, top, x1 - pad, top + P(34))
        widgets.toggle(canvas, row, theme, dark, "Тёмное оформление")
        ctx.hit(row, "theme.mode", "dark" if not dark else "light", hits=layer)
        top += P(40)

        # --- акценты ---
        canvas.text((x0 + pad, top + P(2)), "Акцент", T("font_small"),
                    theme.color("text_dim"))
        swatch = P(26)
        sx = x1 - pad - swatch
        for name in reversed(list(ACCENTS)):
            box_sw = (sx - swatch, top - P(2), sx, top - P(2) + swatch)
            active = ctx.settings.get("theme", "accent") == name
            canvas.circle((box_sw[0] + box_sw[2]) / 2, (box_sw[1] + box_sw[3]) / 2,
                          swatch / 2, (*ACCENTS[name][0], 255))
            if active:
                canvas.circle((box_sw[0] + box_sw[2]) / 2, (box_sw[1] + box_sw[3]) / 2,
                              swatch / 2 + P(4), theme.color("text"), 1.5)
            ctx.hit(box_sw, "theme.accent", name, hits=layer)
            sx -= swatch + P(8)
        top += P(38)

        # --- обои ---
        canvas.text((x0 + pad, top + P(2)), "Обои", T("font_small"),
                    theme.color("text_dim"))
        thumb_w, thumb_h = P(60), P(34)
        tx = x1 - pad - thumb_w
        for name in reversed(WALLPAPERS):
            box_th = (tx, top + P(18), tx + thumb_w, top + P(18) + thumb_h)
            image = wallpaper.render(name, thumb_w, thumb_h,
                                     ctx.settings.get("theme", "mode") == "light")
            active = ctx.settings.get("theme", "wallpaper") == name
            canvas.paste_rounded(image, box_th, P(8))
            canvas.rounded(box_th, P(8), theme.color("text") if active else theme.color("border"),
                           width=1.5)
            ctx.hit(box_th, "theme.wallpaper", name, hits=layer)
            tx -= thumb_w + P(8)
        top += P(66)

        # --- нижние кнопки ---
        # Панель фиксированной высоты, поэтому низ считаем от последнего
        # отрисованного элемента, а не от края: при масштабе 1.5× иначе
        # кнопки наезжают на миниатюры обоев.
        canvas.separator(x0 + pad, top, x1 - pad, theme)
        bottom = top + P(12) + P(36)
        settings_w = canvas.text_width("Настройки", T("font_small")) + P(46)
        settings_box = (x0 + pad, bottom - P(36), x0 + pad + settings_w, bottom)
        widgets.pill(canvas, settings_box, theme, "Настройки", icon="settings",
                     hovered=_hover(ctx, "settings.open", None))
        ctx.hit(settings_box, "settings.open", None, hits=layer)

        restart_w = canvas.text_width("Оболочка", T("font_small")) + P(46)
        restart_box = (settings_box[2] + P(8), bottom - P(36),
                       settings_box[2] + P(8) + restart_w, bottom)
        widgets.pill(canvas, restart_box, theme, "Оболочка", icon="refresh",
                     hovered=_hover(ctx, "shell.restart", None))
        ctx.hit(restart_box, "shell.restart", None, hits=layer)

        if not state.compositor_connected:
            canvas.text(((x0 + x1) / 2, y1 - pad + P(6)),
                        "Sway не подключён: команды окон недоступны",
                        max(9, T("font_small") - 1), theme.color("warn"),
                        anchor="mm")

    # --- часы и часовой пояс ---------------------------------------------
    def _render_clock_block(self, canvas, layer, x0, x1, top, T, P):
        """Строка «время · пояс»: показывает факт и ведёт к выбору пояса."""
        ctx = self.ctx
        theme = ctx.theme
        state = ctx.state
        zone = ctx.settings.get("behavior", "timezone") or "UTC"
        local = tz_mod.zone_time(zone, state.now.astimezone(_dt.timezone.utc))
        clock = local.strftime("%H:%M") if local else "--:--"
        offset = tz_mod.utc_offset_text(zone)
        abbr = tz_mod.abbreviation(zone)
        if abbr and (abbr[0] in "+-" or abbr.isdigit()
                     or abbr.startswith(("UTC", "GMT"))):
            abbr = ""      # «UTC · UTC+00 · UTC» — это не три разных факта
        row = (x0, top, x1, top + P(34))
        hovered = ctx.state.hover == "timezone.open:None"
        if hovered:
            canvas.rounded(row, P(10), theme.with_alpha("text", 14))
        canvas.icon("globe", x0 + P(2), top + P(8), P(18),
                    theme.color("accent"), 1.8)
        canvas.text((x0 + P(28), (row[1] + row[3]) / 2), clock, T("font_title"),
                    theme.color("text"), bold=True, anchor="lm")
        meta = f"{zone} · {offset}" + (f" · {abbr}" if abbr else "")
        canvas.text((x1, (row[1] + row[3]) / 2), meta, T("font_small"),
                    theme.color("text_dim"), anchor="rm")
        ctx.hit(row, "timezone.open", None, hits=layer)
        return top + P(40)

    # --- ползунок с подписью --------------------------------------------
    def _render_slider(self, canvas, layer, x0, x1, top, label, target, value, available, detail=None):
        ctx = self.ctx
        theme = ctx.theme
        P = theme.px
        size = theme.metric("font_small")
        color = theme.color("text") if available else theme.color("text_faint")
        canvas.icon("volume" if target == "volume" else "brightness",
                    x0, top + P(2), P(16), color, 1.8)
        canvas.text((x0 + P(24), top + P(2)), label, size, color)
        percent = int(round(max(0.0, min(1.0, value)) * 100))
        canvas.text((x1, top + P(2)), f"{percent}%", size,
                    color if available else theme.color("text_faint"), anchor="ra")
        slider_box = (x0, top + P(24), x1, top + P(44))
        widgets.slider(canvas, slider_box, theme, value, enabled=available)
        if available:
            ctx.hit(slider_box, "slider.set", target, cursor="pointer", hits=layer)
        else:
            # Ползунок виден, но неактивен: клик по нему объясняет причину,
            # а не молча игнорируется.
            ctx.hit(slider_box, "slider.unavailable", (target, detail),
                    cursor="not-allowed", hits=layer)
            if detail:
                canvas.text((x0 + P(24), top + P(46)), detail, size - 1,
                            theme.color("text_faint"))
                return top + P(70)
        return top + P(56)


def _host() -> str:
    from lde.system import sysinfo

    return sysinfo.hostname()


def _session_line() -> str:
    import os

    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "LDE")
    session = os.environ.get("XDG_SESSION_TYPE", "wayland")
    return f"{desktop} · {session}"


def _power_row(ctx):
    supported = {a: s for a, _l, _i, s, _h in ctx.actions.power_actions()}
    return [
        ("lock", "lock", supported.get("lock", False)),
        ("reboot", "reboot", supported.get("reboot", False)),
        ("shutdown", "shutdown", supported.get("shutdown", False)),
    ]


def _hover(ctx, action, data) -> bool:
    hover = ctx.state.hover
    return hover is not None and hover == f"{action}:{data}"
