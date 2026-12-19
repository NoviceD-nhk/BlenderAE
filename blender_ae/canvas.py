# SPDX-License-Identifier: GPL-3.0-or-later
"""A small GPU canvas with hit rectangles in the same logical units as drawing."""

from functools import lru_cache
from math import cos, hypot, sin, tau

import blf
import gpu
from gpu_extras.batch import batch_for_shader

from . import icons

# Native Blender 5.3 dark theme in display-referred colors.
BG = "181818"
PANEL = "303030"
TOP = "282828"
FIELD = "1d1d1d"
BORDER = "161616"
LINE = "545454"
CARD = "3d3d3d"
TEXT = "e6e6e6"
DIM = "bcbcbc"
QUIET = "929292"
BLUE = "91baff"
ACCENT = "4772b3"
PICK = "4772b3"
FOCUS = "334d80"
KEY = "e4e4e4"
GOLD = "ffaf29"
HOVER = "686868"
OBJECT = "e19658"
DATA = "65c9ae"
MODIFIER = "8faeff"
SHADING = "e58f98"
hover = {}
FONT = 0
FONT_PATH = ""
SHADER = None
views = {}
status = {}
key_selection = set()
drag = {}
typing = {}


def init_font():
    # Font 0 is Blender's own UI font with its native CJK fallback.
    text_width.cache_clear()


def shutdown():
    global SHADER
    icons.shutdown()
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


class Canvas:
    def __init__(self, ctx, role):
        self.role = role
        self.id = ctx.area.as_pointer()
        self.scale = min(3, max(0.8, ctx.preferences.system.ui_scale))
        self.hover = hover.get(self.id, ())
        self.glyphs = []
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

    def polygon(self, coords, color):
        points = [(x * self.scale, self.px_height - y * self.scale) for x, y in coords]
        col = rgba(color)
        for i in range(2, len(points)):
            self.vertices.extend((points[0], points[i - 1], points[i]))
            self.colors.extend((col, col, col))

    def line(self, x, y, r, b, color, weight=1):
        length = hypot(r - x, b - y)
        if length:
            dy = (r - x) * weight / (2 * length)
            dx = (y - b) * weight / (2 * length)
            self.polygon(((x + dx, y + dy), (x - dx, y - dy), (r - dx, b - dy), (r + dx, b + dy)), color)

    def stroke(self, x, y, w, h, color, thick=1):
        self.rect(x, y, w, thick, color)
        self.rect(x, y + h - thick, w, thick, color)
        self.rect(x, y, thick, h, color)
        self.rect(x + w - thick, y, thick, h, color)

    def dot(self, x, y, r, col):
        self.polygon([(x + r * cos(i * tau / 16), y + r * sin(i * tau / 16)) for i in range(16)], col)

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

    def sample(self, x, y, name):
        if y - 7 < self.top or y + 7 > self.bottom:
            return
        a, b = round((x - 11) * self.scale), round(self.px_height - (y - 7) * self.scale)
        self.rounded(x - 12, y - 8, 24, 16, FIELD, 2)
        self.glyphs.append(
            ("sample_" + name, a, b, a + round(22 * self.scale), b - round(14 * self.scale), rgba("ffffff"))
        )

    def arrow(self, x, y, down, col=TEXT):
        self.icon(x, y, "DOWNARROW_HLT" if down else "RIGHTARROW", col, 14)

    def eye(self, x, y, shown, bg):
        self.icon(x, y, "HIDE_OFF" if shown else "HIDE_ON", TEXT if shown else QUIET, 14)

    def stopwatch(self, x, y, on, bg):
        self.icon(x, y, "TIME", BLUE if on else DIM, 14)

    def lock(self, x, y, enabled, bg):
        self.icon(x, y, "LOCKED" if enabled else "UNLOCKED", GOLD if enabled else DIM, 14)

    def iconbtn(self, x, y, w, h, name, *cmd, col=TEXT, bg=None, size=15):
        if bg or self.hover == cmd:
            self.rounded(x, y, w, h, HOVER if self.hover == cmd else bg, 3)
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
            (round(left), round(self.px_height - y * self.scale - px * 0.355), text, px, rgba(col))
        )

    def btn(self, x, y, w, h, text, *cmd, col=TEXT, bg=LINE, size=10.5, icon=None, icon_col=None):
        if bg or self.hover == cmd:
            self.rounded(x, y, w, h, HOVER if self.hover == cmd else bg, 3.4)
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
            self.rounded(x + 0.5, y, 5, h, "1b1b1b66", 2.5)
            self.rounded(x + 0.5, v, 5, length, "767676", 2.5)
            self.hit(x - 4, v, 12, length, "scroll", h - length, maximum)

    def finish(self):
        global SHADER
        if SHADER is None:
            SHADER = gpu.shader.from_builtin("SMOOTH_COLOR")
        old = gpu.state.blend_get()
        try:
            gpu.state.blend_set("ALPHA")
            if self.vertices:
                batch = batch_for_shader(SHADER, "TRIS", {"pos": self.vertices, "color": self.colors})
                batch.draw(SHADER)
            icons.draw(self.glyphs)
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
        if self.role != "POINTS":
            views[self.id] = self
