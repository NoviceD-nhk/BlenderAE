# SPDX-License-Identifier: GPL-3.0-or-later
"""Two-source transitions, including a transparent 'none' choice for the back layer."""

import math

from . import channels, flowfx
from .photofx import point, to_uv
from .projector import RAD, describe, inside
from .references import reference
from .timefx import integer


def amount(g):
    describe_label = "过渡完成度" if g.kind == "CARD_WIPE" else "完成度"
    done = channels.opacity(g, describe_label, 0)
    describe(g, describe_label, "%")
    return done


def dissolve(g, color, alpha, back, opacity, phase):
    output, g.opacity = g.average([(color, alpha, g.inv(phase)), (back, opacity, phase)])
    return output


def shifted(g, coord):
    c, a = g.sample(coord, repeat=1)
    return c, g.mul(a, inside(g, coord))


def glass(g):
    done = amount(g)
    blur = g.parameter("柔和度", 6, 0, 1000)
    distance = g.parameter("置换量", 35, -5000, 5000)
    describe(g, ("柔和度", "置换量"), "px")
    back, alpha = reference(g, "显示图层", optional=True)
    v, x, y = flowfx.field(g, "渐变图层", g.add(1, g.mul(0.35, blur)))
    fade = g.add(0.015, g.mul(0.25, g.clip(g.mul(0.02, blur))))
    t = g.add(done, g.mul(g.minus(done, 0.5), fade))
    factor = g.feather(t, g.clip(v), fade)
    active = g.mul(4, g.mul(factor, g.inv(factor)))
    shift = g.mul(distance, active)
    uv = g.offset(g.mul(x, shift), g.mul(y, shift))
    c, a = g.sample(uv, repeat=1)
    gloss = g.mul(active, g.mul(2, g.radius(x, y)))
    c = g.vec("ADD", c, channels.rgb(g, gloss))
    return dissolve(g, c, a, back, alpha, factor)


def image(g):
    done = amount(g)
    width = channels.opacity(g, "边缘柔和度", 10)
    blur = g.parameter("模糊", 0, 0, 1000)
    flip = g.checkbox("反转渐变")
    describe(g, "边缘柔和度", "%")
    describe(g, "模糊", "px")
    describe(g, ("属性", "模糊", "反转渐变"), section="渐变")
    v, *_ = flowfx.field(g, "渐变图层", g.mul(0.4, blur))
    v = g.clip(v)
    weight = g.choose(flip, v, g.inv(v))
    width = g.maximum(width, 0.0001)
    t = g.add(done, g.mul(g.minus(done, 0.5), width))
    g.opacity = g.mul(g.opacity, g.feather(weight, t, width))
    return g.color


def radial(g):
    original = g.opacity
    done = amount(g)
    center = to_uv(g, point(g, "中心"))
    reverse = g.checkbox("反向过渡")
    delta = g.vec("SUBTRACT", g.uv, center)
    size = (*g.size, 0)
    radius = g.vec("LENGTH", g.vec("MULTIPLY", delta, size))
    far = g.vec("MAXIMUM", center, g.vec("SUBTRACT", (1, 1, 0), center))
    max_r = g.maximum(0.001, g.vec("LENGTH", g.vec("MULTIPLY", far, size)))
    t = g.choose(reverse, done, g.inv(done))
    gap = g.mul(t, max_r)
    distance = g.minus(radius, gap)
    visible = g.choose(reverse, distance, g.mul(-1, distance))
    # The travelling lip curls the source away from the outer edge.
    depth = g.mul(0.16, g.mul(max_r, g.mul(4, g.mul(t, g.inv(t)))))
    curl = g.clip(g.inv(g.div(visible, g.maximum(depth, 0.001))))
    shift = g.mul(depth, g.mul(curl, curl))
    shift = g.choose(reverse, shift, g.mul(-1, shift))
    fold = g.inv(g.div(shift, g.maximum(radius, 0.001)))
    uv = g.vec("ADD", center, g.scale(delta, fold))
    c, a = shifted(g, uv)
    cover = g.feather(visible, 0, 1)
    g.opacity = g.mul(a, g.mul(cover, g.op("LESS_THAN", done, 0.999999)))
    c = g.scale(c, g.inv(g.mul(0.48, curl)))
    untouched = g.op("LESS_THAN", done, 0.000001)
    g.opacity = g.choose(untouched, g.opacity, original)
    return g.mix(untouched, c, g.color)


def axis(g, label):
    angle = g.mul(RAD, g.parameter(label, 0, -36000, 36000))
    describe(g, label, "°")
    return g.combine(g.sine(angle), g.op("COSINE", angle))


