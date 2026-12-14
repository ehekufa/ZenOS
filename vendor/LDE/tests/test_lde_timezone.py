"""Тесты часовых поясов: данные, карта, выбор в оболочке, честное применение.

Проверяется то, что пользователь видит: все 418 зон tzdata доступны,
поиск работает по-русски, клик по карте выбирает страну и её зоны, выбор
сохраняется в настройках, а «применить ко всей системе» без root честно
сообщает причину вместо ложного успеха.
"""

from __future__ import annotations

import datetime as dt
import unittest

from lde.config import jsonable_defaults
from lde.render import map as map_render
from lde.system import timezones as tz

from lde_support import LdeTestCase


class FakeRunner:
    """Подмена subprocess.run для set_system_timezone."""

    def __init__(self):
        self.calls = []

    def __call__(self, argv, check=False, timeout=0):
        self.calls.append(list(argv))
        if argv and argv[0] == "sh":
            return 0
        return 0


class TimezoneDataTest(unittest.TestCase):
    """Справочник зон и карта — без оболочки."""

    def setUp(self):
        self.index = tz.ZoneIndex()

    def test_all_tzdata_zones_present(self):
        self.assertGreaterEqual(len(self.index.zones), 400)
        for name in ("Europe/Moscow", "America/New_York", "Asia/Tokyo",
                     "Australia/Lord_Howe", "Atlantic/Reykjavik"):
            self.assertIn(name, [zone.zone for zone in self.index.zones])

    def test_zone_rows_have_offsets(self):
        for zone in self.index.zones:
            self.assertTrue(tz.validate_zone(zone.zone), zone.zone)
            self.assertTrue(tz.utc_offset_text(zone.zone).startswith("UTC"),
                            zone.zone)

    def test_labels_are_localized(self):
        # Ни одна подпись не должна оставаться латиницей: «Мариехамн · Аландские острова».
        for zone in self.index.zones:
            label = f"{tz.human_city(zone.city)} · {tz.human_country(zone.cc)}"
            self.assertNotIn("_", label)
            self.assertTrue(tz.human_country(zone.cc) != zone.cc, zone.cc)
            self.assertTrue(tz.human_city(zone.city) != zone.city.replace("_", " "),
                            zone.city)

    def test_search_russian_and_english(self):
        self.assertEqual(self.index.search("москв")[0].zone, "Europe/Moscow")
        self.assertEqual(self.index.search("Москва")[0].zone, "Europe/Moscow")
        self.assertEqual(self.index.search("asia/tokyo")[0].zone, "Asia/Tokyo")
        self.assertTrue(self.index.search("япон")[0].cc == "JP")
        self.assertTrue(self.index.search("Лиссабон")[0].zone == "Europe/Lisbon")

    def test_offsets_are_real(self):
        summer = dt.datetime(2026, 7, 1, 12, 0, tzinfo=dt.timezone.utc)
        winter = dt.datetime(2026, 1, 1, 12, 0, tzinfo=dt.timezone.utc)
        self.assertEqual(tz.utc_offset_text("Europe/Moscow", summer), "UTC+03")
        self.assertEqual(tz.utc_offset_text("Europe/Berlin", summer), "UTC+02")
        self.assertEqual(tz.utc_offset_text("Europe/Berlin", winter), "UTC+01")
        self.assertEqual(tz.abbreviation("Europe/Moscow", summer), "MSK")
        local = tz.zone_time("Asia/Tokyo", dt.datetime(2026, 1, 1, 0, 0,
                                                       tzinfo=dt.timezone.utc))
        self.assertEqual(local.hour, 9)

    def test_day_night_and_terminator(self):
        noon = dt.datetime(2026, 6, 21, 12, 0, tzinfo=dt.timezone.utc)
        self.assertTrue(tz.is_daylight(0.0, 0.0, noon))
        self.assertFalse(tz.is_daylight(180.0, 0.0, noon))
        points = tz.terminator_lons(noon)
        self.assertGreater(len(points), 10)
        self.assertLessEqual(len(points), 40)

    def test_country_at_and_world(self):
        world = self.index.world["countries"]
        self.assertGreater(len(world), 150)
        self.assertEqual(self.index.country_at(37.6, 55.75), "RU")
        self.assertEqual(self.index.country_at(2.35, 48.85), "FR")
        self.assertEqual(self.index.country_at(6.1, 49.8), "LU")
        self.assertEqual(self.index.country_at(139.7, 35.7), "JP")
        self.assertIsNone(self.index.country_at(-30.0, 20.0))
        # Каждая страна карты имеет хотя бы одну зону tzdata.
        zones_by_country = {zone.cc for zone in self.index.zones}
        self.assertGreaterEqual(len(set(world) & zones_by_country), 150)

    def test_projection_roundtrip(self):
        box = (100, 50, 700, 400)
        for lon, lat in ((-170, -50), (0, 0), (37.6, 55.75), (178, 70)):
            x, y = map_render.project(lon, lat, box)
            back = map_render.unproject(x, y, box)
            self.assertAlmostEqual(back[0], lon, places=3)
            self.assertAlmostEqual(back[1], lat, places=3)

    def test_system_timezone_detected(self):
        zone, source = tz.system_timezone()
        self.assertIsInstance(zone, str)
        self.assertTrue(source)
        if zone:
            self.assertTrue(tz.validate_zone(zone), zone)

    def test_set_system_timezone_uses_runner(self):
        runner = FakeRunner()
        ok, message = tz.set_system_timezone("Europe/Moscow", runner=runner)
        self.assertIsInstance(ok, bool)
        self.assertTrue(message)
        # Без root и без doas/sudo сообщение честно говорит, что пояс только для LDE.
        if not ok:
            self.assertIn("LDE", message)

    def test_process_env_sets_tz(self):
        env = tz.process_env("Asia/Tokyo", base={"PATH": "/bin"})
        self.assertEqual(env["TZ"], "Asia/Tokyo")
        self.assertEqual(env["PATH"], "/bin")
        self.assertNotIn("TZ", tz.process_env("Not/AZone", base={}))


