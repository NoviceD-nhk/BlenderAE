# SPDX-License-Identifier: GPL-3.0-or-later
"""Source-space operations involving channels and neighbouring layers."""

from . import bounds
from .references import reference

KINDS = {
    "BLEND_LAYERS",
    "CALCULATIONS",
    "CC_COMPOSITE",
    "COMBINER",
    "COMPOUND_MATH",
    "SET_CHANNELS",
    "SET_MATTE",
    "DISPLACE",
    "COMPOUND_BLUR",
    "DIFFERENCE_MATTE",
    "TEXTURE",
}
CHANNELS = ("红色", "绿色", "蓝色", "Alpha", "明亮度", "色相", "亮度", "饱和度", "完全", "关闭")
SOURCE = ("RGBA", "灰色", "红色", "绿色", "蓝色", "Alpha")
MIXES = (
    ("正常", "MIX"),
    ("变暗", "DARKEN"),
    ("相乘", "MULTIPLY"),
    ("颜色加深", "BURN"),
    ("相加", "ADD"),
    ("变亮", "LIGHTEN"),
    ("滤色", "SCREEN"),
    ("颜色减淡", "DODGE"),
    ("叠加", "OVERLAY"),
    ("柔光", "SOFT_LIGHT"),
    ("强光", "HARD"),
    ("线性光", "LINEAR_LIGHT"),
    ("差值", "DIFFERENCE"),
    ("排除", "EXCLUSION"),
    ("色相", "HUE"),
    ("饱和度", "SATURATION"),
    ("颜色", "COLOR"),
    ("发光度", "VALUE"),
)
WHITE = (1, 1, 1)


def pick(g, index, items, color=False):
    result = items[0]
    for i, v in enumerate(items[1:], 2):
        result = (g.mix if color else g.choose)(g.test(index, i), result, v)
    return result


def gray(g, value):
    if g.t.bl_idname == "CompositorNodeTree":
        r, green, b = g.parts(value)
        return g.add(g.mul(r, 0.2126), g.add(g.mul(green, 0.7152), g.mul(b, 0.0722)))
    return g.make("RGBToBW", value).outputs[0]


def rgb(g, v):
    return g.combine(v, v, v)


def values(g, color, alpha):
    h, s, l = g.split_color(color, "HSL")
    return (*g.parts(color), alpha, gray(g, color), h, l, s, 1, 0)


def blend(g, mode, a, b):
    def mix(key):
        if key == "HARD":
            return g.mix(1, b, a, "OVERLAY")
        return g.mix(1, a, b, key)

    return pick(g, mode, [mix(k) for name, k in MIXES], True)


def opacity(g, name="与原始图像混合", default=0):
    return g.mul(0.01, g.parameter(name, default, 0, 100))


def percent_mix(g, matte, original):
    return g.add(g.mul(original, g.inv(matte)), matte)


def blend_layers(g):
    mode = g.option("模式", 1, ("交叉淡化", "仅颜色", "仅色调", "仅变暗", "仅变亮"))
    t = g.inv(opacity(g, default=50))
    fit = g.option("如果图层大小不同", 1, ("居中", "伸缩以适合"))
    second, alpha = reference(g, "与图层混合", stretch=g.test(fit, 2))
    c, a = g.color, g.opacity
    out = g.choose(t, a, alpha)
    total = g.vec("ADD", g.scale(c, g.mul(a, g.inv(t))), g.scale(second, g.mul(t, alpha)))
    cross = g.scale(total, g.div(1, g.maximum(out, 1e-8)))
    tint = g.mix(1, second, c, "VALUE")
    sat = g.split_color(c, "HSL")[1]
    alt = pick(
        g,
        mode,
        [c, tint, g.mix(sat, c, tint), g.mix(1, c, second, "DARKEN"), g.mix(1, c, second, "LIGHTEN")],
        True,
    )
    g.opacity = g.choose(g.test(mode, 1), a, out)
    return g.mix(g.test(mode, 1), g.mix(g.mul(t, alpha), c, alt), cross)


