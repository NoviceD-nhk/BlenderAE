# SPDX-License-Identifier: GPL-3.0-or-later
"""Local distortions and map-driven filters. All distances below are in source pixels."""

import math

from . import channels, perspective, timefx
from .photofx import point, to_uv
from .projector import RAD, combine_over, describe, inside, vector_mix
from .references import reference

PROPERTIES = ("红色", "绿色", "蓝色", "Alpha", "亮度", "明度", "色相", "饱和度")


def mapped(g, label, default=5):
    prop = g.option("属性", default, PROPERTIES[:6] if g.kind == "BLOBS" else PROPERTIES)

    def read(uv):
        u, v, _ = g.texel
        uv = g.vec("MINIMUM", g.vec("MAXIMUM", uv, (u * 0.5, v * 0.5, 0)), (1 - u * 0.5, 1 - v * 0.5, 0))
        c, a = reference(g, label, uv)
        r, g0, b = g.parts(c)
        if g.kind == "BLOBS":
            values = (r, g0, b, a, channels.gray(g, c), g.split_color(c, "HSL")[2])
        else:
            h, s, l = g.split_color(c, "HSL")
            values = (r, g0, b, a, channels.gray(g, c), l, h, s)
        return channels.pick(g, prop, values)

    return read


def field(g, label, soft, default=5):
    read = mapped(g, label, default)
    # Separable 1-2-1 weights and Sobel derivatives on the same stencil.
    d = {}
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            d[i, j] = read(g.offset(g.mul(i, soft), g.mul(j, soft)))

    def mean(a, b, c):
        return g.mul(0.25, g.add(g.add(a, c), g.mul(2, b)))

    xs = [mean(d[i, -1], d[i, 0], d[i, 1]) for i in (-1, 0, 1)]
    ys = [mean(d[-1, i], d[0, i], d[1, i]) for i in (-1, 1)]
    return mean(*xs), g.minus(xs[2], xs[0]), g.minus(ys[1], ys[0])


def map_blur(g):
    mode = g.option("类型", 1, ("自然", "恒定长度", "垂直", "方向居中", "方向渐隐"))
    amount = g.parameter("数量", 10, -5000, 5000)
    angle = g.mul(RAD, g.parameter("角度偏移", 0, -36000, 36000))
    smooth = g.parameter("脊平滑度", 1, 0.01, 100)
    turns = g.parameter("旋转圈数", 1, -200, 200)
    soft = g.parameter("贴图柔和度", 1, 0, 1000)
    describe(g, "角度偏移", "°")
    describe(g, "贴图柔和度", "px")
    v, dx, dy = field(g, "矢量贴图", g.add(soft, 1))
    slope = g.radius(dx, dy)
    length = g.mul(amount, g.clip(g.mul(5, g.div(slope, smooth))))
    uniform = g.add(g.test(mode, 2), g.op("GREATER_THAN", mode, 3.5))
    length = g.choose(uniform, length, amount)
    az = g.add(g.angle(dx, dy), g.mul(math.pi / 2, g.test(mode, 3)))
    az = g.choose(g.op("GREATER_THAN", mode, 3.5), az, g.mul(math.tau, g.mul(turns, v)))
    az = g.add(az, angle)
    u = g.combine(g.op("COSINE", az), g.sine(az))
    direction = g.vec("MULTIPLY", g.scale(u, length), g.texel)
    end = g.test(mode, 5)
    taps = []
    for i in range(19):
        f = i / 18
        uv = g.vec("ADD", g.uv, g.scale(direction, g.add(f - 0.5, g.mul(0.5, end))))
        c, a = g.sample(uv, repeat=1)
        taps.append((c, a, g.inv(g.mul(f, end))))
    color, g.opacity = g.average(taps)
    return color


def blobs(g):
    soft = g.parameter("柔和度", 10, 0, 2000)
    cut = channels.opacity(g, "切除", 35)
    depth = g.parameter("深度", 30, -1000, 1000)
    describe(g, "柔和度", "px")
    describe(g, "切除", "%")
    describe(g, ("柔和度", "切除", "属性", "深度"), section="融化")
    v, x, y = field(g, "融化图层", g.maximum(0.5, g.mul(0.56, soft)), 4)
    n = g.vec("NORMALIZE", g.combine(g.mul(-0.22, g.mul(x, depth)), g.mul(-0.22, g.mul(y, depth)), 1))
    uv = g.offset(g.mul(depth, x), g.mul(depth, y))
    c, a = g.sample(uv, repeat=1)
    alpha = g.feather(v, cut, g.maximum(0.015, g.mul(0.33, g.radius(x, y))))
    alpha = g.choose(g.test(g.mul(100, cut), 0), alpha, v)
    g.opacity = g.mul(g.mul(a, alpha), g.op("LESS_THAN", cut, 1))
    return perspective.shade(g, c, n, True)


