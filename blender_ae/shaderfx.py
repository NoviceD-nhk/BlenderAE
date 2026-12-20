# SPDX-License-Identifier: GPL-3.0-or-later
"""Editable layer-local shader node groups, built without external assets."""

import math

import bpy

from . import materials
from .deform import Graph, new_socket

ALPHA = {
    "CHANNEL_INVERT",
    "KEY",
    "KEY_DIFF",
    "KEY_RANGE",
    "KEY_LINEAR",
    "LUMA_KEY",
    "RANDOM_ALPHA",
    "EXTRACT",
    "SOLID_COMP",
    "ALPHA_INVERT",
    "UNMULT",
    "CROP",
}
WIPES = {
    "BLOCK",
    "WIPE_GRID",
    "JAWS",
    "WIPE_LIGHT",
    "WIPE_LINES",
    "GRADIENT_WIPE",
    "IRIS",
    "LINEAR_WIPE",
    "RADIAL",
    "BLINDS",
    "WIPE_BANDS",
    "WIPE_ZIG",
    "WIPE_CROSS",
    "WIPE_DOORS",
    "WIPE_CLAM",
    "WIPE_CHECKER",
    "WIPE_DIAMOND",
    "WIPE_STAR",
    "WIPE_SQUARE",
    "WIPE_WEDGE",
    "WIPE_RINGS",
    "WIPE_BOXES",
    "WIPE_PAINT",
    "WIPE_INK",
    "WIPE_INK_IRIS",
    "WIPE_PIXEL",
    "WIPE_PIXEL_IRIS",
    "WIPE_BLOCKS",
    "WIPE_BOX_RINGS",
    "WIPE_RADIAL_BARS",
    "WIPE_SPOTS",
    "WIPE_VAPOR",
    "WIPE_BUBBLE",
}
GENERATE = {
    "FOUR",
    "BEAM",
    "SWEEP",
    "CELL",
    "CIRCLE",
    "ELLIPSE",
    "FILL",
    "RAMP",
    "GRID",
    "FLARE",
    "WAVES",
    "GRAIN",
    "RANDOM",
    "TURBULENCE",
    "VIGNETTE",
    "SPOT",
    "RANDOM_ALPHA",
    "LINES",
    "RAYS",
    "DIGITAL",
    "SILK",
    "CONTOUR",
    "CRACKS",
    "NOISY_VIGNETTE",
}
BLACK = (0.0, 0.0, 0.0)
WHITE = (1.0, 1.0, 1.0)


