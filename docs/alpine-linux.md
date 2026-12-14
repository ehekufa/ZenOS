# ZenOS Linux: сборка, загрузка и ограничения

## Целевой образ

ZenOS собирается как Alpine Linux **3.25 x86_64** live ISO. Профиль `c_os` использует Alpine `mkimage.sh`, штатный Linux init и предварительно собранный `linux-lts` kernel flavor. В отличие от `linux-virt`, LTS-конфигурация предназначена для широкого набора устройств обычных ПК; полный набор Alpine firmware включается в kernel modloop.

Live ISO включает существующую оболочку **LDE (Light Desktop Environment)** поверх Sway/wlroots. Источником служит vendored upstream-копия `vendor/LDE` на commit `20703e64167c3aa3d40cf9aa08f9df207fa83e4e`; в ZenOS добавлены только интеграция запуска и live-only установщик. Панель и меню приложений рисует LDE, а не Waybar/Wofi.

PyWayland поставляется Alpine-пакетом `py3-wayland`. Во время генерации overlay scanner обрабатывает core `wayland.xml`, stable `xdg-shell.xml` и закреплённый `tools/alpine/vendor/wlr-layer-shell-unstable-v1.xml`, чтобы собрать недостающие wlroots layer-shell и xdg-shell bindings. Импорт проверяется против core-модулей из самого `py3-wayland`, а обе добавленные protocol-группы сохраняются и для установленной системы. Общие live/installed package IDs хранятся в `tools/alpine/c-os-packages.sh`.

Поддержка 32-разрядных выпусков ZenOS прекращается **9 марта 2027 года**; текущий Alpine Linux live ISO собирается только для x86_64.

Live LDE запускается без Интернета. Для установки на диск и установки дополнительных приложений нужен Интернет. NetworkManager управляет Ethernet и Wi-Fi в live-сеансе и установленной системе; проводной Ethernet автоматически подключается по DHCP, а Wi-Fi можно выбрать через сетевую кнопку LDE, которая открывает `nmtui`. Установленная система включает Linux LTS, полный firmware Alpine, основные Mesa Vulkan-драйверы, greetd, Sway, LDE, NetworkManager, Thunar, Mousepad, Xarchiver, Flatpak CLI, PipeWire/WirePlumber, Sway portals и host glibc 2.44 с пакетом разработки `glibc-dev` рядом с основной musl libc; live-сеанс остаётся на musl. Браузер и пользовательские Flatpak-приложения не предустанавливаются. Рекомендуется диск от **12 ГБ**. Предыдущая аппаратно-готовая ISO-сборка до добавления локального glibc APK-репозитория в GitHub Actions измерена в **595 591 168 байт**; обновлённый образ должен пройти новую сборку и замер. CI-предел ISO установлен на **750 000 000 байт**. Предел оценки базовой ОС **2 000 000 000 байт** пока предварительный. Сборщик считает распакованное APK-дерево и добавляет 64-МБ запас; это не измерение полностью установленного root-раздела в VM.

## Сборка

```sh
make alpine-test
make alpine-iso
```

Сборку можно выполнять на Alpine Linux с root-доступом или через Docker. Параметры задаются через make:

```sh
make alpine-iso ALPINE_VERSION=3.25 ALPINE_BRANCH=3.25-stable ISO_MAX_BYTES=750000000 C_OS_BASE_MAX_BYTES=2000000000
```

Скрипт `tools/alpine/build-image.sh` загружает общий manifest и разрешает через `apk --simulate` пакеты live ISO, установленной LDE-системы, дисковых инструментов и optional App Center. Отдельный helper получает glibc 2.44 APK из закреплённого amd64-релиза, проверяет размеры и SHA-256, а apk-tools проверяет upstream-подписи. Сборка формирует подписанный локальный repo с четырьмя APK glibc и сохраняет его в installed root для повторной установки; glibc runtime, `glibc-dev` и сами архивы входят в оценку размера установленной системы. Для сборки overlay на build-хост дополнительно ставятся PyWayland, Pillow, DejaVu, `wayland-dev` и `wayland-protocols`. Затем обновляется shallow checkout `aports`, и ISO собирается с готовым `linux-lts` APK и полным набором Alpine firmware — ядро из исходников не компилируется. GitHub Actions сохраняет `aports`, APK cache и промежуточные секции `mkimage`.

ISO по умолчанию: `build/alpine-zenos-3.25/out/zenos-alpine.iso`.

## Загрузка и CI

