"""Тесты примитивов отрисовки: Canvas, иконки, шрифты, обои."""

import unittest

from lde.render import fonts, icons, widgets
from lde.render.canvas import Canvas
from lde.theme import Theme


class CanvasTests(unittest.TestCase):
    def test_translucent_fill_blends(self):
        canvas = Canvas.create(20, 20, fill=(0, 0, 0, 255))
        canvas.rounded((0, 0, 20, 20), 4, (255, 255, 255, 128))
        r, g, b, a = canvas.image.getpixel((10, 10))
        self.assertEqual(a, 255)
        self.assertTrue(120 <= r <= 135, f"r={r}")

    def test_clipping_outside_bounds(self):
        canvas = Canvas.create(30, 30)
        canvas.rect((-50, -50, 200, 200), (255, 0, 0, 255))
        self.assertEqual(canvas.image.getpixel((1, 1))[3], 255)
        canvas2 = Canvas.create(30, 30)
        canvas2.icon("logo", -100, -100, 40, (255, 255, 255, 255))
        self.assertEqual(canvas2.size(), (30, 30))

    def test_gradients(self):
        canvas = Canvas.create(40, 40)
        canvas.horizontal_gradient((0, 0, 40, 40), (0, 0, 0, 255), (255, 255, 255, 255))
        left = canvas.image.getpixel((1, 20))[0]
        right = canvas.image.getpixel((38, 20))[0]
        self.assertLess(left, right)

    def test_text_rendering_returns_bbox(self):
        canvas = Canvas.create(200, 60)
        canvas.text((10, 10), "LDE", 18, (255, 255, 255, 255), bold=True)
        box = canvas.text((10, 40), "Привет", 14, (255, 255, 255, 255))
        self.assertGreater(box[2], box[0])
        colors = canvas.image.getcolors(maxcolors=1000)
        self.assertGreater(len(colors), 1, "текст должен оставить пиксели")

    def test_ellipsize(self):
        text = "Очень длинный заголовок окна, который не влезает"
        cut = fonts.ellipsize(text, 60, 14)
        self.assertTrue(cut.endswith("…"))
        self.assertLess(fonts.text_width(cut, 14), fonts.text_width(text, 14))
        self.assertEqual(fonts.ellipsize("ok", 300, 14), "ok")

    def test_wrap(self):
        lines = fonts.wrap("слово " * 30, 100, 14)
        self.assertGreater(len(lines), 1)
        for line in lines:
            self.assertLessEqual(fonts.text_width(line, 14), 110)

    def test_rounded_corners_are_antialiased(self):
        """Угол скругления должен содержать полупрозрачные пиксели.

        Именно этого не хватало «пиксельному» рендеру: резкая дуга даёт
        лесенку из 0 и 255 без промежуточных значений.
        """
        canvas = Canvas.create(80, 80, fill=(0, 0, 0, 255))
        canvas.rounded((10, 10, 70, 70), 20, (255, 255, 255, 255))
        alphas = {canvas.image.getpixel((x, 10))[0] for x in range(8, 34)}
        partial = [v for v in alphas if 20 < v < 235]
        self.assertGreaterEqual(len(partial), 3, f"нет сглаживания: {sorted(alphas)}")
        # Внутри угла пиксель остаётся фоном: скругление действительно срезает.
        self.assertLess(canvas.image.getpixel((12, 12))[0], 60)
        # Далеко от угла — чистый цвет, без «мыла» по всему прямоугольнику.
        self.assertEqual(canvas.image.getpixel((40, 40))[0], 255)

    def test_rounded_outline_is_hollow(self):
        canvas = Canvas.create(80, 80, fill=(0, 0, 0, 255))
        canvas.rounded((10, 10, 70, 70), 18, (255, 255, 255, 255), width=2)
        self.assertEqual(canvas.image.getpixel((40, 10))[0], 255)   # верхняя грань
        self.assertLess(canvas.image.getpixel((40, 40))[0], 40)     # внутри пусто
        self.assertLess(canvas.image.getpixel((40, 30))[0], 40)     # и ниже грани

    def test_line_and_ellipse_are_antialiased(self):
        canvas = Canvas.create(80, 80)
        canvas.line([(10, 40), (70, 40)], (255, 255, 255, 255), 3)
        canvas.ellipse((20, 20, 60, 60), (255, 255, 255, 255), width=2)
        values = [canvas.image.getpixel((40, y))[3] for y in range(36, 44)]
        self.assertTrue(any(0 < v < 255 for v in values), f"нет сглаживания: {values}")

    def test_paste_rounded_hides_corners(self):
        from PIL import Image

        canvas = Canvas.create(60, 60, fill=(0, 0, 0, 255))
        canvas.paste_rounded(Image.new("RGBA", (40, 30), (255, 0, 0, 255)),
                             (10, 15, 50, 45), 8)
        self.assertEqual(canvas.image.getpixel((30, 30))[:3], (255, 0, 0))
        self.assertEqual(canvas.image.getpixel((11, 16))[:3], (0, 0, 0))

    def test_soft_shadow_stays_in_bounds(self):
        canvas = Canvas.create(100, 100)
        canvas.soft_shadow((20, 20, 80, 80), 10, (0, 0, 0, 200), 12, 4)
        self.assertEqual(canvas.size(), (100, 100))


