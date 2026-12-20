# SPDX-License-Identifier: GPL-3.0-or-later
"""Layer and adjustment versions of the same channel operations.

Shader images carry straight color and opacity separately. The compositor
works on premultiplied data. Keep the conversion at its boundary so both
versions share the same controls and calculations.
"""

from . import materials
from .deform import Graph
from .shaderfx import Shader

BANDS = ("红色", "黄色", "绿色", "青色", "蓝色", "洋红")
RGB = ("红色", "绿色", "蓝色")
INVERT = (
    "RGB",
    *RGB,
    "HLS",
    "色相",
    "亮度",
    "饱和度",
    "YIQ",
    "明亮度",
    "相内彩色度",
    "求积彩色度",
    "Alpha",
)
LIMITS = ("左羽化", "左边界", "右边界", "右羽化")
ALIAS = {
    "LEVELS": "LEVELS",
    "LEVELS_RGB": "LEVELS",
    "CURVES": "CURVES",
    "BW_MIX": "MONO",
    "HUE_BANDS": "HUE",
    "CHANNEL_INVERT": "INVERT",
    "BRIGHT_TONE": "BRIGHT",
    "EXPOSURE": "EXPOSURE",
}


def describe(g, name, unit="", step=0.5, section="", show=""):
    key = g.start.outputs[name].identifier
    g.t["bae_channel_" + key] = "|".join((unit, str(step), section, show))


def decorate(n, port, ch, shown):
    if port.name == "通道" and (n.node_tree.get("bae_levels") or n.node_tree.get("bae_curves")):
        ch.keyable = False
    key = n.node_tree.get("bae_channel_" + port.identifier)
    if not key:
        return True
    unit, step, section, show = key.split("|")
    ch.unit, ch.step, ch.section = unit, float(step), section
    if not shown or not show:
        return True
    label, value = show.split("=")
    selector = n.inputs.get(label)
    return not selector or int(selector.default_value) == int(value)


class Adjust(Shader):
    def __init__(self, t, kind, start, end):
        Graph.__init__(self, t)
        self.start, self.end, self.kind = start, end, kind
        self.alpha = True
        color = materials.node(t, "CompositorNodeSeparateColor", 0)
        self.wire(start.outputs[0], color.inputs[0])
        self.opacity = color.outputs[3]
        self.color = self.combine(*(self.div(x, self.opacity) for x in color.outputs[:3]))

    def make(self, name, *args):
        if name not in {"SeparateColor", "CombineColor"}:
            return super().make(name, *args)
        n = materials.node(self.t, "CompositorNode" + name, 0)
        for socket, source in zip(n.inputs, args):
            self.wire(source, socket)
        if name == "CombineColor":
            n.inputs[3].default_value = 1.0
        return n

    def finish(self, result):
        n = self.make("CombineColor", *(self.mul(x, self.opacity) for x in self.parts(result)))
        self.wire(self.opacity, n.inputs[3])
        self.wire(n.outputs[0], self.end.inputs[0])
        self.align_nodes()
        materials.seal(self.t)


def blend(g, weight, a, b):
    return g.vec("ADD", a, g.scale(g.vec("SUBTRACT", b, a), weight))


def invert(g):
    mode = g.option("通道", 1, INVERT)
    amount = g.inv(g.mul(g.parameter("与原始图像混合", 0, 0, 100), 0.01))
    describe(g, "与原始图像混合", "%")

    def selected(*ids):
        weight = g.test(mode, ids[0])
        for i in ids[1:]:
            weight = g.add(weight, g.test(mode, i))
        return weight

    def switch(value, *ids):
        return g.choose(selected(*ids), value, g.inv(value))

    parts = g.parts(g.color)
    rgb = g.combine(*(switch(c, 1, j + 2) for j, c in enumerate(parts)))
    h, s, l = g.split_color(g.color, "HSL")
    hsl = g.colorize((switch(h, 5, 6), switch(s, 5, 8), switch(l, 5, 7)), "HSL")
    rgb = blend(g, selected(5, 6, 7, 8), rgb, hsl)

    # NTSC YIQ has one unipolar luma and two signed chroma channels.
    def dot(weights):
        return g.vec("DOT_PRODUCT", g.color, weights)

    y = dot((0.299, 0.587, 0.114))
    i = dot((0.595716, -0.274453, -0.321263))
    q = dot((0.211456, -0.522591, 0.311135))
    delta_y = g.mul(selected(9, 10), g.minus(1, g.mul(2, y)))
    delta_i = g.mul(selected(9, 11), g.mul(-2, i))
    delta_q = g.mul(selected(9, 12), g.mul(-2, q))
    rgb = g.vec("ADD", rgb, g.combine(delta_y, delta_y, delta_y))
    rgb = g.vec("ADD", rgb, g.scale((0.956296, -0.272122, -1.106989), delta_i))
    rgb = g.vec("ADD", rgb, g.scale((0.621024, -0.647381, 1.704615), delta_q))
    g.opacity = g.choose(g.mul(amount, selected(13)), g.opacity, g.inv(g.opacity))
    return blend(g, amount, g.color, rgb)


