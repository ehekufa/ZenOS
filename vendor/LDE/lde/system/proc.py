"""Запуск внешних команд без блокировки интерфейса.

Все вызовы ``run`` асинхронны, ограничены таймаутом и никогда не бросают
исключение наружу: сбой команды логируется, интерфейс продолжает работать.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading


def which(name: str) -> str | None:
    return shutil.which(name)


def available(*names: str) -> bool:
    return any(shutil.which(name) for name in names)


def run(argv, timeout: float = 5.0, env: dict | None = None):
    """Синхронный запуск с таймаутом. Возвращает (rc, stdout, stderr)."""
    try:
        completed = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            env={**os.environ, **(env or {})},
            check=False,
        )
        return completed.returncode, completed.stdout, completed.stderr
    except FileNotFoundError:
        return 127, "", f"{argv[0]}: not found"
    except subprocess.TimeoutExpired:
        return 124, "", f"{argv[0]}: timeout"
    except OSError as error:
        return 126, "", f"{argv[0]}: {error}"


def spawn(argv, detached: bool = True, env: dict | None = None) -> bool:
    """Запускает процесс-приложение. Не ждёт завершения.

    ``env`` — полное окружение процесса; None означает «как у оболочки».
    """
    if not argv:
        return False
    executable = shutil.which(argv[0]) if not os.path.isabs(argv[0]) else argv[0]
    if not executable or not os.path.exists(executable):
        log(f"cannot start {argv[0]}: not found")
        return False
    try:
        subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL if detached else None,
            stderr=subprocess.DEVNULL if detached else None,
            start_new_session=detached,
            close_fds=True,
            env=env,
        )
        return True
    except OSError as error:
        log(f"cannot start {argv[0]}: {error}")
        return False


def run_async(argv, timeout: float = 5.0, callback=None) -> threading.Thread:
    """Асинхронный запуск; callback(rc, out, err) вызывается в фоновом потоке."""

    def target():
        rc, out, err = run(argv, timeout=timeout)
        if rc != 0:
            log(f"{' '.join(map(str, argv))} → rc={rc} {err.strip()[:200]}")
        if callback is not None:
            try:
                callback(rc, out, err)
            except Exception as error:  # pragma: no cover - защитный путь
                log(f"callback failed: {error}")

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread


def open_url(url: str) -> bool:
    for browser in ("firefox", "falkon", "netsurf", "xdg-open"):
        if shutil.which(browser):
            return spawn([browser, url], detached=True)
    log("no browser found for open_url")
    return False


def log(message: str) -> None:
    if os.environ.get("LDE_QUIET") == "1":
        return
    print(f"lde: {message}", file=sys.stderr, flush=True)
