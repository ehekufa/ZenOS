"""Канал управления LDE для клавиш композитора.

Панели layer-shell обычно не получают клавиатурный фокус (и не должны:
иначе набор текста уходил бы в оболочку). Поэтому глобальные сочетания
назначаются в Sway, а он вызывает:

    lde-shell --ctl menu.toggle
    lde-shell --ctl switcher.next
    lde-shell --ctl volume.up

Клиент отправляет одну JSON-строку в unix-сокет
``$XDG_RUNTIME_DIR/lde-control.sock``; оболочка выполняет действие в своём
потоке отрисовки. Если оболочка не запущена, клиент завершается с кодом 1.
"""

from __future__ import annotations

import json
import os
import socket
import threading

SOCKET_NAME = "lde-control.sock"


def socket_path() -> str:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return os.path.join(runtime, SOCKET_NAME)


# --- клиент --------------------------------------------------------------
def send(message: dict, timeout: float = 2.0) -> dict:
    """Отправляет команду оболочке. Возвращает ответ или {'ok': False}."""
    path = socket_path()
    if not os.path.exists(path):
        return {"ok": False, "error": "LDE не запущен (сокет не найден)"}
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(timeout)
            connection.connect(path)
            connection.sendall(json.dumps(message).encode("utf-8") + b"\n")
            data = b""
            while not data.endswith(b"\n"):
                chunk = connection.recv(4096)
                if not chunk:
                    break
                data += chunk
        return json.loads(data.decode("utf-8") or '{"ok": false}')
    except (OSError, json.JSONDecodeError) as error:
        return {"ok": False, "error": str(error)}


# Действия, которые можно вызвать через `lde-shell --ctl`.
COMMANDS = (
    "menu.toggle",
    "menu.open",
    "menu.close",
    "switcher.next",
    "switcher.previous",
    "switcher.pick",
    "quick.toggle",
    "calendar.toggle",
    "settings.open",
    "settings.close",
    "store.toggle",
    "timezone.toggle",
    "timezone.apply",
    "theme.cycle",
    "screenshot",
    "volume.up",
    "volume.down",
    "volume.mute",
    "brightness.up",
    "brightness.down",
    "workspace.next",
    "workspace.previous",
    "escape",
    "quit",
)

# Быстрые команды для биндингов Sway → действие оболочки.
KEY_ALIASES = {
    "menu.toggle": ("action", "menu.toggle"),
    "menu.close": ("key", "ESC"),
    "switcher.next": ("action", "switcher.next"),
    "switcher.previous": ("action", "switcher.previous"),
    "escape": ("key", "ESC"),
}


def command_payload(name: str) -> dict | None:
    """Переводит имя команды CLI в сообщение для оболочки."""
    if name in KEY_ALIASES:
        kind, value = KEY_ALIASES[name]
        return {"kind": kind, "value": value}
    if name.startswith("key:"):
        return {"kind": "key", "value": name.split(":", 1)[1]}
    if name in COMMANDS:
        return {"kind": "action", "value": name}
    return None


# --- сервер --------------------------------------------------------------
class ControlServer:
    """Принимает команды в фоновом потоке и передаёт их в очередь оболочки."""

    def __init__(self, dispatch):
        self.dispatch = dispatch          # dispatch(message_dict) -> bool
        self.path = socket_path()
        self._server = None
        self._thread = None
        self._stop = threading.Event()

    def start(self) -> bool:
        try:
            if os.path.exists(self.path):
                os.unlink(self.path)
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.settimeout(0.5)
            server.bind(self.path)
            os.chmod(self.path, 0o600)
            server.listen(8)
        except OSError as error:
            print(f"lde: control socket недоступен ({error})", flush=True)
            return False
        self._server = server
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return True

    def _loop(self):
        while not self._stop.is_set():
            try:
                connection, _ = self._server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with connection:
                connection.settimeout(2.0)
                try:
                    data = b""
                    while not data.endswith(b"\n") and len(data) < 4096:
                        chunk = connection.recv(4096)
                        if not chunk:
                            break
                        data += chunk
                    request = json.loads(data.decode("utf-8") or "{}")
                    ok = bool(self.dispatch(request))
                    connection.sendall(
                        json.dumps({"ok": ok}).encode("utf-8") + b"\n"
                    )
                except (OSError, json.JSONDecodeError, ValueError) as error:
                    try:
                        connection.sendall(
                            json.dumps({"ok": False, "error": str(error)}).encode()
                            + b"\n"
                        )
                    except OSError:
                        pass

    def stop(self):
        self._stop.set()
        if self._server is not None:
            try:
                self._server.close()
            except OSError:
                pass
        try:
            os.unlink(self.path)
        except OSError:
            pass