class TimezoneConfigTest(unittest.TestCase):
    def test_defaults_include_timezone(self):
        defaults = jsonable_defaults()
        self.assertIn("timezone", defaults["behavior"])
        self.assertIn("timezone_applied", defaults["behavior"])

    def test_broken_zone_is_replaced(self):
        from lde import config as config_mod

        settings = config_mod._validate(config_mod._merge(
            jsonable_defaults(), {"behavior": {"timezone": "Nowhere/Fake"}}))
        self.assertTrue(tz.validate_zone(settings["behavior"]["timezone"]))


class TimezonePanelTest(LdeTestCase):
    """Экран выбора пояса внутри оболочки."""

    def open_panel(self, desktop):
        desktop.ctx.dispatch("timezone.toggle")
        desktop.render_frame(desktop.width, desktop.height)
        return desktop

    def test_panel_lists_zones_with_times(self):
        desktop = self.open_panel(self.desktop())
        hits = [h for h in desktop._all_hits() if h.action == "timezone.pick"]
        self.assertGreaterEqual(len(hits), 5)
        self.assertTrue(all(":" not in h.data or "/" in h.data for h in hits))

    def test_search_and_pick_zone(self):
        desktop = self.open_panel(self.desktop())
        for char in "москв":
            desktop.key("TEXT", char)
        desktop.render_frame(desktop.width, desktop.height)
        hits = [h for h in desktop._all_hits() if h.action == "timezone.pick"]
        self.assertEqual([h.data for h in hits], ["Europe/Moscow"])
        self.click_hit(desktop, "timezone.pick", "Europe/Moscow")
        self.assertEqual(desktop.ctx.settings.get("behavior", "timezone"),
                         "Europe/Moscow")
        # Выбор только для LDE: к системе не применяем без явного согласия.
        self.assertFalse(desktop.ctx.settings.get("behavior", "timezone_applied"))

    def test_click_map_selects_country(self):
        desktop = self.open_panel(self.desktop())
        hit = self.find_hit(desktop, "timezone.map")
        self.assertIsNotNone(hit)
        box = hit.data
        x, y = map_render.project(37.6, 55.75, box)
        desktop.pointer_move(int(x), int(y))
        self.assertEqual(desktop.state.timezone_hover_country, "RU")
        desktop.pointer_press(int(x), int(y))
        self.assertEqual(desktop.state.timezone_country, "RU")
        desktop.render_frame(desktop.width, desktop.height)
        rows = [h.data for h in desktop._all_hits() if h.action == "timezone.pick"]
        self.assertTrue(rows)
        self.assertTrue(all(zone.startswith(("Europe/", "Asia/")) for zone in rows))
        self.assertGreaterEqual(len(rows), 3)

    def test_click_ocean_keeps_selection(self):
        desktop = self.open_panel(self.desktop())
        box = self.find_hit(desktop, "timezone.map").data
        x, y = map_render.project(-30.0, 10.0, box)
        desktop.pointer_press(int(x), int(y))
        self.assertIn("нет страны", desktop.state.toast_text)

    def test_done_marks_first_run_finished(self):
        desktop = self.open_panel(self.desktop())
        desktop.ctx.settings.data["behavior"]["first_run"] = True
        self.click_hit(desktop, "timezone.done")
        self.assertIsNone(desktop.state.overlay)
        self.assertFalse(desktop.ctx.settings.get("behavior", "first_run"))

    def test_apply_blocked_explains_reason(self):
        # Без root кнопка не врёт про успех: она объясняет причину тостом.
        original = tz.can_apply_system_timezone
        tz.can_apply_system_timezone = lambda: (False, "нужен root или doas/sudo")
        try:
            desktop = self.open_panel(self.desktop())
            hit = self.find_hit(desktop, "timezone.apply_blocked")
            self.assertIsNotNone(hit)
            self.click_hit(desktop, "timezone.apply_blocked")
            self.assertIn("root", desktop.state.toast_text)
        finally:
            tz.can_apply_system_timezone = original

    def test_apply_button_present_with_rights(self):
        original = tz.can_apply_system_timezone
        tz.can_apply_system_timezone = lambda: (True, "")
        try:
            desktop = self.open_panel(self.desktop())
            self.assertIsNotNone(self.find_hit(desktop, "timezone.apply"))
        finally:
            tz.can_apply_system_timezone = original

    def test_keyboard_scroll_and_escape(self):
        desktop = self.open_panel(self.desktop())
        start = desktop.state.timezone_scroll
        desktop.key("DOWN")
        desktop.key("DOWN")
        self.assertEqual(desktop.state.timezone_scroll, start + 2)
        desktop.key("ESC")
        self.assertIsNone(desktop.state.overlay)

    def test_quick_settings_shows_zone(self):
        desktop = self.desktop()
        desktop.ctx.dispatch("timezone.pick", "Asia/Tokyo")
        desktop.state.overlay = "quick"
        desktop.render_frame(desktop.width, desktop.height)
        hit = self.find_hit(desktop, "timezone.open")
        self.assertIsNotNone(hit)

    def test_menu_has_timezone_row(self):
        desktop = self.desktop()
        desktop.state.open_overlay("appmenu")
        desktop.render_frame(desktop.width, desktop.height)
        rows = desktop.state.menu_rows
        self.assertTrue(any(row.get("action") == "timezone.open" for row in rows))

    def test_launch_env_sets_timezone(self):
        desktop = self.desktop()
        desktop.ctx.dispatch("timezone.pick", "Europe/Berlin")
        env = desktop.actions.launch_env()
        self.assertEqual(env["TZ"], "Europe/Berlin")

    def test_apply_timezone_without_root_is_honest(self):
        desktop = self.desktop()
        result = desktop.actions.apply_timezone("Europe/Moscow")
        self.assertEqual(desktop.ctx.settings.get("behavior", "timezone"),
                         "Europe/Moscow")
        if not result.ok:
            self.assertIn("LDE", result.message)

    def test_apply_timezone_rejects_unknown(self):
        desktop = self.desktop()
        result = desktop.actions.apply_timezone("Nowhere/Fake")
        self.assertFalse(result.ok)
        self.assertNotEqual(desktop.ctx.settings.get("behavior", "timezone"),
                            "Nowhere/Fake")

    def test_panel_renders_at_all_resolutions(self):
        for width, height in ((1024, 600), (1280, 720), (1920, 1080), (2560, 1440)):
            desktop = self.open_panel(self.desktop(width, height))
            canvas = desktop.render_frame(width, height)
            self.assertEqual(canvas.image.size, (width, height))
            hit = self.find_hit(desktop, "timezone.map")
            self.assertIsNotNone(hit, f"карта пропала при {width}×{height}")
            self.assertGreater(hit.x1 - hit.x0, 100)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
