# SPDX-License-Identifier: GPL-3.0-or-later
"""Sway on a local strand, a puppet-pin chain, or an entire planar layer."""

import math

import bpy

from . import deform, layerfx, puppet, trim

NAMES = {"STRAND": "自动摇摆 · 发丝", "SWAY": "自动摇摆 · 图层", "CLOTH": "布料摆动"}


def line(g, a, b):
    v = g.vec("SUBTRACT", b, a)
    return g.vec("NORMALIZE", v), g.maximum(0.00001, g.vec("LENGTH", v))


def spine(g, x, points):
    # Project to the closest segment. Use total arc length for the delay so a
    # chain of short segments does not change speed at its intermediate pins.
    nearest = 1.0e7
    arc = 0
    total = 0
    center = points[0]
    for a, b in zip(points, points[1:]):
        direction, length = line(g, a, b)
        s = g.minimum(length, g.maximum(0, g.vec("DOT_PRODUCT", g.vec("SUBTRACT", x, a), direction)))
        foot = g.vec("ADD", a, g.scale(direction, s))
        distance = g.vec("DISTANCE", x, foot)
        closer = g.op("LESS_THAN", distance, nearest)
        center = g.switch("VECTOR", closer, center, foot)
        arc = g.switch("FLOAT", closer, arc, g.add(total, s))
        nearest = g.minimum(nearest, distance)
        total = g.add(total, length)
    return center, total, g.div(arc, total), nearest


def oscillation(g, t, part, cloth):
    speed = g.parameter("摆动速度", 0.65 if not cloth else 0.32, 0, 40)
    loop = g.parameter("循环时长", 0, 0, 3600)
    phase = g.mul(math.pi / 180, g.parameter("相位偏移", 0, -36000, 36000))
    lag = g.mul(0.01 * math.tau, g.parameter("延迟", 18 if not cloth else 38, -200, 200))
    wind = g.mul(0.01, g.parameter("风力", 10, 0, 500))
    interval = g.parameter("风间隔", 2, 0.02, 60)

    def angle(frequency):
        cycles = g.maximum(1, g.op("ROUND", g.mul(loop, frequency)))
        effective = g.div(cycles, g.maximum(0.0001, loop))
        clock = g.choose(g.op("GREATER_THAN", loop, 0.0001), frequency, effective)
        return g.mul(math.tau, g.mul(t, g.mul(clock, g.op("GREATER_THAN", frequency, 0.00001))))

    w = angle(g.div(1, interval))
    wave = g.minus(g.add(angle(speed), phase), g.mul(lag, part))
    gust = g.add(g.sine(g.add(w, phase)), g.mul(0.33, g.sine(g.minus(g.mul(w, 3), part))))
    return wave, g.add(g.sine(wave), g.mul(wind, gust))


def local(g, xyz, points, clock, cloth=False):
    root, tip = points[0], points[-1]
    center, length, t, perp = spine(g, xyz, points)
    direction, _ = line(g, root, tip)
    normal = g.vec("CROSS_PRODUCT", (0, 0, 1), direction)
    radius = g.mul(length, g.mul(0.01, g.parameter("影响范围", 65 if cloth else 44, 1, 500)))
    influence = g.inv(puppet.smooth(g, g.div(g.minus(g.div(perp, radius), 0.5), 0.5)))
    sway = g.mul(0.01, g.parameter("摆动距离", 11, -150, 150))
    roundness = g.mul(0.01, g.parameter("圆度", 6, -100, 100))
    decay = g.mul(0.01, g.parameter("衰减", 72, 0, 500))
    phase, wave = oscillation(g, clock, t, cloth)
    progress = g.pow(t, g.add(1, decay))
    dist = g.mul(sway, g.mul(length, progress))
    bend = g.mul(dist, wave)
    down = g.mul(dist, g.mul(roundness, g.op("COSINE", phase)))
    # Move along the arc as well as across it, keeping the tip from stretching.
    retract = g.mul(-0.5, g.div(g.mul(bend, bend), g.maximum(0.00001, g.mul(t, length))))
    straight = g.mul(0.01, g.parameter("拉直", 0, 0, 100))
    curve = g.mul(0.01, g.parameter("曲线校正", 0, -100, 100))
    bulge = g.mul(g.mul(length, curve), g.mul(t, g.inv(t)))
    line_point = g.vec("ADD", root, g.scale(g.vec("SUBTRACT", tip, root), t))
    adjust = g.scale(g.vec("SUBTRACT", line_point, center), straight)
    off = g.vec("ADD", g.scale(normal, g.add(bend, bulge)), g.scale(direction, g.add(down, retract)))
    if cloth:
        depth = g.mul(0.01, g.parameter("下垂", 15, -100, 200))
        off = g.vec("ADD", off, g.scale((0, -1, 0), g.mul(g.mul(t, t), g.mul(length, depth))))
    offset = g.vec("ADD", off, adjust)
    return g.vec("ADD", xyz, g.scale(scale_and_rotate(g, offset, (0, 0, 0)), influence))


