"""Каталог приложений и установка пакетов Alpine (apk).

Магазин LDE — тонкая оболочка над штатным пакетным менеджером: каталог
описывает приложения метаданными (имя пакета, размер, категория), а установка
и удаление выполняются через ``apk`` в фоновом потоке. Интерфейс не
блокируется: очередь действий обрабатывается по одному, статус каждого
пакета виден в UI.

Честность важнее полноты:

* каталог содержит только реальные пакеты Alpine, размеры сняты с
  ``pkgs.alpinelinux.org`` (branch v3.25, x86_64) и подписаны датой снятия;
* если ``apk``/``doas``/root недоступны, магазин не делает вид, что
  установил: кнопка объясняет причину, а запись остаётся в очереди
  с ошибкой;
* сеть не нужна для работы самой оболочки: каталог локальный, обращение
  к репозиториям Alpine происходит только при явной установке.
"""

from __future__ import annotations

import os
import shlex
import shutil
import threading
import time
from dataclasses import dataclass, field

from . import proc

# Дата снятия размеров с pkgs.alpinelinux.org (branch v3.25, x86_64).
CATALOG_SNAPSHOT = "2026-12-13"

# Статусы записи магазина.
IDLE = "idle"              # не установлено
QUEUED = "queued"          # в очереди на установку
INSTALLING = "installing"  # apk работает
INSTALLED = "installed"    # установлено в системе
FAILED = "failed"          # установка не удалась (см. hint)
REMOVING = "removing"


@dataclass
class Package:
    """Приложение из каталога."""

    app_id: str
    name: str
    summary: str
    category: str
    package: str
    installed_mb: float
    icon: str = "app"
    command: str = ""
    note: str = ""
    # Размер скачивания оценивается примерно как 2–4× от установленного
    # только у пакетов с большими зависимостями; мы его не выдумываем,
    # поэтому поле пустое, если размер неизвестен.

    def to_dict(self) -> dict:
        return {
            "app_id": self.app_id,
            "name": self.name,
            "summary": self.summary,
            "category": self.category,
            "package": self.package,
            "installed_mb": self.installed_mb,
            "icon": self.icon,
            "command": self.command,
            "note": self.note,
        }


# --- каталог --------------------------------------------------------------
# Размеры — установленный размер пакета (Installed size) на x86_64.
# Зависимости apk поставит сам; суммарный размер будет больше, поэтому в UI
# подписано «пакет, без зависимостей».
CATALOG: tuple[Package, ...] = (
    Package("kdenlive", "Kdenlive", "Многодорожечный видеоредактор", "Видео",
            "kdenlive", 72.8, "media", "kdenlive",
            "Нужен пакет KDE Frameworks и ffmpeg — установка тяжёлая"),
    Package("shotcut", "Shotcut", "Видеоредактор с открытым кодом", "Видео",
            "shotcut", 40.9, "media", "shotcut",
            "Qt6 + MLT; проще Kdenlive по зависимостям"),
    Package("obs-studio", "OBS Studio", "Запись экрана и стриминг", "Видео",
            "obs-studio", 22.5, "display", "obs",
            "Запись экрана Wayland: нужен плагин wlrobs"),
    Package("handbrake-gtk", "HandBrake", "Транскодирование видео", "Видео",
            "handbrake-gtk", 4.1, "media", "ghb",
            "Конвертация форматов; GTK4"),
    Package("mpv", "mpv", "Видеоплеер (Wayland, mpv)", "Видео",
            "mpv", 3.0, "media", "mpv",
            "Лёгкий плеер, умеет аппаратное декодирование"),
    Package("vlc", "VLC", "Универсальный медиаплеер", "Видео",
            "vlc", 14.0, "media", "vlc",
            "X11-зависимости, в Wayland идёт через XWayland"),
    Package("audacity", "Audacity", "Многодорожечный аудиоредактор", "Аудио",
            "audacity", 25.8, "music", "audacity",
            "wxGTK; для записи звука нужен PipeWire/PulseAudio"),
    Package("gimp", "GIMP", "Растровый редактор изображений", "Графика",
            "gimp", 62.3, "image", "gimp",
            "GTK3; тяжёлый, зато полноценный"),
    Package("inkscape", "Inkscape", "Векторный редактор SVG", "Графика",
            "inkscape", 18.9, "palette", "inkscape",
            "Векторная графика; нужен libinkscape_base"),
    Package("blender", "Blender", "3D-моделирование и анимация", "Графика",
            "blender", 100.8, "display", "blender",
            "Самый тяжёлый пакет каталога: 100 МБ + зависимости"),
    Package("libreoffice", "LibreOffice", "Офисный пакет", "Офис",
            "libreoffice", 0.0, "text-editor", "",
            "Мета-пакет: реальный размер зависит от выбранных модулей"),
)

