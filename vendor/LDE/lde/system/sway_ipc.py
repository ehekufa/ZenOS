"""Клиент IPC Sway (i3-ipc).

Протокол: 14-байтовый заголовок ``i3-ipc`` + длина + тип, little-endian,
далее JSON. События приходят по тому же сокету асинхронно.

Клиент намеренно не зависит от ``swaymsg``: одно долгоживущее соединение,
один фоновый поток чтения, повторное подключение при обрыве.
"""

from __future__ import annotations

import json
import os
import socket
import struct
import subprocess
import threading
import time

HEADER = b"i3-ipc"
HEADER_LEN = len(HEADER) + 8

RUN_COMMAND = 0
GET_WORKSPACES = 1
SUBSCRIBE = 2
GET_OUTPUTS = 3
GET_TREE = 4
GET_VERSION = 7

EVENT_FLAG = 0x80000000


class SwayError(RuntimeError):
    pass


class SwayIPC:
    """Синхронные запросы + поток событий."""

    def __init__(self, socket_path: str | None = None, auto_connect: bool = True):
        self.socket_path = socket_path or self._find_socket()
        self._sock: socket.socket | None = None
        self._lock = threading.Lock()
        self._listeners: list = []
        self._thread: threading.Thread | None = None
        self._running = False
        self.connected = False
        self.last_error = ""
        if auto_connect and self.socket_path:
            try:
                self.connect()
            except SwayError as error:
                self.last_error = str(error)

    # --- обнаружение -----------------------------------------------------
    @staticmethod
    def _find_socket() -> str | None:
        env = os.environ.get("SWAYSOCK") or os.environ.get("I3SOCK")
        if env and os.path.exists(env):
            return env
        for command in (["swaymsg", "--get-socketpath"], ["i3", "--get-socketpath"]):
            try:
                out = subprocess.run(command, capture_output=True, text=True,
                                     timeout=2, check=False).stdout.strip()
                if out and os.path.exists(out):
                    return out
            except (OSError, subprocess.SubprocessError):
                continue
        return None

    @staticmethod
    def discover() -> str | None:
        return SwayIPC._find_socket()

    # --- соединение ------------------------------------------------------
    def connect(self) -> None:
        if not self.socket_path:
            raise SwayError("sway socket not found")
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(5.0)
            sock.connect(self.socket_path)
        except OSError as error:
            sock.close()
            raise SwayError(f"cannot connect to sway: {error}") from error
        sock.settimeout(5.0)
        self._sock = sock
        self.connected = True
        self.last_error = ""

    def close(self) -> None:
        self._running = False
        if self._sock is not None:
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self._sock.close()
            self._sock = None
        self.connected = False

    # --- транспорт -------------------------------------------------------
    def _send(self, message_type: int, payload: str) -> None:
        if self._sock is None:
            raise SwayError("not connected")
        data = payload.encode("utf-8")
        message = HEADER + struct.pack("<II", len(data), message_type) + data
        with self._lock:
            self._sock.sendall(message)

    def _recv_exact(self, size: int) -> bytes:
        chunks = []
        remaining = size
        while remaining > 0:
            chunk = self._sock.recv(remaining) if self._sock else b""
            if not chunk:
                raise SwayError("connection closed by sway")
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _read_message(self):
        header = self._recv_exact(HEADER_LEN)
        if not header.startswith(HEADER):
            raise SwayError("invalid ipc header")
        length, message_type = struct.unpack("<II", header[len(HEADER):])
        payload = self._recv_exact(length).decode("utf-8") if length else ""
        return message_type, payload

    def request(self, message_type: int, payload: str = "") -> object:
        try:
            self._send(message_type, payload)
            reply_type, reply = self._read_message()
        except (OSError, SwayError) as error:
            self.connected = False
            raise SwayError(str(error)) from error
        try:
            return json.loads(reply) if reply else None
        except json.JSONDecodeError as error:
            raise SwayError(f"invalid ipc reply: {error}") from error

    # --- высокоуровневые операции ---------------------------------------
    def run_command(self, command: str) -> list:
        try:
            reply = self.request(RUN_COMMAND, command) or []
        except SwayError:
            return []
        return reply if isinstance(reply, list) else []

    def command_ok(self, command: str) -> bool:
        replies = self.run_command(command)
        return bool(replies) and all(r.get("success") for r in replies)

    def get_tree(self) -> dict:
        return self.request(GET_TREE) or {}

    def get_workspaces(self) -> list:
        return self.request(GET_WORKSPACES) or []

    def get_outputs(self) -> list:
        return self.request(GET_OUTPUTS) or []

    def get_version(self) -> dict:
        return self.request(GET_VERSION) or {}

    # --- подписка на события --------------------------------------------
    def subscribe(self, events=("window", "workspace", "shutdown")) -> None:
        self.request(SUBSCRIBE, json.dumps(list(events)))

    def add_listener(self, callback) -> None:
        self._listeners.append(callback)

    def start_event_loop(self, events=("window", "workspace", "shutdown")) -> bool:
        if self._running:
            return True
        try:
            self.subscribe(events)
        except SwayError as error:
            self.last_error = str(error)
            return False
        self._running = True
        self._thread = threading.Thread(target=self._event_loop, daemon=True)
        self._thread.start()
        return True

    def _event_loop(self) -> None:
        while self._running:
            try:
                message_type, payload = self._read_message()
            except (OSError, SwayError, AttributeError):
                self.connected = False
                break
            if not message_type & EVENT_FLAG:
                continue
            try:
                event = json.loads(payload) if payload else {}
            except json.JSONDecodeError:
                continue
            name = {
                EVENT_FLAG: "workspace",
                EVENT_FLAG | 1: "output",
                EVENT_FLAG | 2: "mode",
                EVENT_FLAG | 3: "window",
                EVENT_FLAG | 4: "barconfig_update",
                EVENT_FLAG | 5: "binding",
                EVENT_FLAG | 6: "shutdown",
                EVENT_FLAG | 7: "tick",
            }.get(message_type, "event")
            for listener in list(self._listeners):
                try:
                    listener(name, event)
                except Exception as error:  # pragma: no cover
                    print(f"lde: sway event handler failed: {error}", flush=True)

    def stop(self) -> None:
        self._running = False
        self.close()


