# SPDX-License-Identifier: GPL-3.0-or-later
"""Motion behaviors, evaluated after the layer anchor without rewriting transforms."""

from math import pi

import bpy

from . import layerfx, materials, trim


def units(ch):
    if ch.label in {"旋转幅度", "倾斜幅度", "方向"}:
        ch.unit, ch.step = "°", 0.5
    elif ch.label == "旋转速度":
        ch.unit, ch.step = "°/s", 0.5
    elif ch.label in {"摆动速度", "回弹频率"}:
        ch.unit, ch.step = "Hz", 0.01
    elif ch.label in {"目标缩放", "回弹概率", "缩放幅度", "垂直幅度", "回弹宽度"}:
        ch.unit, ch.step = "%", 0.5
    elif ch.label == "移动速度":
        ch.unit, ch.step = "px/s", 0.5
    elif ch.label == "位置幅度":
        ch.unit, ch.step = "px", 0.5


def displacement(g, t, kind, pixel):
    p = g.parameter
    v = g.geo("InputPosition").outputs[0]
    x, y, z = g.parts(v)
    dx = dy = angle = shear = 0
    sx = sy = 1
    if kind == "DRIFT_TIME":
        direction = g.mul(p("方向", 135, -36000, 36000), pi / 180)
        reach = g.mul(t, g.mul(p("移动速度", 50, -1.0e5, 1.0e5), pixel))
        dx = g.mul(g.sine(direction), reach)
        dy = g.mul(g.op("COSINE", direction), reach)
    elif kind == "SPIN_TIME":
        angle = g.mul(t, p("旋转速度", 10, -36000, 36000))
    elif kind == "RANDOM_BOUNCE":
        time = g.mul(t, p("回弹频率", 3, 0.01, 120))
        chance = g.mul(0.01, p("回弹概率", 50, 0, 100))
        width = g.mul(0.01, p("回弹宽度", 50, 0, 100))
        target = g.mul(0.01, p("目标缩放", 200, 0, 3000))
        seed = p("随机种子", 2, 0, 100000)
        pulse = impulse(g, time, chance, width, seed)
        sx = sy = g.choose(pulse, 1, target)
    else:
        time = g.mul(t, p("摆动速度", 1, 0, 1000))
        seed = p("随机种子", 3, 0, 100000)
        tick = g.op("FLOOR", time)
        f = g.frac(time)
        f = g.mul(g.mul(f, f), g.minus(3, g.mul(2, f)))

        def random(i):
            a = g.white(g.combine(tick, seed, i))
            b = g.white(g.combine(g.add(tick, 1), seed, i))
            return g.minus(g.mul(2, g.choose(f, a, b)), 1)

        if kind in {"WIGGLE_POS", "WIGGLERAMA"}:
            a = g.mul(p("位置幅度", 50 if kind == "WIGGLE_POS" else 25, 0, 1.0e5), pixel)
            dx = g.mul(random(1), a)
            dy = g.mul(random(2), a)
        if kind in {"WIGGLE_ROT", "WIGGLERAMA"}:
            angle = g.mul(random(3), p("旋转幅度", 30, -36000, 36000))
        if kind in {"JELLY", "WIGGLERAMA"}:
            shear = g.mul(random(4), p("倾斜幅度", 20 if kind == "JELLY" else 15, 0, 85))
            if kind == "JELLY":
                angle = g.mul(shear, -0.5)
        if kind in {"WIGGLE_SCALE", "WIGGLERAMA"}:
            a = g.mul(0.01, p("缩放幅度", 10, 0, 1000))
            together = g.boolean("统一缩放", kind == "WIGGLE_SCALE")
            b = g.mul(0.01, p("垂直幅度", 10, 0, 1000))
            sx = g.add(1, g.mul(random(5), a))
            sy = g.choose(together, g.add(1, g.mul(random(6), b)), sx)
    # Clockwise screen-space angle. Z is retained for 3D models.
    spin = g.mul(angle, -pi / 180)
    cos = g.op("COSINE", spin)
    sin = g.sine(spin)
    a = g.mul(sx, x)
    b = g.add(g.mul(sy, y), g.mul(a, g.op("TANGENT", g.mul(shear, pi / 180))))
    out = g.combine(
        g.add(dx, g.minus(g.mul(cos, a), g.mul(sin, b))), g.add(dy, g.add(g.mul(sin, a), g.mul(cos, b))), z
    )
    return g.set_position(g.geometry, out)


def impulse(g, time, chance, width, seed):
    f = g.frac(time)
    index = g.op("FLOOR", time)
    hit = g.op("LESS_THAN", g.white(g.combine(index, seed, 73)), chance)
    distance = g.abs(g.minus(g.mul(f, 2), 1))
    w = g.clip(g.inv(g.div(distance, g.maximum(0.0001, width))))
    return g.mul(hit, g.mul(g.op("GREATER_THAN", width, 0.00001), g.mul(w, w)))


def apply(scene, row, code):
    from .catalog import MOTION_PRESETS, RECORDS

    obj = row.obj
    if obj.type not in {"MESH", "CURVE", "FONT"}:
        raise ValueError("请选择文字、平面图层或三维模型")
    kind = MOTION_PRESETS[code]
    g = layerfx.LayerGraph(RECORDS[code].label, kind)
    mod = None
    try:
        g.t["bae_preset"] = code
        g.t["bae_time_motion"] = True
        age = g.parameter(trim.IN_CLOCK, 0, -1.0e7, 1.0e7)
        pixel = 0
        if kind in {"DRIFT_TIME", "WIGGLE_POS", "WIGGLERAMA"}:
            value = materials.node(g.t, "ShaderNodeValue", 0, key="PixelSize")
            value.label = "每像素长度"
            pixel = value.outputs[0]
            pixel.default_value = layerfx.pixel_size(obj)
        mod = g.put(obj, displacement(g, age, kind, pixel))
        obj["bae_behavior"] = True
        trim.sync(scene, row, mod)
        return mod
    except Exception:
        if mod:
            materials.change(obj, "m:" + mod.name, "delete")
        elif not g.t.users:
            bpy.data.node_groups.remove(g.t)
        raise