def black_white(g):
    weights = []
    for name, default in zip(BANDS, (40, 60, 40, 60, 20, 80)):
        weights.append(g.mul(g.parameter(name, default, -200, 300), 0.01))
        describe(g, name, "%")
    r, green, b = g.parts(g.color)
    # The common neutral base is unaffected. Decompose the chromatic part
    # into two neighboring primaries around the color wheel.
    gray = g.minimum(g.minimum(r, green), b)
    for i, (a, c, d) in enumerate(((r, green, b), (green, b, r), (b, r, green))):
        primary = g.maximum(0, g.minus(a, g.maximum(c, d)))
        secondary = g.maximum(0, g.minus(g.minimum(a, c), d))
        gray = g.add(gray, g.add(g.mul(primary, weights[2 * i]), g.mul(secondary, weights[2 * i + 1])))
    tint = g.checkbox("淡色")
    swatch = g.parameter("色调颜色", (0.72, 0.55, 0.36))
    describe(g, "色调颜色", step=0.005, show="淡色=1")
    hue, sat, _ = g.split_color(swatch, "HSL")
    return blend(g, tint, g.combine(gray, gray, gray), g.colorize((hue, sat, gray), "HSL"))


def brightness(g):
    # A neutral setting is a strict identity including HDR and negative values.
    lift = g.mul(g.parameter("亮度", 0, -150, 150), 1 / 150)
    contrast = g.mul(g.parameter("对比度", 0, -100, 100), 0.01)
    describe(g, "亮度")
    describe(g, "对比度")
    gain = g.pow(2, g.mul(contrast, 2))

    def channel(c):
        curved = g.add(c, g.mul(g.mul(g.clip(c), g.inv(g.clip(c))), lift))
        return g.add(0.5, g.mul(g.minus(curved, 0.5), gain))

    return g.combine(*(channel(c) for c in g.parts(g.color)))


def transfer(g, x, decode):
    a = g.abs(x)
    small = g.op("LESS_THAN", a, 0.04045 if decode else 0.0031308)
    if decode:
        toe = g.mul(a, 1 / 12.92)
        curve = g.pow(g.mul(g.add(a, 0.055), 1 / 1.055), 2.4)
    else:
        toe = g.mul(a, 12.92)
        curve = g.minus(g.mul(1.055, g.pow(a, 1 / 2.4)), 0.055)
    return g.mul(g.op("SIGN", x), g.choose(small, curve, toe))


def exposure(g):
    mode = g.option("通道", 1, ("主要通道", "单个通道"))
    separate = g.test(mode, 2)

    def settings(prefix, mode):
        group = [prefix + key for key in ("曝光度", "偏移", "灰度系数")]
        e = g.parameter(group[0], 0, -20, 20)
        offset = g.parameter(group[1], 0, -2, 2)
        gamma = g.parameter(group[2], 1, 0.01, 10)
        for key, step in zip(group, (0.02, 0.002, 0.01)):
            describe(g, key, step=step, show="通道=" + str(mode))
        return e, offset, gamma

    master = settings("", 1)
    per_channel = [settings(name, 2) for name in RGB]
    bypass = g.checkbox("不使用线性光转换")

    def adjust(v, settings):
        e, offset, gamma = (g.choose(separate, m, n) for m, n in zip(master, settings))
        working = g.choose(bypass, v, transfer(g, v, False))
        raw = g.add(g.mul(working, g.pow(2, e)), offset)
        adjusted = g.mul(g.op("SIGN", raw), g.pow(g.abs(raw), g.div(1, gamma)))
        return g.choose(bypass, adjusted, transfer(g, adjusted, True))

    return g.combine(*(adjust(c, p) for c, p in zip(g.parts(g.color), per_channel)))


