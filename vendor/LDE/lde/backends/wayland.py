"""Wayland-бэкенд LDE: wl_shm-поверхности на слоях wlr-layer-shell.

Почему layer-shell, а не обычные окна: панель и всплывающие панели должны
жить поверх всех окон, резервировать место (exclusive zone) и получать ввод
без фокуса. Это стандарт для оболочек на wlroots (Sway), поэтому LDE
работает как родной клиент Sway — без патчей композитора.

Протоколы берутся из ``pywayland.protocol`` (Python-биндинг libwayland),
буферы — через wl_shm и общий mmap-файл. GL/EGL не нужны: рендер программный,
сразу в пиксели.
"""

from __future__ import annotations

import mmap
import os
import select
import tempfile
import time
import traceback

from lde.system import proc


class WaylandUnavailable(RuntimeError):
    pass


def _require_pywayland():
    try:
        import pywayland  # noqa: F401
        from pywayland.client import Display  # noqa: F401
        from pywayland.protocol.wayland import WlCompositor, WlSeat, WlShm  # noqa: F401
        from pywayland.protocol.wlr_layer_shell_unstable_v1 import (  # noqa: F401
            ZwlrLayerShellV1,
        )
    except ImportError as error:  # pragma: no cover - зависит от окружения
        raise WaylandUnavailable(
            f"pywayland или протокол wlr-layer-shell не установлены: {error}"
        ) from error


# --- wl_shm буфер --------------------------------------------------------
class SharedBuffer:
    """Пиксельный буфер wl_shm: формат ARGB8888 (в памяти — BGRA, LE)."""

    def __init__(self, width: int, height: int, shm, fd_pool_cache=None):
        from pywayland.protocol.wayland import WlShmFormat

        self.width = max(1, int(width))
        self.height = max(1, int(height))
        self.stride = self.width * 4
        self.size = self.stride * self.height
        self._file = tempfile.TemporaryFile(prefix="lde-shm-")
        self._file.truncate(self.size)
        self._map = mmap.mmap(self._file.fileno(), self.size)
        self.pool = shm.create_pool(self._file.fileno(), self.size)
        self.buffer = self.pool.create_buffer(
            0, self.width, self.height, self.stride, WlShmFormat.argb8888
        )
        self.buffer.dispatcher["release"] = self._on_release
        self.busy = True

    def _on_release(self, _buffer):
        self.busy = False

    def write_rgba(self, rgba: bytes) -> None:
        """RGBA (Pillow) → BGRA в shm (ARGB8888 little-endian)."""
        if len(rgba) != self.size:
            raise ValueError("unexpected pixel buffer size")
        swapped = bytearray(rgba)
        swapped[0::4] = rgba[2::4]
        swapped[2::4] = rgba[0::4]
        self._map.seek(0)
        self._map.write(bytes(swapped))

    def destroy(self):
        for call in (self.buffer.destroy, self.pool.destroy):
            try:
                call()
            except Exception:  # pragma: no cover
                pass
        try:
            self._map.close()
        except (BufferError, ValueError):
            pass
        try:
            self._file.close()
        except OSError:
            pass


