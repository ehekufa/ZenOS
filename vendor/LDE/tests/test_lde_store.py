"""Тесты магазина приложений: каталог, apk-команды, очередь и UI.

Главное, что проверяется: кнопки не врут. Установка вызывает настоящий
``apk add`` с правами из doas/sudo, удаление — ``apk del``, а при отсутствии
apk/root интерфейс честно сообщает причину вместо «успешно установлено».
"""

from __future__ import annotations

import pathlib
import tempfile
import unittest

from lde.system import store as store_mod

from lde_support import LdeTestCase


class FakeRunner:
    """Подмена proc.run: записывает argv и отдаёт заранее заданный ответ."""

    def __init__(self, installed=(), rc=0, err=""):
        self.calls: list[list[str]] = []
        self.installed = set(installed)
        self.rc = rc
        self.err = err

    def __call__(self, argv, timeout=5.0):
        argv = [str(part) for part in argv]
        self.calls.append(argv)
        if "info" in argv:
            base = argv[argv.index("info") + 1:]
            packages = [part for part in base if part != "-e"]
            found = "\n".join(p for p in packages if p in self.installed)
            return 0, found, ""
        if "add" in argv:
            package = argv[-1]
            if self.rc == 0:
                self.installed.add(package)
            return self.rc, "", self.err
        if "del" in argv:
            self.installed.discard(argv[-1])
            return 0, "", ""
        return self.rc, "", self.err


def make_store(runner, apk="/sbin/apk", prefix=("doas",)) -> store_mod.PackageStore:
    store = store_mod.PackageStore(runner=runner, apk=apk, prefix=prefix)
    return store


class CatalogTests(unittest.TestCase):
    def test_catalog_is_real_alpine_packages(self):
        """В каталоге нет выдуманных пакетов: у всех есть имя, раздел и размер."""
        self.assertGreaterEqual(len(store_mod.CATALOG), 8)
        for item in store_mod.CATALOG:
            self.assertTrue(item.package)
            self.assertIn(item.category, store_mod.CATEGORIES)
            self.assertTrue(item.summary)
            # Размер снят с pkgs.alpinelinux.org; 0 разрешён только
            # мета-пакетам, где он не определён.
            self.assertGreaterEqual(item.installed_mb, 0.0)
            if item.package != "libreoffice":
                self.assertGreater(item.installed_mb, 0.5)

    def test_catalog_has_video_editors(self):
        """Пользовательский сценарий: «проги для монтажа» есть в каталоге."""
        editors = {item.package for item in store_mod.CATALOG
                   if item.category == "Видео"}
        self.assertIn("kdenlive", editors)
        self.assertIn("shotcut", editors)

    def test_snapshot_date_is_recorded(self):
        self.assertRegex(store_mod.CATALOG_SNAPSHOT, r"^\d{4}-\d{2}-\d{2}$")

    def test_search_and_category(self):
        store = make_store(FakeRunner(), apk=None)
        self.assertTrue(store.search("shot"))
        self.assertTrue(all(item.category == "Аудио"
                            for item in store.search("", "Аудио")))
        self.assertEqual(store.search("нет-такого-приложения"), [])


class AvailabilityTests(unittest.TestCase):
    def test_without_apk_install_is_refused_with_reason(self):
        store = make_store(FakeRunner(), apk=None)
        ok, reason = store.install("shotcut")
        self.assertFalse(ok)
        self.assertIn("apk", reason)
        # Никаких команд: apk нет, значит и пытаться нечего.
        self.assertEqual(store.entries["shotcut"].status, store_mod.IDLE)

    def test_without_root_install_is_refused(self):
        """Без doas/sudo и без root установка объясняет причину, а не врёт."""
        from unittest import mock

        with mock.patch("lde.system.store.os.geteuid", return_value=1000), \
                mock.patch("lde.system.store.shutil.which", return_value=None):
            store = make_store(FakeRunner(), prefix=None)
            ok, reason = store.install("shotcut")
        self.assertFalse(ok)
        self.assertIn("root", reason)

    def test_root_needs_no_prefix(self):
        from unittest import mock

        with mock.patch("lde.system.store.os.geteuid", return_value=0):
            store = make_store(FakeRunner(), prefix=None)
            ok, reason = store.can_install()
        self.assertTrue(ok, reason)
        # __init__ мог закешировать префикс до подмены — пересчитываем явно,
        # потому что geteuid подменён только внутри блока with.
        with mock.patch("lde.system.store.os.geteuid", return_value=0):
            self.assertEqual(store.privilege_prefix(), ())

    def test_doas_prefix_detected(self):
        from unittest import mock

        with mock.patch("lde.system.store.os.geteuid", return_value=1000), \
                mock.patch("lde.system.store.shutil.which",
                           side_effect=lambda name: "/usr/bin/doas" if name == "doas" else None):
            store = make_store(FakeRunner(), prefix=None)
            self.assertTrue(store.can_install()[0])
            self.assertEqual(store.privilege_prefix(), ("doas",))


