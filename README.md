# C_OS Linux

C_OS — экспериментальная desktop-система на **Alpine Linux 3.25 для x86_64**. В компактном live ISO уже находится существующая оболочка **LDE (Light Desktop Environment)** поверх Wayland/Sway: рабочий стол запускается без предварительной загрузки KDE или другого desktop-пакета. Та же LDE используется после установки на диск. В live-сеансе графический установщик открывается прямо из меню LDE; терминал для обычной установки не нужен.

LDE берётся из upstream-репозитория [ehekufa/LDE](https://github.com/ehekufa/LDE) и закреплена в `vendor/LDE` на commit `20703e64167c3aa3d40cf9aa08f9df207fa83e4e`; локальные адаптации ограничены C_OS интеграцией. Sway остаётся Wayland-композитором, а панель и меню рабочего стола предоставляет LDE.

**Срок поддержки:** поддержка 32-разрядных выпусков C_OS прекращается **9 марта 2027 года**; после этой даты для них не будут выходить обновления и исправления. Текущий Alpine Linux live ISO собирается только для x86_64.

Цель проекта — компактный загрузочный ISO размером не более **300 000 000 байт**. Система экспериментальная: CI-сборка и QEMU boot/DHCP smoke-test не заменяют ручную проверку графического установщика и установленного рабочего стола в виртуальной машине.

## Что входит в образ и устанавливается на диск

- Live ISO содержит Alpine Linux, готовое ядро `linux-virt`, Sway, LDE, PyWayland с wlroots layer-shell binding, Zenity и инструменты C_OS. Панель LDE запускается сразу; Интернет для старта рабочего стола не нужен.
- Из меню приложений LDE доступен **Install C_OS to disk**. Установщик показывает диски, спрашивает имя компьютера, пользователя и пароль, проверяет сеть и доступность APK-пакетов до форматирования и отдельно подтверждает стирание выбранного диска.
- Установленная система включает LDE, Sway, greetd с текстовым экраном входа `agreety`, NetworkManager и базовые приложения Firefox, Thunar, Mousepad и Xarchiver. После установки greetd запускает пользовательский Wayland-сеанс Sway с той же LDE.
- Для установки на диск и загрузки дополнительных программ нужен Интернет. Live-сеть использует DHCP для `eth0`; в установленной системе сетью управляет NetworkManager. Для установки рекомендуется диск от **12 ГБ**.
- Ядро `linux-virt` ориентировано на виртуальные машины и может не содержать драйверов для некоторых физических Wi-Fi-адаптеров и GPU. Mesa llvmpipe и Pixman обеспечивают программный fallback, но не обещают аппаратное ускорение.

Подробности: [сборка и проверка Alpine-образа](docs/alpine-linux.md), [LDE, App Center и runtime пакетов](docs/linux-app-runtime.md).

## Статус и проверки

GitHub Actions в `.github/workflows/build-iso.yml` выполняет Linux-сборку:

1. запускает helper-тесты и проверяет синтаксис shell/Python;
2. проверяет разрешение пакетов live- и установленной систем из общего `tools/alpine/c-os-packages.sh`;
3. генерирует wlroots layer-shell и stable xdg-shell bindings для PyWayland из core Wayland XML и закреплённых protocol inputs;
4. собирает Alpine ISO с готовым `linux-virt` APK и проверяет размер — не более **300 000 000 байт**;
5. загружает ISO в QEMU, проверяет Linux init, DHCP IPv4 и маркер готовности LDE, сохраняет скриншот и serial log;
6. публикует ISO как Actions artifact только после успешной сборки и проверки размера.

QEMU smoke подтверждает раннюю загрузку, DHCP и запуск LDE до её control-сокета. Он **не** подтверждает доступ к внешнему DNS/Интернету, завершение графической установки или работу реальной видеокарты. Для этого нужны отдельные VM и аппаратные проверки.

Сборки и артефакты: [GitHub Actions](https://github.com/ehekufa/C_OS/actions/workflows/build-iso.yml). Выбирайте ISO только из запуска, где все шаги Linux job завершились успешно.

## Сборка локально

Нужны `python3`, Git и либо Alpine Linux с root-доступом, либо Docker. Скрипт скачивает Alpine `aports` и использует репозитории Alpine для выбранной версии.

```sh
make alpine-test
make lde-test PYTHON=/path/to/python-with-pillow
make alpine-iso
```

`make lde-test` запускает регрессионные тесты vendored LDE и проверки её целостности; Python должен иметь установленный Pillow. Этот дополнительный пакет нужен только для тестов — сборка ISO устанавливает Alpine `py3-pillow` отдельно. Параметры по умолчанию: `ALPINE_VERSION=3.25`, `ALPINE_BRANCH=3.25-stable`, `ISO_MAX_BYTES=300000000`. GitHub Actions кэширует APK-пакеты и промежуточные секции Alpine `mkimage`.

```sh
make alpine-iso ALPINE_VERSION=3.25 ALPINE_BRANCH=3.25-stable ISO_MAX_BYTES=300000000
```

При сборке через Docker ISO появляется в `build/alpine-c-os-3.25/out/c_os-alpine.iso`. Для локального QEMU smoke-теста нужны `qemu-system-x86_64` и доступный VNC display:

```sh
python3 tools/alpine/qemu_smoke.py \
  --iso build/alpine-c-os-3.25/out/c_os-alpine.iso \
  --output-dir build/alpine-c-os-3.25/qemu-smoke \
  --seconds 90
```

Сначала попробуйте ISO в виртуальной машине. При старте появляется рабочий стол LDE; откройте **Install C_OS to disk** в меню приложений, если хотите установить систему. После подтверждения диска мастер создаст аккаунт и установит Alpine с LDE. По завершении извлеките ISO из виртуального привода и перезагрузитесь.

## Приложения

В LDE есть собственный магазин приложений, который устанавливает APK через `apk` и `doas`. В live-сеансе также доступен C_OS App Center с дополнительными пакетами и firmware; его выбрали в меню LDE. Основные приложения на диск устанавливаются вместе с системой, дополнительные — только по запросу из Alpine repositories.

| Назначение | Базовый набор установленной системы | Дополнительные варианты |
|---|---|---|
| Веб | Firefox | NetSurf, Falkon, Thunderbird |
| Файлы и текст | Thunar, Mousepad, Xarchiver | Другие пакеты Alpine через LDE Store |
| Чаты | — | Profanity, Irssi, Dino, Nheko, Mumble, WeeChat |
| Видео | — | mpv, wf-recorder, OBS Studio |
| Графика | Mesa Gallium и llvmpipe | Vulkan ICD и firmware по выбору |

Доступность и размер зависят от Alpine repositories и оборудования. Дополнительные пакеты не включаются в ISO до проверки размера.

## Структура репозитория

- `tools/alpine/` — профиль `mkimage`, общий список APK-пакетов, генератор layer-shell binding, сборка, установщик, Launcher и QEMU smoke.
- `vendor/LDE/` — закреплённая upstream-копия Light Desktop Environment с небольшими C_OS адаптациями.
- `tests/test_alpine_*.py` — проверки пакетов, сетевого пути, установщика, App Center, kernel profile и build helpers.
- `docs/` — инструкции по Alpine-сборке и runtime приложений.
- `website/` — статическая страница проекта, проверяемая отдельным GitHub Actions workflow.
