# SPDX-License-Identifier: GPL-3.0-or-later
"""A small GPU canvas with hit rectangles in the same logical units as drawing."""

from functools import lru_cache
from math import cos, hypot, sin, tau
from pathlib import Path

import blf
import gpu
from gpu_extras.batch import batch_for_shader

from . import icons, previews

# Flat panel chrome. Values are in display space, independent of scene exposure.
BG = "2d2d2d"
PANEL = "1e1e1e"
TOP = PANEL
FIELD = "101010"
BORDER = "0c0c0c"
LINE = "383838"
CARD = "333333"
TEXT = "c4c4c4"
DIM = "aaaaaa"
QUIET = "858585"
BLUE = "208ff3"
ACCENT = "287cc2"
PICK = "a2a2a2"
FOCUS = "515151"
KEY = "bdbdbd"
GOLD = "e0b770"
HOVER = "424242"
OBJECT = "b3b3b3"
DATA = "aca38d"
MODIFIER = "b2b2b2"
SHADING = "adaaa7"
hover = {}
active_panel = None
FONT = 0
FONT_PATH = ""
SHADER = None
views = {}
status = {}


class KeySelection(set):
    target = None

    def clear(self):
        super().clear()
        self.target = None


key_selection = KeySelection()
drag = {}
typing = {}


def init_font(*, reload=False):
    global FONT, FONT_PATH
    if reload and FONT_PATH:
        # Loading a .blend may discard custom BLF IDs without unloading Python.
        blf.unload(FONT_PATH)
        FONT, FONT_PATH = 0, ""
    # Load a system UI font without bundling it, or use Blender's CJK fallback.
    import os

    paths = (
        Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyhl.ttc",
        Path("/System/Library/Fonts/PingFang.ttc"),
        Path("/System/Library/Fonts/STHeiti Light.ttc"),
    )
    for path in paths:
        if FONT_PATH:
            break
        if not path.is_file():
            continue
        try:
            handle = blf.load(str(path))
            if handle > 0:
                FONT, FONT_PATH = handle, str(path)
        except (OSError, RuntimeError):
            pass
    text_width.cache_clear()


def shutdown():
    global SHADER, FONT, FONT_PATH, active_panel
    active_panel = None
    if FONT_PATH:
        blf.unload(FONT_PATH)
        FONT, FONT_PATH = 0, ""
    icons.shutdown()
    previews.shutdown()
    hover.clear()
    SHADER = None
    views.clear()
    key_selection.clear()
    drag.clear()
    typing.clear()
    status.clear()
    text_width.cache_clear()


@lru_cache(maxsize=256)
def rgba(h):
    s = bytes.fromhex(h)
    return tuple(n / 255 for n in s) + ((1.0,) if len(s) == 3 else ())


@lru_cache(maxsize=4096)
def text_width(text, size):
    blf.size(FONT, size)
    return blf.dimensions(FONT, text)[0]


def ellipsis(text, size, limit):
    if text_width(text, size) <= limit:
        return text
    if limit < size:
        return ""
    lo, hi = 0, len(text)
    while lo + 1 < hi:
        m = (lo + hi) // 2
        if text_width(text[:m] + "…", size) <= limit:
            lo = m
        else:
            hi = m
    return text[:lo] + "…"


def current(ctx):
    return views.get(ctx.area.as_pointer()) if ctx.area else None


def normals(points, closed):
    """One offset per corner so adjacent edges share the same AA fringe."""
    dirs = []
    n = len(points)
    for i, (x, y) in enumerate(points if closed else points[:-1]):
        u, v = points[(i + 1) % n]
        length = max(1.0e-8, hypot(u - x, v - y))
        dirs.append(((v - y) / length, (x - u) / length))
    if not closed:
        dirs = [dirs[0], *dirs, dirs[-1]]
    miter = []
    pairs = zip(dirs[-1:] + dirs[:-1], dirs) if closed else zip(dirs, dirs[1:])
    for (a, b), (c, d) in pairs:
        k = 1.0 / max(0.34, 1 + a * c + b * d)
        miter.append(((a + c) * k, (b + d) * k))
    return miter


def parallel(points, directions, width):
    return [(x + u * width, y + v * width) for (x, y), (u, v) in zip(points, directions)]


