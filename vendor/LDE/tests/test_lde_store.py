"""Тесты магазина приложений: APK/Flatpak, очередь, каталог и UI."""

from __future__ import annotations

import time
import unittest
from unittest import mock

from lde.system import store as store_mod
from lde_support import LdeTestCase


class FakeRunner:
    """Подмена proc.run для системного apk и пользовательского Flatpak."""

    def __init__(self, installed=(), flatpak_installed=(), rc=0, err="",
                 flatpak_remote=None):
        self.calls: list[list[str]] = []
        self.installed = set(installed)
        self.flatpak_installed = set(flatpak_installed)
        self.flatpak_remote = flatpak_remote
        self.rc = rc
        self.err = err

    def __call__(self, argv, timeout=5.0):
        argv = [str(part) for part in argv]
        self.calls.append(argv)
        if argv and argv[0].endswith("flatpak"):
            if "remotes" in argv:
                if self.flatpak_remote is None:
                    return 0, "", ""
                return 0, f"flathub {self.flatpak_remote}\n", ""
            if "remote-add" in argv:
                self.flatpak_remote = "https://dl.flathub.org/repo/"
                return 0, "", ""
            if "list" in argv:
                return 0, "\n".join(sorted(self.flatpak_installed)), ""
            if "install" in argv:
                if self.rc == 0:
                    self.flatpak_installed.add(argv[-1])
                return self.rc, "", self.err
            if "uninstall" in argv:
                self.flatpak_installed.discard(argv[-1])
                return 0, "", ""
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


def make_store(runner, apk="/sbin/apk", prefix=("doas",), flatpak=""):
    return store_mod.PackageStore(
        runner=runner, apk=apk, prefix=prefix, flatpak=flatpak)


