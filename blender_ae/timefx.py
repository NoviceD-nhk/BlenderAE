# SPDX-License-Identifier: GPL-3.0-or-later
"""Frame-based effects with source-local motion sampling."""

from . import channels, paintdata, photofx, references, temporal
from .deform import new_socket
from .projector import combine_over, describe, vector_mix


def integer(g, label, default, low, high):
    p = new_socket(g.t, label, "NodeSocketInt")
    p.min_value, p.max_value, p.default_value = low, high, default
    return g.start.outputs[label]


def parameter(g, name, token, value, lo, hi, unit):
    g.parameter(name, value, lo, hi)
    describe(g, name, unit)
    return temporal.mark(g, name, token)


def time_value(g):
    label = "源时间（帧）"
    if not g.start.outputs.get(label):
        new_socket(g.t, label).hide_value = True
    return g.start.outputs[label]


def tap(g, index, uv=None):
    color, alpha = g.sample(g.uv if uv is None else uv)
    color.node["bae_moment"] = index
    return color, alpha


def echo(g):
    parameter(g, "残影时间", "delay", -1 / g.movie_fps, -3600, 3600, "s")
    count = integer(g, "残影数量", 1, 1, 8)
    start = g.parameter("起始强度", 1, 0, 10)
    decay = g.parameter("衰减", 1, 0, 10)
    mode = g.option(
        "残影运算符", 1, ("相加", "最大值", "最小值", "滤色", "从后至前组合", "从前至后组合", "混合")
    )
    col = g.scale(g.color, start)
    accum = col
    alpha = g.opacity
    gain = start
    for i in range(1, 9):
        gain = g.mul(gain, decay)
        c, a = tap(g, i)
        t = g.scale(c, gain)
        top, af = combine_over(g, c, g.clip(g.mul(gain, a)), col, alpha)
        bottom, _ = combine_over(g, col, alpha, c, g.clip(g.mul(gain, a)))
        variants = (
            g.vec("ADD", col, t),
            g.vec("MAXIMUM", col, t),
            g.vec("MINIMUM", col, t),
            g.mix(1, col, t, "SCREEN"),
            top,
            bottom,
        )
        active = g.op("GREATER_THAN", count, i - 0.5)
        accum = g.vec("ADD", accum, g.scale(t, active))
        col = vector_mix(g, active, col, channels.pick(g, mode, variants, True))
        alpha = g.choose(active, alpha, af)
    g.opacity = alpha
    return g.mix(g.test(mode, 7), col, g.scale(accum, g.div(1, g.add(count, 1))))


def blend_frames(g):
    samples = []
    if g.kind == "WIDE_TIME":
        before = integer(g, "向后步数", 2, 0, 5)
        after = integer(g, "向前步数", 2, 0, 5)
        samples.append((g.color, g.opacity, 1))
        for i in range(1, 6):
            for count, step in ((before, -i), (after, i)):
                samples.append((*tap(g, step), g.op("GREATER_THAN", count, i - 0.5)))
    else:
        count = integer(g, "运动模糊采样", 6, 2, 8)
        temporal.mark(g, "运动模糊采样", "count")
        shutter = parameter(g, "快门角度", "shutter", 180, 0, 3000, "°")
        for i in range(8):
            active = g.op("GREATER_THAN", count, i + 0.5)
            if g.movie:
                offs = g.mul(g.minus(g.div(i, g.minus(count, 1)), 0.5), g.div(shutter, 360))
                part = g.frac(g.add(g.add(time_value(g), offs), 0.00001))
                samples.append((*tap(g, i), g.mul(active, g.inv(part))))
                samples.append((*tap(g, i + 8), g.mul(active, part)))
            else:
                samples.append((*tap(g, i), active))
    color, g.opacity = g.average(samples)
    return color


def difference(g):
    target, alpha = references.reference(g, "目标")
    parameter(g, "时间偏移量", "delay", 0, -3600, 3600, "s")
    strength = g.mul(0.01, g.parameter("对比度", 100, 0, 2000))
    absolute = g.checkbox("绝对差值", True)
    mode = g.option(
        "Alpha 通道",
        1,
        (
            "原始",
            "目标",
            "混合",
            "最大值",
            "完全打开",
            "结果亮度",
            "结果最大值",
            "Alpha 差值",
            "仅 Alpha 差值",
        ),
    )
    diff = g.scale(g.vec("SUBTRACT", g.color, target), strength)
    c = g.mix(absolute, g.vec("ADD", (0.214, 0.214, 0.214), diff), g.vec("ABSOLUTE", diff))
    r, b, v = g.parts(c)
    ax = g.abs(g.minus(g.opacity, alpha))
    g.opacity = channels.pick(
        g,
        mode,
        (
            g.opacity,
            alpha,
            g.mul(0.5, g.add(g.opacity, alpha)),
            g.maximum(g.opacity, alpha),
            1,
            channels.gray(g, c),
            g.maximum(g.maximum(r, b), v),
            ax,
            ax,
        ),
    )
    return g.mix(g.test(mode, 9), c, (1, 1, 1))


