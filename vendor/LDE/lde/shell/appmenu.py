"""Меню приложений LDE.

Поиск по названию/описанию/категориям, фильтр по категориям, запуск
``.desktop``, режим «Выполнить команду» (Shift+Tab) и блок питания.
Список прокручивается колесом и стрелками; выбор подтверждается Enter.
"""

from __future__ import annotations

from lde.render import icons, widgets
from lde.render.canvas import Canvas

POWER_ITEMS = (
    ("lock", "Заблокировать", "lock"),
    ("logout", "Выйти", "logout"),
    ("reboot", "Перезагрузить", "reboot"),
    ("shutdown", "Выключить", "shutdown"),
)


class AppMenu:
    KEY = "appmenu"

    def __init__(self, ctx):
        self.ctx = ctx

    # --- геометрия -------------------------------------------------------
    def rect(self, width, height):
        theme = self.ctx.theme
        w = min(theme.metric("menu_width"), int(width - 32))
        margin = theme.metric("panel_height") + 10
        max_h = int(height - margin - 24)
        h = min(max_h, max(280, int(height * 0.62)))
        x0 = max(12, int(width / 2 - w / 2))
        if self.ctx.settings.get("panel", "position") == "top":
            y0 = margin
        else:
            y0 = max(12, height - margin - h)
        return (x0, y0, x0 + w, y0 + h)

    # --- отрисовка -------------------------------------------------------
    def render(self, canvas: Canvas, box, hits=None) -> None:
        ctx = self.ctx
        theme = ctx.theme
        state = ctx.state
        layer = hits if hits is not None else ctx.hits
        x0, y0, x1, y1 = [int(v) for v in box]
        radius = theme.metric("radius_large")
        canvas.soft_shadow((x0, y0, x1, y1), radius, theme.color("shadow"), 22, 8)
        canvas.glass((x0, y0, x1, y1), theme, radius)

        pad = theme.px(16)
        # --- строка поиска ---
        search_h = theme.px(44)
        search_box = (x0 + pad, y0 + pad, x1 - pad, y0 + pad + search_h)
        canvas.rounded(search_box, theme.px(12), theme.color("surface_sunken"))
        icon_size = max(12, theme.px(18))
        canvas.icon("search", search_box[0] + theme.px(13),
                    (search_box[1] + search_box[3]) / 2 - icon_size / 2, icon_size,
                    theme.color("text_dim"), 2.0)
        query = state.menu_query
        if state.menu_mode == "run":
            placeholder = "Команда для запуска…"
            prefix = "run:"
        else:
            placeholder = "Поиск приложений…"
            prefix = ""
        label = prefix + query if query else placeholder
        text_color = theme.color("text") if query else theme.color("text_faint")
        text_x = search_box[0] + theme.px(40)
        canvas.text((text_x, (search_box[1] + search_box[3]) / 2),
                    label, theme.metric("font_ui"), text_color, anchor="lm")
        if state.menu_mode == "run" and query:
            width = canvas.text_width(prefix + query, theme.metric("font_ui"))
            canvas.text((text_x + 2 + width, (search_box[1] + search_box[3]) / 2),
                        "↵", theme.metric("font_ui"), theme.color("accent"), anchor="lm")
        # Курсор-каретка
        if (state.now.microsecond // 500000) == 0:
            caret_x = text_x + canvas.text_width(label, theme.metric("font_ui")) + 2
            canvas.line([(caret_x, search_box[1] + theme.px(13)),
                         (caret_x, search_box[3] - theme.px(13))], theme.color("accent"), 2)
        ctx.hit(search_box, "noop", None, cursor="text", hits=layer)

        footer_top = y1 - pad - theme.px(34)
        body_top = search_box[3] + theme.px(12)
        # Список заканчивается над нижней строкой, иначе последняя строка
        # наезжает на категории (заметно при масштабе > 1).
        body_bottom = footer_top - theme.px(10)

        if state.menu_mode == "run":
            self._render_run_mode(canvas, layer, x0 + pad, x1 - pad, body_top, body_bottom)
        else:
            self._render_apps(canvas, layer, x0 + pad, x1 - pad, body_top, body_bottom)

        # --- нижняя панель: категории + питание ---
        self._render_footer(canvas, layer, x0 + pad, x1 - pad,
                            footer_top, y1 - pad - theme.px(2))

    # --- список приложений ----------------------------------------------
    def _filtered_apps(self):
        ctx = self.ctx
        state = ctx.state
        apps = ctx.apps.search(state.menu_query)
        if state.menu_query:
            return apps
        if state.menu_category and state.menu_category != "Все":
            group = ctx.apps.in_category(state.menu_category)
            if group:
                return group
        return apps

    def _render_apps(self, canvas, layer, x0, x1, top, bottom):
        ctx = self.ctx
        theme = ctx.theme
        state = ctx.state
        row_h = theme.px(52)
        visible_rows = max(1, int((bottom - top) // max(1, row_h)))
        apps = self._filtered_apps()

        # «Магазин приложений» — всегда первая строка без поиска: это точка
        # входа в установку программ, и она не должна теряться среди .desktop.
        show_store = not state.menu_query and state.menu_category in ("", "Все")
        offset = 1 if show_store else 0
        rows = ([{"kind": "action", "action": "store.open"}] if show_store else []) \
            + ([{"kind": "action", "action": "timezone.open"}] if show_store else []) \
            + [{"kind": "app", "app": app} for app in apps]
        state.menu_rows = rows
        count = len(rows)
        offset = 2 if show_store else 0
        if show_store:
            self._render_store_row(canvas, layer, x0, x1, top, row_h)
            current = ctx.settings.get("behavior", "timezone")
            self._render_timezone_row(canvas, layer, x0, x1,
                                      top + row_h, row_h, current)
        if count == offset:
            canvas.icon("search", (x0 + x1) / 2 - theme.px(18), top + theme.px(40),
                        theme.px(36), theme.color("text_faint"), 1.6)
            message = "Ничего не найдено"
            canvas.text(((x0 + x1) / 2, top + theme.px(96)), message, theme.metric("font_ui"),
                        theme.color("text_dim"), anchor="mm")
            hint = "Enter — выполнить как команду"
            canvas.text(((x0 + x1) / 2, top + theme.px(120)), hint, theme.metric("font_small"),
                        theme.color("text_faint"), anchor="mm")
            ctx.hit((x0, top, x1, bottom), "menu.run", None, hits=layer)
            return

        if state.menu_index >= count:
            state.menu_index = count - 1
        state.menu_ensure_visible(visible_rows)
        max_scroll = max(0, count - visible_rows)
        if state.menu_scroll > max_scroll:
            state.menu_scroll = max_scroll

        first = state.menu_scroll
        for row in range(first, min(count, first + visible_rows)):
            if show_store and row == 0:
                continue          # строка магазина уже нарисована отдельно
            if show_store and row == 1:
                continue          # строка часового пояса тоже
            app = apps[row - offset]
            y = top + (row - first) * row_h
            box = (x0, y, x1, y + row_h - theme.px(6))
            selected = row == state.menu_index
            hovered = _hover(ctx, "menu.row", row)
            if selected or hovered:
                if selected:
                    canvas.rounded(box, theme.px(12), theme.with_alpha("text", 22))
                else:
                    canvas.rounded(box, theme.px(12), theme.with_alpha("text", 12))
            if selected:
                canvas.rounded((box[0], box[1] + theme.px(8), box[0] + 3, box[3] - theme.px(8)),
                               2, theme.color("accent"))
            icon_box = theme.px(34)
            self._render_app_icon(canvas, app, box[0] + theme.px(14), (box[1] + box[3]) / 2)
            text_x = box[0] + theme.px(14) + icon_box + theme.px(12)
            name_y = box[1] + theme.px(10)
            canvas.ellipsized((text_x, name_y), app.name, theme.metric("font_ui"),
                              theme.color("text") if (selected or hovered) else theme.color("text"),
                              x1 - text_x - 90, bold=selected)
            if app.comment:
                canvas.ellipsized((text_x, name_y + theme.metric("font_ui") + theme.px(6)),
                                  app.comment,
                                  max(9, theme.metric("font_small") - 1),
                                  theme.color("text_faint"),
                                  x1 - text_x - 24)
            ctx.hit(box, "menu.row", row, hits=layer)

        if count > visible_rows:
            track = (x1 - 4, top, x1, bottom)
            widgets.scrollbar(canvas, track, theme,
                              state.menu_scroll / max(1, count - visible_rows),
                              visible_rows / count, visible_rows / count)

    def _render_store_row(self, canvas, layer, x0, x1, top, row_h):
        """Первая строка меню: вход в магазин приложений."""
        ctx = self.ctx
        theme = ctx.theme
        selected = ctx.state.menu_index == 0
        hovered = _hover(ctx, "menu.row", 0)
        box = (x0, top, x1, top + row_h - theme.px(6))
        if selected or hovered:
            canvas.rounded(box, theme.px(12),
                           theme.with_alpha("accent", 46 if selected else 26))
        if selected:
            canvas.rounded((box[0], box[1] + theme.px(8), box[0] + 3,
                            box[3] - theme.px(8)), 2, theme.color("accent"))
        icon_box = theme.px(34)
        cy = (box[1] + box[3]) / 2
        canvas.rounded((box[0] + theme.px(14), cy - icon_box / 2,
                        box[0] + theme.px(14) + icon_box, cy + icon_box / 2),
                       theme.px(10), theme.with_alpha("accent", 40))
        canvas.icon("store", box[0] + theme.px(14) + theme.px(7),
                    cy - icon_box / 2 + theme.px(7), icon_box - theme.px(14),
                    theme.color("accent"), 1.8)
        text_x = box[0] + theme.px(14) + icon_box + theme.px(12)
        canvas.text((text_x, box[1] + theme.px(10)), "Магазин приложений",
                    theme.metric("font_ui"), theme.color("text"), bold=selected)
        canvas.text((text_x, box[1] + theme.px(10) + theme.metric("font_ui") + theme.px(6)),
                    "Установка программ: монтаж, звук, графика…",
                    max(9, theme.metric("font_small") - 1), theme.color("text_faint"))
        ctx.hit((x0, top, x1, top + row_h - theme.px(6)), "menu.row", 0, hits=layer)

    def _render_timezone_row(self, canvas, layer, x0, x1, top, row_h, zone):
        """Вторая строка меню: пояс одним взглядом, клик открывает выбор."""
        from lde.system import timezones as tz

        ctx = self.ctx
        theme = ctx.theme
        selected = ctx.state.menu_index == 1
        hovered = _hover(ctx, "menu.row", 1)
        box = (x0, top, x1, top + row_h - theme.px(6))
        if selected or hovered:
            canvas.rounded(box, theme.px(12),
                           theme.with_alpha("accent", 46 if selected else 26))
        if selected:
            canvas.rounded((box[0], box[1] + theme.px(8), box[0] + 3,
                            box[3] - theme.px(8)), 2, theme.color("accent"))
        icon_box = theme.px(34)
        cy = (box[1] + box[3]) / 2
        canvas.rounded((box[0] + theme.px(14), cy - icon_box / 2,
                        box[0] + theme.px(14) + icon_box, cy + icon_box / 2),
                       theme.px(10), theme.with_alpha("accent", 40))
        canvas.icon("globe", box[0] + theme.px(14) + theme.px(7),
                    cy - icon_box / 2 + theme.px(7), icon_box - theme.px(14),
                    theme.color("accent"), 1.8)
        text_x = box[0] + theme.px(14) + icon_box + theme.px(12)
        canvas.text((text_x, box[1] + theme.px(10)), "Часовой пояс",
                    theme.metric("font_ui"), theme.color("text"), bold=selected)
        local = tz.zone_time(zone)
        meta = f"{zone} · {tz.utc_offset_text(zone)}"
        if local is not None:
            meta = f"{local.strftime('%H:%M')} · {meta}"
        canvas.ellipsized((text_x, box[1] + theme.px(10)
                           + theme.metric("font_ui") + theme.px(6)), meta,
                          max(9, theme.metric("font_small") - 1),
                          theme.color("text_faint"), x1 - text_x - theme.px(14))
        ctx.hit((x0, top, x1, top + row_h - theme.px(6)), "menu.row", 1,
                hits=layer)

    def _render_app_icon(self, canvas, app, x, cy):
        theme = self.ctx.theme
        size = theme.px(34)
        box = (x, cy - size / 2, x + size, cy + size / 2)
        canvas.rounded(box, theme.px(10),
                       theme.with_alpha("text", 18 if theme.mode == "dark" else 22))
        inset = theme.px(7)
        canvas.icon(icons.resolve(app.icon), x + inset, cy - size / 2 + inset, size - inset * 2,
                    theme.color("accent"), 1.8)

    # --- режим команды ---------------------------------------------------
    def _render_run_mode(self, canvas, layer, x0, x1, top, bottom):
        ctx = self.ctx
        theme = ctx.theme
        state = ctx.state
        state.menu_rows = [{"kind": "action", "action": "menu.run"}]
        canvas.icon("terminal", x0 + theme.px(6), top + theme.px(8), theme.px(26),
                    theme.color("accent"), 1.9)
        canvas.text((x0 + theme.px(44), top + theme.px(10)), "Выполнить команду оболочки",
                    theme.metric("font_ui"), theme.color("text"), bold=True)
        canvas.text((x0 + theme.px(44), top + theme.px(10) + theme.metric("font_ui") + theme.px(8)),
                    "Полный путь не нужен: ищется в PATH. Enter — запуск, Esc — отмена.",
                    theme.metric("font_small"), theme.color("text_faint"))
        cmd = state.menu_query.strip()
        preview = cmd or "например: foot, mpv, c-os-app-center"
        color = theme.color("text") if cmd else theme.color("text_faint")
        box = (x0, top + theme.px(70), x1, top + theme.px(112))
        canvas.rounded(box, theme.px(10), theme.color("surface_sunken"))
        canvas.text((box[0] + theme.px(14), (box[1] + box[3]) / 2), preview,
                    theme.metric("font_ui") + 1, color, anchor="lm")
        if cmd:
            run_box = (x0, top + theme.px(124), x0 + theme.px(160), top + theme.px(164))
            widgets.pill(canvas, run_box, theme, "Запустить", icon="check",
                         accent=True, hovered=True)
            ctx.hit(run_box, "menu.run", None, hits=layer)
        hint = "Shift+Tab — вернуться к приложениям"
        canvas.text((x0, top + theme.px(184)), hint, theme.metric("font_small"),
                    theme.color("text_faint"))

    # --- нижняя строка ---------------------------------------------------
    def _render_footer(self, canvas, layer, x0, x1, y0, y1):
        ctx = self.ctx
        theme = ctx.theme
        state = ctx.state
        canvas.separator(x0, y0 - theme.px(6), x1, theme)

        # Категории
        categories = ["Все"] + ctx.apps.categories()
        cursor = x0
        size = theme.metric("font_small")
        for category in categories:
            width = canvas.text_width(category, size, True) + theme.px(18)
            if cursor + width > x1 - theme.px(210):
                break
            box = (cursor, y0, cursor + width, y1)
            active = (category == state.menu_category) and not state.menu_query
            if active:
                canvas.rounded(box, theme.px(12), theme.with_alpha("text", 26))
            elif _hover(ctx, "menu.category", category):
                canvas.rounded(box, theme.px(12), theme.with_alpha("text", 12))
            canvas.text(((box[0] + box[2]) / 2, (y0 + y1) / 2), category, size,
                        theme.color("text") if active else theme.color("text_dim"),
                        bold=active, anchor="mm")
            ctx.hit(box, "menu.category", category, hits=layer)
            cursor += width + theme.px(4)

        # Питание — только реально поддерживаемые действия.
        actions = {action: supported for action, _l, _i, supported, _h
                   in ctx.actions.power_actions()}
        size = theme.px(18)
        right = x1
        for icon, label, action in reversed(POWER_ITEMS):
            box_w = theme.px(34)
            box = (right - box_w, y0, right, y1)
            supported = actions.get(action, False)
            hovered = _hover(ctx, "power", action) and supported
            if hovered:
                if action in ("shutdown", "reboot"):
                    canvas.rounded(box, theme.px(10), theme.with_alpha("danger", 60))
                else:
                    canvas.rounded(box, theme.px(10), theme.with_alpha("text", 18))
            color = theme.color("text") if supported else theme.with_alpha("text", 60)
            canvas.icon(icon, right - box_w / 2 - size / 2, (y0 + y1) / 2 - size / 2,
                        size, color, 1.8)
            if supported:
                ctx.hit(box, "power", action, hits=layer)
            else:
                ctx.hit(box, "power.unsupported", (action, label), hits=layer)
            right -= box_w + theme.px(2)

        # Кнопка настроек
        settings_w = theme.px(20) + canvas.text_width("Настройки", theme.metric("font_small"))
        box = (right - settings_w - theme.px(8), y0, right, y1)
        if _hover(ctx, "settings.open", None):
            canvas.rounded(box, theme.px(10), theme.with_alpha("text", 12))
        icon_sz = theme.px(16)
        canvas.icon("settings", box[0] + theme.px(6), (y0 + y1) / 2 - icon_sz / 2, icon_sz,
                    theme.color("text_dim"), 1.8)
        canvas.text((box[0] + theme.px(6) + icon_sz + theme.px(6), (y0 + y1) / 2), "Настройки",
                    theme.metric("font_small"), theme.color("text_dim"), anchor="lm")
        ctx.hit(box, "settings.open", None, hits=layer)


def _hover(ctx, action, data) -> bool:
    hover = ctx.state.hover
    return hover is not None and hover == f"{action}:{data}"
