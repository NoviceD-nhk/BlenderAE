# SPDX-License-Identifier: GPL-3.0-or-later
"""Layer colour analysis in EEVEE. All samples are from the layer, never the scene."""

from . import channels, color_stats, references, timefx
from .projector import describe, vector_mix

WHITE = (1, 1, 1)
ZERO = (0, 0, 0)


def saturate(g, v):
    return g.vec("MINIMUM", WHITE, g.vec("MAXIMUM", ZERO, v))


def average(g, a, b):
    return g.scale(g.vec("ADD", a, b), 0.5)


def zone_weights(g, luma):
    low = g.pow(g.inv(g.clip(luma)), 2)
    high = g.pow(g.clip(luma), 2)
    return low, g.inv(g.add(low, high)), high


def adjust_mix(g, color):
    return g.mix(channels.opacity(g), color, g.color)


def grid(n, rows):
    # Stratified fixed pattern avoids flickering statistics on static images.
    for j in range(rows):
        for i in range(n):
            yield ((i + 0.32 + (0.36 if j % 2 else 0)) / n, (j + 0.32 + (0.36 if i % 2 else 0)) / rows, 0)


def limits(g, offset=None):
    levels = g.kind == "AUTO_LEVELS"
    low, high, total, weights = WHITE, ZERO, ZERO, 0
    for uv in grid(5, 4):
        c, a = g.sample(uv) if offset is None else timefx.tap(g, offset, uv)
        v = c if levels else channels.rgb(g, channels.gray(g, c))
        ok = g.op("GREATER_THAN", a, 0.00001)
        low = g.vec("MINIMUM", low, vector_mix(g, ok, WHITE, v))
        high = g.vec("MAXIMUM", high, vector_mix(g, ok, ZERO, v))
        total = g.vec("ADD", total, g.scale(c, a))
        weights = g.add(weights, a)
    return low, high, g.scale(total, g.div(1, g.maximum(weights, 0.00001)))


def automatic(g):
    black = channels.opacity(g, "修剪黑色", 0.1)
    white = channels.opacity(g, "修剪白色", 0.1)
    describe(g, ("修剪黑色", "修剪白色"), "%")
    neutral = g.checkbox("对齐中性中间调", True) if g.kind == "AUTO_COLOR" else None
    low, high, mean = limits(g)
    if g.movie or g.flat:
        radius = timefx.parameter(g, "瞬时平滑", "smooth", 0, 0, 60, "s")
        detect = g.checkbox("场景检测", True)
        center = mean
        weight = 1
        for i in (-1, 1):
            a, b, c = limits(g, i)
            change = g.op("GREATER_THAN", g.vec("DISTANCE", center, c), 0.36)
            ok = g.mul(g.inv(g.mul(detect, change)), g.op("GREATER_THAN", radius, 0.00001))
            weight = g.add(weight, ok)
            f = g.div(ok, weight)
            low = vector_mix(g, f, low, a)
            high = vector_mix(g, f, high, b)
            mean = vector_mix(g, f, mean, c)
    span = g.vec("SUBTRACT", high, low)
    dark = g.vec("ADD", low, g.scale(span, black))
    width = g.scale(span, g.maximum(0.001, g.inv(g.add(black, white))))
    measured_low, measured_high, gamma, flag = color_stats.table(g, 4)
    measured = g.parts(flag)[0]
    measured_span = g.vec("SUBTRACT", measured_high, measured_low)
    dark = vector_mix(g, measured, dark, measured_low)
    width = vector_mix(g, measured, width, measured_span)
    span = vector_mix(g, measured, span, measured_span)
    # Preserve a flat channel instead of mapping a division by zero to black.
    valid = saturate(g, g.scale(span, 100000))

    def norm(c):
        value = g.vec("DIVIDE", g.vec("SUBTRACT", c, dark), width)
        return g.vec("ADD", c, g.vec("MULTIPLY", valid, g.vec("SUBTRACT", saturate(g, value), c)))

    result = norm(g.color)
    if neutral is not None:
        center = norm(mean)
        diff = g.vec("SUBTRACT", channels.rgb(g, channels.gray(g, center)), center)
        mid = zone_weights(g, channels.gray(g, result))[1]
        shifted = saturate(g, g.vec("ADD", result, g.scale(diff, g.mul(mid, 2))))
        corrected = g.combine(
            *(
                g.pow(g.maximum(0, v), g.maximum(exponent, 0.001))
                for v, exponent in zip(g.parts(result), g.parts(gamma))
            )
        )
        result = vector_mix(g, neutral, result, vector_mix(g, measured, shifted, corrected))
    return adjust_mix(g, result)


