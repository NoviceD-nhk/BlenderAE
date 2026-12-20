# SPDX-License-Identifier: GPL-3.0-or-later
"""Range, word and line selectors for the mechanical and mixed text presets."""

from math import pi, tau

from . import materials
from .text_art import paint, tint
from .text_graphics import rotate
from .text_motion import (
    ADVANCE,
    ALPHA,
    INDEX,
    LETTER,
    LINE,
    VISIBLE,
    WORD,
    named,
    write,
)


def ease(g, x):
    x = g.clip(x)
    return g.mul(g.mul(x, x), g.minus(3, g.mul(2, x)))


def ramp(g, rank, t, delay):
    return ease(g, g.minus(g.mul(t, g.add(1, delay)), g.mul(rank, delay)))


def band(g, rank, t, width):
    center = g.minus(g.mul(t, g.add(1, g.mul(width, 2))), width)
    return g.clip(g.inv(g.div(g.abs(g.minus(rank, center)), width)))


def skew(g, data, angle):
    # A real shear in glyph space preserves the baseline and the orientation
    # and scale inherited from lower text animators.
    matrix = materials.node(g.t, "FunctionNodeCombineMatrix", 0)
    g.wire(g.op("TANGENT", angle), matrix.inputs[4])
    product = materials.node(g.t, "FunctionNodeMatrixMultiply", 0)
    g.wire(g.geo("InstanceTransform").outputs[0], product.inputs[0])
    g.wire(matrix.outputs[0], product.inputs[1])
    node = g.geo("SetInstanceTransform")
    g.wire(data, node.inputs["Instances"])
    g.wire(product.outputs[0], node.inputs["Transform"])
    return node.outputs[0]


def translate(g, data, x=0, y=0, z=0):
    return g.move(data, "TranslateInstances", "Translation", g.combine(x, y, z))


def resize(g, data, x, y=None):
    return g.move(data, "ScaleInstances", "Scale", g.combine(x, x if y is None else y, 1))


def track(g, data, amount):
    # Center the accumulated spacing independently on each line. Motion blur
    # samples of the same character must not multiply the requested spacing.
    a = g.geo("AccumulateField", domain="INSTANCE", data_type="FLOAT")
    g.wire(named(g, LINE), a.inputs["Group ID"])
    copies = g.maximum(1, named(g, "bae_glyph_samples"))
    attr = g.geo("InputNamedAttribute", data_type="FLOAT")
    attr.inputs["Name"].default_value = ADVANCE
    width = g.choose(attr.outputs["Exists"], 1, attr.outputs["Attribute"])
    g.wire(g.div(g.mul(amount, width), copies), a.inputs["Value"])
    delta = g.mul(0.5, g.minus(g.add(a.outputs["Trailing"], a.outputs["Leading"]), a.outputs["Total"]))
    return translate(g, data, x=delta)


def suffix(g, data, t, count):
    # The source text stays editable. Typeset the suffix in the current font
    # and place it at the right edge without modifying the layer's body.
    n = g.geo("StringToCurves")
    n.name = "BA.Alphabet"
    n.inputs["String"].default_value = ".com"
    n.inputs["Align X"].default_value = "Left"
    n.inputs["Align Y"].default_value = "Middle"
    n.inputs["Pivot Point"].default_value = "Midpoint"
    line = named(g, LINE)
    stat = g.geo("AttributeStatistic", data_type="FLOAT", domain="INSTANCE")
    g.wire(data, stat.inputs["Geometry"])
    g.wire(line, stat.inputs["Attribute"])
    last = g.test(line, stat.outputs["Max"])
    select = g.geo("SeparateGeometry", domain="INSTANCE")
    g.wire(data, select.inputs["Geometry"])
    g.wire(last, select.inputs["Selection"])
    real = g.geo("RealizeInstances")
    g.wire(select.outputs[0], real.inputs[0])
    box = g.geo("BoundBox")
    box.inputs["Use Radius"].default_value = False
    g.wire(real.outputs[0], box.inputs[0])
    xmax = g.parts(box.outputs["Max"])[0]
    gap = g.parameter("后缀间距", 0.01, -5, 5)
    w = g.geo("RealizeInstances")
    g.wire(n.outputs[0], w.inputs[0])
    ext = g.geo("BoundBox")
    ext.inputs["Use Radius"].default_value = False
    g.wire(w.outputs[0], ext.inputs[0])
    x0 = g.parts(ext.outputs["Min"])[0]
    width = g.minus(g.parts(ext.outputs["Max"])[0], x0)
    shift = g.mul(g.mul(0.5, t), g.add(width, gap))
    body = translate(g, data, x=g.mul(g.mul(-1, shift), last))
    # A single baseline works even if the last glyph has a descender.
    spacing = g.t.nodes.new("ShaderNodeValue")
    spacing.name = "BA.Leading"
    base = g.mul(-0.5, g.mul(spacing.outputs[0], stat.outputs["Range"]))
    start = g.minus(g.add(xmax, gap), g.add(x0, shift))
    tail = translate(g, n.outputs[0], start, base)
    idx = g.geo("InputIndex").outputs[0]
    fade = g.clip(g.minus(g.mul(4, t), idx))
    tail = write(g, tail, ALPHA, fade)
    tail = write(g, tail, VISIBLE, 1)
    for key in (INDEX, LETTER):
        tail = write(g, tail, key, g.add(g.add(count, 1), idx))
    for key in (WORD, LINE):
        stat = g.geo("AttributeStatistic", data_type="FLOAT", domain="INSTANCE")
        g.wire(data, stat.inputs["Geometry"])
        g.wire(named(g, key), stat.inputs["Attribute"])
        tail = write(g, tail, key, stat.outputs["Max"])
    join = g.geo("JoinGeometry")
    for part in (tail, body):
        g.wire(part, join.inputs[0])
    return join.outputs[0]