class Shader(Graph):
    def __init__(self, t, kind):
        super().__init__(t)
        self.kind = kind
        new_socket(t, "颜色", "NodeSocketColor")
        new_socket(t, "颜色", "NodeSocketColor", True)
        self.alpha = kind in ALPHA or kind in WIPES
        if self.alpha:
            t["bae_alpha"] = True
            new_socket(t, "透明度")
            new_socket(t, "透明度", output=True)
        self.start = materials.node(t, "NodeGroupInput", -920)
        self.end = materials.node(t, "NodeGroupOutput", 520)
        self.color = self.start.outputs[0]
        self.opacity = self.start.outputs[1] if self.alpha else None
        self._uv = None
        self._gray = None
        self._xy = None

    def parameter(self, name, value, lo=0, hi=1):
        if name == "颜色" or (getattr(self, "alpha", False) and name == "透明度"):
            raise ValueError("效果参数与图层输入重名，请为参数指定用途")
        if self.start.outputs.get(name):
            return self.start.outputs[name]
        if isinstance(value, tuple):
            port = new_socket(self.t, name, "NodeSocketColor")
            port.default_value = (*value[:3], 1.0)
        else:
            port = new_socket(self.t, name)
            port.min_value, port.max_value, port.default_value = lo, hi, value
        return self.start.outputs[name]

    def checkbox(self, name, default=False):
        new_socket(self.t, name, "NodeSocketBool").default_value = default
        return self.start.outputs[name]

    def option(self, name, default, labels):
        p = new_socket(self.t, name, "NodeSocketInt")
        p.min_value = 1
        p.max_value = len(labels)
        p.default_value = default
        self.t["bae_options_" + p.identifier] = "|".join(labels)
        return self.start.outputs[name]

    def test(self, value, choice):
        return self.op("COMPARE", value, choice, 0.25)

    def choose(self, f, a, b):
        return self.add(a, self.mul(f, self.minus(b, a)))

    def wire(self, source, socket):
        if isinstance(source, bpy.types.NodeSocket):
            self.t.links.new(source, socket)
        elif socket.type == "RGBA" and isinstance(source, tuple):
            socket.default_value = (*source[:3], 1.0)
        else:
            socket.default_value = source

    def make(self, name, *args):
        node = materials.node(self.t, "ShaderNode" + name, 0)
        for socket, source in zip(node.inputs, args):
            if source is not None:
                self.wire(source, socket)
        return node

    @property
    def uv(self):
        if self._uv is None:
            self._uv = self.make("TexCoord").outputs["UV"]
        return self._uv

    @property
    def xy(self):
        if self._xy is None:
            self._xy = self.parts(self.uv)[:2]
        return self._xy

    @property
    def gray(self):
        if self._gray is None:
            self._gray = self.make("RGBToBW", self.color).outputs[0]
        return self._gray

    def mix(self, amount, a, b, mode="MIX"):
        n = self.make("MixRGB", amount, a, b)
        n.blend_type = mode
        return n.outputs[0]

    def parts(self, v):
        return self.make("SeparateXYZ", v).outputs[:]

    def combine(self, *args):
        return self.make("CombineXYZ", *args).outputs[0]

    def split_color(self, v, mode):
        node = self.make("SeparateColor", v)
        node.mode = mode
        return node.outputs[:3]

    def colorize(self, parts, mode):
        n = self.make("CombineColor", *parts)
        n.mode = mode
        return n.outputs[0]

    def add(self, x, y):
        return self.op("ADD", x, y)

    def minus(self, x, y):
        return self.op("SUBTRACT", x, y)

    def mul(self, x, y):
        return self.op("MULTIPLY", x, y)

    def div(self, x, y):
        return self.op("DIVIDE", x, y)

    def inv(self, x):
        return self.minus(1, x)

    def abs(self, x):
        return self.op("ABSOLUTE", x)

    def minimum(self, x, y):
        return self.op("MINIMUM", x, y)

    def maximum(self, x, y):
        return self.op("MAXIMUM", x, y)

    def clip(self, x):
        return self.op("MULTIPLY", x, 1, clamp=True)

    def frac(self, x):
        return self.op("FRACT", x)

    def scale(self, x, factor):
        return self.vec("SCALE", x, factor)

    def sine(self, x):
        return self.op("SINE", x)

    def pow(self, x, y):
        return self.op("POWER", x, y)

    def angle(self, x, y):
        return self.op("ARCTAN2", y, x)

    def radius(self, x, y):
        return self.op("SQRT", self.add(self.mul(x, x), self.mul(y, y)))

    def fract_abs(self, x):
        return self.mul(2, self.abs(self.minus(self.frac(x), 0.5)))

    def feather(self, x, center, width):
        return self.op(
            "ADD", self.div(self.minus(x, center), self.maximum(width, 0.00001)), 0.5, clamp=True
        )

    def noise(self, coord, scale=5, detail=3, roughness=0.6, evolution=0, distortion=0, rgb=False):
        n = self.make("TexNoise")
        n.noise_dimensions = "4D"
        for label, v in (
            ("Vector", coord),
            ("Scale", scale),
            ("Detail", detail),
            ("Roughness", roughness),
            ("W", evolution),
            ("Distortion", distortion),
        ):
            self.wire(v, n.inputs[label])
        return n.outputs[1 if rgb else 0]

    def white(self, coord, seed=0, rgb=False):
        n = self.make("TexWhiteNoise")
        n.noise_dimensions = "4D"
        self.wire(coord, n.inputs["Vector"])
        self.wire(seed, n.inputs["W"])
        return n.outputs[1 if rgb else 0]

    def align_nodes(self):
        # Layer graph by dependency depth to keep manually editable nodes apart.
        inbound = {}
        for link in self.t.links:
            inbound.setdefault(link.to_node, []).append(link.from_node)
        depth = {}

        def level(n):
            if n not in depth:
                depth[n] = max((level(prev) + 1 for prev in inbound.get(n, [])), default=0)
            return depth[n]

        columns = {}
        for node in self.t.nodes:
            columns.setdefault(level(node), []).append(node)
        x = -650
        for i in sorted(columns):
            items = columns[i]
            heights = []
            for n in items:
                n.select = False
                if n.bl_idname == "ShaderNodeRGBCurve":
                    n.width = 260
                if n.bl_idname == "NodeGroupInput":
                    n.width = 180
                heights.append(
                    max(
                        180,
                        120 + max(len(n.outputs), sum(1 for q in n.inputs if q.enabled)) * 24,
                        420
                        if n.bl_idname
                        in {"ShaderNodeTexNoise", "ShaderNodeTexVoronoi", "ShaderNodeRGBCurve"}
                        else 0,
                    )
                )
            y = sum(heights) * 0.5
            for n, h in zip(items, heights):
                n.location = x, y
                y -= h
            x += max(n.width for n in items) + 78

    def finish(self, result):
        self.wire(result, self.end.inputs[0])
        if self.alpha:
            self.wire(self.opacity, self.end.inputs[1])
        self.align_nodes()
        materials.seal(self.t)


