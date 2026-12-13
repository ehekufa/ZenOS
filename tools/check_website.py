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

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        for attribute in ("src", "href", "poster"):
            value = values.get(attribute)
            if value:
                self.references.append(value)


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

    if missing:
        raise SystemExit("Website asset check failed:\n- " + "\n- ".join(missing))
    print(f"Website asset check passed ({local_reference_count} local references)")


if __name__ == "__main__":
    main()
