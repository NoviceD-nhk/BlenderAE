# SPDX-License-Identifier: GPL-3.0-or-later
"""Neighbourhood operations in the selected layer's material, before the scene composite."""

import math
from statistics import NormalDist

import bpy

from . import catalog, channels, layerfx, sampling
from .deform import new_socket
from .filter_loop import Loop
from .kernel import Kernel
from .shaderfx import Shader

KINDS = {
    "BLUR",
    "LEGACY_BLUR",
    "BOX_BLUR",
    "DIRECTIONAL",
    "CROSS",
    "INTERLACE",
    "SHARPEN",
    "UNSHARP",
    "BILATERAL",
    "SMART_BLUR",
    "LENS_BLUR",
    "DENOISE",
    "DESPECKLE",
    "GLOW",
    "SHADOW",
    "RADIAL_SHADOW",
}


class Filter(Shader):
    def __init__(self, t, kind, obj):
        super().__init__(t, "EXTRACT")
        self.kind = kind
        t["bae_filter"] = True
        w, h = obj.get("bae_size", (1, 1))
        pixel = layerfx.pixel_size(obj)
        self.size = (max(1, round(w / pixel)), max(1, round(h / pixel)))
        self.texel = (1 / self.size[0], 1 / self.size[1], 0)
        self.extent = (w, h)
        self.shared = None
        self.procedural = False

    @staticmethod
    def edges(g, uv, repeat):
        if repeat is None:
            return uv
        edge = g.vec(
            "MINIMUM",
            g.vec("MAXIMUM", uv, (g.texel[0] * 0.5, g.texel[1] * 0.5, 0)),
            (1 - g.texel[0] * 0.5, 1 - g.texel[1] * 0.5, 0),
        )
        if repeat is True:
            return edge
        return g.vec("ADD", uv, g.scale(g.vec("SUBTRACT", edge, uv), repeat))

    def sample(self, uv, repeat=None):
        if not self.shared:
            self.shared = sampling.new_input()
        uv = self.edges(self, uv, repeat)
        n = self.make("Group")
        n.node_tree = self.shared
        n["bae_tap"] = True
        self.wire(uv, n.inputs[0])
        return n.outputs[0], n.outputs[1]

    def offset(self, dx, dy):
        p = self.combine(dx, dy)
        return self.vec("MULTIPLY_ADD", p, self.texel, self.uv)

    def average(self, values):
        # Work in premultiplied colour while accumulating to avoid a dark
        # outline on keyed pixels. Only convert back once at the output.
        total = accum = weight = None
        for rgb, a, w in values:
            amount = self.mul(a, w)
            term = self.scale(rgb, amount)
            accum = term if accum is None else self.vec("ADD", accum, term)
            total = amount if total is None else self.add(total, amount)
            weight = w if weight is None else self.add(weight, w)
        return self.scale(accum, self.div(1, self.maximum(0.000001, total))), self.div(total, weight)

    def anisotropy(self, radius):
        mode = self.option("模糊方向", 1, ("水平和垂直", "水平", "垂直"))
        k = Kernel(self, "模糊方向", {"半径": radius, "方向": mode})
        k.returns(
            水平=k.mul(k["半径"], k.inv(k.test(k["方向"], 3))),
            竖直=k.mul(k["半径"], k.inv(k.test(k["方向"], 2))),
        )
        return k.call("模糊方向")

    def gaussian(self, x, y, repeat=None, edge=None, box=False):
        # Stratified samples in both dimensions avoid the visible crosses a
        # small regular grid leaves along straight alpha edges.
        normal = NormalDist(0, 0.22)
        axis = [normal.inv_cdf((i + 0.5) / 17) for i in range(17)]
        points = [(u, axis[(5 * (i - 8) + 8) % 17], 0) for i, u in enumerate(axis)]
        if box:
            axis = (-0.75, -0.25, 0.25, 0.75)
            points = [(dx, dy, 0) for dx in axis for dy in axis]
        elif self.procedural:
            # Preserve the original shorter noise kernel and its doubled centre.
            points = [(-0.285, -0.22, 0), (0.285, 0.22, 0)]
            if self.kind == "GLOW":
                points.extend(((-0.16, 0.29, 0), (0.16, -0.29, 0)))
        loop = Loop(self, len(points))
        inputs = {"坐标": self.uv, "偏移": loop.vector(points), "水平": x, "竖直": y}
        if repeat is not None and repeat is not True:
            inputs["重复边缘"] = repeat
        k = Kernel(self, "模糊采样坐标", inputs)
        u, v, _ = k.parts(k["偏移"])
        p = k.combine(k.mul(k["水平"], u), k.mul(k["竖直"], v))
        uv = k.vec("MULTIPLY_ADD", p, self.texel, k["坐标"])
        k.returns(坐标=self.edges(k, uv, k["重复边缘"] if "重复边缘" in inputs else repeat))
        c, a = self.sample(k.call("采样偏移与边缘")[0])
        if self.procedural and not box:
            return loop.average(c, a, first=(self.color, self.opacity, 2))
        center = None if box else 8
        if edge is not None:
            c = loop.at(center, self.color, c, "RGBA")
            a = loop.at(center, self.opacity, a, "FLOAT")
            delta = self.vec("DISTANCE", self.color, c)
            w = self.inv(self.feather(delta, edge, self.maximum(0.0001, edge)))
            return loop.average(c, a, weight=w)
        return loop.average(c, a, center=center, radius=(x, y))


