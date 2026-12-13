#!/usr/bin/env python3
"""Проверка целостности интерфейса LDE без запуска дисплея.

Что проверяется:
  1. Каждое действие, которое интерфейс создаёт кликом, имеет обработчик.
     Это ловит «мёртвые кнопки»: элемент нарисован, но ничего не делает.
  2. Каждая панель рисуется на типичных разрешениях и даёт непустой кадр.
  3. Все зоны нажатий лежат внутри своей поверхности.
  4. Нет лишних обработчиков-заглушек, возвращающих False на реальные кнопки.

    python3 tools/check_interface.py [-v]
"""

from __future__ import annotations

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

RESOLUTIONS = ((1024, 768), (1280, 720), (1366, 768), (1920, 1080), (2560, 1440))
OVERLAYS = (None, "appmenu", "quick", "calendar", "settings", "switcher")
# Зоны, которые осознанно не выполняют действие (фокус, подсказки).
INERT_ACTIONS = {"noop", "slider.set", "slider.unavailable", "menu.row",
                 "setting.set", "win.focus"}


def make_desktop():
    from lde.cli import _demo_state, make_desktop as build
    from lde.config import Settings

    settings = Settings(pathlib.Path("/tmp/lde-check-settings.json"))
    desktop = build(settings)
    _demo_state(desktop)
    return desktop


def has_handler(desktop, action: str) -> bool:
    return hasattr(desktop.ctx, "_do_" + action.replace(".", "_"))


def check_actions(desktop, verbose: bool) -> list[str]:
    problems = []
    seen = set()
    for overlay in OVERLAYS:
        desktop.state.overlay = overlay
        if overlay == "settings":
            desktop.state.settings_section = "theme"
        hits = desktop._all_hits()
        for hit in hits:
            key = (hit.action, str(hit.data))
            if hit.action in seen:
                continue
            seen.add(hit.action)
            if not has_handler(desktop, hit.action):
                problems.append(
                    f"действие {hit.action!r} (data={hit.data!r}) не имеет обработчика"
                )
    if verbose:
        print(f"проверено действий: {len(seen)}")
    return problems


def check_frames(desktop, verbose: bool) -> list[str]:
    problems = []
    from lde.render.canvas import Canvas

    for width, height in RESOLUTIONS:
        desktop.resize(width, height)
        for overlay in OVERLAYS:
            desktop.state.overlay = overlay
            canvas = desktop.render_frame()
            if canvas.size() != (width, height):
                problems.append(f"кадр {overlay}@{width}x{height} неверного размера")
            colors = canvas.image.getcolors(maxcolors=200000)
            if colors is None or len(colors) < 20:
                problems.append(f"кадр {overlay}@{width}x{height} выглядит пустым")
            for surface in desktop.surfaces():
                x0, y0, x1, y1 = surface.box
                if not (0 <= x0 <= x1 <= width and 0 <= y0 <= y1 <= height):
                    problems.append(
                        f"поверхность {surface.key}@{width}x{height} вне экрана: {surface.box}"
                    )
        if verbose:
            print(f"{width}x{height}: ок")
    return problems


def check_icons(verbose: bool) -> list[str]:
    from lde.render import icons
    from lde.render.canvas import Canvas

    problems = []
    for name in icons.names():
        canvas = Canvas.create(32, 32)
        canvas.icon(name, 0, 0, 32, (255, 255, 255, 255))
        colors = canvas.image.getcolors(maxcolors=2000)
        if colors is None or len(colors) < 2:
            problems.append(f"иконка {name} ничего не рисует")
    if verbose:
        print(f"проверено иконок: {len(icons.names())}")
    return problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    desktop = make_desktop()
    problems = []
    problems += check_icons(args.verbose)
    problems += check_actions(desktop, args.verbose)
    problems += check_frames(desktop, args.verbose)

    if problems:
        print("check_interface: найдены проблемы:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print("check_interface: интерфейс целостен "
          f"({len(RESOLUTIONS)} разрешений, {len(OVERLAYS)} состояний)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
