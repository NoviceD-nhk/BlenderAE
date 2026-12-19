# SPDX-License-Identifier: GPL-3.0-or-later
"""Small control groups used by multi-effect image presets."""

import math

from . import channels
from .effect_time import seconds
from .projector import RAD, combine_over, describe


def shadow_stack(g):
    offsets = []
    opacity = []
    colors = []
    for i, (c, d) in enumerate((((0, 0, 0), 13), ((1, 0, 0), 10), ((0.224, 0, 0.666), 8)), 1):
        colors.append(g.parameter(f"阴影颜色 {i}", c))
        opacity.append(channels.opacity(g, f"不透明度 {i}", 100 if i < 3 else 96.67))
        angle = g.mul(RAD, g.parameter(f"方向 {i}", 180, -36000, 36000))
        dist = g.parameter(f"距离 {i}", d, 0, 4000)
        offsets.append(
            g.vec(
                "MULTIPLY",
                g.scale(g.combine(g.mul(-1, g.sine(angle)), g.mul(-1, g.op("COSINE", angle))), dist),
                g.texel,
            )
        )
        for label, unit in (("阴影颜色", None), ("不透明度", "%"), ("方向", "°"), ("距离", "px")):
            describe(g, f"{label} {i}", unit, f"投影 {i}")

    # Each shadow receives the accumulated matte of the preceding shadows.
    # The three sharp shadows only need 7 additional upstream samples.
    def matte(uv, count):
        if count == 0:
            return g.sample(uv)[1]
        a = matte(uv, count - 1)
        b = matte(g.vec("ADD", uv, offsets[count - 1]), count - 1)
        return channels.percent_mix(g, g.mul(b, opacity[count - 1]), a)

    color = g.color
    for i in range(3):
        shape = matte(g.vec("ADD", g.uv, offsets[i]), i)
        color, g.opacity = combine_over(g, color, g.opacity, colors[i], g.mul(opacity[i], shape))
    return color


def halo(g):
    highlight = g.parameter("发光颜色", (1, 1, 1))
    dark = g.parameter("阴影颜色", (0, 0, 0))
    radius = g.parameter("柔和度", 20, 0, 1000)
    strength = channels.opacity(g, "发光不透明度", 100)
    depth = channels.opacity(g, "投影不透明度", 100)
    describe(g, ("发光不透明度", "投影不透明度"), "%")

    # Sample two concentric penumbras directly to keep the shader small.
    def ring(r):
        total = 0
        for i in range(20):
            theta = i * 2.39996323
            length = math.sqrt(-math.log(1 - (i + 0.5) / 20)) * r
            delta = g.scale(
                (math.cos(theta) * length * g.texel[0], math.sin(theta) * length * g.texel[1], 0), radius
            )
            total = g.add(total, g.sample(g.vec("ADD", g.uv, delta))[1])
        return g.mul(total, 1 / 20)

    bright = g.mul(strength, ring(0.34))
    shadow = g.mul(depth, g.inv(g.pow(g.inv(ring(0.64)), 2)))
    color, a = combine_over(g, g.color, g.opacity, highlight, bright)
    color, g.opacity = combine_over(g, color, a, dark, shadow)
    return color


def inset(g):
    edge = g.mul(g.parameter("裁切", 5, 0, 49.99), 0.01)
    describe(g, "裁切", "%")
    u, v = g.xy
    x = g.mul(g.minus(g.minimum(u, g.inv(u)), edge), g.size[0])
    y = g.mul(g.minus(g.minimum(v, g.inv(v)), edge), g.size[1])
    d = g.minimum(x, y)
    c = g.color
    if g.kind == "FRAME_INSET":
        width = g.parameter("边框宽度", min(8, min(g.size) / 14), 0, 500)
        describe(g, "边框宽度", "px")
        border = g.parameter("边框颜色", (0.783, 0.783, 0.783))
        light = g.choose(g.op("LESS_THAN", x, y), g.op("GREATER_THAN", v, 0.5), g.op("LESS_THAN", u, 0.5))
        rim = g.mix(light, (0.5, 0.5, 0.5), (1, 1, 1))
        paint = g.mix(g.feather(d, 2, 1), g.vec("MULTIPLY", border, rim), border)
        inner = g.feather(d, width, 1)
        c = g.mix(inner, paint, c)
        g.opacity = g.choose(inner, 1, g.opacity)
    else:
        radius = g.parameter("撕边宽度", min(14, min(g.size) / 15), 0, 500)
        describe(g, "撕边宽度", "px")
        # A shadow below this rim can evaluate it 25 times per fragment.
        # A short sum of waves avoids compiling 25 full fractal textures.
        phase = g.parameter("演化", 0, -500, 500)
        freq = g.parameter("比例", 28, 1, 800)
        q = g.scale(g.uv, freq)
        field = 0.5
        for vx, vy, mix in ((3.9, 2.51, 0.19), (-6.47, 9.3, 0.13), (17.2, 18.3, 0.08), (-29.1, 44.1, 0.07)):
            value = g.vec("DOT_PRODUCT", q, (vx, vy, 0))
            field = g.add(field, g.mul(mix, g.sine(g.add(value, phase))))
        d = g.add(d, g.mul(radius, g.minus(0.5, field)))
    g.opacity = g.mul(g.opacity, g.feather(d, 0, 1))
    return c


