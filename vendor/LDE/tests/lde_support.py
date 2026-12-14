"""Общие фикстуры для тестов LDE: временные приложения и окружение."""

from __future__ import annotations

import pathlib
import shutil
import tempfile
import unittest


DESKTOP_ENTRIES = {
    "foot.desktop": """[Desktop Entry]
Type=Application
Name=Foot
Comment=Терминал
Icon=utilities-terminal
Exec=foot
Categories=System;TerminalEmulator;
""",
    "firefox.desktop": """[Desktop Entry]
Type=Application
Name=Firefox
Comment=Веб-браузер
Icon=web-browser
Exec=firefox %u
Categories=Network;WebBrowser;
""",
    "files.desktop": """[Desktop Entry]
Type=Application
Name=Файлы
Comment=Менеджер файлов
Icon=system-file-manager
Exec=thunar %F
Categories=System;FileManager;
""",
    "kate.desktop": """[Desktop Entry]
Type=Application
Name=Тексты
Comment=Редактор
Icon=accessories-text-editor
Exec=kate
Categories=Utility;TextEditor;
""",
    "hidden.desktop": """[Desktop Entry]
Type=Application
Name=Скрытое
Exec=hidden-app
Hidden=true
""",
    "nodisplay.desktop": """[Desktop Entry]
Type=Application
Name=Служебное
Exec=service-app
NoDisplay=true
""",
    "terminal.desktop": """[Desktop Entry]
Type=Application
Name=Терминальная программа
Exec=some-cli --flag %f
Terminal=true
Categories=Development;
""",
    "nofile.desktop": """[Desktop Entry]
Type=Application
Name=Без Exec
Icon=x
""",
    "broken.desktop": "это не desktop-файл",
    "link.desktop": """[Desktop Entry]
Type=Link
Name=Ссылка
URL=https://example.invalid
""",
    "ru.desktop": """[Desktop Entry]
Type=Application
Name=Notes
Name[ru]=Заметки
Comment=Notes app
Comment[ru]=Приложение заметок
Exec=notes
Categories=Utility;
""",
}


class LdeTestCase(unittest.TestCase):
    """База: временный каталог приложений, конфиг и env-переменные."""

    def setUp(self):
        from lde.i18n import clear_language

        clear_language()
        self.tmp = tempfile.TemporaryDirectory(prefix="lde-test-")
        self.root = pathlib.Path(self.tmp.name)
        self.apps_dir = self.root / "applications"
        self.apps_dir.mkdir()
        for name, content in DESKTOP_ENTRIES.items():
            (self.apps_dir / name).write_text(content, encoding="utf-8")
        self.config_path = self.root / "settings.json"
        self._env = {}
        self.set_env("LDE_APPLICATIONS_DIR", str(self.apps_dir))
        self.set_env("LDE_CONFIG", str(self.config_path))
        self.set_env("LDE_QUIET", "1")
        self.set_env("LANG", "ru_RU.UTF-8")

    def tearDown(self):
        for key, value in self._env.items():
            import os

            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def set_env(self, key, value):
        import os

        self._env.setdefault(key, os.environ.get(key))
        os.environ[key] = value

    # --- фабрики -------------------------------------------------------
    def desktop(self, width=1280, height=720, sway=None, **settings):
        from lde.cli import make_desktop
        from lde.config import Settings

        config = Settings(self.config_path)
        for section, values in settings.items():
            for key, value in values.items():
                config.data[section][key] = value
        desktop = make_desktop(config, sway=sway)
        desktop.resize(width, height)
        return desktop

    def click(self, desktop, x, y):
        """Клик «как мышью»: сначала наведение, затем нажатие."""
        desktop.pointer_move(x, y)
        return desktop.pointer_press(x, y)

    def click_hit(self, desktop, action, data=None):
        """Клик по известному элементу по его действию (поиск по зонам)."""
        hits = desktop._all_hits()
        for hit in hits:
            if hit.action == action and (data is None or hit.data == data):
                return self.click(desktop, int((hit.x0 + hit.x1) / 2),
                                  int((hit.y0 + hit.y1) / 2))
        raise AssertionError(
            f"зона {action}:{data} не найдена; есть: "
            + ", ".join(f"{h.action}:{h.data}" for h in hits[:40])
        )

    def find_hit(self, desktop, action, data=None):
        for hit in desktop._all_hits():
            if hit.action == action and (data is None or hit.data == data):
                return hit
        return None


class RecordingSway:
    """Sway IPC, записывающий команды без реального сокета."""

    connected = True
    last_error = ""
    socket_path = "/tmp/fake-sway.sock"

    def __init__(self, windows=None, workspaces=None):
        self.commands = []
        self.windows = windows or []
        self.workspaces = workspaces or []
        self.tree_calls = 0

    def run_command(self, command):
        self.commands.append(command)
        return [{"success": True}]

    def command_ok(self, command):
        self.commands.append(command)
        return True

    def get_tree(self):
        self.tree_calls += 1
        return self.windows

    def get_workspaces(self):
        return self.workspaces

    def get_outputs(self):
        return []

    def get_version(self):
        return {"human_readable": "1.11 (mock)"}

    def add_listener(self, callback):
        self.listener = callback

    def start_event_loop(self, events=None):
        return True

    def stop(self):
        return


def window(con_id, title, app_id, focused=False, workspace="1", nodes=None):
    """Узел дерева Sway с одним окном."""
    return {
        "type": "con",
        "id": con_id,
        "name": title,
        "app_id": app_id,
        "focused": focused,
        "urgent": False,
        "nodes": nodes or [],
        "floating_nodes": [],
        "rect": {"x": 0, "y": 0, "width": 800, "height": 600},
    }


def tree(*windows, workspace_name="1"):
    """Дерево Sway: workspace → окна."""
    return {
        "type": "root",
        "nodes": [
            {
                "type": "output",
                "name": "HEADLESS-1",
                "nodes": [
                    {
                        "type": "workspace",
                        "id": 900,
                        "name": workspace_name,
                        "nodes": list(windows),
                        "floating_nodes": [],
                    }
                ],
                "floating_nodes": [],
            }
        ],
        "floating_nodes": [],
    }


def workspace(num, focused=False, name=None):
    return {
        "num": num,
        "name": name or str(num),
        "focused": focused,
        "urgent": False,
        "output": "HEADLESS-1",
        "visible": focused,
    }


def copy_fonts_available():
    return bool(shutil.which("fc-list")) or True
