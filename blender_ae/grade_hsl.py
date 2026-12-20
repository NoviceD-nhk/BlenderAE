# SPDX-License-Identifier: GPL-3.0-or-later
"""Secondary HSL key, refinement and three-way color correction."""

from colorsys import hls_to_rgb, hsv_to_rgb, rgb_to_hls

from . import animation, channels, curve_files
from . import canvas as ui
from .projector import describe, vector_mix

KEY = "HSL 辅助"
CORRECTION = "HSL 校正"
AXES = (
    ("选择色相", "色相范围", "范围柔和度"),
    ("最小饱和度", "最大饱和度", "饱和度柔和度"),
    ("最小明度", "最大明度", "明度柔和度"),
)
SWITCHES = ("限制色相", "限制饱和度", "限制明度")
MODE = "校正色轮"
WHEELS = tuple(
    (name, "辅助" + name + "色彩", "辅助" + name + "亮度") for name in ("阴影", "中间调", "高光")
)


def build(g, c, unsharp):
    from .colorfx import zone_weights

    section = KEY

    def p(name, value=0, lo=-100, hi=100, unit=""):
        x = g.parameter(name, value, lo, hi)
        describe(g, name, unit, section)
        return x

    def check(name, value=False):
        x = g.checkbox(name, value)
        describe(g, name, section=section)
        return x

    show = check("显示选区")
    view = g.option("选区视图", 1, ("颜色/灰色", "颜色/黑色", "白色/黑色"))
    describe(g, "选区视图", section=KEY)
    invert = check("反转选区")
    hue_on, sat_on, light_on = (check(name, True) for name in SWITCHES)
    hue = g.mul(p(AXES[0][0], 110, 0, 360, "°"), 1 / 360)
    width = g.mul(p(AXES[0][1], 60, 0, 360, "°"), 1 / 720)
    softness = g.mul(p(AXES[0][2], 15, 0, 180, "°"), 1 / 360)
    sat = [p(key, d, 0, 1) for key, d in zip(AXES[1], (0.1, 1, 0.06))]
    lum = [p(key, d, 0, 1) for key, d in zip(AXES[2], (0, 1, 0.06))]
    denoise = g.mul(p("选区降噪", 0, 0, 100, "%"), 0.01)
    blur = p("选区模糊", 0, 0, 30, "px")

    def bounds(v, params):
        lo, hi, soft = params
        # Values at the ends of the domain are included at full strength.
        lower = g.choose(g.op("LESS_THAN", lo, 0.00001), g.feather(v, lo, soft), 1)
        upper = g.choose(g.op("GREATER_THAN", hi, 0.99999), g.inv(g.feather(v, hi, soft)), 1)
        return g.mul(lower, upper)

    def isolate(h, s, l):
        distance = g.abs(g.minus(h, hue))
        selected = g.inv(g.feather(g.minimum(distance, g.inv(distance)), width, softness))
        hmask = g.choose(g.mul(hue_on, g.op("LESS_THAN", width, 0.49999)), 1, selected)
        smask = g.choose(sat_on, 1, bounds(s, sat))
        lmask = g.choose(light_on, 1, bounds(l, lum))
        return g.mul(g.mul(hmask, smask), lmask)

    h, s, l = g.split_color(c, "HSL")
    own = isolate(h, s, l)
    # Compare neighbors in the same grade by applying the central correction.
    # The four taps are shared by noise suppression and boundary softening.
    dx, dy = [g.mul(g.maximum(1, blur), step) for step in g.texel[:2]]
    correction = g.vec("SUBTRACT", c, g.color)
    neighbors = []
    for ox, oy in ((dx, 0), (g.mul(-1, dx), 0), (0, dy), (0, g.mul(-1, dy))):
        sample, alpha = g.sample(g.vec("ADD", g.uv, g.combine(ox, oy, 0)), True)
        key = isolate(*g.split_color(g.vec("ADD", sample, correction), "HSL"))
        neighbors.append(g.choose(g.clip(alpha), own, key))
    mean = g.mul(0.25, g.add(g.add(*neighbors[:2]), g.add(*neighbors[2:])))
    cleaned = g.choose(denoise, own, g.feather(g.add(g.mul(own, 0.2), g.mul(mean, 0.8)), 0.5, 0.68))
    mask = g.choose(g.clip(blur), cleaned, g.add(g.mul(cleaned, 0.36), g.mul(mean, 0.64)))
    mask = g.choose(invert, mask, g.inv(mask))
    section = CORRECTION
    three = g.test(g.option(MODE, 1, ("单色轮", "三色轮")), 2)
    describe(g, MODE, section=section)
    low, mid, high = zone_weights(g, l)
    shifted = g.frac(g.add(h, g.mul(p("色相偏移", 0, -360, 360, "°"), 1 / 360)))
    sat = g.clip(g.mul(s, g.mul(0.01, p("辅助饱和度", 100, 0, 200, "%"))))
    lit = g.clip(g.add(l, g.mul(0.01, p("辅助明度"))))
    corrected = g.colorize((shifted, sat, lit), "HSL")
    for (_, key, level), weight in zip(
        WHEELS, (g.mul(three, low), g.choose(three, 1, mid), g.mul(three, high))
    ):
        tone = g.vec("SUBTRACT", p(key, (0.5, 0.5, 0.5)), (0.5, 0.5, 0.5))
        lift = channels.rgb(g, g.mul(0.005, p(level)))
        corrected = g.vec("ADD", corrected, g.scale(g.vec("ADD", tone, lift), weight))
    temp = g.mul(p("辅助色温"), 0.005)
    tint = g.mul(p("辅助色调"), 0.004)
    heat = g.combine(g.add(temp, tint), g.mul(-1, tint), g.minus(tint, temp))
    corrected = g.vec("MULTIPLY", corrected, g.vec("ADD", (1.0, 1.0, 1.0), heat))
    contrast = g.add(1, g.mul(p("辅助对比度"), 0.01))
    pivot = (0.18,) * 3
    corrected = g.vec("ADD", pivot, g.scale(g.vec("SUBTRACT", corrected, pivot), contrast))
    corrected = g.vec("ADD", corrected, g.scale(unsharp, g.mul(p("辅助锐化"), 0.02)))
    result = vector_mix(g, mask, c, corrected)
    back = channels.rgb(g, g.mul(0.18, g.test(view, 1)))
    foreground = vector_mix(g, g.test(view, 3), c, (1.0, 1.0, 1.0))
    return result, show, vector_mix(g, mask, back, foreground)