def blur(g):
    p, k = g.parameter, g.kind
    repeat = edge = None
    if k == "DIRECTIONAL" or k == "INTERLACE":
        angle = g.mul(p("方向", 0, -36000, 36000), math.pi / 180) if k == "DIRECTIONAL" else 0
        length = p("模糊长度", 0, 0, 10000) if k == "DIRECTIONAL" else g.mul(p("柔和度", 0, 0, 3), 3)
        x, y = g.mul(length, g.sine(angle)), g.mul(length, g.op("COSINE", angle))
        taps = 1 if g.procedural else 6
        loop = Loop(g, 2 * taps + 1)
        t = g.parts(loop.vector([(i / (2 * taps), 0, 0) for i in range(-taps, taps + 1)]))[0]
        c, a = g.sample(g.offset(g.mul(x, t), g.mul(y, t)))
        rgb, g.opacity = loop.average(c, a, center=taps, radius=length)
        return rgb
    if k == "CROSS":
        x = p("半径 X", 0, 0, 1000)
        y = p("半径 Y", 0, 0, 1000)
        repeat = g.checkbox("重复边缘像素")
        points = [
            (dx, dy, 0)
            for i in (0.25, 0.5, 0.75, 1)
            for dx, dy in ((i, 0), (-i, 0), (0, i), (0, -i))
        ]
        loop = Loop(g, len(points))
        dx, dy, _ = g.parts(loop.vector(points))
        c, a = g.sample(g.offset(g.mul(x, dx), g.mul(y, dy)), repeat)
        rgb, g.opacity = loop.average(c, a, radius=(x, y))
        return rgb
    if k in {"BLUR", "LEGACY_BLUR", "BOX_BLUR"}:
        radius = p("模糊半径" if k == "BOX_BLUR" else "模糊度", 0, 0, 30000)
        if k == "BOX_BLUR":
            radius = g.mul(radius, g.op("SQRT", g.div(p("迭代", 3, 1, 100), 3)))
        x, y = g.anisotropy(radius)
        if k != "LEGACY_BLUR":
            repeat = g.checkbox("重复边缘像素", True)
    elif k == "GLOW":
        threshold = g.mul(p("发光阈值", 60, 0, 100), 0.01)
        x = y = p("发光半径", 10, 0, 1000)
        intensity = p("发光强度", 1, 0, 100)
    elif k in {"UNSHARP", "SHARPEN"}:
        strength = g.mul(
            p("锐化量" if k == "SHARPEN" else "数量", 0 if k == "SHARPEN" else 50, 0, 1000), 0.01
        )
        x = y = 3 if k == "SHARPEN" else g.mul(p("半径", 1, 0, 500), 3)
        threshold = g.div(p("阈值", 0, 0, 255), 255) if k == "UNSHARP" else 0
    elif k == "LENS_BLUR":
        radius = p("模糊半径", 5, 0, 500)
        x = g.mul(radius, p("长宽比", 1, 0.1, 10))
        y = radius
        repeat = g.checkbox("重复边缘像素")
    elif k in {"BILATERAL", "SMART_BLUR", "DESPECKLE"}:
        rad = {"BILATERAL": 25, "SMART_BLUR": 3, "DESPECKLE": 1}[k]
        x = y = g.mul(p("半径", rad, 0, 1000), 3 if k == "DESPECKLE" else 1)
        thresh = p("阈值", {"BILATERAL": 3, "SMART_BLUR": 25, "DESPECKLE": 0}[k], 0, 255)
        edge = None if k == "DESPECKLE" else g.maximum(0.0001, g.mul(thresh, 0.01))
    else:
        raise ValueError("尚未实现此模糊方式")
    rgb, a = g.gaussian(x, y, repeat, edge, k == "BOX_BLUR")
    if k in {"UNSHARP", "SHARPEN", "DESPECKLE"}:
        diff = g.vec("SUBTRACT", g.color, rgb)
    if k in {"UNSHARP", "SHARPEN"}:
        mask = g.op("GREATER_THAN", g.vec("LENGTH", diff), threshold)
        return g.vec("ADD", g.color, g.scale(diff, g.mul(strength, mask)))
    if k == "DESPECKLE":
        mask = g.op("GREATER_THAN", g.vec("LENGTH", diff), g.div(thresh, 255))
        return g.mix(mask, g.color, rgb)
    if k in {"BILATERAL", "SMART_BLUR"}:
        return rgb
    if k == "GLOW":
        light = Kernel(g, "发光合成", {
            "底色": g.color, "原透明度": g.opacity, "辉光": rgb, "范围": a,
            "阈值": threshold, "强度": intensity,
        })
        luma = light.make("RGBToBW", light["辉光"]).outputs[0]
        bright = light.mul(light.feather(luma, light["阈值"], 0.25), light["强度"])
        light.returns(
            颜色=light.vec("ADD", light["底色"], light.scale(light["辉光"], bright)),
            透明度=light.clip(light.add(light["原透明度"], light.mul(bright, light["范围"]))),
        )
        result, g.opacity = light.call("亮度阈值与发光")
        return result
    g.opacity = a
    return rgb


