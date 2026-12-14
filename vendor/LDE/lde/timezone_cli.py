"""Первая настройка LDE после запуска: часовой пояс.

Команда открывает экран выбора пояса — с картой мира и полным списком зон
tzdata. Выбор сохраняется в настройках LDE; кнопка «Для системы» меняет пояс
всей ОС (нужен root или doas/sudo).

    lde-timezone                 открыть выбор в запущенной оболочке
    lde-timezone --list Москва   найти зоны по городу/стране/имени
    lde-timezone --set Europe/Moscow
    lde-timezone --show          что выбрано сейчас и что в системе

Ничего в установщике, ISO и Sway не меняется: это часть оболочки LDE.
"""

from __future__ import annotations

import argparse
import sys


def _list(query: str) -> int:
    from lde.system import timezones as tz

    index = tz.ZoneIndex()
    zones = index.search(query, limit=40) if query else index.zones
    for zone in zones[:40]:
        print(f"{zone.zone:<32} {zone.label():<36} "
              f"{tz.utc_offset_text(zone.zone)} {tz.abbreviation(zone.zone)}")
    print(f"всего {len(index.zones)} зон tzdata")
    return 0


def _show() -> int:
    from lde.config import Settings
    from lde.system import timezones as tz

    settings = Settings()
    zone = settings.get("behavior", "timezone")
    applied = settings.get("behavior", "timezone_applied")
    local = tz.zone_time(zone)
    print(f"LDE      : {zone}")
    if local is not None:
        print(f"местное  : {local.strftime('%Y-%m-%d %H:%M:%S')} "
              f"({tz.utc_offset_text(zone)}, {tz.abbreviation(zone)})")
    system, source = tz.system_timezone()
    print(f"система  : {system or 'не определён'} ({source})")
    print(f"применён : {'да' if applied else 'нет — только для LDE'}")
    return 0


def _set(zone: str) -> int:
    from lde.cli import build_components
    from lde.config import Settings
    from lde.system import timezones as tz

    if not tz.validate_zone(zone):
        print(f"lde-timezone: неизвестный пояс {zone!r}", file=sys.stderr)
        return 2
    settings = Settings()
    actions, _apps, _sway = build_components(settings)
    result = actions.apply_timezone(zone)
    print(result.message)
    return 0 if result.ok else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="lde-timezone", description="Часовой пояс LDE и системы")
    parser.add_argument("--list", nargs="?", const="", metavar="ЗАПРОС",
                        help="показать зоны (можно с поиском)")
    parser.add_argument("--set", metavar="ЗОНА", help="выбрать пояс, напр. Europe/Moscow")
    parser.add_argument("--show", action="store_true", help="текущий пояс и системы")
    parser.add_argument("--gui", action="store_true",
                        help="открыть выбор пояса в запущенной оболочке")
    args = parser.parse_args(argv)
    if args.list is not None:
        return _list(args.list)
    if args.set:
        return _set(args.set)
    if args.show:
        return _show()
    # По умолчанию — открыть экран выбора в оболочке.
    from lde.control import send

    reply = send({"kind": "action", "value": "timezone.open"})
    if not reply.get("ok"):
        print(f"lde-timezone: {reply.get('error', 'оболочка не запущена')}",
              file=sys.stderr)
        print("Полный список зон: lde-timezone --list",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
