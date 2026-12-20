# SPDX-License-Identifier: GPL-3.0-or-later
"""Paint, key and remap layers using their editable Bézier paths."""

import math

from . import channels, deform, flowfx, paths
from .effect_time import seconds
from .photofx import point, to_uv
from .projector import RAD, centered, combine_over, describe, vector_mix
from .timefx import integer


def path_data(g):
    field = paths.measure_socket(g)
    return tuple(g.mul(f, g.size[0] / g.extent[0]) for f in field)


def composite(g, color, coverage, default=1):
    style = g.option("绘画样式", default, ("在原始图像上", "在透明背景上", "显示原始图像"))
    reveal = g.test(style, 3)
    color = g.mix(reveal, color, g.color)
    mask = g.choose(reveal, coverage, g.mul(coverage, g.opacity))
    color, g.opacity = combine_over(g, color, mask, g.color, g.mul(g.test(style, 1), g.opacity))
    return color


def limits(g):
    start = channels.opacity(g, "开始", 0)
    end = channels.opacity(g, "结束", 100)
    describe(g, ("开始", "结束"), "%")
    return start, end


def brush(g):
    dist, arc, length = path_data(g)
    color = g.parameter("描边颜色", (1, 1, 1))
    radius = g.parameter("画笔大小", 4, 0.01, 2000)
    hard = channels.opacity(g, "画笔硬度", 79)
    opacity = channels.opacity(g, "不透明度", 100)
    start, end = limits(g)
    spacing = g.mul(0.01, g.parameter("间距", 15, 0.01, 4000))
    describe(g, "画笔大小", "px")
    describe(g, ("画笔硬度", "不透明度", "间距"), "%")
    # Quantise the foot of the perpendicular along the path. Each stroke
    # begins and ends on round brush marks, even at fractional trim values.
    pitch = g.mul(g.mul(2, radius), spacing)
    span = g.mul(length, g.minus(end, start))
    rel = g.minus(arc, g.mul(length, start))
    position = g.mul(pitch, g.op("ROUND", g.div(rel, pitch)))
    near = g.minimum(span, g.maximum(0, position))
    d = g.radius(dist, g.minus(rel, near))
    size = g.maximum(1, g.mul(radius, g.inv(hard)))
    alpha = g.inv(g.feather(d, g.minus(radius, g.mul(0.48, size)), size))
    coverage = g.mul(alpha, g.mul(opacity, g.op("GREATER_THAN", span, 0)))
    return composite(g, color, coverage)


