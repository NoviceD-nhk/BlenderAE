# SPDX-License-Identifier: GPL-3.0-or-later
"""Analytic layer projections, stereo views and relief lighting."""

import math

from . import channels, photofx, references
from .projector import (
    EYE,
    RAD,
    angles,
    centered,
    combine_over,
    cube_uv,
    describe,
    inside,
    lonlat,
    rectilinear,
    rotate,
    vector_mix,
)


def bevel(g):
    p = g.parameter
    width = p("边缘厚度", min(4, min(g.size) / 16), 0, 600)
    angle = g.mul(p("灯光角度", -45, -36000, 36000), RAD)
    light = p("灯光颜色", (1, 1, 1))
    power = g.mul(p("灯光强度", 60, 0, 400), 0.01)
    describe(g, "边缘厚度", "px")
    describe(g, "灯光角度", "°")
    describe(g, "灯光强度", "%")
    dx, dy = g.sine(angle), g.op("COSINE", angle)
    if g.kind == "BEVEL_ALPHA":
        # Estimate the gradient of the matte, treating the exterior of a
        # fully opaque source as transparent. Two rings avoid a flat rim.
        total = None
        for i in range(12):
            a = i * math.tau / 12
            c, s = math.cos(a), math.sin(a)
            r = g.mul(width, 0.56 if i % 2 else 1)
            uv = g.offset(g.mul(c, r), g.mul(s, r))
            opacity = g.mul(g.sample(uv)[1], inside(g, uv))
            proj = g.add(g.mul(dx, c), g.mul(dy, s))
            term = g.mul(g.inv(opacity), proj)
            total = term if total is None else g.add(total, term)
        weight = g.mul(total, 0.276)
    else:
        x, y, _ = g.parts(centered(g))
        l = g.minus(g.size[0] / 2, g.abs(x))
        h = g.minus(g.size[1] / 2, g.abs(y))
        direction = g.choose(
            g.op("LESS_THAN", l, h), g.mul(dy, g.op("SIGN", y)), g.mul(dx, g.op("SIGN", x))
        )
        edge = g.inv(g.feather(g.minimum(l, h), width, 1))
        weight = g.mul(edge, direction)
    weight = g.mul(power, g.mul(weight, g.op("GREATER_THAN", width, 0)))
    return g.mix(g.clip(g.abs(weight)), g.color, g.scale(light, g.op("GREATER_THAN", weight, 0)))


def shade(g, color, normal, surface=False):
    p = g.parameter
    # Half-vector lighting in the effect's own coordinate system. These
    # sliders deliberately leave the layer's global light switch untouched.
    intensity = g.mul(p("灯光强度", 100, 0, 1000), 0.01)
    tint = p("灯光颜色", (1, 1, 1))
    azimuth = g.mul(p("灯光方向", -45, -36000, 36000), RAD)
    h = g.mul(p("灯光高度", 70, -1000, 1000), 0.01)
    light = g.combine(g.sine(azimuth), g.op("COSINE", azimuth), h)
    if surface:
        source = g.option("灯光类型", 1, ("平行光", "点光源"))
        pos = photofx.point(g, "灯光位置", -g.extent[0] * 0.25, g.extent[1] * 0.25)
        loc = g.vec(
            "MULTIPLY", g.vec("SUBTRACT", photofx.to_uv(g, pos), g.uv), (2 * g.size[0] / g.size[1], 2, 0)
        )
        other = g.vec("ADD", loc, g.combine(0, 0, h))
        light = vector_mix(g, g.test(source, 2), light, other)
    light = g.vec("NORMALIZE", light)
    ambient = g.mul(p("环境光", 42 if surface else 23, 0, 400), 0.01)
    diffuse = g.mul(p("漫反射", 86, 0, 400), 0.01)
    gloss = g.mul(p("镜面反射", 72 if surface else 28, 0, 400), 0.01)
    rough = g.mul(p("粗糙度", 16, 0, 100), 0.01)
    metal = g.mul(p("金属度", 0, 0, 100), 0.01)
    describe(g, ("灯光强度", "灯光高度"), "%", "灯光")
    describe(g, "灯光方向", "°", "灯光")
    describe(g, ("灯光类型", "灯光颜色", "灯光位置"), section="灯光")
    describe(g, ("环境光", "漫反射", "镜面反射", "粗糙度", "金属度"), "%", "着色")
    ndl = g.clip(g.vec("DOT_PRODUCT", normal, light))
    half = g.vec("NORMALIZE", g.vec("ADD", light, EYE))
    spec = g.pow(g.clip(g.vec("DOT_PRODUCT", normal, half)), g.div(2, g.add(0.005, g.mul(rough, rough))))
    base = g.scale(color, ambient)
    specular = g.scale(g.mix(metal, (1, 1, 1), color), g.mul(gloss, spec))
    lit = g.vec("ADD", specular, g.scale(color, g.mul(ndl, diffuse)))
    return g.vec("ADD", base, g.scale(g.vec("MULTIPLY", lit, tint), intensity))


