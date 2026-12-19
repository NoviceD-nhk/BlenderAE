# SPDX-License-Identifier: GPL-3.0-or-later
"""Generators in source-pixel space, evaluated directly in the layer's shader."""

import math

import bpy

from . import channels, materials, photofx
from .deform import new_socket
from .effect_time import seconds
from .projector import RAD, centered, combine_over, describe, inside, vector_mix
from .shaderfx import Shader
from .timefx import integer


def lightning(g):
    old = g.kind == "LIGHTNING"
    w, h = g.extent
    if old:
        kind = 2
        a = photofx.point(g, "起始点", -w * 0.34, 0)
        b = photofx.point(g, "结束点", w * 0.34, 0)
        segments = integer(g, "区段", 12, 2, 120)
        hard = g.parameter("振幅", 18, 0, 500)
        detail = g.parameter("细节级别", 3, 0, 10)
        fork = channels.opacity(g, "设置分支", 50)
        spread = g.parameter("分支角度", 30, 0, 90)
        speed = g.parameter("速度", 8, 0, 500)
        stable = channels.opacity(g, "稳定性", 35)
        phase = g.mul(seconds(g), g.mul(speed, g.inv(g.mul(0.9, stable))))
        seed = g.parameter("随机植入", 0, 0, 10000)
        phase = g.add(phase, seed)
        radius = g.mul(0.5, g.parameter("核心宽度", 2, 0, 150))
        outer = g.parameter("宽度", 9, 0, 500)
        ink = g.parameter("内部颜色", (1, 1, 1))
        tint = g.parameter("外部颜色", (0.055, 0.22, 1))
        alpha = shine = 1
        decay = 0
        mode = g.option("混合模式", 2, ("正常", "相加", "滤色"))
        original = 1
        describe(g, ("宽度", "核心宽度"), "px")
        describe(g, ("设置分支", "稳定性"), "%")
        describe(g, "分支角度", "°")
    else:
        kind = g.option(
            "闪电类型", 1, ("方向", "击打", "阻断", "回弹", "全方位", "随机", "垂直", "双向击打")
        )
        a = photofx.point(g, "源点", 0, h * 0.4)
        b = photofx.point(g, "方向", 0, -h * 0.4)
        phase = g.parameter("传导率状态", 0, -10000, 10000)
        radius = g.parameter("核心半径", 2, 0, 150)
        alpha = channels.opacity(g, "核心不透明度", 75)
        ink = g.parameter("核心颜色", (1, 1, 1))
        outer = g.parameter("发光半径", 30, 0, 2000)
        shine = channels.opacity(g, "发光不透明度", 50)
        tint = g.parameter("发光颜色", (0.052, 0.13, 1))
        barrier = g.mul(0.01, g.parameter("Alpha 障碍", 0, -100, 100))
        hard = g.parameter("湍流", 0.5, 0, 5)
        fork = channels.opacity(g, "分叉", 45)
        decay = channels.opacity(g, "衰减", 18)
        original = g.checkbox("在原始图像上合成")
        detail = g.parameter("复杂度", 3, 0, 10)
        spread = g.parameter("分支角度", 33, 0, 90)
        segments = integer(g, "区段", 12, 2, 120)
        describe(g, ("核心半径", "发光半径"), "px")
        describe(g, ("分叉", "衰减", "Alpha 障碍", "核心不透明度", "发光不透明度"), "%")
        describe(g, ("核心半径", "核心不透明度", "核心颜色"), section="核心设置")
        describe(g, ("发光半径", "发光不透明度", "发光颜色"), section="发光设置")
        describe(g, "分支角度", "°")
        describe(g, ("复杂度", "分支角度", "区段"), section="细节")
    start = photofx.to_uv(g, a)
    end = photofx.to_uv(g, b)
    if not old:
        end = vector_mix(g, g.test(kind, 7), end, g.combine(g.parts(start)[0], 0))
    axis = g.vec("MULTIPLY", g.vec("SUBTRACT", end, start), (*g.size, 0))
    unit = g.vec("NORMALIZE", axis)
    length = g.maximum(0.0001, g.vec("LENGTH", axis))
    normal = g.vec("CROSS_PRODUCT", (0, 0, 1), unit)
    local = g.vec("MULTIPLY", g.vec("SUBTRACT", g.uv, start), (*g.size, 0))
    x = g.vec("DOT_PRODUCT", unit, local)
    y = g.vec("DOT_PRODUCT", normal, local)
    if not old:
        # Direction and bouncy lightning extend along the supplied ray.
        extend = g.add(g.test(kind, 1), g.test(kind, 4))
        length = g.choose(extend, length, math.hypot(*g.size))
        radial = g.add(g.test(kind, 5), g.test(kind, 6))
        angle = g.angle(x, y)
        spokes = g.choose(g.test(kind, 6), 7, 11)
        one = g.mul(math.tau, g.minus(g.frac(g.add(0.5, g.mul(spokes, g.mul(angle, 1 / math.tau)))), 0.5))
        r = g.radius(x, y)
        x = g.choose(radial, x, r)
        y = g.choose(radial, y, g.mul(r, g.div(one, spokes)))
        seed = g.op("ROUND", g.mul(spokes, g.mul(angle, 1 / math.tau)))
        phase = g.add(phase, g.mul(radial, seed))
        amp = g.mul(g.mul(hard, 0.21), g.minimum(length, min(g.size)))
    else:
        amp = g.mul(0.01, g.mul(length, hard))
    t = g.div(x, length)

    # A deterministic, spatially irregular centreline. It anchors the two
    # endpoints, and each fork evaluates this very same function at its root.
    def spine(u):
        domain = g.mul(u, segments)

        def wave(k):
            arg = g.add(g.mul(domain, k), g.mul(phase, k + 1.45))
            return g.sine(g.add(arg, g.sine(g.mul(arg, 0.375))))

        broad = g.add(g.mul(0.63, wave(1.42)), g.mul(0.39, wave(3.59)))
        envelope = g.pow(g.maximum(0, g.sine(g.mul(math.pi, g.clip(u)))), 0.47)
        fine = g.mul(0.14, wave(9.744))
        jag = g.mul(0.085, wave(22.16))
        if not old:
            broad = g.choose(g.test(kind, 4), broad, g.minus(g.mul(2, g.abs(broad)), 1))
            envelope = g.choose(g.test(kind, 3), envelope, g.pow(g.clip(u), 0.6))
            broad = g.choose(g.test(kind, 8), broad, g.mul(broad, g.abs(g.minus(g.mul(2, u), 1))))
        return g.mul(amp, g.mul(envelope, g.add(broad, g.add(fine, jag))))

    base = spine(t)
    micro = g.noise(g.combine(t, 1, 0), 64, detail, 0.62, phase)
    jitter = g.mul(g.mul(amp, 0.47), g.minus(micro, 0.5))
    beam = g.add(base, g.mul(jitter, g.sine(g.mul(math.pi, g.clip(t)))))
    if not old:
        along = g.vec("ADD", g.scale(unit, x), g.scale(normal, base))

        def mask(sign):
            off = g.vec("ADD", along, g.scale(normal, g.mul(sign, g.mul(amp, 0.84))))
            uv = g.vec("MULTIPLY_ADD", off, g.texel, start)
            return g.mul(g.sample(uv)[1], inside(g, uv))

        diff = g.minus(mask(-1), mask(1))
        beam = g.add(beam, g.mul(g.mul(amp, barrier), diff))
    distance = g.abs(g.minus(y, beam))
    distance = g.radius(distance, g.maximum(g.maximum(g.mul(-1, x), g.minus(x, length)), 0))
    for i, root in enumerate((0.12, 0.24, 0.41, 0.57, 0.69, 0.83)):
        u = g.minus(t, root)
        start_y = spine(root)
        extent = g.mul(fork, (0.42, 0.25, 0.56, 0.48, 0.34, 0.23)[i])
        slope = g.mul((1 if i % 2 else -1) * (0.46 + 0.21 * (i % 4)), g.op("TANGENT", g.mul(spread, RAD)))
        arm = g.add(start_y, g.mul(length, g.mul(u, slope)))
        bend = g.sine(g.mul(49 + i * 7, u))
        arm = g.add(arm, g.mul(g.add(g.mul(amp, 0.28), jitter), bend))
        out = g.maximum(g.mul(-1, u), g.minus(u, extent))
        d = g.radius(g.minus(y, arm), g.mul(length, g.maximum(0, out)))
        d = g.mul(d, g.add(1.2, g.mul(3, g.clip(g.div(u, g.maximum(0.001, extent))))))
        distance = g.minimum(distance, g.choose(g.op("GREATER_THAN", fork, 0.025 + i * 0.13), 1e6, d))
    core = g.mul(alpha, g.inv(g.feather(distance, radius, 1)))
    glow = g.mul(shine, g.pow(g.inv(g.clip(g.div(distance, g.maximum(outer, 0.001)))), 3))
    opacity = g.inv(g.mul(decay, g.clip(t)))
    glow = g.mul(opacity, g.mul(glow, g.op("GREATER_THAN", outer, 0)))
    core = g.mul(opacity, core)
    line, mask = combine_over(g, ink, core, tint, glow)
    if old:
        line = channels.pick(
            g, mode, (line, g.vec("ADD", g.color, line), g.mix(1, g.color, line, "SCREEN")), True
        )
    color, g.opacity = combine_over(g, line, mask, g.color, g.mul(original, g.opacity))
    return color