def scale_and_rotate(g, p, origin):
    angle = g.mul(math.pi / 180, g.parameter("整体旋转", 0, -3600, 3600))
    sx = g.mul(0.01, g.parameter("横向缩放", 100, -500, 500))
    sy = g.mul(0.01, g.parameter("纵向缩放", 100, -500, 500))
    v = g.vec("SUBTRACT", p, origin)
    v = g.vec("MULTIPLY", v, g.combine(sx, sy, 1))
    return g.vec("ADD", origin, puppet.turn(g, v, (0, 0, 0), angle))


def whole(g, xyz, pivot, clock, length):
    mode = g.option("摆动方式", 1, ("绕 Z 轴", "仅位置", "位置和旋转"))
    dist = g.mul(0.01 * length, g.parameter("摆动距离", 8, -200, 200))
    roundness = g.mul(0.01, g.parameter("圆度", 12, -100, 100))
    decay = g.mul(0.01, g.parameter("衰减", 0, 0, 500))
    phase, wave = oscillation(g, clock, 1, False)
    wave = g.mul(wave, g.op("EXPONENT", g.mul(-1, g.mul(g.maximum(clock, 0), decay))))
    offset = g.combine(g.mul(dist, wave), g.mul(g.mul(dist, roundness), g.op("COSINE", phase)), 0)
    offset = g.scale(offset, g.inv(g.test(mode, 1)))
    spin = g.mul(math.pi / 180, g.parameter("旋转幅度", 7, -360, 360))
    twist = g.mul(math.pi / 180, g.parameter("扭转 Y", 0, -360, 360))
    extra = g.mul(math.pi / 180, g.parameter("扭转 Z", 0, -360, 360))
    angle = g.mul(g.inv(g.test(mode, 2)), g.add(g.mul(spin, wave), g.mul(extra, g.op("COSINE", phase))))
    v = puppet.turn(g, xyz, pivot, angle)
    v = puppet.turn(g, v, pivot, g.mul(wave, twist), "Y")
    return g.vec("ADD", scale_and_rotate(g, v, pivot), offset)


def tags(n):
    return ["固定点"] if n == 1 else ["发根", *(f"弯点 {i}" for i in range(1, n - 1)), "发梢"]


def bind(scene, row, points=(), kind="STRAND"):
    obj = puppet.check(row)
    w, h = deform.bounds(obj)
    if kind == "SWAY":
        points = points or [(0, h / 2)]
    if kind not in NAMES or not (
        (kind == "SWAY" and len(points) == 1) or (kind != "SWAY" and 2 <= len(points) <= 32)
    ):
        raise ValueError("按从根部到末端的顺序选择 2 到 32 个图钉")
    coords = [puppet.planar(p) for p in points]
    if len(points) > 1 and (coords[-1] - coords[0]).length < 0.0001:
        raise ValueError("根部与末端需要分开")
    g = layerfx.LayerGraph(NAMES[kind], kind)
    try:
        g.t["bae_time_motion"] = True
        g.t["bae_guide_count"] = len(coords)
        mesh, p = puppet.prepare(g, obj, 0 if kind == "SWAY" else 7)
        guides = [g.point(label, *pt) for label, pt in zip(tags(len(coords)), coords)]
        age = g.parameter(trim.IN_CLOCK, 0, -1e7, 1e7)
        if kind == "SWAY":
            dest = whole(g, p, guides[0], age, max(w, h))
        else:
            dest = local(g, p, guides, age, kind == "CLOTH")
        return puppet.install(scene, row, g, mesh, dest)
    except Exception:
        if not g.t.users:
            bpy.data.node_groups.remove(g.t)
        raise


def from_pins(scene, row, selected=(), kind="STRAND"):
    obj = puppet.check(row)
    coords = [ch.values() for key, ch in deform.pin_channels(obj) if not selected or key in selected]
    return bind(scene, row, coords, kind)