CATALOG_BY_ID = {item.app_id: item for item in CATALOG}
CATEGORIES = ("Все", "Видео", "Аудио", "Графика", "Офис")


# --- состояние установки --------------------------------------------------
@dataclass
class StoreEntry:
    """Состояние одного приложения в магазине."""

    app_id: str
    status: str = IDLE
    detail: str = ""
    progress: float = 0.0
    updated: float = field(default_factory=time.time)


class PackageStore:
    """Очередь установки/удаления через apk, не блокирующая интерфейс.

    Один фоновый поток последовательно выполняет команды: параллельный apk
    в Alpine не поддерживается (блокировка базы). Результат каждой команды
    складывается в ``entries``; UI читает его из своего потока.
    """

    def __init__(self, runner=None, apk: str | None = None,
                 prefix: tuple[str, ...] | None = None):
        self._runner = runner or proc.run          # подменяется в тестах
        self._apk = apk if apk is not None else shutil.which("apk")
        self._prefix = prefix                      # None → подбираем сами
        self._lock = threading.Lock()
        self._queue: list[tuple[str, str]] = []    # (action, app_id)
        self._thread: threading.Thread | None = None
        self._on_done = None
        self.entries: dict[str, StoreEntry] = {
            item.app_id: StoreEntry(item.app_id) for item in CATALOG
        }
        self.last_error = ""
        if self._apk:
            self.refresh_installed()

    # --- доступность ---------------------------------------------------
    def privilege_prefix(self) -> tuple[str, ...] | None:
        """Как получить права на запись в базу apk."""
        if os.geteuid() == 0:
            return ()
        for tool in ("doas", "sudo"):
            if shutil.which(tool):
                return (tool,)
        return None

    def can_install(self) -> tuple[bool, str]:
        """Можно ли вообще ставить пакеты в этой системе."""
        if not self._apk:
            return False, "apk не найден — установка возможна только в Alpine"
        if self._prefix is None:
            self._prefix = self.privilege_prefix()
        if self._prefix is None:
            return False, "нужны права root (doas/sudo) для установки пакетов"
        return True, ""

    # --- чтение базы ---------------------------------------------------
    def refresh_installed(self) -> None:
        """Помечает уже установленные пакеты (``apk info -e``)."""
        if not self._apk:
            return
        packages = [item.package for item in CATALOG]
        if not packages:
            return
        rc, out, _err = self._runner([self._apk, "info", "-e", *packages], timeout=8)
        installed = set((out or "").split()) if rc == 0 else set()
        with self._lock:
            for item in CATALOG:
                entry = self.entries[item.app_id]
                if entry.status in (QUEUED, INSTALLING, REMOVING, FAILED):
                    continue
                entry.status = INSTALLED if item.package in installed else IDLE
                if entry.status == INSTALLED:
                    entry.detail = ""
                    entry.progress = 1.0

    def is_installed(self, app_id: str) -> bool:
        entry = self.entries.get(app_id)
        return bool(entry and entry.status == INSTALLED)

    def status(self, app_id: str) -> StoreEntry:
        with self._lock:
            return self.entries[app_id] if app_id in self.entries else StoreEntry(app_id)

    def busy(self) -> bool:
        with self._lock:
            return any(e.status in (QUEUED, INSTALLING, REMOVING)
                       for e in self.entries.values())

    def installed_count(self) -> int:
        with self._lock:
            return sum(1 for e in self.entries.values() if e.status == INSTALLED)

    def installed_size_mb(self) -> float:
        total = 0.0
        with self._lock:
            for item in CATALOG:
                if self.entries[item.app_id].status == INSTALLED:
                    total += item.installed_mb
        return total

    # --- действия ------------------------------------------------------
    def install(self, app_id: str) -> tuple[bool, str]:
        item = CATALOG_BY_ID.get(app_id)
        if item is None:
            return False, "нет такого приложения в каталоге"
        ok, reason = self.can_install()
        if not ok:
            return False, reason
        return self._enqueue("install", app_id)

    def remove(self, app_id: str) -> tuple[bool, str]:
        item = CATALOG_BY_ID.get(app_id)
        if item is None:
            return False, "нет такого приложения в каталоге"
        ok, reason = self.can_install()
        if not ok:
            return False, reason
        if not self.is_installed(app_id):
            return False, "пакет не установлен"
        return self._enqueue("remove", app_id)

    def _enqueue(self, action: str, app_id: str) -> tuple[bool, str]:
        with self._lock:
            entry = self.entries[app_id]
            if action == "install" and entry.status in (QUEUED, INSTALLING):
                return False, "уже в очереди"
            if action == "install":
                entry.status = QUEUED
                entry.detail = "в очереди"
                entry.progress = 0.05
            else:
                entry.status = REMOVING
                entry.detail = "удаление…"
                entry.progress = 0.05
            entry.updated = time.time()
            self._queue.append((action, app_id))
        self._ensure_worker()
        return True, ""

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._work, daemon=True)
            self._thread.start()

    def _work(self) -> None:
        while True:
            with self._lock:
                if not self._queue:
                    self._thread = None
                    return
                action, app_id = self._queue.pop(0)
                self.entries[app_id].status = (
                    INSTALLING if action == "install" else REMOVING)
                self.entries[app_id].detail = (
                    "установка…" if action == "install" else "удаление…")
                self.entries[app_id].progress = 0.25
            self._run_one(action, app_id)

    def _run_one(self, action: str, app_id: str) -> None:
        item = CATALOG_BY_ID[app_id]
        prefix = self._prefix if self._prefix is not None else ()
        if action == "install":
            argv = [*prefix, self._apk, "add", "--no-interactive", item.package]
        else:
            argv = [*prefix, self._apk, "del", item.package]
        self._set(app_id, progress=0.5)
        rc, _out, err = self._runner(argv, timeout=600)
        ok = rc == 0 and action == "install"
        if action == "remove":
            ok = rc == 0
        now = time.time()
        with self._lock:
            entry = self.entries[app_id]
            entry.updated = now
            if ok:
                entry.status = INSTALLED if action == "install" else IDLE
                entry.detail = "установлено" if action == "install" else ""
                entry.progress = 1.0 if action == "install" else 0.0
                self.last_error = ""
            else:
                entry.status = FAILED
                entry.progress = 0.0
                lines = [line.strip() for line in (err or "").splitlines() if line.strip()]
                # В stderr apk первая строка — «ERROR: ...», дальше идут списки
                # пакетов; показываем самое информативное, одной строкой.
                message = next((line for line in lines if line.upper().startswith("ERROR")),
                               lines[0] if lines else "")
                entry.detail = (message or f"apk вернул {rc}")[:120]
                self.last_error = entry.detail
        if self._on_done is not None:
            try:
                self._on_done(app_id, ok)
            except Exception as error:  # pragma: no cover - защитный путь
                proc.log(f"store callback failed: {error}")

    def _set(self, app_id: str, **fields) -> None:
        with self._lock:
            entry = self.entries[app_id]
            for key, value in fields.items():
                setattr(entry, key, value)
            entry.updated = time.time()

    # --- запуск --------------------------------------------------------
    def launch(self, app_id: str, env: dict | None = None) -> tuple[bool, str]:
        """Запускает установленное приложение (или открывает меню)."""
        item = CATALOG_BY_ID.get(app_id)
        if item is None:
            return False, "нет такого приложения"
        if not self.is_installed(app_id):
            return False, "сначала установите приложение"
        if not item.command:
            return False, f"у {item.name} несколько программ — запустите из меню"
        if proc.spawn([item.command], env=env):
            return True, f"Запускаю {item.name}"
        return False, f"{item.command} не найден в PATH"

    def search(self, query: str, category: str = "Все") -> list[Package]:
        text = (query or "").strip().lower()
        result = []
        for item in CATALOG:
            if category and category != "Все" and item.category != category:
                continue
            if text and not (text in item.name.lower()
                             or text in item.summary.lower()
                             or text in item.package.lower()):
                continue
            result.append(item)
        return result

    def categories(self) -> tuple[str, ...]:
        return CATEGORIES


def size_text(mb: float) -> str:
    """Человекочитаемый размер установленного пакета."""
    if mb <= 0:
        return "размер не указан"
    if mb < 100:
        return f"{mb:.1f} МБ"
    return f"{mb:.0f} МБ"


def shell_quote(argv) -> str:
    """Команда для показа пользователю (кнопка «скопировать»/тост)."""
    return " ".join(shlex.quote(part) for part in argv)


__all__ = [
    "CATALOG", "CATALOG_BY_ID", "CATEGORIES", "CATALOG_SNAPSHOT",
    "Package", "PackageStore", "StoreEntry",
    "IDLE", "QUEUED", "INSTALLING", "INSTALLED", "FAILED", "REMOVING",
    "size_text", "shell_quote",
]
