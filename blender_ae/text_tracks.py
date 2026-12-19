# SPDX-License-Identifier: GPL-3.0-or-later
"""Motion typography on editable native curves. All distances are local metres."""

from math import cos, pi, sin, tau
from random import Random

from .text_art import tint
from .text_choreo import ease, ramp, resize, translate
from .text_graphics import rotate


def wave(count, x0, x1, fn):
    return [(x0 + (x1 - x0) * k / count, fn(k / count)) for k in range(count + 1)]


def arc(x, y, r, start, end, steps=18):
    return [
        (x + r * cos(start + u * (end - start) / steps), y + r * sin(start + u * (end - start) / steps))
        for u in range(steps + 1)
    ]


def spiral(x, y, radius, turns, phase=0.0, inward=True, mirror=1):
    points = []
    steps = round(12 * abs(turns))
    for j in range(steps + 1):
        u = j / steps
        r = radius * (0.07 + 0.93 * (1 - u if inward else u))
        a = phase + turns * u * tau
        points.append((x + mirror * r * cos(a), y + r * sin(a)))
    return points


def route(i):
    """Return an original path plus its animated start and end fractions."""
    rng = Random(i + 703)
    if i == 0:
        return (
            [
                (-6, -0.7),
                (-3, -0.7),
                (-1, -0.7),
                *arc(0, 0.55, 1.25, -pi / 2, 1.5 * pi),
                (1, -0.7),
                (3, -0.7),
                (6, -0.7),
            ],
            -0.1,
            1.1,
        )
    if i in {1, 7, 18}:
        # Running arches, with a different length and rebound in each cycle.
        jumps = {1: 6, 7: 4, 18: 3}[i]
        length = {1: 17, 7: 11, 18: 9}[i]
        pts = [(-length - 0.5, -0.8)]
        for j in range(jumps):
            left = -length + 2 * length * j / jumps
            power = 3.0 if i == 18 else (1.0 + j * 0.2 if i == 1 else 3.2 - 0.5 * j)
            for k in range(10):
                s = k / 10
                pts.append((left + 2 * length * s / jumps, 4 * power * s * (1 - s) - 0.8))
        pts.append((length, -0.8))
        return pts, (0.28 if i != 1 else 0.38), (0.72 if i != 1 else 0.62)
    if i == 2:
        return wave(80, -7, 7, lambda u: 0.21 * sin(13 * tau * u) + 0.43 * sin(tau * u)), 0.28, 0.73
    if i == 3:
        return (
            [(3 * sin(k * 0.71) + 0.83 * sin(1.7 * k), 1.7 * sin(0.28 * k)) for k in range(60)],
            0.04,
            0.94,
        )
    if i == 4:
        return [(-4, -0.5), (0, 0.68), (4, -0.5)], 0.5, 0.5
    if i == 5:
        return (
            [(-4, -2), (-2, 1.3), (-0.65, 1.5), (0.7, 0), (1.4, -0.61), (3, -0.5), (4.5, 1.6)],
            0.09,
            0.91,
        )
    if i == 6:
        return [(1.8 * sin(k * 0.88) + 0.8 * sin(1.82 * k), -3 + k * 0.21) for k in range(30)], 0.18, 0.85
    if i == 8:
        return [(-7, 0), (0, 0), (7, 0)], 0.5, 0.5
    if i == 9:
        return [(-8, 1), (-3, -1), (-1, 0.55), (2, -0.3), (4.5, 0), (7, 0)], -0.1, 0.54
    if i == 10:
        return wave(36, -12, 12, lambda u: 0.42 * sin(u * tau * 6) + 0.7 * sin(u * tau * 2)), 0.27, 0.73
    if i == 11:
        return (
            [
                (-7, 1.6),
                (2.5, 1.6),
                (3, 1.1),
                (3, 0.6),
                (2.6, 0.2),
                (-0.8, 0.2),
                (-1.1, -0.1),
                (-1.1, -0.7),
                (2, -0.7),
                (2.6, -1.3),
                (2.6, -2),
                (-2.8, -2),
                (-3.4, -1.4),
                (-3.4, 0.4),
                (-3, 0.8),
                (1, 0.8),
                (1, -1.4),
                (5.5, -1.4),
            ],
            0.01,
            0.97,
        )
    if i == 12:
        return (
            [*arc(-2.95, 0, 0.94, pi / 2, 1.5 * pi, 9), *arc(2.95, 0, 0.94, -pi / 2, pi / 2, 9)],
            0.14,
            1.14,
        )
    if i == 13:
        a = spiral(-1.9, 0, 1.7, -2.5, pi, False)
        b = spiral(1.9, 0, 1.7, 2.5, pi, True)
        return a + b, 0.0, 1.0
    if i in {14, 15, 16, 30}:
        points = [(-7, 3.6), (0, 0), (7, -3.6)]
        return (
            points,
            {14: 0.5, 15: 0.5, 16: -0.05, 30: 0.04}[i],
            {14: 1.02, 15: 1.12, 16: 0.5, 30: 0.95}[i],
        )
    if i == 17:
        return [(rng.uniform(-4.1, 4.1), rng.uniform(-2.2, 2.2)) for _ in range(37)], 0.02, 0.98
    if i == 19:
        return [(-5, 0), (0, -1.55), (5, 0)], 0.5, 0.5
    if i == 20:
        return (
            [
                (-6.0, -3.6),
                (-1.5, -1.2),
                *arc(0, 0.05, 1.49, -2.05, 3.9),
                (0.2, -1.1),
                (2.1, -0.3),
                (6, 2.5),
            ],
            -0.1,
            1.1,
        )
    if i == 21:
        return (
            [
                (-3.3, -2),
                (-2.3, -2.3),
                (0.4, -1.45),
                (1.2, -0.62),
                (0.45, -0.35),
                (-1.6, -1.1),
                (-2.9, -0.7),
                (-2.4, 0.12),
                (0.2, 0.32),
                (2.1, 1.05),
                (1.7, 2),
                (0.1, 1.4),
                (-0.45, 0.52),
                (1.55, -0.42),
                (3.5, 0.45),
            ],
            0.07,
            0.93,
        )
    if i == 22:
        return (
            [
                (2.65 * sin(k * 0.4) + 0.68 * sin(k * 1.5), 1.55 * cos(k * 0.85) + 0.55 * cos(k * 0.58))
                for k in range(73)
            ],
            0.0,
            0.98,
        )
    if i == 23:
        return (
            [
                (-2, 0.55),
                (2.6, 0.55),
                *arc(2.6, -0.04, 0.59, pi / 2 + 0.1, -pi / 2, 8),
                *arc(-2.8, 0.26, 0.89, -pi / 2, -1.5 * pi, 10),
                (2.6, 1.15),
            ],
            0.09,
            0.94,
        )
    if i == 24:
        return (
            [
                (-4, 1.5),
                *arc(2.75, 0.75, 0.75, pi / 2, -pi / 2, 10),
                *arc(-2.75, -0.75, 0.75, pi / 2, pi * 1.5, 10),
                (4, -1.5),
            ],
            0.05,
            0.95,
        )
    if i == 25:
        # Reflect a ray at the boundaries of a rectangular playing field.
        return (
            [
                (-3.8, -1.8),
                (3.8, 1.15),
                (0.95, 2.12),
                (-3.8, 0.08),
                (0.12, -2.12),
                (3.8, -0.22),
                (-0.2, 2.12),
                (-3.8, -0.1),
                (1.25, -2.12),
                (3.8, -1.07),
                (-1.75, 2.12),
                (-3.8, 0.9),
                (2.77, -2.12),
            ],
            0.02,
            0.98,
        )
    if i == 26:
        return [(rng.uniform(-3.55, 3.55), rng.uniform(-1.76, 1.76)) for _ in range(29)], 0.02, 0.98
    if i in {27, 40}:
        turns = 3 if i == 27 else 4
        left = spiral(-2.1, 0, 1.57, turns, pi / 2, False)
        right = spiral(2.1, 0, 1.57, turns, pi / 2, True)
        return left + right, 0.08, 0.92
    if i == 28:
        return [(-6.0, 1.2), (-3, -0.42), (0, -1.05), (3, -0.42), (6, 1.2)], 0.5, 0.5
    if i == 29:
        return wave(45, -7.5, 7.5, lambda u: 1.6 * sin(2.7 * tau * u)), 0.0, 1.0
    if i in {31, 32}:
        return spiral(0, 0, 2.45, 4 if i == 31 else 2, pi), 0.01, 0.98
    if i == 33:
        return (
            [(k * 0.19 - 5.51 + 1.21 * cos(k * tau / 10), 1.35 * sin(k * tau / 10)) for k in range(59)],
            0.16,
            0.84,
        )
    if i == 34:
        return (
            [
                (2.7 * sin(k * 0.16) + 0.25 * sin(k * 2.3), 1.8 * cos(k * 0.43) + 0.26 * cos(k * 1.9))
                for k in range(50)
            ],
            0.02,
            0.98,
        )
    if i == 35:
        return (
            [(q * 0.95 - 4.75 + (j % 2) * 0.95, q * 0.39 - 1.95) for q in range(10) for j in range(2)],
            0.05,
            0.92,
        )
    if i == 36:
        return [(-3.5 * sin(k * tau / 28), 2.05 * sin(k * tau / 14)) for k in range(28)], 0.12, 1.12
    if i == 37:
        return [(-5, 0.62), (-2.0, 0.15), (0, -0.37), (2, 0.11), (5, 0.68)], 0.5, 0.5
    if i == 38:
        points = []
        for j in range(10):
            r = 2.39 if j % 2 == 0 else 1.06
            a = pi / 2 - j * pi / 5
            points.append((r * cos(a), r * sin(a)))
        return points, 0.15, 1.15
    if i == 39:
        return [(3.25 * (-1) ** (k + 1), 2.0 - 0.44 * k) for k in range(10)], 0.0, 1.0
    raise ValueError("路径样式不存在")


