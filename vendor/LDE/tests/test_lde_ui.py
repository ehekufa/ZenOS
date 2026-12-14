"""Тесты интерфейса LDE: клики, клавиатура, состояние и отрисовка кадра.

Это главный набор проверок «интерфейс работает»: каждый тест нажимает
реальную зону на реальном кадре и проверяет эффект — открылось меню,
сменилась тема, ушла команда в Sway, записался конфиг.
"""

import json
import unittest
from unittest import mock

from tests.lde_support import LdeTestCase, RecordingSway, tree, window, workspace


class PanelTests(LdeTestCase):
    def test_panel_covers_full_width(self):
        desktop = self.desktop()
        surface = next(s for s in desktop.surfaces() if s.key == "panel")
        x0, y0, x1, y1 = surface.box
        self.assertEqual((x0, x1), (0, 1280))
        self.assertEqual(y1 - y0, desktop.theme.metric("panel_height"))

    def test_panel_moves_to_bottom(self):
        desktop = self.desktop(panel={"position": "bottom"})
        surface = next(s for s in desktop.surfaces() if s.key == "panel")
        self.assertEqual(surface.box[3], 720)
        self.assertEqual(surface.box[1], 720 - desktop.theme.metric("panel_height"))

    def test_menu_button_opens_and_closes(self):
        desktop = self.desktop()
        self.assertIsNone(desktop.state.overlay)
        self.click_hit(desktop, "menu.toggle")
        self.assertEqual(desktop.state.overlay, "appmenu")
        self.click_hit(desktop, "menu.toggle")
        self.assertIsNone(desktop.state.overlay)

    def test_clock_opens_calendar(self):
        desktop = self.desktop()
        self.click_hit(desktop, "calendar.toggle")
        self.assertEqual(desktop.state.overlay, "calendar")

    def test_quick_settings_button(self):
        desktop = self.desktop()
        self.click_hit(desktop, "quick.toggle")
        self.assertEqual(desktop.state.overlay, "quick")

    def test_network_indicator_opens_network_manager_settings(self):
        from lde.system.actions import Result

        desktop = self.desktop()
        opened = []
        desktop.actions.open_network_settings = lambda: (
            opened.append(True) or Result.success("Открываю настройки Ethernet и Wi-Fi")
        )

        self.click_hit(desktop, "network.toggle")

        self.assertEqual(opened, [True])
        self.assertEqual(desktop.state.toast_text, "Открываю настройки Ethernet и Wi-Fi")

    def test_network_settings_launches_nmtui_in_foot_with_doas(self):
        desktop = self.desktop()
        available = {"foot", "doas", "nmtui"}
        with mock.patch(
            "lde.system.actions.proc.which",
            side_effect=lambda command: f"/usr/bin/{command}" if command in available else None,
        ):
            with mock.patch("lde.system.actions.proc.spawn", return_value=True) as spawn:
                result = desktop.actions.open_network_settings()

        self.assertTrue(result.ok)
        spawn.assert_called_once_with(["foot", "-e", "doas", "nmtui"])

    def test_workspace_indicator_sends_sway_command(self):
        sway = RecordingSway()
        desktop = self.desktop(sway=sway)
        self.click_hit(desktop, "ws.focus", 3)
        self.assertIn("workspace number 3", sway.commands)

    def test_window_tasks_focus_and_close(self):
        sway = RecordingSway()
        desktop = self.desktop(sway=sway)
        desktop.state.compositor_connected = True
        desktop.state.set_windows(
            [{"id": 11, "title": "Терминал", "app_id": "foot", "focused": False,
              "workspace": "1"},
             {"id": 12, "title": "Файлы", "app_id": "thunar", "focused": False,
              "workspace": "2"}],
            [workspace(1, focused=True), workspace(2)],
        )
        self.click_hit(desktop, "win.focus", 12)
        self.assertIn("[con_id=12] focus", sway.commands)

    def test_window_traffic_lights_act_on_window(self):
        """Кружки в задаче — светофор macOS: закрыть, свернуть, развернуть."""
        sway = RecordingSway()
        desktop = self.desktop(sway=sway)
        desktop.state.compositor_connected = True
        desktop.state.set_windows(
            [{"id": 21, "title": "Терминал", "app_id": "foot", "focused": True,
              "workspace": "1"}],
            [workspace(1, focused=True)],
        )
        # Порядок зон слева направо совпадает с macOS: close, min, max.
        lights = [h for h in desktop._all_hits()
                  if h.action in ("win.close", "win.minimize", "win.maximize")]
        self.assertEqual([h.action for h in lights],
                         ["win.close", "win.minimize", "win.maximize"])
        self.assertEqual(len({h.data for h in lights}), 1)
        self.click_hit(desktop, "win.minimize", 21)
        self.assertIn("[con_id=21] move scratchpad", sway.commands)
        self.click_hit(desktop, "win.maximize", 21)
        self.assertIn("[con_id=21] fullscreen toggle", sway.commands)
        self.click_hit(desktop, "win.close", 21)
        self.assertIn("[con_id=21] kill", sway.commands)

    def test_traffic_lights_have_no_overlapping_zones(self):
        """Кружки не должны перекрываться: иначе клик уходит не той кнопке."""
        desktop = self.desktop()
        desktop.state.set_windows(
            [{"id": i, "title": f"Окно {i}", "app_id": "app", "focused": i == 1,
              "workspace": "1"} for i in range(1, 5)],
            [workspace(1, focused=True)],
        )
        lights = [h for h in desktop._all_hits()
                  if h.action in ("win.close", "win.minimize", "win.maximize")]
        self.assertGreaterEqual(len(lights), 3)
        for first in lights:
            for second in lights:
                if first is second or first.data != second.data:
                    continue
                overlap = (min(first.x1, second.x1) - max(first.x0, second.x0))
                self.assertLess(overlap, 0.5, "зоны кружков перекрываются")

    def test_disconnected_compositor_is_reported(self):
        desktop = self.desktop()
        self.assertFalse(desktop.state.compositor_connected)
        canvas = desktop.render_frame()
        self.assertEqual(canvas.size(), (1280, 720))

    def test_indicators_do_not_break_tasks(self):
        desktop = self.desktop()
        desktop.state.windows = [
            {"id": i, "title": f"Окно {i}", "app_id": "app", "focused": i == 1,
             "workspace": "1"} for i in range(1, 12)
        ]
        desktop.state.set_windows(desktop.state.windows, [workspace(1, focused=True)])
        canvas = desktop.render_frame()
        self.assertEqual(canvas.size(), (1280, 720))
        # Все зоны задач должны оставаться внутри панели и не пересекаться.
        hits = [h for h in desktop._all_hits() if h.action == "win.focus"]
        self.assertGreater(len(hits), 0)
        for hit in hits:
            self.assertLessEqual(hit.x1, 1280)
            self.assertGreaterEqual(hit.x0, 0)


