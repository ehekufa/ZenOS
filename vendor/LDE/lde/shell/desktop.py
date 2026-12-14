"""Рабочий стол LDE: собирает панели в кадр и маршрутизирует ввод.

``Desktop`` не знает, куда выводится кадр: Wayland-бэкенд, локальное превью
или PNG-скриншот в тесте. Он отдаёт:
  * список поверхностей ``surfaces(width, height)`` — что и где рисовать;
  * ``render_surface(key, box)`` — Canvas конкретной поверхности;
  * ``pointer_*``/``key`` — обработку ввода с единой логикой.
"""

from __future__ import annotations

import time

from lde.render.canvas import Canvas
from lde.i18n import current_language, set_language
from lde.shell import wallpaper
from lde.shell.appmenu import AppMenu
from lde.shell.calendar import CalendarPanel
from lde.shell.panel import Panel
from lde.shell.quicksettings import QuickSettings
from lde.shell.settings_panel import SettingsPanel
from lde.shell.store_panel import StorePanel
from lde.shell.timezone_panel import TimezonePanel
from lde.shell.state import State
from lde.shell.shutdown_buddy import ShutdownBuddyPanel
from lde.shell.switcher import WindowSwitcher
from lde.shell.toast import Toast
from lde.shell.context import Context

# Слои layer-shell: фон, панель, всплывающие окна.
LAYER_BACKGROUND = "background"
LAYER_TOP = "top"
LAYER_OVERLAY = "overlay"


class Surface:
    """Описание поверхности: ключ панели, слой и прямоугольник."""

    __slots__ = ("key", "layer", "box", "exclusive", "interactive")

    def __init__(self, key, layer, box, exclusive=0, interactive=True):
        self.key = key
        self.layer = layer
        self.box = box
        self.exclusive = exclusive
        self.interactive = interactive

    def __repr__(self):  # pragma: no cover
        return f"Surface({self.key}, {self.layer}, {self.box})"


