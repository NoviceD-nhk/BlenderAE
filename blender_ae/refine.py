# SPDX-License-Identifier: GPL-3.0-or-later
"""Refine matte coverage and repair foreground colors on the owning layer."""

import math
from functools import reduce

from . import basic_color, timefx
from .basic_color import blend
from .kernel import Kernel

KINDS = {"HARD_MATTE", "SOFT_MATTE"}
SWITCHES = {"更多运动模糊", "使用运动模糊", "净化边缘颜色"}


def controls(g, soft):
    g.t["bae_basic_color"] = True
    values = {}
    group = condition = ""

    def add(name, default, high=100, unit="%", low=0, choices=()):
        if choices:
            socket = g.option(name, default, choices)
        elif isinstance(default, bool):
            socket = g.checkbox(name, default)
        elif unit == "帧":
            socket = timefx.integer(g, name, default, low, high)
            unit = ""
        else:
            socket = g.parameter(name, default, low, high)
        if choices or isinstance(default, bool):
            unit = ""
        basic_color.describe(g, name, unit, 0.5, group, condition)
        values[name] = g.mul(socket, 0.01) if unit == "%" else socket

    if soft:
        add("计算边缘细节", True)
        condition = "计算边缘细节=1"
        add("其他边缘半径", 10, 250, "px")
        add("查看边缘区域", False)
        condition = ""
        add("平滑", 0, 50, "px")
    add("羽化", 0 if soft else 2, 1000, "px")
    add("对比度", 0 if soft else 80)
    add("移动边缘", 0, low=-100)
    if soft:
        # The second ID in AE's popup is a separator, not another algorithm.
        add("震颤减少", 1, choices=("关闭", "—", "更详细", "更平滑（更慢）"))
    add("减少震颤", 50, 400 if soft else 100)
    switch = "更多运动模糊" if soft else "使用运动模糊"
    group = "运动模糊"
    add(switch, not soft)
    condition = switch + "=1"
    add("每帧样本", 8, 128, "帧", 2)
    add("快门角度", 180, 720, "°", 1)
    add("较高品质", False)
    condition = ""
    group = "净化"
    add("净化边缘颜色", True)
    condition = "净化边缘颜色=1"
    add("数量", 100)
    add("扩展平滑的地方", False)
    add("增大半径", 0, 80, "px")
    add("查看地图", False)
    values["运动模糊"] = values[switch]
    return values


def samples(g, radius, count=8):
    # Alternate inner and outer radii for a disk-like footprint. Distances
    # remain in source pixels regardless of the object's scale or the camera.
    size = g.combine(g.mul(radius, g.texel[0]), g.mul(radius, g.texel[1]))
    for i in range(count):
        theta = i * math.tau / count
        r = 0.45 if count > 4 and i % 2 else 1.0
        direction = (math.cos(theta) * r, math.sin(theta) * r, 0.0)
        yield g.sample(g.vec("MULTIPLY_ADD", size, direction, g.uv), repeat=True)


def estimate(g, area, foreground):
    rgb = (0.0, 0.0, 0.0)
    total = 0.0
    for color, a in area:
        weight = a if foreground else g.inv(a)
        weight = g.mul(weight, weight)
        weight = g.mul(weight, weight)
        total = g.add(total, weight)
        rgb = g.vec("ADD", rgb, g.scale(color, weight))
    return g.scale(rgb, g.div(1, g.maximum(total, 0.00001))), g.clip(total)


def analyze(g, area, label):
    # Keep the texture samples in the outer graph so upstream effects and
    # video clocks can reconnect. Both footprints share this color estimator.
    fields = {
        f"{key} {i + 1}": value
        for i, sample in enumerate(area)
        for key, value in zip(("颜色", "遮罩"), sample)
    }
    if not hasattr(g, "edge_kernel"):
        k = g.edge_kernel = Kernel(g, "遮罩 · 估计前景与背景", fields)
        points = [(k[f"颜色 {i + 1}"], k[f"遮罩 {i + 1}"]) for i in range(len(area))]
        fg, valid = estimate(k, points, True)
        bg, _ = estimate(k, points, False)
        low = reduce(k.minimum, (a for _, a in points))
        high = reduce(k.maximum, (a for _, a in points))
        k.returns(前景=fg, 背景=bg, 可信度=valid, 最低=low, 最高=high)
    return g.edge_kernel.call(label, **fields)


def fraction(g, alpha):
    return g.clip(g.mul(4, g.mul(alpha, g.inv(alpha))))


def detail(g, p):
    """Fit the input color between locally estimated background and foreground."""
    radius = p["其他边缘半径"]
    raw = g.opacity
    area = list(samples(g, radius))
    fg, bg, _, low, high = analyze(g, area, "边缘区域")
    low, high = g.minimum(low, raw), g.maximum(high, raw)
    support = g.mul(p["计算边缘细节"], g.clip(radius))
    near = g.mul(support, g.clip(g.mul(3, g.minus(high, low))))
    axis = g.vec("SUBTRACT", fg, bg)
    source = g.vec("SUBTRACT", g.color, bg)
    length = g.vec("DOT_PRODUCT", axis, axis)
    alpha = g.clip(g.div(g.vec("DOT_PRODUCT", source, axis), g.maximum(0.00001, length)))
    confidence = g.div(length, g.add(0.03, length))
    # A foreground/background model cannot explain an unrelated third
    # color. Downweight it instead of eroding hair through a color boundary.
    residual = g.vec("SUBTRACT", source, g.scale(axis, alpha))
    confidence = g.div(confidence, g.add(1, g.mul(32, g.vec("DOT_PRODUCT", residual, residual))))
    # Respect solid interiors and empty background. Straight RGB on pixels
    # with no prior coverage is not reliable enough to create foreground.
    strength = g.mul(near, g.mul(fraction(g, raw), g.mul(0.65, confidence)))
    return g.choose(strength, raw, alpha), near


