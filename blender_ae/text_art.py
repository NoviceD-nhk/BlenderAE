# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-letter fill, outline and light selectors on the live glyph instances."""

from math import tau

from . import materials, vector_art
from .text_motion import ALPHA, named, write

INK = vector_art.INK
EDGE = "bae_glyph_edge"
WIDTH = "bae_glyph_width"
FILL = "bae_glyph_ink"
STROKE = "bae_glyph_stroke"


def attribute(g, key):
    node = g.geo("InputNamedAttribute", data_type="FLOAT_COLOR")
    node.inputs["Name"].default_value = key
    return node.outputs["Attribute"]


def store(g, data, key, value, color=False, domain="INSTANCE"):
    node = g.geo("StoreNamedAttribute", domain=domain, data_type="FLOAT_COLOR" if color else "FLOAT")
    g.wire(data, node.inputs["Geometry"])
    node.inputs["Name"].default_value = key
    g.wire(value, node.inputs["Value"])
    return node.outputs[0]


def paint(g, data, color, amount=1.0):
    g.t[FILL] = True
    previous = attribute(g, INK)
    parts = materials.node(g.t, "FunctionNodeSeparateColor", 0)
    g.wire(previous, parts.inputs[0])
    old = g.mul(g.inv(amount), parts.outputs[3])
    alpha = g.add(amount, old)
    value = g.mix(g.div(amount, g.maximum(0.0001, alpha)), previous, color)
    output = materials.node(g.t, "FunctionNodeCombineColor", 0)
    for dest, component in zip(output.inputs, (*g.parts(value), alpha)):
        g.wire(component, dest)
    return store(g, data, INK, output.outputs[0], True)


def outline(g, data, color, width, offset=None):
    g.t[STROKE] = g.t[FILL] = True
    data = store(g, data, EDGE, color, True)
    data = write(g, data, WIDTH, width)
    if offset is not None:
        data = write(g, data, "bae_glyph_shadow_x", offset[0])
        data = write(g, data, "bae_glyph_shadow_y", offset[1])
    return data


def draw_edges(g, fill):
    # The input is still a set of independent curve instances. Stroke their
    # actual outlines after realization, including counters in Chinese glyphs.
    real = g.geo("RealizeInstances")
    g.wire(g.geometry, real.inputs[0])
    profile = g.geo("CurvePrimitiveLine")
    profile.inputs["Start"].default_value = (-0.5, 0, 0)
    profile.inputs["End"].default_value = (0.5, 0, 0)
    mesh = g.geo("CurveToMesh")
    g.wire(real.outputs[0], mesh.inputs["Curve"])
    g.wire(named(g, WIDTH), mesh.inputs["Scale"])
    g.wire(profile.outputs[0], mesh.inputs["Profile Curve"])
    data = store(g, mesh.outputs[0], INK, attribute(g, EDGE), True, "POINT")
    x = named(g, "bae_glyph_shadow_x")
    y = named(g, "bae_glyph_shadow_y")
    behind = g.op("GREATER_THAN", g.add(g.abs(x), g.abs(y)), 1.0e-6)
    moved = g.set_position(data, g.combine(x, y, g.choose(behind, 0.0001, -0.0001)), True)
    join = g.geo("JoinGeometry")
    g.wire(fill, join.inputs[0])
    g.wire(moved, join.inputs[0])
    return join.outputs[0]


def tint(g, data, mask):
    return write(g, data, ALPHA, g.mul(named(g, ALPHA), g.clip(mask)))


