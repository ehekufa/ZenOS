#!/usr/bin/env python3
"""Генератор данных карты часовых поясов для «Мастера первого запуска».

Источник границ — Natural Earth (`world-atlas`, public domain), файл
``countries-110m.json`` (TopoJSON). Скрипт один раз делает компактный ресурс
``lde/data/world.json``:

  * страны упрощаются (алгоритм Дугласа — Пека) до разрешения, которое
    незаметно на экране 720×360, но даёт ~30–60 КБ данных вместо 100 КБ;
  * координаты квантизуются в 0.1° (десятые доли градуса — это ~11 км на
    экваторе, для выбора страны с лихвой);
  * Antimeridian разрезается, чтобы полигоны не «перекидывались» через карту;
  * к каждому контуру привязан код страны ISO 3166-1 alpha-2: идентификатор
    объекта Natural Earth — это числовой код ISO 3166-1, его переводят в
    двухбуквенный самим скриптом (нужен пакет ``pycountry`` только здесь,
    в рантайме LDE он не используется).

Запуск (нужен только при обновлении карты, в рантайме не используется):

    curl -LO https://registry.npmjs.org/world-atlas/-/world-atlas-2.0.2.tgz
    tar xzf world-atlas-2.0.2.tgz package/countries-110m.json
    python3 tools/build_world_data.py package/countries-110m.json lde/data/world.json
"""

from __future__ import annotations

import json
import pathlib
import sys

# Допуск упрощения в градусах. 0.22° ≈ 24 км: контуры стран на карте шириной
# ~700 px (0.51°/px) выглядят гладко, а точек становится в 4–6 раз меньше.
TOLERANCE = 0.22
# Шаг квантизации, градусы.
STEP = 0.1


def _perpendicular(point, start, end) -> float:
    (px, py), (sx, sy), (ex, ey) = point, start, end
    if (sx, sy) == (ex, ey):
        return ((px - sx) ** 2 + (py - sy) ** 2) ** 0.5
    dx, dy = ex - sx, ey - sy
    t = ((px - sx) * dx + (py - sy) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    qx, qy = sx + t * dx, sy + t * dy
    return ((px - qx) ** 2 + (py - qy) ** 2) ** 0.5


def simplify(points, tolerance=TOLERANCE):
    """Дуглас — Пек, итеративная реализация (без рекурсии на больших данных)."""
    if len(points) < 3:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        start, end = stack.pop()
        worst, index = 0.0, -1
        for i in range(start + 1, end):
            dist = _perpendicular(points[i], points[start], points[end])
            if dist > worst:
                worst, index = dist, i
        if index > 0 and worst > tolerance:
            keep[index] = True
            stack.append((start, index))
            stack.append((index, end))
    return [point for point, flag in zip(points, keep) if flag]


def quantize(points):
    """Квантизация и удаление повторов подряд."""
    result = []
    for x, y in points:
        qx = round(x / STEP) * STEP
        qy = round(y / STEP) * STEP
        if result and result[-1] == (qx, qy):
            continue
        result.append((qx, qy))
    return result


def split_antimeridian(ring):
    """Делит кольцо на части, не переходящие через 180-й меридиан."""
    parts, current = [], []
    for point in ring:
        if current:
            prev = current[-1]
            if abs(point[0] - prev[0]) > 180:
                # Переход через антимеридиан: заканчиваем текущую часть,
                # а новую начинаем с той же широты у противоположного края.
                current.append((180 if prev[0] > 0 else -180, prev[1]))
                parts.append(current)
                current = [(180 if point[0] > 0 else -180, point[1]), point]
                continue
        current.append(point)
    if current:
        parts.append(current)
    return parts


def ring_area(ring) -> float:
    total = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:]):
        total += x0 * y1 - x1 * y0
    return abs(total) / 2


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 64
    source = pathlib.Path(sys.argv[1])
    target = pathlib.Path(sys.argv[2])
    topology = json.loads(source.read_text(encoding="utf-8"))
    transform = topology["transform"]
    sx, sy = transform["scale"]
    tx, ty = transform["translate"]

    def decode_arc(index):
        """Декодирует TopoJSON-арк в список (lon, lat)."""
        arc = topology["arcs"][index]
        x = y = 0
        points = []
        for dx, dy in arc:
            x += dx
            y += dy
            points.append((x * sx + tx, y * sy + ty))
        return points

    def decode_ring(ring):
        """Кольцо TopoJSON — список индексов арков; склеиваем их без повторов."""
        points = []
        for index in ring:
            # В TopoJSON обратный арк кодируется как ~index (побитовое NOT),
            # а не -index: без этого контуры «перекидываются» через карту.
            reverse = index < 0
            arc = decode_arc(~index if reverse else index)
            if reverse:
                arc = list(reversed(arc))
            if points:
                arc = arc[1:]
            points.extend(arc)
        return points

    def geometry_polygons(geometry):
        kind = geometry.get("type")
        if kind == "Polygon":
            return [geometry["arcs"]]
        if kind == "MultiPolygon":
            return geometry["arcs"]
        return []

    try:
        import pycountry          # только для сборки данных, не для рантайма
    except ImportError:
        print("нужен pycountry: python3 -m pip install --user pycountry",
              file=sys.stderr)
        return 2
    numeric_to_alpha = {c.numeric: c.alpha_2 for c in pycountry.countries}

    countries = {}
    for geometry in topology["objects"]["countries"]["geometries"]:
        numeric = str(geometry.get("id") or "").rjust(3, "0")
        code = numeric_to_alpha.get(numeric, "")
        rings = []
        for polygon in geometry_polygons(geometry):
            # Первое кольцо — контур, остальные — дырки; дырки на карте
            # масштаба 110m почти не видны, поэтому берём только контур.
            outline = decode_ring(polygon[0]) if polygon else []
            if len(outline) < 3:
                continue
            for piece in split_antimeridian(outline):
                simplified = quantize(simplify(piece))
                if len(simplified) < 3:
                    continue
                if ring_area(simplified) < 0.05:     # мусорные точки
                    continue
                rings.append([round(v, 1) for point in simplified for v in point])
        if rings and code:
            countries.setdefault(code, []).extend(rings)

    payload = {
        "source": "Natural Earth 110m (world-atlas 2.0.2, public domain)",
        "step": STEP,
        "countries": countries,
    }
    text = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    print(f"{target}: {len(text) / 1024:.1f} КБ, стран {len(countries)}, "
          f"контуров {sum(len(v) for v in countries.values())}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
