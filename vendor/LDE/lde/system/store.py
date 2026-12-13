"""Каталог приложений LDE с отдельными backend-ами APK и Flatpak.

Небольшие пакеты Alpine устанавливаются системно через apk и doas/root.
Крупные приложения Flathub устанавливаются в профиль пользователя через
Flatpak; они не входят в ISO, а их размеры зависят от загруженных runtimes.
Все действия выполняются в фоновой последовательной очереди, чтобы не
блокировать UI и не запускать параллельные транзакции пакетных менеджеров.
"""

from __future__ import annotations

import os
import shlex
import shutil
import threading
import time
from dataclasses import dataclass, field

from . import proc

APK = "apk"
FLATPAK = "flatpak"
ALL_SOURCES = "all"
FLATHUB_REMOTE = "flathub"
FLATHUB_REPO_URL = "https://dl.flathub.org/repo/flathub.flatpakrepo"
FLATHUB_REPO_URLS = frozenset({
    "https://dl.flathub.org/repo",
    "https://flathub.org/repo",
})
SOURCE_OPTIONS = (
    (ALL_SOURCES, "Все"),
    (APK, "Alpine APK"),
    (FLATPAK, "Flathub"),
)
SOURCE_LABELS = {source: label for source, label in SOURCE_OPTIONS}

# Текущий снимок x86_64 package index не приложен; не выдаём дату за
# проверенный источник значений. Значения APK — прямой пакет, без зависимостей.
CATALOG_SNAPSHOT = "unverified"

# Статусы записи магазина.
IDLE = "idle"              # не установлено
QUEUED = "queued"          # в очереди на установку
INSTALLING = "installing"  # backend работает
INSTALLED = "installed"    # установлено
FAILED = "failed"          # установка не удалась (см. detail)
REMOVING = "removing"
_BUSY = (QUEUED, INSTALLING, REMOVING)


@dataclass
class Package:
    """Приложение из локального каталога магазина."""

    app_id: str
    name: str
    summary: str
    category: str
    package: str
    installed_mb: float
    icon: str = "app"
    command: str = ""
    note: str = ""
    backend: str = APK
    remote: str = FLATHUB_REMOTE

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
            "backend": self.backend,
            "remote": self.remote,
        }


# APK размеры — только размер самого apk-пакета. Зависимости устанавливает apk,
# поэтому UI отдельно предупреждает, что это не итоговый объём установки.
# Для Flathub не задаём статические размеры: app, runtimes и расширения GPU
# скачиваются по мере необходимости и могут разделяться между приложениями.
CATALOG: tuple[Package, ...] = (
    Package("mpv", "mpv", "Лёгкий видеоплеер", "Видео",
            "mpv", 3.0, "media", "mpv",
            "Нативный APK; размер без зависимостей", APK),
    Package("vlc", "VLC", "Универсальный медиаплеер", "Видео",
            "vlc", 14.0, "media", "vlc",
            "APK небольшой, но зависимости могут увеличить установку; Wayland через XWayland", APK),
    Package("kdenlive", "Kdenlive", "Многодорожечный видеоредактор", "Видео",
            "org.kde.kdenlive", 0.0, "media", "",
            "Flathub · общий runtime может использоваться другими приложениями", FLATPAK),
    Package("shotcut", "Shotcut", "Видеоредактор с открытым кодом", "Видео",
            "org.shotcut.Shotcut", 0.0, "media", "",
            "Flathub · размер зависит от runtime и зависимостей", FLATPAK),
    Package("obs-studio", "OBS Studio", "Запись экрана и стриминг", "Видео",
            "com.obsproject.Studio", 0.0, "display", "",
            "Для захвата экрана в Sway нужны PipeWire и xdg-desktop-portal-wlr", FLATPAK),
    Package("handbrake-gtk", "HandBrake", "Транскодирование видео", "Видео",
            "fr.handbrake.ghb", 0.0, "media", "",
            "Flathub · размер зависит от runtime и зависимостей", FLATPAK),
    Package("audacity", "Audacity", "Многодорожечный аудиоредактор", "Аудио",
            "org.audacityteam.Audacity", 0.0, "music", "",
            "Flathub · для аудио используется системный PipeWire", FLATPAK),
    Package("gimp", "GIMP", "Растровый редактор изображений", "Графика",
            "org.gimp.GIMP", 0.0, "image", "",
            "Flathub · размер зависит от runtime и зависимостей", FLATPAK),
    Package("inkscape", "Inkscape", "Векторный редактор SVG", "Графика",
            "org.inkscape.Inkscape", 0.0, "palette", "",
            "Flathub · размер зависит от runtime и зависимостей", FLATPAK),
    Package("blender", "Blender", "3D-моделирование и анимация", "Графика",
            "org.blender.Blender", 0.0, "display", "",
            "Крупное приложение; GPU-ускорение зависит от драйвера хоста", FLATPAK),
    Package("libreoffice", "LibreOffice", "Офисный пакет", "Офис",
            "org.libreoffice.LibreOffice", 0.0, "text-editor", "",
            "Flathub · размер зависит от runtime и выбранных компонентов", FLATPAK),
    Package("steam", "Steam", "Игровой клиент; игры загружаются отдельно", "Игры",
            "com.valvesoftware.Steam", 0.0, "display", "",
            "Flathub · клиент и runtimes устанавливаются только по запросу; игры не входят", FLATPAK),
    Package("org.videolan.VLC", "VLC (Flathub)", "Изолированная сборка медиаплеера", "Видео",
            "org.videolan.VLC", 0.0, "media", "",
            "Отдельная Flatpak-сборка; в Alpine APK также доступен лёгкий VLC", FLATPAK),
)

