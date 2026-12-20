# SPDX-License-Identifier: GPL-3.0-or-later
"""Run selector-driven transforms before glyph instances are realized."""

from math import pi, tau

from . import materials
from .text_art import tint
from .text_choreo import band, ease, ramp, resize, skew, track, translate
from .text_graphics import rotate


def tracking(g, data, key, idx, rank, t):
    p = g.parameter
    size = materials.node(g.t, "ShaderNodeValue", 0)
    size.name = "BA.TrackingSize"
    size.label = "字号"
    size.outputs[0].default_value = 1
    amount = p("字符间距", (31, 40, 54, 40, 50, 102, 62)[key], -2000, 2000)
    em = g.mul(size.outputs[0], g.mul(0.001, amount))
    if key == 0:
        factor = g.inv(ramp(g, rank, t, p("错开", 1, 0, 10)))
    elif key == 1:
        factor = g.inv(t)
    elif key == 2:
        factor = ramp(g, g.inv(rank), t, p("错开", 1, 0, 10))
    elif key == 3:
        factor = t
    elif key == 5:
        n = g.mul(t, p("变化次数", 12, 0, 100))
        step = g.op("FLOOR", n)
        f = ease(g, g.frac(n))
        amp = g.choose(f, g.random(idx, step, -1, 1), g.random(idx, g.add(step, 1), -1, 1))
        factor = g.mul(amp, g.clip(g.mul(4, g.minimum(t, g.inv(t)))))
    else:
        width = p("选区宽度", 0.15 if key == 4 else 0.33, 0.01, 1)
        factor = ease(g, band(g, rank, t, width))
        if key == 4:
            delta = g.minus(g.mul(0.01, p("峰值缩放", 300, 0, 10000)), 1)
            data = resize(g, data, g.add(1, g.mul(delta, factor)))
    return track(g, data, g.mul(em, factor))


def animate(g, data, spec, idx, rank, count, t):
    key = spec["motion"]
    p = g.parameter
    if key == "spacing":
        return tracking(g, data, spec["profile"], idx, rank, t)
    if key == "center":
        # Ramp from the outside towards the centre of the text.
        edge = g.abs(g.minus(g.mul(2, rank), 1))
        d = g.inv(ramp(g, edge, t, p("错开", 0.7, 0, 10)))
        spin = g.mul(pi / 180, p("旋转", 2880, -36000, 36000))
        return tint(g, rotate(g, data, g.mul(spin, d)), g.inv(d))
    if key in {"dance", "scale_wipe"}:
        width = p("选区宽度", 0.105, 0.001, 1)
        amount = band(g, rank, t, width)
        phase = g.add(g.mul(p("变化次数", 3, 0, 100), t), g.random(idx, 4))
        jitter = g.sine(g.mul(phase, tau))
        scale = p("缩放", 0 if key == "dance" else 166, -1000, 1000)
        diff = g.minus(g.mul(0.01, scale), 1)
        return resize(g, data, g.add(1, g.mul(g.mul(jitter, amount), diff)))
    if key in {"full", "loop", "swirly", "wind"}:
        width = p("选区宽度", {"full": 1.45, "loop": 1.55, "swirly": 0.5, "wind": 0.25}[key], 0.01, 4)
        # The full turn is held after the offset has crossed each glyph.
        # A half-turn in the centre means the two ends join without a pop.
        if key in {"full", "loop"}:
            turns = t if key == "full" else g.frac(g.mul(t, p("循环次数", 3, 1, 30)))
            speed = g.div(count, width)
            u = ramp(g, rank, turns, speed)
        else:
            center = g.mul(t, g.add(1, width))
            f = g.clip(g.div(g.minus(center, rank), width))
            u = ease(g, f)
        angle = g.mul(g.mul(u, pi / 180), p("旋转", -360, -36000, 36000))
        rise = p("垂直偏移", -0.84 if key in {"full", "loop"} else -0.44, -10, 10)
        drift = g.mul(rise, g.sine(g.mul(u, pi)))
        return translate(g, rotate(g, data, angle), y=drift)
    if key == "drip":
        u = ramp(g, g.inv(rank), t, p("错开", 5, 0, 50))
        angle = g.mul(u, g.mul(pi / 180, p("倾斜", -50, -89, 89)))
        data = skew(g, data, angle)
        data = rotate(g, data, g.mul(u, g.mul(pi / 180, p("旋转", 90, -3600, 3600))))
        return translate(g, data, y=g.mul(u, p("垂直偏移", -1.3, -50, 50)))
    raise ValueError("无法识别的文字变换")