class Desktop:
    def __init__(self, settings, state, actions, apps, overlay_provider=None):
        self.settings = settings
        set_language(settings.get("behavior", "language"))
        self._language = current_language()
        self.state = state
        self.actions = actions
        self.apps = apps
        self.theme = settings.theme()
        self.ctx = Context(settings, state, actions, apps, self.theme)
        self.ctx.on_change = self._state_changed
        self.panes = {
            "panel": Panel(self.ctx),
            "appmenu": AppMenu(self.ctx),
            "switcher": WindowSwitcher(self.ctx),
            "quick": QuickSettings(self.ctx),
            "calendar": CalendarPanel(self.ctx),
            "settings": SettingsPanel(self.ctx),
            "store": StorePanel(self.ctx),
            "timezone": TimezonePanel(self.ctx),
            "goodbye": ShutdownBuddyPanel(self.ctx),
            "toast": Toast(self.ctx),
        }
        self.overlay_provider = overlay_provider  # callable() -> "switcher"|None
        self._wallpaper_cache = None
        self._wallpaper_key = None
        self.width = 1280
        self.height = 720
        settings.subscribe(self._settings_changed)
        self._pending_overlay = None

    # --- настройки -------------------------------------------------------
    def _settings_changed(self, settings=None):
        set_language(self.settings.get("behavior", "language"))
        language = current_language()
        if language != self._language:
            self._language = language
            if hasattr(self.apps, "reload"):
                self.apps.reload()
        self.theme = self.settings.theme()
        self.ctx.theme = self.theme
        self.state.scale = self.theme.scale
        self._wallpaper_cache = None

    def _state_changed(self):
        self.state.hover = None

    # --- геометрия -------------------------------------------------------
    def resize(self, width, height):
        self.width = max(320, int(width))
        self.height = max(240, int(height))
        self.state.width = self.width
        self.state.height = self.height

    def surfaces(self, width=None, height=None):
        """Все поверхности для отрисовки при текущем состоянии."""
        if width or height:
            self.resize(width or self.width, height or self.height)
        w, h = self.width, self.height
        theme = self.theme
        panel_h = theme.metric("panel_height")
        position = self.settings.get("panel", "position")
        panel_box = (0, 0, w, panel_h) if position == "top" else (0, h - panel_h, w, h)
        result = [
            Surface("desktop", LAYER_BACKGROUND, (0, 0, w, h), 0, interactive=False),
            Surface("panel", LAYER_TOP, panel_box, panel_h, interactive=True),
        ]
        overlay = self._active_overlay()
        if overlay:
            pane = self.panes[overlay]
            box = pane.rect(w, h)
            if overlay == "switcher":
                # Затемнение всего экрана: поверхность на весь экран.
                result.append(Surface("switcher", LAYER_OVERLAY, (0, 0, w, h), 0, True))
            elif overlay in ("settings", "goodbye"):
                result.append(Surface(overlay, LAYER_OVERLAY, (0, 0, w, h), 0, True))
            else:
                result.append(Surface(overlay, LAYER_OVERLAY, box, 0, True))
        if self.state.toast_text:
            result.append(Surface("toast", LAYER_OVERLAY,
                                  self.panes["toast"].rect(w, h), 0, False))
        return result

    def _active_overlay(self):
        if self.overlay_provider is not None:
            forced = self.overlay_provider()
            if forced:
                return forced
        return self.state.overlay

    # --- отрисовка -------------------------------------------------------
    def render_surface(self, key, box) -> Canvas:
        """Рисует указанную поверхность и возвращает Canvas."""
        x0, y0, x1, y1 = [int(round(v)) for v in box]
        w, h = max(1, x1 - x0), max(1, y1 - y0)
        if key == "desktop":
            return self._render_desktop(w, h)
        canvas = Canvas.create(w, h)
        shifted = (0, 0, w, h)
        pane = self.panes.get(key)
        self.ctx.begin_frame()
        if pane is None:
            return canvas
        if key in ("switcher", "settings", "goodbye"):
            # Эти панели рисуют затемнение на весь экран и карточку в центре.
            card = pane.rect(self.width, self.height)
            local = (card[0] - x0, card[1] - y0, card[2] - x0, card[3] - y0)
            pane.render(canvas, local, self.ctx.hits)
            self._shift_hits(self.ctx.hits, x0, y0)
        else:
            pane.render(canvas, shifted, self.ctx.hits)
            if key == "panel":
                self._shift_hits(self.ctx.hits, x0, y0)
            else:
                self._shift_hits(self.ctx.hits, x0, y0)
        return canvas

    def _render_desktop(self, w, h) -> Canvas:
        theme = self.theme
        name = self.settings.get("theme", "wallpaper")
        light = self.settings.get("theme", "mode") == "light"
        canvas = Canvas.create(w, h)
        key = (name, w, h, light)
        if self._wallpaper_key != key or self._wallpaper_cache is None:
            self._wallpaper_cache = wallpaper.render(name, w, h, light)
            self._wallpaper_key = key
        canvas.paste(self._wallpaper_cache, (0, 0))
        self._render_desktop_hints(canvas, w, h)
        return canvas

    def _render_desktop_hints(self, canvas, w, h):
        """Приветственный блок на пустом столе (только без окон)."""
        theme = self.theme
        state = self.state
        if state.windows:
            return
        panel_h = theme.metric("panel_height")
        top = panel_h + 48
        cx = w / 2
        canvas.soft_shadow((cx - 190, top - 6, cx + 190, top + 150), 24,
                           (0, 0, 0, 90 if theme.mode == "dark" else 40), 24, 10)
        card = (cx - 200, top, cx + 200, top + 156)
        canvas.glass(card, theme, 24)
        canvas.icon("logo", cx - 150, top + 28, 40, theme.color("accent"), 2.2)
        canvas.text((cx - 96, top + 26), "LDE", 26, theme.color("text"), bold=True)
        canvas.text((cx - 96, top + 58), "Light Desktop Environment",
                    theme.metric("font_small") + 1, theme.color("text_dim"))
        hint = "Super — меню приложений" if state.compositor_connected else \
            "Sway не подключён — запустите оболочку внутри сеанса Sway"
        canvas.text((cx, top + 96), hint, theme.metric("font_ui"),
                    theme.color("text") if state.compositor_connected else theme.color("warn"),
                    anchor="mm")
        second = "Alt+Tab — переключение окон · клик по часам — календарь" \
            if state.compositor_connected else "Интерфейс работает, команды окон недоступны"
        canvas.text((cx, top + 122), second, theme.metric("font_small"),
                    theme.color("text_faint"), anchor="mm")

    def render_frame(self, width=None, height=None) -> Canvas:
        """Полный кадр экрана (для скриншотов и локального превью)."""
        if width or height:
            self.resize(width or self.width, height or self.height)
        frame = Canvas.create(self.width, self.height)
        for surface in self.surfaces():
            if surface.key == "desktop":
                frame.paste(self._render_desktop(self.width, self.height).image, (0, 0))
                continue
            canvas = self.render_surface(surface.key, surface.box)
            frame.paste(canvas.image, (surface.box[0], surface.box[1]))
        return frame

    # --- ввод -------------------------------------------------------------
    def _all_hits(self):
        hits = []
        for surface in self.surfaces():
            if not surface.interactive:
                continue
            # Перерисовка нужна, чтобы собрать зоны нажатий актуального кадра.
            self.render_surface(surface.key, surface.box)
            hits.extend(self.ctx.hits.hits)
        return hits

    def pointer_move(self, x, y):
        layer_hits = _HitList(self._all_hits())
        hit = layer_hits.hit_at(x, y)
        key = f"{hit.action}:{hit.data}" if hit else None
        changed = key != self.state.hover
        self.state.pointer = (x, y)
        self.state.hover = key
        # Наведение на строку меню сразу делает её текущим выбором клавиатуры.
        if hit is not None and hit.action == "menu.row" and isinstance(hit.data, int):
            if self.state.menu_index != hit.data:
                self.state.menu_index = hit.data
                changed = True
        # Наведение на карту поясов подсвечивает страну под курсором.
        if hit is not None and hit.action == "timezone.map":
            if self.ctx.dispatch("timezone.hover", hit.data):
                changed = True
        if self.ctx.drag:
            self.ctx.drag = None if not self.ctx.drag else self.ctx.drag
        return changed or bool(self.ctx.drag)

    def pointer_press(self, x, y, button=0):
        # Клик без предварительного движения мыши тоже должен знать координату:
        # карта поясов переводит точку нажатия в страну.
        self.state.pointer = (x, y)
        self._current_hits = self._all_hits()
        previous_layer = self.ctx.hits
        self.ctx.hits = _HitList(self._current_hits)
        try:
            changed = self.ctx.click(x, y)
        finally:
            self.ctx.hits = previous_layer
        self.state.hover = None
        return changed

    def pointer_drag(self, x, y):
        self.ctx.drag_to(x, y)
        return True

    def pointer_release(self):
        self.ctx.release()

    def key(self, name, text=""):
        if name == "SUPER" and not self.settings.get("behavior", "super_opens_menu"):
            return False
        handled = self.ctx.key(name, text)
        if self.ctx.quit_requested:
            return "quit"
        return handled

    def tick(self, now=None):
        changed = self.state.tick(now)
        updater = getattr(self.actions, "updater", None)
        if updater is not None:
            changed = updater.refresh() or changed
        return changed

    def refresh_indicators(self):
        self.actions.refresh_readings()
        self.state.indicators = self.actions.indicators()

    def last_result(self):
        return self.ctx.last_result

    # --- вспомогательное ---------------------------------------------------
    @staticmethod
    def _shift_hits(layer, dx, dy):
        for hit in layer.hits:
            hit.x0 += dx
            hit.x1 += dx
            hit.y0 += dy
            hit.y1 += dy


class _HitList:
    """Совместимый с HitLayer контейнер готовых зон."""

    def __init__(self, hits):
        self.hits = list(hits)

    def hit_at(self, x, y):
        for hit in reversed(self.hits):
            if hit.contains(x, y):
                return hit
        return None

    def clear(self):
        self.hits.clear()

    def add(self, box, action, data=None, cursor="pointer"):
        from lde.render.widgets import Hit

        hit = Hit(box, action, data, cursor)
        self.hits.append(hit)
        return hit
