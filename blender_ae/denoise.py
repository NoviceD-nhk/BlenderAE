# SPDX-License-Identifier: GPL-3.0-or-later
"""Multiscale grain removal using measured channel deviations and weighted residuals."""

import math

from . import grain_view, timefx
from .basic_color import blend
from .kernel import Kernel
from .keylight import brightness, bw
from .projector import describe

RGB = ("红色", "绿色", "蓝色")
ONE = (1.0, 1.0, 1.0)
SMALL = (0.0001,) * 3


def affinity(k):
    """Bilateral influence is joint in color mode and independent in mono mode."""
    difference = k.vec("SUBTRACT", k["邻近颜色"], k["当前颜色"])
    normalized = k.vec("DIVIDE", difference, k["容差"])
    y = brightness(k, normalized)
    chroma = k.vec("SUBTRACT", normalized, bw(k, y))
    color = k.vec("ADD", bw(k, y), k.scale(chroma, k["色度权重"]))
    energy = k.mul(k.vec("DOT_PRODUCT", color, color), 1 / 3)
    separate = k.vec("MULTIPLY", normalized, normalized)
    dist2 = blend(k, k["独立通道"], bw(k, energy), separate)
    fourth = k.vec("MULTIPLY", dist2, dist2)
    protection = k.vec("DIVIDE", ONE, k.vec("ADD", ONE, fourth))
    weight = k.scale(protection, k.mul(k["邻近权重"], k["透明度"]))
    k.returns(修正=k.vec("MULTIPLY", difference, weight), 权重=weight)


def spatial(g, sigma):
    amount = g.parameter("杂色深度减低", 1, 0, 100)
    passes = timefx.integer(g, "遍数", 3, 1, 6)
    single = g.test(g.option("模式", 1, ("多通道", "单通道")), 2)
    names = [name + "杂色深度减低" for name in RGB]
    controls = g.combine(*(g.parameter(name, 1, 0, 100) for name in names))
    chroma = g.parameter("色度抑制", 1, 0, 10)
    texture = g.parameter("纹理", 0.1, 0, 1)
    bias = g.parameter("杂点大小偏差", 0, -1, 1)
    flat = g.parameter("清理固态区域", 0, 0, 1)
    describe(g, ("杂色深度减低", "遍数", "模式"), section="杂色深度减低设置")
    describe(g, names, section="通道杂色深度减低")
    describe(g, ("色度抑制", "纹理", "杂点大小偏差", "清理固态区域"), section="微调")
    # Do not let a silent channel (or its zero gain) suppress the other
    # two. The last mix separately guarantees exact passthrough at zero.
    gain = g.scale(controls, amount)
    threshold = g.vec(
        "MULTIPLY", g.vec("MAXIMUM", sigma, (0.001,) * 3), g.vec("MAXIMUM", gain, (0.05,) * 3)
    )
    tolerance = g.vec("MAXIMUM", SMALL, g.scale(threshold, g.add(3, g.mul(flat, 3))))
    c = g.div(2, g.add(chroma, 1))
    k = Kernel(
        g,
        "移除颗粒 · 颜色与细节权重",
        {
            "邻近颜色": g.color,
            "当前颜色": g.color,
            "容差": tolerance,
            "色度权重": c,
            "独立通道": single,
            "邻近权重": 1.0,
            "透明度": g.opacity,
        },
    )
    affinity(k)
    total = ONE
    delta = (0.0, 0.0, 0.0)
    # Four directions per octave plus diagonals on the finest grid. Sparse
    # samples bound the cost on large sources. Every tap is evaluated after
    # upstream effects and before the layer's own transform and blending.
    compositor = g.t.bl_idname == "CompositorNodeTree"
    for octave in range(6):
        limit = g.op("GREATER_THAN", passes, octave + 0.5)
        preference = g.add(1, g.mul(bias, (octave / 5 - 0.5) * 1.8))
        w = g.mul(g.mul(preference, limit), 0.58**octave)
        radius = 2**octave
        count = 8 if octave == 0 else 4
        for i in range(count):
            angle = i * math.tau / count + (math.pi * 0.25 if octave % 2 else 0.0)
            dx, dy = round(math.cos(angle) * radius), round(math.sin(angle) * radius)
            if compositor:
                color, a = g.neighbor(dx, dy)
            else:
                uv = g.vec("ADD", g.uv, (dx * g.texel[0], dy * g.texel[1], 0))
                color, a = g.sample(uv, repeat=True)
            contribution, mass = k.call(
                f"第 {octave + 1} 遍 · {i + 1}", 邻近颜色=color, 透明度=a, 邻近权重=w
            )
            total = g.vec("ADD", total, mass)
            delta = g.vec("ADD", delta, contribution)
    smooth = g.vec("DIVIDE", delta, total)
    strength = g.scale(g.vec("MINIMUM", ONE, gain), g.inv(texture))
    return g.vec("ADD", g.color, g.vec("MULTIPLY", strength, smooth))


def temporal(g, src, sigma):
    on = g.checkbox("启用")
    amount = g.mul(0.01, g.parameter("时间滤波数量", 100, 0, 100))
    sensitivity = g.parameter("运动敏感度", 0.9, 0, 1)
    describe(g, ("启用", "时间滤波数量", "运动敏感度"), section="时间滤波")
    describe(g, "时间滤波数量", "%")
    if not (g.movie or g.flat):
        return src
    g.t["bae_temporal"] = True
    threshold = g.add(0.002, g.mul(sensitivity, g.add(0.12, g.mul(4, brightness(g, sigma)))))
    total = 1.0
    accum = src
    for i in (-1, 1):
        rgb, a = timefx.tap(g, i)
        difference = g.div(g.vec("DISTANCE", src, rgb), threshold)
        weight = g.div(a, g.add(1.0, g.op("POWER", difference, 4.0)))
        accum = g.vec("ADD", accum, g.scale(rgb, weight))
        total = g.add(total, weight)
    return blend(g, g.mul(on, amount), src, g.scale(accum, g.div(1.0, total)))


def sharpen(g, src):
    amount = g.parameter("锐化数量", 0, 0, 5)
    radius = g.parameter("半径", 1, 0, 24)
    threshold = g.parameter("阈值", 0, 0, 1)
    describe(g, ("锐化数量", "半径", "阈值"), section="钝化蒙版")
    describe(g, "半径", "px")
    pairs = [(g.color, g.opacity, 2)]
    for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1)):
        uv = g.offset(g.mul(radius, dx), g.mul(radius, dy))
        pairs.append((*g.sample(uv, repeat=True), 1))
    blurred, _ = g.average(pairs)
    detail = g.vec("SUBTRACT", src, blurred)
    gate = g.op("GREATER_THAN", g.vec("LENGTH", detail), threshold)
    return g.vec("ADD", src, g.scale(detail, g.mul(g.clip(radius), g.mul(gate, amount))))


def build(g):
    view = grain_view.View(g)
    sigma = view.sampling()
    color = spatial(g, sigma)
    if g.t.bl_idname == "ShaderNodeTree":
        color = temporal(g, color, sigma)
    return view.output(sharpen(g, color))