def scribble(g):
    signed, arc, length = path_data(g)
    fill = g.option("填充类型", 1, ("内部", "居中边缘", "内侧边缘", "外侧边缘"))
    edge = g.parameter("边缘宽度", 12, 0, 4096)
    color = g.parameter("描边颜色", (1, 1, 1))
    opacity = channels.opacity(g, "不透明度", 100)
    angle = g.mul(RAD, g.parameter("角度", 60, -36000, 36000))
    width = g.parameter("描边宽度", 2, 0.1, 50)
    curve = g.mul(0.01, g.parameter("弯曲度", 35, 0, 100))
    gap = g.parameter("间距", 6, 0.1, 1000)
    variety = channels.opacity(g, "间距变化", 20)
    overlap = g.parameter("路径重叠", 0, -2000, 2000)
    start, end = limits(g)
    route = g.option("开始和结束应用于", 1, ("涂写结果", "蒙版路径"))
    mode = g.option("摆动类型", 2, ("静止", "跳跃", "平滑"))
    rate = g.parameter("摆动次数/秒", 6, 0, 1000)
    describe(g, "角度", "°")
    describe(g, ("边缘宽度", "描边宽度", "间距", "路径重叠"), "px")
    describe(g, ("不透明度", "间距变化"), "%")
    describe(g, ("弯曲度", "间距", "间距变化", "路径重叠"), section="描边选项")
    phase = g.mul(seconds(g), rate)
    phase = channels.pick(g, mode, (0, g.op("FLOOR", phase), phase))
    axis = g.combine(g.op("COSINE", angle), g.sine(angle))
    normal = g.vec("CROSS_PRODUCT", (0, 0, 1), axis)
    pos = centered(g)
    x = g.div(g.vec("DOT_PRODUCT", pos, axis), gap)
    y = g.div(g.vec("DOT_PRODUCT", pos, normal), gap)
    jitter = g.noise(g.combine(x, y), 0.46, 2, 0.62, phase)
    wave = g.mul(curve, g.mul(0.3, g.sine(g.add(x, phase))))
    y = g.add(y, g.add(wave, g.mul(g.mul(2, variety), g.minus(jitter, 0.5))))
    line = g.op("FLOOR", g.add(y, 0.5))
    side = g.minus(y, line)
    edge_dist = g.add(signed, overlap)
    w = channels.pick(
        g,
        fill,
        (
            edge_dist,
            g.minus(g.mul(0.5, edge), g.abs(edge_dist)),
            g.minimum(edge_dist, g.minus(edge, edge_dist)),
            g.minimum(g.mul(-1, edge_dist), g.add(edge, edge_dist)),
        ),
    )
    # Alternate the connections between successive sweeps at the contour.
    connect = g.op("MODULO", g.add(line, g.op("GREATER_THAN", x, 0)), 2)
    hook = g.mul(g.mul(0.5, gap), g.mul(curve, g.inv(g.clip(g.mul(2, g.abs(side))))))
    distance = g.mul(gap, g.abs(side))
    hook = g.add(g.abs(g.minus(w, hook)), g.mul(connect, gap))
    d = g.minimum(distance, hook)
    alpha = g.mul(g.inv(g.feather(d, g.mul(0.5, width), 1)), g.feather(w, 0, 1))
    span = g.vec("DOT_PRODUCT", g.vec("ABSOLUTE", normal), (*g.size, 0))
    running = g.add(0.5, g.div(g.mul(line, gap), g.maximum(0.01, span)))
    t = g.choose(g.test(route, 2), running, g.div(arc, g.maximum(0.01, length)))
    show = g.mul(
        g.op("GREATER_THAN", t, g.minus(start, 0.00001)), g.op("LESS_THAN", t, g.add(end, 0.00001))
    )
    visible = g.mul(g.mul(show, g.op("GREATER_THAN", end, start)), g.op("GREATER_THAN", length, 0))
    return composite(g, color, g.mul(visible, g.mul(alpha, opacity)), 2)