def calculations(g):
    first = g.option("输入通道", 1, SOURCE)
    inv1 = g.checkbox("反转输入")
    second = g.option("第二个图层通道", 1, SOURCE)
    inv2 = g.checkbox("反转第二个图层")
    fit = g.checkbox("伸缩第二个图层以适合", True)
    c, a = reference(g, "第二个图层", stretch=fit)
    mode = g.option("混合模式", 1, tuple(x for x, y in MIXES))
    amount = opacity(g, "第二个图层不透明度", 100)
    keep = g.checkbox("保持透明度")

    def extract(c, a, i, inv):
        c = g.mix(inv, c, g.vec("SUBTRACT", WHITE, c))
        a = g.choose(inv, a, g.inv(a))
        v = pick(g, i, (0, gray(g, c), *g.parts(c), a))
        return g.mix(g.test(i, 1), rgb(g, v), c), g.choose(g.test(i, 6), a, 1)

    x, ax = extract(g.color, g.opacity, first, inv1)
    y, ay = extract(c, a, second, inv2)
    alpha = g.mul(ay, amount)
    total = percent_mix(g, alpha, ax)
    strength = g.choose(keep, g.div(alpha, g.maximum(total, 1e-7)), alpha)
    g.opacity = g.choose(keep, total, g.opacity)
    return g.mix(strength, x, blend(g, mode, x, y))


def cc_composite(g):
    source, alpha = reference(g, "-")
    t = opacity(g, "不透明度", 100)
    op = g.option("将原始图像合成", 1, ("置于顶部", "置于背后", *(k for k, v in MIXES[1:])))
    keep = g.checkbox("仅 RGB", True)
    a = g.mul(t, alpha)
    dest = percent_mix(g, a, g.opacity)
    weight = g.choose(g.test(op, 2), a, g.mul(a, g.inv(g.opacity)))
    weight = g.div(weight, g.maximum(1e-6, dest))
    g.opacity = g.choose(keep, dest, g.opacity)
    return g.mix(weight, g.color, blend(g, g.maximum(1, g.minus(op, 1)), g.color, source))


def combiner(g):
    use = g.checkbox("使用第二个图层")
    external, aa = reference(g, "源图层")
    c = g.mix(use, g.color, external)
    a = g.choose(use, g.opacity, aa)
    source = g.option(
        "自",
        1,
        (
            "RGB 到 HLS",
            "HLS 到 RGB",
            "RGB 到 YUV",
            "YUV 到 RGB",
            "直接到预乘",
            "红色",
            "绿色",
            "蓝色",
            "Alpha",
            "色相",
            "亮度",
            "明亮度",
            "饱和度",
            "饱和度（合成）",
            "RGB 最小值",
            "RGB 最大值",
        ),
    )
    dest = g.option(
        "至",
        6,
        (
            "红色",
            "绿色",
            "蓝色",
            "Alpha",
            "色相",
            "亮度",
            "饱和度",
            "仅红色",
            "仅绿色",
            "仅蓝色",
            "仅 Alpha",
            "仅色相",
            "仅亮度",
            "仅饱和度",
        ),
    )
    r, green, b = g.parts(c)
    h, s, l = g.split_color(c, "HSL")
    y = g.vec("DOT_PRODUCT", c, (0.299, 0.587, 0.114))
    u = g.minus(green, 0.5)
    v = g.minus(b, 0.5)
    conversions = [
        g.combine(h, l, s),
        g.colorize((r, b, green), "HSL"),
        g.combine(y, g.add(0.5, g.mul(0.492, g.minus(b, y))), g.add(0.5, g.mul(0.877, g.minus(r, y)))),
        g.combine(
            g.add(r, g.mul(1.14, v)),
            g.minus(r, g.add(g.mul(0.395, u), g.mul(0.581, v))),
            g.add(r, g.mul(2.033, u)),
        ),
        g.scale(c, a),
    ]
    selected = pick(
        g,
        g.minus(source, 5),
        (
            r,
            green,
            b,
            a,
            h,
            l,
            gray(g, c),
            s,
            g.mul(s, g.mul(2, g.minimum(l, g.inv(l)))),
            g.minimum(r, g.minimum(green, b)),
            g.maximum(r, g.maximum(green, b)),
        ),
    )
    v = g.choose(g.checkbox("反转"), selected, g.inv(selected))
    rr, gg, bb = g.parts(g.color)
    hh, ss, ll = g.split_color(g.color, "HSL")
    col = pick(
        g,
        dest,
        [
            g.combine(v, gg, bb),
            g.combine(rr, v, bb),
            g.combine(rr, gg, v),
            g.color,
            g.colorize((v, ss, ll), "HSL"),
            g.colorize((hh, ss, v), "HSL"),
            g.colorize((hh, v, ll), "HSL"),
            g.combine(v, 0, 0),
            g.combine(0, v, 0),
            g.combine(0, 0, v),
            WHITE,
            g.colorize((v, 1, 0.5), "HSL"),
            rgb(g, v),
            g.colorize((hh, v, 0.5), "HSL"),
        ],
        True,
    )
    single = g.op("GREATER_THAN", source, 5.5)
    is_alpha = g.add(g.test(dest, 4), g.test(dest, 11))
    g.opacity = g.choose(g.mul(single, is_alpha), g.opacity, v)
    g.opacity = g.choose(g.checkbox("纯色 Alpha"), g.opacity, 1)
    return g.mix(single, pick(g, source, conversions, True), col)