def _field(n, label):
    port = n.inputs[label]
    return animation.Channel(port, "default_value", label, boolean=port.type == "BOOLEAN")


def values(n, i):
    a, b, w = (float(n.inputs[k].default_value) for k in AXES[i])
    if i == 0:
        return ((a - 0.5 * b) / 360, (a + 0.5 * b) / 360, w / 360)
    return a, b, w


def range_values(i, left, right, width):
    if i == 0:
        return (left + right) * 180 % 360, min(360, (right - left) * 360), min(180, 360 * width)
    return left, right, width


def apply(n, params, frame, animate):
    for label, value in params.items():
        ch = _field(n, label)
        if ch.drivers():
            continue
        ch.set(0, value)
        if animate:
            ch.auto(frame, 0)
    n.id_data.update_tag()


def reset(n, frame):
    keys = set(SWITCHES) | {x for axis in AXES for x in axis} | {"选区降噪", "选区模糊", "反转选区"}
    values = {
        p.name: p.default_value
        for p in n.node_tree.interface.items_tree
        if p.item_type == "SOCKET" and p.name in keys
    }
    apply(n, values, frame, True)


def pick(n, mode, color, frame):
    """The picker edits one continuous range per axis. Hue wraps at red."""
    h, l, s = rgb_to_hls(*(min(1, max(0, x)) for x in color[:3]))
    fields = {}
    options = []
    for i, (k, u, guard) in enumerate(zip(AXES, (h, s, l), (1 / 16, 0.15, 0.13))):
        left, right, width = values(n, i)
        if not i:
            u += round(0.5 * (left + right) - u)
        if mode == "minus":
            if not n.inputs[SWITCHES[i]].default_value or not i and s < 0.025:
                continue
            if not left <= u <= right:
                return
            end = 0 if u - left < right - u else 1
            if end:
                a, b = left, max(left, min(right, u - guard * 0.5))
            else:
                a, b = min(right, max(left, u + guard * 0.5)), right
            if b - a > 0.004:
                options.append(((right - left) - (b - a), i, a, b, width))
            continue
        a, b = u - guard, u + guard
        if i:
            a, b = max(0, a), min(1, b)
        if mode == "plus":
            a, b = min(a, left), max(b, right)
        else:
            fields[SWITCHES[i]] = True
            width = 0.035 if i == 0 else 0.08
        if i == 0 and (s < 0.025 or b - a >= 1):
            a, b = 0.0, 1.0
        fields.update(zip(k, range_values(i, a, b, width)))
    if options:
        _, i, a, b, w = min(options)
        fields.update(zip(AXES[i], range_values(i, a, b, w)))
    apply(n, fields, frame, True)


