"""Контекст отрисовки и диспетчеризация действий интерфейса.

Панели получают ``Context`` и вызывают ``ctx.hit(...)`` для каждой активной
зоны. Нажатие мыши или клавиша превращается в ``ctx.dispatch(action, data)``.
Это единственное место, где id действия сопоставляется с эффектом, поэтому
тесты могут отправить клик по координате и проверить результат.
"""

from __future__ import annotations

from dataclasses import dataclass

from lde.i18n import country_name, translate
from lde.render.widgets import HitLayer


class Context:
    def __init__(self, settings, state, actions, apps, theme):
        self.settings = settings
        self.state = state
        self.actions = actions
        self.apps = apps
        self.theme = theme
        self.hits = HitLayer()
        self.on_change = None          # вызывается, если состояние изменилось
        self.last_result = None
        self.quit_requested = False
        self.active_hit = None
        self.drag = None               # {"action":..., "box":...} для ползунков

    # --- регистрация зон ------------------------------------------------
    def hit(self, box, action, data=None, cursor="pointer", hits=None):
        layer = hits if hits is not None else self.hits
        return layer.add(box, action, data, cursor)

    def begin_frame(self) -> None:
        self.hits.clear()

    def hovered(self, hit) -> bool:
        return self.state.hover is not None and self.state.hover == hit

    def hit_id(self, hit) -> str:
        return f"{hit.action}:{hit.data}"

    # --- события мыши ---------------------------------------------------
    def pointer_move(self, x: int, y: int) -> bool:
        self.state.pointer = (x, y)
        hit = self.hits.hit_at(x, y)
        key = self.hit_id(hit) if hit else None
        changed = key != self.state.hover
        self.state.hover = key
        if self.drag and self.drag.get("action") == "slider.set":
            self._drag_to(x)
        return changed

    def click(self, x: int, y: int) -> bool:
        hit = self.hits.hit_at(x, y)
        if hit is None:
            # Клик вне интерактивных зон закрывает открытые всплывающие панели.
            if self.state.overlay and self.state.overlay != "switcher":
                self.state.close_overlay()
                return True
            return False
        self.state.hover = self.hit_id(hit)
        if hit.action == "slider.set":
            self._drag_to(x)
            self.drag = {"action": "slider.set", "data": hit.data, "box": hit.box}
            return True
        return self.dispatch(hit.action, hit.data)

    def drag_to(self, x: int, y: int) -> bool:
        if self.drag and self.drag.get("action") == "slider.set":
            self._drag_to(x)
            return True
        return False

    def release(self) -> None:
        self.drag = None

    def _drag_to(self, x: int) -> None:
        drag = self.drag or {}
        box = drag.get("box")
        if not box:
            return
        x0, _y0, x1, _y1 = box
        ratio = 0.0 if x1 <= x0 else (x - x0) / (x1 - x0)
        ratio = max(0.0, min(1.0, ratio))
        self.dispatch("slider.set", {"target": drag.get("data"), "ratio": ratio})

    # --- диспетчеризация ------------------------------------------------
    def dispatch(self, action: str, data=None) -> bool:
        handler = getattr(self, "_do_" + action.replace(".", "_"), None)
        if handler is None:
            self.last_result = ("error", f"действие {action} не поддерживается")
            return False
        result = handler(data)
        if result is None:
            result = True
        if isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], bool):
            result = result[0]
        if result:
            if self.on_change:
                self.on_change()
        return bool(result)

    def _report(self, result) -> bool:
        """Показывает сообщение действия в toast и возвращает успех."""
        message = getattr(result, "message", "") or ""
        ok = getattr(result, "ok", True)
        if message:
            self.state.toast(message, 3.0 if ok else 5.0)
        self.last_result = ("ok" if ok else "error", message)
        return ok

    # --- действия панели ------------------------------------------------
    def _do_menu_toggle(self, data=None):
        if self.state.overlay != "appmenu" and hasattr(self.apps, "reload"):
            self.apps.reload()
        self.state.toggle_overlay("appmenu")
        return True

    def _do_menu_close(self, data=None):
        self.state.close_overlay()
        return True

    def _do_overlay_close(self, data=None):
        self.state.close_overlay()
        return True

    def _do_quick_toggle(self, data=None):
        self.state.toggle_overlay("quick")
        self.actions.refresh_readings()
        return True

    def _do_calendar_toggle(self, data=None):
        self.state.toggle_overlay("calendar")
        return True

    def _do_network_toggle(self, data=None):
        return self._report(self.actions.open_network_settings())

    def _do_ws_focus(self, number):
        return self._report(self.actions.focus_workspace(int(number)))

    def _do_win_focus(self, con_id):
        return self._report(self.actions.focus_window(con_id))

    def _do_win_close(self, con_id):
        return self._report(self.actions.close_window(con_id))

    def _do_win_minimize(self, con_id):
        return self._report(self.actions.minimize_window(con_id))

    def _do_win_maximize(self, con_id):
        return self._report(self.actions.maximize_window(con_id))

    def _do_settings_open(self, data=None):
        self.state.open_overlay("settings")
        return True

    def _do_settings_tab(self, section):
        self.state.settings_section = section
        self.state.settings_scroll = 0
        return True

    def _do_settings_scroll(self, delta):
        self.state.settings_scroll = max(0, self.state.settings_scroll + int(delta))
        return True

    def _do_settings_close(self, data=None):
        self.state.close_overlay()
        return True

    def _do_update_check(self, data=None):
        return self._report(self.actions.check_system_updates())

    def _do_update_install(self, data=None):
        return self._report(self.actions.install_system_update())

    # --- магазин приложений ---------------------------------------------
    def _do_store_toggle(self, data=None):
        if self.state.overlay == "store":
            self.state.close_overlay()
        else:
            self.state.open_overlay("store")
        return True

    def _do_timezone_toggle(self, data=None):
        if self.state.overlay == "timezone":
            self.state.close_overlay()
        else:
            self._focus_current_zone()
            self.state.open_overlay("timezone")
            self.actions.refresh_readings()
        return True

    def _focus_current_zone(self) -> None:
        """Подсветка страны текущего пояса — чтобы карта и список совпадали."""
        from lde.system.timezones import ZoneIndex

        zone = self.settings.get("behavior", "timezone")
        entry = ZoneIndex().get(zone)
        if entry is None:
            return
        self.state.timezone_country = entry.cc
        self.state.timezone_group = entry.region
        self.state.timezone_hover_country = None
        names = [item.zone for item in ZoneIndex().by_country(entry.cc)]
        self.state.timezone_scroll = names.index(zone) if zone in names else 0

    def _do_timezone_open(self, data=None):
        self._focus_current_zone()
        self.state.open_overlay("timezone")
        return True

    def _do_timezone_close(self, data=None):
        self.state.close_overlay()
        return True

    def _do_timezone_map(self, data=None):
        """Клик по карте: точка → страна → её зоны в списке."""
        from lde.render import map as map_render
        from lde.system.timezones import ZoneIndex

        box = data if isinstance(data, (tuple, list)) and len(data) == 4 else None
        if box is None:
            return False
        x, y = self.state.pointer
        lon, lat = map_render.unproject(x, y, box)
        index = ZoneIndex()
        country = index.country_at(lon, lat)
        if not country:
            self.state.toast("Здесь нет страны — выберите точку на суше", 3.0)
            return False
        self.state.timezone_country = country
        self.state.timezone_query = ""
        zones = index.by_country(country)
        # Если пояс LDE в этой стране — список сразу прокручен к нему.
        current = self.settings.get("behavior", "timezone")
        names = [zone.zone for zone in zones]
        self.state.timezone_scroll = names.index(current) if current in names else 0
        self.state.toast(f"{country_name(country)}: зон — {len(zones)}", 2.5)
        return True

    def _do_timezone_hover(self, data=None):
        """Наведение на карту подсвечивает страну — без клика."""
        from lde.render import map as map_render
        from lde.system.timezones import ZoneIndex

        box = data if isinstance(data, (tuple, list)) and len(data) == 4 else None
        if box is None:
            return False
        x, y = self.state.pointer
        lon, lat = map_render.unproject(x, y, box)
        country = ZoneIndex().country_at(lon, lat)
        changed = country != self.state.timezone_hover_country
        self.state.timezone_hover_country = country
        return changed

    def _do_timezone_pick(self, zone):
        """Выбор зоны в списке: сохраняется сразу, система — по кнопке."""
        from lde.system import timezones as tz_mod

        if not tz_mod.validate_zone(zone):
            self.state.toast(f"Неизвестный пояс: {zone}", 4.0)
            return False
        self.settings.set("behavior", "timezone", zone)
        self.settings.set("behavior", "timezone_applied", False)
        self.settings.set("behavior", "first_run", False)
        entry = tz_mod.ZoneIndex().get(zone)
        if entry:
            self.state.timezone_country = entry.cc
        local = tz_mod.zone_time(zone)
        clock = local.strftime("%H:%M") if local else "—"
        self.state.toast(f"{zone}: {clock}, {tz_mod.utc_offset_text(zone)}", 3.0)
        return True

    def _do_timezone_apply(self, data=None):
        zone = self.settings.get("behavior", "timezone")
        return self._report(self.actions.apply_timezone(zone))

    def _do_timezone_apply_blocked(self, reason):
        self.state.toast(f"Применение ко всей системе: {reason}", 5.0)
        return False

    def _do_timezone_done(self, data=None):
        self.settings.set("behavior", "first_run", False)
        self.state.close_overlay()
        return True

    def _do_timezone_scroll(self, delta):
        self.state.timezone_scroll = max(0, self.state.timezone_scroll + int(delta))
        return True

    def _do_store_open(self, data=None):
        self.state.open_overlay("store")
        return True

    def _do_store_close(self, data=None):
        self.state.close_overlay()
        return True

    def _do_store_category(self, category):
        self.state.store_category = category
        self.state.store_scroll = 0
        return True

    def _do_store_source(self, source):
        if source not in ("all", "apk", "flatpak"):
            return False
        self.state.store_source = source
        self.state.store_category = "Все"
        self.state.store_scroll = 0
        self.state.store_rows = self.state.store.search(
            self.state.store_query, self.state.store_category, source)
        return True

    def _do_store_scroll(self, delta):
        self.state.store_scroll = max(0, self.state.store_scroll + int(delta))
        return True

    def _do_store_card(self, app_id):
        """Клик по карточке — либо установка, либо запуск установленного."""
        store = self.state.store
        if store.is_installed(app_id):
            return self._do_store_launch(app_id)
        return self._do_store_install(app_id)

    def _do_store_install(self, app_id):
        ok, reason = self.state.store.install(app_id)
        if not ok:
            self.state.toast(f"Установка: {reason}", 5.0)
            return False
        self.state.toast("Установка запущена — статус виден в карточке", 4.0)
        return True

    def _do_store_remove(self, app_id):
        ok, reason = self.state.store.remove(app_id)
        if not ok:
            self.state.toast(f"Удаление: {reason}", 4.5)
            return False
        self.state.toast("Удаление запущено", 4.0)
        return True

    def _do_store_launch(self, app_id):
        ok, message = self.state.store.launch(
            app_id, env=self.actions.launch_env())
        if not ok:
            self.state.toast(message, 4.5)
            return False
        if message:
            self.state.toast(message, 3.0)
        self.state.close_overlay()
        return True

    def _do_menu_open(self, data=None):
        if hasattr(self.apps, "reload"):
            self.apps.reload()
        self.state.open_overlay("appmenu")
        return True

    def _do_volume_up(self, data=None):
        level = (self.actions.volume.value or 0) + 5
        return self._report(self.actions.set_volume(min(150, level)))

    def _do_volume_down(self, data=None):
        level = (self.actions.volume.value or 0) - 5
        return self._report(self.actions.set_volume(max(0, level)))

    def _do_brightness_up(self, data=None):
        level = (self.actions.brightness.value or 0) + 10
        return self._report(self.actions.set_brightness(min(100, level)))

    def _do_brightness_down(self, data=None):
        level = (self.actions.brightness.value or 0) - 10
        return self._report(self.actions.set_brightness(max(1, level)))

    def _do_workspace_next(self, data=None):
        return self._report(self.actions.focus_workspace(
            min(8, (self.state.current_workspace or 1) + 1)))

    def _do_workspace_previous(self, data=None):
        return self._report(self.actions.focus_workspace(
            max(1, (self.state.current_workspace or 1) - 1)))

    def _do_escape(self, data=None):
        if self.state.overlay:
            self.state.close_overlay()
            return True
        return False

    def _do_theme_cycle(self, data=None):
        return self._report(self.actions.cycle_theme())

    def _do_theme_mode(self, mode):
        return self._report(self.actions.set_setting("theme", "mode", mode))

    def _do_theme_accent(self, accent):
        return self._report(self.actions.set_accent(accent))

    def _do_theme_wallpaper(self, wallpaper):
        return self._report(self.actions.set_wallpaper(wallpaper))

    def _do_theme_scale(self, scale):
        return self._report(self.actions.set_scale(float(scale)))

    def _do_panel_position(self, position):
        return self._report(self.actions.set_setting("panel", "position", position))

    def _do_setting_toggle(self, key):
        section, _, name = str(key).partition(".")
        current = self.settings.get(section, name)
        return self._report(self.actions.set_setting(section, name, not bool(current)))

    def _do_setting_set(self, payload):
        section, name, value = payload
        return self._report(self.actions.set_setting(section, name, value))

    def _do_slider_set(self, payload):
        if not isinstance(payload, dict):
            return False
        target = payload.get("target")
        ratio = float(payload.get("ratio", 0.0))
        if target == "volume":
            return self._report(self.actions.set_volume(int(round(ratio * 100))))
        if target == "brightness":
            if not self.actions.brightness.available:
                self.state.toast("Управление подсветкой недоступно", 4.0)
                return False
            return self._report(self.actions.set_brightness(int(round(ratio * 100))))
        if target == "scale":
            return self._report(self.actions.set_scale(0.75 + ratio * 1.0))
        return False

    def _do_slider_unavailable(self, data):
        target, detail = data if isinstance(data, tuple) else (data, "")
        name = translate({"volume": "Громкость", "brightness": "Яркость"}.get(target, target))
        message = f"{name}: {translate('недоступно')}"
        if detail:
            message += f" ({translate(detail)})"
        self.state.toast(message, 4.5)
        return False

    def _do_volume_toggle(self, data=None):
        """Клик по индикатору звука: открывает быстрые настройки к звуку."""
        self.actions.refresh_readings()
        self.state.toggle_overlay("quick")
        return True

    def _do_power_unsupported(self, data):
        """Кнопка действия питания, для которого нет команды в системе."""
        action = str(data[0]) if isinstance(data, (tuple, list)) and data else str(data)
        fallback_label = data[1] if isinstance(data, (tuple, list)) and len(data) >= 2 else ""
        label = {
            "logout": "Выйти", "reboot": "Перезагрузить",
            "shutdown": "Выключить", "lock": "Заблокировать",
        }.get(action, fallback_label)
        hint = {
            "logout": "swaymsg не найден",
            "reboot": "loginctl/reboot недоступны",
            "shutdown": "loginctl/poweroff недоступны",
            "lock": "swaylock не установлен",
        }.get(action, "команда не установлена")
        self.state.toast(f"{translate(label or 'Действие')}: {translate(hint)}", 5.0)
        return False

    def _do_volume_mute(self, data=None):
        muted = "выключен" not in (self.actions.volume.detail or "")
        return self._report(self.actions.set_muted(muted))

    def _do_app_launch(self, app_id):
        self.state.close_overlay()
        return self._report(self.actions.launch(app_id))

    def _do_menu_row(self, index):
        rows = self.state.menu_rows
        if not isinstance(index, int) or index >= len(rows):
            return False
        row = rows[index]
        if row.get("kind") == "action":
            return self.dispatch(row["action"], row.get("data"))
        app = row.get("app")
        if app is not None:
            return self._do_app_launch(app.app_id)
        return False

    def _do_menu_category(self, category):
        self.state.menu_category = category
        self.state.menu_index = 0
        self.state.menu_scroll = 0
        return True

    def _do_menu_mode(self, mode):
        self.state.menu_mode = mode
        self.state.menu_index = 0
        self.state.menu_scroll = 0
        return True

    def _do_menu_scroll(self, delta):
        self.state.menu_scroll = max(0, self.state.menu_scroll + int(delta))
        return True

    def _do_menu_run(self, data=None):
        text = self.state.menu_query.strip()
        if not text:
            self.state.toast("Введите команду", 3.0)
            return False
        result = self.actions.launch_exec(text)
        if result.ok:
            self.state.close_overlay()
        return self._report(result)

    def _do_switcher_next(self, data=None):
        if not self.state.windows:
            return False
        if self.state.overlay != "switcher":
            self.state.open_overlay("switcher")
        else:
            self.state.switcher_move(1)
        return True

    def _do_switcher_previous(self, data=None):
        if self.state.overlay != "switcher":
            self.state.open_overlay("switcher")
            return True
        self.state.switcher_move(-1)
        return True

    def _do_switcher_commit(self, data=None):
        if self.state.overlay != "switcher" or not self.state.windows:
            return False
        window = self.state.windows[self.state.switcher_index]
        return self._do_switcher_pick(window["id"])

    def _do_switcher_pick(self, con_id):
        self.state.close_overlay()
        return self._report(self.actions.focus_window(con_id))

    def _do_power(self, action):
        if action == "shutdown":
            self.state.goodbye_elapsed_seconds = self.state.session_elapsed_seconds()
            self.state.open_overlay("goodbye")
            return True
        self.state.close_overlay()
        result = self.actions.power(action)
        if not result.ok:
            self.state.toast(result.message, 5.0)
        return result.ok

    def _do_goodbye_stay(self, data=None):
        self.state.close_overlay()
        self.state.toast("Ура! Ещё немного побудем вместе.", 3.5)
        return True

    def _do_goodbye_confirm(self, data=None):
        result = self.actions.power("shutdown")
        if not result.ok:
            self.state.toast(result.message, 5.0)
            self.last_result = ("error", result.message)
            # Диалог остаётся открытым: можно исправить причину и повторить.
            return True
        self.state.close_overlay()
        self.last_result = ("ok", result.message)
        return True

    def _do_installer_open(self, data=None):
        self.state.close_overlay()
        return self._report(self.actions.open_installer())

    def _do_shell_restart(self, data=None):
        return False

    def _do_screenshot(self, data=None):
        return self._report(self.actions.screenshot())

    def _do_calendar_prev(self, data=None):
        self.state.calendar_shift(-1)
        return True

    def _do_calendar_next(self, data=None):
        self.state.calendar_shift(1)
        return True

    def _do_calendar_today(self, data=None):
        self.state.calendar_today()
        return True

    def _do_noop(self, data=None):
        return False

    def _do_quit(self, data=None):
        self.quit_requested = True
        return True

    # --- клавиатура -----------------------------------------------------
    def key(self, name: str, text: str = "") -> bool:
        """Обрабатывает клавишу. Возвращает True, если событие поглощено."""
        state = self.state
        if name in ("ESC",):
            if state.overlay:
                state.close_overlay()
                return True
            return False
        if name in ("SUPER", "MENU"):
            state.toggle_overlay("appmenu")
            return True
        if name == "ALT_TAB":
            if not state.windows:
                return False
            if state.overlay != "switcher":
                state.open_overlay("switcher")
            else:
                state.switcher_move(1)
            return True
        if name == "ALT_SHIFT_TAB":
            if state.overlay == "switcher":
                state.switcher_move(-1)
            return True
        if name == "POWER":
            state.toggle_overlay("quick")
            return True
        if state.overlay == "appmenu":
            return self._menu_key(name, text)
        if state.overlay == "store":
            return self._store_key(name, text)
        if state.overlay == "timezone":
            return self._timezone_key(name, text)
        if state.overlay in ("quick", "calendar", "settings"):
            if name == "TAB":
                self._cycle_settings_section(1)
                return True
            if name == "SHIFT_TAB":
                self._cycle_settings_section(-1)
                return True
            return False
        if state.overlay == "switcher":
            if name == "ENTER":
                if state.windows:
                    window = state.windows[state.switcher_index]
                    return self._do_switcher_pick(window["id"])
                return False
            return False
        return False

    def _cycle_settings_section(self, direction: int) -> None:
        sections = ["theme", "panel", "behavior", "system"]
        try:
            index = sections.index(self.state.settings_section)
        except ValueError:
            index = 0
        self.state.settings_section = sections[(index + direction) % len(sections)]

    def _store_key(self, name: str, text: str) -> bool:
        """Поиск в магазине: печать, Backspace, стрелки для прокрутки."""
        state = self.state
        if name == "UP":
            state.store_scroll = max(0, state.store_scroll - 1)
            return True
        if name == "DOWN":
            state.store_scroll += 1
            return True
        if name == "BACKSPACE":
            state.store_query = state.store_query[:-1]
            state.store_scroll = 0
            return True
        if text:
            state.store_query += text
            state.store_scroll = 0
            return True
        return False

    def _timezone_key(self, name: str, text: str) -> bool:
        """Поиск пояса с клавиатуры + стрелки для прокрутки списка."""
        state = self.state
        if name == "UP":
            state.timezone_scroll = max(0, state.timezone_scroll - 1)
            return True
        if name == "DOWN":
            state.timezone_scroll += 1
            return True
        if name == "BACKSPACE":
            state.timezone_query = state.timezone_query[:-1]
            state.timezone_scroll = 0
            return True
        if name == "ENTER":
            rows = state.timezone_rows
            if not rows:
                return False
            index = min(state.timezone_scroll, len(rows) - 1)
            return self._do_timezone_pick(rows[max(0, index)])
        if text:
            state.timezone_query += text
            state.timezone_country = None
            state.timezone_scroll = 0
            return True
        return False

    def _menu_key(self, name: str, text: str) -> bool:
        state = self.state
        if name in ("UP", "DOWN"):
            rows = state.menu_rows
            if state.menu_mode == "run":
                return True
            state.menu_move(-1 if name == "UP" else 1, len(rows))
            return True
        if name == "ENTER":
            if state.menu_mode == "run":
                return self._do_menu_run()
            return self._do_menu_row(state.menu_index)
        if name == "BACKSPACE":
            state.menu_query = state.menu_query[:-1]
            state.menu_index = 0
            state.menu_scroll = 0
            return True
        if name == "TAB":
            state.menu_mode = "run" if state.menu_mode == "apps" else "apps"
            state.menu_index = 0
            return True
        if text:
            state.menu_query += text
            state.menu_index = 0
            state.menu_scroll = 0
            return True
        return False