def threads(g):
    width = g.parameter("宽度", 12, 0.1, 4000)
    height = g.parameter("高度", 12, 0.1, 4000)
    over = integer(g, "交叠", 1, 1, 20)
    angle = g.mul(RAD, g.parameter("方向", 0, -36000, 36000))
    local = centered(g, "中心")
    cover = channels.opacity(g, "覆盖率", 90)
    shadow = channels.opacity(g, "阴影", 55)
    texture = channels.opacity(g, "纹理", 60)
    describe(g, ("覆盖率", "阴影", "纹理"), "%")
    describe(g, "高度", "px")
    x, y, _ = g.parts(g.vec("DIVIDE", rotate_z(g, local, angle), g.combine(width, height, 1)))
    line = g.add(g.op("FLOOR", x), g.op("FLOOR", y))
    top = g.op("LESS_THAN", g.frac(g.div(line, g.mul(2, over))), 0.5)

    def thread(u):
        d = g.fract_abs(u)
        mask = g.inv(g.feather(d, cover, 0.07))
        t = g.div(d, g.maximum(cover, 0.001))
        v = g.op("SQRT", g.clip(g.inv(g.mul(t, t))))
        value = g.mul(v, g.add(0.92, g.mul(0.08, g.sine(g.mul(43, u)))))
        return mask, g.choose(texture, 1, value)

    a, v = thread(x)
    b, h = thread(y)
    above = g.choose(top, b, a)
    top_shade = g.choose(top, h, v)
    under = g.choose(top, v, h)
    value = g.choose(above, g.mul(under, g.inv(shadow)), top_shade)
    g.opacity = g.mul(g.opacity, g.maximum(a, b))
    return g.scale(g.color, value)


