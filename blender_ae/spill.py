# SPDX-License-Identifier: GPL-3.0-or-later
"""Despill and alpha recovery in the layer's own coordinate system."""

import math

from . import basic_color, keylight, sampling
from .deform import new_socket

LINK = "关联屏幕颜色"
SCREEN = sampling.INPUT + "屏幕颜色"
ULTRA = "极致设置"


def route(tree, stack):
    """Link to the closest active Keylight without baking its animated color."""
    key = None
    for node in stack:
        if node.get("kind") == "KEYLIGHT" and not node.mute:
            key = node
        if node.get("kind") != "SPILL" or not (socket := node.inputs.get(SCREEN)):
            continue
        source = None
        if key and (control := key.inputs.get("屏幕颜色")):
            source = sampling.connect_parameter(key, control)
        if socket.is_linked and socket.links[0].from_socket != source:
            tree.links.remove(socket.links[0])
        if source and not socket.is_linked:
            tree.links.new(source, socket)


def shown(node, name):
    if name not in {LINK, "抠像颜色"}:
        return True
    attached = node.inputs.get(SCREEN) and node.inputs[SCREEN].is_linked
    if name == LINK:
        return attached
    return not (attached and node.inputs.get(LINK) and node.inputs[LINK].default_value)


def spill(g):
    """Reduce color excess along the inferred or selected screen axis."""
    src = g.color
    g.t["bae_basic_color"] = True
    mode = g.option("方法", 1, ("标准", "极致"))
    basic_color.describe(g, "方法", step=0.15)
    strength = g.mul(0.01, g.parameter("抑制", 100, 0, 100))
    basic_color.describe(g, "抑制", "%")

    def control(label, default):
        if isinstance(default, bool):
            p = g.checkbox(label, default)
            unit, step = "", 0.15
        elif isinstance(default, tuple):
            p = g.parameter(label, default)
            unit, step = "", 0.005
        else:
            p = g.mul(0.01, g.parameter(label, default, 0, 100))
            unit, step = "%", 0.5
        basic_color.describe(g, label, unit, step, ULTRA, "方法=2")
        return p

    follow = control(LINK, False)
    key = control("抠像颜色", (0, 1, 0))
    tolerance = control("容差", 50)
    desat = control("降低饱和度", 50)
    reach = control("溢出范围", 50)
    correct = control("溢出颜色校正", 50)
    luma = control("亮度校正", 0)
    relay = new_socket(g.t, SCREEN, "NodeSocketColor")
    relay.default_value = (0, 0, 0, 1)
    relay.hide_value = True
    ref = g.start.outputs[SCREEN]
    active = g.op("GREATER_THAN", g.vec("LENGTH", ref), 0.00001)
    ultra = g.test(mode, 2)
    # A standalone effect infers green vs. blue locally. The preset can
    # protect blue clothing on green screens (and vice versa) using the key.
    _, green, blue = g.parts(src)
    fallback = g.combine(0, green, blue)
    detected = keylight.blend(g, active, fallback, ref)
    chosen = keylight.blend(g, g.mul(follow, active), key, ref)
    screen = keylight.blend(g, ultra, detected, chosen)
    main, a, b = keylight.partition(g, screen)
    hot, x, y = (keylight.channel(g, src, axis) for axis in (main, a, b))
    high, low = g.maximum(x, y), g.minimum(x, y)
    valid = g.op("GREATER_THAN", keylight.channel(g, screen, main), 0.000001)
    excess = g.maximum(0, g.minus(hot, high))
    mid = g.mul(0.5, g.add(high, low))
    green_blue = g.op("GREATER_THAN", hot, high)
    limit = g.choose(g.mul(tolerance, 0.8), high, mid)
    margin = g.mul(g.mul(reach, 0.5), g.maximum(0.02, g.minus(hot, low)))
    mask = g.clip(g.div(g.minus(hot, limit), g.maximum(margin, 0.0001)))
    trim = g.mul(
        g.mul(mask, g.minimum(1, g.mul(reach, 2))),
        g.mul(correct, g.mul(2, g.maximum(0, g.minus(hot, limit)))),
    )
    standard = g.add(excess, g.mul(0.2, g.mul(green_blue, g.minus(high, mid))))
    cut = g.minimum(g.maximum(0, hot), g.choose(ultra, standard, trim))
    clean = g.vec("SUBTRACT", src, g.scale(main, cut))
    light = keylight.brightness(g, src)
    grey = keylight.bw(g, keylight.brightness(g, clean))
    reduced = keylight.blend(g, g.mul(mask, g.mul(desat, g.inv(g.clip(g.opacity)))), clean, grey)
    lift = g.mul(luma, g.minus(light, keylight.brightness(g, reduced)))
    corrected = g.vec("ADD", reduced, keylight.bw(g, lift))
    return keylight.blend(g, g.mul(strength, valid), src, keylight.blend(g, ultra, clean, corrected))