class IconTests(unittest.TestCase):
    def test_every_icon_draws_pixels(self):
        theme = Theme()
        for name in icons.names():
            canvas = Canvas.create(48, 48)
            canvas.icon(name, 4, 4, 40, theme.color("text"))
            colors = canvas.image.getcolors(maxcolors=5000)
            self.assertIsNotNone(colors)
            self.assertGreater(len(colors), 1, f"иконка {name} ничего не нарисовала")

    def test_resolve_aliases(self):
        self.assertEqual(icons.resolve("utilities-terminal"), "terminal")
        self.assertEqual(icons.resolve("web-browser"), "browser")
        self.assertEqual(icons.resolve("system-file-manager"), "files")
        self.assertEqual(icons.resolve("some-random-thing"), "app")
        self.assertEqual(icons.resolve(""), "app")

    def test_unknown_icon_uses_fallback(self):
        canvas = Canvas.create(32, 32)
        canvas.icon("totally-unknown-icon", 0, 0, 32, (255, 255, 255, 255))
        self.assertGreater(len(canvas.image.getcolors(maxcolors=500)), 1)


class WidgetTests(unittest.TestCase):
    def setUp(self):
        self.theme = Theme()

    def test_hit_layer_topmost_wins(self):
        layer = widgets.HitLayer()
        layer.add((0, 0, 100, 100), "bottom")
        layer.add((10, 10, 50, 50), "top")
        self.assertEqual(layer.hit_at(20, 20).action, "top")
        self.assertEqual(layer.hit_at(90, 90).action, "bottom")
        self.assertIsNone(layer.hit_at(200, 200))

    def test_slider_and_toggle(self):
        canvas = Canvas.create(240, 120)
        widgets.slider(canvas, (10, 10, 230, 40), self.theme, 0.5)
        widgets.toggle(canvas, (10, 50, 230, 80), self.theme, True, "Тест")
        widgets.pill(canvas, (10, 86, 120, 118), self.theme, "Кнопка",
                     icon="check", accent=True)
        self.assertGreater(len(canvas.image.getcolors(maxcolors=5000)), 10)

    def test_buttons_do_not_exceed_box(self):
        canvas = Canvas.create(200, 60)
        widgets.pill(canvas, (0, 0, 60, 30), self.theme, "Очень длинный текст",
                     padding=10)
        self.assertEqual(canvas.size(), (200, 60))


class WallpaperTests(unittest.TestCase):
    def test_all_wallpapers_render(self):
        from lde.shell import wallpaper

        for name in ("aurora", "dusk", "mist", "dune"):
            image = wallpaper.render(name, 200, 120)
            self.assertEqual(image.size, (200, 120))
            self.assertEqual(image.mode, "RGBA")

    def test_wallpaper_cache(self):
        from lde.shell import wallpaper

        first = wallpaper.render("dune", 64, 64)
        second = wallpaper.render("dune", 64, 64)
        self.assertIs(first, second, "одинаковые обои должны кешироваться")

    def test_top_of_wallpaper_is_calm(self):
        """Верх обоев без «подсветки»: градиент ровный, без светлого пятна."""
        from lde.shell import wallpaper

        image = wallpaper.render("aurora", 240, 200)
        top = [sum(image.getpixel((x, 6))[:3]) for x in range(0, 240, 8)]
        middle = [sum(image.getpixel((x, 150))[:3]) for x in range(0, 240, 8)]
        # Разброс яркости у верхней кромки минимален — там нет сияния.
        self.assertLess(max(top) - min(top), 40)
        # Верх темнее середины: акценты живут ниже.
        self.assertLess(sum(top) / len(top), sum(middle) / len(middle))

    def test_wallpaper_has_no_grid(self):
        """Сетки на обоях больше нет: соседние столбцы не «полосатые»."""
        from lde.shell import wallpaper

        image = wallpaper.render("dune", 200, 200)
        row = [sum(image.getpixel((x, 120))[:3]) for x in range(200)]
        jumps = [abs(row[i + 1] - row[i]) for i in range(len(row) - 1)]
        self.assertLess(max(jumps), 12, "на обоях видны линии/сетка")

    def test_light_variant_is_lighter(self):
        from lde.shell import wallpaper

        dark = wallpaper.render("mist", 40, 40, False)
        light = wallpaper.render("mist", 40, 40, True)
        dark_sum = sum(dark.getpixel((20, 20))[:3])
        light_sum = sum(light.getpixel((20, 20))[:3])
        self.assertGreater(light_sum, dark_sum)


if __name__ == "__main__":
    unittest.main()