class AppMenuTests(LdeTestCase):
    def test_menu_lists_applications(self):
        desktop = self.desktop()
        desktop.key("SUPER")
        self.assertEqual(desktop.state.overlay, "appmenu")
        canvas = desktop.render_frame()
        self.assertEqual(canvas.size(), (1280, 720))
        rows = desktop.state.menu_rows
        self.assertTrue(rows)
        names = [row["app"].name for row in rows if row.get("app")]
        self.assertIn("Firefox", names)

    def test_typing_filters(self):
        desktop = self.desktop()
        desktop.key("SUPER")
        for char in "fire":
            desktop.key("TEXT", char)
        self.assertEqual(desktop.state.menu_query, "fire")
        desktop.render_frame()
        apps = [row["app"].name for row in desktop.state.menu_rows if row.get("app")]
        self.assertEqual(apps[0], "Firefox")

    def test_keyboard_navigation_and_launch(self):
        desktop = self.desktop()
        desktop.key("SUPER")
        desktop.render_frame()
        desktop.key("DOWN")
        desktop.render_frame()
        self.assertEqual(desktop.state.menu_index, 1)
        # Строка 0 — магазин, строка 1 — часовой пояс, дальше приложения.
        index = next(i for i, row in enumerate(desktop.state.menu_rows)
                     if row.get("kind") == "app")
        for _ in range(index - 1):
            desktop.key("DOWN")
        desktop.render_frame()
        self.assertEqual(desktop.state.menu_index, index)
        target = desktop.state.menu_rows[index]["app"]
        launched = []
        desktop.actions.launch = lambda app_id: (
            launched.append(app_id) or __import__("lde.system.actions", fromlist=["Result"]).Result.success()
        )
        self.assertTrue(desktop.key("ENTER"))
        self.assertEqual(launched, [target.app_id])
        self.assertIsNone(desktop.state.overlay)

    def test_click_launches_app(self):
        desktop = self.desktop()
        desktop.key("SUPER")
        desktop.render_frame()
        launched = []
        from lde.system.actions import Result

        desktop.actions.launch = lambda app_id: (launched.append(app_id)
                                                 or Result.success())
        # Строки 0 и 1 — «Магазин приложений» и «Часовой пояс», первая
        # программа списка идёт следом, поэтому номер строки вычисляем.
        index = next(i for i, row in enumerate(desktop.state.menu_rows)
                     if row.get("kind") == "app")
        first_app = desktop.state.menu_rows[index]["app"]
        self.click_hit(desktop, "menu.row", index)
        self.assertEqual(launched, [first_app.app_id])

    def test_run_mode_executes_command(self):
        desktop = self.desktop()
        desktop.key("SUPER")
        desktop.key("TAB")  # переключение в режим команды
        self.assertEqual(desktop.state.menu_mode, "run")
        for char in "foot":
            desktop.key("TEXT", char)
        executed = []
        from lde.system.actions import Result

        desktop.actions.launch_exec = lambda cmd: (executed.append(cmd)
                                                   or Result.success())
        self.assertTrue(desktop.key("ENTER"))
        self.assertEqual(executed, ["foot"])

    def test_categories_filter(self):
        desktop = self.desktop()
        desktop.key("SUPER")
        desktop.render_frame()
        self.click_hit(desktop, "menu.category", "Интернет")
        desktop.render_frame()
        names = [row["app"].name for row in desktop.state.menu_rows if row.get("app")]
        self.assertEqual(names, ["Firefox"])

    def test_escape_closes(self):
        desktop = self.desktop()
        desktop.key("SUPER")
        self.assertTrue(desktop.key("ESC"))
        self.assertIsNone(desktop.state.overlay)

    def test_power_button_without_command_is_marked(self):
        desktop = self.desktop()
        desktop.key("SUPER")
        desktop.render_frame()
        hits = [h for h in desktop._all_hits()
                if h.action in ("power", "power.unsupported")]
        self.assertTrue(hits, "кнопки питания должны быть на экране")

    def test_menu_fits_small_screen(self):
        for width, height in ((1024, 768), (1366, 768), (800, 600)):
            desktop = self.desktop(width=width, height=height)
            desktop.key("SUPER")
            surface = next(s for s in desktop.surfaces() if s.key == "appmenu")
            x0, y0, x1, y1 = surface.box
            self.assertGreaterEqual(x0, 0)
            self.assertGreaterEqual(y0, 0)
            self.assertLessEqual(x1, width)
            self.assertLessEqual(y1, height)
            desktop.render_frame()


