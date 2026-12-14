"""Выбор часового пояса LDE: карта мира + полный список tzdata.

Экран повторяет привычную по установщикам схему: слева карта, по клику
страна выделяется и справа показываются все её зоны; сверху — поиск по
городу, стране или имени зоны. Список полный (418 зон tzdata): часы,
смещение UTC и летнее время считаются через ``zoneinfo``, поэтому строка
«Москва, UTC+03, MSK» — это факт, а не картинка.

Карта — собственная отрисовка LDE (``lde/render/map.py``), без внешних
сервисов; день и ночь считаются по реальному положению Солнца.
"""

from __future__ import annotations

import datetime as _dt

from lde.i18n import city_name, country_name
from lde.render import map as map_render
from lde.render import widgets
from lde.render.canvas import Canvas
from lde.system import timezones as tz

ROW_H = 46


class TimezonePanel:
    KEY = "timezone"

    def __init__(self, ctx):
        self.ctx = ctx
        self.index = tz.ZoneIndex()
        self.system_zone, self.system_source = tz.system_timezone()

    # --- геометрия --------------------------------------------------------
    def rect(self, width, height):
        theme = self.ctx.theme
        w = min(theme.metric("timezone_width"), int(width - 20))
        margin = theme.metric("panel_height") + 8
        h = min(int(height - margin - 14), max(460, int(height * 0.86)))
        x0 = max(8, int(width / 2 - w / 2))
        y0 = margin + max(0, int((height - margin - h) / 2))
        return (x0, y0, x0 + w, min(height - 8, y0 + h))

    def current_zone(self) -> str:
        zone = self.ctx.settings.get("behavior", "timezone") or "UTC"
        return zone if tz.validate_zone(zone) else "UTC"

    def _country(self) -> str | None:
        state = self.ctx.state
        if state.timezone_country:
            return state.timezone_country
        entry = self.index.get(self.current_zone())
        return entry.cc if entry else None

    # --- отрисовка --------------------------------------------------------
    def render(self, canvas: Canvas, box, hits=None) -> None:
        ctx = self.ctx
        theme = ctx.theme
        state = ctx.state
        layer = hits if hits is not None else ctx.hits
        x0, y0, x1, y1 = [int(v) for v in box]
        radius = theme.metric("radius_large")
        P = theme.px

        canvas.soft_shadow((x0, y0, x1, y1), radius, theme.color("shadow"), 26, 10)
        canvas.glass((x0, y0, x1, y1), theme, radius)

        pad = P(18)
        head_h = P(44)
        self._render_head(canvas, layer, x0 + pad, y0 + pad, x1 - pad, head_h,
                          theme)

        status_h = P(48)
        status_y = y1 - pad - status_h
        self._render_status(canvas, layer, x0 + pad, status_y, x1 - pad, theme)

        content_top = y0 + pad + head_h + P(10)
        content_bottom = status_y - P(10)

        # --- карта (слева) -------------------------------------------------
        map_w = int((x1 - x0 - pad * 2) * 0.56)
        map_h = int((content_bottom - content_top) * 0.66)
        map_box = (x0 + pad, content_top, x0 + pad + map_w,
                   content_top + min(int(map_w * 0.62), map_h))
        selected = self._country()
        map_render.draw(canvas, map_box, theme, self.index,
                        selected_country=selected,
                        hover_country=state.timezone_hover_country,
                        now=state.now.astimezone(_dt.timezone.utc))
        # Клик по карте выбирает страну: координата клика переводится обратно
        # в долготу/широту, поэтому зона нажатия — вся карта целиком.
        # Зона нажатия хранит прямоугольник карты в координатах экрана:
        # клик приходит в экранных координатах, и обратная проекция считается
        # без поправок на смещение поверхности.
        origin = self.rect(state.width, state.height)
        global_box = (map_box[0] + origin[0], map_box[1] + origin[1],
                      map_box[2] + origin[0], map_box[3] + origin[1])
        ctx.hit(map_box, "timezone.map", global_box, cursor="crosshair",
                hits=layer)

        map_hint_y = map_box[3] + P(8)
        if selected:
            caption = f"{country_name(selected)} · зон: {len(self.index.by_country(selected))}"
        else:
            caption = "Нажмите на страну или найдите город поиском"
        canvas.ellipsized((map_box[0], map_hint_y), caption,
                          theme.metric("font_small"), theme.color("text_dim"),
                          map_w)
        # Строка «сейчас в выбранном поясе» под картой — тикает каждую секунду.
        zone_name = self.current_zone()
        local = tz.zone_time(zone_name, state.now.astimezone(_dt.timezone.utc))
        if local is not None:
            clock = local.strftime("%H:%M:%S")
            meta = f"{clock} · {tz.utc_offset_text(zone_name)} · " \
                   f"{tz.abbreviation(zone_name)}"
            canvas.text((map_box[0], map_hint_y + P(18)), meta,
                        theme.metric("font_ui"), theme.color("text"),
                        bold=True)
            daylight = _is_dst(zone_name, local)
            canvas.text((map_box[0], map_hint_y + P(38)),
                        "Летнее время действует" if daylight else "Стандартное время",
                        theme.metric("font_small"),
                        theme.color("warn") if daylight else theme.color("text_faint"))

        # --- список зон (справа) -------------------------------------------
        list_x0 = map_box[2] + P(14)
        list_x1 = x1 - pad
        self._render_list(canvas, layer, list_x0, content_top, list_x1,
                          content_bottom - P(6), selected, theme)

    # --- шапка ------------------------------------------------------------
    def _render_head(self, canvas, layer, x0, y0, x1, head_h, theme) -> None:
        ctx = self.ctx
        state = ctx.state
        P = theme.px
        icon_size = P(22)
        canvas.icon("globe", x0, y0 + P(2), icon_size, theme.color("accent"), 2.0)
        title_size = min(theme.metric("font_large"), P(23))
        text_x = x0 + icon_size + P(10)
        canvas.text((text_x, y0 + P(3)), "Часовой пояс", title_size,
                    theme.color("text"), bold=True)
        canvas.text((text_x, y0 + P(3) + title_size + P(4)),
                    f"Все {len(self.index.zones)} зоны tzdata · выбор по карте или поиску",
                    theme.metric("font_small"), theme.color("text_faint"))

        close_r = P(7)
        close_cy = y0 + close_r + P(6)
        close_cx = x1 - close_r - P(4)
        hovered_close = _hover(ctx, "timezone.close", None)
        color = theme.color("light_close") if hovered_close else \
            theme.mix(theme.color("light_close"), theme.color("surface"), 0.2)
        canvas.circle(close_cx, close_cy, close_r, color)
        if hovered_close:
            glyph = close_r * 1.2
            canvas.icon("close", close_cx - glyph / 2, close_cy - glyph / 2,
                        glyph, (10, 12, 16, 180), 1.6)
        ctx.hit((close_cx - P(12), close_cy - P(12),
                 close_cx + P(12), close_cy + P(12)),
                "timezone.close", None, hits=layer)

        # Поиск.
        search_top = y0 + P(4) + P(46)
        search_h = P(36)
        search_box = (x0, search_top, x1, search_top + search_h)
        canvas.rounded(search_box, P(11), theme.color("surface_sunken"))
        canvas.icon("search", search_box[0] + P(11),
                    (search_box[1] + search_box[3]) / 2 - P(8), P(16),
                    theme.color("text_dim"), 1.9)
        query = state.timezone_query
        label = query or "Город, страна или зона: Москва, Берлин, Asia/Tokyo…"
        text_left = search_box[0] + P(36)
        canvas.text((text_left, (search_box[1] + search_box[3]) / 2), label,
                    theme.metric("font_ui"),
                    theme.color("text") if query else theme.color("text_faint"),
                    anchor="lm")
        if (state.now.microsecond // 500000) == 0 and state.overlay == self.KEY:
            caret = text_left + canvas.text_width(label, theme.metric("font_ui")) + 2
            canvas.line([(caret, search_box[1] + P(10)),
                         (caret, search_box[3] - P(10))],
                        theme.color("accent"), 2)
        ctx.hit(search_box, "noop", None, cursor="text", hits=layer)

    # --- список зон -------------------------------------------------------
    def _render_list(self, canvas, layer, x0, top, x1, bottom,
                     selected_country, theme) -> None:
        ctx = self.ctx
        state = ctx.state
        P = theme.px
        query = state.timezone_query.strip()

        if query:
            rows = self.index.search(query, limit=200)
            heading = f"Найдено: {len(rows)}" if rows else "Ничего не найдено"
        elif selected_country:
            rows = self.index.by_country(selected_country)
            heading = f"{country_name(selected_country)} · зон: {len(rows)}"
        else:
            rows = list(self.index.zones)
            heading = "Все зоны"

        canvas.text((x0, top), heading, theme.metric("font_small"),
                    theme.color("text_faint"))
        list_top = top + P(18)
        list_h = bottom - list_top
        if list_h < ROW_H:
            return

        # Группировка по регионам, если список не сужен страной или поиском.
        rows = self._grouped(rows, selected_country, query)

        visible_rows = max(1, int(list_h // P(ROW_H)))
        state.timezone_scroll = max(0, min(state.timezone_scroll,
                                           max(0, len(rows) - visible_rows)))
        first = state.timezone_scroll
        state.timezone_rows = []
        if not rows:
            canvas.icon("search", (x0 + x1) / 2 - P(16), list_top + P(36),
                        P(32), theme.color("text_faint"), 1.6)
            canvas.text(((x0 + x1) / 2, list_top + P(86)),
                        "Ничего не найдено", theme.metric("font_ui"),
                        theme.color("text_dim"), anchor="mm")
            canvas.text(((x0 + x1) / 2, list_top + P(108)),
                        "Попробуйте «Лиссабон», «Япония» или «America/»",
                        theme.metric("font_small"), theme.color("text_faint"),
                        anchor="mm")
            return

        current = self.current_zone()
        shown = 0
        container = self.ctx.state
        container.timezone_rows = []
        for entry in rows[first:]:
            if shown >= visible_rows:
                break
            ry0 = list_top + shown * P(ROW_H)
            ry1 = ry0 + P(ROW_H - 4)
            self._render_row(canvas, layer, entry, x0, ry0, x1, ry1,
                             current, theme)
            shown += 1

        if len(rows) > visible_rows:
            track = (x1 - P(5), list_top, x1 - P(1), bottom)
            ratio = visible_rows / max(1, len(rows))
            widgets.scrollbar(canvas, track, theme,
                              first / max(1, len(rows) - visible_rows),
                              ratio, ratio)

    def _grouped(self, rows, selected_country, query):
        """Плоский список: зоны, сгруппированные по континентам.

        Заголовок группы — такая же строка выбора по высоте, но неактивная:
        так прокрутка остаётся арифметикой на одинаковых строках.
        """
        known = {zone.zone for zone in rows}
        if query:
            return list(rows)
        if selected_country:
            return list(rows)
        flat = []
        for name, codes in self.index.region_groups():
            zones = [zone for code in codes for zone in self.index.by_country(code)
                     if zone.zone in known]
            if not zones:
                continue
            flat.append(_Group(name, len(zones)))
            flat.extend(zones)
        return flat

    def _render_row(self, canvas, layer, entry, x0, y0, x1, y1,
                    current, theme) -> None:
        ctx = self.ctx
        P = theme.px
        state = ctx.state
        if isinstance(entry, _Group):
            canvas.text((x0 + P(2), y1 - P(4)), f"{entry.name} · {entry.count}",
                        max(9, theme.metric("font_small") - 1),
                        theme.color("text_faint"), anchor="ls")
            return
        zone = entry
        is_current = zone.zone == current
        hovered = _hover(ctx, "timezone.pick", zone.zone)
        row = (x0, y0, x1, y1)
        if is_current:
            canvas.rounded(row, P(10), theme.with_alpha("accent", 40))
            canvas.rounded(row, P(10), theme.with_alpha("accent", 130), width=1)
        elif hovered:
            canvas.rounded(row, P(10), theme.with_alpha("text", 16))

        name_size = theme.metric("font_ui")
        canvas.ellipsized((x0 + P(12), y0 + P(9)), _label(zone), name_size,
                          theme.color("text") if not is_current else
                          theme.color("accent"), (x1 - x0) * 0.62, bold=is_current)
        canvas.ellipsized((x0 + P(12), y0 + P(9) + name_size + P(5)),
                          zone.zone, max(9, theme.metric("font_small") - 1),
                          theme.color("text_faint"), (x1 - x0) * 0.62)

        # Смещение и местное время — то, ради чего пользователь и открыл список.
        now = state.now.astimezone(_dt.timezone.utc)
        local = tz.zone_time(zone.zone, now)
        if local is not None:
            canvas.text((x1 - P(12), y0 + P(10)), local.strftime("%H:%M"),
                        name_size + 1, theme.color("text"), anchor="ra", bold=True)
            offset = tz.utc_offset_text(zone.zone, now)
            abbr = tz.abbreviation(zone.zone, now)
            if abbr and (abbr[0] in "+-" or abbr.isdigit()):
                abbr = ""       # «UTC+12 +12» — это дубль, а не аббревиатура
            meta = f"{offset} {abbr}".strip()
            canvas.text((x1 - P(12), y0 + P(10) + name_size + P(5)), meta,
                        max(9, theme.metric("font_small") - 1),
                        theme.color("text_dim"), anchor="ra")
        if is_current:
            canvas.icon("check", x1 - P(96), (y0 + y1) / 2 - P(7), P(14),
                        theme.color("accent"), 2.0)
        state.timezone_rows.append(zone.zone)
        ctx.hit(row, "timezone.pick", zone.zone, hits=layer)

    # --- нижняя строка ----------------------------------------------------
    def _render_status(self, canvas, layer, x0, y, x1, theme) -> None:
        ctx = self.ctx
        P = theme.px
        zone = self.current_zone()
        applied = bool(ctx.settings.get("behavior", "timezone_applied"))
        note = ("Сохранено для LDE · «Для системы» меняет пояс во всей ОС"
                if not applied else "Пояс применён ко всей системе (root)")
        canvas.ellipsized((x0, y), note, theme.metric("font_small"),
                          theme.color("text_faint"), (x1 - x0) * 0.56)
        canvas.ellipsized((x0, y + P(16)),
                          f"Выбрано: {zone} · {tz.utc_offset_text(zone)}",
                          theme.metric("font_small"), theme.color("text_dim"),
                          (x1 - x0) * 0.56)

        # Кнопки: применить к системе и «готово».
        apply_box = (x1 - P(212), y + P(6), x1 - P(104), y + P(6) + P(30))
        done_box = (x1 - P(94), y + P(6), x1, y + P(6) + P(30))
        self._render_apply(canvas, layer, apply_box, theme)
        hovered = _hover(ctx, "timezone.done", None)
        widgets.pill(canvas, done_box, theme, "Готово",
                     size=theme.metric("font_small"), accent=True, hovered=hovered)
        ctx.hit(done_box, "timezone.done", None, hits=layer)

    def _render_apply(self, canvas, layer, box, theme) -> None:
        """Кнопка «применить ко всей системе» честно показывает доступность.

        Если root/doas/sudo нет, кнопка не врёт про успех: она остаётся
        кликабельной и объясняет причину тостом, а подпись предупреждает.
        """
        ctx = self.ctx
        available, reason = tz.can_apply_system_timezone()
        hovered = _hover(ctx, "timezone.apply", None)
        if not available:
            canvas.rounded(box, (box[3] - box[1]) / 2, theme.with_alpha("text", 16))
            canvas.rounded(box, (box[3] - box[1]) / 2,
                           theme.with_alpha("warn", 90), width=1)
            canvas.text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2),
                        "Нужен root", theme.metric("font_small"),
                        theme.color("warn"), anchor="mm")
            ctx.hit(box, "timezone.apply_blocked", reason, hits=layer)
            return
        widgets.pill(canvas, box, theme, "Для системы",
                     size=theme.metric("font_small"), accent=False,
                     hovered=hovered)
        ctx.hit(box, "timezone.apply", None, hits=layer)


def _label(zone) -> str:
    """Localized city/country label without opaque IANA codes."""
    return f"{city_name(zone)} · {country_name(zone.cc)}"


class _Group:
    """Заголовок группы зон в общем списке."""

    __slots__ = ("name", "count")

    def __init__(self, name, count):
        self.name = name
        self.count = count


def _is_dst(zone: str, local: _dt.datetime) -> bool:
    try:
        return bool(local.dst())
    except (AttributeError, ValueError):
        return False


def _hover(ctx, action, data) -> bool:
    hover = ctx.state.hover
    return hover is not None and hover == f"{action}:{data}"
