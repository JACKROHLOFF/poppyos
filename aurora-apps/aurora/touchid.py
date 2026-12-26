"""The Touch ID sign: one drawing of a fingertip's ridges, used on the lock
screen, in the password window and in Settings.

Each ridge is its own line, so the sign can draw itself in, fill as a finger
is read, or turn into a tick. Everything is on a 64 x 64 grid.
"""
import math

SIZE = 64
STROKE = 3.1
CX, CY = 32, 30

# Each ridge: half its width, how far its two sides run down, and the breaks in
# it, as (from, to) along its length from left end (0) to right end (1).
_RIDGES = (
    (25.0, 7, 6, ((0.30, 0.345), (0.80, 0.84))),
    (19.6, 19, 15, ((0.13, 0.17), (0.62, 0.655))),
    (14.2, 24, 22, ((0.36, 0.40), (0.83, 0.87))),
    (8.8, 27, 25, ((0.17, 0.215), (0.70, 0.745))),
    (3.4, 28, 18, ()),
)
TICK = "M19.5 33.5 L28.6 42.6 L45.5 23.5"


def _arch(half, left, right, steps=90):
    """Points up the left side, over the top and down the right side. The
    sides lean in, because a fingertip narrows towards the bottom."""
    top = half * 1.06
    points = []
    lean = lambda down: (half + 6) * 0.0031 * down ** 1.7
    for i in range(24):
        down = left * (1 - i / 24)
        points.append((CX - half + lean(down) * 0.42, CY + down))
    for i in range(steps + 1):
        a = math.pi * (1 - i / steps)
        points.append((CX + half * math.cos(a), CY - top * math.sin(a)))
    for i in range(1, 25):
        down = right * i / 24
        points.append((CX + half - lean(down) * 0.42, CY + down))
    return points


def _pieces(points, breaks):
    lengths = [0.0]
    for a, b in zip(points, points[1:]):
        lengths.append(lengths[-1] + math.dist(a, b))
    whole = lengths[-1]
    edges = [0.0, *(e for pair in breaks for e in pair), 1.0]
    for start, end in zip(edges[::2], edges[1::2]):
        yield [p for p, n in zip(points, lengths) if start <= n / whole <= end]


def ridges():
    """The sign's lines as SVG path data, from the outside in."""
    lines = []
    for half, left, right, breaks in _RIDGES:
        for piece in _pieces(_arch(half, left, right), breaks):
            lines.append("M" + " L".join(f"{x:.2f} {y:.2f}" for x, y in piece))
    return lines


def svg(colour, size=SIZE, alpha=1.0, stroke=STROKE):
    lines = "".join(f'<path d="{d}"/>' for d in ridges())
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 {SIZE} {SIZE}">'
            f'<g fill="none" stroke="#{colour.lstrip("#")}" stroke-opacity="{alpha}" stroke-width="{stroke}" '
            f'stroke-linecap="round" stroke-linejoin="round">{lines}</g></svg>')


def png(path, colour, size):
    """Save the sign as a picture, for the lock screen."""
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
    loader.write(svg(colour, size).encode())
    loader.close()
    path.parent.mkdir(parents=True, exist_ok=True)
    loader.get_pixbuf().savev(str(path), "png", [], [])
