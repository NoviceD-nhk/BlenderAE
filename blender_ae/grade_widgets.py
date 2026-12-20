# SPDX-License-Identifier: GPL-3.0-or-later
"""Direct manipulation of the real grade controls in a scrolled inspector."""

from colorsys import hsv_to_rgb, rgb_to_hsv
from math import atan2, cos, hypot, sin, tau

from . import animation
from . import canvas as ui
from .curve_editor import clipped

ZONES = ("阴影", "中间调", "高光")
CREATIVE = (("阴影色调", "阴影色调", None), ("高光色调", "高光色调", None))
WHEELS = tuple((name, name + "色彩", name + "亮度") for name in ZONES)


def hue_xy(rgb):
    a = (rgb_to_hsv(*rgb[:3])[0] + 1 / 12) * tau
    radius = min(1, max(rgb[:3]) - min(rgb[:3]))
    return cos(a) * radius, -sin(a) * radius


def tint(x, y):
    angle = (atan2(-y, x) / tau - 1 / 12) % 1
    radius = min(1, hypot(x, y))
    return tuple(0.5 + radius * (k - 0.5) for k in hsv_to_rgb(angle, 1.0, 1.0))


def clip_fraction(w, start, end):
    return tuple(x + (y - x) * w for x, y in zip(start, end))


def tri(c, *vertices):
    """Clip the color fan to the scrolling area before submitting it."""
    for y, sign in ((c.top, 1), (c.bottom, -1)):
        if not vertices:
            return
        prev = vertices[-1]
        inside = (prev[1] - y) * sign >= 0
        result = []
        for p in vertices:
            show = (p[1] - y) * sign >= 0
            if show != inside:
                result.append(clip_fraction((y - prev[1]) / (p[1] - prev[1]), prev, p))
            if show:
                result.append(p)
            prev, inside = p, show
        vertices = result
    for i in range(2, len(vertices)):
        for x, y, r, g, b in (vertices[0], vertices[i - 1], vertices[i]):
            c.vertices.append((x * c.scale, c.px_height - y * c.scale))
            c.colors.append((r, g, b, 1))


def disc(c, cx, cy, radius, rgb, active):
    center = (cx, cy, 0.37, 0.37, 0.37)
    prev = shade = None
    for i in range(49):
        a = i * tau / 48
        x, y = cos(a), -sin(a)
        rgb3 = hsv_to_rgb((i / 48 - 1 / 12) % 1, 0.86, 0.96)
        point = (cx + x * radius, cy + y * radius, *rgb3)
        inner = (cx + x * (radius - 2), cy + y * (radius - 2), *(0.12 + k * 0.61 for k in rgb3))
        if prev:
            tri(c, center, shade, inner)
            tri(c, shade, inner, prev)
            tri(c, inner, prev, point)
        prev, shade = point, inner
    clipped(c, cx - radius, cy, cx + radius, cy, "23232378", 0.7)
    clipped(c, cx, cy - radius, cx, cy + radius, "23232378", 0.7)
    dx, dy = hue_xy(rgb)
    px, py = cx + dx * radius, cy + dy * radius
    if c.top + 4 <= py <= c.bottom - 4:
        c.dot(px, py, 4, "101010")
        c.dot(px, py, 3, ui.BLUE if active else "eeeeee")
        c.dot(px, py, 1.8, "323232")


