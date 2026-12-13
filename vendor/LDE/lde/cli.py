"""Командная строка LDE.

    lde-shell                 запустить оболочку под Sway (Wayland)
    lde-shell --render FILE   отрисовать кадр в PNG (тест/скриншот)
    lde-shell --doctor        проверить окружение и зависимости
    lde-settings              открыть настройки LDE
    lde-preview --port 8088   превью интерфейса в браузере
"""

from __future__ import annotations

import argparse
import os
import sys

from lde import __version__
from lde.config import Settings
from lde.system import proc, sysinfo
from lde.system.actions import Actions
from lde.system.apps import AppIndex, builtin_apps
from lde.system.sway_ipc import NullSway, SwayIPC


def build_components(settings: Settings, sway=None, apps=None):
    """Создаёт Actions и AppIndex; используется всеми фронтендами и тестами."""
    if sway is None:
        sway = SwayIPC(auto_connect=False)
        socket_path = sway.socket_path
        if socket_path:
            try:
                sway.connect()
            except Exception:  # noqa: BLE001 - подключение не критично
                pass
    if apps is None:
        discovered = AppIndex()
        discovered.apps = builtin_apps() + discovered.apps
        apps = discovered
    actions = Actions(settings, sway, apps)
    return actions, apps, sway


def default_state(actions, settings):
    from lde.shell.state import State

    state = State()
    state.indicators = actions.indicators() if actions else {}
    state.compositor_connected = bool(getattr(actions.sway, "connected", False))
    state.compositor_error = getattr(actions.sway, "last_error", "")
    state.scale = settings.theme().scale
    return state


def make_desktop(settings=None, sway=None, apps=None, state=None):
    """Готовый рабочий стол для тестов, превью и скриншотов."""
    from lde.shell.desktop import Desktop

    settings = settings or Settings()
    actions, apps, sway = build_components(settings, sway, apps)
    state = state or default_state(actions, settings)
    desktop = Desktop(settings, state, actions, apps)
    return desktop


def sync_from_compositor(desktop) -> None:
    """Забирает окна/столы из Sway в состояние оболочки."""
    sway = desktop.actions.sway
    state = desktop.state
    if not getattr(sway, "connected", False):
        state.compositor_connected = False
        state.compositor_error = getattr(sway, "last_error", "")
        return
    try:
        tree = sway.get_tree()
        workspaces = sway.get_workspaces()
    except Exception as error:  # noqa: BLE001
        state.compositor_connected = False
        state.compositor_error = str(error)
        return
    from lde.system.sway_ipc import parse_windows, parse_workspaces

    state.compositor_connected = True
    state.set_windows(parse_windows(tree), parse_workspaces(workspaces))


# --- --doctor ------------------------------------------------------------
def doctor() -> int:
    ok = True
    print(f"LDE {__version__} — проверка окружения")
    print(f"  python      : {sys.version.split()[0]}")
    try:
        from PIL import __version__ as pillow_version

        print(f"  Pillow      : {pillow_version}")
    except ImportError:
        print("  Pillow      : НЕ УСТАНОВЛЕН (нужен py3-pillow)")
        ok = False
    try:
        from lde.render.fonts import ui_font_path

        path = ui_font_path()
        print(f"  шрифт       : {path or 'НЕ НАЙДЕН (нужен ttf-dejavu)'}")
        ok = ok and bool(path)
    except Exception as error:  # noqa: BLE001
        print(f"  шрифт       : ошибка {error}")
        ok = False
    try:
        import pywayland  # noqa: F401
        from pywayland.protocol.wlr_layer_shell_unstable_v1 import (  # noqa: F401
            ZwlrLayerShellV1,
        )

        print("  pywayland   : установлен")
        print("  layer-shell : протокол wlroots установлен")
    except ImportError as error:
        print(f"  pywayland   : не готов для Wayland-режима ({error})")
        print("  layer-shell : нужен wlr-layer-shell-unstable-v1")
        ok = False
    display = os.environ.get("WAYLAND_DISPLAY", "")
    print(f"  WAYLAND_DISPLAY: {display or 'не задан'}")
    socket_path = SwayIPC.discover()
    print(f"  sway socket : {socket_path or 'не найден'}")
    for name, label in (("sway", "композитор"), ("pactl", "громкость"),
                        ("grim", "скриншоты"), ("foot", "терминал")):
        print(f"  {name:<12}: {proc.which(name) or 'нет'} ({label})")
    memory = sysinfo.memory()
    if memory:
        print(f"  память      : {memory['used_mb']}/{memory['total_mb']} МБ")
    print("  итог        : " + ("готово к запуску" if ok else "есть проблемы (см. выше)"))
    return 0 if ok else 1


