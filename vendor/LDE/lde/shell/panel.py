"""Панель LDE — верхняя (или нижняя) полоса оболочки.

Слева: логотип-меню и задачи открытых окон. В центре: индикаторы рабочих
столов. Справа: сеть, звук, батарея, быстрые настройки и часы с календарём.
"""

from __future__ import annotations

from lde.i18n import translate
from lde.render import widgets
from lde.render.canvas import Canvas
from lde.render import fonts


class Panel:
    KEY = "panel"

    def __init__(self, ctx):
        self.ctx = ctx

    def rect(self, width, height):
        """Геометрия панели в координатах экрана."""
        theme = self.ctx.theme
        h = theme.metric("panel_height")
        position = self.ctx.settings.get("panel", "position")
        top = 0 if position == "top" else height - h
        return (0, top, width, top + h)

    def render(self, canvas: Canvas, box, hits=None) -> None:
        ctx = self.ctx
        theme = ctx.theme
        state = ctx.state
        x0, y0, x1, y1 = [int(v) for v in box]
        w = x1 - x0
        h = y1 - y0
        cy = (y0 + y1) / 2

        # Подложка: сплошная поверхность + тонкая линия по краю + тень.
        if ctx.settings.get("panel", "position") == "top":
            canvas.soft_shadow((x0, y1 - 6, x1, y1), 0,
                               theme.color("shadow"), 10, 2)
        else:
            canvas.soft_shadow((x0, y0, x1, y0 + 6), 0,
                               theme.color("shadow"), 10, -2)
        canvas.rounded((x0, y0, x1, y1), 0, theme.color("surface"))
        edge_y = y1 - 1 if ctx.settings.get("panel", "position") == "top" else y0
        canvas.line([(x0, edge_y), (x1, edge_y)], theme.color("border_strong"), 1)

        pad = theme.metric("panel_pad")
        btn = h - theme.px(12)
        row_y0, row_y1 = cy - btn / 2, cy + btn / 2
        layer = hits if hits is not None else ctx.hits

        cursor = x0 + pad
        # --- логотип / меню ---------------------------------------------
        logo_box = (cursor, row_y0, cursor + btn + theme.px(26), row_y1)
        widgets.button_bg(canvas, logo_box, theme,
                          hovered=_is_hovered(ctx, "menu.toggle", None),
                          active=state.overlay == "appmenu",
                          radius=btn / 2)
        icon_size = theme.px(18)
        canvas.icon("logo", cursor + theme.px(7), cy - icon_size / 2, icon_size,
                    theme.color("accent"), 2.1)
        canvas.text((cursor + theme.px(29), cy), "LDE", theme.metric("font_ui"),
                    theme.color("text"), bold=True, anchor="lm")
        ctx.hit(logo_box, "menu.toggle", None, hits=layer)
        cursor += btn + theme.px(26) + theme.px(8)

        # --- индикаторы рабочих столов -----------------------------------
        cursor = self._render_workspaces(canvas, layer, cursor, row_y0, row_y1, cy)

        # --- задачи (окна) ----------------------------------------------
        if ctx.settings.get("panel", "show_tasks"):
            right_limit = x1 - self._indicators_width() - pad
            cursor = self._render_tasks(canvas, layer, cursor, row_y0, row_y1,
                                        cy, right_limit)

        # --- правая группа ----------------------------------------------
        self._render_indicators(canvas, layer, x1 - pad, row_y0, row_y1, cy)

    # --- задачи ---------------------------------------------------------
    def _render_tasks(self, canvas, layer, x, y0, y1, cy, right_limit):
        ctx = self.ctx
        theme = ctx.theme
        state = ctx.state
        if x >= right_limit:
            return x
        if not state.windows:
            label = "Нет открытых окон" if state.compositor_connected else \
                "Sway не подключён"
            canvas.text((x + 6, cy), label, theme.metric("font_small"),
                        theme.color("text_faint"), anchor="lm")
            return x + 6 + canvas.text_width(label, theme.metric("font_small")) + 8
        max_item = theme.px(210)
        remaining = right_limit - x
        visible = max(1, int(remaining // theme.px(150)))
        windows = state.windows[:visible]
        for window in windows:
            show_title = ctx.settings.get("behavior", "show_window_titles")
            text = window.get("title", "") if show_title else ""
            lights_h = theme.px(11)
            lights_w = _traffic_width(lights_h)
            width = min(max_item, theme.px(8) + lights_w + theme.px(10)
                        + (canvas.text_width(text, theme.metric("font_small"))
                           + theme.px(12) if text else 0))
            if x + width > right_limit:
                break
            box = (x, y0, x + width, y1)
            focused = window.get("focused")
            if _is_hovered(ctx, "win.focus", window["id"]):
                widgets.button_bg(canvas, box, theme, hovered=True, radius=theme.px(8))
            elif focused:
                canvas.rounded(box, theme.px(8), theme.color("surface_raised"))

            # «Светофор» (закрыть/свернуть/развернуть) в духе macOS: он виден
            # всегда, у неактивных окон приглушён, у наведённой кнопки
            # проступает глиф. Зоны нажатия кладутся ПОВЕРХ зоны фокуса,
            # иначе клик по кружку фокусировал бы окно вместо действия.
            lights_box = (x + theme.px(8), cy - lights_h / 2,
                          x + theme.px(8) + lights_w, cy + lights_h / 2)
            hover_key = ctx.state.hover or ""
            hovered_index = None
            actions = ("win.close", "win.minimize", "win.maximize")   # как в macOS
            for index, action in enumerate(actions):
                if hover_key == f"{action}:{window['id']}":
                    hovered_index = index
            widgets.traffic_lights(canvas, lights_box, theme, hovered_index,
                                   dimmed=not focused)
            half = lights_h / 2
            spacing = half * 3.1
            text_left = lights_box[2] + theme.px(8)
            if text:
                canvas.ellipsized((text_left, cy), text,
                                  theme.metric("font_small"),
                                  theme.color("text") if focused else theme.color("text_dim"),
                                  x + width - text_left - theme.px(8), anchor="lm")
            centers = [lights_box[0] + half + index * spacing
                       for index in range(len(actions))]
            # Фокус — только по подписи: кружки забирают клики себе, а их
            # зоны не должны пересекаться с зоной фокуса.
            focus_left = centers[-1] + spacing / 2 + theme.px(2)
            ctx.hit((focus_left, y0, x + width, y1),
                    "win.focus", window["id"], hits=layer)
            for cx, action in zip(centers, actions):
                ctx.hit((cx - spacing / 2, lights_box[1] - theme.px(4),
                         cx + spacing / 2, lights_box[3] + theme.px(4)),
                        action, window["id"], hits=layer)
            x += width + theme.px(6)
        if len(state.windows) > len(windows):
            extra = len(state.windows) - len(windows)
            label = f"+{extra}"
            canvas.text((x + 2, cy), label, theme.metric("font_small"),
                        theme.color("text_faint"), anchor="lm")
            x += canvas.text_width(label, theme.metric("font_small")) + 8
        return x + 6

    # --- рабочие столы ---------------------------------------------------
    def _render_workspaces(self, canvas, layer, x, y0, y1, cy):
        """Индикаторы рабочих столов сразу после логотипа; возвращает x."""
        ctx = self.ctx
        theme = ctx.theme
        state = ctx.state
        count = ctx.settings.get("behavior", "workspace_count")
        occupied = {w.get("num") for w in state.workspaces}
        size = theme.metric("font_small")
        for index in range(count):
            number = index + 1
            label = str(number)
            box_w = max(theme.px(22), canvas.text_width(label, size, True) + theme.px(16))
            box = (x, cy - theme.px(13), x + box_w, cy + theme.px(13))
            active = number == state.current_workspace
            hovered = _is_hovered(ctx, "ws.focus", number)
            if active:
                canvas.rounded(box, theme.px(8), theme.color("accent"))
                canvas.text(((box[0] + box[2]) / 2, cy), label, size,
                            theme.on_accent(), bold=True, anchor="mm")
            elif hovered:
                canvas.rounded(box, theme.px(8), theme.color("surface_hover"))
                canvas.text(((box[0] + box[2]) / 2, cy), label, size,
                            theme.color("text"), anchor="mm")
            else:
                color = theme.color("text") if number in occupied else theme.color("text_faint")
                canvas.text(((box[0] + box[2]) / 2, cy), label, size,
                            color, anchor="mm")
            ctx.hit(box, "ws.focus", number, cursor="pointer", hits=layer)
            x += box_w + theme.px(4)
        canvas.line([(x + theme.px(3), cy - theme.px(9)), (x + theme.px(3), cy + theme.px(9))],
                    theme.color("border_strong"), 1)
        return x + theme.px(12)

    # --- правые индикаторы ----------------------------------------------
    def _indicators_width(self) -> int:
        theme = self.ctx.theme
        panel = self.ctx.settings.get("panel", "position")
        del panel
        width = 0
        if self.ctx.settings.get("panel", "show_indicators"):
            width += 4 * (theme.metric("panel_height") - theme.px(12)) + theme.px(16)
        if self.ctx.settings.get("panel", "show_clock"):
            width += theme.px(120)
        return width + theme.metric("panel_pad")

    def _render_indicators(self, canvas, layer, right, y0, y1, cy):
        ctx = self.ctx
        theme = ctx.theme
        state = ctx.state
        btn = y1 - y0
        size = theme.metric("font_ui") + 2

        def icon_slot(name, icon, action, data, badge_text=None, color=None, dim=False):
            nonlocal right
            box = (right - btn, y0, right, y1)
            hovered = _is_hovered(ctx, action, data)
            overlay = _overlay_for(action)
            if hovered or (overlay is not None and state.overlay == overlay):
                widgets.button_bg(canvas, box, theme, hovered=True, radius=btn / 2)
            fg = color or (theme.color("text_dim") if dim else theme.color("text"))
            canvas.icon(icon, right - btn / 2 - size / 2, cy - size / 2, size, fg, 1.9)
            if badge_text:
                canvas.text((right - btn / 2 + theme.px(9), cy + 1), badge_text,
                            max(8, theme.metric("font_small") - 4), theme.color("text_dim"),
                            anchor="mm")
            ctx.hit(box, action, data, hits=layer)
            right -= btn + theme.px(2)

        if ctx.settings.get("panel", "show_indicators"):
            indicators = state.indicators or {}
            network = indicators.get("network")
            if network is not None:
                connected = bool(network.value)
                icon_slot("net", "wifi" if connected else "wifi-off", "network.toggle", None,
                          dim=not connected)
            volume = indicators.get("volume")
            if volume is not None:
                level = volume.value or 0
                muted = "выключен" in (volume.detail or "")
                icon = "volume-mute" if (muted or level == 0) else "volume"
                icon_slot("vol", icon, "volume.toggle", None,
                          dim=not volume.available and not volume.backend)
            battery = indicators.get("battery")
            if battery is not None:
                if battery.available:
                    level = battery.value or 0
                    icon = "battery-charging" if "charg" in battery.detail else (
                        "battery-low" if level <= 20 else "battery")
                    icon_slot("bat", icon, "noop", None,
                              badge_text=str(level) if level <= 30 else None)
                else:
                    # Батареи нет (обычный ПК) — индикатор не показываем.
                    pass
            icon_slot("store", "store", "store.toggle", None)
            icon_slot("quick", "grid", "quick.toggle", None)

        if ctx.settings.get("panel", "show_clock"):
            text = self._clock_text()
            width = max(theme.px(74), canvas.text_width(text, theme.metric("font_ui"), True) + theme.px(26))
            box = (right - width, y0, right, y1)
            if _is_hovered(ctx, "calendar.toggle", None) or state.overlay == "calendar":
                widgets.button_bg(canvas, box, theme, hovered=True, radius=btn / 2)
            canvas.text(((box[0] + box[2]) / 2, cy - theme.px(6)), text,
                        theme.metric("font_ui"), theme.color("text"),
                        bold=True, anchor="mm")
            canvas.text(((box[0] + box[2]) / 2, cy + theme.px(9)), self._date_text(),
                        theme.metric("font_small") - 1, theme.color("text_dim"), anchor="mm")
            ctx.hit(box, "calendar.toggle", None, hits=layer)
            right -= width + theme.px(2)

    def _clock_text(self) -> str:
        now = self.ctx.state.now
        if self.ctx.settings.get("panel", "clock_24h"):
            pattern = "%H:%M:%S" if self.ctx.settings.get("panel", "show_seconds") else "%H:%M"
        else:
            pattern = "%I:%M:%S %p" if self.ctx.settings.get("panel", "show_seconds") else "%I:%M %p"
        return now.strftime(pattern)

    def _date_text(self) -> str:
        months = ("янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг",
                  "сен", "окт", "ноя", "дек")
        now = self.ctx.state.now
        return f"{now.day} {translate(months[now.month - 1])}"


def _overlay_for(action):
    return {"menu.toggle": "appmenu", "quick.toggle": "quick",
            "calendar.toggle": "calendar", "store.toggle": "store"}.get(action)


def _traffic_width(height: float) -> float:
    """Ширина группы из трёх кружков при заданной высоте кружка."""
    return height * (1 + 3.1)


def _is_hovered(ctx, action, data) -> bool:
    hover = ctx.state.hover
    return hover is not None and hover == f"{action}:{data}"