def neighbors(g, radius, count=8):
    for i in range(count):
        theta = i * (math.tau / count)
        step = g.mul(radius, 0.25 if i % 2 else 0.72)
        x, y = [g.mul(g.mul(step, g.texel[j]), v) for j, v in enumerate((math.cos(theta), math.sin(theta)))]
        yield g.sample(g.vec("ADD", g.uv, g.combine(x, y)), repeat=True)


def stabilize(g, alpha, strength):
    """Temporal median, attenuated at moving or newly revealed boundaries."""
    if not (getattr(g, "movie", False) or getattr(g, "flat", False)):
        return alpha
    from . import timefx

    g.t["bae_temporal"] = True
    (c0, prev), (c1, nxt) = (timefx.tap(g, i) for i in (-1, 1))
    low, high = g.minimum(prev, nxt), g.maximum(prev, nxt)
    mid = g.maximum(low, g.minimum(high, alpha))
    across = g.vec("DISTANCE", c0, c1)
    current = g.vec("DISTANCE", g.color, g.scale(g.vec("ADD", c0, c1), 0.5))
    same = g.inv(g.clip(g.mul(2, g.maximum(across, current))))
    weight = g.mul(same, g.inv(g.clip(g.mul(1.5, g.minus(high, low)))))
    return g.choose(g.mul(strength, weight), alpha, mid)


def cleaner(g):
    """Recover soft edge coverage using a small color-guided neighborhood."""
    g.t["bae_basic_color"] = True
    src = g.opacity
    radius = g.parameter("其他边缘半径", 10, 0, 250)
    reduce = g.checkbox("减少震颤")
    contrast = g.mul(0.01, g.parameter("Alpha 对比度", 0, 0, 100))
    amount = g.mul(0.01, g.parameter("强度", 100, 0, 100))
    for name, unit in (("其他边缘半径", "px"), ("减少震颤", ""), ("Alpha 对比度", "%"), ("强度", "%")):
        basic_color.describe(g, name, unit)
    total = src
    weight = 1.0
    low = high = src
    for color, alpha in neighbors(g, radius):
        low, high = g.minimum(low, alpha), g.maximum(high, alpha)
        diff = g.vec("SUBTRACT", color, g.color)
        falloff = g.div(1, g.add(1, g.mul(16, g.vec("DOT_PRODUCT", diff, diff))))
        total = g.add(total, g.mul(falloff, alpha))
        weight = g.add(weight, falloff)
    average = g.div(total, weight)
    edge = g.clip(g.mul(2, g.minus(high, low)))
    coverage = g.mul(g.clip(radius), g.mul(0.65, edge))
    recovered = g.choose(coverage, src, average)
    smooth = stabilize(g, recovered, reduce)
    corrected = g.feather(smooth, 0.5, g.inv(contrast))
    g.opacity = g.choose(amount, src, corrected)
    return g.color