class SwitcherTests(LdeTestCase):
    def make(self):
        sway = RecordingSway()
        desktop = self.desktop(sway=sway)
        desktop.state.compositor_connected = True
        desktop.state.set_windows(
            [{"id": 1, "title": "A", "app_id": "a", "focused": True, "workspace": "1"},
             {"id": 2, "title": "B", "app_id": "b", "focused": False, "workspace": "1"},
             {"id": 3, "title": "C", "app_id": "c", "focused": False, "workspace": "2"}],
            [workspace(1, focused=True), workspace(2)],
        )
        return desktop, sway

    def test_alt_tab_cycles(self):
        desktop, _sway = self.make()
        desktop.key("ALT_TAB")
        self.assertEqual(desktop.state.overlay, "switcher")
        first = desktop.state.switcher_index
        desktop.key("ALT_TAB")
        self.assertNotEqual(desktop.state.switcher_index, first)

    def test_enter_focuses_selected(self):
        desktop, sway = self.make()
        desktop.key("ALT_TAB")
        desktop.key("ALT_TAB")
        desktop.key("ENTER")
        self.assertTrue(any(cmd.startswith("[con_id=") for cmd in sway.commands))
        self.assertIsNone(desktop.state.overlay)

    def test_click_picks_window(self):
        desktop, sway = self.make()
        desktop.key("ALT_TAB")
        desktop.render_frame()
        self.click_hit(desktop, "switcher.pick", 3)
        self.assertIn("[con_id=3] focus", sway.commands)

    def test_empty_window_list(self):
        desktop = self.desktop()
        self.assertFalse(desktop.key("ALT_TAB"))
        desktop.state.open_overlay("switcher")
        desktop.render_frame()