class LayerSurface:
    """Поверхность layer-shell: якорь, размер, exclusive zone, буфер."""

    LAYERS = ("background", "bottom", "top", "overlay")

    def __init__(self, backend, key, width, height, anchor, exclusive=0,
                 keyboard=False, layer="overlay", namespace="lde", origin=(0, 0)):
        self.backend = backend
        self.key = key
        self.origin = origin
        self.width = max(1, int(width))
        self.height = max(1, int(height))
        self.previous = None
        self.configured = False
        self.alive = True

        self.surface = backend.compositor.create_surface()
        self.surface.dispatcher["enter"] = lambda *_: None
        self.surface.dispatcher["leave"] = lambda *_: None
        self.surface.dispatcher["preferred_buffer_scale"] = lambda *_: None
        self.surface.dispatcher["preferred_buffer_transform"] = lambda *_: None

        layer_value = _layer_value(layer)
        self.ls = backend.layer_shell.get_layer_surface(
            self.surface, None, layer_value, namespace
        )
        self.ls.dispatcher["configure"] = self._on_configure
        self.ls.dispatcher["closed"] = self._on_closed
        self.ls.set_size(self.width, self.height)
        self.ls.set_anchor(anchor)
        self.ls.set_exclusive_zone(int(exclusive))
        self.ls.set_keyboard_interactivity(
            _keyboard_interactivity_value(keyboard)
        )
        self.set_margins(origin)
        self.surface.commit()

    def set_margins(self, origin):
        x, y = int(origin[0]), int(origin[1])
        if self.backend.panel_position == "bottom":
            self.ls.set_margin(0, x, y, 0)   # top, right, bottom, left
        else:
            self.ls.set_margin(y, 0, 0, x)

    def _on_configure(self, _ls, serial, width, height):
        if width and height and (int(width), int(height)) != (self.width, self.height):
            self.width, self.height = int(width), int(height)
        self.ls.ack_configure(serial)
        self.configured = True
        self.backend.request_paint()

    def _on_closed(self, _ls):
        self.alive = False
        self.backend.closing = True

    def paint(self, canvas) -> None:
        if self.previous is not None:
            if self.previous.busy:
                # Композитор ещё не отпустил буфер: рисуем в следующий раз.
                return
            self.previous.destroy()
            self.previous = None
        image = canvas.image
        if image.size != (self.width, self.height):
            image = image.resize((self.width, self.height))
        buffer = SharedBuffer(self.width, self.height, self.backend.shm)
        buffer.write_rgba(image.tobytes("raw", "RGBA"))
        self.surface.damage(0, 0, self.width, self.height)
        self.surface.attach(buffer.buffer, 0, 0)
        self.surface.commit()
        self.previous = buffer

    def destroy(self):
        self.alive = False
        if self.previous is not None:
            self.previous.destroy()
            self.previous = None
        if self.backend.shm is not None:
            try:
                self.backend.display.flush()
            except Exception:  # pragma: no cover
                pass
        for call in (self.ls.destroy, self.surface.destroy):
            try:
                call()
            except Exception:  # pragma: no cover
                pass


# --- ввод ----------------------------------------------------------------
class SeatInput:
    """wl_pointer: наведение, клик, перетаскивание ползунков, колесо."""

    def __init__(self, backend):
        self.backend = backend
        self.pointer = None
        self.target: LayerSurface | None = None
        self.local = (0, 0)
        self.dragging = False
        self.over_surface = False

    def bind(self, seat):
        pointer = seat.get_pointer()
        self.pointer = pointer
        pointer.dispatcher["enter"] = self._enter
        pointer.dispatcher["leave"] = self._leave
        pointer.dispatcher["motion"] = self._motion
        pointer.dispatcher["button"] = self._button
        pointer.dispatcher["axis"] = self._axis
        pointer.dispatcher["frame"] = lambda *_: None
        pointer.dispatcher["axis_source"] = lambda *_: None
        pointer.dispatcher["axis_stop"] = lambda *_: None
        pointer.dispatcher["axis_discrete"] = lambda *_: None

    def _desktop_point(self):
        target = self.target
        if target is None:
            return self.backend.desktop.state.pointer
        return (self.local[0] + target.origin[0], self.local[1] + target.origin[1])

    def _enter(self, _pointer, serial, surface, sx, sy):
        self.target = self.backend.surface_by_wl(surface)
        self.local = (float(sx), float(sy))
        self.over_surface = self.target is not None
        if self.target is not None:
            self.backend.desktop.pointer_move(*self._desktop_point())
            self.backend.request_paint()

    def _leave(self, _pointer, serial, surface):
        self.target = None
        self.over_surface = False
        self.dragging = False
        self.backend.desktop.pointer_release()

    def _motion(self, _pointer, time_ms, sx, sy):
        self.local = (float(sx), float(sy))
        if self.target is None:
            return
        x, y = self._desktop_point()
        if self.dragging:
            self.backend.desktop.pointer_drag(int(x), int(y))
        else:
            self.backend.desktop.pointer_move(int(x), int(y))
        self.backend.request_paint()

    def _button(self, _pointer, serial, time_ms, button, state):
        if self.target is None or button != 0x110:  # BTN_LEFT
            return
        x, y = self._desktop_point()
        if state == 1:
            self.dragging = True
            self.backend.desktop.pointer_press(int(x), int(y))
        else:
            self.dragging = False
            self.backend.desktop.pointer_release()
        self.backend.request_paint()

    def _axis(self, _pointer, time_ms, axis, value):
        if self.target is None:
            return
        overlay = self.backend.desktop.state.overlay
        if overlay in ("appmenu", "store"):
            action = "menu.scroll" if overlay == "appmenu" else "store.scroll"
            self.backend.desktop.ctx.dispatch(action, 1 if value > 0 else -1)
            self.backend.request_paint()