def shadow(g, obj):
    p = g.parameter
    color = p("阴影颜色", (0, 0, 0))
    a = g.mul(p("不透明度", 50, 0, 100), 0.01)
    if g.kind == "SHADOW":
        offset = Kernel(g, "阴影偏移", {
            "坐标": g.uv, "方向": p("方向", 135, -36000, 36000), "距离": p("距离", 5, 0, 4000),
        })
        angle = offset.mul(offset["方向"], math.pi / 180)
        dx = offset.mul(-1, offset.mul(offset["距离"], offset.sine(angle)))
        dy = offset.mul(-1, offset.mul(offset["距离"], offset.op("COSINE", angle)))
        offset.returns(中心=offset.vec("MULTIPLY_ADD", offset.combine(dx, dy), g.texel, offset["坐标"]))
        center = offset.call("方向与距离")[0]
    else:
        w, h = obj["bae_size"]
        point = new_socket(g.t, "光源", "NodeSocketVector")
        point.default_value = (-w / 4, h / 4, 0)
        light = g.vec("MULTIPLY_ADD", g.start.outputs["光源"], (1 / w, 1 / h, 0), (0.5, 0.5, 0))
        spread = g.add(1, g.mul(0.01, p("投影距离", 10, 0, 100)))
        center = g.vec("ADD", light, g.scale(g.vec("SUBTRACT", g.uv, light), g.div(1, spread)))
    radius = p("柔和度", 0, 0, 30000 if g.kind == "SHADOW" else 100)
    only = g.checkbox("仅阴影")
    normal = NormalDist(0, 0.225)
    axis = [normal.inv_cdf((i + 0.5) / 25) for i in range(25)]
    points = [
        (x * g.texel[0], axis[(7 * (i - 12) + 12) % 25] * g.texel[1], 0)
        for i, x in enumerate(axis)
    ]
    loop = Loop(g, len(points))
    uv = g.vec("ADD", center, g.scale(loop.vector(points), radius))
    total = loop.total(g.sample(uv)[1], "覆盖度")
    edge = Kernel(g, "阴影覆盖度", {
        "采样之和": total, "复用次数": loop.repeats(radius), "阴影颜色": color,
    })
    tail = Loop(edge, 0, "复用同一采样")
    edge.wire(edge["复用次数"], tail.start.inputs[0])
    total = tail.total(edge["采样之和"], "覆盖度", edge["采样之和"])
    coverage = edge.mul(total, 1 / 25)
    # Fit the edge profile in display space without losing full coverage.
    dark = edge.inv(edge.clip(edge.mul(4, edge.make("RGBToBW", edge["阴影颜色"]).outputs[0])))
    lit = edge.inv(edge.pow(edge.clip(edge.inv(coverage)), 2.1))
    edge.returns(覆盖度=edge.choose(dark, coverage, lit))
    blend = Kernel(g, "投影合成", {
        "原色": g.color, "原透明度": g.opacity, "阴影颜色": color, "阴影透明度": a,
        "覆盖度": edge.call("阴影边缘与覆盖度")[0], "仅阴影": only,
    })
    shadow_alpha = blend.mul(blend["阴影透明度"], blend["覆盖度"])
    src = blend.mul(blend["原透明度"], blend.inv(blend["仅阴影"]))
    alpha = blend.add(src, blend.mul(blend.inv(src), shadow_alpha))
    mix = blend.div(src, blend.maximum(0.000001, alpha))
    blend.returns(颜色=blend.mix(mix, blend["阴影颜色"], blend["原色"]), 透明度=alpha)
    rgb, g.opacity = blend.call("图层与投影")
    return rgb