def scoop(g):
    axis = g.option("位置", 1, ("左侧", "下方"))
    width = g.mul(0.01, g.parameter("范围", 33.33, 0, 100))
    bend = g.mul(0.01, g.parameter("曲度", 9, -100, 100))
    stagger = g.mul(0.01, g.parameter("层间距", 2.4, 0, 40))
    feather = g.parameter("羽化", 3, 0, 500)
    slide = g.mul(0.01, g.parameter("进度", 100, 0, 100))
    describe(g, ("范围", "曲度", "层间距", "进度"), "%")
    u, v = g.xy
    flip = g.test(axis, 2)
    cross = g.choose(flip, v, u)
    pos = g.choose(flip, u, v)
    scale = g.choose(flip, g.size[0], g.size[1])
    shape = g.mul(bend, g.sine(g.mul(math.pi, cross)))
    alpha = 0
    for i in range(4):
        t = g.clip(g.minus(g.mul(slide, 1.3), 0.1 * i))
        extent = g.minus(width, g.mul(stagger, i))
        end = g.choose(t, -0.16, g.minus(extent, shape))
        fill = g.feather(g.mul(scale, g.minus(end, pos)), 0, feather)
        alpha = channels.percent_mix(g, g.mul(0.95 if i == 3 else 0.5, fill), alpha)
    g.opacity = g.mul(g.opacity, alpha)
    return g.color


def hand(g):
    amount = g.parameter("数量", 8, 0, 1000)
    size = g.parameter("大小", 50, 0.1, 2000)
    fps = g.parameter("更新频率", 8, 0.1, 120)
    seed = g.parameter("随机种子", 1500, 0, 1e4)
    describe(g, ("大小", "数量"), "px")
    describe(g, "更新频率", "帧/秒")
    time = g.add(seed, g.op("FLOOR", g.mul(seconds(g), fps)))
    pos = g.vec("MULTIPLY", g.uv, (*g.size, 0))
    noise = g.noise(pos, g.div(1, size), 2, 0.6, time, 0, True)
    fine = g.noise(pos, g.div(4, size), 2, 0.55, time, 0, True)
    warp = g.vec("SUBTRACT", g.mix(0.27, noise, fine), (0.5, 0.5, 0.5))
    delta = g.vec("MULTIPLY", g.scale(warp, g.mul(2.8, amount)), g.texel)
    color, g.opacity = g.sample(g.vec("ADD", g.uv, delta), 1)
    return color


def lower_sat(g):
    limit = channels.opacity(g, "范围", 35)
    strength = g.parameter("饱和度", 1.85, 0, 4)
    describe(g, "范围", "%")
    blend = g.inv(g.feather(g.xy[1], limit, channels.opacity(g, "过渡宽度", 24)))
    h, s, l = g.split_color(g.color, "HSL")
    saturation = g.mul(s, g.choose(blend, 1, strength))
    return g.colorize((h, g.clip(saturation), l), "HSL")


def build(g):
    return {
        "SHADOW_STACK": shadow_stack,
        "HALO_SHADOW": halo,
        "FRAME_INSET": inset,
        "TORN_INSET": inset,
        "SCOOP": scoop,
        "HAND_DRAWN": hand,
        "LOWER_SATURATION": lower_sat,
    }[g.kind](g)