def displacement(g):
    fit = g.checkbox("伸缩对应图以适合", True)
    pic, _ = references.reference(g, "时间置换图层", stretch=fit)
    length = parameter(g, "最大移位时间", "length", 1, 0, 3600, "s")
    freq = g.parameter("时间分辨率", g.movie_fps, 1, 1000)
    describe(g, "时间分辨率", "帧/秒")
    val = g.minus(g.mul(2, g.clip(channels.gray(g, pic))), 1)
    steps = g.mul(length, freq)
    delta = g.mul(4, g.div(g.op("ROUND", g.mul(val, steps)), g.maximum(steps, 1e-7)))
    values = []
    for i in range(-4, 5):
        c, a = tap(g, i) if i else (g.color, g.opacity)
        values.append((c, a, g.inv(g.clip(g.abs(g.minus(delta, i))))))
    color, g.opacity = g.average(values)
    return color


def flow(g, previous, following, detail):
    # Local least-squares normal flow. Limit it in pixel units when gradients
    # approach zero. A uniform brightness change alone must not translate UVs.
    radius = g.add(1, g.mul(4, g.inv(detail)))

    def sample(x, y):
        c, a = g.sample(g.offset(g.mul(radius, x), g.mul(radius, y)), 1)
        return g.mul(channels.gray(g, c), a)

    dx = g.minus(sample(1, 0), sample(-1, 0))
    dy = g.minus(sample(0, 1), sample(0, -1))
    dt = g.minus(channels.gray(g, previous), channels.gray(g, following))
    grad = g.combine(dx, dy)
    length = g.add(0.001, g.vec("DOT_PRODUCT", grad, grad))
    motion = g.scale(grad, g.div(g.mul(dt, radius), length))
    return g.vec("MULTIPLY", motion, g.texel)


def motion_field(g, approx):
    g.t["bae_local_data"] = "MOTION"
    image = paintdata.texture("运动矢量 · " + g.t.name, 1, 1)
    sample = paintdata.read(g, image, g.uv)
    u, v, valid = g.parts(sample)
    if g.kind == "TIMEWARP":
        g.motion_matte = sample.node.outputs["Alpha"]
    dense = g.combine(u, v)
    return vector_mix(g, g.clip(valid), approx, dense), g.op("GREATER_THAN", valid, 1.5)


def shutter(g, section=None):
    mode = g.option(
        "快门控制", 1, ("手动", "接受图层切换及合成设置" if g.kind == "PIXEL_MOTION" else "自动")
    )
    angle = g.parameter("快门角度", 180, 0, 3000)
    count = integer(g, "快门采样", 5, 2, 9)
    describe(g, "快门角度", "°")
    describe(g, ("快门控制", "快门角度", "快门采样"), section=section)
    for label in ("合成快门", "合成快门采样"):
        new_socket(g.t, label).hide_value = True
    follow = g.test(mode, 2)
    angle = g.choose(follow, angle, g.mul(g.start.outputs["合成快门"], 360))
    count = g.choose(follow, count, g.minimum(9, g.maximum(2, g.start.outputs["合成快门采样"])))
    return angle, count


def pixel_motion(g):
    angle, count = shutter(g)
    detail = channels.opacity(g, "矢量详细信息", 80)
    describe(g, "矢量详细信息", "%")
    velocity = flow(g, tap(g, -1)[0], tap(g, 1)[0], detail)
    velocity, _ = motion_field(g, velocity)
    length = g.scale(velocity, g.div(angle, 360))
    values = []
    for i in range(9):
        t = g.minus(g.div(i, g.minus(count, 1)), 0.5)
        uv = g.vec("ADD", g.uv, g.scale(length, t))
        values.append((*g.sample(uv, 1), g.op("GREATER_THAN", count, i + 0.5)))
    color, g.opacity = g.average(values)
    return color