RADIALS = {"RADIAL_BLUR", "FAST_RADIAL", "CC_RADIAL_BLUR"}
POINTWISE = {"UNPREMULT", "SPACE", "KEYLIGHT"}
KINDS.update(channels.KINDS | RADIALS | POINTWISE | {"CHANNEL_BLUR"})


def radial_blur(g, obj):
    k = g.kind
    w, h = obj.get("bae_size", (1, 1))
    if k == "CC_RADIAL_BLUR":
        mode = g.option("类型", 2, ("旋转", "缩放"))
        qty = g.parameter("数量", 0, -250, 250)
    elif k == "RADIAL_BLUR":
        qty = g.parameter("数量", 10, 0, 1000)
    center = new_socket(g.t, "中心", "NodeSocketVector")
    center.default_value = (0, 0, 0)
    if k == "RADIAL_BLUR":
        mode = g.option("类型", 1, ("旋转", "缩放"))
    if k == "FAST_RADIAL":
        qty = g.parameter("数量", 50, 0, 100)
        dirn = g.option("缩放", 1, ("向外", "向内", "双向"))
        spin = 0
        qty = g.mul(qty, g.minus(1, g.mul(2, g.test(dirn, 2))))
    else:
        spin = g.test(mode, 1)
    cx, cy = g.parts(g.start.outputs["中心"])[:2]
    ox, oy = g.add(0.5, g.div(cx, w)), g.add(0.5, g.div(cy, h))
    x, y = g.mul(g.minus(g.xy[0], ox), w), g.mul(g.minus(g.xy[1], oy), h)
    points = []
    taps = 4 if g.procedural else 12
    for i in range(taps + 1):
        t = i / taps - 0.5
        angle = g.mul(g.mul(spin, qty), math.pi * t / 180)
        c = g.op("COSINE", angle)
        s = g.sine(angle)
        f = g.choose(g.test(dirn, 3), i / taps, t) if k == "FAST_RADIAL" else i / taps
        zoom = g.inv(g.mul(g.mul(g.mul(qty, 0.01), g.inv(spin)), f))
        px = g.add(ox, g.mul(g.div(g.minus(g.mul(x, c), g.mul(y, s)), w), zoom))
        py = g.add(oy, g.mul(g.div(g.add(g.mul(x, s), g.mul(y, c)), h), zoom))
        points.append(g.combine(px, py))
    loop = Loop(g, len(points))
    rgb, g.opacity = loop.average(*g.sample(loop.vector(points)))
    return rgb