class KeyboardInput:
    """wl_keyboard: раскладка через libxkbcommon, клавиши → действия LDE.

    Обрабатываются только клавиши оболочки (Super, Alt+Tab, Esc, стрелки,
    Enter, Backspace и ввод текста в поиске). Остальные клавиши уходят
    композитору и активному приложению как обычно.
    """

    KEY_NAMES = {
        1: "ESC", 28: "ENTER", 14: "BACKSPACE", 15: "TAB", 56: "ALT_TAB",
        103: "UP", 108: "DOWN", 105: "LEFT", 106: "RIGHT", 111: "DELETE",
    }

    def __init__(self, backend):
        self.backend = backend
        self.xkb = None
        self._xkb_state = None
        self._keymap = None
        self.keyboard = None

    def bind(self, seat):
        self.keyboard = seat.get_keyboard()
        self.keyboard.dispatcher["keymap"] = self._keymap_changed
        self.keyboard.dispatcher["enter"] = lambda *_: None
        self.keyboard.dispatcher["leave"] = lambda *_: None
        self.keyboard.dispatcher["key"] = self._key
        self.keyboard.dispatcher["modifiers"] = self._modifiers
        self.keyboard.dispatcher["repeat_info"] = lambda *_: None

    def _keymap_changed(self, _kb, format_, fd, size):
        try:
            import mmap as _mmap

            mapping = _mmap.mmap(fd, size, prot=_mmap.PROT_READ)
            text = mapping.read(size).decode("utf-8", "replace").rstrip("\x00")
            mapping.close()
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
        self._load_keymap(text)

    def _load_keymap(self, text):
        try:
            import xkbcommon

            context = xkbcommon.Context()
            self._keymap = context.keymap_new_from_string(text)
            self._xkb_state = self._keymap.state_new()
            self.xkb = xkbcommon
            proc.log("xkbcommon: раскладка загружена")
        except Exception as error:  # noqa: BLE001
            proc.log(f"xkbcommon недоступен, ввод текста ограничен: {error}")
            self.xkb = None

    def _modifiers(self, _kb, serial, depressed, latched, locked, group):
        if self._xkb_state is not None:
            try:
                self._xkb_state.update_mask(depressed, latched, locked, 0, 0, group)
            except Exception:  # pragma: no cover
                pass

    def _key(self, _kb, serial, time_ms, key, state):
        if state != 1:  # только нажатие
            return
        desktop = self.backend.desktop
        name = self.KEY_NAMES.get(key, "")
        alt = self._modifier_active("alt")
        if name == "TAB" and alt:
            name = "ALT_TAB"
        elif key == 56 and alt:
            return
        text = ""
        if self._xkb_state is not None and not name:
            try:
                text = self._utf8(key)
            except Exception:  # pragma: no cover
                text = ""
        if name == "ALT_TAB" or (name and name in ("ESC", "ENTER", "BACKSPACE", "UP",
                                                  "DOWN", "TAB")):
            desktop.key(name, "")
            self.backend.request_paint()
            return
        if key in (125, 126) and self._modifier_active("super", "logo", "win"):
            desktop.key("SUPER", "")
            self.backend.request_paint()
            return
        if text and desktop.state.overlay == "appmenu" and not self._modifier_active("super"):
            desktop.key("TEXT", text)
            self.backend.request_paint()

    def _modifier_active(self, *names):
        # Проверка по зажатым клавишам: wl_keyboard не сообщает модификаторы
        # до события key, поэтому состояние берём из xkb.
        if self._xkb_state is None:
            return False
        try:
            mask = self._xkb_state.serialize_mods(self.xkb.SerializedMods.alt) \
                if self.xkb is not None else 0
            return bool(mask)
        except Exception:  # pragma: no cover
            return False

    def _utf8(self, key):
        """Преобразование keycode → строка (keycode Wayland на 8 больше XKB)."""
        try:
            sym = self._xkb_state.key_get_one_sym(key + 8)
            length = self._xkb_state.key_get_utf8(key + 8)
            if isinstance(length, bytes):
                return length.decode("utf-8", "ignore")
        except Exception:  # pragma: no cover
            return ""
        return ""


