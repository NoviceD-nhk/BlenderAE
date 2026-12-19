# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-layer sampling, colour transforms and timed treatments."""

import math

from . import bounds, channels, color_tables
from .deform import new_socket
from .effect_time import seconds

KINDS = {
    "LUT",
    "AMP",
    "CINEON",
    "GROW_BOUNDS",
    "MEDIAN",
    "MEDIAN_OLD",
    "EYEDROPPER",
    "ROUGHEN",
    "STROBE",
    "HLS_AUTO",
}


def point(g, name, x=0, y=0):
    p = new_socket(g.t, name, "NodeSocketVector")
    p.subtype = "TRANSLATION"
    p.default_value = (x, y, 0)
    return g.start.outputs[name]


def to_uv(g, coord):
    return g.vec("MULTIPLY_ADD", coord, (1 / g.extent[0], 1 / g.extent[1], 0), (0.5, 0.5, 0))


def median(g):
    radius = g.parameter("半径", 1, 0, 200)
    alpha = g.checkbox("在 Alpha 通道上运算")
    taps = []
    for y in (-1, 0, 1):
        for x in (-1, 0, 1):
            if x == y == 0:
                taps.append((g.color, g.opacity))
            else:
                scale = 1 if g.kind == "MEDIAN_OLD" or not x * y else math.sqrt(0.5)
                uv = g.offset(g.mul(x * scale, radius), g.mul(y * scale, radius))
                taps.append(g.sample(uv, 1))
    # Compare/exchange network for the fifth of nine independent samples.
    pairs = (
        (1, 2),
        (4, 5),
        (7, 8),
        (0, 1),
        (3, 4),
        (6, 7),
        (1, 2),
        (4, 5),
        (7, 8),
        (0, 3),
        (5, 8),
        (4, 7),
        (3, 6),
        (1, 4),
        (2, 5),
        (4, 7),
        (4, 2),
        (6, 4),
        (4, 2),
    )
    for i, j in pairs:
        (a, x), (b, y) = taps[i], taps[j]
        taps[i] = (g.vec("MINIMUM", a, b), g.minimum(x, y))
        taps[j] = (g.vec("MAXIMUM", a, b), g.maximum(x, y))
    g.opacity = g.choose(alpha, g.opacity, taps[4][1])
    return taps[4][0]


def eyedropper(g):
    sample = to_uv(g, point(g, "采样点"))
    radius = g.parameter("采样半径", 0, 0, 2000)
    mode = g.option("平均像素颜色", 1, ("跳过空白", "全部", "全部预乘", "包括 Alpha"))
    original = g.checkbox("保持原始 Alpha", True)
    mix = channels.opacity(g)
    total, count, opacity = (0, 0, 0), 0, 0
    for i in range(13):
        theta = math.pi * 2 * i / 6
        if i > 6:
            theta += math.pi / 6
        d = 0 if not i else (0.42 if i <= 6 else 0.9)
        offset = (d * math.cos(theta) * g.texel[0], d * math.sin(theta) * g.texel[1], 0)
        c, a = g.sample(g.vec("ADD", sample, g.scale(offset, radius)))
        w = g.choose(g.test(mode, 1), 1, g.op("GREATER_THAN", a, 1e-6))
        amount = g.choose(g.test(mode, 3), w, a)
        total = g.vec("ADD", total, g.scale(c, amount))
        opacity = g.add(opacity, a)
        count = g.add(count, w)
    a = g.choose(g.test(mode, 4), 1, g.div(opacity, 13))
    a = g.choose(original, a, g.mul(g.opacity, a))
    g.opacity = g.choose(mix, a, g.opacity)
    return g.mix(mix, g.scale(total, g.div(1, g.maximum(count, 1))), g.color)


