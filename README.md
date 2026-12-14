# ZenOS Linux

ZenOS — экспериментальная desktop-система на **Alpine Linux 3.25 для x86_64**. В компактном live ISO уже находится существующая оболочка **LDE (Light Desktop Environment)** поверх Wayland/Sway: рабочий стол запускается без предварительной загрузки KDE или другого desktop-пакета. Та же LDE используется после установки на диск. В live-сеансе графический установщик открывается прямо из меню LDE; терминал для обычной установки не нужен.

LDE берётся из upstream-репозитория [ehekufa/LDE](https://github.com/ehekufa/LDE) и закреплена в `vendor/LDE` на commit `20703e64167c3aa3d40cf9aa08f9df207fa83e4e`; локальные адаптации ограничены ZenOS интеграцией. Sway остаётся Wayland-композитором, а панель и меню рабочего стола предоставляет LDE.

**Срок поддержки:** поддержка 32-разрядных выпусков ZenOS прекращается **9 марта 2027 года**; после этой даты для них не будут выходить обновления и исправления. Текущий Alpine Linux live ISO собирается только для x86_64.

Рабочий приоритет — поддержка обычного железа: ISO собирается с Linux LTS, полным набором Alpine firmware и NetworkManager для Ethernet/Wi-Fi. Предыдущая аппаратно-готовая сборка до добавления локального glibc APK-репозитория в GitHub Actions измерена в **595 591 168 байт**; образ с glibc ещё должен пройти новую сборку и измерение. Лимит ISO — **750 000 000 байт**. Предел оценки базовой ОС **2 ГБ** пока предварительный. Сборка считает распакованное APK-дерево и добавляет 64-МБ запас, но это не замер установленного root-раздела в VM. Система остаётся экспериментальной; QEMU и CI не заменяют проверку реального оборудования.

## Что входит в образ и устанавливается на диск

- Live ISO содержит Alpine Linux, готовое универсальное ядро `linux-lts`, полный набор firmware Alpine, драйверы Mesa, NetworkManager, Wi-Fi инструменты, Sway, LDE, PyWayland с wlroots layer-shell binding и установщик. Рабочий стол запускается без Интернета; Ethernet и Wi-Fi настраиваются через сетевую кнопку LDE или `nmtui`.
- Из меню приложений LDE доступен **Install ZenOS to disk**. Установщик проверяет сеть и доступность APK-пакетов до записи. Можно выбрать прежний full-disk режим (стирает целиком выбранный диск) или отдельный UEFI dual-boot режим для заранее выделенного Linux-раздела; режимы используют разные root-helper пути.
- Установленная система включает Linux LTS, полный набор Alpine firmware, основные Mesa Vulkan-драйверы, NetworkManager/Wi-Fi, LDE, Sway, greetd с экраном входа `agreety`, Thunar, Mousepad, Xarchiver, Flatpak CLI, PipeWire/WirePlumber, Sway portals и host glibc 2.44 вместе с `glibc-dev` и его заголовками. Alpine musl остаётся основной libc; live-сеанс glibc не загружает. После входа greetd запускает пользовательский Wayland-сеанс Sway с LDE. Браузеры, Steam/OBS, Flatpak runtimes и игры не предустанавливаются.
- Для установки на диск и загрузки дополнительных программ нужен Интернет. NetworkManager управляет Ethernet и Wi-Fi как в live-системе, так и после установки; сетевую конфигурацию открывает кнопка сети на панели LDE. Для установки рекомендуется диск от **12 ГБ**.
- Ядро `linux-lts` и полный набор Alpine firmware покрывают существенно больше типичных Wi-Fi-адаптеров, накопителей и GPU. Доступность аппаратного ускорения всё равно зависит от конкретного устройства; proprietary NVIDIA-драйвер не входит в базовый образ.

### Установка рядом с Windows

Dual boot доступен, если live ISO загружено в режиме UEFI. До запуска установщика подготовьте на том же GPT-диске отдельный Linux-раздел не менее 12 GiB и сохраните существующий EFI System Partition (ESP) с файлом `EFI/Microsoft/Boot/bootmgfw.efi`. ESP должна быть FAT и не смонтирована. Установщик не создаёт и не меняет разделы: он форматирует **только явно выбранный Linux-раздел** в ext4 после отдельного подтверждения. Перед записью GUI показывает точные устройства.

В dual-boot режиме ESP не форматируется, Windows-файлы проверяются до и после установки, а загрузчик ZenOS записывается только в `EFI/ZenOS`. Установщик не копирует GRUB в общий `EFI/BOOT/BOOTX64.EFI`; существующий fallback-файл контролируется на неизменность. В UEFI добавляется отдельная запись ZenOS, а меню GRUB содержит Windows Boot Manager. Secure Boot для загрузки неподписанного ZenOS нужно отключить. Рекомендуется заранее сделать резервную копию важных данных. На системах, загруженных в BIOS/Legacy режиме, по-прежнему доступен только full-disk сценарий.

Полная очистка диска остаётся отдельным режимом и не используется при выборе dual boot. Нынешняя dual-boot реализация предназначена для стандартной x86_64 UEFI/GPT установки с Windows Boot Manager на ESP того же диска; frugal/NTFS-установка не входит в этот этап.

Подробности: [сборка и проверка Alpine-образа](docs/alpine-linux.md), [LDE, App Center и runtime пакетов](docs/linux-app-runtime.md).

## Статус и проверки

GitHub Actions в `.github/workflows/build-iso.yml` выполняет Linux-сборку:

1. запускает helper-тесты и проверяет синтаксис shell/Python;
2. проверяет разрешение общих package sets и установку подписанных glibc APK из локального `file://`-репозитория средствами apk-tools в изолированном root;
3. генерирует wlroots layer-shell и stable xdg-shell bindings для PyWayland из core Wayland XML и закреплённых protocol inputs;
4. собирает Alpine ISO с готовым ядром `linux-lts` и полным набором firmware, проверяя предел **750 000 000 байт**;
5. загружает live ISO в QEMU, проверяет Linux init, DHCP IPv4 и маркер готовности LDE, сохраняет скриншот и serial log;
6. запускает отдельную UEFI QEMU-установку на disposable GPT-диске: проверяет неизменность таблицы разделов, sentinel-файла Windows на ESP, существующего fallback-файла, GRUB-меню и отдельной UEFI-записи ZenOS;
7. публикует ISO как Actions artifact только после успешных проверок.

Live QEMU smoke подтверждает раннюю загрузку, DHCP и запуск LDE до её control-сокета, но не внешний Интернет или работу реальной видеокарты. Dual-boot QEMU smoke проверяет безопасный install flow на временном диске и тестовых EFI-файлах, включая запуск glibc loader версии 2.44 и локальный APK source; он не запускает настоящую Windows. Оба smoke-теста не заменяют ручную проверку Windows/BitLocker, Secure Boot и реального оборудования перед использованием на личном диске.

Сборки и артефакты: [GitHub Actions](https://github.com/ehekufa/ZenOS/actions/workflows/build-iso.yml). Выбирайте ISO только из запуска, где все шаги Linux job завершились успешно.

## Сборка локально

Нужны `python3`, Git и либо Alpine Linux с root-доступом, либо Docker. Скрипт скачивает Alpine `aports` и использует репозитории Alpine для выбранной версии.

```sh
make alpine-test
make lde-test PYTHON=/path/to/python-with-pillow
make alpine-iso
```

`make lde-test` запускает регрессионные тесты vendored LDE и проверки её целостности; Python должен иметь установленный Pillow. Этот дополнительный пакет нужен только для тестов — сборка ISO устанавливает Alpine `py3-pillow` отдельно. Параметры по умолчанию: `ALPINE_VERSION=3.25`, `ALPINE_BRANCH=3.25-stable`, `ISO_MAX_BYTES=750000000`, `C_OS_BASE_MAX_BYTES=2000000000`. GitHub Actions кэширует APK-пакеты и промежуточные секции Alpine `mkimage`.

```sh
make alpine-iso ALPINE_VERSION=3.25 ALPINE_BRANCH=3.25-stable ISO_MAX_BYTES=750000000 C_OS_BASE_MAX_BYTES=2000000000
```

При сборке через Docker ISO появляется в `build/alpine-zenos-3.25/out/zenos-alpine.iso`. Для локального QEMU smoke-теста нужны `qemu-system-x86_64` и доступный VNC display:

```sh
python3 tools/alpine/qemu_smoke.py \
  --iso build/alpine-zenos-3.25/out/zenos-alpine.iso \
  --output-dir build/alpine-zenos-3.25/qemu-smoke \
  --seconds 90
```

Для локального dual-boot install smoke запустите `python3 tools/alpine/qemu_dualboot_smoke.py --iso build/alpine-zenos-3.25/out/zenos-alpine.iso --output-dir build/alpine-zenos-3.25/qemu-dualboot-smoke --timeout 1800`. Нужны QEMU UEFI/OVMF, `xorriso`, `dosfstools`, `sfdisk`, loop devices и `sudo` для подготовки временного диска; физические диски не меняются.

Сначала попробуйте ISO в виртуальной машине. При старте появляется рабочий стол LDE; откройте **Install ZenOS to disk** в меню приложений, если хотите установить систему. После подтверждения диска мастер создаст аккаунт и установит Alpine с LDE. По завершении извлеките ISO из виртуального привода и перезагрузитесь.

## Приложения

В LDE есть собственный магазин приложений, который устанавливает APK через `apk` и `doas`. В live-сеансе также доступен ZenOS App Center с дополнительными приложениями и инструментами диагностики; базовые Wi-Fi firmware и основные Mesa Vulkan-драйверы уже включены. Основные приложения на диск устанавливаются вместе с системой, дополнительные — только по запросу из Alpine repositories.

| Назначение | Базовый набор установленной системы | Дополнительные варианты |
|---|---|---|
| Веб | Firefox | NetSurf, Falkon, Thunderbird |
| Файлы и текст | Thunar, Mousepad, Xarchiver | Другие пакеты Alpine через LDE Store |
| Чаты | — | Profanity, Irssi, Dino, Nheko, Mumble, WeeChat |
| Видео | — | mpv, wf-recorder, OBS Studio |
| Графика | Mesa Gallium, Vulkan и llvmpipe | Vulkan diagnostic tools |

Доступность и размер зависят от Alpine repositories и оборудования. Дополнительные пакеты не включаются в ISO до проверки размера.

## Структура репозитория

- `tools/alpine/` — профиль `mkimage`, общий список APK-пакетов, генератор layer-shell binding, сборка, установщик, Launcher и QEMU smoke.
- `vendor/LDE/` — закреплённая upstream-копия Light Desktop Environment с небольшими ZenOS адаптациями.
- `tests/test_alpine_*.py` — проверки пакетов, сетевого пути, установщика, App Center, kernel profile и build helpers.
- `docs/` — инструкции по Alpine-сборке и runtime приложений.
- `website/` — статическая страница проекта, проверяемая отдельным GitHub Actions workflow.