def spline(g, i, points, t):
    line = g.geo("CurvePrimitiveLine")
    line.inputs["End"].default_value = (1.0, 0.0, 0.0)
    resample = g.geo("ResampleCurve")
    g.wire(line.outputs[0], resample.inputs["Curve"])
    resample.inputs["Count"].default_value = len(points)
    coords = g.geo("IndexSwitch", data_type="VECTOR")
    coords.name = "BA.Route"
    coords.label = "路径控制点"
    while len(coords.index_switch_items) < len(points):
        coords.index_switch_items.new()
    for socket, (x, y) in zip(list(coords.inputs)[1:], points):
        socket.default_value = (x, y, 0.0)
    g.wire(g.geo("InputIndex").outputs[0], coords.inputs["Index"])
    x, y, _ = g.parts(coords.outputs[0])
    width = g.parameter("路径宽度", 100, 1, 10000)
    height = g.parameter("路径高度", 100, 0, 10000)
    x = g.mul(x, g.mul(0.01, width))
    y = g.mul(y, g.mul(0.01, height))
    if i == 4:
        y = g.add(y, g.mul(x, g.mul(0.34, g.sine(g.mul(t, tau * 2)))))
    elif i == 19:
        y = g.mul(y, g.pow(g.maximum(0, g.sine(g.mul(t, pi))), 8))
    elif i == 28:
        y = g.mul(y, g.mul(g.sine(g.mul(t, pi)), g.add(1, g.mul(0.36, g.sine(g.mul(t, tau * 3))))))
    elif i == 37:
        y = g.mul(y, g.inv(t))
    data = g.set_position(resample.outputs[0], g.combine(x, y, 0.0))
    closed = i in {12, 36, 38}
    if closed:
        close = g.geo("SetSplineCyclic")
        g.wire(data, close.inputs["Curve"])
        close.inputs["Cyclic"].default_value = True
        data = close.outputs[0]
    if i not in {11, 19, 25, 35, 38, 39}:
        smooth = g.geo("CurveSplineType", spline_type="CATMULL_ROM")
        g.wire(data, smooth.inputs["Curve"])
        data = smooth.outputs[0]
    return data, closed