def vegas(g):
    default = 2 if deform.mask_node(g.obj) else 1
    source = g.option("描边依据", default, ("图像轮廓", "蒙版路径"))
    dist, arc, length = path_data(g)
    inv = g.checkbox("反转输入")
    threshold = channels.opacity(g, "阈值", 50)
    blur = g.parameter("预模糊", 1, 0, 256)
    color = g.parameter("描边颜色", (1, 0.68, 0.03))
    width = g.parameter("宽度", 4, 0.01, 1000)
    hardness = channels.opacity(g, "硬度", 90)
    segments = integer(g, "段数", 12, 1, 1000)
    size = channels.opacity(g, "长度", 65)
    rotation = g.mul(1 / 360, g.parameter("旋转", 0, -36000, 36000))
    first = channels.opacity(g, "开始不透明度", 100)
    mid = channels.opacity(g, "中点不透明度", 100)
    peak = channels.opacity(g, "中点位置", 50)
    end = channels.opacity(g, "结束不透明度", 0)
    blend = g.option("混合模式", 1, ("正常", "相加", "滤色", "透明"))
    describe(g, ("预模糊", "宽度"), "px")
    describe(g, ("硬度", "阈值", "长度", "开始不透明度", "结束不透明度", "中点不透明度", "中点位置"), "%")
    describe(g, "旋转", "°")
    read = flowfx.mapped(g, "输入图层", 4)
    describe(g, ("属性", "反转输入", "预模糊", "阈值"), section="图像轮廓")
    describe(g, ("段数", "长度", "旋转"), section="线段")

    def field(u, v):
        d = g.add(g.mul(0.5, width), blur)
        uv = g.offset(g.mul(u, d), g.mul(v, d))
        value = read(uv)
        flip = g.choose(inv, value, g.inv(value))
        return g.feather(flip, threshold, g.maximum(0.001, g.mul(0.035, blur)))

    sample = field(0, 0)
    edge = 0
    for i in range(8):
        a = i * math.tau / 8
        edge = g.maximum(edge, g.abs(g.minus(field(math.cos(a), math.sin(a)), sample)))
    radius = g.mul(0.5, width)
    path = g.inv(g.feather(g.abs(dist), radius, g.maximum(1, g.mul(width, g.inv(hardness)))))
    path = g.mul(path, g.op("GREATER_THAN", length, 0))
    use = g.test(source, 2)
    x, y, _ = g.parts(centered(g))
    coord = g.choose(use, g.mul(1 / math.tau, g.angle(x, y)), g.div(arc, g.maximum(0.0001, length)))
    t = g.frac(g.mul(segments, g.minus(coord, rotation)))
    u = g.div(t, g.maximum(0.00001, size))
    f = g.clip(g.div(u, g.maximum(0.001, peak)))
    b = g.clip(g.div(g.minus(u, peak), g.maximum(0.001, g.inv(peak))))
    opacity = g.choose(b, g.choose(f, first, mid), end)
    mask = g.mul(opacity, g.mul(g.op("LESS_THAN", t, size), g.choose(use, edge, path)))
    rgb = channels.pick(
        g, blend, (color, g.vec("ADD", g.color, color), g.mix(1, g.color, color, "SCREEN"), color), True
    )
    result, g.opacity = combine_over(g, rgb, mask, g.color, g.mul(g.opacity, g.inv(g.test(blend, 4))))
    return result


def actual(g):
    n = deform.mask_node(g.obj)
    return [
        paths.record(i)
        for i in paths.indices(n)
        if paths.is_closed(n, i) or (g.kind == "SMEAR" and paths.count(n, i) >= 3)
    ]


def mean(g, points):
    center = (0, 0, 0)
    for p in points:
        center = g.vec("ADD", center, p)
    return g.scale(center, 1 / len(points))


def distance_to(g, p, contour):
    # The projected polyline supplies the direction of the closest edge.
    # The separate high-resolution distance socket keeps actual curved edges.
    best, delta = None, None
    for a, b in zip(contour, contour[1:] + contour[:1]):
        u = g.vec("SUBTRACT", p, a)
        v = g.vec("SUBTRACT", b, a)
        s = g.clip(g.div(g.vec("DOT_PRODUCT", u, v), g.maximum(0.000000001, g.vec("DOT_PRODUCT", v, v))))
        d = g.vec("SUBTRACT", u, g.scale(v, s))
        length = g.vec("LENGTH", d)
        if best is None:
            best, delta = length, d
        else:
            delta = vector_mix(g, g.op("LESS_THAN", length, best), delta, d)
            best = g.minimum(best, length)
    return best, delta


def warp_projection(g, here, contour):
    """Use the moving destination to decide which pixels move in full."""
    crossing = 0
    best = nearest = None
    edge = deform.edge_group()
    for a, b in zip(contour, contour[1:] + contour[:1]):
        n = g.make("Group")
        n.node_tree = edge
        for value, inp in zip((here, a, b), n.inputs):
            g.wire(value, inp)
        hit, distance, arc, length = n.outputs[:4]
        crossing = g.add(crossing, hit)
        projected = vector_mix(g, g.div(arc, g.maximum(1e-7, length)), a, b)
        if best is None:
            best, nearest = distance, projected
        else:
            nearest = vector_mix(g, g.op("LESS_THAN", distance, best), nearest, projected)
            best = g.minimum(best, distance)
    inside = g.op("MODULO", crossing, 2)
    return vector_mix(g, inside, nearest, here), g.mul(best, g.inv(inside))


