# SPDX-License-Identifier: GPL-3.0-or-later
"""Rotating pivots, staggered line movement and irregular physical text motion."""

from math import pi, tau

from . import materials
from .text_art import tint
from .text_choreo import band, ease, ramp, resize, skew, track, translate
from .text_graphics import rotate


def pivot(g, data, angle, x, y):
    # Move the centre of rotation without changing the resting layout.
    sine = g.sine(angle)
    cosine = g.inv(g.op("COSINE", angle))
    dx = g.add(g.mul(x, cosine), g.mul(y, sine))
    dy = g.minus(g.mul(y, cosine), g.mul(x, sine))
    return translate(g, rotate(g, data, angle), dx, dy)


def orbit(g, data, key, i, rank, t):
    p = g.parameter
    if key == "retro":
        angle = g.mul(t, g.mul(pi / 180, p("旋转", -720, -36000, 36000)))
        n = g.geo("RotateInstances")
        g.wire(data, n.inputs[0])
        center = g.point("旋转中心", 0.0, 0.0)
        g.wire(center, n.inputs["Pivot Point"])
        n.inputs["Local Space"].default_value = False
        rotation = materials.node(g.t, "FunctionNodeEulerToRotation", 0)
        g.wire(g.combine(0, 0, angle), rotation.inputs[0])
        g.wire(rotation.outputs[0], n.inputs["Rotation"])
        return n.outputs[0]
    if key == "newton":
        q = ease(g, band(g, rank, t, p("选区宽度", 0.25, 0.01, 2)))
        phase = g.mul(t, p("震荡次数", 8.0, 0.01, 50))
        weight = g.add(0.94, g.mul(0.06, g.sine(g.mul(tau, phase))))
        return translate(g, data, y=g.mul(q, g.mul(weight, p("抬升高度", 2.0, -100, 100))))
    u = ramp(g, rank, t, p("错开", {"chairs": 3.33, "tire": 1, "leaves": 1, "kinematic": 0.3}[key], 0, 30))
    residual = g.inv(u)
    if key in {"tire", "chairs"}:
        wide = key == "tire"
        x = p("锚点 X", -4.6 if wide else 0.60, -100, 100)
        y = p("锚点 Y", 0.19 if wide else -0.60, -100, 100)
        degrees = p("旋转", 2340 if wide else 360, -36000, 36000)
        theta = g.mul(residual, g.mul(pi / 180, degrees))
        if wide:
            stretch = g.choose(residual, 1, g.mul(0.01, p("垂直缩放", 600, -3000, 3000)))
            data = resize(g, data, 1, stretch)
        return pivot(g, data, theta, x, y)
    # Nested hinges compose in order; different ranges stop at different times.
    fall = key == "leaves"
    amplitude = p("锚点距离", 1.0, 0, 20)
    spin = g.mul(0.01, p("旋转幅度", 100, -2000, 2000))
    if fall:
        hinges = ((-0.09, 0.52, 410), (0, 1.1, 290), (0.8, 0, 320), (0, -1.76, 334), (-2.4, -0.78, 309))
    else:
        hinges = (
            (0.53, 1.09, -200),
            (-1.39, 1.1, 601),
            (0.8, -1.7, 524),
            (-1.1, -0.26, 444),
            (0, -2.45, 572),
        )
    for j, (x, y, deg) in enumerate(hinges):
        if fall:
            selected = g.random(i, j + 11, 0.35, 1)
        else:
            selected = g.op("LESS_THAN", g.frac(g.add(rank, 0.23 * j)), 1.1 if not j else 0.5)
        phase = g.mul(g.mul(selected, spin), g.pow(residual, 1.0 + j * 0.32))
        data = pivot(g, data, g.mul(phase, deg * pi / 180), g.mul(x, amplitude), g.mul(y, amplitude))
    return data