def binary(g, a, b):
    def byte(v):
        return g.vec(
            "FLOOR",
            g.vec(
                "MULTIPLY_ADD",
                g.vec("MINIMUM", g.vec("MAXIMUM", v, (0, 0, 0)), WHITE),
                (255, 255, 255),
                (0.5, 0.5, 0.5),
            ),
        )

    ia, ib = byte(a), byte(b)
    bits = (0, 0, 0)
    for i in range(8):

        def bit(x):
            return g.vec("FLOOR", g.scale(g.vec("FRACTION", g.scale(x, 0.5 / (1 << i))), 2))

        bits = g.vec("ADD", bits, g.scale(g.vec("MULTIPLY", bit(ia), bit(ib)), 1 << i))
    both = g.scale(bits, 1 / 255)
    total = g.scale(g.vec("ADD", ia, ib), 1 / 255)
    return both, total


def arithmetic(g):
    op = g.option(
        "运算符",
        1,
        (
            "复制",
            "相加",
            "相减",
            "相乘",
            "差值",
            "与",
            "或",
            "异或",
            "变暗",
            "变亮",
            "滤色",
            "叠加",
            "强光",
        ),
    )
    mode = g.option("在通道上运算", 1, ("RGB", "ARGB", "Alpha"))
    overflow = g.option("溢出特性", 1, ("剪切", "回绕", "缩放"))
    other, alpha = reference(g, "第二个源图层", stretch=g.checkbox("伸缩第二个源以适合", True))
    amount = g.inv(opacity(g))

    def math3(a, b):
        both, total = binary(g, a, b)
        out = pick(
            g,
            op,
            [
                b,
                g.vec("ADD", a, b),
                g.vec("SUBTRACT", a, b),
                g.vec("MULTIPLY", a, b),
                g.vec("ABSOLUTE", g.vec("SUBTRACT", a, b)),
                both,
                g.vec("SUBTRACT", total, both),
                g.vec("SUBTRACT", total, g.scale(both, 2)),
                g.vec("MINIMUM", a, b),
                g.vec("MAXIMUM", a, b),
                g.mix(1, a, b, "SCREEN"),
                g.mix(1, a, b, "OVERLAY"),
                g.mix(1, b, a, "OVERLAY"),
            ],
            True,
        )
        clip = g.vec("MINIMUM", g.vec("MAXIMUM", out, (0, 0, 0)), WHITE)
        wrapped = g.scale(g.vec("FRACTION", g.scale(out, 255 / 256)), 256 / 255)
        scaled = g.scale(
            g.vec("ADD", out, rgb(g, g.test(op, 3))), g.choose(g.add(g.test(op, 2), g.test(op, 3)), 1, 0.5)
        )
        return pick(g, overflow, (clip, wrapped, scaled), True)

    col = math3(g.color, other)
    a = g.parts(math3(rgb(g, g.opacity), rgb(g, alpha)))[0]
    g.opacity = g.choose(g.mul(amount, g.inv(g.test(mode, 1))), g.opacity, a)
    return g.mix(g.mul(amount, g.inv(g.test(mode, 3))), g.color, col)


def set_channels(g):
    stretch = g.checkbox("伸缩图层以适合", True)
    out = []
    for i, name in enumerate(CHANNELS[:4], 1):
        c, a = reference(g, "源图层 " + str(i), stretch=stretch)
        ch = g.option(f"将源 {i} 设置为{name}", i, CHANNELS)
        out.append(pick(g, ch, values(g, c, a)))
    g.opacity = out[3]
    return g.combine(*out[:3])


def set_matte(g):
    ch = g.option("用于遮罩", 4, CHANNELS)
    inv = g.checkbox("反转遮罩")
    fit = g.checkbox("伸缩遮罩以适合", True)
    c, a = reference(g, "从图层获取遮罩", stretch=fit)
    value = pick(g, ch, values(g, c, a))
    value = g.clip(g.choose(inv, value, g.inv(value)))
    g.opacity = g.choose(g.checkbox("将遮罩与原始图像合成", True), value, g.mul(value, g.opacity))
    return g.scale(g.color, g.choose(g.checkbox("预乘遮罩图层"), 1, value))


