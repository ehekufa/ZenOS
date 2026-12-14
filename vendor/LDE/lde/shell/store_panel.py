"""«Магазин приложений» LDE.

Слева — категории каталога, справа — карточки и честный статус установки.
Переключатель источника разделяет небольшие Alpine APK и приложения Flathub.
Транзакции идут в фоне; прогресс остаётся неопределённым, пока backend не
предоставляет достоверные проценты.
"""

from __future__ import annotations

from lde.i18n import translate
from lde.render import widgets
from lde.render.canvas import Canvas
from lde.system import store as store_mod

CARD_H = 120
CARD_GAP = 8


class StorePanel:
    KEY = "store"

    def __init__(self, ctx):
        self.ctx = ctx

    # --- геометрия -------------------------------------------------------
    def rect(self, width, height):
        theme = self.ctx.theme
        w = min(theme.metric("store_width"), int(width - 24))
        margin = theme.metric("panel_height") + 10
        max_h = int(height - margin - 16)
        h = min(max_h, max(430, int(height * 0.80)))
        x0 = max(8, int(width / 2 - w / 2))
        if self.ctx.settings.get("panel", "position") == "top":
            y0 = margin
        else:
            y0 = max(10, height - margin - h)
        return (x0, y0, x0 + w, min(height - 8, y0 + h))

    # --- отрисовка -------------------------------------------------------
    def render(self, canvas: Canvas, box, hits=None) -> None:
        ctx = self.ctx
        theme = ctx.theme
        state = ctx.state
        store = state.store
        layer = hits if hits is not None else ctx.hits
        x0, y0, x1, y1 = [int(v) for v in box]
        radius = theme.metric("radius_large")
        P = theme.px

        canvas.soft_shadow((x0, y0, x1, y1), radius, theme.color("shadow"), 26, 10)
        canvas.glass((x0, y0, x1, y1), theme, radius)

        pad = P(18)
        # --- шапка: заголовок, поиск, закрытие ---------------------------
        head_h = P(46)
        icon_size = P(22)
        canvas.icon("store", x0 + pad, y0 + pad + P(2), icon_size,
                    theme.color("accent"), 2.0)
        title_x = x0 + pad + icon_size + P(10)
        canvas.text((title_x, y0 + pad + P(4)), "Магазин приложений",
                    min(theme.metric("font_large"), P(24)), theme.color("text"), bold=True)
        canvas.text((title_x, y0 + pad + P(4) + P(26)),
                    "Alpine APK и крупные приложения Flathub · без предустановки",
                    theme.metric("font_small"), theme.color("text_faint"))

        # Фильтр источника: Flatpak и APK используют разные пространства
        # установки и разные правила доступности.
        source_specs = (("all", "Все", 44), (store_mod.APK, "APK", 50),
                        (store_mod.FLATPAK, "Flathub", 72))
        source_gap = P(5)
        source_widths = [P(width) for _source, _label, width in source_specs]
        source_x = x0 + pad
        source_y = y0 + pad + head_h
        source_h = P(26)
        for (source, label, _width), source_w in zip(source_specs, source_widths):
            source_box = (source_x, source_y, source_x + source_w, source_y + source_h)
            widgets.pill(canvas, source_box, theme, label,
                         size=theme.metric("font_small"),
                         active=state.store_source == source,
                         hovered=_hover(ctx, "store.source", source), padding=7)
            ctx.hit(source_box, "store.source", source, hits=layer)
            source_x += source_w + source_gap

        # Красный кружок закрытия — как у остальных карточек LDE.
        close_r = P(7)
        close_cy = y0 + pad + close_r + P(4)
        close_cx = x1 - pad - close_r
        hovered_close = _hover(ctx, "store.close", None)
        canvas.circle(close_cx, close_cy, close_r,
                      theme.color("light_close") if hovered_close
                      else theme.mix(theme.color("light_close"), theme.color("surface"), 0.2))
        if hovered_close:
            glyph = close_r * 1.2
            canvas.icon("close", close_cx - glyph / 2, close_cy - glyph / 2, glyph,
                        (10, 12, 16, 180), 1.6)
        ctx.hit((close_cx - P(12), close_cy - P(12), close_cx + P(12), close_cy + P(12)),
                "store.close", None, hits=layer)

        search_top = source_y + source_h + P(7)
        search_h = P(38)
        search_box = (x0 + pad, search_top, x1 - pad, search_top + search_h)
        canvas.rounded(search_box, P(11), theme.color("surface_sunken"))
        canvas.icon("search", search_box[0] + P(11),
                    (search_box[1] + search_box[3]) / 2 - P(8), P(16),
                    theme.color("text_dim"), 1.9)
        query = state.store_query
        text_x = search_box[0] + P(36)
        label = query or "Поиск: Steam, OBS, монтаж, звук…"
        canvas.text((text_x, (search_box[1] + search_box[3]) / 2), label,
                    theme.metric("font_ui"),
                    theme.color("text") if query else theme.color("text_faint"),
                    anchor="lm")
        if (state.now.microsecond // 500000) == 0:
            caret = text_x + canvas.text_width(label, theme.metric("font_ui")) + 2
            canvas.line([(caret, search_box[1] + P(11)), (caret, search_box[3] - P(11))],
                        theme.color("accent"), 2)
        ctx.hit(search_box, "noop", None, cursor="text", hits=layer)

        # --- нижняя строка состояния -------------------------------------
        status_h = P(26)
        status_y = y1 - pad - status_h
        self._render_status(canvas, layer, x0 + pad, status_y, x1 - pad, theme)

        # --- категории (слева) -------------------------------------------
        cat_top = search_box[3] + P(10)
        cat_w = P(128)
        rows = store.categories()
        row_h = P(34)
        for index, name in enumerate(rows):
            row = (x0 + pad, cat_top + index * row_h, x0 + pad + cat_w,
                   cat_top + index * row_h + row_h - P(4))
            if row[3] > status_y - P(6):
                break
            active = name == state.store_category
            if active:
                canvas.rounded(row, P(9), theme.with_alpha("text", 22))
                canvas.rounded((row[0], row[1] + P(7), row[0] + 3, row[3] - P(7)),
                               2, theme.color("accent"))
            elif _hover(ctx, "store.category", name):
                canvas.rounded(row, P(9), theme.with_alpha("text", 12))
            canvas.text((row[0] + P(12), (row[1] + row[3]) / 2), name,
                        theme.metric("font_ui"),
                        theme.color("text") if active else theme.color("text_dim"),
                        bold=active, anchor="lm")
            ctx.hit(row, "store.category", name, hits=layer)

        # --- карточки (справа) -------------------------------------------
        list_x0 = x0 + pad + cat_w + P(14)
        list_x1 = x1 - pad
        list_top = cat_top
        list_bottom = status_y - P(10)
        items = store.search(
            state.store_query, state.store_category, state.store_source)
        state.store_rows = list(items)

        visible = max(1, int((list_bottom - list_top + P(CARD_GAP))
                             // P(CARD_H + CARD_GAP)))
        count = len(items)
        state.store_ensure_visible(visible, count)
        first = min(state.store_scroll, max(0, count - 1))
        if count == 0:
            canvas.icon("search", (list_x0 + list_x1) / 2 - P(18), list_top + P(30),
                        P(36), theme.color("text_faint"), 1.6)
            canvas.text(((list_x0 + list_x1) / 2, list_top + P(84)),
                        "Ничего не найдено", theme.metric("font_ui"),
                        theme.color("text_dim"), anchor="mm")
            hint = "Попробуйте «видео», «звук» или название программы"
            canvas.text(((list_x0 + list_x1) / 2, list_top + P(108)), hint,
                        theme.metric("font_small"), theme.color("text_faint"), anchor="mm")

        # Одна карточка на строку: подпись, размер и кнопка читаются при
        # любом масштабе, а на узком экране не превращаются в кашу.
        for slot in range(visible):
            index = first + slot
            if index >= count:
                break
            cy0 = list_top + slot * P(CARD_H + CARD_GAP)
            self._render_card(canvas, layer, items[index], list_x0, cy0,
                              list_x1 - list_x0, P(CARD_H), theme)

        if count > visible:
            track = (x1 - P(5), list_top, x1 - P(1), list_bottom)
            offset = first / max(1, count - visible)
            ratio = visible / max(1, count)
            widgets.scrollbar(canvas, track, theme, offset, ratio, ratio)

    # --- карточка приложения --------------------------------------------
    def _render_card(self, canvas, layer, item, x0, y0, w, h, theme) -> None:
        ctx = self.ctx
        P = theme.px
        store = ctx.state.store
        entry = store.status(item.app_id)
        x1, y1 = x0 + w, y0 + h
        hovered = _hover(ctx, "store.card", item.app_id)
        canvas.rounded((x0, y0, x1, y1), P(13), theme.color("surface_raised"))
        if hovered:
            canvas.rounded((x0, y0, x1, y1), P(13), theme.with_alpha("text", 18))
        canvas.rounded((x0, y0, x1, y1), P(13), theme.color("border"), width=1)

        icon_box = P(52)
        canvas.rounded((x0 + P(12), y0 + P(12), x0 + P(12) + icon_box, y0 + P(12) + icon_box),
                       P(12), theme.with_alpha("accent", 34))
        canvas.icon(item.icon, x0 + P(12) + P(11), y0 + P(12) + P(11), icon_box - P(22),
                    theme.color("accent"), 1.9)

        text_x = x0 + P(12) + icon_box + P(12)
        name_size = min(theme.metric("font_ui") + 1, P(16))
        canvas.ellipsized((text_x, y0 + P(16)), item.name, name_size,
                          theme.color("text"), x1 - text_x - P(12), bold=True)
        canvas.ellipsized((text_x, y0 + P(16) + name_size + P(4)), item.summary,
                          theme.metric("font_small"), theme.color("text_dim"),
                          x1 - text_x - P(12))
        size = store_mod.size_text(item.installed_mb)
        source = store_mod.SOURCE_LABELS.get(item.backend, item.backend)
        meta = f"{translate(item.category)} · {translate(source)} · {translate(size)}"
        meta_y = y0 + P(16) + name_size + P(6) + theme.metric("font_small")
        canvas.text((text_x, meta_y), meta,
                    max(9, theme.metric("font_small") - 1), theme.color("text_faint"))
        # Flatpak refs are deliberately shown as opaque application IDs in
        # the card and passed unchanged to `flatpak run` by PackageStore.
        action_left = x1 - P(12) - P(104)
        detail_y = meta_y + P(17)
        detail_width = max(1, action_left - text_x - P(10))
        note_y = detail_y
        if item.backend == store_mod.FLATPAK:
            canvas.ellipsized(
                (text_x, detail_y), f"ID: {item.package}",
                max(9, theme.metric("font_small") - 1),
                theme.color("text_faint"), detail_width,
            )
            note_y += P(16)
        if item.note:
            # Подпись тянется до кнопки действия, но не залезает под неё.
            canvas.ellipsized((text_x, note_y), item.note,
                              max(9, theme.metric("font_small") - 1),
                              theme.with_alpha("text", 120), detail_width)

        # Кнопка действия и её честный статус.
        action_box = (action_left, y1 - P(12) - P(30),
                      x1 - P(12), y1 - P(12))
        self._render_action(canvas, layer, item, entry, action_box, theme)
        if entry.status in (store_mod.QUEUED, store_mod.INSTALLING, store_mod.REMOVING):
            bar = (x0 + P(12), y1 - P(9), x1 - P(12), y1 - P(6))
            canvas.rounded(bar, P(2), theme.with_alpha("text", 22))
            # Проценты неизвестны: ни один backend не сообщает достоверный прогресс.
            span = (bar[2] - bar[0]) * 0.34
            phase = (self.ctx.state.now.microsecond / 1000000.0)
            offset = abs((phase * 2) % 2 - 1) * (bar[2] - bar[0] - span)
            canvas.accent_gradient((bar[0] + offset, bar[1],
                                    bar[0] + offset + span, bar[3]), P(2), theme)
        elif entry.status == store_mod.FAILED:
            canvas.ellipsized((x0 + P(12), y1 - P(10)),
                              entry.detail or "ошибка установки",
                              max(9, theme.metric("font_small") - 1),
                              theme.color("danger"), w - P(24), anchor="ls")
        ctx.hit((x0, y0, x1, y1), "store.card", item.app_id, hits=layer)

    def _render_action(self, canvas, layer, item, entry, box, theme) -> None:
        ctx = self.ctx
        P = theme.px
        text = "Установить"
        accent = True
        enabled = True
        action = "store.install"
        if entry.status == store_mod.INSTALLED:
            text = "Открыть"
            action = "store.launch"
            accent = False
        elif entry.status in (store_mod.QUEUED, store_mod.INSTALLING):
            text = "Установка…"
            enabled = False
            accent = False
        elif entry.status == store_mod.REMOVING:
            text = "Удаление…"
            enabled = False
        elif entry.status == store_mod.FAILED:
            text = "Повторить"
            accent = False
        if not enabled:
            canvas.rounded(box, (box[3] - box[1]) / 2, theme.with_alpha("text", 20))
            canvas.text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), text,
                        theme.metric("font_small"), theme.color("text_dim"), anchor="mm")
            return
        available, _reason = self.ctx.state.store.can_install(item.app_id)
        if not available and action == "store.install":
            # Кнопка не врёт: она приглушена, а клик объясняет причину тостом.
            canvas.rounded(box, (box[3] - box[1]) / 2, theme.with_alpha("text", 16))
            canvas.rounded(box, (box[3] - box[1]) / 2, theme.with_alpha("warn", 90), width=1)
            canvas.text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), "Недоступно",
                        theme.metric("font_small"), theme.color("warn"), anchor="mm")
            ctx.hit(box, action, item.app_id, hits=layer)
            return
        hovered = _hover(ctx, action, item.app_id)
        if not accent:
            # Вторичная кнопка («Открыть») должна читаться как кнопка,
            # а не как подпись: у неё своя подложка и контур.
            canvas.rounded(box, (box[3] - box[1]) / 2,
                           theme.with_alpha("text", 26 if hovered else 16))
            canvas.rounded(box, (box[3] - box[1]) / 2,
                           theme.with_alpha("accent", 140), width=1.2)
        widgets.pill(canvas, box, theme, text,
                     size=theme.metric("font_small"), accent=accent,
                     hovered=hovered and accent, active=False)
        ctx.hit(box, action, item.app_id, hits=layer)

    # --- нижняя строка ---------------------------------------------------
    def _render_status(self, canvas, layer, x0, y, x1, theme) -> None:
        ctx = self.ctx
        P = theme.px
        store = ctx.state.store
        source = ctx.state.store_source
        if source == store_mod.APK:
            ok, reason = store.can_install_backend(store_mod.APK)
            text = ("Alpine APK: системная установка · зависимости не включены"
                    if ok else f"APK недоступен: {reason}")
        elif source == store_mod.FLATPAK:
            ok, reason = store.can_install_backend(store_mod.FLATPAK)
            text = ("Flathub: установка в профиль пользователя · runtimes отдельно"
                    if ok else f"Flathub недоступен: {reason}")
        else:
            apk_ok, _apk_reason = store.can_install_backend(store_mod.APK)
            flatpak_ok, _flatpak_reason = store.can_install_backend(store_mod.FLATPAK)
            ok = apk_ok or flatpak_ok
            if apk_ok and flatpak_ok:
                text = "APK: системно · Flathub: в профиль пользователя"
            elif apk_ok:
                text = "Alpine APK доступен · Flatpak установится после установки ZenOS на диск"
            elif flatpak_ok:
                text = "Flathub доступен в профиле пользователя · Alpine APK недоступен"
            else:
                text = "Установка недоступна: проверьте APK, права и Flatpak"
        color = theme.color("text_faint") if ok else theme.color("warn")
        canvas.ellipsized((x0, y), text, theme.metric("font_small"), color,
                          (x1 - x0) * 0.62)
        count = store.installed_count()
        size = store.installed_size_mb()
        if count and size:
            summary = (f"{count}/{len(store_mod.CATALOG)} установлено · "
                       f"APK без зависимостей ≈{size:.1f} МБ")
        elif count:
            summary = f"{count}/{len(store_mod.CATALOG)} установлено"
        else:
            summary = f"{len(store_mod.CATALOG)} приложений"
        canvas.text((x1, y + P(1)), summary, theme.metric("font_small"),
                    theme.color("text_dim"), anchor="ra")


def _hover(ctx, action, data) -> bool:
    hover = ctx.state.hover
    return hover is not None and hover == f"{action}:{data}"
