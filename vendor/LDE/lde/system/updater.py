"""ZenOS release checks and safe system updater.

The desktop checks GitHub Releases without privileges. A fixed, root-owned
helper downloads the matching GitHub source archive, updates the existing
Alpine APK repositories, and installs only an explicit allow-list of ZenOS/LDE
files. User files under ``$HOME/.config`` are never read or written.
"""

from __future__ import annotations

import fcntl
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

REPOSITORY = "ehekufa/ZenOS"
API_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
VERSION_FILE = pathlib.Path("/usr/share/zenos/version")
UPDATE_HELPER = pathlib.Path("/usr/local/sbin/c-os-update")
STATUS_FILE = pathlib.Path("/run/zenos-update/status.json")
LOCK_FILE = pathlib.Path("/run/zenos-update.lock")
GLIBC_REPOSITORY = "file:///usr/share/zenos/glibc-apk"
MAX_API_BYTES = 2 * 1024 * 1024
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_UNPACKED_BYTES = 128 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 12000

_VERSION_RE = re.compile(
    r"^v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$"
)
_REPOSITORY_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_ALLOWED_GITHUB_HOSTS = {"api.github.com", "github.com", "codeload.github.com"}


class UpdateError(RuntimeError):
    """An update failed before it could be completed safely."""


@dataclass(frozen=True)
class Release:
    tag: str
    version: str
    title: str
    body: str
    url: str

    @property
    def note_lines(self) -> list[str]:
        return release_note_lines(self.body)


def _version_parts(value: str):
    match = _VERSION_RE.fullmatch(str(value or "").strip())
    if not match:
        raise UpdateError(f"неподдерживаемый номер версии: {value!r}")
    major, minor, patch = (int(match.group(i)) for i in (1, 2, 3))
    prerelease = match.group(4)
    identifiers = tuple(prerelease.split(".")) if prerelease else None
    if identifiers and any(not item for item in identifiers):
        raise UpdateError(f"неподдерживаемый номер версии: {value!r}")
    return major, minor, patch, identifiers


def normalize_version(value: str) -> str:
    """Validate a ZenOS semantic version and remove its optional leading v."""
    major, minor, patch, prerelease = _version_parts(value)
    normalized = f"{major}.{minor}.{patch}"
    if prerelease:
        normalized += "-" + ".".join(prerelease)
    return normalized


def compare_versions(left: str, right: str) -> int:
    """Compare semantic versions; return -1, 0, or 1."""
    left_parts = _version_parts(left)
    right_parts = _version_parts(right)
    left_core, right_core = left_parts[:3], right_parts[:3]
    if left_core != right_core:
        return 1 if left_core > right_core else -1
    left_pre, right_pre = left_parts[3], right_parts[3]
    if left_pre is None and right_pre is None:
        return 0
    if left_pre is None:
        return 1
    if right_pre is None:
        return -1
    for left_id, right_id in zip(left_pre, right_pre):
        if left_id == right_id:
            continue
        left_numeric, right_numeric = left_id.isdigit(), right_id.isdigit()
        if left_numeric and right_numeric:
            return 1 if int(left_id) > int(right_id) else -1
        if left_numeric != right_numeric:
            return -1 if left_numeric else 1
        return 1 if left_id > right_id else -1
    if len(left_pre) == len(right_pre):
        return 0
    return 1 if len(left_pre) > len(right_pre) else -1


