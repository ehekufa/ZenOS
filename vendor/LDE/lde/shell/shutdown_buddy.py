"""Небольшой сценарный роботик для прощания перед выключением компьютера.

Это не чат-бот и не ИИ: реплики заранее заданы в коде, а время считается
только с начала текущего сеанса LDE и нигде не сохраняется.
"""

from __future__ import annotations

from lde.i18n import format_session_duration as localized_duration
from lde.render import widgets
from lde.render.canvas import Canvas


def _counted(value: int, forms: tuple[str, str, str]) -> str:
    number = abs(int(value))
    last_two = number % 100
    last = number % 10
    if 11 <= last_two <= 14:
        form = forms[2]
    elif last == 1:
        form = forms[0]
    elif 2 <= last <= 4:
        form = forms[1]
    else:
        form = forms[2]
    return f"{number} {form}"


def format_session_duration(seconds: int) -> str:
    """Возвращает короткую длительность сеанса с русскими формами слов."""
    remaining = max(0, int(seconds))
    hours, remaining = divmod(remaining, 3600)
    minutes, remaining = divmod(remaining, 60)
    parts = []
    if hours:
        parts.append(_counted(hours, ("час", "часа", "часов")))
        if minutes:
            parts.append(_counted(minutes, ("минута", "минуты", "минут")))
    elif minutes:
        parts.append(_counted(minutes, ("минута", "минуты", "минут")))
        if remaining:
            parts.append(_counted(remaining, ("секунда", "секунды", "секунд")))
    else:
        parts.append(_counted(remaining, ("секунда", "секунды", "секунд")))
    return " ".join(parts)


def farewell_line(seconds: int) -> str:
    """Одна из заранее написанных реплик; никакой генерации или сети."""
    seconds = max(0, int(seconds))
    if seconds < 10 * 60:
        return "Но блин, опять мы поговорили с тобой очень мало…"
    if seconds < 60 * 60:
        return "Ой, я только разговорился, а уже пора прощаться…"
    return "Мы так долго были вместе, а мне всё равно грустно отпускать тебя…"


