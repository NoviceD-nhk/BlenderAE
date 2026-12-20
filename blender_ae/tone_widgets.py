# SPDX-License-Identifier: GPL-3.0-or-later
"""Hue dials and before/after channel bars in the effect inspector."""

from colorsys import hls_to_rgb
from functools import lru_cache
from math import atan2, cos, degrees, radians, sin, tau

from . import basic_color
from . import canvas as ui


def angle(x, y, cx, cy):
    return degrees(atan2(x - cx, cy - y))


def drag(op, event, x, y):
    widget, *data = op.widget
    if widget == "level_stop":
        from . import tone_chart

        return tone_chart.drag(op, event, x, data)
    if widget == "dial":
        a = angle(op.last_x, op.last_y, *data)
        b = angle(x, y, *data)
        delta = (b - a + 180) % 360 - 180
        op.temp += delta * (0.1 if event.shift else 1.0)
        if op.origin_angle < 0:
            return (op.temp + 180) % 360 - 180
        return op.temp % 360
    width, minimum, maximum = data
    op.temp += (x - op.last_x) * 360 / width * (0.1 if event.shift else 1.0)
    op.temp = min(maximum, max(minimum, op.temp))
    return op.temp


def wheel(c, r, tag, ch, y, w):
    size = 17
    cy, cx = y + 21, max(size + 20, w - 48)
    if cy - size - 1 >= c.top and cy + size + 1 < c.bottom:
        v = ch.values()[0]
        cmd = ("dial", r.name, tag, 0, cx, cy)
        col = ui.BLUE if c.hover == cmd else "b9b9b9"
        for i in range(36):
            a, b = tau * i / 36, tau * (i + 1) / 36
            xx, yy = sin(a), -cos(a)
            c.line(cx + size * xx, cy + size * yy, cx + size * sin(b), cy - size * cos(b), col, 1.0)
            if i % 3 == 0:
                d = 3.2 if i % 9 == 0 else 1.6
                c.line(cx + (size - d) * xx, cy + (size - d) * yy, cx + size * xx, cy + size * yy, col, 0.9)
        x2, y2 = cx + (size - 4) * sin(radians(v)), cy - (size - 4) * cos(radians(v))
        c.line(cx, cy, x2, y2, col, 1.5)
        c.dot(x2, y2, 1.9, col)
        c.dot(cx, cy, 1.65, ui.DIM)
        if not ch.drivers():
            c.hit(cx - 19, cy - 19, 38, 38, *cmd)
    return y + 42


def roll(x, offset):
    return x + abs(offset) * ((1.0 if offset > 0 else 0.0) - x)


@lru_cache(maxsize=128)
def bars(values, center, count):
    bands = values[3:-4]
    master = values[:3]
    colors = []
    for i in range(count + 1):
        base = (center - 180 + 360 * i / count) % 360
        h, s, l = master
        for j in range(6):
            a, b, c, left, mid1, mid2, right = bands[7 * j : 7 * j + 7]
            dist = (base - 60 * j + 180) % 360 - 180
            weight = max(
                0,
                min(
                    1, (dist - left) / max(0.0001, mid1 - left), (right - dist) / max(0.0001, right - mid2)
                ),
            )
            h += a * weight
            s += b * weight
            l += c * weight
        if values[-4]:
            changed = hls_to_rgb(values[-3] / 360, roll(0.5, values[-1] * 0.01), values[-2] * 0.01)
        else:
            changed = hls_to_rgb(
                ((base + h) % 360) / 360,
                roll(0.5, max(-1, min(1, l * 0.01))),
                roll(1.0, max(-1, min(1, s * 0.01))),
            )
        colors.append(((*hls_to_rgb(base / 360, 0.5, 1), 1.0), (*changed, 1.0)))
    return colors


def gradients(c, node, x, y, width):
    item = node.inputs

    def get(label):
        return item[label].default_value

    channel = get("通道控制") - 1
    band = basic_color.BANDS[channel - 1] if channel else None
    info = []
    try:
        for name in ("主", *basic_color.BANDS):
            info.extend(get(name + key) for key in ("色相", "饱和度", "亮度"))
            if name != "主":
                info.extend(get(name + key) for key in basic_color.LIMITS)
        info.extend(get(key) for key in ("彩色化", "着色色相", "着色饱和度", "着色亮度"))
    except KeyError:
        return
    count = 120
    colors = bars(tuple(info), 60 * (channel - 1) if channel else 180, count)
    for j, offset in enumerate((0, 23 if band else 12)):
        c.rect(x - 1, y + offset - 1, width + 2, 12, "101010")
        for i, (left, right) in enumerate(zip(colors, colors[1:])):
            c.gradient(x + width * i / count, y + offset, width / count, 10, left[j], right[j])


def scales(c, r, node, y, w):
    if w <= 114:
        return y
    x, width = 29, w - 45
    selected = node.inputs.get("通道控制")
    if not selected:
        return y
    channel = selected.default_value - 1
    extra = 38 if channel else 27
    if y < c.top - 40 or y > c.bottom:
        return y + extra
    gradients(c, node, x, y + 2, width)
    if channel and 0 < channel <= len(basic_color.BANDS) and y + 10 >= c.top and y + 25 <= c.bottom:
        name = basic_color.BANDS[channel - 1]
        stops = [node.inputs.get(name + suffix) for suffix in basic_color.LIMITS]
        if not all(stops):
            return y + extra
        bounds = [-180] + [port.default_value for port in stops] + [180]
        y0 = y + 18.5
        start, end = (x + width * (v / 360 + 0.5) for v in bounds[1:5:3])
        c.rect(start, y0 - 4, end - start, 8, "444444")
        a, b = (x + width * (v / 360 + 0.5) for v in bounds[2:4])
        c.rect(a, y0 - 4, b - a, 8, "676767")
        for i, port in enumerate(stops):
            px = x + width * (0.5 + port.default_value / 360)
            tag = "fx:" + node["bae_fx"] + ":" + port.identifier
            cmd = ("range_stop", r.name, tag, 0, width, bounds[i], bounds[i + 2])
            col = ui.BLUE if c.hover[:3] == cmd[:3] or ui.drag.get("band") == tag else "e5e5e5"
            if i in (1, 2):
                c.rect(px - 1, y0 - 5.8, 2.0, 11.6, col)
            else:
                c.polygon(((px - 4, y0 + 4.5), (px + 4, y0 + 4.5), (px, y0 - 4.5)), col)
            c.hit(px - 4.5, y0 - 6, 9.0, 12, *cmd)
    return y + extra