CATALOG_BY_ID = {item.app_id: item for item in CATALOG}
CATEGORIES = ("Все", "Видео", "Аудио", "Графика", "Офис", "Игры")


@dataclass
class StoreEntry:
    """Состояние одного приложения в магазине."""

    app_id: str
    status: str = IDLE
    detail: str = ""
    progress: float = 0.0
    updated: float = field(default_factory=time.time)


class PackageStore:
    """Единая очередь UI над системным apk и пользовательским Flatpak."""

    def __init__(self, runner=None, apk: str | None = None,
                 prefix: tuple[str, ...] | None = None,
                 flatpak: str | None = None):
        self._runner = runner or proc.run          # подменяется в тестах
        self._apk = apk if apk is not None else shutil.which("apk")
        self._flatpak = flatpak if flatpak is not None else shutil.which("flatpak")
        self._prefix = prefix                      # None → подбираем только для apk
        self._lock = threading.Lock()
        self._queue: list[tuple[str, str]] = []    # (action, app_id)
        self._thread: threading.Thread | None = None
        self._on_done = None
        self.entries: dict[str, StoreEntry] = {
            item.app_id: StoreEntry(item.app_id) for item in CATALOG
        }
        self.last_error = ""
        if self._apk or self._flatpak:
            self.refresh_installed()

    # --- доступность ---------------------------------------------------
    def privilege_prefix(self) -> tuple[str, ...] | None:
        """Как получить права на системную запись в базу apk."""
        if os.geteuid() == 0:
            return ()
        for tool in ("doas", "sudo"):
            if shutil.which(tool):
                return (tool,)
        return None

    def can_install_backend(self, backend: str) -> tuple[bool, str]:
        """Проверяет доступность ровно одного backend-а."""
        if backend == APK:
            if not self._apk:
                return False, "apk не найден — Alpine APK недоступен"
            if self._prefix is None:
                self._prefix = self.privilege_prefix()
            if self._prefix is None:
                return False, "для Alpine APK нужны права root (doas/sudo)"
            return True, ""
        if backend == FLATPAK:
            if not self._flatpak:
                return False, "flatpak не найден — установите ZenOS на диск для Flathub"
            return True, ""
        return False, "неизвестный источник приложения"

    def can_install(self, app_id: str | None = None) -> tuple[bool, str]:
        """Можно ли установить запись или хотя бы один источник каталога."""
        if app_id is not None:
            item = CATALOG_BY_ID.get(app_id)
            if item is None:
                return False, "нет такого приложения в каталоге"
            return self.can_install_backend(item.backend)

        backends = {item.backend for item in CATALOG}
        errors = []
        for backend in (APK, FLATPAK):
            if backend not in backends:
                continue
            ok, reason = self.can_install_backend(backend)
            if ok:
                return True, ""
            errors.append(reason)
        return False, "; ".join(errors) or "каталог приложений пуст"

    # --- чтение базы ---------------------------------------------------
    def refresh_installed(self) -> None:
        """Сверяет состояние apk и пользовательской установки Flatpak."""
        installed_by_backend: dict[str, set[str]] = {}

        apk_items = [item for item in CATALOG if item.backend == APK]
        if self._apk and apk_items:
            rc, out, _err = self._runner(
                [self._apk, "info", "-e", *(item.package for item in apk_items)],
                timeout=8,
            )
            if rc == 0 or out:
                installed_by_backend[APK] = set((out or "").split())

        flatpak_items = [item for item in CATALOG if item.backend == FLATPAK]
        if self._flatpak and flatpak_items:
            rc, out, _err = self._runner(
                [self._flatpak, "--user", "list", "--app", "--columns=application"],
                timeout=12,
            )
            if rc == 0:
                installed_by_backend[FLATPAK] = set((out or "").split())

        with self._lock:
            for item in CATALOG:
                if item.backend not in installed_by_backend:
                    continue
                entry = self.entries[item.app_id]
                if entry.status in (*_BUSY, FAILED):
                    continue
                entry.status = (INSTALLED if item.package in installed_by_backend[item.backend]
                                else IDLE)
                entry.detail = "" if entry.status == INSTALLED else ""
                entry.progress = 1.0 if entry.status == INSTALLED else 0.0
                entry.updated = time.time()

    def is_installed(self, app_id: str) -> bool:
        entry = self.entries.get(app_id)
        return bool(entry and entry.status == INSTALLED)

    def status(self, app_id: str) -> StoreEntry:
        with self._lock:
            return self.entries[app_id] if app_id in self.entries else StoreEntry(app_id)

    def busy(self) -> bool:
        with self._lock:
            return any(entry.status in _BUSY for entry in self.entries.values())

    def installed_count(self) -> int:
        with self._lock:
            return sum(1 for entry in self.entries.values() if entry.status == INSTALLED)

    def installed_size_mb(self) -> float:
        """Сумма известных прямых размеров APK, без зависимостей и Flatpak."""
        total = 0.0
        with self._lock:
            for item in CATALOG:
                if (item.backend == APK and item.installed_mb > 0
                        and self.entries[item.app_id].status == INSTALLED):
                    total += item.installed_mb
        return total

    # --- действия ------------------------------------------------------
    def install(self, app_id: str) -> tuple[bool, str]:
        item = CATALOG_BY_ID.get(app_id)
        if item is None:
            return False, "нет такого приложения в каталоге"
        ok, reason = self.can_install_backend(item.backend)
        if not ok:
            return False, reason
        return self._enqueue("install", app_id)

    def remove(self, app_id: str) -> tuple[bool, str]:
        item = CATALOG_BY_ID.get(app_id)
        if item is None:
            return False, "нет такого приложения в каталоге"
        ok, reason = self.can_install_backend(item.backend)
        if not ok:
            return False, reason
        if not self.is_installed(app_id):
            return False, "пакет не установлен"
        return self._enqueue("remove", app_id)

    def _enqueue(self, action: str, app_id: str) -> tuple[bool, str]:
        with self._lock:
            entry = self.entries[app_id]
            if action == "install":
                if entry.status == INSTALLED:
                    return False, "приложение уже установлено"
                if entry.status in _BUSY:
                    return False, "уже в очереди"
                entry.status = QUEUED
                entry.detail = "в очереди"
                entry.progress = 0.05
            else:
                if entry.status != INSTALLED:
                    return False, "приложение не установлено или уже обрабатывается"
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
        if item.backend == APK:
            rc, out, err = self._run_apk(action, item)
        elif item.backend == FLATPAK:
            rc, out, err = self._run_flatpak(action, item)
        else:  # Защита на случай некорректной записи каталога.
            rc, out, err = 2, "", "неизвестный источник приложения"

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
                lines = [line.strip() for line in (err or out or "").splitlines()
                         if line.strip()]
                message = next((line for line in lines if "ERROR" in line.upper()),
                               lines[0] if lines else "")
                entry.detail = (message or f"backend вернул {rc}")[:120]
                self.last_error = entry.detail

        if self._on_done is not None:
            try:
                self._on_done(app_id, ok)
            except Exception as error:  # pragma: no cover - защитный путь
                proc.log(f"store callback failed: {error}")

    def _run_apk(self, action: str, item: Package):
        prefix = self._prefix if self._prefix is not None else ()
        if action == "install":
            argv = [*prefix, self._apk, "add", "--no-interactive", item.package]
        else:
            argv = [*prefix, self._apk, "del", item.package]
        self._set(item.app_id, progress=0.5)
        return self._runner(argv, timeout=600)

    def _run_flatpak(self, action: str, item: Package):
        if action == "install":
            self._set(item.app_id, detail="проверка Flathub…", progress=0.35)
            ok, error = self._ensure_flathub(item.remote)
            if not ok:
                return 1, "", error
            argv = [self._flatpak, "--user", "install", "--noninteractive",
                    "--assumeyes", item.remote, item.package]
            self._set(item.app_id, detail="установка из Flathub…", progress=0.55)
            return self._runner(argv, timeout=3600)

        # Намеренно не используем --delete-data: удаление приложения не должно
        # стирать пользовательские документы и настройки без отдельного согласия.
        argv = [self._flatpak, "--user", "uninstall", "--noninteractive",
                "--assumeyes", item.package]
        self._set(item.app_id, detail="удаление из профиля…", progress=0.55)
        return self._runner(argv, timeout=600)

    def _ensure_flathub(self, remote: str) -> tuple[bool, str]:
        """Добавляет только официальный пользовательский Flathub remote.

        Если имя уже занято другим URL, Store отказывается ставить приложение
        из него: существующую конфигурацию пользователя не перезаписываем.
        """
        rc, out, err = self._runner(
            [self._flatpak, "--user", "remotes", "--columns=name,url"],
            timeout=20,
        )
        if rc != 0:
            return False, _error_text(err, out, "не удалось проверить Flatpak remotes")
        remotes = _parse_remotes(out)
        existing_url = remotes.get(remote)
        if existing_url is not None:
            if _is_flathub_url(existing_url):
                return True, ""
            return False, (
                f"Источник {remote} уже зарегистрирован с другим адресом; "
                "Store не будет использовать его как Flathub"
            )

        rc, out, err = self._runner(
            [self._flatpak, "--user", "remote-add", "--if-not-exists",
             remote, FLATHUB_REPO_URL],
            timeout=120,
        )
        if rc != 0:
            return False, _error_text(err, out, "не удалось добавить Flathub")

        rc, out, err = self._runner(
            [self._flatpak, "--user", "remotes", "--columns=name,url"],
            timeout=20,
        )
        if rc != 0:
            return False, _error_text(err, out, "не удалось проверить адрес Flathub")
        if not _is_flathub_url(_parse_remotes(out).get(remote, "")):
            return False, "адрес Flathub не прошёл проверку"
        return True, ""

    def _set(self, app_id: str, **fields) -> None:
        with self._lock:
            entry = self.entries[app_id]
            for key, value in fields.items():
                setattr(entry, key, value)
            entry.updated = time.time()

    # --- запуск --------------------------------------------------------
    def launch(self, app_id: str, env: dict | None = None) -> tuple[bool, str]:
        """Запускает приложение из его backend-а."""
        item = CATALOG_BY_ID.get(app_id)
        if item is None:
            return False, "нет такого приложения"
        if not self.is_installed(app_id):
            return False, "сначала установите приложение"
        if item.backend == FLATPAK:
            if not self._flatpak:
                return False, "flatpak не найден"
            argv = [self._flatpak, "--user", "run", item.package]
        else:
            if not item.command:
                return False, f"у {item.name} несколько программ — запустите из меню"
            argv = [item.command]
        if proc.spawn(argv, env=env):
            return True, f"Запускаю {item.name}"
        return False, f"не удалось запустить {item.name}"

    def search(self, query: str, category: str = "Все",
               backend: str = ALL_SOURCES) -> list[Package]:
        text = (query or "").strip().lower()
        result = []
        for item in CATALOG:
            if backend not in (ALL_SOURCES, APK, FLATPAK):
                return []
            if backend != ALL_SOURCES and item.backend != backend:
                continue
            if category and category != "Все" and item.category != category:
                continue
            searchable = " ".join((
                item.name, item.summary, item.package, item.category,
                SOURCE_LABELS.get(item.backend, item.backend), item.remote,
            )).lower()
            if text and text not in searchable:
                continue
            result.append(item)
        return result

    def categories(self) -> tuple[str, ...]:
        return CATEGORIES