def smoothie(g):
    soft = g.parameter("平滑度", 5, 0, 2000)
    flow, *_ = field(g, "流动图层", g.mul(0.46, soft))
    a = to_uv(g, point(g, "样本 A", -g.extent[0] * 0.42, 0))
    b = to_uv(g, point(g, "样本 B", g.extent[0] * 0.42, 0))
    phase = g.mul(1 / 360, g.parameter("相位", 0, -36000, 36000))
    order = g.option("颜色循环", 1, ("AB", "BA", "ABA", "BAB"))
    describe(g, "平滑度", "px")
    describe(g, "相位", "°")
    x = g.frac(g.add(phase, flow))
    f = channels.pick(g, order, (x, g.inv(x), g.inv(g.fract_abs(x)), g.fract_abs(x)))
    return g.sample(vector_mix(g, f, a, b), repeat=1)[0]


def smear(g):
    w, h = g.extent
    a = to_uv(g, point(g, "从", -w * 0.18, 0))
    b = to_uv(g, point(g, "到", w * 0.18, 0))
    reach = g.mul(0.01, g.parameter("范围", 100, -500, 500))
    radius = g.parameter("半径", min(g.size) * 0.38, 0.01, 20000)
    describe(g, "范围", "%")
    describe(g, "半径", "px")
    delta = g.scale(g.vec("SUBTRACT", b, a), reach)
    axis = g.vec("MULTIPLY", delta, (*g.size, 0))
    local = g.vec("MULTIPLY", g.vec("SUBTRACT", g.uv, a), (*g.size, 0))
    u = g.clip(
        g.div(g.vec("DOT_PRODUCT", local, axis), g.maximum(0.00001, g.vec("DOT_PRODUCT", axis, axis)))
    )
    d = g.vec("LENGTH", g.vec("SUBTRACT", local, g.scale(axis, u)))
    f = g.clip(g.div(d, radius))
    fall = g.inv(g.mul(g.mul(f, f), g.minus(3, g.mul(2, f))))
    uv = g.vec("SUBTRACT", g.uv, g.scale(delta, g.mul(fall, u)))
    color, g.opacity = g.sample(uv)
    return color


def flo(g):
    fine = g.checkbox("精细控制")
    span = min(g.size)
    fall = g.parameter("衰减", 3, 0, 10)
    tile = g.checkbox("平铺边缘", True)
    aa = g.option("抗锯齿", 1, ("低", "中", "高"))
    uv = g.uv
    stretch = 0
    for sign, i in ((-1, 1), (1, 2)):
        origin = to_uv(g, point(g, "结点 " + str(i), sign * g.extent[0] * 0.25, 0))
        amount = g.parameter("数量 " + str(i), 0, -10000, 10000)
        local = g.vec("SUBTRACT", uv, origin)
        radius = g.vec("LENGTH", g.vec("MULTIPLY", local, (*g.size, 0)))
        d = g.add(0.008, g.add(g.mul(0.006, g.mul(fall, fall)), g.mul(2 / span, radius)))
        k = g.div(g.mul(amount, g.choose(fine, 0.085, 0.00425)), g.pow(d, 1.8))
        stretch = g.add(stretch, g.abs(k))
        uv = g.vec("ADD", origin, g.scale(local, g.add(1, k)))

    def fetch(uv):
        x, y, _ = g.parts(uv)
        mirror = g.combine(g.inv(g.fract_abs(g.mul(0.5, x))), g.inv(g.fract_abs(g.mul(0.5, y))))
        p = vector_mix(g, tile, uv, mirror)
        c, a = g.sample(p, repeat=1)
        return c, g.mul(a, inside(g, p)), 1

    taps = [fetch(uv)]
    width = g.mul(g.minimum(stretch, 4), g.mul(0.15, g.minus(aa, 1)))
    for x, y in ((0.8, 0.3), (-0.3, 0.8), (-0.8, -0.3), (0.3, -0.8)):
        taps.append(fetch(g.vec("ADD", uv, g.scale((x / g.size[0], y / g.size[1], 0), width))))
    c, g.opacity = g.average(taps)
    return c