def noise_auto(g):
    mode = g.option("杂色", 1, ("统一", "方形", "颗粒"))
    hue = g.div(g.parameter("色相", 0, 0, 360), 360)
    lum = channels.opacity(g, "亮度", 10)
    sat = channels.opacity(g, "饱和度", 0)
    size = g.parameter("颗粒大小", 1, 0.01, 100)
    speed = g.parameter("杂色动画速度", 1, 0, 500)
    frame = g.op("FLOOR", g.add(0.0001, g.mul(g.mul(seconds(g), g.fps), speed)))
    uv = g.vec("MULTIPLY", g.uv, (*g.size, 0))
    grid = g.scale(uv, g.div(1, g.choose(g.test(mode, 1), size, 1)))
    block = g.white(g.vec("FLOOR", grid), frame, True)
    soft = g.noise(grid, scale=1, detail=0, evolution=frame, rgb=True)
    random = g.mix(g.test(mode, 3), block, soft)
    h, s, l = g.split_color(g.color, "HSL")

    def add(x, r, scale):
        return g.add(x, g.mul(g.minus(g.mul(2, r), 1), scale))

    x, y, z = g.parts(random)
    return g.colorize((g.frac(add(h, x, hue)), g.clip(add(s, y, sat)), g.clip(add(l, z, lum))), "HSL")


def cineon(g):
    choice = g.option("转换类型", 2, ("线性到对数", "对数到线性", "对数到对数"))
    black = g.parameter("10 位黑场", 95, 0, 1023)
    floor = g.div(g.parameter("内部黑场", 0, 0, 255), 255)
    white = g.parameter("10 位白场", 685, 0, 1023)
    ceiling = g.div(g.parameter("内部白场", 255, 0, 255), 255)
    gamma = g.parameter("灰度系数", 1, 0.01, 10)
    roll = g.mul(0.01, g.parameter("高光滤除", 0, 0, 100))
    offset = g.pow(10, g.div(g.minus(black, white), 300))
    weight = g.maximum(0.000001, g.inv(offset))
    span = g.maximum(0.000001, g.minus(ceiling, floor))

    def map1(x):
        proxy = g.div(g.minus(x, floor), span)
        code = g.mul(x, 1023)
        log = g.pow(10, g.div(g.minus(code, white), 300))
        lin = g.div(g.minus(log, offset), weight)
        bright = g.maximum(0, g.minus(lin, 0.8))
        toned = g.minus(lin, g.mul(roll, g.div(g.mul(bright, bright), g.add(0.2, bright))))
        decode = g.add(floor, g.mul(span, g.pow(g.maximum(0, toned), g.div(1, gamma))))
        base = g.add(offset, g.mul(weight, g.pow(g.maximum(proxy, 0), gamma)))
        encode = g.div(g.add(white, g.mul(300, g.op("LOGARITHM", g.maximum(1e-8, base), 10))), 1023)
        remap = g.add(floor, g.mul(span, g.div(g.minus(code, black), g.maximum(1, g.minus(white, black)))))
        return channels.pick(g, choice, (encode, decode, remap))

    return g.combine(*(map1(v) for v in g.parts(g.color)))


def strobe(g):
    color = g.parameter("闪光颜色", (1, 1, 1))
    opacity = g.inv(channels.opacity(g))
    duration = g.parameter("闪光持续时间", 0.5, 0, 10000)
    interval = g.parameter("闪光间隔时间", 1, 0.001, 10000)
    chance = channels.opacity(g, "随机闪光概率", 0)
    alpha = g.test(g.option("闪光", 1, ("仅对颜色操作", "使图层透明")), 2)
    op = g.option(
        "闪光运算符",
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
            "变亮",
            "变暗",
            "最小值",
            "最大值",
            "滤色",
        ),
    )
    seed = g.parameter("随机种子", 0, 0, 100000)
    time = seconds(g)
    frame = g.op("FLOOR", g.add(g.mul(time, g.fps), 0.0001))
    t = g.op("FLOORED_MODULO", g.add(time, 1e-6), interval)
    regular = g.op("LESS_THAN", t, duration)
    random = g.op("LESS_THAN", g.white((0.1, 0.2, 0.3), g.add(seed, frame)), chance)
    f = g.mul(opacity, g.choose(g.op("GREATER_THAN", chance, 0), regular, random))
    a = g.color
    both, total = channels.binary(g, a, color)
    out = channels.pick(
        g,
        op,
        [
            color,
            g.vec("ADD", a, color),
            g.vec("SUBTRACT", a, color),
            g.vec("MULTIPLY", a, color),
            g.vec("ABSOLUTE", g.vec("SUBTRACT", a, color)),
            both,
            g.vec("SUBTRACT", total, both),
            g.vec("SUBTRACT", total, g.scale(both, 2)),
            g.mix(g.op("GREATER_THAN", channels.gray(g, color), g.gray), a, color),
            g.mix(g.op("LESS_THAN", channels.gray(g, color), g.gray), a, color),
            g.vec("MINIMUM", a, color),
            g.vec("MAXIMUM", a, color),
            g.mix(1, a, color, "SCREEN"),
        ],
        True,
    )
    g.opacity = g.mul(g.opacity, g.inv(g.mul(f, alpha)))
    return g.mix(g.mul(f, g.inv(alpha)), a, out)