def tone(g):
    k = g.kind
    param = g.parameter
    src = g.color
    if k == "GAIN":
        lifted = g.vec("ADD", src, g.combine(*([param("基底", 0.03, -1, 1)] * 3)))
        return g.scale(
            g.make("Gamma", lifted, param("伽马", 0.95, 0.01, 10)).outputs[0], param("增益", 1.12, 0, 10)
        )
    if k == "OFFSET_RGB":
        values = [
            param(name, delta, -1, 1)
            for name, delta in zip(("红色偏移", "绿色偏移", "蓝色偏移"), (0.08, 0.02, -0.04))
        ]
        return g.vec("ADD", src, g.combine(*values))
    if k == "CHANNEL_MIX":
        colors = ("红", "绿", "蓝")
        matrix = ((0.72, 0.28, 0), (0.2, 0.7, 0.1), (0.08, 0.18, 0.74))
        return g.combine(
            *(
                g.vec(
                    "DOT_PRODUCT",
                    src,
                    g.combine(
                        *(
                            param(f"{colors[i]}输出 · {colors[j]}", value, -2, 2)
                            for j, value in enumerate(line)
                        )
                    ),
                )
                for i, line in enumerate(matrix)
            )
        )
    if k == "SHIFT_CHANNELS":
        channels = g.parts(src)
        return g.combine(
            *(
                g.mix(param(label, 1), channels[i], channels[(i + 1) % 3])
                for i, label in enumerate(("红取绿", "绿取蓝", "蓝取红"))
            )
        )
    if k == "ARITHMETIC":
        value = param("加数", 0.08, -1, 1)
        return g.scale(g.vec("ADD", src, g.combine(value, value, value)), param("乘数", 1, 0, 8))
    if k == "SOLID_COMP":
        background = param("底色", (0.04, 0.07, 0.17))
        amount = param("底色不透明度", 1)
        solid = g.mul(g.inv(g.opacity), amount)
        alpha = g.add(g.opacity, solid)
        result = g.mix(g.div(g.opacity, g.maximum(alpha, 1e-7)), background, src)
        g.opacity = alpha
        return result
    if k in {"BALANCE", "SHADOW_HIGHLIGHT"}:
        split = param("中间调", 0.5, 0.01, 0.99)
        shadow = g.clip(g.inv(g.div(g.gray, split)))
        light = g.clip(g.div(g.minus(g.gray, split), g.inv(split)))
        if k == "SHADOW_HIGHLIGHT":
            sh = param("提亮阴影", 0.35, -1, 1)
            hi = param("压低高光", 0.25, -1, 1)
            return g.scale(src, g.add(1, g.minus(g.mul(shadow, sh), g.mul(light, hi))))
        v = src
        for label, zone, cast in (
            ("阴影", shadow, (0.0, 0.01, 0.09)),
            ("中间调", g.inv(g.add(shadow, light)), (0.04, 0.015, 0)),
            ("高光", light, (0.09, 0.05, 0)),
        ):
            v = g.mix(zone, v, param(label, cast), "ADD")
        return g.mix(param("强度", 1), src, v)
    if k in {"HLS", "VIBRANCE", "COLORAMA", "RANDOM_HLS"}:
        model = "HSL" if k in {"HLS", "RANDOM_HLS"} else "HSV"
        h, s, l = g.split_color(src, model)
        if k == "VIBRANCE":
            s = g.clip(g.mul(s, g.add(1, g.mul(g.inv(s), param("自然饱和度", 0.65, -1, 4)))))
            s = g.clip(g.mul(s, param("饱和度", 1, 0, 3)))
        elif k == "COLORAMA":
            h = g.frac(g.add(g.mul(g.gray, param("循环次数", 1.4, 0.01, 20)), param("相位", 0.07, -10, 10)))
            s = param("饱和度", 0.95)
            l = param("亮度", 0.8, 0, 5)
        elif k == "RANDOM_HLS":
            n = g.white(
                g.vec("FLOOR", g.scale(g.uv, param("密度", 600, 1, 9000))),
                param("随机种子", 0, 0, 2000),
                True,
            )
            dh, ds, dl = [g.minus(a, 0.5) for a in g.parts(n)]
            h = g.frac(g.add(h, g.mul(dh, param("色相", 0.12))))
            s = g.clip(g.add(s, g.mul(ds, param("饱和度", 0.06))))
            l = g.clip(g.add(l, g.mul(dl, param("亮度", 0.12))))
        else:
            h = g.frac(g.add(h, g.div(param("色相", 24, -360, 360), 360)))
            s = g.clip(g.mul(s, param("饱和度", 1, 0, 3)))
            l = g.clip(g.add(l, param("亮度", 0, -1, 1)))
        return g.colorize((h, s, l), model)
    if k in {"BROADCAST", "LIMITER", "OVERBRIGHT", "HIGHLIGHTS", "COMPAND"}:
        if k == "BROADCAST":
            limit = param("色度上限", 0.65)
            h, s, l = g.split_color(src, "HSL")
            return g.colorize((h, g.minimum(s, limit), g.minimum(l, param("亮度上限", 0.93))), "HSL")
        if k == "LIMITER":
            lo, hi = param("黑电平", 0.005), param("白电平", 0.9, 0, 10)
            return g.vec("MINIMUM", g.vec("MAXIMUM", src, g.combine(lo, lo, lo)), g.combine(hi, hi, hi))
        threshold = param("阈值", 1, 0.001, 100)
        bright = g.maximum(0, g.minus(g.gray, threshold))
        if k == "OVERBRIGHT":
            return g.scale(src, g.mul(param("增益", 2, 0, 50), g.div(bright, g.maximum(0.0001, g.gray))))
        if k == "HIGHLIGHTS":
            amount = param("压缩", 0.8, 0, 10)
            y = g.add(g.minimum(g.gray, threshold), g.div(bright, g.add(1, g.mul(bright, amount))))
            return g.scale(src, g.div(y, g.maximum(0.000001, g.gray)))
        power = param("压扩系数", 0.6, 0.01, 4)
        return g.scale(src, g.pow(g.maximum(1, g.div(g.gray, threshold)), g.minus(power, 1)))
    if k == "CURVES":
        n = g.make("RGBCurve", param("强度", 1), src)
        n.mapping.initialize()
        n.mapping.curves[3].points.new(0.23, 0.15)
        n.mapping.curves[3].points.new(0.75, 0.86)
        n.mapping.update()
        return n.outputs[0]
    if k in {"LEVELS", "LEVELS_RGB"}:

        def curve(x, label):
            a, b = param(label + "输入黑场", 0.02, -1, 2), param(label + "输入白场", 0.92, 0.01, 10)
            c = param(label + "伽马", 1, 0.01, 10)
            y = g.clip(g.div(g.minus(x, a), g.maximum(0.00001, g.minus(b, a))))
            return g.pow(y, g.div(1, c))

        rgb = g.combine(
            *(
                curve(v, "" if k == "LEVELS" else label)
                for v, label in zip(g.parts(src), ("红 · ", "绿 · ", "蓝 · "))
            )
        )
        low, high = param("输出黑场", 0), param("输出白场", 1, 0, 10)
        return g.vec("ADD", g.combine(low, low, low), g.scale(rgb, g.minus(high, low)))
    if k == "FILTER":
        color = param("滤镜颜色", (1, 0.55, 0.28))
        toned = g.vec("MULTIPLY", src, color)
        gray = g.make("RGBToBW", toned).outputs[0]
        scaled = g.scale(toned, g.div(g.gray, g.maximum(gray, 0.0001)))
        return g.mix(param("浓度", 0.45), src, g.mix(param("保留亮度", 1), toned, scaled))
    if k in {"TINT", "TRITONE", "TONER"}:
        dark = param("阴影", (0.012, 0.016, 0.04))
        light = param("高光", (1, 0.87, 0.62))
        if k == "TINT":
            v = g.mix(g.gray, dark, light)
        else:
            mid = param("中间调", (0.5, 0.19, 0.07))
            pivot = param("中点", 0.4, 0.01, 0.99)
            v = g.mix(g.div(g.gray, pivot), dark, mid)
            v = g.mix(g.div(g.minus(g.gray, pivot), g.inv(pivot)), v, light)
            if k == "TONER":
                v = g.mix(
                    g.mul(g.abs(g.minus(g.gray, 0.5)), 1.4), v, param("色调", (0.28, 0.15, 0.08)), "OVERLAY"
                )
        return g.mix(param("着色量", 1), src, v)
    if k in {"REPLACE", "RECOLOR", "LEAVE", "SELECTIVE"}:
        reference = param("目标颜色", (0.85, 0.05, 0.02))
        dist = g.vec("DISTANCE", src, reference)
        weight = g.inv(g.feather(dist, param("容差", 0.58, 0, 2), param("柔和度", 0.32, 0, 2)))
        if k == "LEAVE":
            return g.mix(g.mul(g.inv(weight), param("脱色量", 1)), src, g.gray)
        if k == "REPLACE":
            result = param("替换为", (0.04, 0.23, 0.9))
        elif k == "RECOLOR":
            h, s, v = g.split_color(src, "HSL")
            result = g.colorize(
                (
                    g.frac(g.add(h, g.div(param("色相变化", 90, -360, 360), 360))),
                    g.mul(s, param("饱和度", 1, 0, 3)),
                    g.add(v, param("明度", 0, -1, 1)),
                ),
                "HSL",
            )
        else:
            cmy = g.combine(
                *[param(l, v, -1, 1) for l, v in zip(("青色", "洋红", "黄色"), (0.3, -0.05, 0))]
            )
            result = g.scale(g.vec("SUBTRACT", src, cmy), g.inv(param("黑色", 0, -1, 1)))
        return g.mix(weight, src, result)
    if k == "POSTERIZE":
        steps = g.maximum(1, g.minus(g.op("ROUND", param("色阶", 6, 2, 256)), 1))
        return g.scale(g.vec("FLOOR", g.vec("ADD", g.scale(src, steps), (0.5, 0.5, 0.5))), g.div(1, steps))
    if k in {"THRESHOLD", "CC_THRESHOLD", "THRESHOLD_RGB"}:
        if k == "THRESHOLD_RGB":
            return g.combine(
                *(
                    g.op("GREATER_THAN", x, param(label, 0.45))
                    for x, label in zip(g.parts(src), ("红阈值", "绿阈值", "蓝阈值"))
                )
            )
        strength = param("阈值", 0.42)
        fac = g.op("GREATER_THAN", g.gray, strength)
        if k == "THRESHOLD":
            return fac
        return g.mix(
            g.feather(g.gray, strength, param("柔和度", 0.12)), param("暗部", BLACK), param("亮部", WHITE)
        )
    raise ValueError("这个颜色效果仍待实现")


