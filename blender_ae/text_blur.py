# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent blur, opacity and motion fields per letter or word."""

from math import pi, tau

from . import materials
from .text_art import paint, tint
from .text_motion import ALPHA, VISIBLE, named, write


def spread(g, data, amount, sizes, pixel, vertical=None):
    """Stratify an elliptical Gaussian on instances. Clear glyphs cost one copy."""
    g.t["bae_glyph_blur"] = True
    px = g.parameter("水平模糊量", sizes[0], 0, 5000)
    py = g.parameter("垂直模糊量", sizes[1], 0, 5000)
    requested = g.op("ROUND", g.parameter("采样数", 61, 3, 241))
    budget = g.geo("AttributeDomainSize", component="INSTANCES")
    g.wire(data, budget.inputs[0])
    cap = g.maximum(1, g.op("FLOOR", g.div(6144, g.maximum(1, budget.outputs["Instance Count"]))))
    # Capture before changing topology so range selectors never count the taps.
    data = write(g, data, "bae_glyph_sigma", amount)
    if vertical is not None:
        data = write(g, data, "bae_glyph_sigma_y", vertical)
    sigma = named(g, "bae_glyph_sigma")
    alpha = named(g, ALPHA)
    sigma_y = named(g, "bae_glyph_sigma_y") if vertical is not None else sigma
    active = g.mul(
        g.op("GREATER_THAN", g.maximum(g.mul(sigma, px), g.mul(sigma_y, py)), 0.02),
        g.mul(g.op("GREATER_THAN", alpha, 0.0001), named(g, VISIBLE)),
    )
    count = g.choose(active, 1, g.minimum(requested, cap))
    data = write(g, data, "bae_glyph_samples", count)
    taps = named(g, "bae_glyph_samples")
    dup = g.geo("DuplicateElements", domain="INSTANCE")
    g.wire(data, dup.inputs["Geometry"])
    g.wire(taps, dup.inputs["Amount"])
    index = dup.outputs["Duplicate Index"]
    # One-axis blurs need evenly spaced taps. For two dimensions sample a
    # truncated, broad Gaussian on a golden spiral. The residual density
    # weights taper the edge without a few isolated full-strength ghosts.
    u = g.div(g.add(index, 0.5), taps)
    angle = g.mul(2.399963229728653, index)
    enabled = g.op("GREATER_THAN", taps, 1)
    sx, sy = g.mul(sigma, px), g.mul(sigma_y, py)
    linear = g.op("LESS_THAN", g.minimum(sx, sy), 0.008)
    tail = g.inv(g.mul(0.75, u))
    radius = g.op("SQRT", g.mul(-4.0, g.op("LOGARITHM", tail, 2.718281828459)))
    q = g.mul(4.8, g.minus(u, 0.5))
    line_w = g.mul(1.947, g.pow(2.718281828459, g.mul(-0.5, g.mul(q, q))))
    weight = g.choose(linear, g.mul(1.6, tail), line_w)
    x = g.choose(linear, g.mul(radius, g.op("COSINE", angle)), q)
    y = g.choose(linear, g.mul(radius, g.sine(angle)), q)
    r = g.mul(enabled, 0.16 * pixel)
    offset = g.combine(g.mul(g.mul(sx, r), x), g.mul(g.mul(sy, r), y), g.mul(0.000009, index))
    data = g.move(dup.outputs[0], "TranslateInstances", "Translation", offset)
    # Composite overlapping sheets using transmittance. Fully sharp letters
    # preserve both their incoming alpha and their original mesh.
    sample_alpha = g.inv(g.pow(g.maximum(0.055, g.inv(alpha)), g.div(weight, taps)))
    return write(g, data, ALPHA, g.choose(enabled, alpha, sample_alpha))


def animate(g, data, spec, idx, rank, t):
    p = g.parameter
    pixel = spec["pixel"]
    style = spec["blur"]
    if style == "jiggy":
        speed = p("频率", 7, 0.01, 100)
        phase = g.mul(t, g.mul(speed, tau * 1.2))
        x = g.mul(0.5, g.add(g.sine(phase), g.sine(g.mul(phase, 0.45))))
        y = g.mul(0.5, g.add(g.op("COSINE", g.mul(phase, 0.87)), g.op("COSINE", g.mul(phase, 1.28))))
        return spread(g, data, g.abs(x), spec["sizes"], pixel, g.abs(y))
    delay = p("错开", spec.get("delay", 1), 0, 30)
    u = g.clip(g.minus(g.mul(t, g.add(1, delay)), g.mul(rank, delay)))
    u = g.mul(g.mul(u, u), g.minus(3, g.mul(2, u)))
    amount = u if style == "evaporate" else g.inv(u)
    strength = p("不透明度", 80 if style == "reflect" else 0, 0, 100)
    alpha = g.choose(amount, 1, g.mul(0.01, strength))
    if style == "scramble":
        seed = g.add(g.op("FLOOR", g.mul(t, 16)), 17)
        jitter = g.mul(g.random(idx, seed, -1, 1), g.mul(t, g.inv(t)))
        amount = g.clip(g.add(amount, jitter))
        data = g.decode(data, amount, 10)
        travel = g.mul(amount, p("纵深偏移", 5, -100, 100))
        data = g.move(data, "TranslateInstances", "Translation", g.combine(0, g.mul(-0.5, travel), travel))
    sx = sy = 1.0
    for key, label in (("sx", "水平缩放"), ("sy", "垂直缩放")):
        if key in spec:
            size = g.mul(0.01, p(label, 100 * spec[key], -30000, 30000))
            v = g.choose(amount, 1.0, size)
            if key == "sx":
                sx = v
            else:
                sy = v
    if "sx" in spec or "sy" in spec:
        data = g.move(data, "ScaleInstances", "Scale", g.combine(sx, sy, 1))
    if style == "reflect":
        angle = g.mul(amount, g.mul(pi / 180, p("X 旋转", 100, -3600, 3600)))
        pivot = p("基线高度", 0.32, -20, 20)
        rotation = materials.node(g.t, "FunctionNodeEulerToRotation", 0)
        g.wire(g.combine(angle, 0, 0), rotation.inputs[0])
        data = g.move(data, "RotateInstances", "Rotation", rotation.outputs[0])
        y = g.mul(pivot, g.minus(g.mul(sy, g.op("COSINE", angle)), 1))
        z = g.mul(pivot, g.mul(sy, g.sine(angle)))
        data = g.move(data, "TranslateInstances", "Translation", g.combine(0, y, z))
        data = paint(g, data, p("倒影颜色", (0.79, 0.78, 0.47)), amount)
    data = tint(g, data, alpha)
    return spread(g, data, amount, spec["sizes"], pixel)