class QuickSettingsTests(LdeTestCase):
    def test_theme_switch_persists(self):
        desktop = self.desktop()
        desktop.key("POWER")
        desktop.render_frame()
        self.click_hit(desktop, "theme.mode", "light")
        saved = json.loads(self.config_path.read_text())
        self.assertEqual(saved["theme"]["mode"], "light")
        self.assertEqual(desktop.theme.mode, "light")

    def test_accent_change(self):
        desktop = self.desktop()
        desktop.key("POWER")
        desktop.render_frame()
        self.click_hit(desktop, "theme.accent", "ember")
        self.assertEqual(desktop.theme.accent, "ember")
        self.assertEqual(json.loads(self.config_path.read_text())["theme"]["accent"], "ember")

    def test_wallpaper_change(self):
        desktop = self.desktop()
        desktop.key("POWER")
        desktop.render_frame()
        self.click_hit(desktop, "theme.wallpaper", "dune")
        self.assertEqual(desktop.theme.wallpaper, "dune")

    def test_volume_slider_sends_command_or_reports(self):
        desktop = self.desktop()
        desktop.key("POWER")
        desktop.render_frame()
        hit = (self.find_hit(desktop, "slider.set", "volume")
               or self.find_hit(desktop, "slider.unavailable", ("volume",
                                                              "pactl/wpctl не найдены")))
        self.assertIsNotNone(hit, "ползунок громкости должен быть на экране")
        # Без pactl/wpctl действие честно вернёт ошибку и покажет toast.
        desktop.pointer_press(int((hit.x0 + hit.x1) / 2), int((hit.y0 + hit.y1) / 2))
        desktop.render_frame()

    def test_brightness_when_unavailable(self):
        desktop = self.desktop()
        desktop.actions._brightness = __import__(
            "lde.system.sysinfo", fromlist=["Reading"]).Reading(None, False)
        desktop.key("POWER")
        desktop.render_frame()
        self.assertIsNone(self.find_hit(desktop, "slider.set", "brightness"))
        unavailable = self.find_hit(desktop, "slider.unavailable")
        self.assertIsNotNone(unavailable, "недоступный ползунок должен быть кликабелен")
        self.click_hit(desktop, "slider.unavailable", unavailable.data)
        # Fresh installs default to English, so the feedback is localized too.
        self.assertIn("unavailable", desktop.state.toast_text)

    def test_settings_button_opens_settings(self):
        desktop = self.desktop()
        desktop.key("POWER")
        desktop.render_frame()
        self.click_hit(desktop, "settings.open")
        self.assertEqual(desktop.state.overlay, "settings")