def rotate_z(g, point, angle):
    from .projector import rotate

    return rotate(g, point, g.combine(0, 0, angle))


def rays(g):
    lamp = photofx.to_uv(g, photofx.point(g, "中心"))
    intensity = g.mul(0.01, g.parameter("强度", 110, 0, 10000))
    delta = g.vec("SUBTRACT", g.uv, lamp)
    burst = g.kind == "LIGHT_BURST"
    if burst:
        length = g.mul(0.01, g.parameter("光线长度", 50, -400, 400))
        mode = g.option("爆发", 2, ("直线", "淡化", "中心"))
        halo = g.checkbox("光晕 Alpha")
        replace = g.checkbox("替换颜色")
        source_color = g.inv(replace)
        describe(g, "光线长度", "%")
    else:
        radius = g.parameter("半径", min(g.size) * 0.3, 0.01, 30000)
        soft = g.parameter("扭曲柔和度", 15, 0, 1000)
        shape = g.option("形状", 1, ("圆形", "矩形"))
        angle = g.mul(RAD, g.parameter("方向", 0, -36000, 36000))
        source_color = g.checkbox("来自源的颜色", True)
        boost = g.checkbox("允许增亮", True)
        transfer = g.option("传递模式", 2, ("无", "相加", "滤色", "变亮"))
        point = g.vec("MULTIPLY", delta, (*g.size, 0))
        axis = g.vec("ABSOLUTE", rotate_z(g, point, angle))
        x, y, _ = g.parts(axis)
        dist = g.choose(g.test(shape, 2), g.vec("LENGTH", point), g.maximum(x, y))
        length = g.minimum(1, g.div(radius, g.maximum(dist, 1)))
        jitter = g.scale(g.vec("CROSS_PRODUCT", (0, 0, 1), delta), g.div(soft, g.maximum(dist, 1)))
    tint = g.parameter("光线颜色", (1, 1, 1))
    total = (0, 0, 0)
    weight, alpha = 0, 0
    for i in range(18):
        t = i / 17
        if burst:
            factor = g.choose(g.test(mode, 3), g.inv(g.mul(t, length)), g.add(1, g.mul(2 * t - 1, length)))
            w = g.choose(g.test(mode, 2), 1, 1 - t)
            uv = g.vec("ADD", lamp, g.scale(delta, factor))
        else:
            f = g.mul(t, length)
            uv = g.vec("ADD", lamp, g.scale(delta, f))
            uv = g.vec("ADD", uv, g.scale(jitter, (i % 5 - 2) * 0.055))
            w = g.mul(length, 0.5 + t)
        c, a = g.sample(uv)
        a = g.mul(a, inside(g, uv))
        color = g.mix(source_color, tint, c)
        lum = channels.gray(g, c)
        if burst:
            a = g.choose(halo, a, g.abs(g.minus(a, g.opacity)))
        else:
            a = g.mul(a, g.choose(source_color, lum, 1))
        total = g.vec("ADD", total, g.scale(color, g.mul(w, a)))
        alpha = g.add(alpha, g.mul(w, a))
        weight = g.add(weight, w)
    exposure = g.div(intensity, weight if burst else 18)
    light = g.scale(total, exposure)
    alpha = g.clip(g.mul(alpha, exposure))
    if burst:
        g.opacity = g.maximum(g.opacity, alpha)
        return g.vec("ADD", g.color, light)
    light = g.mix(boost, g.vec("MINIMUM", light, (1, 1, 1)), light)
    g.opacity = g.choose(g.test(transfer, 1), g.maximum(g.opacity, alpha), alpha)
    return channels.pick(
        g,
        transfer,
        (
            light,
            g.vec("ADD", g.color, light),
            g.mix(1, g.color, light, "SCREEN"),
            g.vec("MAXIMUM", g.color, light),
        ),
        True,
    )