def affine_warp(g, here, contour, source, pixel):
    # Inverse moving least squares. Normalised inverse-distance weights fit a
    # local 2x2 affine map so translation, shear and scale are reproduced.
    targets = [g.vec("SUBTRACT", p, here) for p in contour]
    weights = [g.div(1, g.add(g.vec("DOT_PRODUCT", p, p), pixel * pixel * 0.025)) for p in targets]
    total = 0
    pbar = qbar = (0, 0, 0)
    for p, q, w in zip(targets, source, weights):
        pbar = g.vec("ADD", pbar, g.scale(p, w))
        qbar = g.vec("ADD", qbar, g.scale(q, w))
        total = g.add(total, w)
    pbar = g.scale(pbar, g.div(1, total))
    qbar = g.scale(qbar, g.div(1, total))
    xx = yy = xy = 0
    xq = yq = (0, 0, 0)
    for p, q, w in zip(targets, source, weights):
        x, y, _ = g.parts(g.vec("SUBTRACT", p, pbar))
        a, b = g.mul(w, x), g.mul(w, y)
        xx = g.add(xx, g.mul(a, x))
        yy = g.add(yy, g.mul(b, y))
        xy = g.add(xy, g.mul(a, y))
        v = g.vec("SUBTRACT", q, qbar)
        xq = g.vec("ADD", xq, g.scale(v, a))
        yq = g.vec("ADD", yq, g.scale(v, b))
    det = g.maximum(1e-7, g.minus(g.mul(xx, yy), g.mul(xy, xy)))
    x, y, _ = g.parts(pbar)
    a = g.div(g.minus(g.mul(yy, x), g.mul(xy, y)), det)
    b = g.div(g.minus(g.mul(xx, y), g.mul(xy, x)), det)
    return g.vec("SUBTRACT", qbar, g.vec("ADD", g.scale(xq, a), g.scale(yq, b)))


def envelope(g, here, target, boundary, has_bound, edge, dist, elasticity):
    """The outer cage is fixed. Each side has its own transition length."""

    def span(points):
        lo = hi = points[0]
        for pt in points[1:]:
            lo = g.vec("MINIMUM", lo, pt)
            hi = g.vec("MAXIMUM", hi, pt)
        return g.parts(lo), g.parts(hi)

    low, high = span(target)
    outer_low, outer_high = span(boundary)
    xy = g.parts(here)
    ratio = 1.0
    room = 1.0e6
    gaps = []
    for i in range(2):
        lo = g.choose(has_bound, -g.extent[i] * 0.5, outer_low[i])
        hi = g.choose(has_bound, g.extent[i] * 0.5, outer_high[i])
        a, b = g.minus(xy[i], lo), g.minus(hi, xy[i])
        room = g.minimum(room, g.minimum(a, b))
        # An isotropic falloff uses the bottom edge while moving across
        # the left edge. That can fold the image and show the source twice.
        for margin, width in ((a, g.minus(low[i], lo)), (b, g.minus(hi, high[i]))):
            ratio = g.minimum(ratio, g.div(margin, g.maximum(1.0e-6, width)))
        gaps.append(g.maximum(0, g.maximum(g.minus(low[i], xy[i]), g.minus(xy[i], high[i]))))

    # Account for the real, possibly nonrectangular masks. At a point in the
    # destination use the exact inverse. On the outer contour use the identity.
    box_dist = g.vec("LENGTH", g.combine(*gaps, 0.0))
    inner_gap = g.maximum(0, g.minus(dist, box_dist))
    outer_gap = g.minimum(dist, g.maximum(0, g.minus(room, edge)))
    adjust = g.div(edge, g.maximum(1.0e-7, g.add(edge, g.maximum(inner_gap, outer_gap))))
    factor = g.mul(g.clip(ratio), adjust)
    stiffness = g.pow(2, g.mul(0.26, g.minus(4, elasticity)))
    return g.div(factor, g.maximum(1e-7, g.add(factor, g.mul(stiffness, g.inv(factor)))))