def channel_blur(g):
    radii = [
        g.parameter(name, 0, 0, 32767)
        for name in ("红色模糊度", "绿色模糊度", "蓝色模糊度", "Alpha 模糊度")
    ]
    repeat = g.checkbox("重复边缘像素", True)
    x, y = g.anisotropy(1)
    channels = []
    for i, r in enumerate(radii):
        total = None
        for k in range(9):
            angle = (k - 1) * math.pi / 4
            distance = (0.21 if k % 2 else 0.42) if k else 0
            dx = g.mul(g.mul(r, x), math.cos(angle) * distance)
            dy = g.mul(g.mul(r, y), math.sin(angle) * distance)
            c, a = g.sample(g.offset(dx, dy), repeat) if k else (g.color, g.opacity)
            val = a if i == 3 else g.parts(c)[i]
            total = val if total is None else g.add(val, total)
        channels.append(g.div(total, 9))
    g.opacity = channels[-1]
    return g.combine(*channels[:3])


def pointwise(g):
    p = g.parameter
    if g.kind == "SPACE":
        from . import icc_fx

        return icc_fx.build(g)
    if g.kind == "UNPREMULT":
        bg = p("背景颜色", (0, 0, 0))
        crop = g.checkbox("剪切", True)
        color = g.scale(
            g.vec("SUBTRACT", g.color, g.scale(bg, g.inv(g.opacity))),
            g.div(1, g.maximum(0.00001, g.opacity)),
        )
        return g.mix(crop, color, g.vec("MINIMUM", g.vec("MAXIMUM", color, (0, 0, 0)), (1, 1, 1)))
    from . import keylight

    return keylight.build(g)


MATTES = {"CHOKE", "CHOKE_SIMPLE", "HARD_MATTE", "SOFT_MATTE", "KEY_CLEAN", "MINIMAX"}
STYLIZE = {"EMBOSS", "COLOR_EMBOSS", "BRUSH", "TOON", "EDGES"}
KINDS.update(MATTES | STYLIZE)


def ring(g, x, y):
    yield g.color, g.opacity
    for i in range(8):
        c, s = math.cos(i * math.pi / 4), math.sin(i * math.pi / 4)
        yield g.sample(g.offset(g.mul(x, c), g.mul(y, s)))


def extremum(g, samples, mode):
    rgb, a = samples[0]
    for c, b in samples[1:]:
        rgb = g.vec(mode, rgb, c)
        a = g.op(mode, a, b)
    return rgb, a