def stagger(g, data, key, i, rank, t):
    p = g.parameter
    if key == "road":
        n = p("颠簸次数", 6, 0.01, 40)
        phase = g.frac(g.mul(t, n))
        sharp = g.mul(g.clip(g.mul(phase, 12)), ease(g, g.mul(2, g.minus(1, phase))))
        return translate(g, data, y=g.mul(p("颠簸高度", 0.75, -100, 100), sharp))
    if key == "incoming":
        direction = g.minus(g.mul(2, g.op("MODULO", i, 2)), 1)
        wave = ease(g, band(g, rank, t, p("选区宽度", 0.25, 0.01, 1)))
        return translate(g, data, x=g.mul(g.mul(direction, wave), p("水平偏移", 7, -200, 200)))
    if key == "week":
        u = ramp(g, rank, t, p("错开", 5, 0, 50))
        return translate(g, data, x=g.mul(u, p("水平偏移", 11.24, -200, 200)))
    if key == "air":
        q = ease(g, band(g, rank, t, p("选区宽度", 0.25, 0.01, 1)))
        size = g.choose(q, 1, g.mul(0.01, p("缩放", 50, -3000, 3000)))
        data = resize(g, data, size)
        data = track(g, data, g.mul(q, p("字符间距", 3, -20, 20)))
        data = translate(g, data, g.mul(q, p("水平偏移", 0.58, -100, 100)))
        return tint(g, data, ramp(g, rank, t, 7))
    if key == "packet":
        q = ease(g, band(g, rank, t, p("选区宽度", 0.4, 0.01, 1)))
        enter = g.mul(q, g.random(i, 8, 0.6, 1))
        amount = g.mul(p("字符间距", 2, -30, 30), g.inv(enter))
        data = track(g, data, amount)
        return resize(g, data, g.maximum(0.001, enter))
    if key == "assembly":
        u = ramp(g, rank, t, p("错开", 2.5, 0, 50))
        dx = g.mul(g.inv(u), p("水平偏移", -6.4, -200, 200))
        dy = g.mul(p("落差", 0.88, -200, 200), g.mul(g.inv(u), g.abs(g.sine(g.mul(u, tau * 2.5)))))
        return translate(g, data, dx, dy)
    if key == "gears":
        size = p("移动幅度", 1, 0, 100)
        speed = p("旋转幅度", 1, -10, 10)
        x = y = angle = 0.0
        # Adjacent areas engage in sequence. The last two overlap the earlier
        # regions and add their offsets and rotation, like a second linkage.
        for j, (start, end, dx, dy, deg) in enumerate(
            (
                (0, 0.2, 5.17, 0, -270),
                (0.32, 0.77, 0, -2.91, 180),
                (0.60, 1.1, 0, -3.51, -90),
                (0.86, 1.1, -6, 0, 90),
                (0, 0.5, 0, -2.31, 180),
                (0.53, 0.63, 3.5, 1.4, -180),
            )
        ):
            inside = g.mul(g.op("GREATER_THAN", rank, start - 0.0001), g.op("LESS_THAN", rank, end))
            remain = g.inv(ease(g, g.minus(g.mul(t, 2.0), 0.18 * j)))
            f = g.mul(inside, remain)
            if dx:
                x = g.add(x, g.mul(f, dx))
            if dy:
                y = g.add(y, g.mul(f, dy))
            angle = g.add(angle, g.mul(f, deg * pi / 180))
        data = rotate(g, data, g.mul(angle, speed))
        return translate(g, data, g.mul(x, size), g.mul(y, size))
    if key in {"magnet", "ideas"}:
        magnet = key == "magnet"
        strength = g.inv(ramp(g, rank, t, p("错开", 3.0, 0, 30)))
        seed = p("随机种子", 22 if magnet else 5, -32768, 32768)
        phase = g.mul(tau, g.add(g.mul(t, p("频率", 1.5, 0.01, 100)), g.random(i, seed)))
        magnitude = g.mul(strength, g.add(0.78, g.mul(0.22, g.op("COSINE", phase))))
        x = g.mul(magnitude, g.mul(g.sine(phase), p("水平幅度", 6 if magnet else 4.72, -100, 100)))
        y = g.mul(magnitude, g.mul(g.op("COSINE", phase), p("垂直幅度", 4 if magnet else 5.3, -100, 100)))
        spin = g.mul(pi / 180, p("旋转", 360 if magnet else 1580, -36000, 36000))
        data = rotate(g, data, g.mul(magnitude, g.mul(spin, g.random(i, 4, -1, 1))))
        if not magnet:
            data = resize(g, data, g.choose(strength, 1, g.random(i, 27, 0.15, 2)))
            data = tint(g, data, g.inv(strength))
        return translate(g, data, x, y)
    raise ValueError("未识别的多行动画")


