"""Тесты разбора .desktop, поиска и запуска приложений."""

import os
import pathlib
import unittest
from unittest import mock

from lde.system.apps import App, AppIndex, launch_argv, parse_desktop_file
from tests.lde_support import LdeTestCase


class DesktopParsingTests(LdeTestCase):
    def test_parses_basic_entry(self):
        app = parse_desktop_file(self.apps_dir / "foot.desktop")
        self.assertIsNotNone(app)
        self.assertEqual(app.name, "Foot")
        self.assertEqual(app.comment, "Терминал")
        self.assertEqual(app.exec_line, "foot")
        self.assertIn("TerminalEmulator", app.categories)
        self.assertFalse(app.terminal)

    def test_hidden_entry_ignored(self):
        self.assertIsNone(parse_desktop_file(self.apps_dir / "hidden.desktop"))

    def test_nodisplay_kept_but_not_visible(self):
        app = parse_desktop_file(self.apps_dir / "nodisplay.desktop")
        self.assertIsNotNone(app)
        self.assertTrue(app.no_display)

    def test_broken_files_do_not_crash(self):
        for name in ("broken.desktop", "nofile.desktop", "link.desktop"):
            self.assertIsNone(parse_desktop_file(self.apps_dir / name), name)

    def test_localized_name(self):
        app = parse_desktop_file(self.apps_dir / "ru.desktop")
        self.assertEqual(app.name, "Заметки")
        self.assertEqual(app.comment, "Приложение заметок")

    def test_field_codes_removed(self):
        self.assertEqual(launch_argv("firefox %u"), ["firefox"])
        self.assertEqual(launch_argv("thunar %F"), ["thunar"])
        self.assertEqual(launch_argv("app --file=%f"), ["app", "--file="])
        self.assertEqual(launch_argv(""), [])
        self.assertEqual(launch_argv("'quoted arg' %U"), ["quoted arg"])

    def test_terminal_flag(self):
        app = parse_desktop_file(self.apps_dir / "terminal.desktop")
        self.assertTrue(app.terminal)