def release_note_lines(body: str, limit: int = 4, width: int = 92) -> list[str]:
    """Turn GitHub markdown into short, display-safe lines for the settings UI."""
    lines = []
    for raw in str(body or "").replace("\r", "").splitlines():
        line = raw.strip()
        if not line:
            continue
        line = re.sub(r"<[^>]*>", "", line)
        line = re.sub(r"!\[([^]]*)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"^#{1,6}\s*", "", line)
        line = re.sub(r"^[-*+]\s+", "• ", line)
        line = line.replace("`", "").replace("**", "").replace("*", "")
        line = " ".join(line.split())
        if line:
            lines.append(line[:width - 1] + "…" if len(line) > width else line)
        if len(lines) >= limit:
            break
    return lines


def _checked_repository(repository: str) -> str:
    if not _REPOSITORY_RE.fullmatch(repository):
        raise UpdateError("неверно настроен источник обновлений GitHub")
    return repository


class _GitHubRedirect(urllib.request.HTTPRedirectHandler):
    """Keep tarball redirects on GitHub's API and source-download hosts."""

    def redirect_request(self, request, fp, code, message, headers, new_url):
        parts = urllib.parse.urlsplit(new_url)
        if parts.scheme != "https" or parts.hostname not in _ALLOWED_GITHUB_HOSTS:
            raise UpdateError("GitHub перенаправил загрузку на неизвестный сервер")
        return super().redirect_request(request, fp, code, message, headers, new_url)


def _open_github(url: str, timeout: float):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in _ALLOWED_GITHUB_HOSTS:
        raise UpdateError("разрешены только официальные HTTPS-адреса GitHub")
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "ZenOS-System-Updater",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    opener = urllib.request.build_opener(_GitHubRedirect())
    response = opener.open(request, timeout=timeout)
    final_host = urllib.parse.urlsplit(response.geturl()).hostname
    if final_host not in _ALLOWED_GITHUB_HOSTS:
        response.close()
        raise UpdateError("GitHub перенаправил загрузку на неизвестный сервер")
    return response


def _read_limited(response, limit: int, progress=None) -> bytes:
    length_header = response.headers.get("Content-Length", "")
    try:
        expected = int(length_header) if length_header else None
    except (TypeError, ValueError):
        expected = None
    if expected is not None and (expected < 0 or expected > limit):
        raise UpdateError("ответ GitHub превышает допустимый размер")
    chunks = []
    total = 0
    while True:
        chunk = response.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise UpdateError("загруженный файл превышает допустимый размер")
        chunks.append(chunk)
        if progress is not None:
            progress(total, expected)
    return b"".join(chunks)


def _release_from_json(payload, repository: str) -> Release:
    if not isinstance(payload, dict) or payload.get("draft") or payload.get("prerelease"):
        raise UpdateError("GitHub вернул некорректный стабильный релиз ZenOS")
    tag = payload.get("tag_name")
    if not isinstance(tag, str):
        raise UpdateError("в релизе GitHub отсутствует номер версии")
    version = normalize_version(tag)
    title = payload.get("name")
    body = payload.get("body")
    url = payload.get("html_url")
    if not isinstance(title, str) or not title.strip():
        title = f"ZenOS {tag}"
    if not isinstance(body, str):
        body = ""
    if not isinstance(url, str) or urllib.parse.urlsplit(url).hostname not in {
        "github.com",
        "www.github.com",
    }:
        url = f"https://github.com/{repository}/releases/tag/{urllib.parse.quote(tag, safe='v._+-')}"
    return Release(tag=tag, version=version, title=title[:160], body=body[:12000], url=url)


def fetch_latest_release(repository: str = REPOSITORY) -> Release | None:
    """Read the latest stable release from GitHub; no token or extra server is used."""
    repository = _checked_repository(repository)
    url = (API_URL if repository == REPOSITORY else
           f"https://api.github.com/repos/{repository}/releases/latest")
    try:
        with _open_github(url, timeout=12) as response:
            data = _read_limited(response, MAX_API_BYTES)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise UpdateError(f"GitHub ответил HTTP {error.code}") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        reason = getattr(error, "reason", error)
        raise UpdateError(f"не удалось связаться с GitHub: {reason}") from error
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise UpdateError("GitHub вернул некорректный ответ релиза") from error
    return _release_from_json(payload, repository)


def read_installed_version(version_file: pathlib.Path | str = VERSION_FILE) -> str:
    try:
        value = pathlib.Path(version_file).read_text(encoding="utf-8").strip()
        return normalize_version(value)
    except (OSError, UnicodeError, UpdateError):
        return "0.0.0"


_BUSY_STATES = {
    "checking",
    "starting",
    "downloading",
    "verifying",
    "updating_packages",
    "installing_files",
    "restarting",
}


class SystemUpdater:
    """Thread-safe updater state shared by the settings UI and its root worker."""

    def __init__(
        self,
        repository: str = REPOSITORY,
        version_file: pathlib.Path | str = VERSION_FILE,
        helper_path: pathlib.Path | str = UPDATE_HELPER,
        status_file: pathlib.Path | str = STATUS_FILE,
        live_session: bool | None = None,
        release_fetcher: Callable | None = None,
        command_runner: Callable | None = None,
        restart_shell: Callable | None = None,
    ):
        self.repository = _checked_repository(repository)
        self.version_file = pathlib.Path(version_file)
        self.helper_path = pathlib.Path(helper_path)
        self.status_file = pathlib.Path(status_file)
        self.live_session = (
            os.environ.get("C_OS_LIVE_SESSION") == "1"
            if live_session is None
            else bool(live_session)
        )
        self._release_fetcher = release_fetcher or fetch_latest_release
        self._command_runner = command_runner
        self._restart_shell = restart_shell
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._release: Release | None = None
        self._apply_started_at = 0.0
        self._apply_tag = ""
        self._apply_finished = False
        self._root_status_signature = None
        self._status = {
            "phase": "unsupported" if self.live_session else "idle",
            "progress": 0.0,
            "message": (
                "Обновление недоступно в live-сеансе; установите ZenOS на диск."
                if self.live_session else
                "Нажмите, чтобы проверить наличие новой версии."
            ),
            "current_version": read_installed_version(self.version_file),
            "latest_version": "",
            "latest_title": "",
            "notes": [],
            "release_url": "",
        }

    def supports_update(self) -> tuple[bool, str]:
        if self.live_session:
            return False, "Обновление недоступно в live-сеансе; сначала установите ZenOS на диск."
        if not self.helper_path.is_file():
            return False, "Системный помощник обновления не установлен."
        if not shutil.which("doas"):
            return False, "Не найдена команда doas для системного обновления."
        return True, ""

    def snapshot(self) -> dict:
        with self._lock:
            data = dict(self._status)
            data["notes"] = list(self._status.get("notes", []))
            data["can_install"], data["install_reason"] = self.supports_update()
            data["is_busy"] = data["phase"] in _BUSY_STATES
            return data

    def _set_status(self, **values) -> None:
        with self._lock:
            self._status.update(values)

    def start_check(self) -> tuple[bool, str]:
        if self.live_session:
            return False, "Обновление доступно только в установленной системе ZenOS."
        with self._lock:
            if self._status["phase"] in _BUSY_STATES:
                return False, "Операция обновления уже выполняется."
            self._release = None
            self._status.update(
                phase="checking",
                progress=0.0,
                message="Проверяю опубликованные версии ZenOS на GitHub…",
                latest_version="",
                latest_title="",
                notes=[],
                release_url="",
            )
            self._thread = threading.Thread(target=self._check_worker, daemon=True)
            self._thread.start()
        return True, "Проверка обновлений запущена."

    def _check_worker(self) -> None:
        try:
            release = self._release_fetcher(self.repository)
            current = read_installed_version(self.version_file)
            if release is None:
                self._set_status(
                    phase="no_release",
                    progress=0.0,
                    current_version=current,
                    message="Пока нет опубликованных стабильных обновлений ZenOS.",
                )
                return
            values = {
                "current_version": current,
                "latest_version": release.tag,
                "latest_title": release.title,
                "notes": release.note_lines,
                "release_url": release.url,
            }
            with self._lock:
                self._release = release
            if compare_versions(release.version, current) > 0:
                self._set_status(
                    **values,
                    phase="available",
                    progress=0.0,
                    message=f"Доступна новая версия ZenOS {release.tag}.",
                )
            else:
                self._set_status(
                    **values,
                    phase="current",
                    progress=0.0,
                    message=f"Установлена актуальная версия ZenOS {current}.",
                )
        except Exception as error:  # noqa: BLE001 - сеть/ответ GitHub не должны ломать LDE
            self._set_status(
                phase="failed",
                progress=0.0,
                message=f"Не удалось проверить обновления: {str(error)[:220]}",
            )

    def start_install(self) -> tuple[bool, str]:
        available, reason = self.supports_update()
        if not available:
            return False, reason
        with self._lock:
            if self._status["phase"] in _BUSY_STATES:
                return False, "Операция обновления уже выполняется."
            if self._status["phase"] != "available" or self._release is None:
                return False, "Сначала проверьте наличие обновления."
            release = self._release
            self._apply_started_at = time.time()
            self._apply_tag = release.tag
            self._apply_finished = False
            self._root_status_signature = None
            self._status.update(
                phase="starting",
                progress=0.02,
                message=f"Подготавливаю обновление ZenOS {release.tag}…",
            )
            self._thread = threading.Thread(
                target=self._apply_worker, args=(release.tag,), daemon=True
            )
            self._thread.start()
        return True, f"Обновление ZenOS {release.tag} запущено в фоне."

    def _run_helper(self, argv):
        if self._command_runner is not None:
            return self._command_runner(argv, timeout=3 * 60 * 60)
        from . import proc

        return proc.run(argv, timeout=3 * 60 * 60)

    def _restart(self) -> bool:
        if self._restart_shell is not None:
            return bool(self._restart_shell())
        from . import proc

        return proc.spawn(["lde-shell", "--restart"], detached=True)

    def _apply_worker(self, tag: str) -> None:
        argv = ["doas", str(self.helper_path), "apply", tag]
        try:
            rc, out, err = self._run_helper(argv)
        except Exception as error:  # noqa: BLE001
            rc, out, err = 1, "", str(error)
        if rc == 0:
            self._apply_finished = True
            self._set_status(
                phase="restarting",
                progress=1.0,
                message="Обновление завершено. Перезапускаю LDE; окна останутся открыты.",
            )
            if not self._restart():
                self._set_status(
                    phase="done",
                    message="Обновление завершено. Закройте и снова откройте LDE, чтобы применить изменения.",
                )
            return
        details = (err or out or "системный помощник завершился с ошибкой").strip()
        details = " ".join(details.split())[:220]
        self._apply_finished = True
        self._set_status(
            phase="failed",
            progress=0.0,
            message=f"Обновление не завершено: {details}",
        )

    def wait_for_worker(self, timeout: float | None = None) -> None:
        """Join the current worker; useful for deterministic tests and diagnostics."""
        thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def refresh(self) -> bool:
        """Refresh root-worker progress. Called from the LDE event-loop thread."""
        before = self.snapshot()
        with self._lock:
            started_at = self._apply_started_at
            tag = self._apply_tag
            finished = self._apply_finished
        if started_at and tag and not finished:
            try:
                data = json.loads(self.status_file.read_text(encoding="utf-8"))
                timestamp = float(data.get("started_at", 0))
                phase = str(data.get("phase", ""))
                version = str(data.get("version", ""))
                signature = (timestamp, phase, data.get("progress"), data.get("message"))
                if timestamp >= started_at - 1 and version == tag and signature != self._root_status_signature:
                    self._root_status_signature = signature
                    if phase in {
                        "starting", "downloading", "verifying", "updating_packages",
                        "installing_files", "complete", "failed",
                    }:
                        mapped_phase = "restarting" if phase == "complete" else phase
                        self._set_status(
                            phase=mapped_phase,
                            progress=max(0.0, min(1.0, float(data.get("progress", 0.0)))),
                            message=str(data.get("message", "Обновление выполняется…"))[:240],
                        )
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                pass
        return before != self.snapshot()


def _safe_relative_path(value: str) -> pathlib.PurePosixPath:
    path = pathlib.PurePosixPath(value)
    if path.is_absolute() or not path.parts or any(part in ("", ".", "..") for part in path.parts):
        raise UpdateError("архив обновления содержит небезопасный путь")
    if "\\" in value or "\x00" in value:
        raise UpdateError("архив обновления содержит небезопасное имя файла")
    return path


def download_release_archive(
    tag: str,
    repository: str = REPOSITORY,
    progress: Callable[[int, int | None], None] | None = None,
) -> bytes:
    """Download the source archive for a validated GitHub release tag."""
    repository = _checked_repository(repository)
    version = normalize_version(tag)
    del version  # validation only; the exact tag is retained in the GitHub URL.
    encoded_tag = urllib.parse.quote(tag, safe="v._+-")
    url = f"https://api.github.com/repos/{repository}/tarball/{encoded_tag}"
    try:
        with _open_github(url, timeout=90) as response:
            return _read_limited(response, MAX_ARCHIVE_BYTES, progress=progress)
    except urllib.error.HTTPError as error:
        raise UpdateError(f"не удалось загрузить исходники релиза GitHub (HTTP {error.code})") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        reason = getattr(error, "reason", error)
        raise UpdateError(f"ошибка загрузки релиза GitHub: {reason}") from error


_SCRIPT_TARGETS = {
    "tools/alpine/c-os-lde-session": "usr/local/bin/c-os-lde-session",
    "tools/alpine/c-os-user-session": "usr/local/sbin/c-os-user-session",
    "tools/alpine/c-os-sway-session": "usr/local/sbin/c-os-sway-session",
    "tools/alpine/c-os-update": "usr/local/sbin/c-os-update",
}
_DEFAULT_TARGETS = {
    "tools/alpine/defaults/sway-config": "etc/sway/config",
    "tools/alpine/defaults/sway-shortcuts.conf": "etc/sway/lde-shortcuts.conf",
    "tools/alpine/defaults/sway-portals.conf": "etc/xdg/xdg-desktop-portal/sway-portals.conf",
}
_COMMANDS = {"lde-shell", "lde-preview", "lde-settings", "lde-timezone"}


@dataclass
class UpdatePayload:
    version: str
    files: dict[str, tuple[bytes, int]]
    defaults: dict[str, bytes]


def extract_release_payload(archive_bytes: bytes) -> UpdatePayload:
    """Read only known ZenOS update paths from an untrusted GitHub tarball."""
    try:
        archive = tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz")
    except (tarfile.TarError, OSError) as error:
        raise UpdateError("архив релиза не является корректным gzip tar") from error
    with archive:
        members = archive.getmembers()
        if len(members) > MAX_ARCHIVE_MEMBERS:
            raise UpdateError("в архиве релиза слишком много файлов")
        unpacked = sum(max(0, member.size) for member in members if member.isfile())
        if unpacked > MAX_UNPACKED_BYTES:
            raise UpdateError("распакованный архив релиза превышает допустимый размер")
        roots = set()
        normalized = []
        for member in members:
            name = member.name
            if not isinstance(name, str) or not name:
                raise UpdateError("архив релиза содержит некорректное имя")
            path = _safe_relative_path(name.rstrip("/"))
            roots.add(path.parts[0])
            if member.issym() or member.islnk() or member.isdev() or not (member.isdir() or member.isfile()):
                raise UpdateError("символические ссылки и специальные файлы в обновлении запрещены")
            normalized.append((member, path))
        if len(roots) != 1:
            raise UpdateError("архив релиза содержит неожиданные корневые каталоги")

        files: dict[str, tuple[bytes, int]] = {}
        defaults: dict[str, bytes] = {}
        version = None
        for member, archive_path in normalized:
            if member.isdir() or len(archive_path.parts) < 2:
                continue
            relative = pathlib.PurePosixPath(*archive_path.parts[1:]).as_posix()
            destination = None
            mode = 0o644
            if relative.startswith("vendor/LDE/lde/"):
                subpath = relative.removeprefix("vendor/LDE/lde/")
                if subpath.endswith((".py", ".json")) and "__pycache__" not in subpath.split("/"):
                    destination = f"usr/lib/lde/lde/{subpath}"
            elif relative.startswith("vendor/LDE/bin/"):
                command = relative.removeprefix("vendor/LDE/bin/")
                if command in _COMMANDS:
                    destination = f"usr/bin/{command}"
                    mode = 0o755
            elif relative in _SCRIPT_TARGETS:
                destination = _SCRIPT_TARGETS[relative]
                mode = 0o755
            elif relative == "tools/alpine/zenos-version":
                destination = "usr/share/zenos/version"
            elif relative in _DEFAULT_TARGETS:
                destination = _DEFAULT_TARGETS[relative]
            else:
                continue

            extracted = archive.extractfile(member)
            if extracted is None:
                raise UpdateError("не удалось прочитать файл релиза")
            data = extracted.read(8 * 1024 * 1024 + 1)
            if len(data) > 8 * 1024 * 1024:
                raise UpdateError("файл релиза превышает допустимый размер")
            if relative == "tools/alpine/zenos-version":
                try:
                    version = normalize_version(data.decode("utf-8").strip())
                except UnicodeDecodeError as error:
                    raise UpdateError("номер версии ZenOS в релизе повреждён") from error
            if relative in _DEFAULT_TARGETS:
                defaults[destination] = data
            else:
                files[destination] = (data, mode)

    if version is None:
        raise UpdateError("в релизе отсутствует tools/alpine/zenos-version")
    expected = {
        "usr/lib/lde/lde/__init__.py",
        "usr/lib/lde/lde/system/updater.py",
        "usr/bin/lde-shell",
        "usr/bin/lde-preview",
        "usr/bin/lde-settings",
        "usr/bin/lde-timezone",
        "usr/local/bin/c-os-lde-session",
        "usr/local/sbin/c-os-user-session",
        "usr/local/sbin/c-os-sway-session",
        "usr/local/sbin/c-os-update",
        "usr/share/zenos/version",
    }
    missing = expected.difference(files)
    missing_defaults = set(_DEFAULT_TARGETS.values()).difference(defaults)
    if missing or missing_defaults:
        missing_paths = sorted(missing | missing_defaults)
        raise UpdateError("в релизе отсутствуют системные файлы: " + ", ".join(missing_paths))
    return UpdatePayload(version=version, files=files, defaults=defaults)


def _target_path(
    root: pathlib.Path,
    relative: str,
    allow_existing_nonfile: bool = False,
) -> pathlib.Path:
    path = _safe_relative_path(relative)
    root = pathlib.Path(root)
    current = root
    for part in path.parts[:-1]:
        current = current / part
        if current.is_symlink():
            raise UpdateError(f"системный путь содержит символическую ссылку: {current}")
        if current.exists() and not current.is_dir():
            raise UpdateError(f"системный каталог заменён файлом: {current}")
        current.mkdir(mode=0o755, parents=False, exist_ok=True)
    target = current / path.parts[-1]
    if target.is_symlink() or (target.exists() and not target.is_file()):
        if allow_existing_nonfile:
            return target
        if target.is_symlink():
            raise UpdateError(f"системный файл заменён символической ссылкой: {target}")
        raise UpdateError(f"ожидался обычный системный файл: {target}")
    return target


def _atomic_write(root: pathlib.Path, relative: str, data: bytes, mode: int = 0o644) -> pathlib.Path:
    target = _target_path(root, relative)
    descriptor, temporary = tempfile.mkstemp(prefix=".zenos-update-", dir=str(target.parent))
    try:
        os.fchmod(descriptor, mode)
        if os.geteuid() == 0:
            os.fchown(descriptor, 0, 0)
        with os.fdopen(descriptor, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, target)
        try:
            directory_fd = os.open(target.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError:
            pass
    except BaseException:
        try:
            os.close(descriptor)
        except OSError:
            pass
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return target


def _update_default_file(
    root: pathlib.Path,
    relative: str,
    new_data: bytes,
    version: str,
) -> str | None:
    """Replace only an unmodified system default; otherwise install a sidecar."""
    target = _target_path(root, relative, allow_existing_nonfile=True)
    baseline_relative = f"usr/share/zenos/update-defaults/{relative}"
    baseline = _target_path(root, baseline_relative)
    conflict = False
    if target.is_symlink() or (target.exists() and not target.is_file()):
        conflict = True
    elif not target.exists():
        _atomic_write(root, relative, new_data, 0o644)
    else:
        old_default = None
        if baseline.exists():
            old_default = baseline.read_bytes()
        if old_default is not None and target.read_bytes() == old_default:
            _atomic_write(root, relative, new_data, 0o644)
        else:
            conflict = True
    sidecar_relative = None
    if conflict:
        stem = relative + f".zenos-new-{version}"
        candidate = stem
        suffix = 2
        while True:
            candidate_path = _target_path(root, candidate, allow_existing_nonfile=True)
            if candidate_path.is_symlink() or (
                candidate_path.exists() and not candidate_path.is_file()
            ):
                candidate = stem + f"-{suffix}"
                suffix += 1
                continue
            if not candidate_path.exists():
                _atomic_write(root, candidate, new_data, 0o644)
                sidecar_relative = candidate
                break
            if candidate_path.read_bytes() == new_data:
                sidecar_relative = candidate
                break
            candidate = stem + f"-{suffix}"
            suffix += 1
    _atomic_write(root, baseline_relative, new_data, 0o644)
    return sidecar_relative


def install_update_payload(payload: UpdatePayload, root: pathlib.Path | str = "/") -> list[str]:
    """Install fixed package files and merge managed defaults without clobbering edits."""
    root = pathlib.Path(root)
    for relative, (data, mode) in sorted(payload.files.items()):
        _atomic_write(root, relative, data, mode)
    code_root = root / "usr/lib/lde/lde"
    if code_root.is_symlink():
        raise UpdateError("каталог LDE заменён символической ссылкой")
    if code_root.is_dir():
        for cache in code_root.rglob("__pycache__"):
            if cache.is_symlink():
                continue
            if cache.is_dir():
                shutil.rmtree(cache)
    conflicts = []
    for relative, data in sorted(payload.defaults.items()):
        sidecar = _update_default_file(root, relative, data, payload.version)
        if sidecar:
            conflicts.append("/" + sidecar)
    return conflicts


def alpine_repositories_without_pinned_glibc(
    repositories_file: pathlib.Path | str,
) -> list[str]:
    """Return configured Alpine repositories, excluding ZenOS's pinned local glibc source."""
    path = pathlib.Path(repositories_file)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as error:
        raise UpdateError(f"не удалось прочитать {path}: {error}") from error
    repositories = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        address = stripped.split()[0]
        if address == GLIBC_REPOSITORY or address.startswith(GLIBC_REPOSITORY + "@"):
            continue
        repositories.append(stripped)
    if not repositories:
        raise UpdateError("в /etc/apk/repositories не осталось источников Alpine APK")
    return repositories


def _write_status(
    path: pathlib.Path | str,
    phase: str,
    progress: float,
    message: str,
    version: str,
    started_at: float,
) -> None:
    path = pathlib.Path(path)
    if path.parent.is_symlink():
        raise UpdateError("каталог состояния обновления не должен быть символической ссылкой")
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    if os.geteuid() == 0:
        os.chown(path.parent, 0, 0)
        os.chmod(path.parent, 0o755)
    record = {
        "phase": phase,
        "progress": max(0.0, min(1.0, float(progress))),
        "message": str(message)[:240],
        "version": version,
        "started_at": float(started_at),
        "updated_at": time.time(),
    }
    data = (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    descriptor, temporary = tempfile.mkstemp(prefix=".status-", dir=str(path.parent))
    try:
        os.fchmod(descriptor, 0o644)
        if os.geteuid() == 0:
            os.fchown(descriptor, 0, 0)
        with os.fdopen(descriptor, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        if path.is_symlink():
            raise UpdateError("файл состояния обновления не должен быть символической ссылкой")
        os.replace(temporary, path)
    except BaseException:
        try:
            os.close(descriptor)
        except OSError:
            pass
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _run_command(command_runner, argv: list[str], timeout: float):
    if command_runner is not None:
        result = command_runner(argv, timeout=timeout)
    else:
        try:
            completed = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            result = completed.returncode, completed.stdout, completed.stderr
        except subprocess.TimeoutExpired as error:
            raise UpdateError(f"истекло время ожидания команды {argv[0]}") from error
        except OSError as error:
            raise UpdateError(f"не удалось запустить {argv[0]}: {error}") from error
    if not isinstance(result, tuple) or len(result) != 3:
        raise UpdateError("APK вернул некорректный результат")
    return result


def _run_apk_step(command_runner, argv: list[str], label: str) -> None:
    rc, output, error = _run_command(command_runner, argv, timeout=60 * 60)
    if rc == 0:
        return
    details = (error or output or "").strip()
    details = " ".join(details.split())[:220]
    suffix = f": {details}" if details else ""
    raise UpdateError(f"{label} завершилась с кодом {rc}{suffix}")


def apply_release(
    tag: str,
    repository: str = REPOSITORY,
    *,
    root: pathlib.Path | str = "/",
    status_path: pathlib.Path | str = STATUS_FILE,
    lock_path: pathlib.Path | str = LOCK_FILE,
    command_runner: Callable | None = None,
    release_fetcher: Callable | None = None,
    archive_downloader: Callable | None = None,
) -> list[str]:
    """Root-only transactional worker invoked by ``c-os-update apply <tag>``."""
    if os.geteuid() != 0:
        raise UpdateError("для системного обновления нужны права root")
    if os.environ.get("C_OS_LIVE_SESSION") == "1":
        raise UpdateError("обновление отключено в live-сеансе ZenOS")
    repository = _checked_repository(repository)
    target_version = normalize_version(tag)
    root = pathlib.Path(root)
    started_at = time.time()
    lock_path = pathlib.Path(lock_path)
    lock_path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise UpdateError("обновление ZenOS уже выполняется") from error
        repo_file = None
        try:
            _write_status(status_path, "starting", 0.02, "Проверяю релиз ZenOS…", tag, started_at)
            installed = read_installed_version(root / VERSION_FILE.relative_to("/"))
            if compare_versions(target_version, installed) <= 0:
                raise UpdateError(f"версия ZenOS {installed} не старее {tag}")
            fetcher = release_fetcher or fetch_latest_release
            release = fetcher(repository)
            if release is None or release.tag != tag:
                raise UpdateError("релиз изменился; проверьте обновления повторно")
            _write_status(status_path, "downloading", 0.08, "Загружаю системные файлы с GitHub…", tag, started_at)
            downloader = archive_downloader or download_release_archive

            def download_progress(received, expected):
                if expected and expected > 0:
                    ratio = min(1.0, received / expected)
                    progress = 0.08 + ratio * 0.20
                    message = f"Загружено {received // (1024 * 1024)} из {max(1, expected // (1024 * 1024))} МБ…"
                else:
                    progress = 0.12
                    message = "Загружаю системные файлы с GitHub…"
                _write_status(status_path, "downloading", progress, message, tag, started_at)

            archive_bytes = downloader(tag, repository, progress=download_progress)
            _write_status(status_path, "verifying", 0.32, "Проверяю архив и состав обновления…", tag, started_at)
            payload = extract_release_payload(archive_bytes)
            if payload.version != target_version:
                raise UpdateError(
                    f"тег релиза {tag} не совпадает с версией в архиве {payload.version}"
                )
            repo_source = root / "etc/apk/repositories"
            repositories = alpine_repositories_without_pinned_glibc(repo_source)
            repo_dir = root / "run/zenos-update"
            repo_dir.mkdir(mode=0o755, parents=True, exist_ok=True)
            repo_file = repo_dir / f"repositories-{os.getpid()}"
            _atomic_write(root, repo_file.relative_to(root).as_posix(),
                          ("\n".join(repositories) + "\n").encode("utf-8"), 0o600)
            apk_path = root / "sbin/apk"
            if not apk_path.is_file():
                found_apk = shutil.which("apk")
                if not found_apk:
                    raise UpdateError("команда Alpine apk не найдена")
                apk_path = pathlib.Path(found_apk)
            apk_args = [str(apk_path), "--repositories-file", str(repo_file)]
            _write_status(status_path, "updating_packages", 0.40, "Обновляю индексы Alpine APK…", tag, started_at)
            _run_apk_step(command_runner, [*apk_args, "update", "--no-progress"], "Обновление индексов Alpine")
            _write_status(status_path, "updating_packages", 0.52, "Обновляю установленные Alpine-пакеты…", tag, started_at)
            _run_apk_step(
                command_runner,
                [*apk_args, "upgrade", "--no-progress", "--no-interactive"],
                "Обновление Alpine-пакетов",
            )
            _write_status(status_path, "installing_files", 0.78, "Устанавливаю системные файлы LDE и ZenOS…", tag, started_at)
            conflicts = install_update_payload(payload, root=root)
            try:
                repo_file.unlink()
            except OSError:
                pass
            if conflicts:
                detail = "; пользовательские настройки сохранены, новые шаблоны: " + ", ".join(conflicts[:3])
            else:
                detail = "Пакеты и системные файлы ZenOS/LDE обновлены."
            _write_status(status_path, "complete", 1.0, detail, tag, started_at)
            return conflicts
        except Exception as error:
            if repo_file is not None:
                try:
                    repo_file.unlink()
                except OSError:
                    pass
            try:
                _write_status(status_path, "failed", 0.0, f"Обновление не завершено: {str(error)[:200]}", tag, started_at)
            except Exception:
                pass
            if isinstance(error, UpdateError):
                raise
            raise UpdateError(str(error)) from error
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)


def helper_main(argv=None) -> int:
    """CLI entry used only by the fixed root-owned c-os-update executable."""
    import sys

    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2 or args[0] != "apply":
        print("Usage: c-os-update apply <release-tag>", file=sys.stderr)
        return 64
    try:
        apply_release(args[1])
    except UpdateError as error:
        print(f"ZenOS updater: {error}", file=sys.stderr)
        return 1
    print("ZenOS update completed")
    return 0