def keys(g):
    k = g.kind
    p = g.parameter
    src = g.color
    if k in {"SPILL", "SPILL_SIMPLE"}:
        r, green, b = g.parts(src)
        average = g.maximum(r, b) if k == "SPILL_SIMPLE" else g.add(g.mul(r, 0.4), g.mul(b, 0.6))
        excess = g.maximum(0, g.minus(green, average))
        reduce = g.mul(excess, p("去绿强度", 0.88))
        if k == "SPILL":
            add = g.mul(reduce, p("补偿", 0.32))
            r, b = g.add(r, add), g.add(b, add)
        return g.combine(r, g.minus(green, reduce), b)
    if k == "ALPHA_INVERT":
        g.opacity = g.inv(g.opacity)
        return src
    if k == "CROP":
        x, y = g.xy
        for axis, name in ((x, "左"), (g.inv(x), "右"), (y, "下"), (g.inv(y), "上")):
            g.opacity = g.mul(g.opacity, g.feather(axis, p(name, 0.055), p("羽化", 0.001)))
        return src
    if k == "UNMULT":
        r, green, b = g.parts(src)
        amount = g.maximum(g.maximum(r, green), b)
        g.opacity = g.mul(g.opacity, g.clip(amount))
        return g.scale(src, g.div(1, g.maximum(0.0001, amount)))
    if k == "EXTRACT":
        factor = g.mul(
            g.feather(g.gray, p("黑场", 0.15), p("黑色柔和度", 0.08)),
            g.inv(g.feather(g.gray, p("白场", 0.9), p("白色柔和度", 0.06))),
        )
    elif k == "LUMA_KEY":
        factor = g.feather(g.gray, p("亮度阈值", 0.4), p("柔和度", 0.05))
    else:
        screen = p("键控颜色", (0.0, 1.0, 0.0))
        if k == "KEY_DIFF":
            diff = g.minus(
                g.vec("DOT_PRODUCT", src, screen), g.mul(g.gray, g.make("RGBToBW", screen).outputs[0])
            )
            factor = g.inv(g.feather(diff, p("差异阈值", 0.22, -1, 1), p("柔和度", 0.22)))
        elif k == "KEY_RANGE":
            diff = g.parts(g.vec("ABSOLUTE", g.vec("SUBTRACT", src, screen)))
            ratio = [
                g.div(d, p(name, 0.25, 0.001, 1))
                for d, name in zip(diff, ("红色范围", "绿色范围", "蓝色范围"))
            ]
            factor = g.feather(g.maximum(ratio[0], g.maximum(ratio[1], ratio[2])), 1, p("柔和度", 0.15))
        else:
            if k == "KEY_LINEAR":
                dist = g.vec("DISTANCE", g.vec("NORMALIZE", src), g.vec("NORMALIZE", screen))
            else:
                dist = g.vec("DISTANCE", src, screen)
            factor = g.feather(dist, p("匹配容差", 0.36, 0, 2), p("边缘柔和度", 0.09, 0, 2))
    invert = p("反转", 0)
    g.opacity = g.mul(g.opacity, g.add(factor, g.mul(invert, g.minus(1, g.mul(2, factor)))))
    return src