def reshape(g):
    ids = actual(g)
    if g.kind == "RESHAPE" and len(ids) == 2:
        ids = ["", *ids]
    ids = [*ids, paths.record(1), paths.record(2), paths.record(0)]
    if len(actual(g)) < 2:
        ids = [paths.record(0), paths.record(1), paths.record(2)]
    src, source = paths.guide(g, "源蒙版", ids[1])
    bound, boundary = paths.guide(g, "边界蒙版", ids[0])
    has_bound = g.op("GREATER_THAN", bound[2], 0)
    enable = g.op("GREATER_THAN", src[2], 0)
    progress = channels.opacity(g, "百分比", 0)
    describe(g, "百分比", "%")
    elasticity = g.option(
        "弹性", 4, ("刚性", "较硬", "低于正常", "正常", "完全正常", "高于正常", "松弛", "液态", "超流体")
    )
    pixel = g.extent[0] / g.size[0]
    here = g.vec("MULTIPLY", centered(g), (pixel, pixel, 0))
    if g.kind == "RESHAPE":
        dest, target = paths.guide(g, "目标蒙版", ids[2])
        enable = g.mul(enable, g.op("GREATER_THAN", dest[2], 0))
        contour = [vector_mix(g, progress, a, b) for a, b in zip(source, target)]
    else:
        from .generators import rotate_z

        offset = point(g, "蒙版位移")
        rotation = g.mul(g.mul(RAD, g.parameter("蒙版旋转", 0, -36000, 36000)), progress)
        scale = g.choose(progress, 1, g.mul(0.01, g.parameter("蒙版缩放", 100, 0.1, 10000)))
        describe(g, "蒙版旋转", "°")
        describe(g, "蒙版缩放", "%")
        center = mean(g, source)
        anchor = g.vec("ADD", center, g.scale(offset, progress))
        enable = g.mul(enable, has_bound)

        def moved(v):
            d = g.scale(g.vec("SUBTRACT", v, center), scale)
            return g.vec("ADD", anchor, rotate_z(g, d, rotation))

        contour = [moved(p) for p in source]
    point_on_shape, dist = warp_projection(g, here, contour)
    if g.kind == "RESHAPE":
        source_point = affine_warp(g, point_on_shape, contour, source, pixel)
    else:
        # A similarity transform can be inverted exactly. On the exterior
        # extend the displacement of the nearest point, not the rotation or
        # the scaling of the entire image.
        v = g.vec("SUBTRACT", point_on_shape, anchor)
        inverse = rotate_z(g, v, g.mul(-1, rotation))
        source_point = g.vec("ADD", center, g.scale(inverse, g.div(1, g.maximum(1.0e-5, scale))))
    shift = g.vec("SUBTRACT", source_point, point_on_shape)
    # Leave pixels outside the chosen boundary strictly untouched.
    edge = g.maximum(0, bound[0])
    if g.kind == "RESHAPE":
        x, y, _ = g.parts(here)
        canvas = g.minimum(g.minus(0.5 * g.extent[0], g.abs(x)), g.minus(0.5 * g.extent[1], g.abs(y)))
        edge = g.choose(has_bound, g.maximum(0, canvas), edge)
    fade = envelope(g, here, contour, boundary, has_bound, edge, dist, elasticity)
    mask = g.mul(g.mul(enable, fade), g.op("GREATER_THAN", progress, 0))
    uv = to_uv(g, g.vec("ADD", here, g.scale(shift, mask)))
    color, g.opacity = g.sample(uv)
    return color