def scale_wipe(g):
    s = g.parameter("缩放", 1, -1000, 1000)
    origin = to_uv(g, point(g, "中心"))
    direction = axis(g, "方向")
    delta = g.vec("MULTIPLY", g.vec("SUBTRACT", g.uv, origin), (*g.size, 0))
    distance = g.vec("DOT_PRODUCT", delta, direction)
    stretch = g.maximum(0, distance)
    shift = g.mul(stretch, g.minus(g.div(1, s), 1))
    p = g.vec("MULTIPLY_ADD", g.scale(direction, shift), g.texel, g.uv)
    color, alpha = shifted(g, p)
    visible = g.maximum(g.op("LESS_THAN", distance, 0.0001), g.op("GREATER_THAN", g.abs(s), 0.0001))
    g.opacity = g.mul(visible, alpha)
    return color


def twist(g):
    done = amount(g)
    center = to_uv(g, point(g, "中心"))
    shade = g.checkbox("着色", True)
    direction = axis(g, "轴")
    delta = g.vec("MULTIPLY", g.vec("SUBTRACT", g.uv, center), (*g.size, 0))
    tangent = g.vec("CROSS_PRODUCT", (0, 0, 1), direction)
    across = g.vec("DOT_PRODUCT", tangent, delta)
    along = g.vec("DOT_PRODUCT", direction, delta)
    span = g.vec("DOT_PRODUCT", g.vec("ABSOLUTE", direction), (*g.size, 0))
    y = g.minus(g.clip(g.add(0.5, g.div(along, g.maximum(0.001, span)))), 0.5)
    angle = g.mul(math.pi, g.clip(g.add(g.minus(g.mul(2, done), 0.5), y)))
    cos = g.op("COSINE", angle)
    fade = g.op("LESS_THAN", cos, 0)
    shift = g.mul(across, g.minus(g.div(1, g.maximum(0.001, g.abs(cos))), 1))
    uv = g.vec("MULTIPLY_ADD", g.scale(tangent, shift), g.texel, g.uv)
    c, a = shifted(g, uv)
    b, alpha = reference(g, "背面", uv, stretch=0, optional=True)
    alpha = g.mul(alpha, inside(g, uv))
    color = dissolve(g, c, a, b, alpha, fade)
    strength = g.mul(shade, g.mul(0.7, g.inv(g.abs(cos))))
    return g.scale(color, g.inv(strength))


def warpo(g):
    done = amount(g)
    mode = g.option("驱动", 1, ("亮度", "对比度差", "亮度差", "局部差异"))
    soft = g.parameter("平滑度", 6, 0, 1000)
    size = g.parameter("扭曲量", 40, -4000, 4000)
    direction = g.option("扭曲方向", 1, ("共同", "反向", "旋转"))
    span = channels.opacity(g, "混合范围", 60)
    describe(g, ("平滑度", "扭曲量"), "px")
    describe(g, "混合范围", "%")
    delta = g.maximum(0.0001, g.mul(0.48, soft))

    def reactor(i, j):
        uv = g.offset(g.mul(i, delta), g.mul(j, delta))
        c, _ = g.sample(uv, repeat=1)
        b, _ = reference(g, "显示图层", uv, optional=True)
        x = channels.gray(g, c)
        y = channels.gray(g, b)
        return channels.pick(
            g,
            mode,
            (
                g.mul(0.5, g.add(x, y)),
                g.minus(g.abs(g.minus(x, 0.5)), g.abs(g.minus(y, 0.5))),
                g.minus(x, y),
                g.vec("LENGTH", g.vec("SUBTRACT", c, b)),
            ),
        )

    x = g.minus(reactor(1, 0), reactor(-1, 0))
    y = g.minus(reactor(0, 1), reactor(0, -1))
    delta = g.combine(x, y)
    twist = g.vec("CROSS_PRODUCT", (0, 0, 1), delta)
    move = g.mix(g.test(direction, 3), delta, twist)
    move = g.vec("MULTIPLY", move, g.texel)
    shift = g.scale(move, g.mul(size, g.mul(4, g.mul(done, g.inv(done)))))
    c, a = g.sample(g.vec("ADD", g.uv, shift), repeat=1)
    uv = g.vec("ADD", g.uv, g.scale(shift, g.choose(g.test(direction, 1), -1, 1)))
    b, alpha = reference(g, "显示图层", uv, optional=True)
    return dissolve(g, c, a, b, g.mul(alpha, inside(g, uv)), g.feather(done, 0.5, span))