def minmax(g):
    op = g.option("操作", 2, ("最小值", "最大值", "先最小后最大", "先最大后最小"))
    r = g.parameter("半径", 0, 0, 32000)
    channel = g.option("通道", 1, ("颜色", "Alpha", "颜色和 Alpha", "红色", "绿色", "蓝色"))
    direction = g.option("方向", 1, ("水平和垂直", "水平", "垂直"))
    x, y = g.mul(r, g.inv(g.test(direction, 3))), g.mul(r, g.inv(g.test(direction, 2)))
    if g.procedural:
        # A cross estimates opening/closing from pairs of opposite rays.
        # It still distinguishes narrow horizontal and vertical structures.
        points = [(g.color, g.opacity)]
        for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1)):
            points.append(g.sample(g.offset(g.mul(x, dx), g.mul(y, dy)), repeat=True))
        low, a = extremum(g, points, "MINIMUM")
        high, b = extremum(g, points, "MAXIMUM")
        pairs = [[points[i], points[i + 2]] for i in (1, 2)]
        low_pair = extremum(g, [extremum(g, v, "MINIMUM") for v in pairs], "MAXIMUM")
        high_pair = extremum(g, [extremum(g, v, "MAXIMUM") for v in pairs], "MINIMUM")
        opening, c = extremum(g, [points[0], high_pair], "MINIMUM")
        closing, d = extremum(g, [points[0], low_pair], "MAXIMUM")
    else:
        points = list(ring(g, x, y))
        low, a = extremum(g, points, "MINIMUM")
        high, b = extremum(g, points, "MAXIMUM")
        # Opening and closing use two passes on a cross centered on each tap.
        q = [(0, 0), (0, 1), (0, -1), (1, 0), (-1, 0)]
        grid = {
            (0, 0): points[0],
            (1, 0): points[1],
            (0, 1): points[3],
            (-1, 0): points[5],
            (0, -1): points[7],
        }
        lows, highs = [], []
        for u, v in q:
            taps = []
            for du, dv in q:
                i, j = u + du, v + dv
                if (i, j) not in grid:
                    grid[i, j] = g.sample(g.offset(g.mul(x, i), g.mul(y, j)))
                taps.append(grid[i, j])
            lows.append(extremum(g, taps, "MINIMUM"))
            highs.append(extremum(g, taps, "MAXIMUM"))
        opening, c = extremum(g, lows, "MAXIMUM")
        closing, d = extremum(g, highs, "MINIMUM")
    rgb = g.mix(g.test(op, 2), low, high)
    rgb = g.mix(g.test(op, 3), rgb, opening)
    rgb = g.mix(g.test(op, 4), rgb, closing)
    val = g.choose(g.test(op, 2), a, b)
    val = g.choose(g.test(op, 3), val, c)
    val = g.choose(g.test(op, 4), val, d)
    include = g.maximum(g.test(channel, 2), g.test(channel, 3))
    g.opacity = g.choose(include, g.opacity, val)
    full = g.maximum(g.test(channel, 1), g.test(channel, 3))
    return g.combine(
        *(
            g.choose(g.maximum(full, g.test(channel, 4 + i)), src, changed)
            for i, (src, changed) in enumerate(zip(g.parts(g.color), g.parts(rgb)))
        )
    )


def matte(g):
    p = g.parameter
    if g.kind == "MINIMAX":
        return minmax(g)
    src = g.opacity

    def spread(radius, choke, soft):
        samples = list(ring(g, radius, radius))
        high = low = total = src
        for _, a in samples[1:]:
            high = g.maximum(high, a)
            low = g.minimum(low, a)
            total = g.add(total, a)
        edge = g.choose(g.op("GREATER_THAN", choke, 0), high, low)
        mixed = g.choose(g.clip(g.abs(choke)), g.div(total, len(samples)), edge)
        return g.feather(mixed, 0.5, g.maximum(0.0001, soft))

    if g.kind == "CHOKE_SIMPLE":
        view = g.option("视图", 1, ("最终输出", "遮罩"))
        amount = p("阻塞遮罩", 0, -100, 100)
        alpha = spread(g.abs(amount), g.op("SIGN", amount), 1)
        mode = g.test(view, 2)
        g.opacity = g.choose(mode, alpha, 1)
        return g.mix(mode, g.color, g.combine(alpha, alpha, alpha))
    if g.kind == "CHOKE":
        r1 = p("几何柔和度 1", 4, 0, 100)
        a1 = g.mul(0.01, p("阻塞 1", 75, -100, 100))
        z1 = p("灰色阶柔和度 1", 0.1, 0, 1)
        r2 = p("几何柔和度 2", 0, 0, 100)
        a2 = g.mul(0.01, p("阻塞 2", 0, -100, 100))
        z2 = p("灰色阶柔和度 2", 1, 0, 1)
        alpha = spread(r1, a1, z1)
        second = spread(r2, a2, z2)
        g.opacity = g.clip(g.add(alpha, g.minus(second, src)))
    elif g.kind in {"HARD_MATTE", "SOFT_MATTE"}:
        from . import refine

        return refine.build(g)
    else:
        from . import spill

        return spill.cleaner(g)
    return g.color


