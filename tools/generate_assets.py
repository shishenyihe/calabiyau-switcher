"""Rebuild editable SVG, PNG and Windows ICO assets using only Python's stdlib."""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "assets"
INK = "#667085"
BLUE = "#2563EB"


def polygon(points, fill):
    return ("polygon", points, fill)


def line(points, fill=INK, width=1.7):
    return ("line", points, fill, width)


LOGO = [
    ("rect", (12, 12, 232, 232, 48), BLUE),
    polygon([(53, 67), (145, 67), (145, 45), (203, 99), (145, 151), (145, 126), (53, 126)], "#FFFFFF"),
    polygon([(203, 188), (111, 188), (111, 210), (53, 157), (111, 105), (111, 130), (203, 130)], "#BFDBFE"),
    polygon([(111, 105), (145, 126), (145, 151), (111, 130)], "#93C5FD"),
]
ICONS = {
    "save": [line([(4, 3), (17, 3), (20, 6), (20, 21), (4, 21), (4, 3)]), line([(8, 3), (8, 9), (16, 9), (16, 3)]), line([(8, 20), (8, 14), (16, 14), (16, 20)])],
    "refresh": [line([(19, 8), (17, 5), (12, 3), (7, 5), (4, 9), (4, 14), (7, 18), (12, 20), (17, 18), (20, 14)]), line([(19, 3), (19, 8), (14, 8)])],
    "play": [polygon([(7, 4), (20, 12), (7, 20)], INK)],
    "switch": [line([(3, 7), (21, 7), (17, 3)]), line([(21, 17), (3, 17), (7, 21)])],
    "rename": [line([(5, 15), (16, 4), (20, 8), (9, 19), (4, 20), (5, 15)]), line([(13, 7), (17, 11)])],
    "delete": [line([(4, 6), (20, 6)]), line([(9, 3), (15, 3)]), line([(6, 6), (7, 21), (17, 21), (18, 6)]), line([(10, 10), (10, 17)]), line([(14, 10), (14, 17)])],
    "stop": [("rect", (5, 5, 14, 14, 2), INK)],
    "folder": [line([(3, 6), (10, 6), (12, 9), (21, 9), (21, 20), (3, 20), (3, 6)])],
    "help": [("circle", (12, 12, 9), None, INK, 1.7), line([(9, 8), (10, 6), (14, 6), (16, 8), (15, 11), (12, 13), (12, 14)]), ("circle", (12, 18, 0.9), INK, None, 0)],
}


def rgb(value):
    return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))


def inside_polygon(x, y, points):
    inside = False
    previous = points[-1]
    for current in points:
        ax, ay = previous
        bx, by = current
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            inside = not inside
        previous = current
    return inside


def distance(x, y, start, end):
    ax, ay = start
    bx, by = end
    dx, dy = bx - ax, by - ay
    scale = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
    return math.hypot(x - ax - scale * dx, y - ay - scale * dy)


def hit(shape, x, y):
    kind, points, color, *rest = shape
    if kind == "polygon":
        return color if inside_polygon(x, y, points) else None
    if kind == "line":
        return color if any(distance(x, y, a, b) <= rest[0] / 2 for a, b in zip(points, points[1:])) else None
    if kind == "rect":
        left, top, width, height, radius = points
        if left <= x <= left + width and top <= y <= top + height:
            cx = max(left + radius, min(x, left + width - radius))
            cy = max(top + radius, min(y, top + height - radius))
            if math.hypot(x - cx, y - cy) <= radius:
                return color
        return None
    cx, cy, radius = points
    d = math.hypot(x - cx, y - cy)
    if color and d <= radius:
        return color
    return rest[0] if rest[0] and abs(d - radius) <= rest[1] / 2 else None


def png(shapes, size, viewbox):
    # Four subpixels per axis, alpha-aware supersampling, no image dependency.
    samples = 4
    data = bytearray()
    colors = {shape[2]: rgb(shape[2]) for shape in shapes if shape[2]}
    for shape in shapes:
        if shape[0] == "circle" and shape[3]:
            colors[shape[3]] = rgb(shape[3])
    for y in range(size):
        data.append(0)
        for x in range(size):
            channels = [0, 0, 0]
            count = 0
            for sy in range(samples):
                for sx in range(samples):
                    px = (x + (sx + 0.5) / samples) * viewbox / size
                    py = (y + (sy + 0.5) / samples) * viewbox / size
                    color = None
                    for shape in shapes:
                        color = hit(shape, px, py) or color
                    if color:
                        count += 1
                        for channel, value in enumerate(colors[color]):
                            channels[channel] += value
            data.extend((*[round(v / count) if count else 0 for v in channels], round(255 * count / samples ** 2)))

    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(data, 9)) + chunk(b"IEND", b"")


def svg(shapes, viewbox):
    lines = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {viewbox} {viewbox}">']
    for kind, points, color, *rest in shapes:
        if kind in ("polygon", "line"):
            coords = " ".join(f"{x},{y}" for x, y in points)
            if kind == "polygon":
                lines.append(f'<polygon points="{coords}" fill="{color}"/>')
            else:
                lines.append(f'<polyline points="{coords}" fill="none" stroke="{color}" stroke-width="{rest[0]}" stroke-linejoin="round" stroke-linecap="round"/>')
        elif kind == "rect":
            x, y, w, h, radius = points
            lines.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{color}"/>')
        else:
            x, y, radius = points
            lines.append(f'<circle cx="{x}" cy="{y}" r="{radius}" fill="{color or "none"}" stroke="{rest[0] or "none"}" stroke-width="{rest[1]}"/>')
    return "\n".join(lines) + "\n</svg>\n"


def main():
    ASSETS.mkdir(exist_ok=True)
    icons = ASSETS / "icons"
    icons.mkdir(exist_ok=True)
    (ASSETS / "app.svg").write_text(svg(LOGO, 256), encoding="utf-8")
    sizes = (16, 24, 32, 48, 64, 128, 256)
    images = {size: png(LOGO, size, 256) for size in sizes}
    for size, data in images.items():
        (ASSETS / f"app-{size}.png").write_bytes(data)
    offset = 6 + 16 * len(sizes)
    directory = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    for size, data in images.items():
        directory.extend(struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    (ASSETS / "app.ico").write_bytes(directory + b"".join(images.values()))
    for name, shapes in ICONS.items():
        (icons / f"{name}.svg").write_text(svg(shapes, 24), encoding="utf-8")
        for color_name, color in (("", INK), ("-white", "#FFFFFF")):
            recolored = []
            for shape in shapes:
                recolored.append(tuple(color if value == INK else value for value in shape))
            for size in (20, 24, 30):
                (icons / f"{name}{color_name}-{size}.png").write_bytes(png(recolored, size, 24))
    print(f"Generated app icon and {len(ICONS)} action icons in {ASSETS}")


if __name__ == "__main__":
    main()
