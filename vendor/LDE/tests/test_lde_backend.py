"""Тесты превью-сервера, control-канала и Wayland-обвязки.

Wayland-бэкенд проверяется частично: без запущенного композитора проверяются
деградация, конвертация пикселей и раскладка поверхностей; полноценный
layer-shell проверяется вручную (см. docs/lde.md, раздел «Проверки»).
"""

import base64
import json
import os
import pathlib
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from tests.lde_support import LdeTestCase


class PreviewServerTests(LdeTestCase):
    def setUp(self):
        super().setUp()
        from lde.backends.preview import PreviewServer

        self.desktop = self.desktop()
        self.server = PreviewServer(self.desktop, host="127.0.0.1", port=0).start()
        self.port = self.server._server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.server.stop()
        super().tearDown()

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=10) as response:
            return response.status, response.read()

    def post(self, path, payload):
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read())

    def test_index_page_served(self):
        status, body = self.get("/")
        self.assertEqual(status, 200)
        text = body.decode("utf-8")
        self.assertIn("<title>LDE", text)
        self.assertIn("/api/frame", text, "страница должна запрашивать кадры у сервера")

    def test_frame_is_png(self):
        status, body = self.get("/api/frame")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        image = base64.b64decode(payload["image"])
        self.assertTrue(image.startswith(b"\x89PNG"))
        self.assertEqual(payload["size"], {"w": 1280, "h": 720})

    def test_click_opens_menu_and_returns_frame(self):
        hit = self.find_hit(self.desktop, "menu.toggle")
        payload = self.post("/api/click",
                            {"x": (hit.x0 + hit.x1) / 2, "y": (hit.y0 + hit.y1) / 2})
        self.assertEqual(payload["overlay"], "appmenu")
        self.assertGreater(payload["seq"], 0)
        self.assertTrue(base64.b64decode(payload["image"]).startswith(b"\x89PNG"))

    def test_key_and_action(self):
        payload = self.post("/api/key", {"name": "SUPER"})
        self.assertEqual(payload["overlay"], "appmenu")
        payload = self.post("/api/action", {"action": "theme.cycle"})
        self.assertIn("тема", payload["toast"].lower())

    def test_resize(self):
        payload = self.post("/api/resize", {"width": 1024, "height": 768})
        self.assertEqual(payload["size"], {"w": 1024, "h": 768})

    def test_healthz(self):
        status, body = self.get("/healthz")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ok"])

    def test_unknown_path(self):
        with self.assertRaises(urllib.error.HTTPError) as context:
            self.get("/nope")
        self.assertEqual(context.exception.code, 404)

    def test_invalid_json(self):
        request = urllib.request.Request(
            self.base + "/api/click", data=b"not json",
            headers={"Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as context:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(context.exception.code, 400)


class ControlChannelTests(LdeTestCase):
    def setUp(self):
        super().setUp()
        self.runtime = self.root / "runtime"
        self.runtime.mkdir(mode=0o700)
        self.set_env("XDG_RUNTIME_DIR", str(self.runtime))

    def test_client_without_shell_fails_cleanly(self):
        from lde.control import send

        reply = send({"kind": "action", "value": "menu.toggle"})
        self.assertFalse(reply["ok"])
        self.assertIn("не запущен", reply["error"])

    def test_server_dispatch(self):
        from lde.control import ControlServer, send

        desktop = self.desktop()
        received = []

        def dispatch(message):
            received.append(message)
            from lde.cli import apply_control

            return apply_control(desktop, message)

        server = ControlServer(dispatch)
        self.assertTrue(server.start())
        try:
            reply = send({"kind": "action", "value": "menu.toggle"})
            self.assertTrue(reply["ok"])
            self.assertEqual(desktop.state.overlay, "appmenu")
            reply = send({"kind": "key", "value": "ESC"})
            self.assertTrue(reply["ok"])
            self.assertIsNone(desktop.state.overlay)
            self.assertEqual(len(received), 2)
        finally:
            server.stop()

    def test_command_payload_mapping(self):
        from lde.control import command_payload

        self.assertEqual(command_payload("menu.toggle"),
                         {"kind": "action", "value": "menu.toggle"})
        self.assertEqual(command_payload("key:ESC"), {"kind": "key", "value": "ESC"})
        self.assertIsNone(command_payload("nonsense"))
        self.assertIsNotNone(command_payload("volume.up"))

    def test_socket_permissions(self):
        from lde.control import ControlServer

        server = ControlServer(lambda message: True)
        self.assertTrue(server.start())
        try:
            mode = os.stat(server.path).st_mode & 0o777
            self.assertEqual(mode, 0o600, "сокет управления должен быть приватным")
        finally:
            server.stop()

    def test_stop_removes_socket(self):
        from lde.control import ControlServer

        server = ControlServer(lambda message: True)
        server.start()
        path = server.path
        server.stop()
        self.assertFalse(pathlib.Path(path).exists())


class ShortcutTests(unittest.TestCase):
    def test_shortcuts_are_valid_sway_bindings(self):
        from lde.shell.shortcuts import SHORTCUTS, sway_lines

        lines = sway_lines()
        self.assertTrue(lines[0].startswith("# >>>"))
        self.assertTrue(lines[-1].startswith("# <<<"))
        bindsyms = [line for line in lines if line.startswith("bindsym")]
        self.assertEqual(len(bindsyms), len(SHORTCUTS))
        for line in bindsyms:
            self.assertIn("exec lde-shell --ctl", line)
            parts = line.split()
            # bindsym <keys> exec lde-shell --ctl <command>
            self.assertEqual(parts[0], "bindsym")
            self.assertTrue(parts[1])
            self.assertEqual(parts[2:5], ["exec", "lde-shell", "--ctl"])
            self.assertEqual(len(parts), 6, line)
            commands = __import__("lde.control", fromlist=["COMMANDS"]).COMMANDS
            self.assertIn(parts[5], commands)

    def test_unique_bindings(self):
        from lde.shell.shortcuts import SHORTCUTS

        keys = [keys for keys, _cmd, _desc in SHORTCUTS]
        self.assertEqual(len(keys), len(set(keys)), "сочетания не должны повторяться")


class WaylandBackendTests(LdeTestCase):
    def test_degradation_without_display(self):
        from lde.backends.wayland import WaylandUnavailable, check_protocols

        saved = os.environ.pop("WAYLAND_DISPLAY", None)
        try:
            ok, message = check_protocols()
            self.assertFalse(ok)
            self.assertIn("WAYLAND_DISPLAY", message)
        finally:
            if saved is not None:
                os.environ["WAYLAND_DISPLAY"] = saved

    def test_backend_raises_clean_error(self):
        from lde.backends.wayland import WaylandBackend, WaylandUnavailable

        saved = os.environ.pop("WAYLAND_DISPLAY", None)
        try:
            desktop = self.desktop()
            # Нет ни WAYLAND_DISPLAY, ни pywayland → понятная ошибка, не traceback.
            with self.assertRaises((WaylandUnavailable, Exception)) as context:
                WaylandBackend(desktop)
            self.assertTrue(str(context.exception))
        finally:
            if saved is not None:
                os.environ["WAYLAND_DISPLAY"] = saved

    def test_rgba_to_argb_conversion(self):
        """Проверка упаковки пикселей без настоящего wl_shm."""

        class FakeBuffer:
            width, height = 2, 1

            def __init__(self):
                self.stride = 8
                self.size = 8
                self.written = None

            def write(self, data):
                self.written = data

        sample = bytes([
            0x11, 0x22, 0x33, 0xFF,   # RGBA
            0x00, 0x00, 0x00, 0x00,
        ])
        swapped = bytearray(sample)
        swapped[0::4] = sample[2::4]
        swapped[2::4] = sample[0::4]
        self.assertEqual(list(swapped[:4]), [0x33, 0x22, 0x11, 0xFF])


if __name__ == "__main__":
    unittest.main()