def iterate():
    # Keep the node editor readable by collecting the repeated operation
    # into a nested group. Limit escaped iterates before they overflow.
    from .deform import Graph

    class Step(Shader):
        def __init__(self, t):
            Graph.__init__(self, t)

    t = bpy.data.node_groups.new("复数迭代", "ShaderNodeTree")
    t["bae_iteration"] = True
    for name in ("z", "c"):
        new_socket(t, name, "NodeSocketVector")
    new_socket(t, "三次幂")
    new_socket(t, "次数")
    new_socket(t, "z", "NodeSocketVector", True)
    new_socket(t, "次数", output=True)
    entry = materials.node(t, "NodeGroupInput", -500)
    end = materials.node(t, "NodeGroupOutput", 900)
    s = Step(t)
    old, c, cubic, count = entry.outputs[:4]
    x, y, alive = s.parts(old)
    xx, yy = s.mul(x, x), s.mul(y, y)
    zx = s.choose(cubic, s.minus(xx, yy), s.mul(x, s.minus(xx, s.mul(3, yy))))
    zy = s.mul(y, s.choose(cubic, s.mul(2, x), s.minus(s.mul(3, xx), yy)))
    z = s.vec("ADD", s.combine(zx, zy), c)
    mag = s.vec("DOT_PRODUCT", z, z)
    active = s.mul(alive, s.op("LESS_THAN", mag, 4))
    result = vector_mix(s, alive, old, z)
    rx, ry, _ = s.parts(result)
    s.wire(s.combine(rx, ry, active), end.inputs[0])
    s.wire(s.add(count, active), end.inputs[1])
    s.align_nodes()
    return t