def animate(g, data, spec, idx, rank, t):
    i = spec["track"]
    p = g.parameter
    points, start, end = route(i)
    t = g.choose(g.boolean("反向运动"), t, g.inv(t))
    path, closed = spline(g, i, points, t)
    length = g.geo("CurveLength")
    g.wire(path, length.inputs["Curve"])
    distance = g.maximum(0.00001, length.outputs["Length"])
    pos = g.geo("InputPosition").outputs[0]
    x, y, _ = g.parts(pos)
    phase = t
    if i in {21, 22, 24, 26, 31, 32, 34, 35, 36}:
        phase = ramp(g, rank, t, p("错开", 0.25 if i != 21 else 1.1, 0, 12))
    if i in {1, 18}:
        phase = g.add(t, g.mul(0.011, g.sine(g.mul(t, tau * 5))))
    spacing = {
        2: 0.55,
        6: 0.83,
        10: 0.86,
        13: 1.0,
        22: 0.72,
        25: 1.15,
        26: 0.69,
        27: 0.66,
        33: 0.85,
        35: 1.06,
        38: 1.12,
        40: 0.55,
    }.get(i, 1.0)
    gap = g.mul(0.01, p("字距比例", 100 * spacing, 1, 10000))
    margin = p("起始边距", 0, -500, 500)
    rot = g.boolean("随路径旋转", i not in {2, 6, 8, 14, 15, 16, 17, 18, 19, 25, 30, 35})
    if i == 3:
        gap = g.mul(gap, g.choose(t, -3.8, 1))
    if i in {22, 23, 31, 32, 33}:
        gap = g.mul(gap, g.add(1, g.mul(0.32, g.sine(g.mul(t, tau * 4)))))
    offset = g.add(g.mul(x, gap), margin)
    # Travel as one run. Staggering the margin per letter can cancel
    # the natural advance width entirely on a long, folded path.
    travel = g.choose(phase if i in {1, 18, 21} else t, start, end)
    factor = g.add(travel, g.div(offset, distance))
    u = g.frac(factor) if closed else g.clip(factor)
    sampler = g.geo("SampleCurve")
    g.wire(path, sampler.inputs["Curves"])
    g.wire(u, sampler.inputs["Factor"])
    # On a poly spline Blender interpolates the vertex tangents at corners.
    # A short arc-length difference keeps the heading of each straight run.
    neighbors = []
    for offset_m in (-0.012, 0.012):
        sample = g.geo("SampleCurve")
        at = g.add(u, g.div(offset_m, distance))
        g.wire(path, sample.inputs["Curves"])
        g.wire(g.frac(at) if closed else g.clip(at), sample.inputs["Factor"])
        neighbors.append(sample.outputs["Position"])
    direction = g.vec("NORMALIZE", g.vec("SUBTRACT", neighbors[1], neighbors[0]))
    tx, ty, _ = g.parts(direction)
    px, py, _ = g.parts(sampler.outputs["Position"])
    if not closed:
        # Outside an open path, extend its tangent instead of stacking every
        # remaining letter on its end point.
        extension = g.mul(g.minus(factor, u), distance)
        px = g.add(px, g.mul(extension, tx))
        py = g.add(py, g.mul(extension, ty))
    angle = g.mul(rot, g.op("ARCTAN2", ty, tx))
    altitude = g.add(y, p("基线偏移", 0, -500, 500))
    scale = 1.0
    fade = 1.0
    strength = 1.0
    if i in {3, 5, 6, 8, 9, 16, 17, 21, 32, 34, 35, 36, 37}:
        strength = g.inv(ease(g, g.mul(3, g.minus(t, 2 / 3))))
    if i in {5, 6, 8}:
        u = ramp(g, rank, t, 0.82)
        if i == 5:
            w = g.sine(g.mul(pi, u))
            scale = g.add(1, g.mul(w, g.random(idx, 117, 0.2, 1.5)))
            altitude = g.add(altitude, g.mul(1.8, w))
        else:
            fade = g.clip(g.mul(u, 3))
            scale = g.add(0.01, g.mul(0.99, u))
            altitude = g.minus(altitude, g.mul(3.8, g.inv(u)))
            if i == 8:
                data = rotate(g, data, g.mul(tau * 3, g.inv(u)))
    if i in {2, 10}:
        scale = 0.36 if i == 2 else 0.82
        step = g.add(g.mul(t, 11), g.mul(0.22, idx))
        altitude = g.add(altitude, g.mul(0.075, g.sine(g.mul(tau, step))))
    if i in {12, 38}:
        scale = 0.76
    if i in {11, 31, 32}:
        scale = g.maximum(0.045, g.inv(phase))
    if i in {13, 29}:
        scale = g.add(0.03, g.mul(0.68 if i == 13 else 0.97, g.sine(g.mul(pi, phase))))
    if i == 21:
        scale = g.maximum(0.001, phase)
        altitude = g.add(altitude, g.mul(2.3, g.inv(phase)))
    if i == 22:
        size = g.random(idx, 9, 0.44, 1)
        scale = g.add(size, g.mul(g.sine(g.mul(phase, pi)), g.random(idx, 319, 0.1, 1.25)))
    if i in {23, 24}:
        scale = g.add(0.25, g.mul(0.75, g.sine(g.mul(pi, phase))))
    if i == 25:
        scale = g.add(1, g.mul(0.64, g.sine(g.mul(phase, tau * 3.5))))
    if i == 26:
        wave = g.sine(g.mul(pi, phase))
        scale = g.add(0.35, g.mul(wave, g.random(idx, 81, 0.12, 1.72)))
        fade = g.inv(g.mul(0.87, wave))
    if i in {27, 40}:
        scale = 0.63 if i == 27 else 0.5
    if i in {35, 36}:
        scale = g.choose(phase, 0.43, 1.0)
    if i == 37:
        bounce = g.mul(g.inv(t), g.abs(g.sine(g.mul(t, tau * 3))))
        altitude = g.add(altitude, g.mul(bounce, p("跳跃高度", 4.35, 0, 100)))
    strength = g.mul(strength, g.mul(0.01, p("路径影响", 100, 0, 100)))
    # Translate only after rotating the local glyph; its original pivot stays
    # available to the field evaluating the sample position.
    dx = g.minus(g.minus(px, g.mul(altitude, g.sine(angle))), x)
    dy = g.minus(g.add(py, g.mul(altitude, g.op("COSINE", angle))), y)
    data = resize(g, data, g.choose(strength, 1, scale))
    data = rotate(g, data, g.mul(strength, angle))
    data = translate(g, data, g.mul(strength, dx), g.mul(strength, dy))
    return tint(g, data, g.choose(strength, 1, fade))