def page(g):
    controls = g.option("控制", 1, ("经典", "左上角", "右上角", "左下角", "右下角"))
    fold = to_uv(g, point(g, "折叠位置", g.extent[0] * 0.25, -g.extent[1] * 0.25))
    angle = g.mul(RAD, g.parameter("折叠方向", -60, -36000, 36000))
    radius = g.parameter("折叠半径", min(g.size) * 0.12, 0, 10000)
    light = g.mul(RAD, g.parameter("光照方向", -45, -36000, 36000))
    render = g.option("渲染", 1, ("完整", "正面", "背面"))
    paper = g.checkbox("使用纸张颜色", True)
    opacity = channels.opacity(g, "背面不透明度", 100)
    tint = g.parameter("纸张颜色", (0.78, 0.78, 0.78))
    describe(g, "折叠半径", "px")
    describe(g, ("折叠方向", "光照方向"), "°")
    describe(g, "背面不透明度", "%")
    corner = g.combine(
        g.add(g.test(controls, 3), g.test(controls, 5)), g.add(g.test(controls, 2), g.test(controls, 3))
    )
    size = (*g.size, 0)
    delta = g.vec("MULTIPLY", g.vec("SUBTRACT", corner, fold), size)
    travel = g.vec("LENGTH", delta)
    classic = g.test(controls, 1)
    f = g.combine(g.op("COSINE", angle), g.sine(angle))
    normal = vector_mix(g, classic, g.vec("NORMALIZE", delta), f)
    # Map both visible branches of the curled sheet back onto a straight page.
    reach = g.choose(classic, g.mul(0.5, travel), 0)
    r = g.maximum(0.0001, g.choose(classic, g.minimum(radius, g.mul(0.25, travel)), radius))
    center = g.choose(classic, g.mul(math.pi * 0.5, r), r)
    local = g.vec("MULTIPLY", g.vec("SUBTRACT", g.uv, fold), size)
    d = g.add(g.minus(g.vec("DOT_PRODUCT", local, normal), reach), center)
    bend = g.clip(g.div(d, r))
    arc = g.mul(r, g.op("ARCSINE", bend))
    offset = g.minus(arc, g.maximum(0, d))
    back_offset = g.minus(g.mul(math.pi, r), g.add(g.mul(2, d), offset))
    cover = g.inv(g.feather(d, r, 1))

    def position(shift):
        return g.vec("MULTIPLY_ADD", g.scale(normal, shift), g.texel, g.uv)

    src = position(offset)
    next_uv = position(back_offset)
    c, a = g.sample(src, repeat=1)
    page, alpha = reference(g, "背面图层", next_uv)
    ink = g.mix(paper, page, tint)
    front = g.mul(g.mul(a, g.inv(g.test(render, 3))), inside(g, src))
    back = g.mul(opacity, g.mul(inside(g, next_uv), g.choose(paper, alpha, 1)))
    back = g.mul(back, g.inv(g.test(render, 2)))
    incidence = g.vec("DOT_PRODUCT", normal, g.combine(g.op("COSINE", light), g.sine(light)))
    shading = g.add(0.2, g.mul(0.65, incidence))
    face = g.scale(c, g.inv(g.mul(0.45, bend)))
    ink = g.scale(ink, g.add(1, g.mul(bend, shading)))
    out, ab = combine_over(g, ink, back, face, front)
    fixed = g.mul(g.inv(classic), g.op("LESS_THAN", travel, 0.0001))
    g.opacity = g.choose(fixed, g.mul(ab, cover), g.mul(g.opacity, g.inv(g.test(render, 3))))
    return g.mix(fixed, out, g.color)


def wire(g):
    a = to_uv(g, point(g, "点 A", 0, g.extent[1] * 0.5))
    b = to_uv(g, point(g, "点 B", 0, -g.extent[1] * 0.5))
    mode = g.option("移除样式", 3, ("淡化", "帧偏移", "置换", "水平置换"))
    half = g.mul(0.5, g.parameter("厚度", 5, 0, 500))
    slope = channels.opacity(g, "斜度", 75)
    mirror = channels.opacity(g, "镜像混合", 25)
    timefx.parameter(g, "帧偏移", "distance", -1, -1000, 1000, "帧")
    describe(g, "厚度", "px")
    describe(g, ("斜度", "镜像混合"), "%")
    axis = g.vec("MULTIPLY", g.vec("SUBTRACT", b, a), (*g.size, 0))
    local = g.vec("MULTIPLY", g.vec("SUBTRACT", g.uv, a), (*g.size, 0))
    u = g.clip(
        g.div(g.vec("DOT_PRODUCT", local, axis), g.maximum(0.0001, g.vec("DOT_PRODUCT", axis, axis)))
    )
    v = g.vec("SUBTRACT", local, g.scale(axis, u))
    distance = g.vec("LENGTH", v)
    edge = g.maximum(1, g.mul(half, g.inv(slope)))
    alpha = g.inv(g.feather(distance, half, edge))
    n = g.vec("NORMALIZE", g.vec("CROSS_PRODUCT", (0, 0, 1), axis))
    x, _, _ = g.parts(n)
    horizontal = g.mul(g.test(mode, 4), g.op("GREATER_THAN", g.abs(x), 0.1))
    n = vector_mix(g, horizontal, n, g.combine(g.div(1, x), 0))
    side = g.div(g.vec("DOT_PRODUCT", v, n), g.maximum(0.0001, g.vec("DOT_PRODUCT", n, n)))
    outer = g.add(g.add(half, edge), 0.6)

    def neighbor(sign):
        shift = g.minus(g.mul(sign, outer), side)
        shift = g.add(shift, g.mul(mirror, g.mul(sign, g.maximum(0, g.minus(half, g.mul(sign, side))))))
        uv = g.vec("MULTIPLY_ADD", g.scale(n, shift), g.texel, g.uv)
        return g.sample(uv, repeat=1)

    c0, a0 = neighbor(-1)
    c1, a1 = neighbor(1)
    f = g.feather(side, 0, g.mul(2, outer))
    color, mask = g.average([(c0, a0, g.inv(f)), (c1, a1, f)])
    prev, pa = timefx.tap(g, 1)
    color = g.mix(g.test(mode, 2), color, prev)
    mask = g.choose(g.test(mode, 2), mask, pa)
    mask = g.mul(mask, g.inv(g.test(mode, 1)))
    final, g.opacity = g.average([(g.color, g.opacity, g.inv(alpha)), (color, mask, alpha)])
    return final