def deblur(g):
    integer(g, "模糊持续时间", 1, 1, 8)
    temporal.mark(g, "模糊持续时间", "distance")
    power = channels.opacity(g, "强度", 85)
    tolerance = channels.opacity(g, "伪影抑制", 45)
    a, _ = tap(g, -1)
    b, _ = tap(g, 1)
    vector = flow(g, a, b, 0.96)
    vector, cut = motion_field(g, vector)
    first = tap(g, -1, g.vec("SUBTRACT", g.uv, vector))[0]
    last = tap(g, 1, g.vec("ADD", g.uv, vector))[0]
    diff = g.vec("DISTANCE", first, last)
    trust = g.inv(g.clip(g.mul(diff, g.mul(tolerance, 3))))
    neighbors = g.mix(0.5, first, last)
    sharp = g.vec("ADD", neighbors, g.scale(g.vec("SUBTRACT", neighbors, g.color), 0.42))
    return g.mix(g.mul(g.mul(trust, power), g.inv(cut)), g.color, sharp)


def rolling(g):
    amount = channels.opacity(g, "果冻效应率", 50)
    mode = g.option("扫描方向", 1, ("从上到下", "从下到上", "从左到右", "从右到左"))
    anchor = channels.opacity(g, "锚点行", 50)
    g.option("方法", 1, ("变形", "像素运动"))
    g.checkbox("详细分析")
    smooth = channels.opacity(g, "像素运动细节", 85)
    g.parameter("其他平滑度", 0, 0, 100)
    describe(g, ("方法", "详细分析", "像素运动细节", "其他平滑度"), section="高级")
    describe(g, ("其他平滑度", "锚点行"), "%")
    describe(g, ("果冻效应率", "像素运动细节"), "%")
    u, v = g.xy
    axis = channels.pick(g, mode, (g.inv(v), v, u, g.inv(u)))
    speed = flow(g, tap(g, -1)[0], tap(g, 1)[0], smooth)
    speed, _ = motion_field(g, speed)
    off = g.scale(speed, g.mul(g.minus(axis, anchor), amount))
    color, g.opacity = g.sample(g.vec("ADD", g.uv, off), 1)
    return color


def crops(g):
    edges = []
    for label, size in zip(("左侧", "右侧", "底部", "顶部"), (g.size[0], g.size[0], g.size[1], g.size[1])):
        value = integer(g, label, 0, 0, size - 1)
        edges.append(g.div(g.add(value, 0.5), size))
        describe(g, label, "px", "源裁剪")
    left, right, bottom, top = edges
    lo = g.combine(left, bottom)
    hi = g.vec("MAXIMUM", lo, g.combine(g.inv(right), g.inv(top)))
    return lambda uv: g.vec("MINIMUM", hi, g.vec("MAXIMUM", lo, uv))


def warp(g):
    mode = g.option("方法", 3, ("全帧", "帧混合", "像素运动"))
    temporal.mark(g, "方法", "interpolation")
    g.option("调整时间方式", 1, ("速度", "源帧"))
    method = temporal.mark(g, "调整时间方式", "method")
    speed = parameter(g, "速度", "speed", 50, -10000, 10000, "%")
    source = parameter(g, "源帧", "source", 0, 0, 1048574, "帧")
    hold = g.test(mode, 1)
    shift = g.mul(g.inv(hold), 0.5)
    time = time_value(g)
    retimed = g.minus(g.mul(g.add(time, shift), g.mul(0.01, speed)), shift)
    target = g.choose(g.test(method, 2), retimed, source)
    factor = g.frac(g.add(target, 0.00001))
    a, _ = tap(g, 0)
    b, _ = tap(g, 1)
    detail = channels.opacity(g, "矢量详细信息", 85)
    describe(g, "矢量详细信息", "%", "调节")
    g.parameter("全局平滑度", 0, 0, 100)
    g.parameter("局部平滑度", 25, 0, 100)
    integer(g, "平滑迭代", 1, 0, 8)
    single = g.checkbox("从一个图像开始构建")
    g.checkbox("适当明亮度更改")
    g.option("过滤", 1, ("正常", "极端"))
    describe(
        g,
        ("全局平滑度", "局部平滑度", "平滑迭代", "从一个图像开始构建", "适当明亮度更改", "过滤"),
        section="平滑",
    )
    g.parameter("错误阈值", 0, 0, 100)
    integer(g, "块大小", 9, 3, 31)
    describe(g, "块大小", "px", "调节")
    describe(g, ("全局平滑度", "局部平滑度", "错误阈值"), "%")
    describe(g, "错误阈值", section="调节")
    for channel, weight in zip("红绿蓝", (30, 59, 11)):
        label = channel + "色权重"
        g.parameter(label, weight, 0, 100)
        describe(g, label, "%", "权重")
    enabled = g.checkbox("启用运动模糊")
    describe(g, "启用运动模糊", section="运动模糊")
    angle, count = shutter(g, "运动模糊")
    crop = crops(g)
    # The two reference selectors are sampled as footage on the same
    # retimed clock, including in the EEVEE material preview.
    g.t["bae_inputs"] = "遮罩图层|变形图层"
    for i in range(2):
        g.t["bae_optional_" + str(i)] = True
        g.t["bae_pixels_" + str(i)] = True
    g.option("遮罩通道", 1, ("明亮度", "反转明亮度", "Alpha", "反转 Alpha"))
    show = g.option("显示", 1, ("正常", "遮罩", "前景", "背景"))
    v, cut = motion_field(g, flow(g, a, b, detail))
    motion = g.test(mode, 3)
    va = g.vec("SUBTRACT", g.uv, g.scale(v, g.mul(motion, factor)))
    vb = g.vec("ADD", g.uv, g.scale(v, g.mul(motion, g.inv(factor))))
    use_nearest = g.mul(motion, g.maximum(single, cut))
    factor = g.mul(g.inv(hold), g.choose(use_nearest, factor, g.op("ROUND", factor)))
    samples = []
    length = g.scale(v, g.mul(enabled, g.div(angle, 360)))
    count_on = g.choose(enabled, 1, count)
    for i in range(9):
        active = g.op("GREATER_THAN", count_on, i + 0.5)
        offset = g.scale(length, g.minus(g.div(i, g.minus(count, 1)), 0.5))
        ca, aa = tap(g, 0, crop(g.vec("ADD", va, offset)))
        cb, ab = tap(g, 1, crop(g.vec("ADD", vb, offset)))
        samples.append((ca, aa, g.mul(active, g.inv(factor))))
        samples.append((cb, ab, g.mul(active, factor)))
    color, g.opacity = g.average(samples)
    matte = g.motion_matte
    g.opacity = channels.pick(
        g, show, (g.opacity, 1, g.mul(g.opacity, matte), g.mul(g.opacity, g.inv(matte)))
    )
    return g.mix(g.test(show, 2), color, channels.rgb(g, matte))