def generate(g):
    k = g.kind
    p = g.parameter
    src = g.color
    if k == "FILL":
        return g.mix(p("不透明度", 1), src, p("填充颜色", (0.16, 0.48, 0.95)))
    u, v = g.xy

    def paint(f, color=(0.9, 0.83, 0.4), mode="MIX"):
        return g.mix(g.mul(f, p("强度", 1)), src, p("主色", color), mode)

    def center(x=0.5, y=0.5):
        return g.minus(u, p("中心 X", x, -2, 3)), g.minus(v, p("中心 Y", y, -2, 3))

    def blend(t):
        return g.mix(t, p("暗部", (0.025, 0.045, 0.11)), p("亮部", (0.25, 0.81, 1.0)))

    if k == "FOUR":
        a = g.mix(u, p("左下", (0.92, 0.14, 0.12)), p("右下", (0.75, 0.15, 0.74)))
        b = g.mix(u, p("左上", (0.94, 0.74, 0.09)), p("右上", (0.04, 0.62, 0.98)))
        return g.mix(p("混合", 1), src, g.mix(v, a, b))
    if k == "RAMP":
        x0, y0 = p("起点 X", 0.1, -5, 5), p("起点 Y", 0.1, -5, 5)
        dx, dy = g.minus(p("终点 X", 0.9, -5, 5), x0), g.minus(p("终点 Y", 0.9, -5, 5), y0)
        x, y = g.minus(u, x0), g.minus(v, y0)
        denom = g.maximum(0.00001, g.add(g.mul(dx, dx), g.mul(dy, dy)))
        linear = g.div(g.add(g.mul(x, dx), g.mul(y, dy)), denom)
        radial = g.div(g.radius(x, y), g.op("SQRT", denom))
        t = g.add(linear, g.mul(g.minus(radial, linear), p("径向", 0)))
        a = p("起始颜色", (0.02, 0.06, 0.2))
        b = p("结束颜色", (0.92, 0.42, 0.18))
        return g.mix(p("混合", 1), src, g.mix(t, a, b))
    if k in {"CIRCLE", "ELLIPSE", "WAVES", "FLARE", "SPOT", "VIGNETTE", "NOISY_VIGNETTE"}:
        x, y = center(0.72, 0.72) if k == "FLARE" else center()
        if k == "ELLIPSE":
            x = g.div(x, p("横半径", 0.36, 0.001, 3))
            y = g.div(y, p("纵半径", 0.2, 0.001, 3))
        elif k in {"CIRCLE", "WAVES", "FLARE", "SPOT"}:
            x = g.mul(x, p("宽高比", 1.777778, 0.01, 20))
        r = g.radius(x, y)
        if k == "WAVES":
            waves = g.fract_abs(g.minus(g.mul(r, p("频率", 7, 0.1, 100)), p("相位", 0, -5000, 5000)))
            return paint(g.feather(waves, g.inv(p("线宽", 0.18)), 0.04))
        if k == "FLARE":
            r = g.div(r, p("大小", 0.16, 0.001, 3))
            spot = g.div(1, g.add(1, g.mul(r, r)))
            ray = g.div(0.11, g.add(0.07, g.add(g.mul(g.abs(y), 76), g.abs(x))))
            ring = g.mul(0.31, g.inv(g.feather(g.abs(g.minus(r, 1.75)), 0.031, 0.06)))
            light = g.mul(g.add(g.add(spot, ray), ring), p("亮度", 2.6, 0, 100))
            return g.vec("ADD", src, g.scale(p("光晕颜色", (1.0, 0.58, 0.26)), light))
        if k in {"VIGNETTE", "NOISY_VIGNETTE", "SPOT"}:
            if k == "NOISY_VIGNETTE":
                r = g.add(r, g.mul(g.minus(g.noise(g.uv, 25), 0.5), p("杂色量", 0.47)))
            weight = g.feather(r, p("半径", 0.42, 0, 2), p("羽化", 0.39, 0.001, 2))
            if k == "SPOT":
                illumination = g.mul(g.inv(weight), p("亮度", 1.3, 0, 20))
                return g.vec(
                    "MULTIPLY",
                    src,
                    g.vec("ADD", g.scale(p("光色", (1, 0.9, 0.66)), illumination), (0.16, 0.16, 0.16)),
                )
            return g.mix(g.mul(weight, p("数量", 0.78)), src, p("暗角颜色", BLACK))
        radius = 1 if k == "ELLIPSE" else p("半径", 0.32, 0.001, 2)
        feather = p("羽化", 0.003, 0.0001, 1)
        outer = g.inv(g.feather(r, radius, feather))
        inner = g.feather(
            r, g.minus(radius, p("描边宽度", 0.04 if k == "ELLIPSE" else 0.01, 0, 1)), feather
        )
        mask = g.mul(outer, g.add(inner, g.mul(g.inv(inner), p("填充", 0 if k == "ELLIPSE" else 1))))
        return paint(mask)
    if k == "BEAM":
        x0, y0 = p("起点 X", 0.17, -2, 3), p("起点 Y", 0.28, -2, 3)
        dx, dy = g.minus(p("终点 X", 0.88, -2, 3), x0), g.minus(p("终点 Y", 0.77, -2, 3), y0)
        x, y = g.minus(u, x0), g.minus(v, y0)
        t = g.clip(
            g.div(
                g.add(g.mul(x, dx), g.mul(y, dy)), g.maximum(0.00001, g.add(g.mul(dx, dx), g.mul(dy, dy)))
            )
        )
        d = g.radius(g.minus(x, g.mul(t, dx)), g.minus(y, g.mul(t, dy)))
        return paint(g.inv(g.feather(d, p("宽度", 0.009), p("羽化", 0.012))), (0.16, 0.84, 1.0), "ADD")
    if k == "SWEEP":
        a = g.op("RADIANS", p("角度", 19, -360, 360))
        x, y = center()
        distance = g.abs(g.add(g.mul(x, g.op("COSINE", a)), g.mul(y, g.sine(a))))
        return paint(g.pow(g.clip(g.inv(g.div(distance, p("宽度", 0.14, 0.001, 1)))), 2), WHITE, "ADD")
    if k == "GRID":
        rows = p("行数", 9, 1, 600)
        cols = p("列数", 16, 1, 600)
        weight = p("线宽", 0.035, 0.001, 1)
        phase = p("偏移", 0, -50, 50)
        x = g.fract_abs(g.add(g.mul(u, cols), phase))
        y = g.fract_abs(g.add(g.mul(v, rows), phase))
        return paint(g.feather(g.maximum(x, y), g.inv(weight), 0.015), WHITE)
    if k in {"CELL", "CRACKS"}:
        node = g.make("TexVoronoi")
        node.voronoi_dimensions = "2D"
        node.feature = "DISTANCE_TO_EDGE" if k == "CRACKS" else "F1"
        for label, val in (
            ("Vector", g.uv),
            ("Randomness", p("随机性", 1)),
            ("Scale", p("缩放", 10, 0.1, 1000)),
        ):
            g.wire(val, node.inputs[label])
        if k == "CRACKS":
            return g.scale(src, g.feather(node.outputs["Distance"], p("缝宽", 0.022), p("羽化", 0.015)))
        return g.mix(
            p("混合", 1), src, blend(g.clip(g.mul(node.outputs["Distance"], p("对比度", 1.27, 0, 10))))
        )
    if k in {"GRAIN", "RANDOM", "RANDOM_ALPHA", "DIGITAL"}:
        sx = p("密度", 760 if k != "DIGITAL" else 32, 1, 12000)
        sy = g.mul(sx, p("纵向比例", 0.5625, 0.001, 10))
        pos = g.vec("FLOOR", g.vec("MULTIPLY", g.uv, g.combine(sx, sy, 0)))
        seed = p("随机种子", 0, -10000, 10000)
        white = g.white(pos, seed)
        if k == "RANDOM_ALPHA":
            g.opacity = g.mul(g.opacity, g.inv(g.mul(white, p("数量", 0.52))))
            return src
        if k == "DIGITAL":
            return g.mix(p("混合", 1), src, blend(g.feather(white, p("阈值", 0.5), p("柔和度", 0.5))))
        n = g.mix(p("彩色杂色", 0), white, g.white(pos, seed, True))
        grain = g.vec("SUBTRACT", n, (0.5, 0.5, 0.5))
        if k == "GRAIN":
            grain = g.scale(grain, g.add(0.24, g.mul(g.gray, g.mul(4, g.inv(g.gray)))))
        return g.vec("ADD", src, g.scale(grain, p("数量", 0.16, 0, 5)))
    if k in {"TURBULENCE", "SILK", "CONTOUR"}:
        scale = p("缩放", 5, 0.01, 2000)
        width = p("横向比例", 1, 0.001, 100)
        evolution = p("演化", 0, -9999, 9999)
        coord = g.combine(g.mul(u, width), g.add(v, p("纵向偏移", 0, -200, 200)), 0)
        n = g.noise(coord, scale, p("细节", 6, 0, 15), p("粗糙度", 0.56), evolution, p("扭曲", 1.25, 0, 50))
        if k != "TURBULENCE":
            n = g.fract_abs(
                g.mul(g.add(n, g.mul(u, p("横向条纹", 0, -10, 10))), p("线条频率", 10, 0.01, 200))
            )
            if k == "CONTOUR":
                n = g.feather(n, g.inv(p("线宽", 0.1)), 0.04)
        n = g.clip(g.add(g.mul(g.minus(n, 0.5), p("对比度", 2.1, -10, 10)), p("亮度", 0.5, -2, 2)))
        return g.mix(p("混合", 1), src, blend(n))
    if k in {"LINES", "RAYS"}:
        a = g.op("RADIANS", p("方向", 0, -360, 360))
        x, y = center()
        axis = (
            g.div(g.angle(x, y), math.tau)
            if k == "RAYS"
            else g.add(g.mul(x, g.op("COSINE", a)), g.mul(y, g.sine(a)))
        )
        if k == "RAYS":
            axis = g.add(axis, g.div(a, math.tau))
        period = g.mul(axis, p("频率", 64, 0.1, 1000))
        wave = g.fract_abs(g.add(period, p("相位", 0, -1000, 1000)))
        rough = g.white(g.combine(g.op("FLOOR", period), 0, 0))
        t = g.feather(
            wave, g.add(g.inv(p("线宽", 0.55)), g.mul(g.minus(rough, 0.5), p("随机性", 0.7))), 0.05
        )
        if k == "RAYS":
            t = g.mul(t, g.feather(g.radius(x, y), p("内半径", 0.15), p("羽化", 0.19)))
        return g.mix(p("混合", 1), src, blend(t))
    raise ValueError("这个生成效果仍待实现")