def panel(c, row, n, y, w, controls, section):
    from . import grade_hsl

    if section == "基本校正" and "色温" in n.inputs and "色调" in n.inputs:
        if y >= c.top and y + 18 < c.bottom:
            c.label(30, y + 9, "白平衡", ui.TEXT, 10.2, w - 126)
            c.btn(
                w - 98,
                y,
                83,
                18,
                "取中性灰",
                "sample_color",
                row.name,
                "lm:" + n["bae_fx"] + ":white",
                icon="UI_EYEDROPPER",
                size=9.7,
                bg=None,
            )
        return y + 20
    if section == grade_hsl.KEY:
        return grade_hsl.panel(c, row, n, y, w)
    options = {"色轮与匹配": WHEELS, "创意": CREATIVE}
    if section == grade_hsl.CORRECTION and grade_hsl.MODE in n.inputs:
        options[section] = (
            grade_hsl.WHEELS if n.inputs[grade_hsl.MODE].default_value == 2 else grade_hsl.WHEELS[1:2]
        )
    if section not in options:
        return y
    rings = options[section]
    fields = {ch.label: (tag, ch) for tag, ch in controls if not ch.added and ch.section == section}
    cell = (w - 26) / len(rings)
    radius = min(55, (cell - (27 if len(rings) == 3 else 12)) * 0.5)
    if radius < 12:
        return y
    cy = y + radius + 8
    end = cy + radius + 26
    if y >= c.bottom or end < c.top:
        return end
    for j, (title, label, brightness) in enumerate(rings):
        x = 15 + j * cell
        cx = x + cell / 2 + (5 if brightness else 0)
        if label not in fields:
            continue
        tag, ch = fields[label]
        cmd = ("grade_wheel", row.name, tag, cx, cy, radius)
        usable = not ch.drivers()
        disc(c, cx, cy, radius, ch.values(), c.hover == cmd)
        if usable:
            c.hit(cx - radius, cy - radius, radius * 2, radius * 2, *cmd)
        if brightness and brightness in fields:
            key, light = fields[brightness]
            slider = ("grade_light", row.name, key, x + 6, cy, radius)
            for k in range(32):
                v = round(226 - 194 * k / 31)
                c.rect(x + 4, cy + radius * (k / 16 - 1), 4, radius / 16 + 0.2, f"{v:02x}" * 3)
            val = light.values()[0]
            bar = cy - val * 0.01 * radius
            c.rect(x + 1, bar - 1.75, 10, 3.5, "171717")
            c.rect(x + 2, bar - 1, 8, 2, ui.BLUE if c.hover == slider else "eeeeee")
            if not light.drivers():
                c.hit(x, cy - radius - 3, 12, 2 * radius + 6, *slider)
        if c.top + 6 < cy + radius + 12 < c.bottom - 6:
            c.label(x + cell / 2, cy + radius + 12, title, ui.DIM, 9.5, cell - 2, "CENTER")
    return end


class Edit:
    """Defer key insertion until release. Escape restores the exact prior color."""

    def __init__(self, ctx, cmd, x, y, double):
        self.scene = ctx.scene
        self.frame = self.scene.frame_current_final
        kind, self.uid, self.tag, cx, cy, self.r = cmd
        self.ch = animation.resolve(self.scene.bae.layers[self.uid], self.tag)
        self.old = self.ch.values()
        self.light = kind == "grade_light"
        self.double = double
        self.x = (x - cx) / self.r
        self.y = (y - cy) / self.r
        if double:
            self.x = self.y = 0.0
        self.write()

    def write(self):
        values = [max(-100, min(100, -self.y * 100))] if self.light else tint(self.x, self.y)
        for i, v in enumerate(values):
            self.ch.set(i, v)

    def move(self, ctx, event, dx, dy):
        from . import layer_stack

        self.double = False
        factor = (0.1 if event.shift else 1) / self.r
        self.x += dx * factor
        self.y += dy * factor
        self.write()
        layer_stack.interactive(ctx, self.scene.bae.layers[self.uid])

    def cancel(self):
        for i, v in zip(self.ch.indices, self.old):
            self.ch.set(i, v)

    def finish(self):
        if self.old == self.ch.values():
            return False
        for i in {fc.array_index for fc in self.ch.fcurves()}:
            self.ch.insert(self.frame, i)
        return True


def white_balance(n, rgb, frame):
    from . import grade_hsl

    temp = n.inputs["色温"].default_value * 0.005
    tint = n.inputs["色调"].default_value * 0.004
    gains = (1 + temp + tint, 1 - tint, 1 - temp + tint)
    r, g, b = [max(1e-6, c / weight) for c, weight in zip(rgb[:3], gains)]
    if max(r, g, b) < 0.0001:
        ui.status["text"] = "这个位置太暗，请选择有细节的中性区域"
        return
    # Find the common gray attainable with the two public balance controls.
    common = 4 / (1 / r + 2 / g + 1 / b)
    grade_hsl.apply(
        n, {"色温": (common / r - common / b) * 100, "色调": (1 - common / g) * 250}, frame, True
    )