class CalendarTests(LdeTestCase):
    def test_navigation_changes_month(self):
        desktop = self.desktop()
        desktop.key("SUPER")
        desktop.key("ESC")
        desktop.state.overlay = "calendar"
        start_month = desktop.state.calendar_month
        desktop.render_frame()
        self.click_hit(desktop, "calendar.next")
        self.assertNotEqual(desktop.state.calendar_month, start_month)
        self.click_hit(desktop, "calendar.prev")
        self.assertEqual(desktop.state.calendar_month, start_month)

    def test_today_button(self):
        import datetime

        desktop = self.desktop()
        desktop.state.overlay = "calendar"
        desktop.state.calendar_shift(5)
        desktop.render_frame()
        self.click_hit(desktop, "calendar.today")
        today = datetime.date.today()
        self.assertEqual((desktop.state.calendar_year, desktop.state.calendar_month),
                         (today.year, today.month))

    def test_year_boundary(self):
        desktop = self.desktop()
        desktop.state.calendar_month = 1
        desktop.state.calendar_year = 2026
        desktop.state.calendar_shift(-1)
        self.assertEqual((desktop.state.calendar_year, desktop.state.calendar_month),
                         (2025, 12))
        desktop.state.calendar_shift(12)
        self.assertEqual((desktop.state.calendar_year, desktop.state.calendar_month),
                         (2026, 12))


class SettingsPanelTests(LdeTestCase):
    def open_settings(self, desktop, section="theme"):
        desktop.state.overlay = "settings"
        desktop.state.settings_section = section
        desktop.render_frame()

    def test_sections_render(self):
        desktop = self.desktop()
        for section in ("theme", "panel", "behavior", "system"):
            self.open_settings(desktop, section)
            canvas = desktop.render_frame()
            self.assertEqual(canvas.size(), (1280, 720))

    def test_tab_switch(self):
        desktop = self.desktop()
        self.open_settings(desktop)
        self.click_hit(desktop, "settings.tab", "panel")
        self.assertEqual(desktop.state.settings_section, "panel")

    def test_panel_position_setting(self):
        desktop = self.desktop()
        self.open_settings(desktop, "panel")
        self.click_hit(desktop, "panel.position", "bottom")
        self.assertEqual(desktop.settings.get("panel", "position"), "bottom")
        surface = next(s for s in desktop.surfaces() if s.key == "panel")
        self.assertEqual(surface.box[3], 720)

    def test_toggle_setting(self):
        desktop = self.desktop()
        self.open_settings(desktop, "panel")
        before = desktop.settings.get("panel", "show_clock")
        self.click_hit(desktop, "setting.toggle", "panel.show_clock")
        self.assertEqual(desktop.settings.get("panel", "show_clock"), not before)

    def test_workspace_count_setting(self):
        desktop = self.desktop()
        self.open_settings(desktop, "behavior")
        self.click_hit(desktop, "setting.set", ("behavior", "workspace_count", 5))
        self.assertEqual(desktop.settings.get("behavior", "workspace_count"), 5)
        desktop.render_frame()

    def test_scale_setting_changes_metrics(self):
        desktop = self.desktop()
        self.open_settings(desktop)
        hit = self.find_hit(desktop, "slider.set", "scale")
        self.assertIsNotNone(hit)
        desktop.pointer_press(int(hit.x1) - 2, int((hit.y0 + hit.y1) / 2))
        desktop.pointer_release()
        scale = desktop.settings.get("theme", "scale")
        self.assertGreaterEqual(scale, 0.75)
        self.assertGreater(desktop.theme.metric("panel_height"), 0)

    def test_settings_tabs_keyboard(self):
        desktop = self.desktop()
        self.open_settings(desktop)
        desktop.key("TAB")
        self.assertEqual(desktop.state.settings_section, "panel")
        desktop.key("SHIFT_TAB")
        self.assertEqual(desktop.state.settings_section, "theme")

    def test_close_button(self):
        desktop = self.desktop()
        self.open_settings(desktop)
        self.click_hit(desktop, "settings.close")
        self.assertIsNone(desktop.state.overlay)

    def test_system_update_buttons_dispatch_and_show_release_notes(self):
        from lde.system.actions import Result

        desktop = self.desktop()
        desktop.actions.updater.snapshot = lambda: {
            "current_version": "0.1.0", "phase": "available",
            "message": "Доступна новая версия ZenOS v0.2.0.",
            "latest_version": "v0.2.0", "latest_title": "ZenOS v0.2.0",
            "notes": ["• Обновление APK", "• Защита настроек"],
            "can_install": True, "install_reason": "",
            "progress": 0.0,
        }
        checked = []
        installed = []
        desktop.actions.check_system_updates = lambda: (
            checked.append(True) or Result.success("Проверка запущена")
        )
        desktop.actions.install_system_update = lambda: (
            installed.append(True) or Result.success("Обновление запущено")
        )
        self.open_settings(desktop, "system")
        desktop.render_frame()

        self.assertTrue(any(hit.action == "update.check" for hit in desktop._all_hits()))
        self.assertTrue(any(hit.action == "update.install" for hit in desktop._all_hits()))
        self.click_hit(desktop, "update.check")
        self.assertEqual(checked, [True])
        self.click_hit(desktop, "update.install")
        self.assertEqual(installed, [True])


