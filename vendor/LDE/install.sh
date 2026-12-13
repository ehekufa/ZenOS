#!/bin/sh
# Установка LDE в систему (Alpine / любая Linux).
#
#   ./install.sh                 → в /usr/local (нужен root или doas)
#   PREFIX=/usr ./install.sh     → в /usr
#   DESTDIR=/tmp/stage ./install.sh  → упаковка (make dist)
#
# Скрипт НЕ трогает загрузку, ISO и установщик ZenOS: он только копирует файлы
# оболочки и (по желанию) добавляет ярлык в меню приложений.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PREFIX=${PREFIX:-/usr/local}
DESTDIR=${DESTDIR:-}
LIBDIR=${LIBDIR:-$PREFIX/lib/lde}
BINDIR=$PREFIX/bin
APPDIR=$PREFIX/share/applications

say() { printf '%s\n' "$*"; }

need_write() {
    [ -w "$(dirname "$1")" ] 2>/dev/null || true
}

install -d "$DESTDIR$LIBDIR" "$DESTDIR$BINDIR" "$DESTDIR$APPDIR"

say "Устанавливаю пакет LDE в $DESTDIR$LIBDIR"
install -d "$DESTDIR$LIBDIR/lde"
for file in "$ROOT"/lde/*.py; do
    install -m 0644 "$file" "$DESTDIR$LIBDIR/lde/"
done
for sub in render shell system backends; do
    install -d "$DESTDIR$LIBDIR/lde/$sub"
    for file in "$ROOT"/lde/$sub/*.py; do
        install -m 0644 "$file" "$DESTDIR$LIBDIR/lde/$sub/"
    done
done
# Справочники данных: зоны tzdata и упрощённые границы стран для карты.
install -d "$DESTDIR$LIBDIR/lde/data"
for file in "$ROOT"/lde/data/*.json; do
    install -m 0644 "$file" "$DESTDIR$LIBDIR/lde/data/"
done

say "Устанавливаю команды в $DESTDIR$BINDIR"
for command in lde-shell lde-preview lde-settings lde-timezone; do
    install -m 0755 "$ROOT/bin/$command" "$DESTDIR$BINDIR/$command"
done

if [ -n "$DESTDIR" ]; then
    # Для упаковки: путь уже прописан в файлах пакета.
    :
else
    # В установленной системе launcher ищет /usr/lib/lde; при нестандартном
    # PREFIX пропишем фактический путь в переменную окружения обёртки.
    if [ "$LIBDIR" != "/usr/lib/lde" ]; then
        for command in lde-shell lde-preview lde-settings lde-timezone; do
            python3 - "$DESTDIR$BINDIR/$command" "$LIBDIR" <<'PY'
import pathlib, sys
path = pathlib.Path(sys.argv[1])
libdir = sys.argv[2]
text = path.read_text()
needle = 'for candidate in /usr/lib/lde "$(dirname "$0")/.."; do'
if needle in text:
    text = text.replace(needle, f'for candidate in {libdir} "$(dirname "$0")/.."; do')
    path.write_text(text)
PY
        done
    fi
fi

while [ "${1:-}" != "" ]; do
    case "$1" in
        --with-desktop-entry)
            say "Добавляю ярлык в меню приложений"
            install -m 0644 "$ROOT/packaging/alpine/lde-settings.desktop" \
                "$DESTDIR$APPDIR/lde-settings.desktop"
            ;;
    esac
    shift
done

say "Готово. Запуск: lde-shell (внутри сеанса Sway) или lde-preview (браузер)."
say "Проверка окружения: lde-shell --doctor"
