# SPDX-License-Identifier: GPL-3.0-or-later
"""Light, colour and stroke animators on the editable text instances."""

from math import tau

from . import materials
from .text_art import outline, paint, tint


def shift_hue(g, color, degrees):
    src = materials.node(g.t, "FunctionNodeSeparateColor", 0)
    src.mode = "HSV"
    g.wire(color, src.inputs[0])
    dst = materials.node(g.t, "FunctionNodeCombineColor", 0)
    dst.mode = "HSV"
    g.wire(g.frac(g.add(src.outputs[0], g.div(degrees, 360))), dst.inputs[0])
    g.wire(src.outputs[1], dst.inputs[1])
    g.wire(src.outputs[2], dst.inputs[2])
    dst.inputs[3].default_value = 1
    return dst.outputs[0]


def wiggle(g, idx, progress, spec):
    p = g.parameter
    time = g.mul(p("频率", spec["hz"], 0, 100), g.mul(progress, spec["seconds"]))
    seed = p("随机种子", 13, 0, 100000)
    match = g.mul(0.01, p("字符相关性", spec.get("match", 50), 0, 100))
    n = g.op("FLOOR", time)
    f = g.frac(time)
    t = g.mul(g.mul(f, f), g.minus(3, g.mul(2, f)))

    def sample(index):
        a = g.add(seed, n)
        return g.choose(t, g.random(index, a), g.random(index, g.add(a, 1)))

    independent = sample(idx)
    if spec.get("wave"):
        phase = g.add(time, g.mul(idx, g.div(p("空间相位", spec["wave"], -3600, 3600), 360)))
        common = g.add(0.5, g.mul(0.5, g.sine(g.mul(tau, phase))))
    else:
        common = sample(-3)
    return g.clip(g.add(0.5, g.mul(1.45, g.minus(g.choose(match, independent, common), 0.5))))


def animate(g, data, spec, idx, rank, progress):
    mode = spec["light"]
    p = g.parameter
    if mode == "hue":
        color = p("填充颜色", (0.991, 0, 0))
        angle = g.mul(progress, p("色相", 985, -7200, 7200))
        return paint(g, data, shift_hue(g, color, angle))
    if mode in {"flash", "blue"}:
        width = p("选区宽度", 0.18 if mode == "blue" else 0.13, 0.01, 1)
        center = g.minus(g.mul(progress, g.add(1, g.mul(2, width))), width)
        pulse = g.clip(g.inv(g.div(g.abs(g.minus(rank, center)), width)))
        pulse = g.mul(pulse, g.minus(2, pulse))
        gain = g.minus(g.mul(0.01, p("峰值缩放", 900 if mode == "blue" else 800, 0, 3000)), 1)
        z = g.add(1, g.mul(gain, pulse))
        data = g.move(data, "ScaleInstances", "Scale", g.combine(z, z, 1))
        ink = p("闪光颜色", (0, 0.074, 1) if mode == "blue" else (1, 1, 1))
        data = paint(g, data, ink, g.clip(g.mul(pulse, 2.5)))
        return tint(g, data, g.inv(g.mul(pulse, g.mul(0.01, p("淡出", 88, 0, 100)))))
    if mode == "exposure":
        # A ramp selector moves across the run. The unexposed glyphs
        # start small and show a changing white stroke as they grow.
        edge = p("选区宽度", 0.68, 0.05, 2)
        d = g.clip(g.div(g.minus(g.mul(progress, g.add(1, edge)), rank), edge))
        z = g.mul(g.mul(d, d), g.minus(3, g.mul(2, d)))
        data = g.move(data, "ScaleInstances", "Scale", g.combine(z, z, 1))
        data = paint(g, data, p("暗部颜色", (0, 0, 0)), g.inv(z))
        weight = g.mul(g.mul(z, g.inv(z)), p("描边宽度", 0.32, 0, 2))
        return outline(g, tint(g, data, d), p("描边颜色", (1, 1, 1)), weight)

    strength = wiggle(g, idx, progress, spec)
    if mode in {"silhouette", "fluctuate"}:
        # The selected characters darken independently. Retain their
        # original fill where the selector is weak, even over a photo.
        low = g.mul(0.01, p("最小亮度", 0, 0, 100))
        z = g.choose(strength, low, 1)
        data = paint(g, data, p("暗部颜色", (0, 0, 0)), g.inv(z))
        return tint(g, data, g.choose(z, g.mul(0.01, p("暗部不透明度", 35, 0, 100)), 1))
    if mode in {"flicker", "pulse"}:
        ink = p("描边颜色", (0.97, 0.97, 1))
        data = paint(g, data, p("暗部颜色", (0, 0, 0)), g.inv(strength))
        data = tint(g, data, g.choose(strength, 0.18, 1))
        return outline(g, data, ink, g.mul(strength, p("描边宽度", 0.083, 0, 2)))

    color = p("填充颜色", spec["color"])
    hue = p("色相变化", spec["hue"], -7200, 7200)
    angle = g.mul(hue, g.minus(g.mul(strength, 2), 1))
    ink = shift_hue(g, color, angle)
    data = paint(g, data, ink, strength)
    if mode == "blue_pulse":
        return data
    if mode == "burn":
        z = g.add(1, g.mul(strength, p("扩张", 0.33, -1, 12)))
        data = g.move(data, "ScaleInstances", "Scale", g.combine(z, z, 1))
        ink = g.mix(strength, ink, p("高光颜色", (1, 0.66, 0.029)))
    width = g.mul(p("描边宽度", spec.get("weight", 0.065), 0, 2), strength)
    return outline(g, data, ink, width)