def roughen(g):
    kind = g.option(
        "边缘类型", 1, ("粗糙化", "颜色粗糙化", "剪切", "刺状", "生锈", "生锈颜色", "影印", "影印颜色")
    )
    edge = g.parameter("边缘颜色", (0.41, 0.08, 0.018))
    border = g.parameter("边界", 8, 0, 1000)
    sharp = g.parameter("边缘锐度", 1, 0, 10)
    power = g.parameter("分形影响", 1, 0, 5)
    size = g.parameter("比例", 100, 1, 8000)
    stretch = g.mul(g.parameter("伸缩宽度或高度", 0, -1000, 1000), 0.01)
    point_uv = to_uv(g, point(g, "偏移（湍流）"))
    detail = g.parameter("复杂度", 2, 0, 10)
    phase = g.mul(g.parameter("演化", 0, -1e6, 1e6), math.pi / 180)
    cycle = g.checkbox("循环演化", False)
    turns = g.parameter("循环（旋转次数）", 1, 0.01, 1000)
    seed = g.parameter("随机种子", 0, 0, 1000)
    p = g.div(phase, turns)
    q = g.vec(
        "MULTIPLY",
        g.vec("SUBTRACT", g.uv, point_uv),
        g.combine(
            g.div(g.size[0], g.add(1, g.maximum(0, stretch))),
            g.div(g.size[1], g.add(1, g.maximum(0, g.mul(-1, stretch)))),
            0,
        ),
    )
    freq = g.div(9, size)
    coord = g.vec("ADD", g.scale(q, freq), g.combine(seed, seed, g.mul(cycle, g.sine(p))))
    evolution = g.choose(cycle, g.div(phase, 4), g.op("COSINE", p))
    n = g.noise(coord, scale=1, detail=detail, evolution=evolution)
    weight = g.clip(g.mul(2, n))
    noisy = g.mul(border, g.clip(g.add(0.5, g.mul(g.minus(n, 0.5), g.mul(3, power)))))
    noisy = g.choose(g.test(kind, 3), noisy, g.mul(border, 0.5))
    noisy = g.choose(g.test(kind, 4), noisy, g.mul(border, g.pow(weight, 4)))
    a = g.opacity
    for i in range(8):
        angle = i * math.pi / 4
        uv = g.offset(g.mul(math.cos(angle), noisy), g.mul(math.sin(angle), noisy))
        near = g.mul(g.sample(uv)[1], bounds.clipping(g.t, uv))
        a = g.minimum(a, near)
    erosion = g.mul(g.inv(a), g.opacity)
    softened = g.clip(g.mul(erosion, g.add(0.35, sharp)))
    rust = g.maximum(g.test(kind, 5), g.test(kind, 6))
    mask = g.mul(softened, g.choose(rust, 1, g.clip(g.mul(1.65, weight))))
    colored = g.maximum(g.test(kind, 2), g.test(kind, 6))
    ink = g.maximum(g.test(kind, 7), g.test(kind, 8))
    g.opacity = g.mul(g.opacity, g.inv(g.mul(mask, g.choose(colored, 1, 0.35))))
    tone = g.mix(g.mul(colored, mask), g.color, edge)
    level = g.op("GREATER_THAN", g.add(g.gray, g.mul(g.minus(n, 0.5), power)), 0.5)
    copy = g.mix(level, g.mix(g.test(kind, 8), (0, 0, 0), edge), (1, 1, 1))
    return g.mix(ink, tone, copy)


def build(g):
    if g.kind in color_tables.EXTS:
        return color_tables.build(g)
    if g.kind == "GROW_BOUNDS":
        g.parameter("像素", 25, 0, 10000)
        return g.color
    return {
        "CINEON": cineon,
        "MEDIAN": median,
        "MEDIAN_OLD": median,
        "EYEDROPPER": eyedropper,
        "HLS_AUTO": noise_auto,
        "STROBE": strobe,
        "ROUGHEN": roughen,
    }[g.kind](g)