# --- бэкенд --------------------------------------------------------------
class WaylandBackend:
    def __init__(self, desktop):
        _require_pywayland()
        self.desktop = desktop
        self.closing = False
        self._paint_requested = True
        self.layer_surfaces: dict[str, LayerSurface] = {}
        self.panel_position = desktop.settings.get("panel", "position")
        self.shm = None
        self.compositor = None
        self.layer_shell = None
        self.seat = None

        from pywayland.client import Display
        from pywayland.protocol.wayland import WlCompositor, WlSeat, WlShm

        self.display = Display()
        try:
            self.display.connect()
        except ValueError as error:
            raise WaylandUnavailable(f"не удалось подключиться к Wayland: {error}") from error

        self.registry = self.display.get_registry()
        self.registry.dispatcher["global"] = self._on_global
        self.display.roundtrip()

        if self.shm is None:
            raise WaylandUnavailable("композитор не предоставляет wl_shm")
        if self.compositor is None:
            raise WaylandUnavailable("композитор не предоставляет wl_compositor")
        if self.layer_shell is None:
            raise WaylandUnavailable(
                "композитор не поддерживает wlr-layer-shell — нужен Sway или другой wlroots"
            )

        self.seat_input = SeatInput(self)
        self.keyboard_input = KeyboardInput(self)
        if self.seat is not None:
            self.seat.dispatcher["capabilities"] = self._on_capabilities
            self.seat.dispatcher["name"] = lambda *_: None

        self._anchors = _anchor_values()
        self._build_base_surfaces()

    # --- registry --------------------------------------------------------
    def _on_global(self, registry, name, interface, version):
        if interface == "wl_compositor":
            from pywayland.protocol.wayland import WlCompositor

            self.compositor = registry.bind(name, WlCompositor, min(version, 4))
        elif interface == "wl_shm":
            from pywayland.protocol.wayland import WlShm

            self.shm = registry.bind(name, WlShm, 1)
        elif interface == "wl_seat":
            from pywayland.protocol.wayland import WlSeat

            self.seat = registry.bind(name, WlSeat, min(version, 7))
        elif interface == "zwlr_layer_shell_v1":
            from pywayland.protocol.wlr_layer_shell_unstable_v1 import ZwlrLayerShellV1

            self.layer_shell = registry.bind(name, ZwlrLayerShellV1, min(version, 4))

    def _on_capabilities(self, seat, capabilities):
        from pywayland.protocol.wayland import WlSeat

        if capabilities & WlSeat.capability.pointer.value:
            if self.seat_input.pointer is None:
                self.seat_input.bind(seat)
        if capabilities & WlSeat.capability.keyboard.value:
            if self.keyboard_input.keyboard is None:
                self.keyboard_input.bind(seat)

    # --- поверхности -----------------------------------------------------
    def _screen_size(self):
        return (self.desktop.width, self.desktop.height)

    def _build_base_surfaces(self):
        desktop = self.desktop
        anchors = self._anchors
        w, h = self._screen_size()
        panel_h = desktop.theme.metric("panel_height")
        panel_anchor = anchors["top"] if self.panel_position == "top" else anchors["bottom"]

        self.desktop_layer = LayerSurface(
            self, "desktop", w, h, anchors["all"], 0, keyboard=False,
            layer="background")
        self.layer_surfaces["desktop"] = self.desktop_layer

        self.panel_layer = LayerSurface(
            self, "panel", w, panel_h, panel_anchor, panel_h, keyboard=False,
            layer="top")
        self.layer_surfaces["panel"] = self.panel_layer

    def surface_by_wl(self, wl_surface):
        for layer in self.layer_surfaces.values():
            if layer.surface == wl_surface:
                return layer
        return None

    def request_paint(self):
        self._paint_requested = True

    def paint_all(self):
        desktop = self.desktop
        self._paint_requested = False
        self.panel_position = desktop.settings.get("panel", "position")
        descriptions = {s.key: s for s in desktop.surfaces()}

        for key in list(self.layer_surfaces):
            if key not in descriptions:
                self.layer_surfaces.pop(key).destroy()

        for key, description in descriptions.items():
            layer = self.layer_surfaces.get(key)
            if layer is None:
                layer = self._create_layer(key, description)
                if layer is None:
                    continue
            if not layer.configured and layer.previous is None:
                # Ждём configure от композитора: размеры ещё не финальные.
                if layer.key in ("desktop", "panel") and layer.configured:
                    pass
            canvas = desktop.render_surface(key, (0, 0, layer.width, layer.height))
            layer.paint(canvas)

    def _create_layer(self, key, description):
        anchors = self._anchors
        box = description.box
        x0, y0, x1, y1 = [int(round(v)) for v in box]
        if key in ("switcher", "settings"):
            size = (self.desktop.width, self.desktop.height)
            anchor = anchors["all"]
            origin = (0, 0)
        else:
            size = (max(1, x1 - x0), max(1, y1 - y0))
            anchor = anchors["top_left"] if self.panel_position == "top" else anchors["bottom_left"]
            origin = (x0, y0)
        layer = LayerSurface(self, key, size[0], size[1], anchor, 0,
                             keyboard=description.interactive, layer="overlay",
                             origin=origin)
        self.layer_surfaces[key] = layer
        return layer

    # --- цикл ------------------------------------------------------------
    def run(self, tick_callback=None, fps=10):
        import errno
        from pywayland import lib as wl_lib

        interval = 1.0 / max(1, fps)
        last_tick = 0.0
        fd = self.display.get_fd()
        self.display.flush()
        while not self.closing:
            try:
                readable, _, _ = select.select([fd], [], [], interval)
                if readable:
                    try:
                        self.display.dispatch(block=False)
                    except Exception as error:  # noqa: BLE001
                        if "closed" in str(error).lower():
                            break
                        raise
                else:
                    self.display.dispatch(block=False)
                self.display.flush()
            except BrokenPipeError:
                break
            except OSError as error:
                if error.errno in (errno.EPIPE, errno.ECONNRESET):
                    break
                raise
            now = time.monotonic()
            if now - last_tick >= 1.0:
                last_tick = now
                dirty = self.desktop.tick()
                if tick_callback is not None:
                    try:
                        tick_callback()
                    except Exception as error:  # noqa: BLE001
                        proc.log(f"tick: {error}")
                if dirty:
                    self._paint_requested = True
            expected = {s.key for s in self.desktop.surfaces()}
            if expected != set(self.layer_surfaces):
                self._paint_requested = True
            if self._paint_requested:
                try:
                    self.paint_all()
                except Exception:  # noqa: BLE001
                    proc.log("paint failed:\n" + traceback.format_exc())
            if self.desktop.ctx.quit_requested:
                break
        self.close()

    def close(self):
        for layer in list(self.layer_surfaces.values()):
            layer.destroy()
        self.layer_surfaces.clear()
        try:
            self.display.disconnect()
        except Exception:  # pragma: no cover
            pass