def stabilize(g):
    mode = g.option("稳定", 1, ("亮度", "色阶", "曲线"))
    parameter(g, "参考帧", "pivot", g.frame, 0, 1048574, "帧")
    radius = g.parameter("样本大小", 2, 0, 300)
    describe(g, "样本大小", "px")

    def probe(label, x):
        point = photofx.to_uv(g, photofx.point(g, label, x * g.extent[0], 0))
        current = ref = (0, 0, 0)
        for dx, dy in ((0, 0), (-1, -1), (-1, 1), (1, -1), (1, 1)):
            uv = g.vec("ADD", point, g.scale((dx * g.texel[0], dy * g.texel[1], 0), radius))
            current = g.vec("ADD", current, g.sample(uv, 1)[0])
            ref = g.vec("ADD", ref, tap(g, 0, uv)[0])
        return g.scale(current, 0.2), g.scale(ref, 0.2)

    black, lo = probe("黑场", -0.33)
    middle, mid = probe("中点", 0)
    white, hi = probe("白场", 0.33)
    boost = g.minus(channels.gray(g, lo), channels.gray(g, black))
    bright = g.vec("ADD", g.color, channels.rgb(g, boost))

    def match(src, x, y, a, b):
        delta = g.vec("SUBTRACT", y, x)
        ratio = g.vec("DIVIDE", g.vec("SUBTRACT", src, x), g.vec("MAXIMUM", delta, (0.0001,) * 3))
        return g.vec("ADD", a, g.vec("MULTIPLY", ratio, g.vec("SUBTRACT", b, a)))

    levels = match(g.color, black, white, lo, hi)
    low = match(g.color, black, middle, lo, mid)
    high = match(g.color, middle, white, mid, hi)
    weight = g.op("GREATER_THAN", g.gray, channels.gray(g, middle))
    curve = g.mix(weight, low, high)
    return channels.pick(g, mode, (bright, levels, curve), True)


def build(g):
    g.t["bae_temporal"] = True
    g.t["bae_fps"] = g.movie_fps
    if g.kind == "POSTERIZE_TIME":
        parameter(g, "帧速率", "rate", min(12, g.fps * 0.5), 0.01, 1200, "帧/秒")
        c, g.opacity = tap(g, 0)
        return c
    return {
        "ECHO": echo,
        "WIDE_TIME": blend_frames,
        "FORCE_BLUR": blend_frames,
        "TIME_DIFF": difference,
        "DISPLACE_TIME": displacement,
        "TIMEWARP": warp,
        "PIXEL_MOTION": pixel_motion,
        "DEBLUR_CAMERA": deblur,
        "ROLLING_REPAIR": rolling,
        "STABILIZE_COLOR": stabilize,
    }[g.kind](g)
