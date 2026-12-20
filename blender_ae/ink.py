# SPDX-License-Identifier: GPL-3.0-or-later
"""Write-on and glue strokes: sample the animated brush, independently of playback order."""

import hashlib
import math

import numpy as np

from . import channels, effect_time, maskfx, paintdata, perspective
from .photofx import point
from .projector import centered, combine_over, describe, vector_mix
from .timing import rate

STEPS = 28
FIRST = "BA.BrushStart"
LAST = "BA.BrushEnd"
BRUSH = "画笔位置"


def update(scene, row, fx):
    tree = fx.node_tree
    dataset = paintdata.bank(tree)
    a = tree.nodes.get(FIRST)
    b = tree.nodes.get(LAST)
    if not dataset or not a or not b:
        return
    controls = paintdata.channels(fx)
    names = (BRUSH, "画笔颜色", "描边宽度" if fx["kind"] == "GLUE" else "画笔大小")
    if any(name not in controls for name in names):
        return
    pos, tint, width = (controls[name] for name in names)
    per_sec = rate(scene) * row.stretch / 100
    settings = [row.origin, per_sec, *(paintdata.signature(c) for c in (pos, tint, width))]
    digest = hashlib.blake2b(repr(settings).encode(), digest_size=16).hexdigest()
    if tree.get("bae_data_key") == digest and dataset.has_data:
        return
    moments = sorted(set(pos.times()) | set(width.times()) | set(tint.times()))
    t0, t1 = (moments[0], moments[-1]) if moments else (row.origin, row.origin)
    n = max(2, min(16384, math.ceil((t1 - t0) * 3) + 1))
    if per_sec < 0:
        t0, t1 = t1, t0
    data = np.ones((2, n, 4), np.float32)
    frames = np.linspace(t0, t1, n)
    for ch, y, k in ((pos, 0, 0), (width, 0, 2), (tint, 1, 0)):
        for j, v in enumerate(ch.values()):
            if k + j < 3:
                data[y, :, k + j] = v
        for curve in ch.fcurves():
            if k + curve.array_index < 3:
                data[y, :, k + curve.array_index] = [curve.evaluate(float(t)) * ch.factor for t in frames]
    a.outputs[0].default_value = (t0 - row.origin) / per_sec
    b.outputs[0].default_value = (t1 - row.origin) / per_sec
    paintdata.store(dataset, data)
    tree["bae_data_key"] = digest


def segment(glue):
    import bpy

    from . import deform, materials, paths

    t = bpy.data.node_groups.new("笔触插值", "ShaderNodeTree")
    t["bae_iteration"] = True
    for name in (
        "序号",
        "画面坐标",
        "标记数",
        "起点",
        "起始半径",
        "开始时间",
        "终点",
        "终止半径",
        "结束时间",
    ):
        deform.new_socket(
            t, name, "NodeSocketVector" if name in {"起点", "终点", "画面坐标"} else "NodeSocketFloat"
        )
    deform.new_socket(t, "相对距离", output=True)
    deform.new_socket(t, "取样信息", "NodeSocketVector", True)
    deform.new_socket(t, "方向", "NodeSocketVector", True)
    g = paths.Builder(t)
    i, local, marks, origin, r0, t0, dest, r1, t1 = g.start.outputs[:9]
    out = materials.node(t, "NodeGroupOutput", 1200)
    along = g.vec("SUBTRACT", dest, origin)
    delta = g.vec("SUBTRACT", local, origin)
    nearest = g.clip(
        g.div(g.vec("DOT_PRODUCT", along, delta), g.maximum(0.000001, g.vec("DOT_PRODUCT", along, along)))
    )
    # Evaluate spacing in seconds, so a fast hand motion leaves more air
    # between marks while the slower portions form a continuous line.
    stride = g.mul(marks, 1 / STEPS)
    clock = g.mul(g.add(i, nearest), stride)
    index = g.op("ROUND", clock)
    step = g.minus(g.div(index, g.maximum(0.0001, stride)), i)
    point = g.vec("SUBTRACT", delta, g.scale(along, g.clip(step)))
    distance = g.vec("LENGTH", point)
    edge = g.maximum(0, g.maximum(g.mul(-1, step), g.minus(step, 1)))
    distance = g.add(distance, g.mul(100000, g.op("GREATER_THAN", edge, 0.0001)))
    radius = g.choose(nearest, r0, r1)
    r = g.maximum(0.01, g.mul(0.5 if glue else 1, radius))
    result = (g.div(distance, r), g.combine(g.choose(nearest, t0, t1), r, 0), g.scale(point, g.div(1, r)))
    for source, socket in zip(result, out.inputs):
        g.wire(source, socket)
    g.align_nodes()
    return t