def stylize(g):
    p = g.parameter
    if g.kind in {"COLOR_EMBOSS", "EMBOSS"}:
        angle = g.mul(p("方向", 45, -36000, 36000), math.pi / 180)
        height = p("起伏", 1, 0, 100)
        contrast = g.mul(0.01, p("对比度", 100, 0, 1000))
        x = g.mul(g.sine(angle), height)
        y = g.mul(g.op("COSINE", angle), height)
        left, _ = g.sample(g.offset(x, y))
        right, _ = g.sample(g.offset(g.mul(-1, x), g.mul(-1, y)))
        diff = g.mul(
            g.minus(g.make("RGBToBW", left).outputs[0], g.make("RGBToBW", right).outputs[0]), contrast
        )
        base = g.color if g.kind == "COLOR_EMBOSS" else (0.214, 0.214, 0.214)
        color = g.vec("ADD", base, g.combine(diff, diff, diff))
    elif g.kind == "BRUSH":
        angle = g.mul(p("描边角度", 135, -36000, 36000), math.pi / 180)
        size = p("画笔大小", 2, 0.1, 250)
        length = p("描边长度", 5, 0, 1000)
        density = p("描边浓度", 1, 0, 5)
        randomness = p("描边随机性", 1, 0, 5)
        grid = g.vec("FLOOR", g.scale(g.vec("MULTIPLY", g.uv, (*g.size, 0)), g.div(1, size)))
        offset = g.mul(g.minus(g.white(grid), 0.5), randomness)
        angle = g.add(angle, offset)
        values = []
        for t in (-0.5, -0.25, 0, 0.25, 0.5):
            delta = g.mul(length, g.add(t, offset))
            x, y = g.mul(delta, g.sine(angle)), g.mul(delta, g.op("COSINE", angle))
            values.append((*g.sample(g.offset(x, y)), 1))
        paint, _ = g.average(values)
        color = g.mix(g.clip(density), g.color, paint)
    else:
        if g.kind == "TOON":
            mode = g.option("渲染", 3, ("填充", "边缘", "填充和边缘"))
            radius = p("细节半径", 8, 0, 300)
            threshold = g.mul(0.01, p("细节阈值", 10, 0, 100))
            smooth, _ = g.gaussian(radius, radius, edge=threshold)
            steps = p("阴影步骤", 8, 1, 256)
            blend = g.mul(0.01, p("阴影平滑度", 70, 0, 100))
            quant = g.scale(g.vec("FLOOR", g.scale(smooth, steps)), g.div(1, steps))
            fill = g.mix(blend, quant, smooth)
            weight = p("边缘增强", 1, 0, 50)
            width = p("宽度", 1.5, 0.01, 50)
            strength = g.mul(0.01, p("不透明度", 100, 0, 100))
        else:
            inv = g.checkbox("反转")
            width = 1
            weight = 1
        # Sobel gradients, with independent RGB components.

        def grad(offset):
            v = (0, 0, 0)
            for i, w in ((0, 2), (1, 1), (7, 1), (3, -1), (4, -2), (5, -1)):
                v = g.vec("ADD", v, g.scale(taps[(i + offset) % 8], w))
            return v

        if g.kind == "EDGES" and g.procedural:
            # Adjacent differences keep procedurally generated footage from
            # compiling eight full copies of the source texture shader.
            def adjacent(x, y):
                c, _ = g.sample(g.offset(x, y), repeat=1)
                return g.scale(g.vec("SUBTRACT", c, g.color), 4)

            width = p("描边宽度", 1, 0, 50)
            dx, dy = adjacent(width, 0), adjacent(0, width)
        else:
            taps = [c for c, _ in ring(g, width, width)][1:]
            dx, dy = grad(0), grad(2)
        mag = g.vec("ADD", g.vec("MULTIPLY", dx, dx), g.vec("MULTIPLY", dy, dy))
        edge = g.vec(
            "MINIMUM", g.scale(g.combine(*(g.op("SQRT", v) for v in g.parts(mag))), weight), (1, 1, 1)
        )
        neg = g.vec("SUBTRACT", (1, 1, 1), edge)
        if g.kind == "TOON":
            dark = g.clip(g.mul(strength, g.vec("LENGTH", edge)))
            outline = g.combine(g.inv(dark), g.inv(dark), g.inv(dark))
            both = g.scale(fill, g.inv(dark))
            return g.mix(g.test(mode, 1), g.mix(g.test(mode, 2), both, outline), fill)
        color = g.mix(inv, neg, edge)
    return g.mix(g.mul(0.01, p("与原始图像混合", 0, 0, 100)), color, g.color)