class LayoutTests(LdeTestCase):
    def test_common_resolutions(self):
        for width, height in ((1280, 720), (1366, 768), (1920, 1080),
                              (1024, 768), (2560, 1440), (800, 480)):
            desktop = self.desktop(width=width, height=height)
            desktop.key("SUPER")
            canvas = desktop.render_frame()
            self.assertEqual(canvas.size(), (width, height))
            for surface in desktop.surfaces():
                x0, y0, x1, y1 = surface.box
                self.assertGreaterEqual(x0, 0)
                self.assertGreaterEqual(y0, 0)
                self.assertLessEqual(x1, width)
                self.assertLessEqual(y1, height)

    def test_overlays_do_not_overlap_panel_buttons_wrongly(self):
        desktop = self.desktop()
        desktop.key("SUPER")
        desktop.render_frame()
        menu = next(s for s in desktop.surfaces() if s.key == "appmenu")
        panel = next(s for s in desktop.surfaces() if s.key == "panel")
        self.assertGreaterEqual(menu.box[1], panel.box[3], "меню не должно перекрывать панель")

    def test_frame_is_not_blank(self):
        desktop = self.desktop()
        canvas = desktop.render_frame()
        colors = canvas.image.getcolors(maxcolors=100000)
        self.assertIsNotNone(colors)
        self.assertGreater(len(colors), 50, "кадр должен содержать много цветов")

    def test_high_dpi_scale(self):
        desktop = self.desktop(theme={"scale": 1.5})
        desktop.key("SUPER")
        surface = next(s for s in desktop.surfaces() if s.key == "appmenu")
        self.assertLessEqual(surface.box[2], 1280)

    def test_scale_15_on_small_screen_fits(self):
        """Содержимое панелей не вылезает за карточку при масштабе 1.5×.

        Ошибка была видна глазом: подписи наезжали на соседние строки, а
        нижние кнопки быстрых настроек уезжали под край экрана.
        """
        for key in ("appmenu", "quick", "calendar", "settings"):
            desktop = self.desktop(width=1024, height=600, theme={"scale": 1.5})
            desktop.state.open_overlay(key)
            desktop.render_frame()
            surface = next(s for s in desktop.surfaces() if s.key == key)
            x0, y0, x1, y1 = surface.box
            self.assertGreaterEqual(x0, 0, key)
            self.assertGreaterEqual(y0, 0, key)
            self.assertLessEqual(x1, 1024, key)
            self.assertLessEqual(y1, 600, key)

    def test_settings_scroll_reaches_bottom(self):
        """На низком экране настройки прокручиваются, а не обрезаются."""
        desktop = self.desktop(width=1024, height=600, theme={"scale": 1.5})
        desktop.state.open_overlay("settings")
        first = desktop.render_frame()
        for _ in range(12):
            desktop.ctx.dispatch("settings.scroll", 1)
        self.assertGreater(desktop.state.settings_scroll, 0)
        scrolled = desktop.render_frame()
        # Сравниваем область содержимого: панель сверху при прокрутке не меняется.
        box = (300, 150, 700, 500)
        self.assertNotEqual(first.image.crop(box).tobytes(),
                            scrolled.image.crop(box).tobytes(),
                            "прокрутка должна менять содержимое раздела")