class Canvas:
    def __init__(self, ctx, role):
        self.role = role
        self.id = ctx.area.as_pointer()
        self.scale = min(3, max(0.8, ctx.preferences.system.ui_scale))
        self.hover = hover.get(self.id, ())
        self.glyphs = []
        self.cards = []
        self.image = None
        self.width = ctx.region.width / self.scale
        self.height = ctx.region.height / self.scale
        self.px_height = ctx.region.height
        self.hits = []
        self.vertices = []
        self.colors = []
        self.texts = []
        self.row_hits = []
        self.track = None
        self.max_scroll = 0
        self.top = 0
        self.bottom = self.height

    def coords(self, x, y):
        return x / self.scale, (self.px_height - y) / self.scale

    def find(self, x, y):
        for l, t, r, b, cmd in reversed(self.hits):
            if l <= x < r and t <= y < b:
                return cmd
        return ()

    def hit(self, x, y, w, h, *cmd):
        t, b = max(self.top, y), min(self.bottom, y + h)
        if w > 0 and b > t:
            self.hits.append((x, t, x + w, b, cmd))

    def rect(self, x, y, w, h, color):
        top = max(self.top, y)
        bottom = min(self.bottom, y + h)
        if w <= 0 or bottom <= top or x + w < 0 or x > self.width:
            return
        a = round(x * self.scale)
        b = round(self.px_height - top * self.scale)
        c = max(a + 1, round((x + w) * self.scale))
        d = min(b - 1, round(self.px_height - bottom * self.scale))
        self.vertices.extend(((a, b), (a, d), (c, d), (a, b), (c, d), (c, b)))
        self.colors.extend((rgba(color),) * 6)

    def gradient(self, x, y, w, h, left, right):
        top, bottom = max(self.top, y), min(self.bottom, y + h)
        if bottom <= top or w <= 0:
            return
        a, b = x * self.scale, self.px_height - top * self.scale
        c, d = (x + w) * self.scale, self.px_height - bottom * self.scale
        self.vertices.extend(((a, b), (a, d), (c, d), (a, b), (c, d), (c, b)))
        self.colors.extend((left, left, right, left, right, right))

    def band(self, inner, outer, col, edge, closed=False):
        colors = (col, col, edge, col, edge, edge)
        for i in range(0 if closed else 1, len(inner)):
            a, b, c, d = inner[i - 1], inner[i], outer[i], outer[i - 1]
            self.vertices.extend((a, b, c, a, c, d))
            self.colors.extend(colors)

    def polygon(self, coords, color):
        points = [(x * self.scale, self.px_height - y * self.scale) for x, y in coords]
        if len(points) < 3:
            return
        col = rgba(color)
        # The small arrows, grips, diamonds and circles are convex.
        normal = normals(points, True)
        area = sum(u * y - v * x for (x, y), (u, v) in zip(points, points[1:] + points[:1]))
        direction = -0.5 if area > 0 else 0.5
        inner = parallel(points, normal, -direction)
        outer = parallel(points, normal, direction)
        for i in range(2, len(points)):
            self.vertices.extend((inner[0], inner[i - 1], inner[i]))
            self.colors.extend((col, col, col))
        self.band(inner, outer, col, (*col[:3], 0.0), True)

    def polyline(self, coords, color, weight=1):
        points = [(x * self.scale, self.px_height - y * self.scale) for x, y in coords]
        if len(points) < 2 or weight <= 0:
            return
        dirs = normals(points, False)
        inner = max(0.0, (weight * self.scale - 1) * 0.5)
        half = inner + 1.0
        r, g, b, a = rgba(color)
        col = (r, g, b, a * min(1, weight * self.scale))
        edge = (r, g, b, 0.0)
        left = parallel(points, dirs, -inner)
        right = parallel(points, dirs, inner)
        if inner:
            self.band(left, right, col, col)
        self.band(left, parallel(points, dirs, -half), col, edge)
        self.band(right, parallel(points, dirs, half), col, edge)

    def line(self, x, y, r, b, color, weight=1):
        length = hypot(r - x, b - y)
        if not length or weight <= 0:
            return
        # One physical pixel of coverage at either edge, independent of UI zoom.
        dx, dy = (y - b) / length, (r - x) / length
        inner = max(0.0, (weight * self.scale - 1.0) * 0.5)
        outer = inner + 1.0
        red, green, blue, alpha = rgba(color)
        edge = (red, green, blue, 0.0)
        fill = (red, green, blue, alpha * min(1.0, weight * self.scale))

        def side(d):
            return (
                (x * self.scale + dx * d, self.px_height - y * self.scale - dy * d),
                (r * self.scale + dx * d, self.px_height - b * self.scale - dy * d),
            )

        a, u = side(-outer)
        ca = edge
        for width, cb in ((-inner, fill), (inner, fill), (outer, edge)):
            d, v = side(width)
            if d != a:
                self.vertices.extend((a, d, v, a, v, u))
                self.colors.extend((ca, cb, cb, ca, cb, ca))
            a, u, ca = d, v, cb

    def stroke(self, x, y, w, h, color, thick=1):
        self.rect(x, y, w, thick, color)
        self.rect(x, y + h - thick, w, thick, color)
        self.rect(x, y, thick, h, color)
        self.rect(x + w - thick, y, thick, h, color)

    def dot(self, x, y, r, col):
        count = 24 if r * self.scale > 7 else 16
        self.polygon(
            [(x + r * cos(i * tau / count), y + r * sin(i * tau / count)) for i in range(count)], col
        )

    def diamond(self, x, y, r, color):
        self.polygon(((x - r, y), (x, y - r), (x + r, y), (x, y + r)), color)

    def rounded(self, x, y, w, h, color, radius=3):
        if h <= 0 or w <= 0 or y >= self.bottom or y + h <= self.top:
            return
        # Scanline ends give subpixel rounded corners without an extra shader pass.
        r = min(radius, h / 2, w / 2)
        if r <= 0.6:
            self.rect(x, y, w, h, color)
            return
        count = max(1, round(r * self.scale))
        if h > 2 * r:
            self.rect(x, y + r, w, h - 2 * r, color)
        for i in range(count):
            d = r * (i + 0.5) / count
            inset = r - (r * r - (r - d) ** 2) ** 0.5
            self.rect(x + inset, y + i * r / count, w - 2 * inset, r / count, color)
            self.rect(x + inset, y + h - (i + 1) * r / count, w - 2 * inset, r / count, color)

    def icon(self, x, y, name, col=TEXT, size=15):
        if not name or y - size * 0.35 < self.top or y + size * 0.35 > self.bottom:
            return
        width = max(1, round(size * self.scale * 27 / 24))
        a = round(x * self.scale - width / 2)
        b = round(self.px_height - y * self.scale + width / 2)
        self.glyphs.append((name, a, b, a + width, b - width, rgba(col)))

    def swatch(self, x, y, key, frame=None, width=22):
        height = width * 9 / 16
        if y - height / 2 < self.top or y + height / 2 > self.bottom:
            return
        if width < 50:
            self.rect(x - width / 2 - 0.8, y - height / 2 - 0.8, width + 1.6, height + 1.6, FIELD)
        a = round((x - width / 2) * self.scale)
        b = round(self.px_height - (y - height / 2) * self.scale)
        self.cards.append((key, frame, a, b, a + round(width * self.scale), b - round(height * self.scale)))

    def sample(self, x, y, name):
        if y - 7 < self.top or y + 7 > self.bottom:
            return
        a, b = round((x - 11) * self.scale), round(self.px_height - (y - 7) * self.scale)
        self.rounded(x - 12, y - 8, 24, 16, FIELD, 2)
        self.glyphs.append(
            ("sample_" + name, a, b, a + round(22 * self.scale), b - round(14 * self.scale), rgba("ffffff"))
        )

    def checkbox(self, x, y, value, enabled=True):
        mark = BLUE if enabled else QUIET
        self.rect(x, y - 6, 12, 12, mark if value else FIELD)
        self.stroke(x, y - 6, 12, 12, mark if value else DIM if enabled else QUIET)
        if value:
            self.line(x + 2, y, x + 5, y + 3, "151515", 1.5)
            self.line(x + 5, y + 3, x + 10, y - 3, "151515", 1.5)

    def arrow(self, x, y, down, col=TEXT):
        if down:
            self.polygon(((x - 3.9, y - 2), (x + 3.9, y - 2), (x, y + 2.9)), col)
        else:
            self.polygon(((x - 1.9, y - 3.7), (x + 2.7, y), (x - 1.9, y + 3.7)), col)

    def menu(self, x, y, *cmd):
        col = TEXT if self.hover != cmd else "ffffff"
        for line in (-3, 0, 3):
            self.rect(x - 3.8, y + line, 7.6, 0.85, col)
        if cmd:
            self.hit(x - 8, y - 9, 16, 18, *cmd)

    def search(self, x, y, w, text, scope="search"):
        line = typing.get("line") if typing.get("area") == self.id and typing.get("cmd") == (scope,) else None
        self.rounded(x, y, w, 18, BLUE if line else "526a7f" if self.hover == (scope,) else "363636", 1.9)
        self.rounded(x + 0.8, y + 0.8, w - 1.6, 16.4, FIELD, 1.4)
        self.icon(x + 10, y + 9, "VIEWZOOM", DIM, 12)
        self.polygon(((x + 15, y + 10), (x + 21, y + 10), (x + 18, y + 13)), DIM)
        self.hit(x, y, w, 18, scope)
        if line:
            line.draw(self, x + 25, y + 8.5, max(0, w - 46))
        elif text:
            self.label(x + 25, y + 8.5, text, TEXT, 10.5, w - 45)
        if text:
            self.iconbtn(x + w - 19, y, 18, 18, "X", "clear", scope, col=DIM, size=11)

    def tab(self, x, y, w, name, active, *cmd):
        self.label(x + 1, y + 12, name, TEXT if active or self.hover == cmd else QUIET, 11.6, w - 3)
        if active:
            self.rect(x, y + 22.5, w, 1.55, TEXT)
        self.hit(x - 3, y, w + 6, 24, *cmd)

    def eye(self, x, y, shown, bg):
        self.icon(x, y, "UI_VISIBILITY" if shown else "HIDE_ON", TEXT if shown else QUIET, 13.5)

    def stopwatch(self, x, y, on, bg):
        self.icon(x, y, "UI_STOPWATCH_ON" if on else "UI_STOPWATCH", BLUE if on else DIM, 13.3)

    def lock(self, x, y, enabled, bg):
        self.icon(x, y, "LOCKED" if enabled else "UNLOCKED", GOLD if enabled else DIM, 14)

    def iconbtn(self, x, y, w, h, name, *cmd, col=TEXT, bg=None, size=15):
        if bg or self.hover == cmd:
            self.rect(x, y, w, h, HOVER if self.hover == cmd else bg)
        self.icon(x + w * 0.5, y + h * 0.5, name, col, size)
        self.hit(x, y, w, h, *cmd)

    def label(self, x, y, value, col=TEXT, size=10.8, limit=None, align="LEFT"):
        if y - size * 0.38 < self.top or y + size * 0.39 > self.bottom or not value:
            return
        text = str(value)
        px = max(9, round(size * self.scale))
        if limit is not None:
            text = ellipsis(text, px, limit * self.scale)
        left = x * self.scale
        if align != "LEFT":
            w = text_width(text, px)
            left -= w if align == "RIGHT" else w * 0.5
        self.texts.append(
            (
                round(left),
                round(self.px_height - y * self.scale - px * (0.32 if FONT else 0.355)),
                text,
                px,
                rgba(col),
            )
        )

    def btn(self, x, y, w, h, text, *cmd, col=TEXT, bg=LINE, size=10.5, icon=None, icon_col=None):
        if bg or self.hover == cmd:
            self.rect(x, y, w, h, HOVER if self.hover == cmd else bg)
        if icon:
            self.icon(x + 10, y + h * 0.5, icon, icon_col or col, 14)
            self.label(x + 20 + (w - 22) * 0.5, y + h * 0.5, text, col, size, w - 22, "CENTER")
        else:
            self.label(x + w * 0.5, y + h * 0.5, text, col, size, w - 5, "CENTER")
        self.hit(x, y, w, h, *cmd)

    def scrollbar(self, x, y, h, value, maximum):
        self.max_scroll = max(0, maximum)
        if maximum > 0:
            length = max(18, h * h / (h + maximum))
            v = y + (h - length) * min(1, value / maximum)
            self.rect(x + 0.5, y, 5, h, "1b1b1b66")
            self.rect(x + 1, v, 3.7, length, "707070")
            self.hit(x - 4, v, 12, length, "scroll", h - length, maximum)

    def finish(self):
        global SHADER
        if self.role not in {"POINTS", "TOOLS"} and self.id == active_panel:
            self.stroke(0, 0, self.width, self.height, BLUE, 1 / self.scale)
        if SHADER is None:
            SHADER = gpu.shader.from_builtin("SMOOTH_COLOR")
        old = gpu.state.blend_get()
        try:
            gpu.state.blend_set("ALPHA")
            if self.vertices:
                batch = batch_for_shader(SHADER, "TRIS", {"pos": self.vertices, "color": self.colors})
                batch.draw(SHADER)
            if self.image:
                from gpu_extras.presets import draw_texture_2d

                draw_texture_2d(*self.image)
                self.image = None
            icons.draw(self.glyphs)
            previews.draw(self.cards)
            size = None
            for x, y, t, sz, c in self.texts:
                if sz != size:
                    blf.size(FONT, sz)
                    size = sz
                blf.position(FONT, x, y, 0)
                blf.color(FONT, *c)
                blf.draw(FONT, t)
        finally:
            gpu.state.blend_set(old)
        self.vertices = []
        self.texts = []
        self.colors = []
        self.glyphs = []
        self.cards = []
        if self.role != "POINTS":
            views[self.id] = self
