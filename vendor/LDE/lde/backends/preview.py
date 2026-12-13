"""Локальное превью LDE: та же оболочка, но выводимая в браузер.

Зачем: LDE должен работать и быть проверяемым там, где нет Wayland-сеанса
(CI, разработческая машина, ревью дизайна). Превью запускает **тот же**
``Desktop`` и отправляет кадр в браузер; события мыши и клавиатуры
возвращаются в оболочку теми же методами, что и в Wayland-бэкенде.

Это не эмулятор Wayland и не подмена композитора: окна реальных приложений
не показываются, команды окон уходят в Sway IPC, если он доступен.

HTML/JS не рисуют интерфейс — они только показывают PNG-кадр, который
присылает Python. Так превью гарантированно совпадает с тем, что видно
под Sway.
"""

from __future__ import annotations

import base64
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

_PAGE = """<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LDE — предварительный просмотр</title>
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; }
  body {
    margin: 0; min-height: 100vh; display: flex; flex-direction: column;
    align-items: center; justify-content: center; gap: 14px; padding: 18px;
    background: radial-gradient(circle at 20% 10%, #16243a, #0a0d14 70%);
    font: 13px/1.5 "DejaVu Sans", system-ui, sans-serif; color: #aeb9cc;
  }
  header { display: flex; gap: 12px; align-items: center; width: 100%; max-width: 1280px; }
  header strong { color: #eef3fb; font-size: 15px; letter-spacing: .2px; }
  .hint { margin-left: auto; opacity: .8; }
  #screen {
    position: relative; max-width: 1280px; width: 100%;
    border-radius: 16px; overflow: hidden;
    box-shadow: 0 24px 70px rgba(0,0,0,.6), 0 0 0 1px rgba(255,255,255,.09);
    background: #0d111a;
  }
  #screen img { display: block; width: 100%; height: auto; }
  #screen.busy { cursor: wait; }
  #stats { display: flex; gap: 18px; font-variant-numeric: tabular-nums; opacity: .75; }
  #stats b { color: #d8e2f2; font-weight: 600; }
  .keys { width: 100%; max-width: 1280px; display: flex; flex-wrap: wrap; gap: 8px; }
  kbd, button {
    font: inherit; border-radius: 8px; border: 1px solid rgba(255,255,255,.14);
    background: rgba(255,255,255,.06); color: #dce5f4; padding: 5px 10px;
    cursor: pointer;
  }
  button:hover, kbd:hover { background: rgba(255,255,255,.13); }
  select { font: inherit; border-radius: 8px; padding: 5px 8px;
    border: 1px solid rgba(255,255,255,.14); background: rgba(255,255,255,.06);
    color: #dce5f4; }
</style>
</head>
<body>
<header>
  <strong>LDE — предварительный просмотр</strong>
  <span class="hint">Кликните по экрану, затем используйте клавиши</span>
</header>
<div id="screen" tabindex="0"><img id="frame" alt="Кадр интерфейса LDE"></div>
<div id="stats">
  <span>кадр: <b id="seq">0</b></span>
  <span>fps: <b id="fps">0</b></span>
  <span>задержка: <b id="lat">0</b> мс</span>
  <span>режим: <b>__MODE__</b></span>
</div>
<div class="keys">
  <button data-key="SUPER">Super — меню</button>
  <button data-key="ALT_TAB">Alt+Tab — окна</button>
  <button data-key="POWER">Быстрые настройки</button>
  <button data-key="ESC">Esc</button>
  <button data-key="QUICK_THEME">Сменить тему</button>
  <label>Разрешение <select id="size">
    <option value="1280x720">1280×720</option>
    <option value="1366x768">1366×768</option>
    <option value="1920x1080">1920×1080</option>
    <option value="1024x768">1024×768</option>
    <option value="2560x1440">2560×1440</option>
  </select></label>
</div>
<script>
const img = document.getElementById('frame');
const screenEl = document.getElementById('screen');
const seqEl = document.getElementById('seq');
const fpsEl = document.getElementById('fps');
const latEl = document.getElementById('lat');
let seq = 0, frames = 0, lastT = performance.now(), pending = false;

async function post(path, body) {
  const t0 = performance.now();
  const res = await fetch(path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body || {})
  });
  latEl.textContent = Math.round(performance.now() - t0);
  const data = await res.json();
  if (data.image) {
    img.src = 'data:image/png;base64,' + data.image;
  }
  if (typeof data.seq === 'number') { seq = data.seq; seqEl.textContent = seq; }
  frames++;
  const now = performance.now();
  if (now - lastT > 1000) {
    fpsEl.textContent = Math.round(frames * 1000 / (now - lastT));
    frames = 0; lastT = now;
  }
  pending = false;
  return data;
}

function scalePoint(ev) {
  const rect = img.getBoundingClientRect();
  const data = window.__size || {w: img.naturalWidth, h: img.naturalHeight};
  const x = (ev.clientX - rect.left) * (data.w / rect.width);
  const y = (ev.clientY - rect.top) * (data.h / rect.height);
  return {x: Math.round(x), y: Math.round(y)};
}

screenEl.addEventListener('pointerdown', async (ev) => {
  screenEl.focus();
  const p = scalePoint(ev);
  await post('/api/click', {x: p.x, y: p.y, button: ev.button});
});
screenEl.addEventListener('pointermove', async (ev) => {
  if (pending) return;
  pending = true;
  const p = scalePoint(ev);
  await post('/api/move', {x: p.x, y: p.y});
});
screenEl.addEventListener('wheel', async (ev) => {
  ev.preventDefault();
  const p = scalePoint(ev);
  await post('/api/scroll', {x: p.x, y: p.y, dy: ev.deltaY});
}, {passive: false});

document.addEventListener('keydown', async (ev) => {
  const map = {
    'Escape': 'ESC', 'Tab': ev.altKey ? (ev.shiftKey ? 'ALT_SHIFT_TAB' : 'ALT_TAB') : 'TAB',
    'Enter': 'ENTER', 'Backspace': 'BACKSPACE', 'ArrowUp': 'UP',
    'ArrowDown': 'DOWN', 'ArrowLeft': 'LEFT', 'ArrowRight': 'RIGHT'
  };
  let key = map[ev.key];
  if (ev.key === 'Meta' || ev.key === 'OS') key = 'SUPER';
  if (key) {
    ev.preventDefault();
    await post('/api/key', {name: key});
  } else if (ev.key.length === 1 && !ev.ctrlKey && !ev.metaKey) {
    await post('/api/key', {name: 'TEXT', text: ev.key});
  }
});

document.querySelectorAll('button[data-key]').forEach((button) => {
  button.addEventListener('click', async () => {
    const key = button.dataset.key;
    if (key === 'QUICK_THEME') {
      await post('/api/action', {action: 'theme.cycle'});
    } else {
      await post('/api/key', {name: key});
    }
  });
});

document.getElementById('size').addEventListener('change', async (ev) => {
  const [w, h] = ev.target.value.split('x').map(Number);
  await post('/api/resize', {width: w, height: h});
});

async function poll() {
  try {
    const res = await fetch('/api/frame');
    const data = await res.json();
    if (data.image && data.seq !== seq) {
      img.src = 'data:image/png;base64,' + data.image;
      seq = data.seq; seqEl.textContent = seq;
    }
    if (data.size) window.__size = data.size;
    if (data.toast) {
      /* сообщения действий показываются в самом кадре */
    }
  } catch (e) { /* сервер перезапускается */ }
  setTimeout(poll, 350);
}
poll();
</script>
</body>
</html>
"""