def organic(g, data, key, i, rank, t):
    p = g.parameter
    if key == "fish":
        speed = g.mul(t, p("频率", 12, 0.01, 100))
        # Bound the tangent near a pole to avoid discontinuous giant glyphs.
        swing = g.op("TANGENT", speed)
        d = g.div(swing, g.add(1, g.mul(0.2, g.abs(swing))))
        wobble = g.sine(g.add(speed, g.random(i, 91, 0, tau)))
        angle = g.mul(g.mul(pi / 180, p("倾斜", 15, -80, 80)), wobble)
        data = skew(g, data, angle)
        data = resize(g, data, 1, g.add(1, g.mul(d, p("拉伸幅度", 0.2, -20, 20))))
        return rotate(g, data, g.mul(pi / 180, d))
    if key == "tag":
        # A moving cluster ducks out and returns; the direction reverses
        # several times while the downward travel dies away.
        x = g.add(0.5, g.mul(0.32, g.sine(g.mul(t, tau * 2.3))))
        hit = g.clip(g.inv(g.div(g.abs(g.minus(x, rank)), p("选区宽度", 0.16, 0.01, 1))))
        active = g.mul(ease(g, hit), g.inv(ease(g, g.mul(3, g.minus(t, 0.6666)))))
        data = resize(g, data, g.choose(active, 1, 0.05))
        return translate(g, data, y=g.mul(active, p("垂直偏移", -4.5, -200, 200)))
    delay = {"insect": 2.0, "puppy": 2.0, "slice": 4.0, "pistol": 6.0, "slip": 6.66}[key]
    u = ramp(g, rank, t, p("错开", delay, 0, 50))
    a = g.inv(u)
    if key in {"insect", "puppy", "slice"}:
        scale = g.mul(0.01, p("最小宽度", 0, 0, 100))
        if key == "insect":
            a = ease(g, band(g, rank, t, p("选区宽度", 0.25, 0.01, 1)))
        w = g.maximum(0.001, g.choose(a, 1, scale))
        h = g.choose(a, 1, g.mul(0.01, p("最大高度", 2000, 0, 3000))) if key == "slice" else w
        data = resize(g, data, w, h)
        frame = g.mul(t, p("变化次数", 20, 1, 100))
        j = g.op("FLOOR", frame)
        seed = p("随机种子", 19, -32768, 32768)
        first = g.random(j, seed, 0.22, 1)
        second = g.random(g.add(j, 1), seed, 0.22, 1)
        height = g.choose(ease(g, g.frac(frame)), first, second)
        if key == "puppy":
            b = g.inv(ramp(g, rank, t, 1.5))
            a = g.minus(a, g.mul(0.85, b))
        return translate(g, data, y=g.mul(g.mul(a, height), p("垂直偏移", -7.2, -100, 100)))
    if key == "pistol":
        bounce = g.mul(g.mul(a, u), g.sine(g.mul(tau * 1.5, u)))
        shift = g.mul(p("垂直偏移", -4.0, -100, 100), g.add(a, bounce))
        scale = g.mul(4, g.mul(u, a))
        data = resize(g, data, g.choose(scale, 1, -0.50), g.add(1, scale))
        return translate(g, data, y=shift)
    strength = g.mul(a, g.random(i, 5, -1, 1))
    stretch = g.choose(a, 1, g.mul(0.01, p("垂直缩放", 3570, -10000, 10000)))
    return translate(g, resize(g, data, 1, stretch), y=g.mul(strength, p("垂直偏移", 43.91, -200, 200)))


def animate(g, data, spec, i, rank, count, t):
    if spec["action"] in {"newton", "incoming", "insect", "packet"}:
        rank = g.div(g.add(0.5, g.mul(rank, count)), g.add(count, 1))
    elif spec.get("unit") == "line":
        rank = g.choose(g.op("LESS_THAN", count, 0.5), rank, 0.5)
    fn = {"orbit": orbit, "stagger": stagger, "organic": organic}[spec["family"]]
    return fn(g, data, spec["action"], i, rank, t)
