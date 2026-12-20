# SPDX-License-Identifier: GPL-3.0-or-later
"""Lumetri selective curves. One native mapping per axis, before color wheels."""

from bisect import bisect_left
from colorsys import hsv_to_rgb, rgb_to_hsv

from . import canvas as ui
from . import channels, curve_files, tonality
from . import curve_motion as cm
from .curve_editor import Edit as RgbEdit
from .projector import describe, vector_mix

LABEL = "启用色相饱和度曲线"
ROTATE = 1 / 12
FOCUS = "bae_lumetri_selection"
NEUTRAL = [(0, 0.5), (1, 0.5)]


def build(g, color):
    t = g.t
    t["bae_lumetri"] = True
    g.option("通道", 1, tonality.CHANNELS[:4])
    strength = g.parameter("曲线强度", 1, 0, 1)
    describe(g, ("通道", "曲线强度"), section="RGB 曲线")
    rgb = g.make("RGBCurve", strength, color)
    rgb.name = tonality.MAPPING
    rgb.label = "RGB 曲线"
    rgb.mapping.initialize()
    rgb.mapping.clip_max_x = 256 / 255
    rgb.mapping.update()
    rgb.width = 255
    c = rgb.outputs[0]
    enabled = g.checkbox(LABEL, True)
    describe(g, LABEL, section=tonality.SECTION)
    h, s, v = g.split_color(c, "HSV")
    x = g.frac(g.add(h, ROTATE))
    inputs = (x, x, x, g.clip(channels.gray(g, c)), g.clip(s))
    outputs = []
    for index, source in enumerate(inputs, 5):
        node = g.make("FloatCurve", 1.0, source)
        node.label = tonality.SELECTIVE[index - 5]
        node.name = tonality.mapping_name(index)
        node.width = 230
        node.mapping.initialize()
        for p in node.mapping.curves[0].points:
            p.location.y = 0.5
            p.handle_type = "AUTO_CLAMPED"
        node.mapping.update()
        outputs.append(g.clip(node.outputs[0]))
    sat, shift, light, by_luma, by_sat = outputs
    factor = g.mul(g.mul(sat, by_luma), g.mul(by_sat, 8))
    new_h = g.frac(g.add(h, g.minus(shift, 0.5)))
    adjusted = g.colorize((new_h, g.clip(g.mul(s, factor)), g.mul(v, g.mul(light, 2))), "HSV")
    return vector_mix(g, enabled, c, adjusted)


def unit(value):
    return max(0.0, min(1.0, value))


def center(color, i):
    if i == 8:
        return unit(sum(x * y for x, y in zip(color, (0.2126, 0.7152, 0.0722))))
    h, s, v = rgb_to_hsv(*color[:3])
    return unit(s) if i == 9 else (h + ROTATE) % 1.0


def set_focus(n, i, j):
    n[FOCUS] = i
    n[cm.ACTIVE + str(i)] = j


def add_sample(n, i, color, frame):
    """Add guards without disturbing previous corrections at the new positions."""
    t = n.node_tree
    m, c = tonality.curve(t, i)
    u = center(color, i)
    radius = 1 / 16 if i in tonality.HUE_AXES else 0.09
    circular = i in tonality.HUE_AXES
    guards = [u - radius, u + radius]
    xs = [x % 1 if circular else unit(x) for x in guards] + [u]
    pairs = [(x, unit(m.evaluate(c, x))) for x in xs]
    if circular and (guards[0] < 0 or guards[1] > 1):
        # The two end handles represent the same hue.
        pairs[-1] = (min(1 - 3 * cm.EPS, max(3 * cm.EPS, u)), pairs[-1][1])
    for x, y in pairs:
        j = cm.insert(t, i, x, y, frame)
        c.points[j].handle_type = "AUTO_CLAMPED"
        m.update()
    set_focus(n, i, j)
    ui.key_selection.clear()
    cm.version(t)


def action(n, op, i, j, frame):
    t = n.node_tree
    m, c = tonality.curve(t, i)
    if op == "select_key":
        cm.keys(t, i, frame, toggle=True)
    elif op == "select_remove":
        if j <= 0 or j >= len(c.points) - 1:
            return False
        cm.remove(t, i, j)
        set_focus(n, i, j - 1)
    elif op == "select_reset":
        if next(cm.curves(t, i), None):
            cm.replace(t, i, [(p.location.x, 0.5) for p in c.points], "AUTO_CLAMPED", frame)
        else:
            cm.assign(t, i, NEUTRAL, "AUTO_CLAMPED")
        set_focus(n, i, 0)
    else:
        return False
    ui.key_selection.clear()
    return True


def swatch(index, x, y=0.5):
    if index == 8:
        return (x, x, x, 1.0)
    if index == 9:
        return (*hsv_to_rgb(0.98, x, 0.94), 1.0)
    return (*hsv_to_rgb((x - ROTATE + (y - 0.5 if index == 6 else 0)) % 1.0, 0.92, 0.98), 1.0)


def hex_color(rgb):
    return "".join(f"{int(255 * unit(x)):02x}" for x in rgb[:3])