def _layer_value(layer: str) -> int:
    from pywayland.protocol.wlr_layer_shell_unstable_v1 import ZwlrLayerShellV1

    return getattr(ZwlrLayerShellV1.layer, layer).value


def _keyboard_interactivity_value(keyboard: bool) -> int:
    from pywayland.protocol.wlr_layer_shell_unstable_v1 import ZwlrLayerSurfaceV1

    interactivity = (
        ZwlrLayerSurfaceV1.keyboard_interactivity.on_demand
        if keyboard
        else ZwlrLayerSurfaceV1.keyboard_interactivity.none
    )
    return interactivity.value


def _anchor_values():
    from pywayland.protocol.wlr_layer_shell_unstable_v1 import ZwlrLayerSurfaceV1

    top = ZwlrLayerSurfaceV1.anchor.top.value
    bottom = ZwlrLayerSurfaceV1.anchor.bottom.value
    left = ZwlrLayerSurfaceV1.anchor.left.value
    right = ZwlrLayerSurfaceV1.anchor.right.value
    return {
        "all": top | bottom | left | right,
        "top": top,
        "bottom": bottom,
        "left": left,
        "right": right,
        "top_left": top | left,
        "bottom_left": bottom | left,
        "top_right": top | right,
        "bottom_right": bottom | right,
    }


def check_protocols() -> tuple[bool, str]:
    """Быстрая проверка окружения (используется в --doctor)."""
    if not os.environ.get("WAYLAND_DISPLAY"):
        return False, "WAYLAND_DISPLAY не задан: запустите внутри сеанса Sway"
    try:
        _require_pywayland()
    except WaylandUnavailable as error:
        return False, str(error)
    return True, "pywayland и протоколы layer-shell доступны"
