# Пакет LDE для Alpine / ZenOS

Этот каталог содержит **необязательные** файлы интеграции LDE с ZenOS.
Они не меняются автоматически и не входят в сборку ISO: `tools/alpine/*`,
CI и лимит размера образа остаются как есть. Пакет ставит только саму
оболочку.

## Что внутри

| Файл | Назначение |
|---|---|
| `APKBUILD` | сборка пакета `lde` (noarch, чистый Python) |
| `lde.post-install` | подсказка, как включить оболочку в Sway |
| `lde-session.desktop` | запуск `lde-shell` как приложения |
| `lde-settings.desktop` | ярлык «LDE Настройки» в меню |
| `lde-shell.desktop` | ярлык превью в браузере |

## Зависимости пакета

`python3`, `py3-pillow`, `ttf-dejavu`, `sway` — всё это уже есть в live-среде
ZenOS как часть Sway-сеанса, кроме Pillow, который добавляется пакетом.

## Установка вручную (без abuild)

```sh
make dist                      # dist/lde-1.0.0.tar.gz
tar xf dist/lde-1.0.0.tar.gz
cd lde-1.0.0
sudo apk add python3 py3-pillow ttf-dejavu
sudo PREFIX=/usr ./install.sh --with-desktop-entry
```

## Подключение к Sway

```sh
mkdir -p ~/.config/sway
lde-shell --shortcuts > ~/.config/sway/lde-shortcuts.conf
printf '\nexec lde-shell\ninclude ~/.config/sway/lde-shortcuts.conf\n' \
  >> ~/.config/sway/config
swaymsg reload
```

Переменная `WAYBAR_DISABLE=1` не нужна: панель LDE — отдельный слой, но
одновременно с `waybar` её лучше не запускать (две панели занимают место).