def wipe(g):
    # Each expression produces a scalar arrival time in layer coordinates.
    # Completion and softness are evaluated after the pattern, preserving alpha.
    k = g.kind
    p = g.parameter
    u, v = g.xy
    progress = g.div(p("完成度", 50, 0, 100), 100)
    feather = p("羽化", 0.008, 0.0001, 1)
    x = g.minus(u, p("中心 X", 0.5, -2, 3))
    y = g.minus(v, p("中心 Y", 0.5, -2, 3))

    def oriented():
        a = g.op("RADIANS", p("角度", 0, -360, 360))
        c, s = g.op("COSINE", a), g.sine(a)
        return g.add(0.5, g.div(g.add(g.mul(x, c), g.mul(y, s)), g.add(g.abs(c), g.abs(s))))

    if k in {"WIPE_PIXEL", "WIPE_PIXEL_IRIS"}:
        n = p("格数", 24, 2, 200)
        x, y = [g.div(g.op("ROUND", g.mul(a, n)), n) for a in (x, y)]
    if k in {
        "LINEAR_WIPE",
        "BLINDS",
        "WIPE_LIGHT",
        "WIPE_LINES",
        "WIPE_INK",
        "WIPE_PIXEL",
        "WIPE_PAINT",
        "JAWS",
    }:
        t = oriented()
        if k in {"BLINDS", "WIPE_LINES"}:
            t = g.frac(g.mul(t, p("条数", 12, 1, 500)))
            if k == "WIPE_LINES":
                t = g.abs(g.minus(g.mul(t, 2), 1))
        if k == "JAWS":
            teeth = g.fract_abs(g.mul(v, p("齿数", 11, 1, 80)))
            t = g.add(g.mul(g.abs(g.minus(t, 0.5)), 1.75), g.mul(teeth, p("齿深", 0.12)))
        if k in {"WIPE_INK", "WIPE_PAINT"}:
            coord = g.combine(g.mul(u, 1 if k == "WIPE_INK" else 0.09), v, 0)
            t = g.add(
                t, g.mul(g.minus(g.noise(coord, p("细节", 9, 0.1, 400), 5), 0.5), p("边缘扰动", 0.57, 0, 5))
            )
    elif k in {
        "IRIS",
        "WIPE_SQUARE",
        "WIPE_CROSS",
        "WIPE_HALF",
        "WIPE_DIAMOND",
        "WIPE_STAR",
        "WIPE_DOORS",
        "WIPE_CLAM",
        "WIPE_INK_IRIS",
        "WIPE_PIXEL_IRIS",
    }:
        x = g.mul(x, p("纵横比", 1, 0.01, 5))
        a, b = g.abs(x), g.abs(y)
        if k == "WIPE_DOORS":
            t = g.mul(2, a)
        elif k == "WIPE_CLAM":
            t = g.add(g.mul(1.55, b), g.mul(0.8, g.mul(a, a)))
        elif k == "WIPE_CROSS":
            t = g.mul(2, g.minimum(a, b))
        elif k == "WIPE_SQUARE":
            t = g.mul(2, g.maximum(a, b))
        elif k == "WIPE_DIAMOND":
            t = g.add(a, b)
        else:
            t = g.mul(g.radius(x, y), 1.41421356)
            if k == "WIPE_STAR":
                phi = g.add(g.angle(x, y), g.op("RADIANS", p("旋转", 0, -1440, 1440)))
                kinks = g.mul(phi, g.op("ROUND", p("顶点数", 5, 2, 100)))
                depth = g.mul(g.sine(kinks), p("凹陷", 0.38, 0, 0.9))
                t = g.mul(t, g.inv(depth))
            if k == "WIPE_INK_IRIS":
                t = g.add(t, g.mul(g.minus(g.noise(g.uv, 11, 4), 0.5), p("粗糙度", 0.72)))
    elif k in {"RADIAL", "WIPE_WEDGE", "WIPE_RADIAL_BARS"}:
        t = g.frac(g.add(g.div(g.angle(x, y), math.tau), g.div(p("起始角度", 270, -720, 720), 360)))
        if k == "WIPE_WEDGE":
            t = g.mul(2, g.abs(g.minus(t, 0.5)))
        if k == "WIPE_RADIAL_BARS":
            t = g.frac(g.mul(t, p("扇区数", 8, 1, 120)))
    elif k in {"WIPE_RINGS", "WIPE_BOX_RINGS"}:
        r = g.radius(x, y) if k == "WIPE_RINGS" else g.maximum(g.abs(x), g.abs(y))
        t = g.fract_abs(g.mul(r, p("环数", 9, 0.1, 100)))
    elif k in {"GRADIENT_WIPE", "WIPE_VAPOR", "WIPE_BUBBLE"}:
        if k == "GRADIENT_WIPE":
            t = g.gray
        else:
            field = g.noise(
                g.uv,
                p("细节", 5, 0.1, 1000),
                p("复杂度", 4, 0, 15),
                0.62,
                p("演化", 0, -500, 500),
                p("扭曲", 1, 0, 40),
            )
            t = g.add(0.5, g.mul(g.minus(field, 0.5), p("对比度", 2.4, 0, 10)))
            if k == "WIPE_VAPOR":
                t = g.add(t, g.mul(y, p("上升", 0.67, -3, 3)))
    else:
        a = g.mul(u, p("列数", 18, 1, 4000))
        b = g.mul(v, p("行数", 10, 1, 4000))
        ix = g.op("FLOOR", a)
        iy = g.op("FLOOR", b)
        ax, ay = g.fract_abs(a), g.fract_abs(b)
        if k == "WIPE_GRID":
            t = g.minimum(ax, ay)
        elif k == "WIPE_CHECKER":
            parity = g.op("MODULO", g.add(ix, iy), 2)
            t = g.mul(0.5, g.add(parity, g.maximum(ax, ay)))
        elif k in {"WIPE_BANDS", "WIPE_ZIG"}:
            direction = g.op("MODULO", iy, 2)
            if k == "WIPE_BANDS":
                flip = g.mul(direction, p("交替", 0))
                t = g.add(u, g.mul(flip, g.minus(1, g.mul(2, u))))
                t = g.add(t, g.mul(y, p("错开", 0.25, -1, 1)))
            else:
                t = g.add(u, g.mul(ay, p("锯齿宽度", 0.17)))
        else:
            random = g.white(g.combine(ix, iy, 0), p("种子", 0, -9000, 9000))
            if k == "BLOCK":
                t = random
            elif k == "WIPE_SPOTS":
                t = g.mul(0.5, g.add(random, g.mul(0.707, g.radius(ax, ay))))
            elif k == "WIPE_BOXES":
                t = g.mul(0.5, g.add(random, g.maximum(ax, ay)))
            elif k == "WIPE_BLOCKS":
                t = g.fract_abs(g.mul(g.maximum(ax, ay), p("嵌套", 2.5, 0.1, 100)))
            else:
                raise ValueError("未实现此过渡图案")
    t = g.clip(t)
    reverse = p("反转", 0)
    t = g.add(t, g.mul(reverse, g.minus(1, g.mul(2, t))))
    edge = g.minus(g.mul(progress, g.add(1, feather)), g.mul(0.5, feather))
    remain = g.feather(t, edge, feather)
    # Explicit endpoints also avoid precision loss for very small feathers.
    remain = g.mul(g.op("LESS_THAN", progress, 1), g.maximum(remain, g.op("LESS_THAN", progress, 0.000001)))
    g.opacity = g.mul(g.opacity, remain)
    if k == "WIPE_LIGHT":
        glow = g.inv(g.feather(g.abs(g.minus(t, edge)), p("光带宽度", 0.035), 0.05))
        return g.vec(
            "ADD", g.color, g.scale(p("光带颜色", (1, 0.76, 0.34)), g.mul(glow, p("亮度", 2.5, 0, 100)))
        )
    return g.color


