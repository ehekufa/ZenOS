# C_OS Linux: LDE, App Center и runtime пакетов

C_OS использует Alpine Linux 3.25 x86_64 и существующую оболочку **LDE (Light Desktop Environment)** из vendored upstream-копии `vendor/LDE` (commit `20703e64167c3aa3d40cf9aa08f9df207fa83e4e`). LDE работает как Wayland layer-shell клиент под Sway/wlroots: сама оболочка предоставляет панель, меню приложений, оконный switcher, быстрые настройки, настройки темы и встроенный магазин APK. Она присутствует и в live ISO, и в установленной системе; сетевое подключение для запуска desktop не нужно.

Alpine `py3-wayland` предоставляет core Wayland binding. Во время сборки C_OS PyWayland scanner получает core `wayland.xml`, stable `xdg-shell.xml` и закреплённый wlroots layer-shell XML из `tools/alpine/vendor/`, создаёт недостающие protocol packages и проверяет их импорт с core-модулями из `py3-wayland`. C_OS ставит их в live image; установщик явно сохраняет исходники LDE, исполняемые wrappers, Sway-конфигурацию и оба сгенерированных protocol packages в Alpine local backup, чтобы после `setup-disk` в установленной системе запускалась та же оболочка.

## LDE, запуск и установка приложений

C_OS не скачивает desktop при загрузке. Live overlay содержит Python 3, Pillow, PyWayland, DejaVu, Sway, `foot`, Mesa и нужные библиотеки. При первом старте LDE работает офлайн. Внутри оболочки можно искать приложения в меню, просматривать список программ и устанавливать APK из Alpine repositories через `apk` и `doas`.

На диск ставится та же LDE-среда, greetd/agreety для текстового экрана входа, NetworkManager и базовый набор Firefox, Thunar, Mousepad и Xarchiver. После успешной аутентификации greetd запускает Sway и LDE в пользовательском сеансе. В live-сеансе дополнительно установлен текстовый C_OS App Center с выбором пакетов, сетевыми утилитами и GPU firmware; его служебные файлы удаляются из целевой системы после подготовки инсталляции.

Графический установщик Zenity вызывается из builtin пункта **Установить C_OS на диск** в меню LDE. Он проверяет DHCP и разрешение полного package set перед форматированием, отдельно подтверждает стирание выбранного диска и затем использует Alpine `setup-disk`. Установщик ориентирован на стандартную установку одного диска; для RAID, шифрования или нестандартной разметки используется `setup-alpine`.

## Веб, файлы и почта

- **Firefox**, **Thunar**, **Mousepad** и **Xarchiver** входят в базовый набор установленной системы.
- **NetSurf** — лёгкий дополнительный браузер для базового веба; современные сайты могут работать ограниченно.
- **Falkon** — отдельный браузер; QtWebEngine заметно увеличивает установку.
- **aerc** — терминальный почтовый клиент; **Thunderbird** устанавливается отдельно.

## Чаты и видео

- **Profanity** — терминальный XMPP-клиент; **Irssi** — терминальный IRC-клиент.
- **Dino**, **Nheko** и **Mumble** — графические/голосовые варианты.
- **WeeChat** — дополнительный терминальный IRC-клиент.
- **mpv** — компактный видеоплеер; **wf-recorder** — запись экрана Wayland.
- **OBS Studio** — опциональный комплект для записи и трансляций.

Дополнительные приложения устанавливаются по запросу. Встроенный LDE Store и live-only C_OS App Center обращаются к Alpine APK; доступность зависит от текущих репозиториев и архитектуры.

## Графика и сеть

Live ISO включает Mesa Gallium и llvmpipe. Если авто-рендерер Sway завершается с ошибкой, Launcher повторяет запуск с Pixman software renderer. Vulkan ICD, `vulkan-tools` и дополнительная firmware не выбираются автоматически: App Center предлагает AMD/RADV, Intel, Nouveau, Virtio и отдельные firmware пакеты. Поддержка зависит от GPU, kernel flavor, драйвера и firmware; proprietary NVIDIA stack не обещается.

В live ISO проводной DHCP для `eth0` настраивают `ifupdown-ng` и `dhcpcd`. Установленная система использует NetworkManager. Для Wi-Fi могут понадобиться `iw`, `wpa_supplicant`, подходящий kernel module и firmware для конкретного устройства. Успешный `apk --simulate` проверяет только репозитории и зависимости, а не работоспособность сети или GPU на целевой машине.

## Проверки и границы достоверности

Alpine helper-тесты подменяют `apk` и проверяют package IDs, сценарии App Center, установщик и сетевые маркеры (`make alpine-test`). Отдельная команда `make lde-test` запускает регрессионные тесты UI и backend upstream-оболочки и требует Pillow в выбранном Python (`PYTHON=...`). Они не форматируют диск и не выполняют полный `setup-disk` в VM. QEMU CI smoke проверяет загрузку Linux, DHCP через виртуальный NAT и появление маркера `C_OS_LDE_SESSION_READY` после старта Wayland control-сокета. Он не подтверждает внешний DNS/Интернет, завершение установки, ручную видимость каждого элемента UI или аппаратный рендеринг. Полная проверка установленной системы остаётся отдельным шагом.