def decorate(g, data, spec, idx, rank, u, progress):
    style = spec["style"]
    p = g.parameter
    fade = None
    if style in {
        "gold",
        "chase_hue",
        "word_flash",
        "bubble",
        "overlay",
        "spin_flash",
        "sonar",
        "shadow",
        "down",
        "fluorescent",
    }:
        span = p("选区宽度", spec.get("span", 0.27), 0.01, 2.0)
        center = g.minus(g.mul(progress, g.add(1, g.mul(2, span))), span)
        band = g.clip(g.inv(g.div(g.abs(g.minus(rank, center)), span)))
        fade = g.mul(g.mul(band, band), g.minus(3, g.mul(2, band)))
    if style in {
        "broadway",
        "fluorescent",
        "office",
        "flicker",
        "chase_hue",
        "by_line",
        "by_char",
        "pulse",
    }:
        phase = g.mul(progress, p("变化次数", spec.get("cycles", 4.0), 0.01, 100.0))
        step = g.op("FLOOR", phase)
        random = g.random(idx, g.add(step, 134))
        flash = g.op("GREATER_THAN", random, 0.5)
        if style == "pulse":
            pulse = g.mul(0.5, g.inv(g.op("COSINE", g.mul(tau, phase))))
    if style == "wipe":
        return paint(g, data, p("填充颜色", (1, 1, 1)), u)
    if style == "rain":
        warm = p("填充颜色", (0.89, 0.49, 0.052))
        tone = g.mix(g.random(idx, 42), warm, p("第二种颜色", (0.97, 0.14, 0.035)))
        return paint(g, data, tone, g.clip(g.mul(u, 2)))
    if style == "gold":
        return paint(g, data, p("填充颜色", (0.84, 0.72, 0.12)), fade)
    if style in {"flicker", "chase_hue"}:
        hot = p("闪烁颜色", (1, 0.09, 0.025))
        cold = p("第二种颜色", (0.08, 0.4, 1))
        data = paint(g, data, g.mix(random, cold, hot), flash if style == "flicker" else fade)
        if style == "flicker":
            peak = g.mul(p("放大幅度", 50, 0, 500), 0.01)
            z = g.add(1, g.mul(flash, peak))
            data = g.move(data, "ScaleInstances", "Scale", g.combine(z, z, 1))
        return data
    if style in {"broadway", "fluorescent", "office", "word_flash"}:
        if style == "broadway":
            active = g.op("LESS_THAN", g.op("MODULO", g.add(idx, step), 3), 1.0)
            strength = g.choose(active, 0.3, 1)
        elif style == "fluorescent":
            lit = g.op("LESS_THAN", rank, progress)
            strength = g.maximum(lit, g.mul(flash, g.op("GREATER_THAN", band, 0)))
        elif style == "office":
            strength = g.choose(g.op("LESS_THAN", random, 0.24), 1, 0.42)
        else:
            strength = g.choose(fade, 1, g.mul(0.01, p("暗部不透明度", 0, 0, 100)))
            scale = g.choose(fade, 1, g.mul(0.01, p("峰值缩放", -800, -5000, 5000)))
            data = g.move(data, "ScaleInstances", "Scale", g.combine(scale, scale, 1))
            rotation = materials.node(g.t, "FunctionNodeEulerToRotation", 0)
            spin = g.mul(fade, g.mul(tau / 360, p("旋转", 1080, -36000, 36000)))
            g.wire(g.combine(0, 0, spin), rotation.inputs[0])
            data = g.move(data, "RotateInstances", "Rotation", rotation.outputs[0])
        return tint(g, data, strength)
    if style in {"bubble", "overlay", "spin_flash"}:
        z = g.add(1, g.mul(fade, g.mul(0.01, p("放大幅度", 400 if style == "bubble" else 800, 1, 5000))))
        data = g.move(data, "ScaleInstances", "Scale", g.combine(z, z, 1))
        data = tint(g, data, g.inv(g.mul(0.9 if style == "bubble" else 0.97, fade)))
        if style != "spin_flash":
            return data
    colored = style in {"pulse", "by_char", "sonar", "spin_flash"}
    color = p("描边颜色", (1, 1, 1) if colored else (0.006, 0.006, 0.006))
    width = p("描边宽度", spec.get("weight", 0.065), 0, 2.0)
    amount = fade
    if style == "pulse":
        amount = g.choose(pulse, 0.16, 1.0)
    elif style in {"by_line", "by_char"}:
        t = g.frac(phase)
        nxt = g.random(idx, g.add(step, 135))
        amount = g.add(0.07, g.mul(0.93, g.choose(t, random, nxt)))
    elif style == "down":
        color = g.mix(fade, color, p("强调色", (0, 1, 0.035)))
        amount = g.add(0.13, fade)
    elif style == "emerge":
        amount = g.inv(u)
    elif style == "carve":
        amount = g.abs(g.minus(g.mul(u, 2), 1))
    elif style == "sonar":
        amount = g.op("POWER", fade, 0.5)
        data = tint(g, data, fade)
    elif style == "shadow":
        shadow = (g.mul(p("阴影 X", 0.12, -10, 10), fade), g.mul(p("阴影 Y", -0.12, -10, 10), fade))
        return outline(g, data, color, g.mul(width, fade), shadow)
    return outline(g, data, color, g.mul(width, amount))