def fractal(g):
    mode = g.option(
        "设置选项",
        1,
        (
            "曼德布罗特",
            "曼德布罗特反向",
            "曼德布罗特在朱莉娅上",
            "曼德布罗特反向在朱莉娅上",
            "朱莉娅",
            "朱莉娅反向",
        ),
    )
    formula = g.option("等式", 1, ("z² + c", "z³ + c"))
    cx = g.parameter("X（实部）", -0.56, -100, 100)
    cy = g.parameter("Y（虚部）", 0, -100, 100)
    zoom = g.parameter("放大率", 0, -14, 26)
    jx = g.parameter("朱莉娅 X", -0.76, -100, 100)
    jy = g.parameter("朱莉娅 Y", 0.114, -100, 100)
    limit = integer(g, "扩展限制", 36, 2, 48)
    palette = g.option("调板", 1, ("亮度渐变", "色相轮", "黑白", "纯色", "扩展角度", "灰度"))
    hue = g.mul(1 / 360, g.parameter("色相", 213, -36000, 36000))
    period = g.parameter("循环步骤", 13, 1, 100)
    offset = g.parameter("循环位移", 0, -10000, 10000)
    transparent = g.checkbox("透明")
    describe(g, "色相", "°")
    describe(g, ("调板", "色相", "循环步骤", "循环位移", "透明"), section="颜色")
    coord = g.scale(centered(g), g.div(2.5 / g.size[1], g.pow(2, zoom)))
    p = g.vec("ADD", coord, g.combine(cx, cy))
    julia = g.op("GREATER_THAN", mode, 4.5)
    inverse = g.test(g.op("MODULO", mode, 2), 0)
    p = vector_mix(g, julia, p, coord)
    x, y, _ = g.parts(p)
    reciprocal = g.scale(g.combine(x, g.mul(-1, y)), g.div(1, g.maximum(1e-12, g.vec("DOT_PRODUCT", p, p))))
    p = vector_mix(g, inverse, p, reciprocal)
    cross = g.add(g.test(mode, 3), g.test(mode, 4))
    const = g.combine(jx, jy)
    init = g.vec("ADD", g.scale(p, julia), g.scale(const, cross))
    z = g.vec("ADD", init, (0, 0, 1))
    c = vector_mix(g, julia, p, const)
    cubic = g.test(formula, 2)
    n = 0
    kernel = iterate()
    for i in range(48):
        node = g.make("Group")
        node.node_tree = kernel
        node.label = "迭代 " + str(i + 1)
        for v, socket in zip((z, c, cubic, n), node.inputs):
            g.wire(v, socket)
        z, n = node.outputs[:2]
    exterior = g.op("LESS_THAN", n, limit)
    x, y, _ = g.parts(z)
    phase = g.frac(g.div(g.add(n, offset), period))
    angle = g.add(0.5, g.mul(1 / math.tau, g.angle(x, y)))
    brightness = g.add(0.12, g.mul(0.88, g.fract_abs(g.add(phase, 0.5))))
    colors = (
        g.colorize((hue, 0.8, brightness), "HSV"),
        g.colorize((g.frac(g.add(phase, hue)), 0.91, 1), "HSV"),
        channels.rgb(g, g.op("MODULO", n, 2)),
        g.colorize((hue, 0.86, 1), "HSV"),
        g.colorize((g.frac(g.add(angle, hue)), 0.85, 1), "HSV"),
        channels.rgb(g, brightness),
    )
    g.opacity = g.mul(g.opacity, g.choose(transparent, 1, exterior))
    return g.scale(channels.pick(g, palette, colors, True), exterior)


def build(g):
    return {
        "ADV_LIGHTNING": lightning,
        "LIGHTNING": lightning,
        "THREADS": threads,
        "LIGHT_BURST": rays,
        "LIGHT_RAYS": rays,
        "MANDELBROT": fractal,
    }[g.kind](g)