def surface(g):
    glass = g.kind == "CC_GLASS"
    options = ("红色", "绿色", "蓝色", "Alpha", "亮度", "明度")
    if glass:
        options += ("色相", "饱和度")
    prop = g.option("属性", 5, options)
    softness = g.parameter("柔和度", 4, 0, 200)
    height = g.parameter("高度", 25, -500, 500)
    if glass:
        warp = g.parameter("置换", 50, -1000, 1000)
    else:
        low = channels.opacity(g, "剪切最小值")
        high = channels.opacity(g, "剪切最大值", 100)
        describe(g, ("剪切最小值", "剪切最大值"), "%", "表面")
    describe(g, ("属性", "柔和度", "高度", "置换"), section="表面")

    def sample(x, y):
        radius = g.add(1, g.mul(softness, 0.5))
        uv = g.offset(g.mul(x, radius), g.mul(y, radius))
        c, a = references.reference(g, "凹凸图层", uv)
        h, s, l = g.split_color(c, "HSL")
        values = (*g.parts(c), a, channels.gray(g, c), l, h, s)
        v = channels.pick(g, prop, values[: len(options)])
        if not glass:
            v = g.clip(g.div(g.minus(v, low), g.minus(high, low)))
        return v

    # Sobel derivatives at the selected scale.
    ring = [sample(x, y) for x, y in ((-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0))]

    def edge(i):
        return g.add(ring[(i - 1) % 8], g.add(g.mul(2, ring[i]), ring[(i + 1) % 8]))

    strength = g.div(height, g.add(6, g.mul(softness, 1.5)))
    dx = g.mul(strength, g.minus(edge(7), edge(3)))
    dy = g.mul(strength, g.minus(edge(5), edge(1)))
    normal = g.vec("NORMALIZE", g.combine(dx, dy, 1))
    color = g.color
    if glass:
        dist = g.vec("MULTIPLY", g.scale(normal, g.mul(-0.28, warp)), g.texel)
        color, g.opacity = g.sample(g.vec("ADD", g.uv, dist), 1)
    return shade(g, color, normal, True)


def sphere(g):
    rotation = angles(g)
    radius = g.parameter("半径", min(g.size) * 0.42, 0.01, 100000)
    center = g.scale(centered(g, "偏移"), g.div(1, radius))
    d2 = g.vec("DOT_PRODUCT", center, center)
    depth = g.op("SQRT", g.maximum(g.inv(d2), 0))
    cover = g.clip(g.add(0.5, g.mul(g.mul(0.5, radius), g.inv(d2))))
    mode = g.option("渲染", 1, ("完整", "外侧", "内侧"))

    def hit(sign):
        n = g.vec("ADD", center, g.combine(0, 0, g.mul(depth, sign)))
        uv = lonlat(g, rotate(g, n, rotation, True))
        c, a = g.sample(uv, 1)
        return c, a, g.scale(n, sign)

    return render_surface(g, mode, hit, cover)


