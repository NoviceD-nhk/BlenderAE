# SPDX-License-Identifier: GPL-3.0-or-later
"""Graphic text animators, using the layer's own font and line layout."""

from math import tau

from . import materials
from .text_art import outline, paint, tint
from .text_motion import VISIBLE, named

# Alternate glyph, ink, selection rate, width/height multiplier, opacity.
SHAPES = (
    ("", (0.65, 0.82, 1.0), 35, -3, 42, 0.15),
    ("", (0.46, 0.71, 0.12), 35, -4, 42, 0.25),
    ("-", (0.034, 0.21, 0.70), 72, 4, 12, 0.35),
    ("2", (0.76, 0.12, 1), 25, -6, 6, 0.18),
    ("+", (0.9, 0.7, 0.19), 22, 1.25, 1.25, 1),
    ("·", (0.12, 0.87, 0.27), 40, 9, 9, 0.56),
    ("|", (1.0, 0.63, 0.04), 65, -7.5, 18, 1.0),
    ("°", (0.96, 0.034, 0.055), 40, 6.5, 6.5, 0.5),
    ("|", (0.94, 0.87, 0.73), 21, 0.3, 40, 0.3),
    ("*", (0.73, 0.89, 1), 76, 3, 3, 0.7),
    ("", (1.0, 1.0, 1.0), 34, 3.5, 3.5, 0.5),
    ("-", (1.0, 0.77, 0.02), 45, 5, 20, 0.42),
)


def rotate(g, data, angle):
    rotation = materials.node(g.t, "FunctionNodeEulerToRotation", 0)
    g.wire(g.combine(0, 0, angle), rotation.inputs[0])
    return g.move(data, "RotateInstances", "Rotation", rotation.outputs[0])


def graphic(g, data, key, i, rank, t):
    symbol, ink, density, sx, sy, opacity = SHAPES[key]
    p = g.parameter
    original = data
    keep = g.boolean("保留原文", key == 11)
    percent = g.mul(0.01, p("图形比例", density, 0, 100))
    strength = g.mul(0.01, p("图形不透明度", 100 * opacity, 0, 100))
    width = g.mul(0.01, p("水平缩放", sx * 100, -30000, 30000))
    height = g.mul(0.01, p("垂直缩放", sy * 100, -30000, 30000))
    speed = p("变化次数", 8 if key in {0, 1, 8} else 2, 0.01, 120)
    seed = p("随机种子", 5 if key != 6 else 100, -65536, 65536)
    phase = g.mul(t, speed)
    step = g.op("FLOOR", phase)
    noise = g.random(i, g.add(seed, step))
    x = y = angle = 0.0
    factor = 1.0
    wave = g.add(phase, g.random(i, g.add(seed, 11)))
    cycle = g.frac(wave)
    spin = g.mul(wave, tau)
    grow = g.sine(g.mul(cycle, tau * 0.5))
    flicker = g.op("LESS_THAN", noise, percent)
    scale = g.add(0.15, g.mul(0.85, grow))
    if key in {0, 1}:
        sel = flicker
        x = g.mul(0.35, g.random(i, g.add(step, 41), -1, 1))
    elif key == 2:
        sel = g.op("LESS_THAN", g.random(i, 12), percent)
        y = g.mul(1.7, g.sine(spin))
        angle = g.mul(0.1, g.op("COSINE", spin))
        factor = scale
    elif key == 3:
        sel = flicker
        factor = g.add(0.8, g.mul(0.4, grow))
        angle = g.mul(spin, 3.0)
        x = g.mul(g.sine(spin), 0.7)
    elif key == 4:
        sel = g.op("LESS_THAN", cycle, percent)
        arc = g.sine(g.mul(tau * 0.5, g.div(cycle, g.maximum(0.00001, percent))))
        y = g.mul(1.45, arc)
        angle = g.mul(tau * 0.5, arc)
    elif key == 6:
        sel = g.op("LESS_THAN", g.frac(g.add(rank, phase)), percent)
        x = g.mul(g.minus(rank, 0.5), 2)
        angle = g.mul(tau / 360, p("旋转", 45, -3600, 3600))
    elif key == 8:
        sel = flicker
        x = g.random(i, g.add(step, 16), -0.4, 0.4)
        y = g.random(i, g.add(step, 13), -0.04, 0.04)
    else:
        # Sweep the box selection even on a short title, where a fixed
        # random subset can otherwise contain no printable glyphs.
        select = g.frac(g.add(g.mul(0.82, rank), phase)) if key == 11 else g.random(i, 82)
        sel = g.op("LESS_THAN", select, percent)
        factor = scale
        strength = g.mul(grow, strength)
        if key == 9:
            height_m = p("飘落距离", 4.0, 0, 50)
            y = g.mul(height_m, g.minus(0.5, cycle))
            x = g.mul(g.sine(spin), 0.41)
            angle = spin
        elif key == 10:
            y = g.mul(1.8, g.sine(spin))
            x = g.mul(0.7, g.op("COSINE", spin))
            angle = spin
        else:
            angle = g.mul(spin, 2 if key != 11 else 0.04)
            y = g.mul(0.45, g.op("COSINE", spin))
            x = g.mul(0.26, g.sine(spin))
    sel = g.mul(sel, named(g, VISIBLE))
    if symbol:
        rect = {2: (0.28, 0.09), 6: (0.055, 0.8), 8: (0.08, 0.65), 11: (0.51, 0.12)}.get(key)
        data = g.decode(data, sel, 0, symbol, rect=rect)
    xscale = g.choose(sel, 1.0, g.mul(factor, width))
    yscale = g.choose(sel, 1.0, g.mul(factor, height))
    data = g.move(data, "ScaleInstances", "Scale", g.combine(xscale, yscale, 1))
    if key not in {0, 1, 8}:
        data = rotate(g, data, g.mul(sel, angle))
    translate = g.combine(g.mul(sel, x), g.mul(sel, y), g.mul(g.choose(keep, 0.00008, -0.0002), sel))
    data = g.move(data, "TranslateInstances", "Translation", translate)
    color = p("图形颜色", ink)
    data = paint(g, data, color, sel)
    if key == 10:
        stroke = p("描边宽度", 0.012, 0, 0.4)
        data = outline(g, data, color, g.mul(sel, g.mul(stroke, scale)))
    data = tint(g, data, g.choose(sel, 1.0, strength))
    # Remove unchanged glyphs before joining to preserve opacity and strokes.
    cut = g.geo("DeleteGeometry", domain="INSTANCE")
    g.wire(data, cut.inputs["Geometry"])
    g.wire(g.inv(sel), cut.inputs["Selection"])
    join = g.geo("JoinGeometry")
    for source in (cut.outputs[0], original):
        g.wire(source, join.inputs[0])
    return g.switch("GEOMETRY", keep, data, join.outputs[0])