def panel(c, row, n, y, w):
    from .curve_editor import clipped

    uid = n["bae_fx"]
    left = 32
    width = w - left - 18
    if width < 75:
        return y
    height = min(118, max(74, width * 0.395))
    t = n.node_tree
    for i, name in enumerate(tonality.SELECTIVE, 5):
        if not t.nodes.get(tonality.mapping_name(i)):
            continue
        base = y
        top = y + 22
        bottom = top + height
        y = bottom + 16
        if y < c.top or base >= c.bottom:
            continue
        m, curve = tonality.curve(t, i)
        cmd = ("tone_action", uid)
        if c.top <= base and base + 19 < c.bottom:
            armed = bool(next(cm.curves(t, i), None))
            c.iconbtn(
                8,
                base,
                18,
                18,
                "UI_STOPWATCH_ON" if armed else "UI_STOPWATCH",
                *cmd,
                "select_key",
                i,
                -1,
                col=ui.BLUE if armed else ui.DIM,
                size=13,
            )
            c.label(29, base + 9, name, ui.TEXT, 10.2, w - 97)
            c.iconbtn(
                w - 62,
                base,
                19,
                18,
                "UI_EYEDROPPER",
                "sample_color",
                row.name,
                "lm:" + uid + ":" + str(i),
                col=ui.TEXT,
                size=14,
            )
            c.btn(w - 41, base, 29, 18, "重置", *cmd, "select_reset", i, -1, bg=None, col=ui.BLUE, size=9.6)
        plot = ("select_plot", row.name, uid, i)
        c.rect(left - 1, top - 1, width + 2, height + 2, "101010")
        c.rect(left, top, width, height, "202020")
        for j in range(1, 8):
            c.rect(left + width * j / 8, top, 0.55, height, "393939")
        for j in range(1, 4):
            c.rect(left, top + height * j / 4, width, 0.7, "555555" if j == 2 else "393939")
        for j in range(24):
            c.gradient(
                left + width * j / 24,
                bottom + 3,
                width / 24 + 0.4,
                5,
                swatch(i, j / 24),
                swatch(i, (j + 1) / 24),
            )
        c.hit(left - 3, top - 3, width + 6, height + 6, *plot, -1, left, top, width, height)
        active = cm.active(n, i) if n.get(FOCUS) == i else -1
        if ui.drag.get("select_plot") == plot and active != -1:
            x, v = curve.points[active].location[:]
            at = left + width * x
            for j in range(48):
                col = swatch(i, x, 1 - j / 47)
                if i != 6:
                    col = tuple(
                        (value * (1 - j / 48) if i == 7 else value + (1 - value) * j / 48)
                        for value in col[:3]
                    )
                c.rect(at - 4, top + height * j / 48, 8, height / 48 + 0.5, hex_color(col))
        count = min(300, max(90, int(width))) if len(curve.points) > 2 or i in tonality.HUE_AXES else 2
        last = None
        for j in range(count + 1):
            u = j / count
            point = left + width * u, bottom - height * unit(m.evaluate(curve, u))
            if last:
                clipped(
                    c, *last, *point, hex_color(swatch(i, u)) if i in tonality.HUE_AXES else "c6c6c6", 1.6
                )
            last = point
        for j, p in enumerate(curve.points):
            x = left + width * p.location.x
            yy = bottom - height * unit(p.location.y)
            hot = c.hover[:5] == (*plot, j) or j == active
            if yy > c.top + 3 and yy < c.bottom - 3:
                c.dot(x, yy, 3.8, "121212")
                c.dot(x, yy, 3 if hot else 2.6, ui.BLUE if hot else "e8e8e8")
            c.hit(x - 5.5, yy - 5.5, 11, 11, *plot, j, left, top, width, height)
    return y


class Edit(RgbEdit):
    def __init__(self, ctx, cmd, x, y):
        _, self.uid, fx, i, j, left, top, self.width, self.height = cmd
        self.frame = ctx.scene.frame_current_final
        self.n = n = curve_files.effect(ctx, self.uid, fx)
        self.t = t = n.node_tree
        self.index = i
        self.original_active = cm.active(n, i)
        self.original_focus = n.get(FOCUS, -1)
        self.snapshot = cm.snapshot(t, i)
        self.new = self.changed = self.pencil = False
        self.x = unit((x - left) / self.width)
        self.y = unit(1 - (y - top) / self.height)
        ui.drag["select_plot"] = cmd[:4]
        if j < 0:
            xs = [p[0] for p in self.snapshot]
            near = min(range(len(xs)), key=lambda k: abs(xs[k] - self.x))
            if abs(xs[near] - self.x) < 0.5 / self.width:
                j = near
                cm.move(t, i, j, self.x, self.y)
            else:
                j = bisect_left(xs, self.x)
                self.new = True
                m, c = tonality.curve(t, i)
                c.points.new(self.x, self.y).handle_type = "AUTO_CLAMPED"
                m.update()
                cm.version(t)
            self.changed = True
        else:
            self.x, self.y = self.snapshot[j][:2]
        self.j = j
        set_focus(n, i, j)

    def move(self, ctx, event, dx, dy):
        from . import layer_stack

        if not event.shift:
            self.x = unit(self.x + dx / self.width)
        self.y = unit(self.y - dy / self.height)
        cm.move(self.t, self.index, self.j, self.x, self.y)
        self.changed = True
        layer_stack.interactive(ctx, ctx.scene.bae.layers[self.uid])

    def cancel(self):
        if self.changed:
            cm.restore(self.t, self.index, self.snapshot)
        self.n[cm.ACTIVE + str(self.index)] = self.original_active
        self.n[FOCUS] = self.original_focus

    def finish(self):
        ok = super().finish()
        if ok:
            m, c = tonality.curve(self.t, self.index)
            if self.new:
                c.points[self.j].handle_type = "AUTO_CLAMPED"
                m.update()
                cm.version(self.t)
            if self.index in tonality.HUE_AXES and self.j in (0, len(c.points) - 1):
                opposite = cm.Point(self.t, self.index, 0 if self.j else len(c.points) - 1)
                opposite.auto(self.frame, 1)
        return ok