# --- разбор дерева ------------------------------------------------------
def parse_windows(tree: dict, workspaces: list | None = None) -> list[dict]:
    """Список обычных окон из дерева Sway."""
    workspace_names = {}
    for workspace in workspaces or []:
        workspace_names[workspace.get("id")] = workspace.get("name")
    windows: list[dict] = []

    def walk(node, workspace_name=None):
        if not isinstance(node, dict):
            return
        node_type = node.get("type")
        name = node.get("name")
        if node_type == "workspace":
            workspace_name = name
        if node_type in ("floating_con", "con", "container") and _is_window(node):
            windows.append(
                {
                    "id": node.get("id"),
                    "con_id": node.get("id"),
                    "title": name or node.get("app_id") or node.get("window_properties", {}).get("class") or "Окно",
                    "app_id": node.get("app_id") or node.get("window_properties", {}).get("class") or "",
                    "focused": bool(node.get("focused")),
                    "urgent": bool(node.get("urgent")),
                    "workspace": workspace_name or "",
                    "floating": node_type == "floating_con",
                    "rect": node.get("rect", {}),
                }
            )
        for key in ("nodes", "floating_nodes"):
            for child in node.get(key, []) or []:
                walk(child, workspace_name)

    walk(tree)
    return windows


def _is_window(node: dict) -> bool:
    if node.get("nodes") or node.get("floating_nodes"):
        return False
    return bool(node.get("app_id") or node.get("window_properties") or node.get("window"))


def parse_workspaces(workspaces: list) -> list[dict]:
    result = []
    for workspace in workspaces or []:
        result.append(
            {
                "num": workspace.get("num", -1),
                "name": workspace.get("name", ""),
                "focused": bool(workspace.get("focused")),
                "urgent": bool(workspace.get("urgent")),
                "output": workspace.get("output", ""),
                "visible": bool(workspace.get("visible")),
            }
        )
    result.sort(key=lambda w: (w["num"] < 0, w["num"]))
    return result


class NullSway:
    """Заглушка для режима превью и тестов: команды возвращают успех."""

    connected = False
    last_error = "sway недоступен (режим превью)"
    socket_path = None

    def __init__(self, commands=None):
        self.commands = commands if commands is not None else []

    def run_command(self, command: str) -> list:
        self.commands.append(command)
        return [{"success": True}]

    def command_ok(self, command: str) -> bool:
        self.commands.append(command)
        return True

    def get_tree(self) -> dict:
        return {}

    def get_workspaces(self) -> list:
        return []

    def get_outputs(self) -> list:
        return []

    def get_version(self) -> dict:
        return {}

    def add_listener(self, callback) -> None:
        return

    def start_event_loop(self, events=None) -> bool:
        return False

    def stop(self) -> None:
        return

    def close(self) -> None:
        return


def wait_for_socket(path: str | None, timeout: float = 5.0) -> str | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        candidate = path or SwayIPC.discover()
        if candidate and os.path.exists(candidate):
            return candidate
        time.sleep(0.2)
    return None
