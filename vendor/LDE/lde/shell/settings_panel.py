"""«LDE Настройки» — панель настроек внутри оболочки.

Разделы: Оформление, Панель, Поведение, Система. Все переключатели
немедленно применяются и сохраняются в ~/.config/lde/settings.json.
"""

from __future__ import annotations

from lde.i18n import LANGUAGES, LANGUAGE_NAMES
from lde.render import icons, widgets
from lde.render.canvas import Canvas
from lde.shell import wallpaper
from lde.system import sysinfo
from lde.system import timezones as tz_mod
from lde.theme import ACCENTS, WALLPAPERS

SECTIONS = (
    ("theme", "Оформление", "palette"),
    ("panel", "Панель", "display"),
    ("behavior", "Поведение", "settings"),
    ("system", "Система", "info"),
)


class SettingsPanel:
    KEY = "settings"

    def __init__(self, ctx):
        self.ctx = ctx

    def rect(self, width, height):
        theme = self.ctx.theme
        w = min(theme.metric("settings_width"), int(width - (100 if width > 900 else 24)))
        h = min(theme.metric("settings_height"), int(height - 80))
        x0 = int(width / 2 - w / 2)
        y0 = int(height / 2 - h / 2)
        return (x0, y0, x0 + w, y0 + h)

    # --- отрисовка -------------------------------------------------------
    def render(self, canvas: Canvas, box, hits=None) -> None:
        ctx = self.ctx
        theme = ctx.theme
        state = ctx.state
        layer = hits if hits is not None else ctx.hits
        x0, y0, x1, y1 = [int(v) for v in box]
        radius = theme.metric("radius_large")

        canvas.rect((0, 0, state.width, state.height), (0, 0, 0, 70))
        canvas.soft_shadow((x0, y0, x1, y1), radius, theme.color("shadow"), 28, 10)
        canvas.glass((x0, y0, x1, y1), theme, radius)

        pad = theme.px(18)
        title_size = min(theme.metric("font_large"), theme.px(26))
        sub_size = max(9, theme.metric("font_small") - (2 if theme.scale > 1.15 else 0))
        # Шапка
        head_icon = theme.px(22)
        canvas.icon("settings", x0 + pad, y0 + pad, head_icon, theme.color("accent"), 2.0)
        text_left = x0 + pad + head_icon + theme.px(10)
        canvas.text((text_left, y0 + pad + theme.px(2)), "LDE Настройки",
                    title_size, theme.color("text"), bold=True)
        canvas.text((text_left, y0 + pad + theme.px(2) + title_size + theme.px(6)),
                    "Изменения применяются сразу и сохраняются в ~/.config/lde/settings.json",
                    sub_size, theme.color("text_faint"))
        # Кнопка закрытия — тот же «светофор», что и в панели задач: один
        # кружок слева в шапке карточки. Глиф проступает при наведении.
        close_size = theme.px(14)
        close_cy = y0 + pad + close_size / 2 + theme.px(6)
        close_cx = x1 - pad - close_size / 2
        hovered_close = _hover(ctx, "settings.close", None)
        color = theme.color("light_close")
        if not hovered_close:
            color = theme.mix(color, theme.color("surface"), 0.25)
        canvas.circle(close_cx, close_cy, close_size / 2, color)
        canvas.circle(close_cx, close_cy, close_size / 2 + 0.5,
                      theme.with_alpha("text", 26), 1)
        if hovered_close:
            glyph = close_size * 0.6
            canvas.icon("close", close_cx - glyph / 2, close_cy - glyph / 2, glyph,
                        (10, 12, 16, 165), 1.6)
        close_box = (close_cx - theme.px(13), close_cy - theme.px(13),
                     close_cx + theme.px(13), close_cy + theme.px(13))
        ctx.hit(close_box, "settings.close", None, hits=layer)
        header_h = theme.px(2) + title_size + theme.px(6) + sub_size + theme.px(20)
        side_top = y0 + pad + header_h
        canvas.separator(x0 + pad, side_top - theme.px(10), x1 - pad, theme)

        # Слева — разделы
        side_w = theme.px(168)
        row_h = theme.px(44)
        for index, (key, label, icon) in enumerate(SECTIONS):
            row = (x0 + pad, side_top + index * row_h, x0 + pad + side_w,
                   side_top + index * row_h + theme.px(38))
            active = state.settings_section == key
            if active:
                canvas.rounded(row, theme.px(11), theme.with_alpha("text", 24))
                canvas.rounded((row[0], row[1] + theme.px(8), row[0] + 3,
                                row[3] - theme.px(8)), 2, theme.color("accent"))
            elif _hover(ctx, "settings.tab", key):
                canvas.rounded(row, theme.px(11), theme.with_alpha("text", 12))
            tab_icon = theme.px(18)
            canvas.icon(icon, row[0] + theme.px(12), (row[1] + row[3]) / 2 - tab_icon / 2,
                        tab_icon, theme.color("text") if active else theme.color("text_dim"), 1.9)
            canvas.text((row[0] + theme.px(40), (row[1] + row[3]) / 2), label,
                        theme.metric("font_ui"),
                        theme.color("text") if active else theme.color("text_dim"),
                        bold=active, anchor="lm")
            ctx.hit(row, "settings.tab", key, hits=layer)

        # Справа — содержимое
        content_x0 = x0 + pad + side_w + theme.px(18)
        content_x1 = x1 - pad
        content_top = side_top
        content_bottom = y1 - pad
        renderer = {
            "theme": self._render_theme,
            "panel": self._render_panel,
            "behavior": self._render_behavior,
            "system": self._render_system,
        }.get(state.settings_section, self._render_theme)

        # Содержимое рисуется в отдельный слой высокого размера и сдвигается
        # по вертикали: длинный раздел прокручивается колесом мыши, а не
        # обрезается краем карточки (важно при масштабе 1.5×).
        content_w = max(1, content_x1 - content_x0)
        view_h = max(1, content_bottom - content_top)
        tall = Canvas.create(content_w, view_h * 3)
        inner_hits = _OffsetHits(layer, content_x0 - 0, content_top)
        renderer(tall, inner_hits, 0, 0, content_w, view_h * 3)
        content_size = self._content_height(state.settings_section, content_w)
        max_scroll = max(0, content_size - view_h)
        # Прокрутка живёт в состоянии: её двигают колесо мыши, стрелки и кнопки.
        step = max(1, theme.px(40))
        state.settings_scroll = max(0, min(int(state.settings_scroll),
                                           (max_scroll + step - 1) // step))
        offset = int(state.settings_scroll * theme.px(40))
        source = tall.image.crop((0, offset, content_w, offset + view_h))
        canvas.paste(source, (content_x0, content_top))
        for hit in inner_hits.pending:
            hit.y0 -= offset
            hit.y1 -= offset
        layer.hits.extend(h for h in inner_hits.pending if h.y1 > content_top)
        if max_scroll > 0:
            track = (x1 - theme.px(6), content_top, x1 - theme.px(2), content_bottom)
            from lde.render import widgets as _widgets

            _widgets.scrollbar(canvas, track, theme,
                               offset / max_scroll,
                               view_h / content_size, view_h / content_size)

    def _content_height(self, section, width) -> int:
        """Оценка высоты раздела — нужна, чтобы знать предел прокрутки."""
        theme = self.ctx.theme
        P = theme.px
        unit = theme.metric("font_ui")
        if section == "theme":
            return P(22) + unit + P(58) + P(88) + P(24) + P(52) + P(24) \
                + P(56) + P(34) + P(22) + P(38) + P(80)
        if section == "panel":
            return 4 * (P(24) + P(26)) + 3 * P(60) + 2 * P(50) + P(160)
        if section == "behavior":
            return P(26) + P(84) + P(68) + P(26) + 2 * P(60) + P(24) + 6 * P(26) + P(40)
        return (P(26) + 8 * P(44) + P(52) + P(50) + P(26) + P(68)
                + P(26) + P(220) + P(24))

    # --- Оформление ------------------------------------------------------
    def _render_theme(self, canvas, layer, x0, top, x1, bottom):
        ctx = self.ctx
        theme = ctx.theme
        P = theme.px
        size = theme.metric("font_ui")
        y = top

        widgets.section_label(canvas, (x0, y), theme, "Тема")
        y += P(22)
        mode = ctx.settings.get("theme", "mode")
        for index, (value, label, icon) in enumerate(
                (("dark", "Тёмная", "moon"), ("light", "Светлая", "sun"))):
            mode_h = theme.metric("font_ui") + P(58)
            box = (x0 + index * P(152), y, x0 + index * P(152) + P(142), y + mode_h)
            active = mode == value
            canvas.rounded(box, P(14), theme.color("surface_raised"))
            if active:
                canvas.rounded(box, P(14), theme.color("accent"), width=2)
            preview = (box[0] + P(12), box[1] + P(12), box[2] - P(12), box[3] - P(34))
            if value == "dark":
                canvas.rounded(preview, P(8), (22, 26, 37, 255))
                canvas.rounded((preview[0] + P(6), preview[1] + P(6), preview[0] + P(34), preview[3] - P(6)),
                               5, (86, 118, 236, 255))
            else:
                canvas.rounded(preview, P(8), (244, 246, 251, 255))
                canvas.rounded((preview[0] + P(6), preview[1] + P(6), preview[0] + P(34), preview[3] - P(6)),
                               5, (86, 118, 236, 255))
            canvas.text((box[0] + P(14), box[3] - P(16)), label, size,
                        theme.color("text"), anchor="lm")
            if active:
                canvas.circle(box[2] - P(16), box[1] + P(16), P(9), theme.color("accent"))
                canvas.icon("check", box[2] - P(23), box[1] + P(9), P(14),
                            theme.on_accent(), 2.2)
            ctx.hit(box, "theme.mode", value, hits=layer)
        y += P(88)

        widgets.section_label(canvas, (x0, y), theme, "Акцентный цвет")
        y += P(24)
        for index, (name, _label) in enumerate(_accent_list()):
            box = (x0 + index * P(46), y, x0 + index * P(46) + P(38), y + P(38))
            canvas.circle((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, P(15),
                          (*ACCENTS[name][0], 255))
            canvas.circle((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, P(15),
                          (*ACCENTS[name][1], 120), width=2)
            if ctx.settings.get("theme", "accent") == name:
                canvas.circle((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, P(19),
                              theme.color("text"), 2)
            ctx.hit(box, "theme.accent", name, hits=layer)
        y += P(52)

        widgets.section_label(canvas, (x0, y), theme, "Обои")
        y += P(24)
        thumb_w, thumb_h = P(92), P(56)
        per_row = max(1, int((x1 - x0) // (thumb_w + P(12))))
        for index, name in enumerate(WALLPAPERS):
            col, row = index % per_row, index // per_row
            box = (x0 + col * (thumb_w + P(12)), y + row * (thumb_h + P(34)),
                   x0 + col * (thumb_w + P(12)) + thumb_w, y + row * (thumb_h + P(34)) + thumb_h)
            image = wallpaper.render(name, thumb_w, thumb_h, theme.mode == "light")
            active = ctx.settings.get("theme", "wallpaper") == name
            canvas.paste_rounded(image, box, 10)
            canvas.rounded(box, P(10), theme.color("accent") if active else theme.color("border"),
                           width=2 if active else 1.5)
            canvas.text(((box[0] + box[2]) / 2, box[3] + P(10)), wallpaper.visible_name(name),
                        theme.metric("font_small"),
                        theme.color("text") if active else theme.color("text_dim"), anchor="mm")
            ctx.hit(box, "theme.wallpaper", name, hits=layer)
        rows = (len(WALLPAPERS) + per_row - 1) // per_row
        y += rows * (thumb_h + P(34)) + P(8)

        widgets.section_label(canvas, (x0, y), theme, "Масштаб интерфейса")
        y += P(22)
        scale = float(ctx.settings.get("theme", "scale"))
        canvas.text((x1, y + P(2)), f"{scale:.2f}×", size, theme.color("text"), anchor="ra")
        slider_box = (x0, y + P(18), x1, y + P(38))
        widgets.slider(canvas, slider_box, theme, (scale - 0.75) / 1.0)
        ctx.hit(slider_box, "slider.set", "scale", hits=layer)

    # --- Панель ----------------------------------------------------------
    def _render_panel(self, canvas, layer, x0, top, x1, bottom):
        ctx = self.ctx
        theme = ctx.theme
        P = theme.px
        size = theme.metric("font_ui")
        y = top

        widgets.section_label(canvas, (x0, y), theme, "Расположение")
        y += P(24)
        position = ctx.settings.get("panel", "position")
        for index, (value, label, icon) in enumerate(
                (("top", "Сверху", "chevron-down"), ("bottom", "Снизу", "chevron-down"))):
            box = (x0 + index * P(152), y, x0 + index * P(152) + P(142), y + P(54))
            active = position == value
            canvas.rounded(box, P(12), theme.color("surface_raised"))
            if active:
                canvas.rounded(box, P(12), theme.color("accent"), width=2)
            bar = (box[0] + P(12), box[1] + P(10), box[2] - P(12), box[1] + P(20))
            if value == "top":
                canvas.rounded(bar, P(4), theme.color("accent"))
                canvas.rounded((box[0] + P(12), box[1] + P(26), box[2] - P(12), box[1] + P(44)), P(4),
                               theme.with_alpha("text", 18))
            else:
                canvas.rounded((box[0] + P(12), box[1] + P(10), box[2] - P(12), box[1] + P(28)), P(4),
                               theme.with_alpha("text", 18))
                canvas.rounded((box[0] + P(12), box[1] + P(34), box[2] - P(12), box[1] + P(44)), P(4),
                               theme.color("accent"))
            ctx.hit(box, "panel.position", value, hits=layer)
            canvas.text(((box[0] + box[2]) / 2, box[3] + P(12)), label, size,
                        theme.color("text") if active else theme.color("text_dim"),
                        anchor="mm")
        y += P(92)

        widgets.section_label(canvas, (x0, y), theme, "Элементы панели")
        y += P(26)
        items = (
            ("show_tasks", "Задачи открытых окон", "Список окон на панели"),
            ("show_indicators", "Индикаторы сети и звука", "Сеть, громкость, батарея"),
            ("show_clock", "Часы и дата", "Открывают календарь"),
        )
        for key, label, hint in items:
            row = (x0, y, x1, y + P(52))
            canvas.rounded(row, P(12), theme.color("surface_raised"))
            canvas.text((x0 + P(14), y + P(12)), label, size, theme.color("text"))
            canvas.text((x0 + P(14), y + P(30)), hint, theme.metric("font_small"),
                        theme.color("text_faint"))
            toggle_box = (x1 - P(120), y + P(12), x1 - P(20), y + P(40))
            widgets.toggle(canvas, toggle_box, theme, ctx.settings.get("panel", key))
            ctx.hit(row, "setting.toggle", f"panel.{key}", hits=layer)
            y += P(60)

        widgets.section_label(canvas, (x0, y), theme, "Формат часов")
        y += P(26)
        for key, label in (("clock_24h", "24-часовой формат"), ("show_seconds", "Показывать секунды")):
            row = (x0, y, x1, y + P(42))
            canvas.rounded(row, P(12), theme.color("surface_raised"))
            canvas.text((x0 + P(14), (y + y + P(42)) / 2), label, size,
                        theme.color("text"), anchor="lm")
            toggle_box = (x1 - P(120), y + P(7), x1 - P(20), y + P(35))
            widgets.toggle(canvas, toggle_box, theme, ctx.settings.get("panel", key))
            ctx.hit(row, "setting.toggle", f"panel.{key}", hits=layer)
            y += P(50)

    # --- Поведение -------------------------------------------------------
    def _render_behavior(self, canvas, layer, x0, top, x1, bottom):
        ctx = self.ctx
        theme = ctx.theme
        P = theme.px
        size = theme.metric("font_ui")
        y = top

        widgets.section_label(canvas, (x0, y), theme, "Язык интерфейса")
        y += P(26)
        language = ctx.settings.get("behavior", "language")
        gap = P(8)
        button_w = max(1, (x1 - x0 - gap * (len(LANGUAGES) - 1)) // len(LANGUAGES))
        for index, code in enumerate(LANGUAGES):
            left = x0 + index * (button_w + gap)
            box = (left, y, left + button_w, y + P(42))
            active = language == code
            canvas.rounded(box, P(10),
                           theme.with_alpha("accent", 44 if active else 16))
            if active:
                canvas.rounded(box, P(10), theme.color("accent"), width=1.5)
            canvas.text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2),
                        LANGUAGE_NAMES[code], theme.metric("font_small"),
                        theme.color("text") if active else theme.color("text_dim"),
                        bold=active, anchor="mm")
            ctx.hit(box, "setting.set", ("behavior", "language", code), hits=layer)
        y += P(58)

        widgets.section_label(canvas, (x0, y), theme, "Рабочие столы")
        y += P(26)
        count = int(ctx.settings.get("behavior", "workspace_count"))
        row = (x0, y, x1, y + P(58))
        canvas.rounded(row, P(12), theme.color("surface_raised"))
        canvas.text((x0 + P(14), y + P(10)), "Количество столов", size, theme.color("text"))
        canvas.text((x0 + P(14), y + P(30)), "Показывается индикаторами в центре панели",
                    theme.metric("font_small"), theme.color("text_faint"))
        for index, value in enumerate((2, 3, 4, 5, 6)):
            box = (x1 - P(40) - (4 - index) * P(40), y + P(12), x1 - (4 - index) * P(40), y + P(46))
            active = count == value
            color = theme.color("accent") if active else theme.with_alpha("text", 22)
            canvas.rounded(box, P(9), color)
            canvas.text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), str(value),
                        size, theme.on_accent() if active else theme.color("text_dim"),
                        bold=active, anchor="mm")
            ctx.hit(box, "setting.set", ("behavior", "workspace_count", value), hits=layer)
        y += P(68)

        widgets.section_label(canvas, (x0, y), theme, "Интерфейс")
        y += P(26)
        for key, label, hint in (
            ("show_window_titles", "Названия окон на панели", "Иначе только иконки"),
            ("super_opens_menu", "Super открывает меню", "Клавиша Super — меню приложений"),
        ):
            row = (x0, y, x1, y + P(52))
            canvas.rounded(row, P(12), theme.color("surface_raised"))
            canvas.text((x0 + P(14), y + P(12)), label, size, theme.color("text"))
            canvas.text((x0 + P(14), y + P(30)), hint, theme.metric("font_small"),
                        theme.color("text_faint"))
            toggle_box = (x1 - P(120), y + P(12), x1 - P(20), y + P(40))
            widgets.toggle(canvas, toggle_box, theme, ctx.settings.get("behavior", key))
            ctx.hit(row, "setting.toggle", f"behavior.{key}", hits=layer)
            y += P(60)

        # Сочетания клавиш — только те, что действительно обрабатываются.
        widgets.section_label(canvas, (x0, y), theme, "Клавиатура")
        y += P(24)
        shortcuts = (
            ("Super", "Меню приложений"),
            ("Alt+Tab / Alt+Shift+Tab", "Переключение окон"),
            ("Esc", "Закрыть панель"),
            ("Стрелки + Enter", "Выбор в меню"),
            ("Super+1…9", "Рабочий стол (Sway)"),
            ("Super+Enter", "Терминал (Sway)"),
        )
        for index, (keys, meaning) in enumerate(shortcuts):
            row_y = y + index * P(26)
            canvas.rounded((x0, row_y, x0 + P(172), row_y + P(22)), P(7),
                           theme.with_alpha("text", 16))
            canvas.text((x0 + P(10), row_y + P(11)), keys, theme.metric("font_small") - 1,
                        theme.color("text"), anchor="lm")
            canvas.text((x0 + P(186), row_y + P(11)), meaning, theme.metric("font_small"),
                        theme.color("text_dim"), anchor="lm")

    # --- Система ---------------------------------------------------------
    def _render_system(self, canvas, layer, x0, top, x1, bottom):
        ctx = self.ctx
        theme = ctx.theme
        P = theme.px
        size = theme.metric("font_small") + 1
        y = top
        memory = sysinfo.memory()
        os_release = sysinfo.os_release()
        updater = getattr(ctx.actions, "updater", None)
        update_state = updater.snapshot() if updater is not None else {
            "current_version": "—", "phase": "unsupported",
            "message": "Системное обновление недоступно.", "notes": [],
            "can_install": False, "install_reason": "",
        }
        sway_version = "—"
        if ctx.state.compositor_connected:
            try:
                version = ctx.actions.sway.get_version()
            except Exception:  # noqa: BLE001 - композитор мог отключиться
                version = {}
            sway_version = version.get("human_readable", "подключён") \
                if isinstance(version, dict) and version else "подключён"

        from lde import __version__ as lde_version

        rows = (
            ("Система", os_release.get("PRETTY_NAME", "ZenOS Linux")),
            ("Версия ZenOS", update_state.get("current_version", "—")),
            ("Ядро", sysinfo.kernel()),
            ("Композитор", f"Sway {sway_version}".strip()),
            ("Оболочка", f"LDE {lde_version} (Python)"),
            ("Память", f"{memory.get('used_mb', 0)} / {memory.get('total_mb', 0)} МБ"
                       f" ({memory.get('percent', 0)}%)" if memory else "—"),
            ("Время работы", sysinfo.uptime()),
        )
        zone = ctx.settings.get("behavior", "timezone")
        local = tz_mod.zone_time(zone)
        rows = rows + (
            ("Часовой пояс", f"{zone} · {tz_mod.utc_offset_text(zone)}"
             + (f" · {local.strftime('%H:%M')}" if local else "")),
        )
        for label, value in rows:
            row = (x0, y, x1, y + P(38))
            canvas.rounded(row, P(10), theme.color("surface_raised"))
            canvas.text((x0 + P(14), (row[1] + row[3]) / 2), label, size,
                        theme.color("text_dim"), anchor="lm")
            canvas.ellipsized((x1 - P(14), (row[1] + row[3]) / 2), value, size,
                              theme.color("text"), (x1 - x0) // 2, anchor="rm")
            y += P(44)

        # Полный выбор пояса — отдельной кнопкой: карта мира и все зоны tzdata.
        box = (x0, y, x1, y + P(40))
        hovered = ctx.state.hover == "timezone.open:None"
        canvas.rounded(box, P(11), theme.with_alpha("accent", 26 if not hovered else 40))
        canvas.icon("globe", box[0] + P(12), (box[1] + box[3]) / 2 - P(9), P(18),
                    theme.color("accent"), 1.8)
        canvas.text((box[0] + P(40), (box[1] + box[3]) / 2),
                    "Выбрать часовой пояс на карте мира…", size,
                    theme.color("accent"), anchor="lm")
        ctx.hit(box, "timezone.open", None, hits=layer)
        y += P(52)

        if memory:
            widgets.section_label(canvas, (x0, y + P(4)), theme, "Использование памяти")
            y += P(26)
            bar = (x0, y, x1, y + P(10))
            ratio = memory.get("percent", 0) / 100
            canvas.rounded(bar, P(5), theme.with_alpha("text", 26))
            if ratio > 0:
                canvas.accent_gradient((bar[0], bar[1], bar[0] + (bar[2] - bar[0]) * ratio,
                                        bar[3]), 5, theme)
            y += P(24)

        widgets.section_label(canvas, (x0, y), theme, "Питание")
        y += P(26)
        supported = {a: (s, h) for a, _l, _i, s, h in ctx.actions.power_actions()}
        for index, (action, label, icon) in enumerate((
                ("logout", "Выйти", "logout"),
                ("reboot", "Перезагрузить", "reboot"),
                ("shutdown", "Выключить", "shutdown"))):
            supported_flag, hint = supported.get(action, (False, "недоступно"))
            box = (x0 + index * P(136), y, x0 + index * P(136) + 126, y + P(44))
            canvas.rounded(box, P(11), theme.color("surface_raised"))
            color = theme.color("text") if supported_flag else theme.color("text_faint")
            icon_sz = P(18)
            canvas.icon(icon, box[0] + P(12), (box[1] + box[3]) / 2 - icon_sz / 2,
                        icon_sz, color, 1.8)
            canvas.text((box[0] + P(38), (box[1] + box[3]) / 2), label, size, color, anchor="lm")
            if supported_flag:
                ctx.hit(box, "power", action, hits=layer)
            else:
                ctx.hit(box, "power.unsupported", (action, label), hits=layer)
                canvas.text((box[0] + P(12), box[3] + P(10)), hint or "недоступно",
                            theme.metric("font_small") - 1, theme.color("text_faint"))
        y += P(68)
        widgets.section_label(canvas, (x0, y), theme, "Обновление системы")
        y += P(26)

        phase = update_state.get("phase", "idle")
        expanded = phase in (
            "available", "current", "starting", "downloading", "verifying",
            "updating_packages", "installing_files", "restarting", "done",
        ) and bool(update_state.get("latest_version"))
        card_height = P(220) if expanded else P(170)
        update_box = (x0, y, x1, y + card_height)
        canvas.rounded(update_box, P(12), theme.color("surface_raised"))
        canvas.text((x0 + P(14), y + P(16)),
                    f"Текущая версия ZenOS {update_state.get('current_version', '—')}",
                    size, theme.color("text"), bold=True)
        status_color = (theme.color("accent") if phase == "available" else
                        theme.color("danger") if phase == "failed" else
                        theme.color("text_dim"))
        canvas.ellipsized((x0 + P(14), y + P(40)), update_state.get("message", ""),
                          theme.metric("font_small"), status_color,
                          x1 - x0 - P(28), anchor="lm")
        detail_y = y + P(60)
        if update_state.get("latest_version") and phase in (
                "available", "current", "starting", "downloading", "verifying",
                "updating_packages", "installing_files", "restarting", "done"):
            release_text = (f"Новая версия: {update_state['latest_version']}"
                            if phase == "available" else
                            f"Релиз: {update_state['latest_version']}")
            canvas.text((x0 + P(14), detail_y), release_text,
                        theme.metric("font_small"), theme.color("text"))
            detail_y += P(20)
            if phase in ("available", "current"):
                for line in update_state.get("notes", [])[:3]:
                    canvas.ellipsized((x0 + P(14), detail_y), line,
                                      theme.metric("font_small") - 1,
                                      theme.color("text_dim"), x1 - x0 - P(28), anchor="lm")
                    detail_y += P(18)
        elif phase in ("idle", "no_release", "unsupported"):
            canvas.ellipsized((x0 + P(14), detail_y),
                              "Обновляет Alpine APK и системные файлы LDE/ZenOS.",
                              theme.metric("font_small"), theme.color("text_dim"),
                              x1 - x0 - P(28), anchor="lm")

        if phase in ("starting", "downloading", "verifying", "updating_packages",
                     "installing_files", "restarting"):
            progress = max(0.0, min(1.0, float(update_state.get("progress", 0.0))))
            bar = (x0 + P(14), y + P(116), x1 - P(14), y + P(124))
            canvas.rounded(bar, P(4), theme.with_alpha("text", 30))
            if progress > 0:
                canvas.accent_gradient((bar[0], bar[1],
                                        bar[0] + (bar[2] - bar[0]) * progress, bar[3]),
                                       P(4), theme)

        check_enabled = phase not in ("checking", "starting", "downloading", "verifying",
                                      "updating_packages", "installing_files", "restarting")
        button_y = y + P(134 if expanded else 82)
        check_box = (x0 + P(14), button_y, x1 - P(14), button_y + P(34))
        check_hover = _hover(ctx, "update.check", None)
        canvas.rounded(check_box, P(9), theme.with_alpha(
            "accent", 32 if check_hover and check_enabled else 20))
        check_label = "Проверяю GitHub…" if phase == "checking" else "Проверить обновления"
        canvas.text(((check_box[0] + check_box[2]) / 2,
                     (check_box[1] + check_box[3]) / 2), check_label,
                    theme.metric("font_small"),
                    theme.color("accent") if check_enabled else theme.color("text_faint"),
                    anchor="mm")
        if check_enabled and updater is not None and not updater.live_session:
            ctx.hit(check_box, "update.check", None, hits=layer)

        if phase == "available":
            if update_state.get("can_install"):
                install_box = (x0 + P(14), button_y + P(40),
                               x1 - P(14), button_y + P(74))
                install_hover = _hover(ctx, "update.install", None)
                canvas.rounded(install_box, P(9), theme.with_alpha(
                    "accent", 68 if install_hover else 48))
                canvas.text(((install_box[0] + install_box[2]) / 2,
                             (install_box[1] + install_box[3]) / 2),
                            f"Загрузить и установить {update_state.get('latest_version', '')}",
                            theme.metric("font_small"), theme.color("accent"), anchor="mm")
                ctx.hit(install_box, "update.install", None, hits=layer)
            else:
                reason = update_state.get("install_reason", "")
                if reason:
                    canvas.ellipsized((x0 + P(14), button_y + P(50)), reason,
                                      theme.metric("font_small") - 1,
                                      theme.color("text_faint"), x1 - x0 - P(28), anchor="lm")


def _accent_list():
    return [(name, name) for name in ACCENTS]


def _hover(ctx, action, data) -> bool:
    hover = ctx.state.hover
    return hover is not None and hover == f"{action}:{data}"


class _OffsetHits:
    """Собирает зоны содержимого и добавляет их с экранным смещением."""

    def __init__(self, layer, dx, dy):
        self.layer = layer
        self.dx = dx
        self.dy = dy
        self.pending = []

    @property
    def hits(self):
        return self.pending

    def add(self, box, action, data=None, cursor="pointer"):
        from lde.render.widgets import Hit

        hit = Hit((box[0] + self.dx, box[1] + self.dy,
                   box[2] + self.dx, box[3] + self.dy), action, data, cursor)
        self.pending.append(hit)
        return hit