class AppIndexTests(LdeTestCase):
    def index(self):
        return AppIndex([self.apps_dir])

    def test_visible_apps_exclude_nodisplay(self):
        index = self.index()
        names = [a.name for a in index.visible()]
        self.assertIn("Foot", names)
        self.assertNotIn("Служебное", names)
        self.assertNotIn("Скрытое", names)

    def test_search_by_name_prefix_first(self):
        index = self.index()
        results = index.search("fire")
        self.assertEqual(results[0].app_id, "firefox")
        self.assertTrue(all("fire" in (a.name + a.comment).lower() for a in results))

    def test_search_by_comment_and_category(self):
        index = self.index()
        self.assertTrue(index.search("браузер"))
        self.assertTrue(index.search("terminal"))

    def test_search_empty_returns_all(self):
        index = self.index()
        self.assertEqual(len(index.search("")), len(index.visible()))

    def test_search_no_match(self):
        self.assertEqual(self.index().search("zzzzz"), [])

    def test_categories_detected(self):
        index = self.index()
        categories = index.categories()
        self.assertIn("Интернет", categories)
        self.assertIn("Система", categories)
        self.assertIn("Разработка", categories)

    def test_in_category(self):
        apps = self.index().in_category("Интернет")
        self.assertEqual([a.app_id for a in apps], ["firefox"])

    def test_reload_picks_up_changes(self):
        index = self.index()
        count = len(index.visible())
        (self.apps_dir / "new.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=Новое\nExec=new\n",
            encoding="utf-8")
        index.reload()
        self.assertEqual(len(index.visible()), count + 1)

    def test_user_flatpak_exports_are_indexed(self):
        home = pathlib.Path(self.tmp.name) / "flatpak-home"
        data_home = home / ".local" / "share"
        export_dir = data_home / "flatpak" / "exports" / "share" / "applications"
        export_dir.mkdir(parents=True)
        (export_dir / "com.obsproject.Studio.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=OBS Studio\n"
            "Exec=flatpak run com.obsproject.Studio\n",
            encoding="utf-8",
        )
        with mock.patch.dict(os.environ, {
            "HOME": str(home),
            "XDG_DATA_HOME": str(data_home),
            "XDG_DATA_DIRS": "/usr/local/share:/usr/share",
            "LDE_APPLICATIONS_DIR": "",
        }):
            index = AppIndex()
        app = index.get("com.obsproject.Studio")
        self.assertIsNotNone(app)
        self.assertEqual(app.name, "OBS Studio")
        self.assertEqual(app.exec_line, "flatpak run com.obsproject.Studio")

    def test_builtin_apps_survive_reloading_desktop_entries(self):
        index = self.index()
        builtin = App("c-os-store", "ZenOS Store", exec_line="c-os-store")
        index.set_builtin_apps([builtin])
        index.reload()
        self.assertIs(index.get("c-os-store"), builtin)
        self.assertIsNotNone(index.get("firefox"))

    def test_builtin_apps_present(self):
        from lde.system.apps import builtin_apps

        with mock.patch("lde.system.apps.proc.which", return_value="/usr/bin/c-os-installer"):
            ids = {app.app_id for app in builtin_apps()}
        self.assertIn("lde-settings", ids)
        self.assertIn("c-os-installer", ids)

    def test_live_installer_is_hidden_when_not_installed(self):
        from lde.system.apps import builtin_apps

        with mock.patch("lde.system.apps.proc.which", return_value=None):
            ids = {app.app_id for app in builtin_apps()}
        self.assertIn("lde-settings", ids)
        self.assertNotIn("c-os-installer", ids)

    def test_launch_uses_spawn(self):
        app = App("demo", "Demo", exec_line="demo --flag")
        with mock.patch("lde.system.proc.spawn", return_value=True) as spawn:
            self.assertTrue(app.launch())
            spawn.assert_called_once_with(["demo", "--flag"], env=None)

    def test_launch_missing_binary(self):
        app = App("missing", "Missing", exec_line="definitely-not-installed-xyz")
        self.assertFalse(app.launch())


class SwayParsingTests(unittest.TestCase):
    def test_parse_windows_flattens_tree(self):
        from lde.system.sway_ipc import parse_windows, parse_workspaces
        from tests.lde_support import tree, window, workspace

        data = tree(
            window(1, "A", "app-a", focused=True),
            {"type": "con", "id": 2, "name": "split", "app_id": None,
             "nodes": [window(3, "B", "app-b")], "floating_nodes": []},
        )
        windows = parse_windows(data, [workspace(1, focused=True)])
        self.assertEqual([w["title"] for w in windows], ["A", "B"])
        self.assertTrue(windows[0]["focused"])
        self.assertEqual(windows[1]["workspace"], "1")

    def test_parse_workspaces_sorted(self):
        from lde.system.sway_ipc import parse_workspaces
        from tests.lde_support import workspace

        parsed = parse_workspaces([workspace(3), workspace(1, focused=True), workspace(2)])
        self.assertEqual([w["num"] for w in parsed], [1, 2, 3])
        self.assertTrue(parsed[0]["focused"])

    def test_invalid_tree(self):
        from lde.system.sway_ipc import parse_windows

        self.assertEqual(parse_windows({}), [])
        self.assertEqual(parse_windows(None), [])


class NullSwayTests(unittest.TestCase):
    def test_null_sway_records_commands(self):
        from lde.system.sway_ipc import NullSway

        sway = NullSway()
        self.assertTrue(sway.command_ok("focus next"))
        self.assertEqual(sway.commands, ["focus next"])
        self.assertFalse(sway.connected)
        self.assertEqual(sway.get_tree(), {})


if __name__ == "__main__":
    unittest.main()
