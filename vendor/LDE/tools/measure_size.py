#!/usr/bin/env python3
"""Измерение размера LDE и её зависимостей.

Считаются реальные файлы на диске (не «на глаз»), в двух группах:

1. **Собственный код LDE** — файлы пакета ``lde/``, лаунчеры и ресурсы.
2. **Зависимости, которые появляются вместе с LDE** — то, чего в базовом
   ZenOS без LDE не было бы: py3-pillow (+ numpy не используется), сами
   шрифты DejaVu, если их нет.

Sway, wlroots, libwayland, libxkbcommon, python3, foot, seatd уже входят в
live-среду ZenOS (см. README репозитория ZenOS и tools/alpine/c-os-launcher),
поэтому они считаются «уже установленными» и приводятся справочно, а не
входят в бюджет LDE. Это важно для честности ориентира «около 100 MB».

Источники данных:
  * Alpine: ``apk info -s <pkg>`` (точный размер установленных файлов) и
    ``apk info -L`` для состава. Если сборка идёт на Alpine — берём оттуда.
  * Иначе: размеры найденных в системе файлов пакетов Python
    (dist-info/RECORD) — как в этом окружении.

    python3 tools/measure_size.py [--json]

Возвращает код 0, если бюджет соблюдён.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

BUDGET_MB = 100.0

# Пакеты, которые LDE добавляет к базовому ZenOS.
LDE_PACKAGES = {
    "py3-pillow": "растеризация кадра, шрифты, PNG",
    "ttf-dejavu": "шрифты интерфейса (обычно уже стоит)",
}

# Пакеты, которые нужны LDE, но уже есть в live-среде ZenOS.
SHARED_PACKAGES = {
    "python3": "интерпретатор оболочки",
    "sway": "Wayland-композитор (wlroots), источник layer-shell и IPC",
    "swaybg": "не используется LDE (обои рисует сама оболочка)",
    "libxkbcommon": "раскладка клавиатуры",
}


def human(mb: float) -> str:
    if mb >= 1024:
        return f"{mb / 1024:.2f} GB"
    if mb < 1:
        return f"{mb * 1024:.0f} KB"
    return f"{mb:.1f} MB"


def dir_size(path: pathlib.Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                continue
    return total


def apk_size(package: str) -> int | None:
    """Размер установленных файлов пакета по данным apk (Alpine)."""
    if not shutil.which("apk"):
        return None
    try:
        out = subprocess.run(["apk", "info", "-s", package], capture_output=True,
                             text=True, timeout=20, check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    if not out or not out.endswith("B"):
        return None
    number = out[:-1].strip()
    units = {"KiB": 1024, "MiB": 1024 ** 2, "GiB": 1024 ** 3, "B": 1}
    for unit, factor in units.items():
        if number.endswith(unit):
            try:
                return int(float(number[:-len(unit)].strip()) * factor)
            except ValueError:
                return None
    return None


def python_package_size(name: str) -> int | None:
    """Размер установленного Python-пакета по его .dist-info/RECORD."""
    import importlib.util

    spec = importlib.util.find_spec(name)
    if spec is None or not spec.origin:
        return None
    site = pathlib.Path(spec.origin).resolve().parent
    total = dir_size(site)
    # Найти dist-info с RECORD и просуммировать точные размеры файлов.
    for candidate in list(site.parent.glob(f"{name.replace('_', '-')}*.dist-info")) + \
            list(site.parent.glob(f"{name}*.dist-info")) + \
            list(site.parent.glob(f"*{name}*.dist-info")):
        record = candidate / "RECORD"
        if not record.exists():
            continue
        total = 0
        for line in record.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split(",")
            if len(parts) < 3 or not parts[2].strip().isdigit():
                continue
            total += int(parts[2])
        break
    return total


def fonts_size() -> int:
    total = 0
    for candidate in (
        "/usr/share/fonts/truetype/dejavu",
        "/usr/share/fonts/dejavu",
        "/usr/share/fonts/TTF",
    ):
        path = pathlib.Path(candidate)
        if path.is_dir():
            total += dir_size(path)
    return total


def own_code_size() -> dict:
    parts = {}
    lde_dir = ROOT / "lde"
    parts["lde/ (пакет)"] = dir_size(lde_dir)
    parts["bin/ (лаунчеры)"] = dir_size(ROOT / "bin") if (ROOT / "bin").is_dir() else 0
    parts["packaging/ (ярлыки)"] = dir_size(ROOT / "packaging") if (ROOT / "packaging").is_dir() else 0
    # Только документация, которая едет в пакет (docs/*.md); скриншоты docs/images/
    # — репозиторный артефакт и в установку не входят.
    docs = ROOT / "docs"
    parts["docs/*.md"] = sum(f.stat().st_size for f in docs.glob("*.md")) if docs.is_dir() else 0
    return parts


def measure() -> dict:
    own = own_code_size()
    own_total = sum(own.values())

    deps = {}
    deps_source = {}
    for package, purpose in LDE_PACKAGES.items():
        size = apk_size(package)
        source = "apk info -s"
        if size is None:
            if package == "py3-pillow":
                size = python_package_size("PIL") or python_package_size("pillow")
                source = "dist-info/RECORD"
            elif package == "ttf-dejavu":
                size = fonts_size() or None
                source = "du /usr/share/fonts"
        if size is None:
            continue
        deps[package] = {"bytes": size, "purpose": purpose, "source": source}
        deps_source[package] = source

    shared = {}
    for package, purpose in SHARED_PACKAGES.items():
        size = apk_size(package)
        if size is not None:
            shared[package] = {"bytes": size, "purpose": purpose, "source": "apk info -s"}

    deps_total = sum(item["bytes"] for item in deps.values())
    shared_total = sum(item["bytes"] for item in shared.values())
    return {
        "own": own,
        "own_total": own_total,
        "deps": deps,
        "deps_total": deps_total,
        "shared": shared,
        "shared_total": shared_total,
        "budget_bytes": int(BUDGET_MB * 1024 * 1024),
    }


def report(data: dict) -> bool:
    mb = 1024 * 1024
    print("LDE — измерение размера")
    print("=" * 68)
    print(f"бюджет: {BUDGET_MB:.0f} MB ({data['budget_bytes']} байт)\n")

    print("Собственный код LDE")
    for name, size in data["own"].items():
        print(f"  {name:<28} {human(size / mb):>10}")
    print(f"  {'итого':<28} {human(data['own_total'] / mb):>10}\n")

    print("Зависимости, которые добавляет LDE")
    if not data["deps"]:
        print("  (не найдены локально — запустите на Alpine для точных цифр)")
    for name, item in data["deps"].items():
        print(f"  {name:<28} {human(item['bytes'] / mb):>10}  {item['purpose']} "
              f"[{item['source']}]")
    print(f"  {'итого':<28} {human(data['deps_total'] / mb):>10}\n")

    print("Уже есть в live-среде ZenOS (в бюджет не входит)")
    if not data["shared"]:
        print("  (данные apk недоступны вне Alpine)")
    for name, item in data["shared"].items():
        print(f"  {name:<28} {human(item['bytes'] / mb):>10}  {item['purpose']}")
    print(f"  {'итого':<28} {human(data['shared_total'] / mb):>10}\n")

    total = data["own_total"] + data["deps_total"]
    print("-" * 68)
    print(f"LDE + новые зависимости: {human(total / mb)}")
    print(f"вместе с уже установленным (справочно): "
          f"{human((total + data['shared_total']) / mb)}")
    within = total <= data["budget_bytes"]
    print(f"бюджет {BUDGET_MB:.0f} MB: {'соблюдён' if within else 'ПРЕВЫШЕН'}")
    print("\nСпособ расчёта: реальные размеры файлов на диске.")
    print("  * Alpine: `apk info -s <пакет>` — установленный размер пакета;")
    print("  * Python-пакеты: сумма размеров из dist-info/RECORD;")
    print("  * собственный код: обход дерева `lde/`, `bin/`, `packaging/`, `docs/*.md`.")
    print("  * ОЗУ в рантайме меряется отдельно (см. docs/size-report.md).")
    return within


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Измерить размер LDE и зависимостей")
    parser.add_argument("--json", action="store_true", help="вывести JSON")
    args = parser.parse_args(argv)
    data = measure()
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    return 0 if report(data) else 1


if __name__ == "__main__":
    sys.exit(main())