def equalize(g):
    mode = g.option("色调均化", 1, ("RGB", "亮度", "Photoshop 样式"))
    amount = channels.opacity(g, "色调均化量", 100)
    describe(g, "色调均化量", "%")
    total, count, brightness = ZERO, 0, 0
    # Evaluate a smoothed empirical distribution at each pixel. Fully
    # transparent points do not contribute to the distribution.
    for uv in grid(6, 5):
        c, a = g.sample(uv)
        valid = g.op("GREATER_THAN", a, 0.00001)
        delta = g.vec("SUBTRACT", g.color, c)
        cdf = saturate(g, g.vec("ADD", (0.5, 0.5, 0.5), g.scale(delta, 32)))
        total = g.vec("ADD", total, g.scale(cdf, valid))
        lum = g.feather(g.gray, channels.gray(g, c), 1 / 32)
        brightness = g.add(brightness, g.mul(lum, valid))
        count = g.add(count, valid)
    value = g.div(brightness, g.maximum(count, 1))
    rgb = g.scale(total, g.div(1, g.maximum(count, 1)))
    channels_map, brightness_map, style_map, ok = color_stats.equalized(g)
    rgb = vector_mix(g, ok, rgb, channels_map)
    style = g.choose(ok, value, style_map)
    value = g.choose(ok, value, brightness_map)
    bright = g.scale(g.color, g.div(value, g.maximum(g.gray, 0.0001)))
    luminance = g.vec("ADD", g.color, channels.rgb(g, g.minus(style, g.gray)))
    mapped = channels.pick(g, mode, (rgb, bright, luminance), True)
    return g.mix(g.mul(amount, g.maximum(ok, g.op("GREATER_THAN", count, 0))), g.color, saturate(g, mapped))


def neutralizer(g):
    weights = zone_weights(g, g.gray)
    color = g.color
    for zone, weight in zip(("阴影", "中间调", "高光"), weights):
        unbalanced = g.parameter(zone + "偏色", (0.5, 0.5, 0.5))
        gray = channels.rgb(g, channels.gray(g, unbalanced))
        tint = g.vec("SUBTRACT", gray, unbalanced)
        keys = [zone + " · " + c for c in ("红色", "绿色", "蓝色")]
        extra = g.combine(*(g.parameter(name, 0, -100, 100) for name in keys))
        describe(g, keys, "%", zone)
        describe(g, zone + "偏色", section=zone)
        shift = g.vec("ADD", tint, g.scale(extra, 0.01))
        color = g.vec("ADD", color, g.scale(shift, weight))
    keep = g.checkbox("保持明度", True)
    h, s, _ = g.split_color(color, "HSL")
    l = g.split_color(g.color, "HSL")[2]
    return adjust_mix(g, g.mix(keep, color, g.colorize((h, s, l), "HSL")))


def kernel(g):
    weights = []
    for y in range(3):
        labels = [f"{i + 1} - 第 {y + 1} 行" for i in range(3)]
        weights.append(
            [g.parameter(label, int(y == 1 and x == 1), -1000, 1000) for x, label in enumerate(labels)]
        )
        describe(g, labels, section=f"第 {y + 1} 行")
    divisor = g.parameter("除数", 1, -10000, 10000)
    absolute = g.checkbox("绝对值")
    total = ZERO
    for j, row in enumerate(weights):
        for i, v in enumerate(row):
            c = g.color if i == j == 1 else g.sample(g.offset(i - 1, 1 - j), 1)[0]
            total = g.vec("ADD", total, g.scale(c, v))
    divisor = g.choose(g.op("LESS_THAN", g.abs(divisor), 0.00001), divisor, 1)
    value = g.scale(total, g.div(1, divisor))
    return adjust_mix(g, vector_mix(g, absolute, value, g.vec("ABSOLUTE", value)))


