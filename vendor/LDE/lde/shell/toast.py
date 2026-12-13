"""Короткое сообщение о результате действия (toast).

Показывается поверх рабочего стола, не перехватывает ввод и исчезает сам.
"""

from __future__ import annotations

from lde.render import icons
from lde.render.canvas import Canvas


class Toast:
    KEY = "toast"

    def __init__(self, ctx):
        self.ctx = ctx

    def rect(self, width, height):
        state = self.ctx.state
        theme = self.ctx.theme
        text = state.toast_text
        if not text:
            return (0, 0, 0, 0)
        size = theme.metric("font_ui")
        w = min(int(width - 80), 34 + 24 + _text_width(text, size) + 28)
        h = 46
        panel = theme.metric("panel_height")
        if self.ctx.settings.get("panel", "position") == "top":
            y0 = height - h - 22
        else:
            y0 = panel + 18
        x0 = int(width / 2 - w / 2)
        return (x0, y0, x0 + w, y0 + h)

    def render(self, canvas: Canvas, box, hits=None) -> None:
        ctx = self.ctx
        theme = ctx.theme
        x0, y0, x1, y1 = [int(v) for v in box]
        if x1 <= x0:
            return
        error = ctx.last_result and ctx.last_result[0] == "error"
        canvas.soft_shadow((x0, y0, x1, y1), (y1 - y0) / 2, theme.color("shadow"), 16, 5)
        canvas.panel_surface((x0, y0, x1, y1), (y1 - y0) / 2, theme)
        icon = "warning" if error else "check"
        color = theme.color("warn") if error else theme.color("ok")
        canvas.icon(icon, x0 + 16, (y0 + y1) / 2 - 9, 18, color, 2.0)
        canvas.ellipsized((x0 + 42, (y0 + y1) / 2), ctx.state.toast_text,
                          theme.metric("font_ui"), theme.color("text"),
                          x1 - x0 - 58, anchor="lm")


def _text_width(text, size):
    from lde.render import fonts

    return fonts.text_width(text, size)