def wait_for_store(store, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not store.busy():
            time.sleep(0.02)
            if not store.busy():
                return
        time.sleep(0.01)
    raise AssertionError("очередь установки не завершилась")


class CatalogTests(unittest.TestCase):
    def test_catalog_separates_small_apk_from_flathub_apps(self):
        self.assertGreaterEqual(len(store_mod.CATALOG), 8)
        for item in store_mod.CATALOG:
            self.assertTrue(item.package)
            self.assertIn(item.category, store_mod.CATEGORIES)
            self.assertTrue(item.summary)
            if item.backend == store_mod.APK:
                self.assertGreater(item.installed_mb, 0.5)
            else:
                self.assertEqual(item.backend, store_mod.FLATPAK)
                self.assertEqual(item.remote, store_mod.FLATHUB_REMOTE)
                self.assertEqual(item.installed_mb, 0.0)

        refs = [item for item in store_mod.CATALOG
                if item.backend == store_mod.FLATPAK]
        refs_by_id = {item.package: item for item in refs}
        self.assertIn("com.valvesoftware.Steam", refs_by_id)
        self.assertIn("com.obsproject.Studio", refs_by_id)
        self.assertEqual(
            sum(item.package == "com.obsproject.Studio" for item in store_mod.CATALOG),
            1,
        )
        self.assertEqual(
            sum(item.package == "com.valvesoftware.Steam" for item in store_mod.CATALOG),
            1,
        )

    def test_large_video_editors_use_flathub(self):
        editors = {item.app_id: item.backend for item in store_mod.CATALOG
                   if item.category == "Видео"}
        self.assertEqual(editors["kdenlive"], store_mod.FLATPAK)
        self.assertEqual(editors["shotcut"], store_mod.FLATPAK)
        self.assertEqual(editors["obs-studio"], store_mod.FLATPAK)
        self.assertEqual(editors["mpv"], store_mod.APK)

    def test_catalog_does_not_claim_an_unverified_snapshot_date(self):
        self.assertEqual(store_mod.CATALOG_SNAPSHOT, "unverified")

    def test_search_and_category(self):
        store = make_store(FakeRunner(), apk="", flatpak="")
        self.assertTrue(store.search("shot"))
        self.assertTrue(all(item.category == "Аудио"
                            for item in store.search("", "Аудио")))
        self.assertEqual(store.search("нет-такого-приложения"), [])

    def test_source_filter_only_returns_the_selected_backend(self):
        store = make_store(FakeRunner(), apk="", flatpak="")
        apk_apps = store.search("", backend=store_mod.APK)
        flatpak_apps = store.search("", backend=store_mod.FLATPAK)
        self.assertTrue(apk_apps)
        self.assertTrue(flatpak_apps)
        self.assertTrue(all(item.backend == store_mod.APK for item in apk_apps))
        self.assertTrue(all(item.backend == store_mod.FLATPAK for item in flatpak_apps))


class AvailabilityTests(unittest.TestCase):
    def test_without_apk_install_is_refused_with_reason(self):
        store = make_store(FakeRunner(), apk="", flatpak="")
        ok, reason = store.install("mpv")
        self.assertFalse(ok)
        self.assertIn("apk", reason)
        self.assertEqual(store.entries["mpv"].status, store_mod.IDLE)

    def test_without_flatpak_install_is_refused_with_reason(self):
        store = make_store(FakeRunner(), apk="", flatpak="")
        ok, reason = store.install("steam")
        self.assertFalse(ok)
        self.assertIn("flatpak", reason)
        self.assertEqual(store.entries["steam"].status, store_mod.IDLE)

    def test_without_root_apk_install_is_refused(self):
        with mock.patch("lde.system.store.os.geteuid", return_value=1000), \
                mock.patch("lde.system.store.shutil.which", return_value=None):
            store = make_store(FakeRunner(), prefix=None, flatpak="")
            ok, reason = store.install("mpv")
        self.assertFalse(ok)
        self.assertIn("root", reason)

    def test_root_needs_no_prefix(self):
        with mock.patch("lde.system.store.os.geteuid", return_value=0):
            store = make_store(FakeRunner(), prefix=None, flatpak="")
            ok, reason = store.can_install("mpv")
        self.assertTrue(ok, reason)
        with mock.patch("lde.system.store.os.geteuid", return_value=0):
            self.assertEqual(store.privilege_prefix(), ())

    def test_doas_prefix_detected(self):
        with mock.patch("lde.system.store.os.geteuid", return_value=1000), \
                mock.patch("lde.system.store.shutil.which",
                           side_effect=lambda name: "/usr/bin/doas" if name == "doas" else None):
            store = make_store(FakeRunner(), prefix=None, flatpak="")
            self.assertTrue(store.can_install("mpv")[0])
            self.assertEqual(store.privilege_prefix(), ("doas",))

    def test_flatpak_does_not_require_root(self):
        store = make_store(FakeRunner(), apk="", prefix=None,
                           flatpak="/usr/bin/flatpak")
        self.assertEqual(store.can_install("steam"), (True, ""))


class ApkCommandTests(unittest.TestCase):
    def test_install_runs_apk_add_with_privileges(self):
        runner = FakeRunner()
        store = make_store(runner, flatpak="")
        ok, reason = store.install("mpv")
        self.assertTrue(ok, reason)
        wait_for_store(store)
        add = [call for call in runner.calls if "add" in call]
        self.assertEqual(len(add), 1)
        self.assertEqual(add[0][:4], ["doas", "/sbin/apk", "add", "--no-interactive"])
        self.assertEqual(add[0][-1], "mpv")
        self.assertEqual(store.entries["mpv"].status, store_mod.INSTALLED)
        self.assertTrue(store.is_installed("mpv"))

    def test_failed_install_reports_apk_error(self):
        runner = FakeRunner(rc=1, err="ERROR: unable to select packages:\n  mpv")
        store = make_store(runner, flatpak="")
        store.install("mpv")
        wait_for_store(store)
        entry = store.entries["mpv"]
        self.assertEqual(entry.status, store_mod.FAILED)
        self.assertIn("unable to select packages", entry.detail)
        self.assertFalse(store.is_installed("mpv"))

    def test_installed_packages_are_detected_on_start(self):
        runner = FakeRunner(installed={"mpv"})
        store = make_store(runner, flatpak="")
        self.assertTrue(store.is_installed("mpv"))
        self.assertFalse(store.is_installed("vlc"))

    def test_remove_installed_package(self):
        runner = FakeRunner(installed={"vlc"})
        store = make_store(runner, flatpak="")
        ok, reason = store.remove("vlc")
        self.assertTrue(ok, reason)
        wait_for_store(store)
        self.assertIn("del", runner.calls[-1])
        self.assertFalse(store.is_installed("vlc"))

    def test_remove_unknown_package_is_refused(self):
        store = make_store(FakeRunner(), flatpak="")
        ok, reason = store.remove("ob-studio")
        self.assertFalse(ok)
        self.assertIn("каталоге", reason)

    def test_launch_requires_installed(self):
        store = make_store(FakeRunner(), flatpak="")
        ok, reason = store.launch("mpv")
        self.assertFalse(ok)
        self.assertIn("установите", reason)

    def test_queue_keeps_apk_entries_ordered(self):
        runner = FakeRunner()
        store = make_store(runner, flatpak="")
        store.install("mpv")
        store.install("vlc")
        wait_for_store(store)
        packages = [call[-1] for call in runner.calls if "add" in call]
        self.assertEqual(packages, ["mpv", "vlc"])


class FlatpakCommandTests(unittest.TestCase):
    def test_installed_flathub_app_is_detected(self):
        runner = FakeRunner(flatpak_installed={"com.valvesoftware.Steam"})
        store = make_store(runner, apk="", flatpak="/usr/bin/flatpak")
        self.assertTrue(store.is_installed("steam"))

    def test_install_registers_user_flathub_and_installs_without_root(self):
        runner = FakeRunner()
        store = make_store(runner, apk="", prefix=None,
                           flatpak="/usr/bin/flatpak")
        ok, reason = store.install("steam")
        self.assertTrue(ok, reason)
        wait_for_store(store)
        self.assertTrue(store.is_installed("steam"))

        add_remote = next(call for call in runner.calls if "remote-add" in call)
        install = next(call for call in runner.calls if "install" in call)
        self.assertIn("--user", add_remote)
        self.assertIn("https://dl.flathub.org/repo/flathub.flatpakrepo", add_remote)
        self.assertIn("--user", install)
        self.assertIn("--noninteractive", install)
        self.assertEqual(install[-2:], ["flathub", "com.valvesoftware.Steam"])
        self.assertNotIn("doas", install)

    def test_conflicting_user_remote_is_not_used(self):
        runner = FakeRunner(flatpak_remote="https://example.invalid/repo")
        store = make_store(runner, apk="", flatpak="/usr/bin/flatpak")
        store.install("steam")
        wait_for_store(store)
        self.assertEqual(store.entries["steam"].status, store_mod.FAILED)
        self.assertIn("другим адресом", store.entries["steam"].detail)
        self.assertFalse(any("install" in call for call in runner.calls))

    def test_remove_keeps_flatpak_user_data(self):
        runner = FakeRunner(flatpak_installed={"com.valvesoftware.Steam"})
        store = make_store(runner, apk="", flatpak="/usr/bin/flatpak")
        ok, reason = store.remove("steam")
        self.assertTrue(ok, reason)
        wait_for_store(store)
        uninstall = next(call for call in runner.calls if "uninstall" in call)
        self.assertIn("--user", uninstall)
        self.assertNotIn("--delete-data", uninstall)
        self.assertFalse(store.is_installed("steam"))

    def test_launch_uses_flatpak_run(self):
        runner = FakeRunner(flatpak_installed={"com.obsproject.Studio"})
        store = make_store(runner, apk="", flatpak="/usr/bin/flatpak")
        with mock.patch("lde.system.store.proc.spawn", return_value=True) as spawn:
            ok, _message = store.launch("obs-studio", env={"A": "B"})
        self.assertTrue(ok)
        spawn.assert_called_once_with(
            ["/usr/bin/flatpak", "--user", "run", "com.obsproject.Studio"],
            env={"A": "B"},
        )


class StoreUiTests(LdeTestCase):
    def test_store_opens_from_control_and_panel(self):
        desktop = self.desktop()
        self.assertTrue(desktop.ctx.dispatch("store.toggle"))
        self.assertEqual(desktop.state.overlay, "store")
        desktop.state.close_overlay()
        self.click_hit(desktop, "store.toggle")
        self.assertEqual(desktop.state.overlay, "store")

    def test_store_renders_catalog_and_honest_button(self):
        desktop = self.desktop()
        desktop.state.overlay = "store"
        canvas = desktop.render_frame()
        self.assertEqual(canvas.size(), (1280, 720))
        hits = desktop._all_hits()
        installs = [hit for hit in hits if hit.action == "store.install"]
        cards = [hit for hit in hits if hit.action == "store.card"]
        self.assertGreater(len(installs), 0)
        self.assertEqual(len(installs), len(cards))
        self.assertLess(len(installs), len(store_mod.CATALOG))
        self.click_hit(desktop, "store.install", "mpv")
        self.assertIn("apk", desktop.state.toast_text)
        self.assertFalse(desktop.state.store.is_installed("mpv"))

    def test_store_source_filter_changes_visible_backend(self):
        desktop = self.desktop()
        desktop.ctx.dispatch("store.open")
        self.click_hit(desktop, "store.source", store_mod.FLATPAK)
        self.assertEqual(desktop.state.store_source, store_mod.FLATPAK)
        ids = {hit.data for hit in desktop._all_hits() if hit.action == "store.card"}
        self.assertNotIn("mpv", ids)
        self.assertIn("steam", {item.app_id for item in desktop.state.store.search(
            "", backend=store_mod.FLATPAK)})

    def test_flatpak_application_id_is_visible_in_its_store_card(self):
        from lde.render.canvas import Canvas

        original_text = Canvas.text
        for width, height in ((1280, 720), (1024, 768), (800, 600), (640, 480)):
            with self.subTest(resolution=(width, height)):
                desktop = self.desktop(width=width, height=height)
                desktop.state.overlay = "store"
                desktop.state.store_source = store_mod.FLATPAK
                desktop.state.store_query = "Steam"
                drawn_text = []

                def capture_text(canvas, xy, text, size, color, bold=False, anchor="la"):
                    drawn_text.append(text)
                    return original_text(canvas, xy, text, size, color, bold, anchor)

                with mock.patch.object(Canvas, "text", new=capture_text):
                    desktop.render_frame()

                self.assertIn("ID: com.valvesoftware.Steam", drawn_text)

    def test_store_search_filters_and_scrolls(self):
        desktop = self.desktop()
        desktop.ctx.dispatch("store.open")
        desktop.key("TEXT", "audio")
        self.assertEqual(desktop.state.store_query, "audio")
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
        desktop.render_frame()
        rows = desktop.state.menu_rows
        self.assertEqual(rows[0]["action"], "store.open")
        desktop.key("DOWN")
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
        self.assertEqual(store_mod.size_text(0), "размер зависит от runtime")
        self.assertEqual(store_mod.size_text(22.5), "22.5 МБ")
        self.assertEqual(store_mod.size_text(100.8), "101 МБ")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