def sorted_vectors(g, values):
    # Component-wise sorting network for the median and trimmed means.
    result = list(values)
    span = 2
    while span <= len(result):
        step = span // 2
        while step:
            for i, a in enumerate(result):
                j = i ^ step
                if j <= i:
                    continue
                b = result[j]
                pair = (g.vec("MINIMUM", a, b), g.vec("MAXIMUM", a, b))
                result[i], result[j] = pair if not i & span else pair[::-1]
            step //= 2
        span *= 2
    return result


def color_link(g):
    mode = g.option(
        "示例",
        1,
        (
            "平均值",
            "中间值",
            "最亮值",
            "最暗值",
            "RGB 最大值",
            "RGB 最小值",
            "Alpha 平均值",
            "Alpha 中间值",
            "Alpha 最大值",
            "Alpha 最小值",
        ),
    )
    trim = g.mul(0.16, g.parameter("剪切", 0, 0, 49.9))
    describe(g, "剪切", "%")
    stencil = g.checkbox("模板原始 Alpha", True)
    strength = channels.opacity(g, "不透明度", 100)
    blend = g.option("混合模式", 1, tuple(label for label, key in channels.MIXES))
    colors = []
    alphas = []
    light, dark = ZERO, WHITE
    peak, trough = -1, 1e6
    for uv in grid(4, 4):
        c, a = references.reference(g, "源图层", uv)
        colors.append(c)
        alphas.append(channels.rgb(g, a))
        l = channels.gray(g, c)
        light = g.mix(g.op("GREATER_THAN", l, peak), light, c)
        dark = g.mix(g.op("LESS_THAN", l, trough), dark, c)
        peak = g.maximum(peak, l)
        trough = g.minimum(trough, l)

    def summarize(samples):
        vals = sorted_vectors(g, samples)
        total = ZERO
        for i in range(8):
            pair = g.vec("ADD", vals[i], vals[-1 - i])
            total = g.vec("ADD", total, g.scale(pair, g.clip(g.minus(i + 1, trim))))
        mean = g.scale(total, g.div(0.5, g.minus(8, trim)))
        return mean, average(g, vals[7], vals[8]), vals[-1], vals[0]

    mean, median, hi, lo = summarize(colors)
    paint = channels.pick(g, mode, (mean, median, light, dark, hi, lo), True)
    alphas = [g.parts(v)[0] for v in summarize(alphas)]
    alpha = channels.pick(g, g.minus(mode, 6), alphas)
    lut = color_stats.table(g, 7)
    ok = g.parts(lut[6])[0]
    paint = vector_mix(g, ok, paint, channels.pick(g, mode, lut[:6], True))
    alpha = g.choose(
        ok, alpha, channels.pick(g, g.minus(mode, 6), [lut[i].node.outputs[1] for i in (0, 1, 4, 5)])
    )
    use = g.op("GREATER_THAN", mode, 6)
    color = g.mix(strength, g.color, channels.blend(g, blend, g.color, paint))
    a = g.choose(use, 1, alpha)
    g.opacity = g.choose(strength, g.opacity, g.choose(stencil, a, g.mul(a, g.opacity)))
    return g.mix(use, color, g.color)


