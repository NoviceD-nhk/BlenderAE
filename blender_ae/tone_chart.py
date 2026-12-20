# SPDX-License-Identifier: GPL-3.0-or-later
"""Levels and Curves widgets in the same scrolled effect list as their values."""

from math import log

import numpy as np

from . import canvas as ui
from . import tonality, tone_scope

COLORS = ("e3e3e3", "ed6b65", "83d988", "6aa6f8", "dadada")


def index(n):
    ch = n.inputs.get("通道")
    return max(0, min(4, int(ch.default_value) - 1)) if ch else 0


def drag(op, event, x, data):
    width, i, left, right = data
    delta = (x - op.last_x) / width * (0.1 if event.shift else 1)
    if i == 2:
        span = right - left
        if abs(span) > 0.00001:
            mid = 2 ** (-op.temp) + delta / span
            op.temp = max(0.1, min(10, -log(max(2**-10, mid), 2)))
    else:
        op.temp = max(0, min(1, op.temp + delta))
    return op.temp


def hist(c, n, x, y, w, h, counts, *, background=False):
    if counts is None:
        return
    i = index(n)
    multi = bool(n.get("bae_hist_colors", True))
    if multi:
        bands = counts[:3]
        colors = ("df5049", "5cc667", "5487eb")
    else:
        band = counts[i - 1] if i else counts[:3].sum(axis=0)
        bands = band[None, :]
        colors = (COLORS[i],)
    count = min(256, max(32, round(w * c.scale)))
    if count < 256:
        bands = np.add.reduceat(bands, np.linspace(0, 256, count, endpoint=False, dtype=int), axis=1)
    high = max(1, int(bands.max()))
    heights = (bands / high) ** 0.63 * (h - 3)
    # Draw tallest first so overlapping RGB bins remain distinguishable.
    alpha = ("4b" if background else "af") if multi else ("43" if background else "bb")
    for col, order in enumerate(np.argsort(-bands, axis=0).T):
        for j in order:
            height = heights[j, col]
            if not height:
                continue
            c.rect(x + w * col / count, y + h - height, w / count, height, colors[j] + alpha)


def chart(c, row, n, y, w):
    x = 30
    width = w - x - 23
    height = min(130, max(66, round(width * 0.37)))
    bottom = y + height + 19
    if width < 74:
        return y
    if y >= c.bottom or bottom + 47 < c.top:
        return bottom + 47
    counts, origin = tone_scope.histogram(row, n)
    c.label(x, y + 8, "直方图", ui.DIM, 9.9)
    if origin:
        c.label(x + 39, y + 8, origin, ui.QUIET, 9.5, width - 104)
    cmd = ("hist_channels", n["bae_fx"])
    mode = "彩色" if n.get("bae_hist_colors", True) else tonality.CHANNELS[index(n)]
    c.label(x + width, y + 8, mode, ui.BLUE if c.hover == cmd else ui.DIM, 9.8, 58, "RIGHT")
    y += 18
    c.rect(x - 1, y - 1, width + 2, height + 2, "131313")
    c.rect(x, y, width, height, "252525")
    for i in range(1, 4):
        c.rect(x + width * i / 4, y, 0.5, height, "3a3a3a")
        c.rect(x, y + height * i / 4, width, 0.5, "333333")
    hist(c, n, x, y, width, height, counts)
    if counts is None:
        c.label(x + width / 2, y + height / 2, "暂无采样", ui.QUIET, 10.5, width - 8, "CENTER")
    c.hit(x, y - 17, width, height + 17, *cmd)
    y += height
    c.gradient(x, y + 15, width, 9, (0, 0, 0, 1), (1, 1, 1, 1))
    c.stroke(x - 1, y + 14, width + 2, 11, "171717")
    ports = [n.inputs.get(tonality.PREFIX[index(n)] + name) for name in tonality.STOPS]
    if not all(ports):
        return bottom + 47
    left, right, gamma, low, high = [port.default_value for port in ports]
    values = (left, right, left + (right - left) * 0.5**gamma, low, high)
    for i in (2, 0, 1, 3, 4):
        pt = x + width * min(1, max(0, values[i]))
        sy = y + (1 if i < 3 else 25)
        tag = "fx:" + n["bae_fx"] + ":" + ports[i].identifier
        cmd = ("level_stop", row.name, tag, 0, width, i, left, right)
        active = c.hover[:3] == cmd[:3] or ui.drag.get("band") == tag
        outline = ui.BLUE if active else "999999"
        fill = ("141414", "f4f4f4", "888888", "141414", "f4f4f4")[i]
        if c.top <= sy and sy + 9 <= c.bottom:
            c.polygon(((pt, sy), (pt - 4.6, sy + 6), (pt + 4.6, sy + 6)), outline)
            c.rect(pt - 4.6, sy + 5, 9.2, 4, outline)
            c.polygon(((pt, sy + 1.6), (pt - 3.5, sy + 6.4), (pt + 3.5, sy + 6.4)), fill)
            c.rect(pt - 3.5, sy + 5.9, 7, 2.2, fill)
        c.hit(pt - 5, sy - 1, 10, 11, *cmd)
    return bottom + 47