def cylinder(g):
    w, h = g.size
    radius = g.mul(g.parameter("半径", 100, 0.01, 3000), w / (math.tau * 100))
    center = centered(g, "位置")
    distance = g.parameter("位置 Z", 0, -99, 1000)
    origin = g.scale(center, g.add(1, g.mul(distance, 0.01)))
    rotation = angles(g)
    mode = g.option("渲染", 1, ("完整", "外侧", "内侧"))
    describe(g, ("半径", "位置 Z"), "%")
    # Intersection of the camera ray with x²+z²=r² in cylinder space.
    base = rotate(g, origin, rotation, True)
    view = rotate(g, EYE, rotation, True)
    p = g.vec("MULTIPLY", base, (1, 0, 1))
    q = g.vec("MULTIPLY", view, (1, 0, 1))
    aa = g.vec("DOT_PRODUCT", q, q)
    b = g.vec("DOT_PRODUCT", p, q)
    c = g.minus(g.vec("DOT_PRODUCT", p, p), g.mul(radius, radius))
    disc = g.minus(g.mul(b, b), g.mul(aa, c))
    root = g.op("SQRT", g.maximum(disc, 0))
    cover = g.mul(g.op("GREATER_THAN", aa, 1e-6), g.op("GREATER_THAN", disc, 0))

    def hit(sign):
        t = g.div(g.minus(g.mul(sign, root), b), aa)
        pos = g.vec("ADD", base, g.scale(view, t))
        x, y, z = g.parts(pos)
        u = g.frac(g.add(0.5, g.mul(g.angle(z, x), 1 / math.tau)))
        v = g.add(0.5, g.mul(y, 1 / h))
        uv = g.combine(u, v)
        c, a = g.sample(uv, 1)
        n = g.scale(g.combine(x, 0, z), g.div(sign, radius))
        return c, g.mul(a, inside(g, uv)), rotate(g, n, rotation)

    return render_surface(g, mode, hit, cover)


def render_surface(g, mode, hit, cover):
    front, af, nf = hit(1)
    back, ab, nb = hit(-1)
    af = g.mul(af, g.inv(g.test(mode, 3)))
    ab = g.mul(ab, g.inv(g.test(mode, 2)))
    a = shade(g, front, nf)
    b = shade(g, back, nb)
    result, alpha = combine_over(g, a, af, b, ab)
    g.opacity = g.mul(alpha, cover)
    return result


def basic(g):
    swivel = g.parameter("旋转", 0, -36000, 36000)
    tilt = g.parameter("倾斜", 0, -36000, 36000)
    rotation = g.scale(g.combine(tilt, swivel, 0), RAD)
    distance = g.parameter("与图像的距离", 0, -99, 1000)
    shine = g.checkbox("镜面高光")
    preview = g.checkbox("绘制预览线框")
    describe(g, "与图像的距离", "%")
    describe(g, "倾斜", "°")
    center = centered(g)
    f = 1.3 * max(g.size)
    # Project through the tilted plane. At zero angles and distance the
    # original layer's UV and coverage are unchanged.
    normal = rotate(g, EYE, rotation)
    ray = g.vec("ADD", center, (0, 0, -f))
    origin = g.combine(0, 0, g.mul(f, g.add(1, g.mul(0.01, distance))))
    t = g.div(g.mul(-1, g.vec("DOT_PRODUCT", normal, origin)), g.vec("DOT_PRODUCT", normal, ray))
    local = rotate(g, g.vec("ADD", origin, g.scale(ray, t)), rotation, True)
    uv = g.vec("MULTIPLY_ADD", local, g.texel, (0.5, 0.5, 0))
    color, a = g.sample(uv, 1)
    coverage = g.mul(inside(g, uv), g.op("GREATER_THAN", t, 0))
    x, y, _ = g.parts(local)
    d = g.minimum(g.minus(g.size[0] / 2, g.abs(x)), g.minus(g.size[1] / 2, g.abs(y)))
    wire = g.inv(g.feather(d, 1, 0.75))
    reflect = g.vec("REFLECT", g.vec("NORMALIZE", ray), normal)
    high = g.pow(g.clip(g.vec("DOT_PRODUCT", reflect, (-0.438, 0.499, 0.747))), 72)
    color = g.mix(g.mul(shine, high), color, (1, 1, 1))
    g.opacity = g.mul(coverage, g.choose(preview, a, wire))
    return g.mix(preview, color, (1, 1, 1))