def panel(c, row, n, y, w):
    left, width = 41, w - 60
    if (
        width < 96
        or any(k not in n.inputs for k in SWITCHES)
        or any(k not in n.inputs for axis in AXES for k in axis)
    ):
        return y
    uid = n["bae_fx"]
    if y >= c.top - 1 and y + 19 < c.bottom:
        cell = (w - 58) / 3
        for j, (label, mode) in enumerate((("取色", "set"), ("添加", "plus"), ("减去", "minus"))):
            c.btn(
                15 + j * cell,
                y,
                cell - 2,
                18,
                label,
                "sample_color",
                row.name,
                "lm:" + uid + ":" + mode,
                icon="UI_EYEDROPPER",
                size=9.5,
                bg=None,
            )
        c.btn(w - 44, y, 34, 18, "重置", "reset_hsl", row.name, uid, bg=None, col=ui.BLUE, size=9.5)
    y += 24
    hue = float(n.inputs[AXES[0][0]].default_value) / 360
    for i in range(3):
        top = y + 9
        y += 30
        if y < c.top or top >= c.bottom:
            continue
        enabled = n.inputs[SWITCHES[i]].default_value
        a, b, soft = values(n, i)
        drag = ("grade_range", row.name, uid, i)
        if c.top + 5 < top + 5 < c.bottom - 5:
            tag = "fx:" + uid + ":" + n.inputs[SWITCHES[i]].identifier
            c.label(26, top + 5, "HSL"[i], ui.BLUE if enabled else ui.QUIET, 10.6, align="CENTER")
            c.hit(15, top - 3, 22, 16, "check_value", row.name, tag)

        def color(x):
            rgb = hsv_to_rgb(x, 1, 0.95) if not i else hls_to_rgb(hue, 0.5, x) if i == 1 else (x, x, x)
            u = x + round((a + b) * 0.5 - x) if not i else x
            dim = max(0.0, min(1.0, 0.5 + max(a - u, u - b) / max(0.0001, soft))) if enabled else 1
            return tuple(v * (1 - 0.7 * dim) + 0.025 * dim for v in rgb) + (1.0,)

        c.rect(left - 1, top - 1, width + 2, 12, "101010")
        # Opaque adjacent gradients avoid translucent overlap seams at fractional UI scales.
        for j in range(96):
            c.gradient(
                left + width * j / 96, top, width / 96 + 0.04, 10, color(j / 96), color((j + 1) / 96)
            )
        if not enabled:
            continue
        c.hit(left, top, width, 10, *drag, "move", left, width)
        for edge, value in (
            ("left", a),
            ("right", b),
            ("soft_left", a - soft * 0.5),
            ("soft_right", b + soft * 0.5),
        ):
            if i == 0 and b - a < 0.99999:
                value %= 1
            x = left + width * min(1, max(0, value))
            down = edge.startswith("soft")
            direction = 1 if down else -1
            ty = top + 10 if down else top
            if not c.top + 7 < ty < c.bottom - 7:
                continue
            cmd = (*drag, edge, left, width)
            c.polygon(
                ((x, ty), (x - 4, ty + direction * 6), (x + 4, ty + direction * 6)),
                ui.BLUE if c.hover == cmd else "a0a0a0" if down else "dfdfdf",
            )
            c.hit(x - 5, ty - 1 if down else ty - 8, 10, 9, *cmd)
    return y + 3


class Edit:
    def __init__(self, ctx, cmd):
        _, self.uid, fx, self.i, self.edge, _, self.width = cmd
        self.n = curve_files.effect(ctx, self.uid, fx)
        self.before = values(self.n, self.i)
        self.params = {k: self.n.inputs[k].default_value for k in AXES[self.i]}
        self.frame = ctx.scene.frame_current_final
        self.shift = 0.0
        self.now = None

    def move(self, ctx, event, dx, dy):
        from . import layer_stack

        a, b, w = self.before
        self.shift += (dx / self.width) * (0.1 if event.shift else 1.0)
        d = self.shift
        if self.edge == "move":
            if self.i:
                d = min(1 - b, max(-a, d))
            a, b = a + d, b + d
        elif self.edge == "left":
            a = min(b - 0.001, max(0 if self.i else b - 1, a + d))
        elif self.edge == "right":
            b = max(a + 0.001, min(1 if self.i else a + 1, b + d))
        else:
            w = min(1, max(0, w + d * (2 if self.edge == "soft_right" else -2)))
        self.now = dict(zip(AXES[self.i], range_values(self.i, a, b, w)))
        apply(self.n, self.now, self.frame, False)
        layer_stack.interactive(ctx, ctx.scene.bae.layers[self.uid])

    def finish(self):
        if self.now is None:
            return False
        changes = {k: v for k, v in self.now.items() if abs(v - self.params[k]) > 0.000001}
        apply(self.n, changes, self.frame, True)
        return bool(changes)

    def cancel(self):
        apply(self.n, self.params, self.frame, False)
