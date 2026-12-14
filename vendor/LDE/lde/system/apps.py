"""Обнаружение приложений по стандарту freedesktop .desktop.

Читаются каталоги XDG_DATA_DIRS; уважаются ``Hidden``, ``NoDisplay``,
``OnlyShowIn``/``NotShowIn`` и локаль ``.local``. Ничего не скачивается.
"""

from __future__ import annotations

import os
import pathlib
import shlex

from . import proc

DEFAULT_DIRS = (
    "/usr/local/share/applications",
    "/usr/share/applications",
    "/usr/local/share/flatpak/exports/share/applications",
    "/var/lib/flatpak/exports/share/applications",
)


class App:
    __slots__ = ("app_id", "name", "generic_name", "comment", "icon", "exec_line",
                 "categories", "terminal", "path", "keywords", "hidden", "no_display")

    def __init__(self, app_id, name, generic_name="", comment="", icon="app",
                 exec_line="", categories=(), terminal=False, path=""):
        self.app_id = app_id
        self.name = name
        self.generic_name = generic_name
        self.comment = comment
        self.icon = icon
        self.exec_line = exec_line
        self.categories = tuple(categories)
        self.terminal = bool(terminal)
        self.path = path
        self.keywords = []
        self.hidden = False
        self.no_display = False

    def launch(self, env: dict | None = None) -> bool:
        argv = launch_argv(self.exec_line)
        if not argv:
            return False
        if self.terminal:
            terminal = _first_available(("foot", "alacritty", "kitty", "xterm", "st"))
            if terminal:
                argv = [terminal, "-e"] + argv
            else:
                proc.log("terminal emulator missing; starting app without terminal")
        return proc.spawn(argv, env=env)

    def search_text(self) -> str:
        return " ".join(
            (self.name, self.generic_name, self.comment,
             " ".join(self.categories), " ".join(self.keywords))
        ).lower()

    def to_dict(self) -> dict:
        return {
            "app_id": self.app_id,
            "name": self.name,
            "comment": self.comment,
            "icon": self.icon,
            "categories": list(self.categories),
            "exec": self.exec_line,
            "terminal": self.terminal,
        }

    def __repr__(self):  # pragma: no cover
        return f"App({self.app_id!r}, {self.name!r})"


def _first_available(names):
    for name in names:
        if proc.which(name):
            return name
    return None


def application_dirs() -> list[pathlib.Path]:
    override = os.environ.get("LDE_APPLICATIONS_DIR")
    if override:
        return [pathlib.Path(p) for p in override.split(os.pathsep) if p]
    dirs = []
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share"
    )
    dirs.append(os.path.join(data_home, "applications"))
    # Flatpak user exports are a sibling of applications/, not below it.
    # Include them explicitly as well as honoring XDG_DATA_DIRS set by the
    # installed ZenOS session.
    dirs.append(os.path.join(data_home, "flatpak", "exports", "share", "applications"))
    data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    for entry in data_dirs.split(":"):
        if entry:
            dirs.append(os.path.join(entry, "applications"))
    dirs.extend(DEFAULT_DIRS)
    unique = []
    for directory in dirs:
        path = pathlib.Path(directory)
        if path not in unique:
            unique.append(path)
    return unique


def _current_desktops() -> list[str]:
    value = os.environ.get("XDG_CURRENT_DESKTOP", "LDE")
    return [v.strip().lower() for v in value.split(":") if v.strip()] or ["lde"]