def build(kind):
    from . import catalog

    code = next((code for code, identifier in catalog.FX.items() if identifier == kind), None)
    name = (
        catalog.RECORDS[code].label
        if code
        else {
            "ALPHA_INVERT": "反转透明度",
            "CROP": "裁剪边缘",
            "UNMULT": "亮度转透明度",
            "NOISY_VIGNETTE": "颗粒暗角",
            "CRACKS": "裂纹",
            "SILK": "丝绸",
            "RAYS": "放射线",
            "LINES": "条纹",
            "DIGITAL": "数字方格",
            "CONTOUR": "等高线",
        }.get(kind, "过渡")
    )
    t = bpy.data.node_groups.new(name, "ShaderNodeTree")
    try:
        from . import basic_color

        if kind in basic_color.ALIAS:
            return basic_color.build(t, kind)
        g = Shader(t, kind)
        if kind in WIPES:
            result = wipe(g)
        elif kind in GENERATE:
            result = generate(g)
        elif kind in {
            "KEY",
            "KEY_DIFF",
            "KEY_RANGE",
            "KEY_LINEAR",
            "LUMA_KEY",
            "EXTRACT",
            "SPILL",
            "SPILL_SIMPLE",
            "ALPHA_INVERT",
            "UNMULT",
            "CROP",
        }:
            result = keys(g)
        else:
            result = tone(g)
        g.finish(result)
    except Exception:
        bpy.data.node_groups.remove(t)
        raise
    return t