class InstallCommandTests(unittest.TestCase):
    def test_install_runs_apk_add_with_privileges(self):
        runner = FakeRunner()
        store = make_store(runner)
        store.install("shotcut")
        self._wait(store)
        add = [call for call in runner.calls if "add" in call]
        self.assertEqual(len(add), 1)
        self.assertEqual(add[0][:4], ["doas", "/sbin/apk", "add", "--no-interactive"])
        self.assertEqual(add[0][-1], "shotcut")
        self.assertEqual(store.entries["shotcut"].status, store_mod.INSTALLED)
        self.assertTrue(store.is_installed("shotcut"))

    def test_failed_install_reports_apk_error(self):
        runner = FakeRunner(rc=1, err="ERROR: unable to select packages:\n  shotcut")
        store = make_store(runner)
        store.install("shotcut")
        self._wait(store)
        entry = store.entries["shotcut"]
        self.assertEqual(entry.status, store_mod.FAILED)
        self.assertIn("unable to select packages", entry.detail)
        self.assertFalse(store.is_installed("shotcut"))

    def test_installed_packages_are_detected_on_start(self):
        runner = FakeRunner(installed={"mpv"})
        store = make_store(runner)
        self.assertTrue(store.is_installed("mpv"))
        self.assertFalse(store.is_installed("gimp"))

    def test_remove_installed_package(self):
        runner = FakeRunner(installed={"vlc"})
        store = make_store(runner)
        ok, reason = store.remove("vlc")
        self.assertTrue(ok, reason)
        self._wait(store)
        self.assertIn("del", runner.calls[-1])
        self.assertFalse(store.is_installed("vlc"))

    def test_remove_unknown_package_is_refused(self):
        store = make_store(FakeRunner())
        ok, reason = store.remove("ob-studio")
        self.assertFalse(ok)
        self.assertIn("каталог", reason)

    def test_launch_requires_installed(self):
        store = make_store(FakeRunner())
        ok, reason = store.launch("shotcut")
        self.assertFalse(ok)
        self.assertIn("установите", reason)

    def test_queue_keeps_entries_ordered(self):
        runner = FakeRunner()
        store = make_store(runner)
        store.install("mpv")
        store.install("gimp")
        self._wait(store)
        packages = [call[-1] for call in runner.calls if "add" in call]
        self.assertEqual(packages, ["mpv", "gimp"])

    def _wait(self, store, timeout=5.0):
        """Ждёт завершения фоновой очереди (в тестах это мгновенно)."""
        import time

        deadline = time.time() + timeout
        while time.time() < deadline:
            if not store.busy():
                # Дать потоку отметить запись последним состоянием.
                time.sleep(0.02)
                if not store.busy():
                    return
            time.sleep(0.01)
        raise AssertionError("очередь установки не завершилась")


class StoreUiTests(LdeTestCase):
    def test_store_opens_from_control_and_panel(self):
        desktop = self.desktop()
        self.assertTrue(desktop.ctx.dispatch("store.toggle"))
        self.assertEqual(desktop.state.overlay, "store")
        # Кнопка в панели открывает ту же панель.
        desktop.state.close_overlay()
        self.click_hit(desktop, "store.toggle")
        self.assertEqual(desktop.state.overlay, "store")

    def test_store_renders_catalog_and_honest_button(self):
        from lde.system import store as sm

        desktop = self.desktop()
        desktop.state.overlay = "store"
        canvas = desktop.render_frame()
        self.assertEqual(canvas.size(), (1280, 720))
        hits = desktop._all_hits()
        installs = [hit for hit in hits if hit.action == "store.install"]
        cards = [hit for hit in hits if hit.action == "store.card"]
        # Видна только часть каталога (список прокручивается), но каждая
        # видимая карточка имеет свою кнопку установки.
        self.assertGreater(len(installs), 0)
        self.assertEqual(len(installs), len(cards))
        self.assertLess(len(installs), len(sm.CATALOG))
        # apk в тестовой системе нет: клик объясняет причину и ничего не ставит.
        self.click_hit(desktop, "store.install", "shotcut")
        self.assertIn("apk", desktop.state.toast_text)
        self.assertFalse(desktop.state.store.is_installed("shotcut"))

    def test_store_search_filters_and_scrolls(self):
        desktop = self.desktop()
        desktop.ctx.dispatch("store.open")
        desktop.key("TEXT", "audio")
        self.assertEqual(desktop.state.store_query, "audio")
        # «audio» есть в имени пакета audacity.
        desktop.state.store_query = "shot"
        desktop.state.overlay = "store"
        rows = [hit for hit in desktop._all_hits() if hit.action == "store.card"]
        self.assertEqual(len(rows), 1)
        desktop.state.store_query = ""
        self.assertTrue(desktop.ctx.dispatch("store.scroll", 1))
        self.assertEqual(desktop.state.store_scroll, 1)

    def test_store_category_filter(self):
        desktop = self.desktop()
        desktop.ctx.dispatch("store.open")
        self.click_hit(desktop, "store.category", "Аудио")
        self.assertEqual(desktop.state.store_category, "Аудио")
        cards = [hit for hit in desktop._all_hits() if hit.action == "store.card"]
        self.assertGreater(len(cards), 0)

    def test_app_menu_exposes_store_entry(self):
        desktop = self.desktop()
        desktop.key("SUPER")
        self.assertEqual(desktop.state.overlay, "appmenu")
        # Строка магазина рисуется первой: список заполняется при отрисовке.
        desktop.render_frame()
        rows = desktop.state.menu_rows
        self.assertEqual(rows[0]["action"], "store.open")
        # Enter на первой строке открывает магазин.
        desktop.key("DOWN")  # индекс 0 после открытия — проверим явно
        desktop.key("UP")
        desktop.key("ENTER")
        self.assertEqual(desktop.state.overlay, "store")

    def test_store_keyboard_typing_goes_to_search(self):
        desktop = self.desktop()
        desktop.ctx.dispatch("store.open")
        for char in "gimp":
            desktop.key("TEXT", char)
        self.assertEqual(desktop.state.store_query, "gimp")
        desktop.key("BACKSPACE")
        self.assertEqual(desktop.state.store_query, "gim")


class StoreSizingTests(unittest.TestCase):
    def test_size_text(self):
        self.assertEqual(store_mod.size_text(0), "размер не указан")
        self.assertEqual(store_mod.size_text(22.5), "22.5 МБ")
        self.assertEqual(store_mod.size_text(100.8), "101 МБ")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