def shape(g, p, raw):
    smooth = p.get("平滑", 0.0)
    shift = p["移动边缘"]
    blur = g.add(p["羽化"], g.mul(smooth, 0.6))
    radius = reduce(g.maximum, (1.0, g.mul(5, g.abs(shift)), g.mul(0.8, blur)))
    area = list(samples(g, radius))
    low = reduce(g.minimum, (a for _, a in area), raw)
    high = reduce(g.maximum, (a for _, a in area), raw)
    mean = g.mul(0.1, reduce(g.add, (a for _, a in area), g.mul(raw, 2)))
    alpha = g.choose(g.clip(g.mul(0.55, blur)), raw, mean)
    target = g.choose(g.op("GREATER_THAN", shift, 0), low, high)
    coverage = g.choose(g.clip(g.mul(1.5, g.abs(shift))), alpha, target)
    return g.feather(coverage, 0.5, g.inv(p["对比度"]))


def animate(g, p, alpha, soft):
    """Estimate frame-to-frame coverage in source time and integrate the shutter."""
    if not (getattr(g, "flat", False) or getattr(g, "movie", False)):
        return alpha, g.color, 0.0, 0.0
    g.t["bae_temporal"] = True
    (prev, c0), (nxt, c1) = (timefx.tap(g, i) for i in (-1, 1))
    mean = g.mul(0.5, g.add(c0, c1))
    amount = p["减少震颤"]
    if soft:
        more = g.test(p["震颤减少"], 4)
        detailed = g.test(p["震颤减少"], 3)
        factor = g.mul(g.add(detailed, more), g.div(amount, g.add(amount, 0.65)))
    else:
        factor = amount
        more = 0.0
    delta = g.abs(g.minus(c0, c1))
    different = g.maximum(delta, g.vec("DISTANCE", prev, nxt))
    # Favor the current frame when changes look like subject movement.
    protection = g.clip(g.mul(different, g.choose(more, 1.5, 0.55)))
    stabilized = g.choose(g.mul(factor, g.inv(protection)), alpha, mean)
    correction = g.abs(g.minus(stabilized, alpha))
    shutter = g.div(p["快门角度"], 360.0)
    count = p["每帧样本"]
    # Closed-form sums over N shutter samples. The fast path interpolates
    # linearly towards each adjacent frame. High quality fits a quadratic
    # through all three frames and samples it at centered intervals.
    odd = g.op("MODULO", count, 2.0)
    intervals = g.minus(count, 1.0)
    linear = g.mul(g.mul(0.25, shutter), g.div(g.minus(g.mul(count, count), odd), g.mul(count, intervals)))
    quadratic = g.mul(g.div(g.mul(shutter, shutter), 12.0), g.inv(g.div(1.0, g.mul(count, count))))
    movement = g.clip(g.mul(g.mul(2.0, different), p["运动模糊"]))
    weight = g.mul(movement, g.choose(p["较高品质"], linear, quadratic))
    output = g.choose(weight, stabilized, mean)
    adj = g.scale(g.vec("ADD", g.scale(prev, c0), g.scale(nxt, c1)), 0.5)
    added = g.scale(adj, weight)
    now = g.scale(g.color, g.mul(stabilized, g.inv(weight)))
    unpremul = g.scale(g.vec("ADD", added, now), g.div(1.0, g.maximum(0.00001, output)))
    color = blend(g, g.op("GREATER_THAN", weight, 0.0), g.color, unpremul)
    return output, color, correction, g.abs(g.minus(output, stabilized))


def build(g):
    soft = g.kind == "SOFT_MATTE"
    p = controls(g, soft)
    raw = g.opacity
    source, area = detail(g, p) if soft else (raw, 0.0)
    resized = shape(g, p, source)
    alpha, color, stabilized, blurred = animate(g, p, resized, soft)
    radius = g.add(p["增大半径"], g.maximum(1.0, g.mul(p["羽化"], 0.8)))
    nearby = list(samples(g, radius))
    fg, _, available, low, _ = analyze(g, nearby, "净化区域")
    spread = g.clip(g.mul(p["增大半径"], g.maximum(0.0, g.minus(alpha, low))))
    extend = g.mul(p["扩展平滑的地方"], stabilized)
    edge = reduce(
        g.maximum,
        (fraction(g, alpha), fraction(g, raw), g.abs(g.minus(resized, raw)), extend, blurred, spread),
    )
    mask = g.clip(g.mul(p["净化边缘颜色"], g.mul(edge, available)))
    # Newly exposed pixels need foreground colors even where the source was empty.
    fill = g.mul(available, g.mul(g.inv(g.clip(g.mul(raw, 1000))), g.op("GREATER_THAN", resized, 0.0001)))
    color = blend(g, g.maximum(fill, g.mul(mask, p["数量"])), color, fg)
    atlas = g.mul(p["净化边缘颜色"], p["查看地图"])
    inspect = g.mul(p.get("计算边缘细节", 0), p.get("查看边缘区域", 0))
    diagnostic = g.maximum(atlas, inspect)
    value = g.choose(inspect, mask, area)
    g.opacity = g.choose(diagnostic, alpha, 1.0)
    return blend(g, diagnostic, color, g.combine(value, value, value))