def parse_desktop_file(path: pathlib.Path) -> App | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    # Локаль по спецификации: язык_СТРАНА.ОСТРОВЫ@МОДИФИКАТОР, затем язык, затем C.
    language = language_tag()
    localized_prefixes = [f"{code}[" for code in _locale_chain(language)]

    entry: dict[str, str] = {}
    localized: dict[str, str] = {}
    in_entry = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            in_entry = line == "[Desktop Entry]"
            continue
        if not in_entry or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if "[" in key:
            localized.setdefault(key, value)
        elif key in ("Name", "GenericName", "Comment", "Icon", "Exec", "TryExec",
                     "Categories", "Keywords", "Terminal", "NoDisplay", "Hidden",
                     "OnlyShowIn", "NotShowIn", "Type", "Path"):
            entry[key] = value

    if entry.get("Type", "Application") != "Application":
        return None
    if entry.get("Hidden", "").lower() == "true":
        return None

    name = _localized(localized, entry, "Name", local_prefixes=localized_prefixes).strip()
    if not name:
        return None

    exec_line = entry.get("Exec", "").strip()
    if not exec_line:
        return None
    try_exec = entry.get("TryExec", "").strip()
    if try_exec and not _executable_exists(try_exec):
        return None

    shown = (entry.get("OnlyShowIn", "") or "").lower()
    if shown:
        allowed = {v.strip() for v in shown.split(";") if v.strip()}
        if not allowed.intersection(_current_desktops()):
            return None
    hidden_in = (entry.get("NotShowIn", "") or "").lower()
    if hidden_in:
        blocked = {v.strip() for v in hidden_in.split(";") if v.strip()}
        if blocked.intersection(_current_desktops()):
            return None

    app = App(
        app_id=path.stem,
        name=name,
        generic_name=_localized(localized, entry, "GenericName", local_prefixes=localized_prefixes),
        comment=_localized(localized, entry, "Comment", local_prefixes=localized_prefixes),
        icon=entry.get("Icon", "app"),
        exec_line=exec_line,
        categories=[c for c in entry.get("Categories", "").split(";") if c],
        terminal=entry.get("Terminal", "false").lower() == "true",
        path=str(path),
    )
    app.keywords = [k for k in entry.get("Keywords", "").split(";") if k]
    app.hidden = False
    app.no_display = entry.get("NoDisplay", "false").lower() == "true"
    return app


def language_tag() -> str:
    """Текущий язык интерфейса, с приоритетом надёжно сохранённой настройке LDE."""
    from lde.i18n import current_language, language_is_explicit

    if language_is_explicit():
        from lde.i18n import locale_for_language

        return locale_for_language().split(".", 1)[0]
    for name in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        value = (os.environ.get(name) or "").strip()
        if value:
            value = value.split(".")[0].split("@")[0]
            if value and value not in ("C", "POSIX"):
                return value.replace("-", "_")
    return ""


def _locale_chain(tag: str) -> list[str]:
    """Цепочка вариантов: ru_RU → ru; плюс @modifier и кодировка уже отрезаны."""
    chain = []
    if not tag:
        return chain
    chain.append(tag)
    short = tag.split("_")[0]
    if short and short != tag:
        chain.append(short)
    return chain


def _localized(localized, entry, key, local_prefixes=()):
    for prefix in local_prefixes:                 # ["ru[", "ru[RU["...]
        wanted = f"{key}[{prefix[:-1]}]"          # Name[ru_RU]
        if wanted in localized:
            return localized[wanted]
    return entry.get(key, "")


def _executable_exists(name: str) -> bool:
    if os.path.isabs(name):
        return os.access(name, os.X_OK)
    return proc.which(name) is not None


def launch_argv(exec_line: str) -> list[str]:
    """Очищает строку Exec от field codes по спецификации .desktop."""
    if not exec_line:
        return []
    try:
        tokens = shlex.split(exec_line)
    except ValueError:
        return []
    result = []
    for token in tokens:
        if token in ("%f", "%F", "%u", "%U", "%d", "%D", "%n", "%N", "%i"):
            continue
        if "%" in token:
            token = token.replace("%f", "").replace("%u", "").replace("%F", "").replace("%U", "")
            if not token:
                continue
        result.append(token)
    return result