def displace(g):
    channels = (*CHANNELS[:9], "一半", "关闭")
    x = g.option("用于水平置换", 1, channels)
    dx = g.parameter("最大水平置换", 5, -4096, 4096)
    y = g.option("用于垂直置换", 2, channels)
    dy = g.parameter("最大垂直置换", 5, -4096, 4096)
    placement = g.option("置换图特性", 1, ("中心图", "伸缩对应图以适合", "拼贴图"))
    c, a = reference(g, "置换图层", stretch=g.test(placement, 2), tile=g.test(placement, 3))
    channels = (*values(g, c, a)[:9], 0.5, 0)

    def weight(ch):
        return g.minus(g.mul(2, pick(g, ch, channels)), 1)

    coord = g.offset(g.mul(weight(x), g.mul(-1, dx)), g.mul(weight(y), dy))
    repeat = g.checkbox("像素回绕")
    extend = g.checkbox("扩展输出")
    coord = g.vec("ADD", coord, g.scale(g.vec("SUBTRACT", g.vec("FRACTION", coord), coord), repeat))
    color, alpha = g.sample(coord)
    inside = g.maximum(bounds.clipping(g.t, g.uv), g.mul(extend, g.inv(repeat)))
    g.opacity = g.mul(g.mul(alpha, bounds.clipping(g.t, coord)), inside)
    return color


def compound_blur(g):
    maximum = g.parameter("最大模糊", 20, 0, 1000)
    flip = g.checkbox("反转模糊")
    fit = g.checkbox("伸缩对应图以适合", True)
    c, a = reference(g, "模糊图层", stretch=fit)
    luma = g.mul(gray(g, c), a)
    radius = g.mul(maximum, g.choose(flip, luma, g.inv(luma)))
    color, g.opacity = g.gaussian(radius, radius)
    return color


def difference(g):
    view = g.option("视图", 1, ("最终输出", "仅限源", "仅限遮罩"))
    fit = g.option("如果图层大小不同", 1, ("居中", "伸缩以适合"))
    tolerance = opacity(g, "匹配容差", 15)
    softness = opacity(g, "匹配柔和度", 5)
    blur = g.parameter("差值前模糊", 0, 0, 100)
    total = (0, 0, 0)
    for x, y in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
        uv = g.offset(g.mul(blur, x), g.mul(blur, y))
        c, a = reference(g, "差值图层", uv, g.test(fit, 2))
        current = g.color if not x and not y else g.sample(uv)[0]
        total = g.vec("ADD", total, g.vec("SUBTRACT", current, c))
    delta = g.mul(g.vec("LENGTH", total), 0.2 / (3**0.5))
    matte = g.clip(g.div(g.minus(delta, tolerance), g.maximum(0.00001, softness)))
    alpha = g.mul(matte, g.opacity)
    g.opacity = pick(g, view, (alpha, g.opacity, 1))
    return g.mix(g.test(view, 3), g.color, rgb(g, alpha))


def texturize(g):
    angle = g.op("RADIANS", g.parameter("灯光方向", 135, -3600, 3600))
    contrast = g.parameter("纹理对比度", 1, 0, 100)
    placement = g.option("纹理位置", 1, ("拼贴纹理", "居中纹理", "拉伸纹理以适合"))
    x = g.sine(angle)
    y = g.op("COSINE", angle)

    def shade(k):
        c, a = reference(
            g, "纹理图层", g.offset(g.mul(k, x), g.mul(k, y)), g.test(placement, 3), g.test(placement, 1)
        )
        return g.mul(gray(g, c), a)

    light = g.mul(contrast, g.minus(shade(1), shade(-1)))
    return g.vec("ADD", g.color, rgb(g, light))


def build(g):
    return {
        "BLEND_LAYERS": blend_layers,
        "CALCULATIONS": calculations,
        "CC_COMPOSITE": cc_composite,
        "COMBINER": combiner,
        "COMPOUND_MATH": arithmetic,
        "SET_CHANNELS": set_channels,
        "SET_MATTE": set_matte,
        "DISPLACE": displace,
        "COMPOUND_BLUR": compound_blur,
        "DIFFERENCE_MATTE": difference,
        "TEXTURE": texturize,
    }[g.kind](g)
