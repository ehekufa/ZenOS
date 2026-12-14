"""Тесты темы и настроек LDE."""

import json
import os
import pathlib
import tempfile
import unittest

from lde.config import DEFAULTS, Settings, config_path, jsonable_defaults
from lde.theme import ACCENTS, THEMES, WALLPAPERS, Theme


class ThemeTests(unittest.TestCase):
    def test_defaults_are_valid(self):
        theme = Theme()
        self.assertEqual(theme.mode, "dark")
        self.assertEqual(theme.accent, "aurora")
        for name in ("surface", "text", "text_dim", "accent", "border", "danger"):
            color = theme.color(name)
            self.assertEqual(len(color), 4)
            for channel in color:
                self.assertIsInstance(channel, int)
                self.assertTrue(0 <= channel <= 255)

    def test_unknown_values_fall_back(self):
        theme = Theme(mode="neon", accent="unicorn", wallpaper="void")
        self.assertEqual(theme.mode, "dark")
        self.assertEqual(theme.accent, "aurora")
        self.assertEqual(theme.wallpaper, "aurora")

    def test_metrics_scale(self):
        base = Theme(scale=1.0)
        big = Theme(scale=1.5)
        self.assertEqual(big.metric("panel_height"), int(round(base.metric("panel_height") * 1.5)))
        self.assertGreater(big.metric("font_ui"), base.metric("font_ui"))

    def test_scale_is_clamped(self):
        self.assertEqual(Theme(scale=0.1).scale, 0.75)
        self.assertEqual(Theme(scale=99).scale, 3.0)

    def test_mix_and_alpha(self):
        self.assertEqual(Theme.mix((255, 255, 255, 255), (0, 0, 0, 255), 0.5)[0], 128)
        self.assertEqual(Theme.mix((255, 0, 0, 255), (0, 0, 255, 255), 0.0), (0, 0, 255, 255))
        r, g, b, a = Theme().with_alpha("text", 300)
        self.assertEqual(a, 255)

    def test_light_and_dark_differ(self):
        dark = Theme(mode="dark").color("surface")
        light = Theme(mode="light").color("surface")
        self.assertNotEqual(dark, light)
        self.assertGreater(sum(light[:3]), sum(dark[:3]))
        for mode in THEMES:
            self.assertIn(Theme(mode=mode).mode, THEMES)

    def test_all_accents_available(self):
        for accent in ACCENTS:
            theme = Theme(accent=accent)
            self.assertEqual(theme.color("accent"), (*ACCENTS[accent][0], 255))
            self.assertTrue(theme.on_accent() != theme.color("accent"))

    def test_round_trip_dict(self):
        theme = Theme(mode="light", accent="sage", scale=1.25, wallpaper="dune")
        restored = Theme.from_dict(theme.to_dict())
        self.assertEqual(restored.to_dict(), theme.to_dict())

    def test_wallpapers_listed(self):
        self.assertEqual(len(WALLPAPERS), 4)


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.tmp.name) / "lde" / "settings.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults_when_missing(self):
        settings = Settings(self.path)
        # Отличие от чистых значений по умолчанию ровно одно и намеренное:
        # при первом запуске пояс берётся у системы, а не подставляется «UTC».
        defaults = jsonable_defaults()
        defaults["behavior"]["timezone"] = settings.data["behavior"]["timezone"]
        self.assertEqual(settings.data, defaults)
        self.assertFalse(self.path.exists(), "чтение не должно создавать файл")

    def test_set_persists_and_notifies(self):
        settings = Settings(self.path)
        calls = []
        settings.subscribe(calls.append)
        self.assertTrue(settings.set("theme", "mode", "light"))
        self.assertEqual(len(calls), 1)
        self.assertTrue(self.path.exists())
        reloaded = Settings(self.path)
        self.assertEqual(reloaded.get("theme", "mode"), "light")
        # Повторная установка того же значения не создаёт событие
        self.assertFalse(reloaded.set("theme", "mode", "light"))
        self.assertEqual(len(calls), 1)

    def test_corrupted_file_is_ignored(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{not json", encoding="utf-8")
        settings = Settings(self.path)
        self.assertEqual(settings.get("theme", "mode"), "dark")

    def test_invalid_values_are_sanitised(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({
            "theme": {"mode": "hello", "accent": "nope", "scale": 42,
                      "wallpaper": "rainbow"},
            "panel": {"position": "middle", "show_tasks": "yes"},
            "behavior": {"workspace_count": 100},
            "unknown_section": {"x": 1},
        }), encoding="utf-8")
        settings = Settings(self.path)
        self.assertEqual(settings.get("theme", "mode"), "dark")
        self.assertEqual(settings.get("theme", "accent"), "aurora")
        self.assertEqual(settings.get("theme", "scale"), 3.0)
        self.assertEqual(settings.get("panel", "position"), "top")
        self.assertIs(settings.get("panel", "show_tasks"), True)
        self.assertEqual(settings.get("behavior", "workspace_count"), 8)
        self.assertNotIn("unknown_section", settings.data)

    def test_unknown_key_rejected(self):
        settings = Settings(self.path)
        with self.assertRaises(KeyError):
            settings.set("theme", "sparkle", True)

    def test_theme_object_reflects_settings(self):
        settings = Settings(self.path)
        settings.set("theme", "accent", "ember")
        self.assertEqual(settings.theme().accent, "ember")

    def test_reset_restores_defaults(self):
        settings = Settings(self.path)
        settings.set("theme", "mode", "light")
        settings.reset()
        self.assertEqual(settings.get("theme", "mode"), DEFAULTS["theme"]["mode"])

    def test_env_override(self):
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as handle:
            target = handle.name
        try:
            os.environ["LDE_CONFIG"] = target
            self.assertEqual(str(config_path()), target)
        finally:
            del os.environ["LDE_CONFIG"]
            os.unlink(target)


class DefaultsShapeTests(unittest.TestCase):
    def test_defaults_cover_sections(self):
        for section in ("theme", "panel", "behavior"):
            self.assertIn(section, DEFAULTS)
        self.assertIn("position", DEFAULTS["panel"])
        self.assertIn("workspace_count", DEFAULTS["behavior"])


if __name__ == "__main__":
    unittest.main()