class PreviewServer:
    """HTTP-сервер превью: PNG-кадры + события ввода."""

    def __init__(self, desktop, host="0.0.0.0", port=8088, mode_label="превью"):
        self.desktop = desktop
        self.host = host
        self.port = int(port)
        self.mode_label = mode_label
        self._seq = 0
        self._lock = threading.Lock()
        self._last_frame = None
        self._dirty = True
        self._server = None
        self._thread = None
        self._closing = False

    # --- кадр ------------------------------------------------------------
    def frame_png(self) -> bytes:
        with self._lock:
            canvas = self.desktop.render_frame()
            buffer = _png_bytes(canvas)
            self._last_frame = buffer
            self._dirty = False
            return buffer

    def _bump(self):
        with self._lock:
            self._seq += 1
            self._dirty = True

    def state_payload(self):
        return {
            "seq": self._seq,
            "size": {"w": self.desktop.width, "h": self.desktop.height},
            "toast": self.desktop.state.toast_text,
            "overlay": self.desktop.state.overlay,
            "compositor": self.desktop.state.compositor_connected,
        }

    # --- сервер ----------------------------------------------------------
    def start(self):
        handler = _make_handler(self)

        class QuietServer(ThreadingHTTPServer):
            """Сервер, который не печатает трейсбеки на обрыв соединения.

            Браузер закрывает вкладку или отменяет запрос кадра — это штатная
            ситуация для превью, а не ошибка сервера.
            """

            def handle_error(self, request, client_address):
                if os.environ.get("LDE_PREVIEW_VERBOSE") == "1":
                    super().handle_error(request, client_address)

        self._server = QuietServer((self.host, self.port), handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        return self

    def _serve(self):
        self._started_at = time.time()
        self._server.serve_forever(poll_interval=0.2)

    def stop(self):
        self._closing = True
        if self._server:
            self._server.shutdown()
            self._server.server_close()

    def wait(self, tick=None):
        """Держит процесс живым; обновляет индикаторы и время."""
        try:
            while not self._closing:
                time.sleep(0.5)
                if tick:
                    tick()
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()

    # --- события ---------------------------------------------------------
    def click(self, x, y, button=0):
        changed = self.desktop.pointer_press(int(x), int(y), int(button))
        self._bump()
        return changed

    def move(self, x, y):
        changed = self.desktop.pointer_move(int(x), int(y))
        if changed:
            self._bump()
        return changed

    def scroll(self, x, y, dy):
        state = self.desktop.state
        step = 1 if dy > 0 else -1
        if state.overlay == "appmenu":
            self.desktop.ctx.dispatch("menu.scroll", step)
            self._bump()
            return True
        if state.overlay == "settings":
            self.desktop.ctx.dispatch("settings.scroll", step)
            self._bump()
            return True
        if state.overlay == "store":
            self.desktop.ctx.dispatch("store.scroll", step)
            self._bump()
            return True
        return False

    def key(self, name, text=""):
        result = self.desktop.key(name, text)
        self._bump()
        return result

    def action(self, action):
        result = self.desktop.ctx.dispatch(action, None)
        self._bump()
        return result

    def resize(self, width, height):
        self.desktop.resize(int(width), int(height))
        self._bump()


def _png_bytes(canvas) -> bytes:
    import io

    buffer = io.BytesIO()
    canvas.image.save(buffer, "PNG", compress_level=1)
    return buffer.getvalue()


def _make_handler(preview: PreviewServer):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # тише в консоли
            if os.environ.get("LDE_PREVIEW_VERBOSE") == "1":
                super().log_message(fmt, *args)

        def _send(self, status, body: bytes, content_type="application/json",
                  extra_headers=None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for key, value in (extra_headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                page = _PAGE.replace("__MODE__", preview.mode_label)
                self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
                return
            if path == "/healthz":
                self._send(200, b'{"ok":true}')
                return
            if path == "/api/frame":
                image = preview.frame_png()
                payload = preview.state_payload()
                payload["image"] = base64.b64encode(image).decode("ascii")
                self._send(200, json.dumps(payload).encode("utf-8"))
                return
            self._send(404, b'{"error":"not found"}')

        def do_POST(self):
            path = urlparse(self.path).path
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                self._send(400, b'{"error":"invalid json"}')
                return
            if path == "/api/click":
                preview.click(body.get("x", 0), body.get("y", 0), body.get("button", 0))
                return self._frame_reply()
            if path == "/api/move":
                preview.move(body.get("x", 0), body.get("y", 0))
                return self._frame_reply()
            if path == "/api/scroll":
                preview.scroll(body.get("x", 0), body.get("y", 0), body.get("dy", 0))
                return self._frame_reply()
            if path == "/api/key":
                preview.key(body.get("name", ""), body.get("text", ""))
                return self._frame_reply()
            if path == "/api/action":
                preview.action(body.get("action", ""))
                return self._frame_reply()
            if path == "/api/resize":
                preview.resize(body.get("width", 1280), body.get("height", 720))
                return self._frame_reply()
            self._send(404, b'{"error":"not found"}')

        def _frame_reply(self):
            image = preview.frame_png()
            payload = preview.state_payload()
            payload["image"] = base64.b64encode(image).decode("ascii")
            self._send(200, json.dumps(payload).encode("utf-8"))

    return Handler


def serve(desktop, port=8088, host="0.0.0.0", tick=None, mode_label="превью"):
    server = PreviewServer(desktop, host=host, port=port, mode_label=mode_label).start()
    actual = server._server.server_address[1]
    print(f"LDE preview: http://{host}:{actual}/", flush=True)
    server.wait(tick)
    return server
