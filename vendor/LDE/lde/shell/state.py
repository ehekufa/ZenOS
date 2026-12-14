"""Состояние рабочего стола LDE.

Здесь нет отрисовки: только данные, которые видят панели, и обработка
логики (какая панель открыта, как двигается выбор в меню). Такты времени
и события композитора вызывают методы ``tick``/``sync_*``.
"""

from __future__ import annotations

import datetime as _dt
import time as _time

from lde.render.widgets import HitLayer


class State:
    def __init__(self):
        self.width = 1280
        self.height = 720
        self.scale = 1.0
        # Таймер локального сеанса нужен только для сценарного прощания; история
        # не сохраняется и после перезапуска оболочки начинается заново.
        self.session_started_at = _time.monotonic()
        self.goodbye_elapsed_seconds = 0

        # Панели: какая из всплывающих открыта.
        self.overlay: str | None = None  # None|appmenu|switcher|quick|calendar|settings|goodbye
        self.hover = None                 # id зоны нажатия под курсором
        self.pointer = (0, 0)

        # Данные композитора.
        self.windows: list[dict] = []
        self.workspaces: list[dict] = []
        self.current_workspace = 1
        self.compositor_connected = False
        self.compositor_error = ""

        # Меню приложений.
        self.menu_query = ""
        self.menu_mode = "apps"          # apps|run
        self.menu_category = "Все"
        self.menu_index = 0
        self.menu_scroll = 0

        # Переключатель окон.
        self.switcher_index = 0

        # Календарь.
        today = _dt.date.today()
        self.calendar_year = today.year
        self.calendar_month = today.month

        # Настройки: раздел и фокус.
        self.settings_section = "theme"
        self.settings_scroll = 0

        # Часовые пояса: поиск, группа стран, прокрутка, выбранный континент.
        self.timezone_query = ""
        self.timezone_group = "Европа"
        self.timezone_country = None      # подсвеченная страна на карте
        self.timezone_hover_country = None
        self.timezone_scroll = 0
        self.timezone_rows: list = []     # [(zone_str, y0, y1), …]

        # Магазин приложений: запрос, категория, прокрутка, строки кадра.
        from lde.system.store import PackageStore

        self.store = PackageStore()
        self.store_query = ""
        self.store_category = "Все"
        self.store_source = "all"
        self.store_scroll = 0
        self.store_rows: list = []

        # Короткие сообщения (toast).
        self.toast_text = ""
        self.toast_until = 0.0

        # Цифровые индикаторы (обновляются в Actions и прокидываются сюда).
        self.indicators: dict = {}
        self.now = _dt.datetime.now()

        # Слои зон нажатий по панелям.
        self.hits = HitLayer()
        self.panel_hits = HitLayer()
        self.overlay_hits = HitLayer()

        # Меню прокрутки/кэш раскладки списка приложений.
        self.menu_rows: list[dict] = []
        self.settings_rows: list[dict] = []

    # --- время -----------------------------------------------------------
    def tick(self, now: _dt.datetime | None = None) -> bool:
        """Возвращает True, если данные, видимые в UI, изменились."""
        previous = self.now
        self.now = now or _dt.datetime.now()
        changed = (previous.minute != self.now.minute
                   or previous.hour != self.now.hour
                   or previous.day != self.now.day)
        if self.toast_text and self.toast_until and \
                self.now.timestamp() > self.toast_until:
            self.toast_text = ""
            changed = True
        return changed

    def toast(self, text: str, seconds: float = 3.0) -> None:
        self.toast_text = text or ""
        self.toast_until = (self.now.timestamp() + seconds) if text else 0.0

    def session_elapsed_seconds(self) -> int:
        """Время работы текущего процесса LDE без записи в настройки."""
        return max(0, int(_time.monotonic() - self.session_started_at))

    # --- окна ------------------------------------------------------------
    def set_windows(self, windows, workspaces=None) -> None:
        self.windows = list(windows or [])
        if workspaces is not None:
            self.workspaces = list(workspaces)
            for workspace in self.workspaces:
                if workspace.get("focused"):
                    self.current_workspace = workspace.get("num")
        if self.switcher_index >= len(self.windows):
            self.switcher_index = max(0, len(self.windows) - 1)

    def focused_window(self):
        for window in self.windows:
            if window.get("focused"):
                return window
        return None

    @property
    def active_title(self) -> str:
        window = self.focused_window()
        return window.get("title", "") if window else ""

    # --- меню приложений -------------------------------------------------
    def open_overlay(self, name: str) -> None:
        self.overlay = name
        if name == "store":
            self.store.refresh_installed()
            self.store_scroll = 0
            self.store_rows = self.store.search(
                self.store_query, self.store_category, self.store_source)
        elif name == "timezone":
            self.timezone_query = ""
            self.timezone_hover_country = None
            self.timezone_scroll = 0
            self.timezone_rows = []
        elif name == "appmenu":
            self.menu_query = ""
            self.menu_mode = "apps"
            self.menu_index = 0
            self.menu_scroll = 0
        elif name == "switcher":
            self.switcher_index = 0
            # Первый элемент — предыдущее окно, как в привычном Alt+Tab.
            focused = self.focused_window()
            if focused and len(self.windows) > 1:
                self.switcher_index = 1 if len(self.windows) > 1 else 0

    def close_overlay(self) -> None:
        self.overlay = None
        self.menu_query = ""

    def toggle_overlay(self, name: str) -> None:
        if self.overlay == name:
            self.close_overlay()
        else:
            self.open_overlay(name)

    def menu_move(self, delta: int, row_count: int) -> None:
        if row_count <= 0:
            return
        self.menu_index = (self.menu_index + delta) % row_count

    def menu_ensure_visible(self, visible_rows: int) -> None:
        if self.menu_index < self.menu_scroll:
            self.menu_scroll = self.menu_index
        elif self.menu_index >= self.menu_scroll + max(1, visible_rows):
            self.menu_scroll = self.menu_index - max(1, visible_rows) + 1

    def store_ensure_visible(self, visible_rows: int, total: int) -> None:
        """Держит прокрутку магазина в пределах списка (карточки одного размера)."""
        visible_rows = max(1, visible_rows)
        max_scroll = max(0, total - visible_rows)
        self.store_scroll = max(0, min(self.store_scroll, max_scroll))

    def switcher_move(self, delta: int) -> None:
        if not self.windows:
            self.switcher_index = 0
            return
        self.switcher_index = (self.switcher_index + delta) % len(self.windows)

    # --- календарь -------------------------------------------------------
    def calendar_shift(self, months: int) -> None:
        month = self.calendar_month + months
        year = self.calendar_year
        while month < 1:
            month += 12
            year -= 1
        while month > 12:
            month -= 12
            year += 1
        self.calendar_year = year
        self.calendar_month = month

    def calendar_today(self) -> None:
        today = _dt.date.today()
        self.calendar_year = today.year
        self.calendar_month = today.month

    # --- производные -----------------------------------------------------
    def is_connected(self) -> bool:
        return self.compositor_connected