def block(g):
    done = channels.opacity(g, "完成度", 0)
    scans = timefx.integer(g, "扫描次数", 5, 1, 16)
    blank = g.checkbox("开始时清除", True)
    linear = g.checkbox("双线性", False)
    describe(g, "完成度", "%")
    count = g.minus(scans, g.inv(blank))
    stage = g.add(g.inv(blank), g.mul(count, done))
    whole = g.op("FLOOR", stage)
    _, v, _ = g.parts(g.uv)
    sweep = g.op("LESS_THAN", g.inv(v), g.frac(stage))
    level = g.add(whole, sweep)
    step = g.pow(2, g.minimum(14, g.maximum(0, g.minus(scans, level))))
    grid = g.vec("DIVIDE", g.vec("MULTIPLY", g.uv, (*g.size, 0)), g.combine(step, step, 1))
    delta = g.vec("MULTIPLY", g.combine(step, step, 1), g.texel)
    center = g.vec("SUBTRACT", grid, (0.5, 0.5, 0))
    fx, fy, _ = g.parts(g.vec("FRACTION", center))
    origin = g.vec("FLOOR", center)

    def sample(x, y):
        uv = g.vec("MULTIPLY", g.vec("ADD", origin, (x + 0.5, y + 0.5, 0)), delta)
        return g.sample(uv, repeat=1)

    fx = g.choose(linear, g.op("GREATER_THAN", fx, 0.5), fx)
    fy = g.choose(linear, g.op("GREATER_THAN", fy, 0.5), fy)
    c, a = g.average(
        [
            (*sample(x, y), g.mul(fx if x else g.inv(fx), fy if y else g.inv(fy)))
            for x in (0, 1)
            for y in (0, 1)
        ]
    )
    complete = g.op("GREATER_THAN", level, g.minus(scans, 0.5))
    g.opacity = g.mul(g.op("GREATER_THAN", level, 0), g.choose(complete, a, g.opacity))
    return g.mix(complete, c, g.color)


def burn(g):
    burn = channels.opacity(g, "灼烧", 0)
    center = to_uv(g, point(g, "中心"))
    seed = timefx.integer(g, "随机植入", 0, 0, 65535)
    describe(g, "灼烧", "%")
    delta = g.vec("SUBTRACT", g.uv, center)
    v = g.vec("MULTIPLY", delta, (g.size[0] / g.size[1], 1, 0))
    radius = g.vec("LENGTH", delta)
    patch = g.noise(v, 3.8, 4, 0.69, seed, 0.42)
    grains = g.noise(v, 14, 2, 0.5, seed)
    f = g.mul(g.add(0.19, g.add(g.mul(0.86, patch), g.mul(0.23, grains))), g.op("SQRT", radius))
    d = g.minus(g.minimum(0.99, f), g.mul(1.04, burn))
    rim = g.feather(d, 0.09, 0.15)
    hot = g.mix(g.feather(d, 0.033, 0.065), (0.02, 0.004, 0.002), (1, 0.36, 0.021))
    hot = g.mix(g.feather(d, 0.071, 0.02), hot, (1, 0.86, 0.42))
    mix = g.feather(burn, 0.025, 0.05)
    g.opacity = g.mul(g.opacity, g.choose(mix, 1, g.feather(d, 0, 0.015)))
    return g.mix(g.mul(mix, g.inv(rim)), g.color, hot)


def build(g):
    return {
        "VECTOR_BLUR": map_blur,
        "BLOBS": blobs,
        "SMOOTHIE": smoothie,
        "SMEAR_CC": smear,
        "FLO": flo,
        "PAGE_TURN": page,
        "REMOVE_WIRE": wire,
        "BLOCK_LOAD": block,
        "BURN_FILM": burn,
    }[g.kind](g)