`.github/workflows/build-iso.yml` запускает helper tests, сборку, контроль размера и QEMU smoke с user-mode NAT. Smoke проверяет Linux kernel banner, запуск `/init` или `/sbin/init`, отсутствие kernel panic, DHCP IPv4, загрузку Sway и маркер `C_OS_LDE_SESSION_READY`, который отправляется после создания control-сокета LDE. При ошибках Actions прикладывает serial log и снимок экрана. ISO публикуется как artifact только после успешной сборки и проверки размера.

Smoke подтверждает, что LDE запустилась внутри Wayland-сеанса, но **не** доказывает доступ к внешнему DNS/Интернету, окончание установки или работу конкретной видеокарты. Для этого нужны отдельная VM-проверка и тесты на физическом оборудовании. Локальный QEMU smoke:

```sh
python3 tools/alpine/qemu_smoke.py \
  --iso build/alpine-zenos-3.25/out/zenos-alpine.iso \
  --output-dir build/alpine-zenos-3.25/qemu-smoke \
  --seconds 90
```

## Первый запуск и установка

При загрузке ISO LDE запускается сразу; скачивание Plasma или другого desktop-комплекта не требуется. Рабочий стол содержит приложения и настройки LDE, а меню приложений доступно с панели. Для установки откройте **Установить ZenOS на диск** в меню LDE. Если установщик не виден, клавиши LDE сгенерированы в `/etc/sway/lde-shortcuts.conf`; `Super+Space` открывает меню.

Графический мастер Zenity показывает доступные диски, просит имя пользователя, имя компьютера и пароль, проверяет DHCP, Alpine repositories и разрешение списка пакетов **до** начала записи на диск. Перед форматированием требуется отдельное подтверждение выбранного диска. `setup-disk` создаёт Alpine-систему с Sway, LDE, greetd/agreety, NetworkManager и базовыми программами; live overlay переносит в установленную систему ZenOS OS-release. При full-disk установке ZenOS запускает временно адаптированную копию `setup-disk`: GRUB получает `GRUB_DISTRIBUTOR=ZenOS`, а EFI-файлы размещаются в `EFI/ZenOS`. Для сохранения LDE вместе с APK-зависимостями installer включает vendored runtime, wrappers, sway config и сгенерированный layer-shell binding в Alpine local backup. После завершения извлеките ISO и перезагрузитесь; greetd покажет экран входа, затем запустит LDE в пользовательском сеансе.

Текстовый **ZenOS Launcher** и пункт `Advanced Alpine setup (text)` остаются в live-сеансе для настройки сети и recovery. NetworkManager управляет Ethernet и Wi-Fi; сетевой значок LDE открывает `nmtui`, а serial-only helper передаёт CI статус DHCP. В VirtualBox используйте NAT с подключённым виртуальным кабелем; проброс портов не нужен. В установленной системе проводной сетью и Wi-Fi управляет NetworkManager.

При запуске Sway сначала используется автоматический рендерер с `WLR_NO_HARDWARE_CURSORS=1`. Если он завершается с ошибкой, live Launcher повторяет запуск с `WLR_RENDERER=pixman`, `LIBGL_ALWAYS_SOFTWARE=1` и `MESA_GL_VERSION_OVERRIDE=3.3`. Для принудительной software-попытки задайте `C_OS_FORCE_SOFTWARE_RENDERER=1`. Linux LTS и firmware улучшают поддержку физических устройств; Mesa llvmpipe/Pixman остаются software fallback, но ускорение каждой GPU не обещается. Proprietary NVIDIA-драйвер в ISO не входит.

Установка полностью стирает выбранный диск. Сначала пробуйте образ в VM и не запускайте установку на носителе с нужными данными. Для RAID, шифрования или нестандартной разметки используйте расширенный `setup-alpine`.

## Приложения

В установленном LDE Store есть два источника: системные Alpine APK для небольших программ и пользовательский Flathub для крупных приложений, включая Steam и OBS. Flatpak CLI включён в установленный desktop, но не в live ISO; Steam, его runtimes и игры не предустанавливаются. Их размер учитывается отдельно от 2-ГБ целевого лимита базовой ОС. Сборщик оценивает разрешённое APK-дерево базы по распакованным файлам и 64-МБ запасу; CI не измеряет полный rootfs на установленной VM, поэтому это именно оценка.

Firefox, NetSurf/Falkon, почтовые и чат-клиенты, mpv и запись экрана остаются доступными по запросу; текстовый ZenOS App Center используется только в live-сеансе и предлагает дополнительные APK и Vulkan-диагностику; базовые firmware и Mesa Vulkan-драйверы уже входят в систему. См. [каталог Store и App Center](linux-app-runtime.md); полный ISO измеряется перед включением новых live-пакетов.
