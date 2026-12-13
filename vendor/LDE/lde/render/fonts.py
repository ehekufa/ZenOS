"""Поиск шрифтов и кеш объектов PIL.ImageFont."""

from __future__ import annotations

import functools
import os
import pathlib

FONT_ENV = "LDE_FONT"
FONT_BOLD_ENV = "LDE_FONT_BOLD"

_UI_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
    "/usr/share/fonts/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
)

_MONO_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/TTF/DejaVuSansMono.ttf",
)


def _first_existing(paths, env_name):
    override = os.environ.get(env_name)
    if override and pathlib.Path(override).is_file():
        return override
    for path in paths:
        if pathlib.Path(path).is_file():
            return path
    return None


def ui_font_path() -> str | None:
    return _first_existing(_UI_CANDIDATES, FONT_ENV)


def mono_font_path() -> str | None:
    return _first_existing(_MONO_CANDIDATES, FONT_ENV)


@functools.lru_cache(maxsize=64)
def _load(path: str | None, size: int):
    from PIL import ImageFont

    if path:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default()


def font(size_px: int, bold: bool = False):
    """Шрифт интерфейса заданного размера. Без TTF использует встроенный."""
    path = ui_font_path()
    if bold and path:
        bold_path = path.replace("Regular", "Bold").replace("Sans.ttf", "Sans-Bold.ttf")
        if pathlib.Path(bold_path).is_file():
            path = bold_path
    return _load(path, max(8, int(size_px)))


def mono(size_px: int):
    return _load(mono_font_path(), max(8, int(size_px)))


def text_width(text: str, size_px: int, bold: bool = False) -> int:
    if not text:
        return 0
    from PIL import Image, ImageDraw

    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    return int(probe.textlength(text, font=font(size_px, bold)))


def ellipsize(text: str, max_width: int, size_px: int, bold: bool = False) -> str:
    """Обрезает строку по ширине, добавляя многоточие."""
    if text_width(text, size_px, bold) <= max_width:
        return text
    ellipsis = "…"
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if text_width(text[:mid] + ellipsis, size_px, bold) <= max_width:
            low = mid
        else:
            high = mid - 1
    return (text[:low] + ellipsis) if low else ""


def wrap(text: str, max_width: int, size_px: int) -> list[str]:
    """Переносит текст по словам (без разрыва длинных слов)."""
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        attempt = f"{current} {word}".strip()
        if text_width(attempt, size_px) <= max_width or not current:
            current = attempt
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]
