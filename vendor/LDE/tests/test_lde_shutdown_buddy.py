"""Сценарный роботик прощается перед подтверждённым выключением."""

import time
import unittest

from tests.lde_support import LdeTestCase
from lde.shell.shutdown_buddy import farewell_line, format_session_duration
from lde.system.actions import Result


class ShutdownBuddyScriptTests(unittest.TestCase):
    def test_duration_uses_russian_plural_forms(self):
        self.assertEqual(format_session_duration(0), "0 секунд")
        self.assertEqual(format_session_duration(1), "1 секунда")
        self.assertEqual(format_session_duration(62), "1 минута 2 секунды")
        self.assertEqual(format_session_duration(3661), "1 час 1 минута")

    def test_lines_are_fixed_scripts_selected_by_session_length(self):
        self.assertIn("Но блин", farewell_line(30))
        self.assertIn("разговорился", farewell_line(15 * 60))
        self.assertIn("грустно", farewell_line(2 * 60 * 60))
        self.assertEqual(farewell_line(30), farewell_line(30))


class ShutdownBuddyUiTests(LdeTestCase):
    def test_shutdown_opens_buddy_and_waits_for_explicit_confirmation(self):
        desktop = self.desktop()
        power_calls = []
        desktop.actions.power = lambda action: (
            power_calls.append(action) or Result.success()
        )
        desktop.state.session_started_at = time.monotonic() - 126

        self.assertTrue(desktop.ctx.dispatch("power", "shutdown"))
        self.assertEqual(desktop.state.overlay, "goodbye")
        self.assertGreaterEqual(desktop.state.goodbye_elapsed_seconds, 126)
        self.assertFalse(power_calls, "выключение нельзя запускать до подтверждения")

        self.assertTrue(self.click_hit(desktop, "goodbye.stay"))
        self.assertIsNone(desktop.state.overlay)
        self.assertEqual(power_calls, [])
        self.assertIn("Ещё немного", desktop.state.toast_text)

    def test_power_menu_click_opens_the_robot_dialog(self):
        desktop = self.desktop()
        desktop.actions.power_actions = lambda: [
            ("shutdown", "Выключить", "shutdown", True, "")
        ]
        desktop.state.open_overlay("appmenu")

        self.assertTrue(self.click_hit(desktop, "power", "shutdown"))
        self.assertEqual(desktop.state.overlay, "goodbye")

    def test_escape_cancels_without_powering_off(self):
        desktop = self.desktop()
        power_calls = []
        desktop.actions.power = lambda action: (
            power_calls.append(action) or Result.success()
        )
        desktop.ctx.dispatch("power", "shutdown")

        self.assertTrue(desktop.key("ESC"))
        self.assertIsNone(desktop.state.overlay)
        self.assertEqual(power_calls, [])

    def test_confirm_runs_poweroff_only_after_robot_dialog(self):
        desktop = self.desktop()
        power_calls = []
        desktop.actions.power = lambda action: (
            power_calls.append(action) or Result.success()
        )
        desktop.ctx.dispatch("power", "shutdown")
        self.assertEqual(power_calls, [])

        self.assertTrue(self.click_hit(desktop, "goodbye.confirm"))
        self.assertEqual(power_calls, ["shutdown"])
        self.assertIsNone(desktop.state.overlay)

    def test_failed_poweroff_keeps_an_honest_error(self):
        desktop = self.desktop()
        desktop.actions.power = lambda _action: Result.failure("нет прав на выключение")
        desktop.ctx.dispatch("power", "shutdown")

        self.assertTrue(self.click_hit(desktop, "goodbye.confirm"))
        self.assertEqual(desktop.state.overlay, "goodbye")
        self.assertIn("нет прав", desktop.state.toast_text)

    def test_dialog_buttons_fit_common_resolutions(self):
        cases = ((640, 480, 1.0), (800, 600, 1.0),
                 (1024, 768, 1.0), (1280, 720, 1.0), (640, 480, 1.5))
        for width, height, scale in cases:
            with self.subTest(resolution=(width, height), scale=scale):
                desktop = self.desktop(width=width, height=height,
                                       theme={"scale": scale})
                desktop.ctx.dispatch("power", "shutdown")
                frame = desktop.render_frame()
                self.assertEqual(frame.size(), (width, height))
                hits = [hit for hit in desktop._all_hits()
                        if hit.action in ("goodbye.stay", "goodbye.confirm")]
                self.assertEqual({hit.action for hit in hits},
                                 {"goodbye.stay", "goodbye.confirm"})
                for hit in hits:
                    self.assertGreater(hit.x1, hit.x0)
                    self.assertGreater(hit.y1, hit.y0)
                    self.assertGreaterEqual(hit.x0, 0)
                    self.assertGreaterEqual(hit.y0, 0)
                    self.assertLessEqual(hit.x1, width)
                    self.assertLessEqual(hit.y1, height)


if __name__ == "__main__":
    unittest.main()