def build(obj, kind):
    code = catalog.PRESET_FILTERS.get(kind) or next(k for k, v in catalog.FX.items() if v == kind)
    t = bpy.data.node_groups.new(catalog.RECORDS[code].label, "ShaderNodeTree")
    try:
        g = Filter(t, kind, obj)
        from . import photofx, references
        from .timing import rate

        scene = references.scene_of(obj) or bpy.context.scene
        row = scene.bae.layers.get(obj.get("bae_id", ""))
        if kind in {
            "EDGES",
            "MINIMAX",
            "RADIAL_BLUR",
            "GLOW",
            "DIRECTIONAL",
            "BLUR",
            "LEGACY_BLUR",
            "DESPECKLE",
        }:
            from . import materials

            g.procedural = any(n.node_tree.get("bae_fractal") for n in materials.effects(obj))
        g.obj = obj
        g.fps = rate(scene)
        g.movie_fps = (
            row.media_fps
            if row and row.kind == "MOVIE"
            else rate(row.source)
            if row and row.source
            else g.fps
        )
        g.flat = bool(row and row.kind == "FLAT")
        g.movie = bool(row and row.kind == "MOVIE")
        g.frame = (scene.frame_current - row.origin) * 100 / row.stretch * g.movie_fps / g.fps if row else 0
        if kind in catalog.FILTER_MODULE:
            from importlib import import_module

            module = import_module("." + catalog.FILTER_MODULE[kind], __package__)
            color = module.build(g)
        elif kind == "DENOISE":
            from . import denoise

            color = denoise.build(g)
        elif kind in photofx.KINDS:
            color = photofx.build(g)
        elif kind in channels.KINDS:
            color = channels.build(g)
        elif kind in layerfx.SHADOWS:
            color = shadow(g, obj)
        elif kind in RADIALS:
            color = radial_blur(g, obj)
        elif kind == "CHANNEL_BLUR":
            color = channel_blur(g)
        elif kind in MATTES:
            color = matte(g)
        elif kind in STYLIZE:
            color = stylize(g)
        elif kind in POINTWISE:
            color = pointwise(g)
        else:
            color = blur(g)
        g.finish(color)
    except Exception:
        prior = list(sampling.samplers(t))
        nested = {
            n.node_tree
            for n in t.nodes
            if getattr(n, "node_tree", None) and n.node_tree.get("bae_iteration")
        }
        bpy.data.node_groups.remove(t)
        for group in nested:
            if not group.users:
                bpy.data.node_groups.remove(group)
        sampling.cleanup(prior)
        raise
    return t