def signed_mix(g, value, amount):
    # -100 reaches zero, +100 reaches one. Preserve zero chroma on grays.
    return g.add(value, g.mul(g.abs(amount), g.minus(g.op("GREATER_THAN", amount, 0), value)))


def hue(g):
    g.option("通道控制", 1, ("主", *BANDS))
    hue, sat, light = g.split_color(g.color, "HSL")

    def sliders(prefix, index):
        out = []
        for suffix, extent, unit in (("色相", 180, "°"), ("饱和度", 100, "%"), ("亮度", 100, "%")):
            label = prefix + suffix
            out.append(g.mul(g.parameter(label, 0, -extent, extent), 1 / 360 if unit == "°" else 0.01))
            describe(g, label, unit, show="通道控制=" + str(index))
        return out

    offsets = sliders("主", 1)
    chromatic = g.op("GREATER_THAN", sat, 0.00001)
    for i, name in enumerate(BANDS):
        settings = sliders(name, i + 2)
        # The four movable stops are signed offsets from this hue, avoiding
        # a discontinuity when the red range crosses the 360 degree seam.
        limits = []
        for label, value in zip(LIMITS, (-45, -15, 15, 45)):
            limits.append(g.parameter(name + label, value, -180, 180))
            describe(g, name + label, "°", section="通道范围", show=f"通道控制={i + 2}")
        distance = g.minus(g.mul(360, g.frac(g.add(hue, 0.5 - i / 6))), 180)

        def falloff(a, b, d):
            return g.clip(g.div(g.minus(d, a), g.maximum(g.minus(b, a), 0.0001)))

        l0, l1, r1, r0 = limits
        weight = g.mul(
            chromatic,
            g.minimum(
                falloff(l0, l1, distance), falloff(g.mul(-1, r0), g.mul(-1, r1), g.mul(-1, distance))
            ),
        )
        offsets = [g.add(total, g.mul(weight, x)) for total, x in zip(offsets, settings)]
    colorize = g.checkbox("彩色化")
    tint_h = g.mul(g.parameter("着色色相", 0, 0, 360), 1 / 360)
    tint_s = g.mul(g.parameter("着色饱和度", 25, 0, 100), 0.01)
    tint_l = g.mul(g.parameter("着色亮度", 0, -100, 100), 0.01)
    for label, unit in (("着色色相", "°"), ("着色饱和度", "%"), ("着色亮度", "%")):
        describe(g, label, unit, show="彩色化=1")
    h = g.frac(g.add(hue, offsets[0]))
    s = g.mul(chromatic, signed_mix(g, sat, g.maximum(-1, g.minimum(1, offsets[1]))))
    l = signed_mix(g, light, g.maximum(-1, g.minimum(1, offsets[2])))
    color = g.colorize(
        (
            g.choose(colorize, h, tint_h),
            g.choose(colorize, s, tint_s),
            g.choose(colorize, l, signed_mix(g, light, tint_l)),
        ),
        "HSL",
    )
    changed = g.add(colorize, g.add(g.abs(offsets[0]), g.add(g.abs(offsets[1]), g.abs(offsets[2]))))
    return blend(g, g.op("GREATER_THAN", changed, 0.000001), g.color, color)


def build(t, kind, start=None, end=None):
    from . import tonality

    g = Adjust(t, kind, start, end) if start else Shader(t, kind)
    t["bae_basic_color"] = True
    result = {
        "CURVES": tonality.curves,
        "LEVELS": tonality.levels,
        "LEVELS_RGB": tonality.levels,
        "CHANNEL_INVERT": invert,
        "BW_MIX": black_white,
        "HUE_BANDS": hue,
        "BRIGHT_TONE": brightness,
        "EXPOSURE": exposure,
    }[kind](g)
    g.finish(result)
    return t
