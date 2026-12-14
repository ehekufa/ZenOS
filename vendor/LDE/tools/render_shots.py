#!/usr/bin/env python3
"""Скриншоты интерфейса LDE во всех состояниях.

Кадры строятся тем же кодом, что рисует оболочку под Sway, поэтому
скриншоты совпадают с реальным интерфейсом. Скрипт не требует дисплея.

    python3 tools/render_shots.py --outdir build/shots [--size 1280x720]
"""

from __future__ import annotations

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--outdir", default=str(ROOT / "build" / "shots"))
    parser.add_argument("--size", default="1280x720")
    parser.add_argument("--themes", default="dark,light")
    args = parser.parse_args(argv)

    try:
        from lde.cli import _demo_state, make_desktop
        from lde.config import Settings
    except ImportError as error:
        print(f"render_shots: {error}", file=sys.stderr)
        return 2

    width, height = (int(v) for v in args.size.lower().split("x"))
    outdir = pathlib.Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    written = []

    shots = (
        ("desktop", None),
        ("appmenu", "appmenu"),
        ("quick", "quick"),
        ("calendar", "calendar"),
        ("store", "store"),
        ("timezone", "timezone"),
        ("settings-theme", "settings"),
        ("switcher", "switcher"),
    )
    for theme_mode in args.themes.split(","):
        settings = Settings(pathlib.Path("/tmp/lde-shots-settings.json"))
        settings.data["theme"]["mode"] = theme_mode
        settings.data["theme"]["wallpaper"] = "aurora"
        desktop = make_desktop(settings)
        desktop._settings_changed()
        desktop.resize(width, height)
        _demo_state(desktop)
        for name, overlay in shots:
            desktop.state.overlay = overlay
            desktop.state.settings_section = "theme"
            canvas = desktop.render_frame()
            if overlay == "timezone":
                # На карте — текущий пояс по умолчанию: видно подсветку страны.
                pass
            if overlay in ("switcher", "settings", "store", "timezone"):
                surface = next(s for s in desktop.surfaces() if s.key == overlay)
                layer = desktop.render_surface(overlay, surface.box)
                canvas.paste(layer.image, (int(surface.box[0]), int(surface.box[1])))
            path = outdir / f"lde-{name}-{theme_mode}.png"
            canvas.to_png(path)
            written.append(path)
        # Дополнительные разделы настроек.
        desktop.state.overlay = "settings"
        for section in ("panel", "behavior", "system"):
            desktop.state.settings_section = section
            canvas = desktop.render_frame()
            surface = next(s for s in desktop.surfaces() if s.key == "settings")
            layer = desktop.render_surface("settings", surface.box)
            canvas.paste(layer.image, (int(surface.box[0]), int(surface.box[1])))
            path = outdir / f"lde-settings-{section}-{theme_mode}.png"
            canvas.to_png(path)
            written.append(path)

    for path in written:
        print(path)
    print(f"render_shots: {len(written)} снимков в {outdir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
