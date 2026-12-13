#!/usr/bin/env python3
"""Замер памяти и времени кадра: LDE на разных разрешениях.

    python3 tools/bench_memory.py [--frames 10]

Печатает пиковый RSS процесса оболочки и среднее время полного кадра —
по этим числам заполняется docs/size-report.md.
"""

from __future__ import annotations

import argparse
import pathlib
import resource
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frames", type=int, default=10)
    args = parser.parse_args(argv)

    from lde.cli import _demo_state, make_desktop
    from lde.config import Settings

    settings = Settings(pathlib.Path("/tmp/lde-bench-settings.json"))
    desktop = make_desktop(settings)
    _demo_state(desktop)

    baseline = rss_mb()
    print(f"RSS после запуска:            {baseline:6.1f} MB")
    for width, height in ((1280, 720), (1920, 1080), (2560, 1440)):
        desktop.resize(width, height)
        for overlay in (None, "appmenu", "quick", "settings"):
            desktop.state.overlay = overlay
            desktop.render_frame()
        start = time.perf_counter()
        for index in range(args.frames):
            desktop.state.overlay = "appmenu" if index % 2 else None
            desktop.render_frame()
        per_frame = (time.perf_counter() - start) / args.frames * 1000
        print(f"{width}x{height}: кадр {per_frame:5.1f} ms, "
              f"пиковый RSS {rss_mb():6.1f} MB")
    print("\nКомпоненты памяти: кадр экрана (4 байта/пиксель) + кеш обоев +")
    print("буферы wl_shm (по одному на поверхность) + интерпретатор Python.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