def text(g, data, key, idx, rank, count, t):
    p = g.parameter
    if key == "dot":
        return suffix(g, data, t, count)
    if key == "smoke":
        selected = band(g, rank, t, p("选区宽度", 0.5, 0.01, 1))
        angle = g.mul(pi / 180, p("倾斜", 30, -85, 85))
        return skew(g, data, g.mul(selected, angle))
    if key in {"question", "underscore", "insert"}:
        edge = g.minus(g.mul(t, g.add(count, 1)), g.mul(rank, count))
        tail = g.op("LESS_THAN", edge, 0.5)
        if key == "insert":
            data = tint(g, data, g.inv(tail))
            delta = g.mul(p("插入高度", 3.5, -100, 100), g.inv(g.clip(g.mul(edge, 1.3))))
            return translate(g, data, y=delta)
        if key == "underscore":
            marker = g.mul(tail, g.op("GREATER_THAN", edge, -0.5))
            data = g.decode(data, marker, 0, "_")
            data = tint(g, data, g.add(g.inv(tail), marker))
            return translate(g, data, x=g.mul(marker, p("光标偏移", 0, -20, 20)))
        data = g.decode(data, tail, 0, "?")
        size = g.mul(0.01, p("问号大小", 55, 1, 4000))
        data = resize(g, data, g.choose(tail, 1, size))
        return track(g, data, g.mul(tail, p("字符间距", 0.35, -20, 20)))
    if key in {"algorithm", "loop", "encrypt"}:
        rate = p("变化次数", 36 if key != "loop" else 9, 0.01, 120)
        frame = g.op("FLOOR", g.mul(t, rate))
        seed = g.add(p("随机种子", 20, -32768, 32768), frame)
        if key == "loop":
            i = g.op("FLOOR", g.mul(g.random(0, seed), g.add(count, 1)))
            portion = g.mul(0.01, p("干扰范围", 5, 0, 100))
            on = g.mul(
                named(g, VISIBLE),
                g.maximum(g.test(idx, i), g.op("LESS_THAN", g.random(idx, seed), portion)),
            )
        else:
            u = ramp(g, rank, t, p("错开", 2 if key == "encrypt" else 6, 0, 50))
            on = g.inv(u)
        offset = g.mul(on, g.random(idx, seed, 0.15, 1))
        data = g.decode(data, offset, 200 if key == "loop" else 100)
        data = tint(
            g, data, g.choose(on, 1, g.mul(0.01, p("干扰不透明度", 50 if key == "encrypt" else 20, 0, 100)))
        )
        if key == "encrypt":
            fade = g.clip(g.minus(g.mul(1.65, t), g.mul(0.65, rank)))
            return tint(g, data, fade)
        return track(g, data, g.mul(on, p("字符间距", -0.345, -20, 20)))
    if key == "ribbon":
        u = ramp(g, rank, t, p("错开", 3.3, 0, 30))
        x = g.choose(u, 1, g.mul(0.01, p("水平缩放", -100, -2000, 2000)))
        y = g.choose(u, 1, g.mul(0.01, p("垂直缩放", -100, -2000, 2000)))
        return resize(g, data, x, y)
    if key in {"room", "rack", "automation"}:
        fade = band(g, rank, t, p("选区宽度", 0.25 if key != "automation" else 0.08, 0.01, 1))
        fade = ease(g, fade)
        gap = p("字符间距", {"room": 0.5, "rack": 0.75, "automation": 2.0}[key], -10, 10)
        if key == "automation":
            data = translate(g, data, y=g.mul(fade, p("垂直偏移", 1.0, -50, 50)))
        else:
            wobble = g.mul(pi / 180, p("旋转", 180 if key == "rack" else 90, -3600, 3600))
            factor = fade
            if key == "room":
                factor = g.mul(fade, g.sine(g.mul(tau, g.add(g.mul(2, t), g.random(idx, 62)))))
                data = paint(g, data, p("高亮颜色", (0.42, 1, 0.01)), g.abs(factor))
            data = rotate(g, data, g.mul(factor, wobble))
        return track(g, data, g.mul(fade, gap))
    raise ValueError("此文字动画暂未接入")
