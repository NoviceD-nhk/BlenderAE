# SPDX-License-Identifier: GPL-3.0-or-later
"""Monochrome tool and timeline glyphs. Rasterized once into the UI atlas."""


def shapes(np):
    y, x = (np.mgrid[:144, :144] + 0.5) / 7.2

    def circle(u, v, r):
        return (x - u) ** 2 + (y - v) ** 2 < r * r

    def ring(u, v, r, width=1.4):
        return circle(u, v, r) & ~circle(u, v, r - width)

    def box(x1, y1, x2, y2):
        return (x >= x1) & (x <= x2) & (y >= y1) & (y <= y2)

    def polygon(*p):
        inside = x < 0
        for (a, b), (u, v) in zip(p, p[1:] + p[:1]):
            if b != v:
                inside ^= ((y < b) != (y < v)) & (x < a + (u - a) * (y - b) / (v - b))
        return inside

    def line(*p, w=1.5):
        bits = x < 0
        for (a, b), (u, v) in zip(p, p[1:]):
            dx, dy = u - a, v - b
            t = np.clip(((x - a) * dx + (y - b) * dy) / (dx * dx + dy * dy), 0.0, 1.0)
            bits |= (x - a - dx * t) ** 2 + (y - b - dy * t) ** 2 < (0.5 * w) ** 2
        return bits

    yield (
        "HOME",
        polygon(
            (1, 9),
            (10, 1),
            (19, 9),
            (19, 10),
            (16.5, 10),
            (16.5, 18),
            (12, 18),
            (12, 12),
            (8, 12),
            (8, 18),
            (3.5, 18),
            (3.5, 10),
            (1, 10),
        ),
    )
    yield "SELECT", polygon((4, 1), (17, 13), (10, 13), (4, 19))
    hand = (
        line((5, 11), (5, 5.5), w=2.05)
        | line((8.3, 11), (8.3, 2.7), w=2.15)
        | line((11.6, 11), (12, 2), w=2.1)
        | line((14.5, 12), (15.7, 4.1), w=2.1)
    )
    yield (
        "HAND",
        hand
        | line((7, 14), (2, 9.5), w=2.3)
        | polygon((4, 8.5), (16, 9.8), (15.2, 14), (13, 18), (7, 17.5), (5, 14.5)),
    )
    yield "ZOOM", ring(8, 8, 6.2, 1.4) | line((12.2, 12.2), (18.1, 18.1), w=1.85)
    yield (
        "ORBIT",
        circle(10, 9, 5.5)
        | (
            ((x - 10) ** 2 / 80 + (y - 11) ** 2 / 15 < 1)
            & ((x - 10) ** 2 / 58 + (y - 11) ** 2 / 6 > 1)
            & (y > 9.5)
        )
        | polygon((12, 12.4), (16.8, 14.1), (14.2, 18.2)),
    )
    yield (
        "MOVE",
        line((2, 10), (18, 10), (15.6, 7.9))
        | line((10, 2), (10, 18))
        | polygon((10, 1), (6.9, 5), (13.1, 5))
        | polygon((10, 19), (6.9, 15), (13.1, 15))
        | polygon((1, 10), (5, 6.9), (5, 13.1))
        | polygon((19, 10), (15, 6.9), (15, 13.1)),
    )
    yield (
        "SPIN",
        (ring(10.5, 10, 7.4) & ~((x < 9) & (y > 6.0) & (y < 14.0)))
        | polygon((2.2, 1.5), (7.8, 7.8), (2.2, 7.8))
        | circle(3.5, 11.0, 0.86),
    )
    edges = (
        box(2.0, 2.0, 18.0, 18.0)
        & ~box(3.4, 3.4, 16.6, 16.6)
        & ~(box(7.0, 1.0, 13.0, 19.0) | box(1.0, 7.0, 19.0, 13.0))
    )
    yield (
        "ANCHOR",
        edges | line((5.8, 10), (14.2, 10)) | line((10, 5.8), (10, 14.2)) | ring(10, 10, 3.1, 1.25),
    )
    yield "RECT", box(2.0, 3.0, 18.0, 17.0) & ~box(3.2, 4.2, 16.8, 15.8)
    yield "ELLIPSE", ring(10, 10, 7.55, 1.25)
    yield (
        "STAR",
        polygon(
            *[
                (
                    10 + np.sin(t * np.pi * 0.2) * (4 if t % 2 else 9),
                    10 - np.cos(t * np.pi * 0.2) * (4 if t % 2 else 9),
                )
                for t in range(10)
            ]
        ),
    )
    yield "TRIANGLE", polygon((10, 2), (19, 17), (1, 17)) & ~polygon((10, 4.9), (16.5, 15.6), (3.5, 15.6))
    yield (
        "PEN",
        (
            polygon((2, 18), (5.1, 7.9), (12.4, 4.6), (15.4, 7.6), (12.1, 14.9))
            & ~(circle(8, 12, 1.45) | line((1, 19), (8.1, 11.9), w=1.0))
        )
        | polygon((12.5, 3.5), (14.8, 1.2), (18.8, 5.2), (16.5, 7.5)),
    )
    yield (
        "TYPE",
        box(3, 2.6, 17, 4.8)
        | box(8.3, 3.5, 11.7, 17.2)
        | box(6.7, 16.0, 13.3, 17.6)
        | box(3, 3, 4.4, 6.7)
        | box(15.6, 3, 17, 6.7),
    )
    yield (
        "BRUSH",
        line((9, 11), (17.6, 2.2), w=3.0)
        | circle(5.8, 14.3, 3.1)
        | polygon((1, 17.6), (4, 13), (7.1, 17.2)),
    )
    yield (
        "PIN",
        polygon(
            (11.0, 3.0),
            (13.0, 1.0),
            (19.0, 7.0),
            (17.0, 9.0),
            (16.0, 8.0),
            (12.0, 12.0),
            (12.0, 15.0),
            (11.0, 16.0),
            (4.0, 9.0),
            (5.0, 8.0),
            (8.0, 8.0),
            (12.0, 4.0),
        )
        | polygon((1.0, 19.0), (7.4, 10.1), (9.9, 12.6)),
    )
    yield "VIEW", edges | box(5, 7, 15, 13)
    yield "CAMERA", box(1.7, 5, 13.5, 15) | polygon((13, 9), (18.6, 5.4), (18.6, 14.6), (13, 11))
    yield (
        "CHAIN",
        ring(6.3, 10, 4.8, 1.4) & ~box(7, 8, 12, 12)
        | ring(13.7, 10, 4.8, 1.4) & ~box(7, 8, 12, 12)
        | box(5, 9.3, 15, 10.7),
    )
    yield (
        "UNCHAIN",
        (ring(5.3, 10, 4.4, 1.5) & (x < 7.5))
        | (ring(14.7, 10, 4.4, 1.5) & (x > 12.5))
        | line((10, 3.5), (10, 6))
        | line((10, 14), (10, 16.5)),
    )
    yield (
        "VISIBILITY",
        (
            polygon(
                (0.8, 10),
                (3.5, 7),
                (7, 5),
                (13, 5),
                (16.5, 7),
                (19.2, 10),
                (16.5, 13),
                (13, 15),
                (7, 15),
                (3.5, 13),
            )
            & ~circle(10, 10, 4.1)
        )
        | circle(10, 10, 2.55),
    )
    yield (
        "SPEAKER",
        polygon((1.5, 7.1), (5, 7.1), (10.5, 2.8), (10.5, 17.2), (5, 12.9), (1.5, 12.9))
        | (
            (ring(8.5, 10, 6.2, 1.45) | ring(8.5, 10, 9.6, 1.5)) & (x > 12) & (abs(y - 10) * 0.57 < x - 8.5)
        ),
    )
    yield (
        "STOPWATCH",
        ring(10, 11.3, 6.9, 1.6)
        | box(7.7, 1.0, 12.3, 2.8)
        | box(9.25, 2.3, 10.75, 5.4)
        | line((14.5, 6.5), (16.9, 4.1), w=1.6)
        | line((10.0, 7.7), (10.0, 11.5), (12.4, 13.0), w=1.4),
    )
    yield (
        "STOPWATCH_ON",
        circle(10, 11.3, 7) & ~line((10.0, 6.9), (10.0, 11.5), (12.6, 13.5), w=1.55)
        | box(7.4, 1.0, 12.6, 2.8)
        | box(9.25, 2.3, 10.75, 5.4)
        | line((14.5, 6.5), (16.9, 4.1), w=1.6),
    )
    yield (
        "LOCK",
        ((ring(10, 7, 5.0, 1.95) & (y < 9)) | box(3.3, 8.3, 16.7, 18))
        & ~(circle(10, 12.0, 1.5) | box(9.3, 12.0, 10.7, 15.4)),
    )
    yield (
        "FILM",
        (
            box(2.0, 2.0, 18.0, 18.0)
            & ~box(5.5, 4.0, 14.5, 16.0)
            & ~(((x < 4.9) | (x > 15.1)) & ((x > 3.0) & (x < 17.0)) & ((y % 3.5) < 1.8))
        ),
    )
    yield (
        "MOTION",
        ring(12.0, 8, 6.0, 1.25)
        | ((ring(9.8, 10.4, 6.4, 1.4) | ring(7.5, 12.6, 6.1, 1.5)) & ~circle(12.0, 8, 6.9) & (y > x - 3.0)),
    )
    yield "LABEL", polygon((2, 2), (10, 2), (18.5, 10.5), (10.5, 18.5), (2, 10)) & ~circle(6, 6, 1.85)
    yield (
        "CUBE",
        line((10, 1.7), (17.5, 5.9), (17.5, 14.5), (10, 18.5), (2.5, 14.5), (2.5, 5.9), (10, 1.7), w=1.5)
        | line((2.5, 6.0), (10, 10.3), (17.5, 6.0))
        | line((10, 10.3), (10, 18.5)),
    )
    yield (
        "ERASE",
        polygon((2, 11), (12, 1), (19, 8), (9, 18), (6, 18))
        & ~polygon((4, 11), (7, 8), (12.2, 13.2), (9, 16.4), (7.3, 16.4)),
    )
    yield "STAMP", box(3, 12, 17, 15.5) | box(2, 16.5, 18, 18) | circle(10, 5, 3.6) | box(8, 6, 12, 13)
    yield "PLAY", polygon((4, 3), (16.8, 10), (4, 17))
    yield "PLAY_HEAD", polygon((2, 1), (18, 1), (18, 10), (10, 18), (2, 10))
    yield "NULL", edges
    yield (
        "STAGGER",
        line((10, 2.4), (2.5, 10), (10, 17.6), w=1) | line((17.5, 2.4), (10, 10), (17.5, 17.6), w=1),
    )
    # The graph and handles reuse the same normalized ease-in/out curve as the dock.
    t = np.linspace(0, 1, 26)
    bezier = line(*zip(2.5 + t * 15, 17.5 - 15 * (3 * t**2 - 2 * t**3)), w=1.3)
    yield (
        "EASE",
        bezier
        | line((2, 17.5), (8, 17.5), w=0.92)
        | line((12, 2.5), (18, 2.5), w=0.92)
        | circle(8, 17.5, 1.14)
        | circle(12, 2.5, 1.14),
    )
    yield (
        "GRAPH",
        line((1.8, 1.8), (1.8, 18.2), (18.5, 18.2), w=1.4)
        | (line(*zip(4 + t * 14, 14 - 10 * np.exp(-(((t - 0.52) * 3.8) ** 2))), w=1.7))
        | circle(11.2, 4.0, 1.8),
    )
    yield (
        "COLUMNS",
        box(1.5, 4, 18.5, 6.2)
        | box(1.5, 9, 10, 11.2)
        | box(1.5, 14, 6.2, 16.2)
        | polygon((10.5, 14), (15.6, 9), (15.6, 12.8), (19, 12.8), (19, 15.2), (15.6, 15.2), (15.6, 19)),
    )
    yield "SEARCH", ring(8, 8, 6.4, 1.55) | line((12.1, 12.1), (18, 18), w=1.92)
    yield "REVEAL", edges | ring(10, 10, 4.0, 1.5)
    yield (
        "KEYS",
        (abs(x - 10) + abs(y - 10) < 5.45)
        | ((abs(x - 3) + abs(y - 10) < 3.4) & (x < 4.1))
        | ((abs(x - 17) + abs(y - 10) < 3.4) & (x > 15.9))
        | box(3, 9.3, 17, 10.7),
    )
    for title, sign in (("OUT", False), ("IN", True)):
        yield (
            "ZOOM_" + title,
            ring(8.3, 8.3, 7, 1.55)
            | line((13.1, 13.1), (18.5, 18.5), w=1.96)
            | box(4.6, 7.57, 12, 9.03)
            | (box(7.57, 4.6, 9.03, 12) & sign),
        )
    yield "ADD", box(9, 3, 11, 17) | box(3, 9, 17, 11)
    yield "REMOVE", box(3, 9, 17, 11)
    yield "CLOSE", line((4, 4), (16, 16), w=1.9) | line((4, 16), (16, 4), w=1.9)
    yield (
        "TRASH",
        (
            box(4, 6.5, 16, 18.8)
            & ~(box(6.7, 8, 8.05, 17) | box(9.32, 8, 10.68, 17) | box(11.95, 8, 13.3, 17))
        )
        | box(2, 3.2, 18, 5.2)
        | box(7, 1.3, 13, 4),
    )
    yield "FILTER", polygon((1, 3), (19, 3), (11.6, 11), (11.6, 17.7), (8.4, 16.2), (8.4, 11))
    yield "FULL", edges | (box(5, 5, 15, 15) & ~box(6.3, 6.3, 13.7, 13.7))
    yield (
        "FOLDER",
        polygon((1, 4), (8.6, 4), (10.4, 6), (19, 6), (19, 17), (1, 17)) & ~box(1.2, 7.2, 18.8, 8.7),
    )
    yield (
        "IMPORT",
        line((2, 12), (2, 17.4), (18, 17.4), (18, 12), w=1.7)
        | polygon((9, 1.7), (11, 1.7), (11, 9.8), (15.6, 9.8), (10, 15.2), (4.4, 9.8), (9, 9.8)),
    )
    yield (
        "SPLIT",
        (box(1, 3.8, 19, 16.2) & ~(box(2.5, 5.3, 17.5, 14.7) | box(7, 0, 13, 20)))
        | box(9.2, 1.5, 10.8, 18.5),
    )
    yield "MATERIAL", ring(10, 10, 8.2, 1.35) | (circle(10, 10, 7.2) & ((x < 10) ^ (y < 10)))
    yield (
        "COMP",
        (
            box(1, 3, 19, 17)
            & ~box(4.75, 4.5, 15.25, 15.5)
            & ~(
                ((x < 4) | (x > 16))
                & (x > 2)
                & (x < 18)
                & (y > 3.5)
                & (y < 16.5)
                & ((y - 4.1) % 3.5 < 1.75)
            )
        )
        | circle(10, 8.5, 2.65)
        | polygon((6, 14.8), (10, 10), (14, 14.8)),
    )
    yield "SOLID", (box(2, 2, 18, 18) & ~box(3.6, 3.6, 16.4, 16.4)) | box(5.5, 5.5, 14.5, 14.5)
    yield (
        "STILL",
        (box(1.2, 2.6, 18.8, 17.4) & ~box(2.6, 4, 17.4, 16))
        | circle(6.4, 7.8, 1.8)
        | polygon((3.6, 14.8), (8, 10.4), (9.8, 12.2), (13, 8.2), (16.5, 14.8)),
    )
    yield (
        "CHECKER",
        (box(1.4, 3, 18.6, 17) & ~box(2.6, 4.2, 17.4, 15.8))
        | (box(2.6, 4.2, 17.4, 15.8) & (((x - 2.6) // 3.7 + (y - 4.2) // 3.8667) % 2 == 0)),
    )
    yield (
        "STILL_CAMERA",
        (box(1, 5, 19, 17) | polygon((5, 5.5), (7, 2.8), (13, 2.8), (15, 5.5)))
        & ~ring(10, 10.9, 4.65, 1.6),
    )
    yield "PLAY_NEXT", polygon((2.5, 3.3), (13.1, 10), (2.5, 16.7)) | box(14.5, 3.5, 16.6, 16.5)
    yield "PLAY_PREV", polygon((17.5, 3.3), (6.9, 10), (17.5, 16.7)) | box(3.4, 3.5, 5.5, 16.5)
    yield "END", polygon((7.4, 3.1), (18.8, 10), (7.4, 16.9)) | box(2.4, 3.4, 4.5, 16.6)
    yield "BEGIN", polygon((12.6, 3.1), (1.2, 10), (12.6, 16.9)) | box(15.5, 3.4, 17.6, 16.6)
    yield "PAUSE", box(4, 3, 8.3, 17) | box(11.7, 3, 16, 17)
    yield (
        "SUN",
        ring(10, 10, 5.1, 1.6)
        | ((circle(10, 10, 9.2) & ~circle(10, 10, 6.2)) & (np.minimum(abs(x - 10), abs(y - 10)) < 0.84))
        | ((circle(10, 10, 9.2) & ~circle(10, 10, 6.2)) & (abs(abs(x - 10) - abs(y - 10)) < 1.2)),
    )
    yield (
        "LIGHT",
        polygon((3, 5.5), (9, 5.5), (15, 2.5), (15, 17.5), (9, 14.5), (3, 14.5))
        | box(1, 6, 2.2, 14)
        | box(16.5, 4, 18.5, 16),
    )
    yield (
        "CONTROLS",
        (
            box(1.6, 3.4, 18.4, 5.1)
            | box(1.6, 9.15, 18.4, 10.85)
            | box(1.6, 14.9, 18.4, 16.6)
            | circle(7, 4.25, 2.8)
            | circle(13, 10, 2.8)
            | circle(7, 15.75, 2.8)
        )
        & ~(circle(7, 4.25, 1.2) | circle(13, 10, 1.2) | circle(7, 15.75, 1.2)),
    )
    yield "CROSS", ring(10, 10, 6.3, 1.5) | box(9.25, 1, 10.75, 19) | box(1, 9.25, 19, 10.75)
    yield (
        "SHAPE",
        box(2, 2, 6, 6)
        | box(14, 2, 18, 6)
        | box(2, 14, 6, 18)
        | box(14, 14, 18, 18)
        | (box(3.2, 3.2, 16.8, 16.8) & ~box(4.8, 4.8, 15.2, 15.2)),
    )
    yield (
        "NODES",
        box(1, 3, 9, 8)
        | box(11, 12, 19, 17)
        | line((9, 5.5), (14.8, 5.5), (14.8, 12))
        | line((5.2, 8), (5.2, 14.5), (11, 14.5)),
    )

    yield (
        "EYEDROPPER",
        (
            line((10.8, 6.3), (3, 14), (2, 18), (5.9, 16.9), (13.7, 9.1), w=1.37)
            | line((8.2, 4.6), (15.6, 12), w=1.92)
            | line((12.4, 7.5), (16.4, 3.5), w=5.3)
            | line((4.5, 15.6), (7.4, 12.7), w=2.9)
        ),
    )


def raster(np, scale):
    """Integrate symbol coverage at the window's actual icon sizes.

    Averaging the area of each pixel preserves holes and one-pixel strokes.
    A separate 2px gutter keeps coloured neighbours out of filtered edges.
    """
    sizes = sorted(
        {
            36,
            *(
                round(scale * s * 27 / 24)
                for s in (10.5, 11, 11.5, 12, 12.5, 13, 13.5, 14, 15, 16, 16.5, 18, 20, 22)
            ),
        }
    )
    symbols = list(shapes(np))
    top = 540
    width = 432
    layouts = []
    for n in sizes:
        cols = width // (n + 2)
        grid = np.linspace(0, 144, n + 1, dtype=np.float32)
        base = grid.astype(np.int32)
        layouts.append((top, cols, n, base, np.minimum(base + 1, 144), grid - base.astype(np.float32)))
        top += ((len(symbols) + cols - 1) // cols) * (n + 2)
    mask = np.zeros((top - 540, width), dtype=np.float32)
    tiles = {}
    for i, (symbol, bits) in enumerate(symbols):
        sums = np.pad(bits.cumsum(0, dtype=np.float32).cumsum(1), ((1, 0), (1, 0)))
        for y0, cols, n, lo, hi, f in layouts:
            u = lo[None, :]
            v = lo[:, None]
            r = hi[None, :]
            b = hi[:, None]
            a0 = sums[v, u]
            a1 = sums[b, u]
            above = a0 + f * (sums[v, r] - a0)
            below = a1 + f * (sums[b, r] - a1)
            table = above + f[:, None] * (below - above)
            coverage = (table[1:, 1:] - table[1:, :-1]) - (table[:-1, 1:] - table[:-1, :-1])
            x = 1 + i % cols * (n + 2)
            y = y0 + 1 + i // cols * (n + 2)
            mask[y - 540 : y - 540 + n, x : x + n] = coverage * (n / 144) ** 2
            key = "UI_" + symbol
            tiles[key, n] = (x / width, y / top, (x + n) / width, (y + n) / top)
            if n == 36:
                tiles[key] = tiles[key, n]
    return mask.clip(0, 1), tiles, sizes
