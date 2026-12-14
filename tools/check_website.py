#!/usr/bin/env python3
"""Check local assets referenced by the static ZenOS website."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "website"
CSS_URL = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.IGNORECASE)


class _HtmlReferences(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.references: list[str] = []
        self.localization_keys: set[str] = set()
        self.document_language = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "html":
            self.document_language = values.get("lang") or ""
        for attribute in ("data-i18n", "data-i18n-aria"):
            value = values.get(attribute)
            if value:
                self.localization_keys.add(value)
        for attribute in ("src", "href", "poster"):
            value = values.get(attribute)
            if value:
                self.references.append(value)


def _matching_brace(text: str, opening: int) -> int:
    """Find a JavaScript object's closing brace, ignoring quoted text."""
    depth = 0
    quote = None
    escaped = False
    for index in range(opening, len(text)):
        char = text[index]
        if quote:
            if escaped:
                escaped = False
            elif char == chr(92):
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in ('"', "'", "`"):
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    raise ValueError("Unclosed JavaScript object in website/script.js")


def _translation_keys(script: str, language: str) -> set[str]:
    marker = f"  {language}: {{"
    start = script.find(marker)
    if start < 0:
        raise ValueError(f"Missing {language!r} translation object in website/script.js")
    opening = script.index("{", start)
    closing = _matching_brace(script, opening)
    keys = set()
    for line in script[opening + 1:closing].splitlines():
        line = line.strip()
        if line.startswith('"') and '":' in line:
            keys.add(line[1:line.index('":')])
    return keys


def _local_path(reference: str, source: Path) -> Path | None:
    parts = urlsplit(reference.strip())
    if parts.scheme or parts.netloc or not parts.path:
        return None

    relative = Path(unquote(parts.path).lstrip("/"))
    candidate = (SITE / relative) if parts.path.startswith("/") else (source.parent / relative)
    candidate = candidate.resolve()
    try:
        candidate.relative_to(SITE.resolve())
    except ValueError:
        raise ValueError(f"Reference escapes website/: {reference} (from {source.relative_to(SITE)})")
    return candidate


def main() -> None:
    entry = SITE / "index.html"
    if not entry.is_file():
        raise SystemExit(f"Missing website entry point: {entry}")

    queue = [entry]
    seen: set[Path] = set()
    missing: list[str] = []
    local_reference_count = 0
    localization_keys: set[str] = set()
    document_language = ""

    while queue:
        source = queue.pop()
        source = source.resolve()
        if source in seen:
            continue
        seen.add(source)
        text = source.read_text(encoding="utf-8")
        references: list[str] = []

        if source.suffix.lower() == ".html":
            parser = _HtmlReferences()
            parser.feed(text)
            references.extend(parser.references)
            if source == entry.resolve():
                localization_keys = parser.localization_keys
                document_language = parser.document_language
        elif source.suffix.lower() == ".css":
            references.extend(match.group(2) for match in CSS_URL.finditer(text))

        for reference in references:
            try:
                target = _local_path(reference, source)
            except ValueError as error:
                missing.append(str(error))
                continue
            if target is None:
                continue
            local_reference_count += 1
            if not target.is_file():
                missing.append(f"Missing {reference} (from {source.relative_to(SITE)})")
                continue
            if target.suffix.lower() == ".css":
                queue.append(target)

    script_path = SITE / "script.js"
    if document_language != "en":
        missing.append(f"Expected the English default language on <html>, found {document_language!r}")
    if not script_path.is_file():
        missing.append("Missing website/script.js")
    else:
        script = script_path.read_text(encoding="utf-8")
        for language in ("en", "ru", "es"):
            try:
                translated_keys = _translation_keys(script, language)
            except ValueError as error:
                missing.append(str(error))
                continue
            untranslated = sorted(localization_keys - translated_keys)
            if untranslated:
                missing.append(f"Missing {language} website translations: {', '.join(untranslated)}")

    if missing:
        raise SystemExit("Website checks failed:\n- " + "\n- ".join(missing))
    print(f"Website checks passed ({local_reference_count} local references; "
          f"{len(localization_keys)} keys in EN/RU/ES, English default)")


if __name__ == "__main__":
    main()
