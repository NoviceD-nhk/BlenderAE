# SPDX-License-Identifier: GPL-3.0-or-later
"""A small GPU canvas with hit rectangles in the same logical units as drawing."""

import os
from functools import lru_cache
from math import cos, hypot, sin, tau
from pathlib import Path

import blf
import gpu
from gpu_extras.batch import batch_for_shader

BG = "232426"
PANEL = "2b2c2f"
TOP = "303134"
FIELD = "1c1d20"
BORDER = "161719"
LINE = "3f4145"
TEXT = "e0e1e4"
DIM = "a6abb2"
QUIET = "727984"
BLUE = "62b7ff"
ACCENT = "2b91ec"
PICK = "434c5a"
FOCUS = "424e60"
KEY = "95cdfa"
GOLD = "f4bf62"
FONT = 0
FONT_PATH = ""
SHADER = None
views = {}
status = {}
key_selection = set()
drag = {}
typing = {}


def init_font():
    global FONT, FONT_PATH
    candidates = (
        os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts/msyh.ttc"),
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    )
    for path in candidates:
        if Path(path).is_file():
            font = blf.load(path)
            if font >= 0:
                FONT, FONT_PATH = font, path
                break


def shutdown():
    global FONT, FONT_PATH, SHADER
    if FONT_PATH:
        blf.unload(FONT_PATH)
    FONT, FONT_PATH, SHADER = 0, "", None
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
        self.scale = min(2, max(0.94, ctx.preferences.system.ui_scale * 0.79))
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

    def arrow(self, x, y, down, col=DIM):
        if down:
            self.polygon(((x - 4, y - 2), (x + 4, y - 2), (x, y + 3)), col)
        else:
            self.polygon(((x - 2, y - 4), (x - 2, y + 4), (x + 3, y)), col)

    def eye(self, x, y, shown, bg):
        color = TEXT if shown else QUIET
        self.polygon(
            (
                (x - 7, y),
                (x - 3, y - 3),
                (x, y - 4),
                (x + 3, y - 3),
                (x + 7, y),
                (x + 3, y + 3),
                (x, y + 4),
                (x - 3, y + 3),
            ),
            color,
        )
        self.dot(x, y, 2.8, bg)
        self.dot(x, y, 1.25, color)
        if not shown:
            self.line(x - 6, y - 5, x + 6, y + 5, bg, 2.7)
            self.line(x - 6, y - 5, x + 6, y + 5, color, 1)

    def stopwatch(self, x, y, on, bg):
        c = BLUE if on else DIM
        self.dot(x, y + 1, 5.2, c)
        self.dot(x, y + 1, 4, bg)
        self.rect(x - 2, y - 6.5, 4, 1.5, c)
        self.rect(x - 0.6, y - 5, 1.2, 1.7, c)
        self.line(x, y + 1, x + 2, y - 2, c, 1.3)
        self.line(x + 3, y - 3, x + 5, y - 5, c, 1.6)
        self.dot(x, y + 1, 1, c)

    def lock(self, x, y, enabled, bg):
        col = GOLD if enabled else QUIET
        self.dot(x, y - 2, 3.7, col)
        self.dot(x, y - 2, 2.3, bg)
        if not enabled:
            self.rect(x + 1.5, y - 2, 3, 2, bg)
        self.rect(x - 4.7, y - 0.5, 9.4, 6, col)
        self.rect(x - 0.6, y + 1, 1.2, 2.7, bg)

    def label(self, x, y, value, col=TEXT, size=11.4, limit=None, align="LEFT"):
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

    def btn(self, x, y, w, h, text, *cmd, col=TEXT, bg=LINE, size=11):
        if bg:
            self.rect(x, y, w, h, bg)
        self.label(x + w * 0.5, y + h * 0.48, text, col, size, w - 5, "CENTER")
        self.hit(x, y, w, h, *cmd)

    def scrollbar(self, x, y, h, value, maximum):
        self.max_scroll = max(0, maximum)
        if maximum > 0:
            length = max(18, h * h / (h + maximum))
            v = y + (h - length) * min(1, value / maximum)
            self.rect(x, y, 6, h, FIELD)
            self.rect(x, v, 6, length, "656a70")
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
        views[self.id] = self