def cards(g):
    done = amount(g)
    width = g.mul(0.01, g.parameter("过渡宽度", 20, 0, 1000))
    tie = g.option("行和列", 1, ("独立", "列跟随行"))
    rows = integer(g, "行", 10, 1, 1000)
    cols = g.choose(g.test(tie, 2), integer(g, "列", 10, 1, 1000), rows)
    size = g.parameter("卡片缩放", 1, 0.001, 100)
    flip = g.option("翻转轴", 1, ("X 轴", "Y 轴", "随机"))
    way = g.option("翻转方向", 1, ("正向", "反向", "交替"))
    order = g.option(
        "翻转顺序",
        1,
        ("从左到右", "从右到左", "从上到下", "从下到上", "从中心向外", "从外向内", "渐变", "随机"),
    )
    random = channels.opacity(g, "时间随机性", 0)
    seed = integer(g, "随机植入", 0, 0, 65535)
    pos = g.parameter("位置抖动", 0, 0, 1000)
    rot = g.mul(RAD, g.parameter("旋转抖动", 0, 0, 360))
    swing = g.mul(RAD, g.parameter("旋转 Y", 0, -180, 180))
    shadow = channels.opacity(g, "着色", 65)
    describe(g, ("过渡宽度", "时间随机性", "着色"), "%")
    describe(g, ("旋转抖动", "旋转 Y"), "°")
    describe(g, "位置抖动", "px")
    grid = g.combine(cols, rows, 1)
    cells = g.vec("FLOOR", g.vec("MULTIPLY", g.uv, grid))
    center = g.vec("DIVIDE", g.vec("ADD", cells, (0.5, 0.5, 0)), grid)
    x, y, _ = g.parts(center)
    radius = g.mul(math.sqrt(2), g.radius(g.minus(x, 0.5), g.minus(y, 0.5)))
    m, _ = reference(g, "渐变图层", center)
    u, v, w = g.parts(g.white(cells, seed, rgb=True))
    phase = channels.pick(
        g, order, (x, g.inv(x), g.inv(y), y, radius, g.inv(radius), g.clip(channels.gray(g, m)), w)
    )
    phase = g.choose(random, phase, u)
    speed = g.maximum(0.0001, width)
    t = g.clip(g.div(g.minus(g.mul(done, g.add(1, speed)), phase), speed))
    sign = channels.pick(g, way, (1, -1, g.choose(g.op("GREATER_THAN", w, 0.5), 1, -1)))
    theta = g.mul(math.pi, t)
    moving = g.maximum(0, g.sine(theta))
    theta = g.add(theta, g.mul(g.mul(rot, g.minus(v, 0.5)), moving))
    cos = g.op("COSINE", theta)
    turn = g.mul(g.sine(theta), sign)
    side = g.op("LESS_THAN", cos, 0)
    around_x = channels.pick(g, flip, (1, 0, g.op("LESS_THAN", v, 0.5)))
    stretch = g.maximum(0.0001, g.abs(cos))
    sx = g.mul(size, g.choose(around_x, stretch, 1))
    sy = g.mul(size, g.choose(around_x, 1, stretch))
    dx, dy, _ = g.parts(g.vec("MULTIPLY", g.vec("SUBTRACT", g.uv, center), grid))
    jitter = g.mul(moving, pos)
    dx = g.minus(dx, g.mul(g.mul(g.minus(u, 0.5), jitter), g.mul(cols, g.texel[0])))
    dy = g.minus(dy, g.mul(g.mul(g.minus(w, 0.5), jitter), g.mul(rows, g.texel[1])))
    bias = g.mul(0.21, g.mul(turn, g.choose(around_x, dy, dx)))
    dx = g.add(dx, g.mul(g.mul(swing, moving), g.mul(0.44, dy)))
    dx = g.div(dx, g.mul(sx, g.add(1, bias)))
    dy = g.div(dy, g.mul(sy, g.add(1, bias)))
    uv = g.vec("ADD", center, g.vec("DIVIDE", g.combine(dx, dy), grid))
    c, a = shifted(g, uv)
    b, ab = reference(g, "背面图层", uv, optional=True)
    color = dissolve(g, c, a, b, ab, side)
    cover = g.op("LESS_THAN", g.maximum(g.abs(dx), g.abs(dy)), 0.500001)
    g.opacity = g.mul(g.opacity, cover)
    lambert = g.add(g.mul(0.87, g.inv(stretch)), g.mul(0.13, turn))
    return g.scale(color, g.inv(g.mul(shadow, lambert)))


def build(g):
    return {
        "CARD_WIPE": cards,
        "RADIAL_SCALE": radial,
        "SCALE_WIPE": scale_wipe,
        "IMAGE_WIPE": image,
        "GLASS_WIPE": glass,
        "TWISTER": twist,
        "WARPOMATIC": warpo,
    }[g.kind](g)