def _parse_remotes(output: str) -> dict[str, str]:
    remotes = {}
    for line in (output or "").splitlines():
        fields = line.strip().split(None, 1)
        if len(fields) == 2 and fields[0].lower() != "name":
            remotes[fields[0]] = fields[1].strip()
    return remotes


def _is_flathub_url(url: str) -> bool:
    return (url or "").strip().rstrip("/") in FLATHUB_REPO_URLS


def _error_text(stderr: str, stdout: str, fallback: str) -> str:
    lines = [line.strip() for line in (stderr or stdout or "").splitlines()
             if line.strip()]
    return (lines[0] if lines else fallback)[:120]


def size_text(mb: float) -> str:
    """Человекочитаемый размер прямого APK-пакета."""
    if mb <= 0:
        return "размер зависит от runtime"
    if mb < 100:
        return f"{mb:.1f} МБ"
    return f"{mb:.0f} МБ"


def shell_quote(argv) -> str:
    """Команда для показа пользователю (кнопка «скопировать»/тост)."""
    return " ".join(shlex.quote(part) for part in argv)


__all__ = [
    "CATALOG", "CATALOG_BY_ID", "CATEGORIES", "CATALOG_SNAPSHOT",
    "Package", "PackageStore", "StoreEntry",
    "APK", "FLATPAK", "ALL_SOURCES", "SOURCE_OPTIONS", "SOURCE_LABELS",
    "FLATHUB_REMOTE", "FLATHUB_REPO_URL",
    "IDLE", "QUEUED", "INSTALLING", "INSTALLED", "FAILED", "REMOVING",
    "size_text", "shell_quote",
]