def build(g):
    glue = g.kind == "GLUE"
    g.t["bae_local_data"] = "INK"
    pos = point(g, BRUSH)
    color = g.parameter("画笔颜色", (1, 0.24, 0.03) if glue else (1, 1, 1))
    if glue:
        size = g.parameter("描边宽度", 18, 0.1, 1000)
        dense = g.parameter("密度", 75, 0.01, 1000)
        duration = g.parameter("时间跨度", 0, 0, 36000)
        strength = channels.opacity(g, "强度", 80)
        reflect = channels.opacity(g, "反射", 20)
        mode = g.option("绘画样式", 1, ("普通", "摆动"))
        amp = g.combine(g.parameter("摆动宽度", 6, 0, 4000), g.parameter("摆动高度", 6, 0, 4000))
        speed = g.parameter("摆动速度", 1, -1000, 1000)
        spacing = g.div(1, g.maximum(0.01, dense))
        hard = 1
        opacity = 1
        keep_color = keep_width = 0
        describe(g, "时间跨度", "s")
        describe(g, ("描边宽度", "摆动宽度", "摆动高度"), "px")
        describe(g, ("强度", "反射"), "%")
    else:
        size = g.parameter("画笔大小", 5, 0.01, 2000)
        hard = channels.opacity(g, "画笔硬度", 80)
        opacity = channels.opacity(g, "画笔不透明度", 100)
        duration = g.parameter("描边长度", 0, 0, 36000)
        spacing = g.parameter("画笔间距", 0.01, 0.0001, 3600)
        keep_color = g.checkbox("保留落笔时颜色")
        keep_width = g.checkbox("保留落笔时大小")
        describe(g, ("描边长度", "画笔间距"), "s")
        describe(g, "画笔大小", "px")
        describe(g, ("画笔硬度", "画笔不透明度"), "%")
    now = effect_time.seconds(g)
    left = g.make("Value")
    left.name = FIRST
    right = g.make("Value")
    right.name = LAST
    a, b = left.outputs[0], right.outputs[0]
    end = g.minimum(b, g.maximum(a, now))
    start = g.minimum(
        end, g.choose(g.op("GREATER_THAN", duration, 0.000001), a, g.maximum(a, g.minus(now, duration)))
    )
    span = g.minus(end, start)
    inv = g.div(1, g.maximum(0.00001, g.minus(b, a)))
    marks = g.div(span, spacing)
    pixel = g.extent[0] / g.size[0]
    local = centered(g)
    dataset = paintdata.texture("笔迹 · 时间采样", 2, 2)

    # One row for position/width, a second row for the time-varying colour.
    def sample(i):
        f = i / STEPS
        t = g.add(start, g.mul(f, span))
        u = g.clip(g.mul(g.minus(t, a), inv))
        data = paintdata.read(g, dataset, g.combine(u, 0.25))
        x, y, s = g.parts(data)
        p = pos if i == STEPS else g.combine(x, y)
        p = g.scale(p, 1 / pixel)
        if glue:
            tick = g.add(g.mul(now, speed), g.mul(3.85, t))
            move = g.combine(g.sine(g.mul(tick, 3)), g.op("COSINE", g.mul(tick, 5)))
            p = g.vec("ADD", p, g.scale(g.vec("MULTIPLY", move, amp), g.test(mode, 2)))
        return p, g.choose(keep_width, size, s), u

    kernel = segment(glue)

    def one(i, v0, v1):
        n = g.make("Group")
        n.node_tree = kernel
        n.label = "笔触 " + str(i + 1)
        for src, sock in zip((i, local, marks, *v0, *v1), n.inputs):
            g.wire(src, sock)
        return n.outputs[:3]

    previous = sample(0)
    candidates = []
    for i in range(STEPS):
        following = sample(i + 1)
        candidates.append(one(i, previous, following))
        previous = following
    delta = g.vec("SUBTRACT", local, previous[0])
    radius = g.maximum(0.001, g.mul(0.5 if glue else 1, size))
    norm = g.scale(delta, g.div(1, radius))
    candidates.append((g.vec("LENGTH", norm), g.combine(previous[2], radius), norm))
    # Reduce in pairs instead of making a deep dependency chain.
    while len(candidates) > 1:
        rest = []
        for i in range(0, len(candidates), 2):
            d, s, a = candidates[i]
            if i + 1 == len(candidates):
                rest.append((d, s, a))
                continue
            e, t, b = candidates[i + 1]
            f = g.op("LESS_THAN", e, d)
            v = g.minimum(d, e)
            if glue:
                k = g.mul(strength, 0.36)
                h = g.clip(g.inv(g.div(g.abs(g.minus(d, e)), g.maximum(0.0001, k))))
                v = g.minus(v, g.mul(0.18, g.mul(k, g.mul(h, h))))
            rest.append((v, vector_mix(g, f, s, t), vector_mix(g, f, a, b) if glue else a))
        candidates = rest
    distance, info, direction = candidates[0]
    u, r, _ = g.parts(info)
    soft = g.maximum(g.div(1, g.maximum(r, 0.01)), g.inv(hard))
    alpha = g.mul(opacity, g.inv(g.feather(distance, g.inv(g.mul(0.45, g.inv(hard))), soft)))
    if not glue:
        tint = paintdata.read(g, dataset, g.combine(u, 0.75))
        return maskfx.composite(g, g.mix(keep_color, color, tint), alpha)
    z = g.op("SQRT", g.clip(g.inv(g.mul(distance, distance))))
    normal = g.vec("NORMALIZE", g.vec("ADD", direction, g.combine(0, 0, z)))
    env, _ = g.sample(g.vec("ADD", g.uv, g.scale(normal, 0.28)), repeat=1)
    body = perspective.shade(g, g.mix(reflect, color, env), normal, True)
    result, g.opacity = combine_over(g, body, alpha, g.color, g.opacity)
    return result