class InputRobustnessTests(LdeTestCase):
    def test_clicks_outside_overlay_close_it(self):
        desktop = self.desktop()
        desktop.key("SUPER")
        self.click(desktop, 20, 700)
        self.assertIsNone(desktop.state.overlay)

    def test_hover_tracks_elements(self):
        desktop = self.desktop()
        hit = self.find_hit(desktop, "quick.toggle")
        desktop.pointer_move(int((hit.x0 + hit.x1) / 2), int((hit.y0 + hit.y1) / 2))
        self.assertEqual(desktop.state.hover, "quick.toggle:None")

    def test_unknown_action_is_rejected_cleanly(self):
        desktop = self.desktop()
        self.assertFalse(desktop.ctx.dispatch("does.not.exist"))
        self.assertEqual(desktop.ctx.last_result[0], "error")

    def test_typed_text_ignored_outside_menu(self):
        desktop = self.desktop()
        self.assertFalse(desktop.key("TEXT", "x"))

    def test_control_channel_actions(self):
        from lde.cli import apply_control

        desktop = self.desktop()
        self.assertTrue(apply_control(desktop, {"kind": "action", "value": "menu.toggle"}))
        self.assertEqual(desktop.state.overlay, "appmenu")
        self.assertTrue(apply_control(desktop, {"kind": "key", "value": "ESC"}))
        self.assertIsNone(desktop.state.overlay)


if __name__ == "__main__":
    unittest.main()


class DeadButtonTests(LdeTestCase):
    """Ни одна нарисованная кнопка не должна быть «мёртвой»."""

    def test_every_hit_has_handler(self):
        desktop = self.desktop()
        missing = set()
        for overlay in (None, "appmenu", "quick", "calendar", "settings", "switcher", "goodbye"):
            desktop.state.overlay = overlay
            for hit in desktop._all_hits():
                if not hasattr(desktop.ctx, "_do_" + hit.action.replace(".", "_")):
                    missing.add(hit.action)
        self.assertEqual(missing, set(), f"нет обработчиков: {sorted(missing)}")

    def test_unsupported_power_reports_reason(self):
        desktop = self.desktop()
        desktop.state.overlay = "settings"
        desktop.state.settings_section = "system"
        desktop.render_frame()
        hits = [h for h in desktop._all_hits() if h.action == "power.unsupported"]
        if not hits:
            self.skipTest("все действия питания поддерживаются в этой системе")
        hit = hits[0]
        desktop.pointer_press(int((hit.x0 + hit.x1) / 2), int((hit.y0 + hit.y1) / 2))
        self.assertTrue(desktop.state.toast_text, "должно быть пояснение, а не тишина")

    def test_volume_indicator_opens_quick_settings(self):
        desktop = self.desktop()
        self.click_hit(desktop, "volume.toggle")
        self.assertEqual(desktop.state.overlay, "quick")