# --- рендер кадра --------------------------------------------------------
def render_screenshot(path, width=1280, height=720, overlay=None, demo=False,
                      settings=None, sway=None, apps=None, mode=None, theme_mode=None):
    from lde.theme import Theme

    settings = settings or Settings()
    if theme_mode:
        settings.data["theme"]["mode"] = theme_mode
    desktop = make_desktop(settings, sway=sway, apps=apps)
    desktop.resize(width, height)
    sync_from_compositor(desktop)
    if demo or overlay:
        _demo_state(desktop)
    if overlay:
        desktop.state.overlay = overlay
        if overlay == "appmenu":
            desktop.state.menu_query = ""
    canvas = desktop.render_frame(width, height)
    if overlay in ("switcher", "settings", "appmenu", "quick", "calendar",
                   "store", "timezone"):
        # Всплывающие панели на весь экран рисуем повторно поверх кадра.
        surface = next(s for s in desktop.surfaces() if s.key == overlay)
        layer = desktop.render_surface(overlay, surface.box)
        canvas.paste(layer.image, (int(surface.box[0]), int(surface.box[1])))
    canvas.to_png(path)
    return path


def _demo_state(desktop):
    """Демонстрационные данные для скриншотов и превью (только вне Sway)."""
    state = desktop.state
    if state.compositor_connected:
        return
    if desktop.actions.apps.get("lde-settings") is None:
        return
    state.compositor_connected = True
    state.windows = [
        {"id": 1, "title": "LDE Настройки", "app_id": "lde-settings", "focused": True,
         "workspace": "1", "urgent": False},
        {"id": 2, "title": "Foot — терминал", "app_id": "foot", "focused": False,
         "workspace": "1", "urgent": False},
        {"id": 3, "title": "C_OS App Center", "app_id": "c-os-app-center", "focused": False,
         "workspace": "2", "urgent": False},
    ]
    state.workspaces = [
        {"num": 1, "name": "1", "focused": True, "visible": True, "output": "HEADLESS-1"},
        {"num": 2, "name": "2", "focused": False, "visible": False, "output": "HEADLESS-1"},
    ]
    state.current_workspace = 1
    desktop.refresh_indicators()


# --- main ---------------------------------------------------------------
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="lde-shell", description="LDE — Light Desktop Environment")
    parser.add_argument("--version", action="version", version=f"LDE {__version__}")
    parser.add_argument("--doctor", action="store_true", help="проверить окружение")
    parser.add_argument("--render", metavar="PNG", help="отрисовать кадр в PNG и выйти")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--overlay", choices=("appmenu", "switcher", "quick",
                                              "calendar", "settings", "store", "timezone"))
    parser.add_argument("--demo", action="store_true", help="демо-данные для скриншота")
    parser.add_argument("--theme", choices=("dark", "light"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("LDE_PREVIEW_PORT", 8088)),
                        help="порт превью (--preview)")
    parser.add_argument("--host", default="0.0.0.0", help="адрес превью (--preview)")
    parser.add_argument("--no-demo", action="store_true",
                        help="не подставлять демо-окна в превью")
    parser.add_argument("--restart", action="store_true", help="мягкий перезапуск оболочки")
    parser.add_argument("--ctl", metavar="COMMAND",
                        help="отправить команду запущенной оболочке (для биндингов Sway)")
    parser.add_argument("--ctl-list", action="store_true", help="список команд --ctl")
    parser.add_argument("--preview", action="store_true",
                        help="открыть превью в браузере (см. lde-preview)")
    parser.add_argument("--shortcuts", action="store_true",
                        help="вывести биндинги Sway для клавиш LDE")
    args = parser.parse_args(argv)

    if args.doctor:
        return doctor()

    if args.shortcuts:
        from lde.shell.shortcuts import sway_lines

        print("\n".join(sway_lines()))
        return 0

    if args.ctl_list:
        from lde.control import COMMANDS

        print("\n".join(COMMANDS))
        return 0

    if args.ctl:
        from lde.control import command_payload, send

        payload = command_payload(args.ctl)
        if payload is None:
            print(f"lde-shell: неизвестная команда {args.ctl!r} (см. --ctl-list)",
                  file=sys.stderr)
            return 64
        reply = send(payload)
        if not reply.get("ok"):
            print(f"lde-shell: {reply.get('error', 'команда не выполнена')}", file=sys.stderr)
            return 1
        return 0

    if args.preview:
        return preview_main([
            "--port", str(args.port), "--host", args.host,
            "--width", str(args.width), "--height", str(args.height),
            "--demo" if (args.demo and not args.no_demo) else "--no-demo",
            *(["--overlay", args.overlay] if args.overlay else []),
        ])

    if args.render:
        path = render_screenshot(args.render, args.width, args.height, args.overlay,
                                 args.demo, mode=None, theme_mode=args.theme)
        print(path)
        return 0

    if args.restart:
        # Перезапуск: новый процесс подхватит настройки, старый завершится.
        settings = Settings()
        state_path = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "lde.pid")
        try:
            with open(state_path, encoding="ascii") as handle:
                pid = int(handle.read().strip())
            os.kill(pid, 15)
        except (OSError, ValueError):
            pass
        return run_wayland()

    return run_wayland()