def environment(g):
    mode = g.option("映射", 1, ("球面", "光照探针", "垂直十字"))
    pan = g.parameter("水平平移", 0, -36000, 36000)
    fov = g.parameter("水平视角", 90, 1, 179)
    describe(g, ("水平平移", "水平视角"), "°")
    local = rectilinear(g, fov)
    transform = g.make("VectorTransform")
    transform.vector_type = "VECTOR"
    transform.convert_from = "CAMERA"
    transform.convert_to = "WORLD"
    g.wire(local, transform.inputs[0])
    world = g.vec("NORMALIZE", transform.outputs[0])
    direction = rotate(g, world, g.combine(0, g.mul(pan, RAD), 0))
    x, y, z = g.parts(direction)
    r = g.mul(g.op("ARCCOSINE", g.minimum(1, g.maximum(-1, z))), 1 / math.tau)
    probe = g.vec("ADD", (0.5, 0.5, 0), g.scale(g.vec("NORMALIZE", g.combine(x, y)), r))
    uv = vector_mix(g, g.test(mode, 2), lonlat(g, direction), probe)
    uv = vector_mix(g, g.test(mode, 3), uv, cube_uv(g, direction))
    result, g.opacity = references.reference(g, "环境", uv)
    return result


def glasses(g):
    conv = g.parameter("场景融合", 0, -10000, 10000)
    vertical = g.parameter("垂直对齐", 0, -10000, 10000)
    unit = g.option("单位", 1, ("像素", "源的百分比"))
    swap = g.checkbox("左右互换")
    mode = g.option(
        "3D 视图",
        1,
        (
            "立体图像对（并排）",
            "上下",
            "隔行交错",
            "差值",
            "左红右绿",
            "左红右蓝",
            "平衡左红右绿",
            "平衡左红右蓝",
            "平衡红蓝染色",
        ),
    )
    balance = channels.opacity(g, "平衡", 30)
    x, y = g.xy
    pair = g.test(mode, 1)
    over = g.test(mode, 2)
    offset = g.vec(
        "MULTIPLY", g.combine(conv, vertical), vector_mix(g, g.test(unit, 2), g.texel, (0.01, 0.01, 0))
    )
    pos = g.combine(g.choose(pair, x, g.frac(g.mul(x, 2))), g.choose(over, y, g.frac(g.mul(y, 2))))
    delta = g.scale(offset, g.mul(g.inv(g.add(pair, over)), g.minus(0.5, swap)))
    l, la = references.reference(g, "左视图", g.vec("ADD", pos, delta))
    r, ra = references.reference(g, "右视图", g.vec("SUBTRACT", pos, delta))
    left, right = g.mix(swap, l, r), g.mix(swap, r, l)
    al, ar = g.choose(swap, la, ra), g.choose(swap, ra, la)
    lines = g.op("MODULO", g.op("FLOOR", g.mul(g.inv(y), g.size[1])), 2)
    eye = channels.pick(g, mode, (g.op("GREATER_THAN", x, 0.5), g.op("LESS_THAN", y, 0.5), lines))
    lc, rc = channels.gray(g, left), channels.gray(g, right)
    b0 = g.clip(g.minus(lc, g.mul(balance, rc)))
    b1 = g.clip(g.minus(rc, g.mul(balance, lc)))
    lr = g.parts(left)[0]
    _, rg, rb = g.parts(right)
    colored = g.combine(g.choose(balance, lr, lc), g.choose(balance, rg, rc), g.choose(balance, rb, rc))
    pair_out = g.mix(eye, left, right)
    difference = g.vec("ABSOLUTE", g.vec("SUBTRACT", left, right))
    outputs = (
        pair_out,
        pair_out,
        pair_out,
        difference,
        g.combine(lc, rc, 0),
        g.combine(lc, rc, rc),
        g.combine(b0, b1, 0),
        g.combine(b0, b1, b1),
        colored,
    )
    g.opacity = g.choose(g.op("GREATER_THAN", mode, 3), g.choose(eye, al, ar), g.maximum(al, ar))
    return channels.pick(g, mode, outputs, True)


def build(g):
    return {
        "BEVEL_ALPHA": bevel,
        "BEVEL_EDGES": bevel,
        "CC_PLASTIC": surface,
        "CC_GLASS": surface,
        "CC_SPHERE": sphere,
        "CC_CYLINDER": cylinder,
        "BASIC_3D": basic,
        "ENVIRONMENT": environment,
        "GLASSES": glasses,
    }[g.kind](g)