class AppIndex:
    """Индекс приложений с поиском и категориями."""

    CATEGORY_GROUPS = {
        "Интернет": ("Network", "WebBrowser", "Email", "Chat", "InstantMessaging",
                     "FileTransfer", "RemoteAccess", "News"),
        "Работа": ("Office", "WordProcessor", "Spreadsheet", "Presentation",
                   "TextEditor", "Calendar", "Dictionary", "ProjectManagement"),
        "Графика": ("Graphics", "ImageViewer", "Photo", "2DGraphics", "VectorGraphics",
                    "RasterGraphics", "Scanning"),
        "Мультимедиа": ("AudioVideo", "Audio", "Video", "Player", "Recorder",
                        "AudioVideoEditing"),
        "Система": ("System", "Settings", "Utility", "TerminalEmulator", "FileManager",
                    "Monitor", "PackageManager", "Security", "Accessibility"),
        "Игры": ("Game", "Amusement"),
        "Разработка": ("Development", "IDE", "Debugger", "RevisionControl",
                       "Building", "WebDevelopment"),
    }

    def __init__(self, dirs=None, apps=None):
        self._explicit_apps = apps
        self._builtin_apps: list[App] = []
        self.dirs = [pathlib.Path(d) for d in (dirs or [])]
        self.apps: list[App] = []
        self.reload()

    def set_builtin_apps(self, apps) -> None:
        """Устанавливает служебные пункты, сохраняя их при повторном скане."""
        self._builtin_apps = list(apps or [])
        self.reload()

    def reload(self) -> None:
        if self._explicit_apps is not None:
            self.apps = [*self._builtin_apps, *self._explicit_apps]
            return
        seen: dict[str, App] = {}
        for directory in (self.dirs or application_dirs()):
            if not directory.is_dir():
                continue
            try:
                entries = sorted(directory.glob("*.desktop"))
            except OSError:
                continue
            for path in entries:
                app = parse_desktop_file(path)
                if app is None:
                    continue
                # Первый найденный каталог имеет приоритет по XDG.
                seen.setdefault(app.app_id, app)
        apps = [a for a in seen.values() if not a.no_display]
        apps.sort(key=lambda a: (a.name.lower(), a.app_id))
        self.apps = [*self._builtin_apps, *apps]

    def visible(self, show_hidden=False) -> list[App]:
        return [a for a in self.apps if show_hidden or not a.no_display]

    def search(self, query: str) -> list[App]:
        query = (query or "").strip().lower()
        apps = self.visible()
        if not query:
            return apps
        scored = []
        for app in apps:
            text = app.search_text()
            name = app.name.lower()
            score = 0
            if name.startswith(query):
                score = 100
            elif query in name:
                score = 80
            elif query in text:
                score = 50
            else:
                words = query.split()
                if len(words) > 1 and all(w in text for w in words):
                    score = 40
            if score:
                scored.append((score, app.name.lower(), app))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [app for _s, _n, app in scored]

    def categories(self) -> list[str]:
        groups = []
        for group, wanted in self.CATEGORY_GROUPS.items():
            if any(set(wanted).intersection(app.categories) for app in self.visible()):
                groups.append(group)
        return groups

    def in_category(self, group: str) -> list[App]:
        wanted = set(self.CATEGORY_GROUPS.get(group, ()))
        if not wanted:
            return []
        return [a for a in self.visible() if wanted.intersection(a.categories)]

    def get(self, app_id: str) -> App | None:
        for app in self.apps:
            if app.app_id == app_id:
                return app
        return None


def builtin_apps(settings_path: str | None = None) -> list[App]:
    """Служебные приложения LDE и доступные инструменты ZenOS."""
    apps = [
        App("lde-settings", "LDE Настройки", "Параметры оболочки",
            "Оформление, панель и быстрые настройки LDE",
            "settings", "lde-settings", ["Settings", "System"]),
        App("lde-shell", "Перезапустить оболочку", "Оболочка",
            "Перезапуск панели LDE без выхода из сеанса",
            "refresh", "lde-shell --restart", ["System"]),
    ]
    # Установщик есть только в live ISO; не показываем битую ссылку после
    # завершения установки, когда его бинарный файл удалён.
    if proc.which("c-os-installer"):
        apps.append(App("c-os-installer", "Установить ZenOS на диск", "Установщик",
                        "Графический установщик ZenOS", "app", "c-os-installer",
                        ["System", "PackageManager"]))
    apps.append(App("lde-preview", "LDE Studio", "Превью интерфейса",
                    "Просмотр интерфейса LDE и скриншоты", "display", "lde-preview",
                    ["Graphics"]))
    return apps