def apply_control(desktop, message) -> bool:
    """Единая обработка команд control-канала (используется и в тестах)."""
    kind = message.get("kind")
    value = message.get("value")
    if kind == "key":
        return bool(desktop.key(str(value)))
    if kind == "action":
        return bool(desktop.ctx.dispatch(str(value)))
    if kind == "click":
        return bool(desktop.pointer_press(int(message.get("x", 0)),
                                          int(message.get("y", 0))))
    return False


def run_wayland() -> int:
    from lde.backends.wayland import WaylandBackend, WaylandUnavailable

    settings = Settings()
    desktop = make_desktop(settings)
    sync_from_compositor(desktop)
    try:
        backend = WaylandBackend(desktop)
    except WaylandUnavailable as error:
        proc.log(f"Wayland недоступен: {error}")
        print(f"lde-shell: {error}", file=sys.stderr)
        print("Подсказка: запустите внутри сеанса Sway (см. docs/lde.md).", file=sys.stderr)
        return 2

    # PID-файл для мягкого перезапуска.
    pid_path = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "lde.pid")
    try:
        with open(pid_path, "w", encoding="ascii") as handle:
            handle.write(str(os.getpid()))
    except OSError:
        pid_path = None

    # Подписка на события Sway: окна, рабочие столы, выход.
    sway = desktop.actions.sway
    if getattr(sway, "connected", False):
        def on_event(name, payload):
            if name == "shutdown":
                desktop.state.compositor_connected = False
            sync_from_compositor(desktop)
            desktop.refresh_indicators()
            backend.request_paint()

        sway.add_listener(on_event)
        sway.start_event_loop()

    def tick():
        desktop.refresh_indicators()
        sync_from_compositor(desktop)

    from lde.control import ControlServer

    def dispatch_control(message):
        result = apply_control(desktop, message)
        backend.request_paint()
        return bool(result)

    control = ControlServer(dispatch_control)
    control.start()

    try:
        backend.run(tick_callback=tick)
    except KeyboardInterrupt:
        pass
    finally:
        control.stop()
        if pid_path:
            try:
                os.unlink(pid_path)
            except OSError:
                pass
    return 0


def settings_main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="lde-settings")
    parser.add_argument("--render", metavar="PNG")
    parser.add_argument("--section", default="theme")
    args = parser.parse_args(argv)
    if args.render:
        settings = Settings()
        desktop = make_desktop(settings)
        _demo_state(desktop)
        desktop.state.overlay = "settings"
        desktop.state.settings_section = args.section
        canvas = desktop.render_frame(desktop.width, desktop.height)
        canvas.to_png(args.render)
        print(args.render)
        return 0
    # В оболочке настройки открываются как панель: просим оболочку перерисоваться.
    if proc.which("lde-shell"):
        return 0 if proc.spawn(["lde-shell", "--settings"]) else 2
    print("lde-settings: оболочка LDE не запущена", file=sys.stderr)
    return 2





def _unused():  # noqa: D401 - маркер конца файла
    return None


def preview_main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="lde-preview", description="Превью LDE в браузере")
    parser.add_argument("--port", type=int, default=int(os.environ.get("LDE_PREVIEW_PORT", 8088)))
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--demo", action="store_true",
                        help="показать демонстрационные окна (без Sway)")
    parser.add_argument("--no-demo", action="store_true")
    parser.add_argument("--overlay", choices=("appmenu", "switcher", "quick",
                                              "calendar", "settings", "store", "timezone"))
    args = parser.parse_args(argv)

    from lde.backends.preview import serve

    settings = Settings()
    desktop = make_desktop(settings)
    sync_from_compositor(desktop)
    desktop.resize(args.width, args.height)
    demo = args.demo or (not args.no_demo and not desktop.state.compositor_connected)
    if demo and not desktop.state.compositor_connected:
        _demo_state(desktop)
    if args.overlay:
        desktop.state.overlay = args.overlay

    def tick():
        sync_from_compositor(desktop)
        desktop.refresh_indicators()

    serve(desktop, port=args.port, host=args.host, tick=tick,
          mode_label="Sway" if desktop.state.compositor_connected else "превью")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
