"""Localization defaults, persisted language selection, and shared strings."""

import ast
import json
import pathlib
import re
import tempfile
import unittest

from lde.config import DEFAULTS, Settings, jsonable_defaults
from lde.i18n import (
    DEFAULT_LANGUAGE,
    LANGUAGES,
    clear_language,
    country_name,
    current_language,
    format_session_duration,
    set_language,
    translate,
)


class LocalizationTests(unittest.TestCase):
    def tearDown(self):
        clear_language()

    def test_english_is_the_fresh_install_default(self):
        self.assertEqual(DEFAULT_LANGUAGE, "en")
        self.assertEqual(DEFAULTS["behavior"]["language"], "en")
        self.assertEqual(jsonable_defaults()["behavior"]["language"], "en")
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(pathlib.Path(directory) / "settings.json")
            self.assertEqual(settings.get("behavior", "language"), "en")
            self.assertEqual(current_language(), "en")

    def test_language_setting_is_persisted_and_normalized(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "settings.json"
            settings = Settings(path)
            settings.set("behavior", "language", "es")
            self.assertEqual(current_language(), "es")
            self.assertEqual(json.loads(path.read_text())["behavior"]["language"], "es")
            self.assertEqual(Settings(path).get("behavior", "language"), "es")

    def test_unsupported_language_falls_back_to_english(self):
        self.assertEqual(set_language("fr_FR.UTF-8"), "en")
        self.assertEqual(set_language("ES-mx"), "es")
        self.assertEqual(LANGUAGES, ("en", "ru", "es"))

    def test_known_strings_translate_and_unknown_content_is_preserved(self):
        self.assertEqual(translate("Настройки", "en"), "Settings")
        self.assertEqual(translate("Настройки", "es"), "Ajustes")
        self.assertEqual(translate("Settings", "ru"), "Настройки")
        self.assertEqual(translate("application-specific release note", "es"),
                         "application-specific release note")

    def test_translation_catalogs_have_no_duplicate_source_keys(self):
        source_path = pathlib.Path(__file__).resolve().parents[1] / "lde" / "i18n.py"
        tree = ast.parse(source_path.read_text(encoding="utf-8"))
        catalogs = {}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Dict):
                continue
            names = {target.id for target in node.targets if isinstance(target, ast.Name)}
            for name in names & {"_EN", "_ES"}:
                keys = [ast.literal_eval(key) for key in node.value.keys]
                duplicates = sorted({key for key in keys if keys.count(key) > 1})
                self.assertFalse(duplicates, f"Duplicate {name} keys: {duplicates}")
                catalogs[name] = True
        self.assertEqual(set(catalogs), {"_EN", "_ES"})

    def test_ambiguous_keyboard_labels_have_context_specific_translations(self):
        cases = {
            "Выбор в меню": ("Menu selection", "Selección en el menú"),
            "Выход": ("Exit", "Salir"),
            "Переключение окон": ("Window switching", "Cambiar de ventana"),
            "Переключатель окон": ("Window switcher", "Selector de ventanas"),
        }
        for source, (english, spanish) in cases.items():
            with self.subTest(source=source):
                self.assertEqual(translate(source, "en"), english)
                self.assertEqual(translate(source, "es"), spanish)

    def test_dynamic_status_strings_translate_without_losing_values(self):
        self.assertEqual(translate("Новая версия: v2.1", "en"), "New version: v2.1")
        self.assertEqual(translate("Часовой пояс Europe/Moscow: UTC+03", "es"),
                         "Zona horaria Europe/Moscow: UTC+03")
        self.assertEqual(translate("Март 2026", "en"), "March 2026")
        self.assertEqual(translate("Неделя 12 · Esc — закрыть", "es"),
                         "Semana 12 · Esc para cerrar")

    def test_alpine_frontend_catalogs_cover_app_center_and_launcher(self):
        cases = {
            "ZenOS App Center": ("Центр приложений ZenOS", "Centro de aplicaciones de ZenOS"),
            "Choose a category. Packages are downloaded and installed with Alpine apk.": (
                "Выберите категорию. Пакеты будут загружены и установлены через Alpine apk.",
                "Elige una categoría. Los paquetes se descargan e instalan con Alpine apk.",
            ),
            "Vulkan tools (vulkaninfo, vkcube)": (
                "Утилиты Vulkan (vulkaninfo, vkcube)",
                "Herramientas Vulkan (vulkaninfo, vkcube)",
            ),
            "Open the graphical ZenOS disk installer": (
                "Открыть графический установщик ZenOS",
                "Abrir el instalador gráfico de ZenOS",
            ),
            "NetworkManager's text interface is missing. Reboot from a current ZenOS ISO.": (
                "Не найден текстовый интерфейс NetworkManager. Перезагрузитесь с актуального ISO ZenOS.",
                "No se encontró la interfaz de texto de NetworkManager. Reinicia desde una ISO reciente de ZenOS.",
            ),
        }
        for source, (russian, spanish) in cases.items():
            with self.subTest(source=source):
                self.assertEqual(translate(source, "ru"), russian)
                self.assertEqual(translate(source, "es"), spanish)

    def test_alpine_installer_newline_and_dynamic_messages_translate(self):
        intro = "Установщик подготовит Alpine Linux"
        full_intro = next(
            key for key in __import__("lde.i18n", fromlist=["_INSTALLER_EN"])._INSTALLER_EN
            if key.startswith(intro)
        )
        self.assertIn("\n\n", full_intro)
        self.assertIn("The installer sets up Alpine Linux", translate(full_intro, "en"))
        self.assertIn("El instalador prepara Alpine Linux", translate(full_intro, "es"))
        message = "Installing Alpine Linux and LDE on /dev/vda. The selected disk will be erased."
        self.assertIn("/dev/vda", translate(message, "ru"))
        self.assertIn("/dev/vda", translate(message, "es"))
        self.assertIn("будет очищен", translate(message, "ru"))
        self.assertIn("Se borrará", translate(message, "es"))

    def test_dynamic_status_details_and_store_metadata_are_localized(self):
        self.assertEqual(
            translate("APK недоступен: для Alpine APK нужны права root (doas/sudo)", "en"),
            "Alpine APK unavailable: Alpine APK requires root privileges (doas/sudo)",
        )
        self.assertEqual(
            translate("Flathub недоступен: flatpak не найден — установите ZenOS на диск для Flathub", "es"),
            "Flathub no está disponible: no se encontró flatpak; instala ZenOS en el disco para usar Flathub",
        )
        self.assertEqual(
            translate("Часовой пояс Europe/Moscow: Пояс применён ко всей системе", "es"),
            "Zona horaria Europe/Moscow: Aplicada a todo el sistema",
        )
        self.assertEqual(translate("1 / 16 МБ (50%)", "en"), "1 / 16 MB (50%)")
        self.assertEqual(translate("3 д 4 ч", "en"), "3d 4h")
        self.assertEqual(translate("Загрузить и установить v2.4", "en"), "Download and install v2.4")
        self.assertEqual(translate("Загрузить и установить v2.4", "es"), "Descargar e instalar v2.4")
        self.assertEqual(translate("Запуск: Firefox", "es"), "Iniciando: Firefox")
        self.assertEqual(translate("Тёмное оформление", "es"), "Apariencia oscura")
        self.assertEqual(translate("Видео", "en"), "Video")
        self.assertEqual(
            translate("Нативный APK; размер без зависимостей", "es"),
            "APK nativo; sin dependencias",
        )
        self.assertEqual(
            translate("APK недоступен: unrecognized backend error", "es"),
            "Alpine APK no está disponible: unrecognized backend error",
        )
        self.assertEqual(translate("установка…", "en"), "Installing…")
        self.assertEqual(translate("удаление…", "es"), "Eliminando…")
        self.assertEqual(translate("выполняется", "en"), "In progress")
        self.assertEqual(translate("выполняется", "es"), "En curso")
        self.assertEqual(translate("в очереди", "en"), "Queued")
        self.assertEqual(translate("проверка Flathub…", "es"), "Comprobando Flathub…")
        self.assertEqual(translate("установка из Flathub…", "en"), "Installing from Flathub…")
        self.assertEqual(translate("удаление из профиля…", "es"), "Eliminando del perfil…")
        self.assertEqual(translate("размер зависит от runtime", "en"), "Size depends on the runtime")
        self.assertEqual(
            translate("Приложение org.example.App не найдено", "en"),
            "Application not found: org.example.App",
        )
        self.assertEqual(
            translate("Действие shutdown не поддерживается", "es"),
            "Acción no compatible: shutdown",
        )
        self.assertEqual(
            translate("не удалось запустить apk: permission denied", "es"),
            "No se pudo iniciar apk: permission denied",
        )
        self.assertEqual(translate("backend вернул 17", "en"), "Backend returned 17")
        self.assertEqual(
            translate("Sway не подключён — запустите оболочку внутри сеанса Sway", "es"),
            "Sway no está conectado: inicia la shell desde una sesión de Sway",
        )

    def test_alpine_root_diagnostics_are_translated_for_russian_and_spanish(self):
        root = pathlib.Path(__file__).resolve().parents[3]
        helper = (root / "tools" / "alpine" / "c-os-install-root").read_text(encoding="utf-8")
        diagnostics = sorted(set(re.findall(r'\bfail\s+"([^"]*)"', helper)))
        self.assertGreater(len(diagnostics), 100)
        for source in diagnostics:
            with self.subTest(source=source):
                # This shell variable is the setup-disk exit code at runtime.
                message = source.replace("$install_status", "1")
                self.assertEqual(translate(message, "en"), message)
                self.assertNotEqual(translate(message, "ru"), message)
                self.assertNotEqual(translate(message, "es"), message)

        self.assertEqual(
            translate("package manifest is missing: /usr/local/lib/c-os-packages.sh", "ru"),
            "Отсутствует манифест пакетов: /usr/local/lib/c-os-packages.sh",
        )
        self.assertEqual(
            translate("disk installation failed (setup-disk exit code 9)", "es"),
            "Falló la instalación en el disco (código de salida de setup-disk: 9)",
        )

    def test_country_names_and_duration_are_localized(self):
        self.assertEqual(country_name("RU", "en"), "Russia")
        self.assertEqual(country_name("RU", "es"), "Rusia")
        self.assertEqual(country_name("RU", "ru"), "Россия")
        self.assertEqual(format_session_duration(3661, "en"), "1 hour 1 minute")
        self.assertEqual(format_session_duration(3661, "es"), "1 hora 1 minuto")
        self.assertEqual(format_session_duration(3661, "ru"), "1 час 1 минута")


if __name__ == "__main__":
    unittest.main()