def inner_outer(g):
    ids = actual(g)
    fg, cage = paths.guide(g, "前景", ids[0] if ids else paths.record(0))
    bg = paths.measure_socket(g, "背景", ids[1] if len(ids) > 1 else "")
    add = paths.measure_socket(g, "附加前景", "")
    hole = paths.measure_socket(g, "附加背景", "")
    cleanfg = paths.measure_socket(g, "清理前景", "")
    cleanbg = paths.measure_socket(g, "清理背景", "")
    radius = g.parameter("单蒙版高光半径", 5, 0.01, 2048)
    size = g.parameter("画笔半径", 8, 0, 2048)
    strength = channels.opacity(g, "画笔压力", 100)
    thin = g.parameter("边缘细化", 0, -2000, 2000)
    feather = g.parameter("边缘羽化", 0, 0, 500)
    cutoff = channels.opacity(g, "边缘阈值", 0)
    clean = channels.opacity(g, "颜色去污", 100)
    inverse = g.checkbox("反转提取")
    view = g.option("查看", 1, ("最终输出", "遮罩", "边界"))
    describe(g, ("单蒙版高光半径", "画笔半径", "边缘细化", "边缘羽化"), "px")
    describe(g, ("颜色去污", "画笔压力", "边缘阈值"), "%")
    pixel = g.extent[0] / g.size[0]
    inner = g.mul(1 / pixel, fg[0])
    outer = g.mul(1 / pixel, bg[0])
    two = g.op("GREATER_THAN", bg[2], 0)
    a = g.minus(g.choose(two, g.minus(inner, radius), inner), thin)
    b = g.minus(g.choose(two, g.add(inner, radius), outer), thin)
    width = g.maximum(0.00001, g.minus(b, a))
    q = g.clip(g.div(b, width))
    here = g.scale(centered(g), pixel)
    _, d = distance_to(g, here, cage)
    normal = g.scale(g.vec("NORMALIZE", d), g.choose(g.op("LESS_THAN", inner, 0), 1, -1))

    def sample(amount):
        uv = g.vec("MULTIPLY_ADD", g.scale(normal, amount), g.texel, g.uv)
        return g.sample(uv, repeat=1)[0]

    white = sample(g.minus(1, a))
    black = sample(g.minus(-1, b))
    diff = g.vec("SUBTRACT", white, black)
    contrast = g.vec("DOT_PRODUCT", diff, diff)
    local = g.vec("SUBTRACT", g.color, black)
    coverage = g.clip(g.div(g.vec("DOT_PRODUCT", diff, local), g.maximum(0.00001, contrast)))
    matte = g.choose(g.clip(g.mul(17, contrast)), q, coverage)
    zone = g.mul(g.feather(b, 0, 1), g.inv(g.feather(a, 0, 1)))
    matte = g.choose(zone, g.feather(a, 0, 1), matte)
    feathered = g.feather(g.mul(0.5, g.add(a, b)), 0, g.add(feather, width))
    matte = g.choose(g.div(feather, g.add(1, feather)), matte, feathered)
    matte = g.clip(g.div(g.minus(matte, cutoff), g.maximum(0.0001, g.inv(cutoff))))

    def extra(path, edge=False):
        v = g.mul(path[0], 1 / pixel)
        w = g.mul(strength, g.inv(g.feather(g.abs(v), size, 1))) if edge else g.feather(v, 0, 1)
        return g.mul(g.op("GREATER_THAN", path[2], 0), w)

    matte = g.maximum(matte, g.maximum(extra(add), extra(cleanfg, True)))
    matte = g.mul(matte, g.inv(g.maximum(extra(hole), extra(cleanbg, True))))
    estimate = g.vec("ADD", black, g.scale(local, g.div(1, g.maximum(0.06, matte))))
    estimate = g.vec("MAXIMUM", (0, 0, 0), g.vec("MINIMUM", (1, 1, 1), estimate))
    c = g.mix(g.mul(clean, zone), g.color, estimate)
    matte = g.choose(inverse, matte, g.inv(matte))
    alpha = g.choose(g.test(view, 1), 1, g.mul(matte, g.opacity))
    valid = g.op("GREATER_THAN", fg[2], 0)
    g.opacity = g.choose(valid, g.opacity, alpha)
    return g.mix(
        valid, g.color, channels.pick(g, view, (c, channels.rgb(g, matte), channels.rgb(g, zone)), True)
    )


def build(g):
    return {
        "PATH_STROKE": brush,
        "VEGAS": vegas,
        "SCRIBBLE": scribble,
        "SMEAR": reshape,
        "RESHAPE": reshape,
        "INNER_OUTER": inner_outer,
    }[g.kind](g)