def lumetri(g):
    # The grading path starts at the upstream result and stays neutral at
    # factory settings. Nodes remain editable in the regular shader editor.
    def p(label, value=0, lo=-100, hi=100, unit="", section=None):
        x = g.parameter(label, value, lo, hi)
        describe(g, label, unit, section or title)
        return x

    from . import grade_lut, lumetri_curves

    title = "基本校正"
    input_color = grade_lut.lookup(g, g.color, "Input")
    temp = g.mul(p("色温"), 0.005)
    tint = g.mul(p("色调"), 0.004)
    heat = g.combine(g.add(temp, tint), g.mul(-1, tint), g.minus(tint, temp))
    exposure = g.pow(2, p("曝光度", 0, -10, 10))
    c = g.scale(g.vec("MULTIPLY", input_color, g.vec("ADD", WHITE, heat)), exposure)
    contrast = g.mul(p("对比度"), 0.01)
    neutral = (0.18,) * 3
    c = g.vec("ADD", neutral, g.scale(g.vec("SUBTRACT", c, neutral), g.add(1, contrast)))
    luma = g.clip(channels.gray(g, c))
    low, mid, high = zone_weights(g, luma)
    for label, mask in (
        ("高光", high),
        ("阴影", low),
        ("白色", g.pow(luma, 5)),
        ("黑色", g.pow(g.inv(luma), 5)),
    ):
        delta = g.mul(g.mul(mask, p(label)), 0.004)
        c = g.vec("ADD", c, channels.rgb(g, delta))
    sat = g.mul(p("饱和度", 100, 0, 200, "%"), 0.01)

    def saturate_color(c, factor):
        return vector_mix(g, factor, channels.rgb(g, channels.gray(g, c)), c)

    c = saturate_color(c, sat)
    title = "创意"
    c = grade_lut.lookup(g, c, "Look")
    fade = g.mul(p("褪色胶片", 0, 0, 100, "%"), 0.01)
    c = g.mix(fade, c, g.vec("ADD", (0.13,) * 3, g.scale(c, 0.74)))
    sharp = g.mul(p("锐化"), 0.02)
    neighbors = []
    for x, y in ((-1, 0), (0, -1), (1, 0), (0, 1)):
        uv = g.vec("ADD", g.uv, g.combine(g.mul(g.texel[0], x), g.mul(g.texel[1], y), 0))
        neighbors.append(g.sample(uv, True))
    from .filters import Filter

    blur = Filter.average(g, [(*p, 1) for p in neighbors])[0]
    unsharp = g.vec("SUBTRACT", g.color, blur)
    c = g.vec("ADD", c, g.scale(unsharp, sharp))
    vibrance = g.mul(p("自然饱和度"), 0.01)
    c = saturate_color(c, g.add(1, g.mul(vibrance, g.inv(g.clip(g.split_color(c, "HSV")[1])))))
    c = saturate_color(c, g.mul(p("创意饱和度", 100, 0, 200, "%"), 0.01))
    shadows = p("阴影色调", (0.5, 0.5, 0.5))
    highlights = p("高光色调", (0.5, 0.5, 0.5))
    balance = g.mul(p("色调平衡"), 0.01)
    mix = g.clip(g.minus(channels.gray(g, c), balance))
    tints = vector_mix(g, mix, shadows, highlights)
    c = g.vec("ADD", c, g.vec("SUBTRACT", tints, (0.5, 0.5, 0.5)))
    c = lumetri_curves.build(g, c)
    title = "色轮与匹配"
    for zone, weight in zip(("阴影", "中间调", "高光"), (low, mid, high)):
        tint = p(zone + "色彩", (0.5, 0.5, 0.5))
        lift = g.mul(p(zone + "亮度"), 0.005)
        correction = g.vec("ADD", g.vec("SUBTRACT", tint, (0.5, 0.5, 0.5)), channels.rgb(g, lift))
        c = g.vec("ADD", c, g.scale(correction, weight))
    from . import grade_hsl

    c, show, keyview = grade_hsl.build(g, c, unsharp)
    title = "晕影"
    strength = p("数量", 0, -3, 3)
    midpoint = g.mul(p("中点", 50, 0, 100, "%"), 0.01)
    roundness = g.mul(p("圆度"), 0.01)
    feather = g.mul(p("羽化程度", 50, 0, 100, "%"), 0.01)
    x, y = g.xy
    d = g.radius(g.mul(g.minus(x, 0.5), g.add(1, roundness)), g.mul(g.minus(y, 0.5), g.inv(roundness)))
    edge = g.feather(d, g.mul(0.7071, midpoint), g.mul(0.5, feather))
    c = g.scale(c, g.pow(2, g.mul(strength, edge)))
    return vector_mix(g, show, c, keyview)


def build(g):
    return {
        "AUTO_COLOR": automatic,
        "AUTO_LEVELS": automatic,
        "AUTO_CONTRAST": automatic,
        "EQUALIZE": equalize,
        "CC_KERNEL": kernel,
        "NEUTRALIZE": neutralizer,
        "LUMETRI": lumetri,
        "COLOR_LINK": color_link,
    }[g.kind](g)