def _wrap_text(canvas: Canvas, text: str, size: int, max_width: int) -> list[str]:
    """Разбивает реплику на строки по фактической ширине шрифта."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and canvas.text_width(candidate, size) > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines or [""]


class ShutdownBuddyPanel:
    """Полноэкранное затемнение с карточкой сценарного помощника."""

    KEY = "goodbye"
    CARD_WIDTH = 560
    CARD_HEIGHT = 360

    def __init__(self, ctx):
        self.ctx = ctx

    def rect(self, width: int, height: int) -> tuple[int, int, int, int]:
        theme = self.ctx.theme
        width = max(1, int(width))
        height = max(1, int(height))
        card_w = min(theme.px(self.CARD_WIDTH), max(1, width - theme.px(32)))
        card_h = min(theme.px(self.CARD_HEIGHT), max(1, height - theme.px(32)))
        x0 = (width - card_w) // 2
        y0 = (height - card_h) // 2
        return x0, y0, x0 + card_w, y0 + card_h

    def render(self, canvas: Canvas, box, hits=None) -> None:
        ctx = self.ctx
        state = ctx.state
        theme = ctx.theme
        layer = hits if hits is not None else ctx.hits
        x0, y0, x1, y1 = [int(v) for v in box]

        base_w = max(1, theme.px(self.CARD_WIDTH))
        base_h = max(1, theme.px(self.CARD_HEIGHT))
        fit = min(1.0, (x1 - x0) / base_w, (y1 - y0) / base_h)
        P = lambda value: max(1, int(round(theme.px(value) * fit)))  # noqa: E731
        font = lambda name: max(9, int(round(theme.metric(name) * fit)))  # noqa: E731

        canvas.rect((0, 0, state.width, state.height), (5, 8, 15, 150))
        radius = P(24)
        canvas.soft_shadow((x0, y0, x1, y1), radius, theme.color("shadow"), P(24), P(10))
        canvas.glass((x0, y0, x1, y1), theme, radius)

        pad = P(24)
        title_size = font("font_title") + P(3)
        canvas.text((x0 + pad, y0 + pad + P(2)), "Роботик не хочет прощаться",
                    title_size, theme.color("text"), bold=True)

        # Маленький нарисованный роботик с грустной мимикой.
        robot_cx = x0 + pad + P(48)
        robot_cy = y0 + P(151)
        self._draw_robot(canvas, robot_cx, robot_cy, P(1), theme)

        # Реплика в облачке рядом с роботом.
        bubble_x0 = x0 + pad + P(108)
        bubble_y0 = y0 + P(70)
        bubble_x1 = x1 - pad
        bubble_y1 = y0 + P(222)
        bubble = (bubble_x0, bubble_y0, bubble_x1, bubble_y1)
        canvas.glass(bubble, theme, P(18))
        canvas.rounded(
            (bubble_x0 + P(14), bubble_y0 + P(16),
             bubble_x0 + P(17), bubble_y1 - P(16)),
            P(2), theme.color("accent"),
        )
        message_size = font("font_ui") + (1 if fit > 0.85 else 0)
        message_x = bubble_x0 + P(30)
        message_y = bubble_y0 + P(27)
        max_text_width = max(1, bubble_x1 - pad - message_x)
        lines = _wrap_text(
            canvas, farewell_line(state.goodbye_elapsed_seconds),
            message_size, max_text_width,
        )
        line_height = P(24)
        max_lines = max(1, int((bubble_y1 - message_y - P(12)) // line_height))
        truncated = len(lines) > max_lines
        for index, line in enumerate(lines[:max_lines]):
            position = (message_x, message_y + index * line_height)
            if truncated and index == max_lines - 1:
                canvas.ellipsized(
                    position, line + "…", message_size, theme.color("text"),
                    max_text_width,
                )
            else:
                canvas.text(position, line, message_size, theme.color("text"))

        # Длительность — только время текущего сеанса оболочки, без записи истории.
        duration_box = (x0 + pad, y0 + P(230), x1 - pad, y0 + P(264))
        canvas.rounded(duration_box, P(12), theme.with_alpha("accent", 28))
        canvas.ellipsized(
            ((duration_box[0] + duration_box[2]) / 2,
             (duration_box[1] + duration_box[3]) / 2),
            f"Мы были вместе в этом сеансе: "
            f"{localized_duration(state.goodbye_elapsed_seconds)}",
            font("font_small"), theme.color("text"),
            max(1, duration_box[2] - duration_box[0] - 2 * pad), anchor="mm",
        )
        canvas.ellipsized(
            ((x0 + x1) / 2, y0 + P(282)),
            "Не ИИ: считаю только время сеанса и ничего не сохраняю.",
            max(9, font("font_small") - 1), theme.color("text_faint"),
            max(1, x1 - x0 - 2 * pad), anchor="mm",
        )

        button_gap = P(12)
        button_h = P(42)
        button_y1 = y1 - pad
        button_y0 = button_y1 - button_h
        button_w = max(1, (x1 - x0 - 2 * pad - button_gap) // 2)
        stay_box = (x0 + pad, button_y0, x0 + pad + button_w, button_y1)
        power_box = (stay_box[2] + button_gap, button_y0, x1 - pad, button_y1)

        hovered_stay = _hover(ctx, "goodbye.stay", None)
        widgets.pill(
            canvas, stay_box, theme, "Остаться", icon="check",
            size=font("font_small"), accent=True, hovered=hovered_stay,
            padding=10 * fit, gap=7 * fit,
        )
        ctx.hit(stay_box, "goodbye.stay", None, hits=layer)

        hovered_power = _hover(ctx, "goodbye.confirm", None)
        danger_bg = theme.with_alpha("danger", 44 if hovered_power else 24)
        canvas.rounded(power_box, P(12), danger_bg)
        canvas.rounded(power_box, P(12), theme.with_alpha("danger", 210), width=P(1))
        icon_size = font("font_small") + P(3)
        label = "Выключить всё равно"
        if power_box[2] - power_box[0] < P(190):
            label = "Выключить"
        group_width = icon_size + P(7) + canvas.text_width(label, font("font_small"))
        group_x = (power_box[0] + power_box[2] - group_width) / 2
        center_y = (power_box[1] + power_box[3]) / 2
        canvas.icon("shutdown", group_x, center_y - icon_size / 2,
                    icon_size, theme.color("danger"), 1.8)
        canvas.text((group_x + icon_size + P(7), center_y), label,
                    font("font_small"), theme.color("danger"), bold=True, anchor="lm")
        ctx.hit(power_box, "goodbye.confirm", None, hits=layer)

    @staticmethod
    def _draw_robot(canvas: Canvas, cx: float, cy: float, unit: float, theme) -> None:
        U = lambda value: value * unit  # noqa: E731
        accent = theme.color("accent")
        danger = theme.color("danger")

        canvas.line([(cx, cy - U(62)), (cx, cy - U(49))], accent, U(3))
        canvas.circle(cx, cy - U(65), U(5), danger)
        canvas.circle(cx - U(45), cy - U(17), U(7), theme.color("surface_raised"))
        canvas.circle(cx + U(45), cy - U(17), U(7), theme.color("surface_raised"))

        head = (cx - U(39), cy - U(49), cx + U(39), cy + U(15))
        canvas.rounded(head, U(18), theme.color("surface_raised"))
        canvas.rounded(head, U(18), accent, width=max(1, U(1.5)))
        eye_y = cy - U(22)
        canvas.circle(cx - U(15), eye_y, U(4), theme.color("text"))
        canvas.circle(cx + U(15), eye_y, U(4), theme.color("text"))
        # Уголки рта подняты к центру — простая грустная рожица.
        canvas.line(
            [(cx - U(10), cy + U(3)), (cx, cy - U(2)), (cx + U(10), cy + U(3))],
            danger, U(2.5),
        )

        body = (cx - U(29), cy + U(25), cx + U(29), cy + U(72))
        canvas.rounded(body, U(14), theme.color("surface_raised"))
        canvas.rounded(body, U(14), theme.with_alpha("text", 58), width=max(1, U(1)))
        canvas.line([(cx - U(29), cy + U(39)), (cx - U(39), cy + U(51))],
                    accent, U(3))
        canvas.line([(cx + U(29), cy + U(39)), (cx + U(39), cy + U(51))],
                    accent, U(3))
        canvas.circle(cx, cy + U(43), U(5), accent)


def _hover(ctx, action: str, data) -> bool:
    return ctx.state.hover == f"{action}:{data}"
