# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent screen key, in straight scene RGB.

Parameter order follows Keylight 1.2 on After Effects. The local neighborhood,
bias normalization, despill and corrections are Blender approximations.
"""

import math
from functools import reduce

from . import basic_color, materials, paths
from .kernel import Kernel

VIEW = (
    "源图像",
    "来源阿尔法",
    "已校正的源图像",
    "颜色校正边缘",
    "屏幕遮罩",
    "内部蒙版",
    "外部蒙版",
    "组合遮罩",
    "状态",
    "中间结果",
    "最终结果",
)
METHOD = ("无", "源图像", "硬颜色", "柔和颜色")
CROP = ("颜色", "反射", "重复", "循环")
SUPPRESS = ("无", "红色", "绿色", "蓝色", "青色", "洋红", "黄色")
GRAY = (127 / 255,) * 3
ZERO = (0, 0, 0)


def blend(g, t, a, b):
    return g.vec("ADD", a, g.scale(g.vec("SUBTRACT", b, a), t))


def bw(g, x):
    return g.combine(x, x, x)


def channel(g, v, axis):
    return g.vec("DOT_PRODUCT", v, axis)


def brightness(g, v):
    return channel(g, v, (0.2126, 0.7152, 0.0722))


def partition(g, v):
    r, b, z = g.parts(v)
    # Deterministic tie break. A neutral screen must never key neutral pixels.
    green = g.mul(g.op("GREATER_THAN", b, r), g.inv(g.op("LESS_THAN", b, z)))
    blue = g.op("GREATER_THAN", z, g.maximum(r, b))
    red = g.inv(g.add(green, blue))
    return (g.combine(red, green, blue), g.combine(blue, red, green), g.combine(green, blue, red))


def controls(g):
    out = {}
    section = ""
    g.t["bae_basic_color"] = True
    g.t["bae_keyer"] = True

    def add(name, val, lo=0, hi=100, unit="%", options=()):
        if options:
            port = g.option(name, val, options)
        elif isinstance(val, bool):
            port = g.checkbox(name, val)
        else:
            port = g.parameter(name, val, lo, hi)
        step = 0.5
        if options or isinstance(val, (tuple, bool)):
            unit = ""
            step = 0.15 if options else 0.005
        basic_color.describe(g, name, unit=unit, step=step, section=section)
        out[name] = g.mul(port, 0.01) if unit == "%" else port

    add("视图", 11, options=VIEW)
    add("无预乘结果", True)
    add("屏幕颜色", ZERO)
    add("屏幕增益", 100, 0, 5000)
    add("屏幕平衡", 50)
    add("溢出偏差", GRAY)
    add("阿尔法偏差", GRAY)
    add("锁定两种偏差", True)
    add("屏幕预模糊", 0, 0, 5000, "px")
    section = "屏幕遮罩"
    add("剪切黑色", 0)
    add("剪切白色", 100)
    for key in ("剪切回滚", "屏幕收缩/扩展", "屏幕柔和度", "屏幕强制黑色", "屏幕强制白色"):
        add(key, 0, -5000 if key == "屏幕收缩/扩展" else 0, 5000, "px")
    add("替换方法", 4, options=METHOD)
    add("替换颜色", GRAY)
    section = "内部蒙版"
    out["内部蒙版"] = paths.measure_socket(g, "内部蒙版", "")
    add("内部蒙版柔和度", 0, 0, 5000, "px")
    add("内部蒙版反转", False)
    add("内部替换方法", 2, options=METHOD)
    add("内部替换颜色", GRAY)
    add("来源阿尔法", 3, options=("忽略", "添加到内部蒙版", "正常"))
    section = "外部蒙版"
    out["外部蒙版"] = paths.measure_socket(g, "外部蒙版", "")
    add("外部蒙版柔软度", 0, 0, 5000, "px")
    add("外部蒙版反转", False)
    for prefix in ("", "边缘"):
        section = prefix + "颜色校正"
        add("启用" + section, False)
        if prefix:
            add("边缘硬度", 50)
            add("边缘柔和度", 0, 0, 5000, "px")
            add("边缘扩展", 0, -5000, 5000, "px")
        add(prefix + "饱和度", 100, -5000, 5000)
        add(prefix + "对比度", 0, -100, 100)
        add(prefix + "亮度", 0, -100, 100)
        add(prefix + "抑制", 1, options=SUPPRESS)
        add(prefix + "抑制平衡", 50)
        add(prefix + "抑制数量", 100, 0, 5000)
        add(prefix + "平衡色相", 0, -5000, 5000, "°")
        add(prefix + "平衡饱和度", 0, -5000, 5000)
    section = "源裁剪"
    for k in ("X 方法", "Y 方法"):
        add(k, 1, options=CROP)
    add("边缘颜色", ZERO)
    add("边缘颜色阿尔法", 100)
    for key in ("左", "右", "上", "下"):
        add(key, 100 if key in {"右", "下"} else 0)
    return out


class Screen:
    """Project against the screen axis, in a space neutralized by the chosen bias."""

    def __init__(self, g, p, bias):
        self.g = g
        self.balance = p["屏幕平衡"]
        self.gain = p["屏幕增益"]
        factor = g.vec("DIVIDE", (1, 1, 1), g.vec("MAXIMUM", bias, (0.01, 0.01, 0.01)))
        key = p["屏幕颜色"]
        self.axes = [
            g.vec("MULTIPLY", axis, factor) for axis in partition(g, g.vec("MULTIPLY", key, factor))
        ]
        self.amount = self.saturation(key)
        self.valid = g.op("GREATER_THAN", self.amount, 0.0001)
        self.scale = g.mul(self.valid, g.div(self.gain, g.maximum(self.amount, 0.0001)))

    def saturation(self, color):
        g = self.g
        hot, a, b = (channel(g, color, axis) for axis in self.axes)
        high = g.maximum(a, b)
        low = g.minimum(a, b)
        target = g.choose(self.balance, high, low)
        return g.mul(g.op("GREATER_THAN", hot, high), g.minus(hot, target))

    def ratio(self, color):
        return self.g.clip(self.g.mul(self.scale, self.saturation(color)))


def remap(g, p):
    def axis(v, left, right, method, half):
        width = g.maximum(0.00001, g.minus(right, left))
        scaled = g.div(g.minus(v, left), width)
        outside = g.maximum(g.op("LESS_THAN", v, left), g.op("GREATER_THAN", v, right))
        reflect = g.inv(g.fract_abs(g.mul(scaled, 0.5)))
        sample = g.choose(g.test(method, 2), g.clip(scaled), reflect)
        sample = g.choose(g.test(method, 4), sample, g.frac(scaled))
        new = g.add(left, g.mul(width, sample))
        new = g.minimum(g.minus(right, half), g.maximum(g.add(left, half), new))
        return g.choose(outside, v, new), g.mul(outside, g.test(method, 1))

    u, v = g.parts(p["坐标"])[:2]
    x, cx = axis(u, p["左"], p["右"], p["X 方法"], g.mul(p["像素宽"], 0.5))
    y, cy = axis(v, g.inv(p["下"]), g.inv(p["上"]), p["Y 方法"], g.mul(p["像素高"], 0.5))
    g.returns(取样坐标=g.combine(x, y), 填充=g.maximum(cx, cy))


def crop(g, p):
    k = Kernel(
        g,
        "Keylight · 源裁剪",
        {
            "坐标": g.uv,
            "像素宽": g.texel[0],
            "像素高": g.texel[1],
            **{key: p[key] for key in ("左", "右", "上", "下", "X 方法", "Y 方法")},
        },
    )
    remap(k, k)
    uv, fill = k.call("源裁剪")
    original, alpha = g.sample(uv)
    return uv, blend(g, fill, original, p["边缘颜色"]), g.choose(fill, alpha, p["边缘颜色阿尔法"])


def clip(g, p, alpha):
    low, high = p["剪切黑色"], p["剪切白色"]
    return g.clip(g.div(g.minus(alpha, low), g.maximum(0.00001, g.minus(high, low))))


def mask(g, p, name):
    if name not in p:
        return 0
    distance, _, length = p[name]
    active = g.op("GREATER_THAN", length, 1e-6)
    if g.t.bl_idname == "CompositorNodeTree":
        pixels = g.div(distance, g.texel[0])
    else:
        pixels = g.mul(distance, g.size[0] / g.extent[0])
    soft = p["内部蒙版柔和度" if name == "内部蒙版" else "外部蒙版柔软度"]
    alpha = g.feather(pixels, 0, g.maximum(1, soft))
    return g.mul(active, g.choose(p[name + "反转"], alpha, g.inv(alpha)))


class Composite(basic_color.Adjust):
    """Use the RGB under the adjustment layer as the keyer's sample source."""

    def __init__(self, t, kind, src, out):
        super().__init__(t, kind, src, out)
        coord = materials.node(t, "CompositorNodeImageCoordinates", 0)
        self.wire(src.outputs[0], coord.inputs[0])
        self._uv = coord.outputs["Normalized"]
        self._xy = None
        info = materials.node(t, "CompositorNodeImageInfo", 0)
        self.wire(src.outputs[0], info.inputs[0])
        self.size = tuple(self.parts(info.outputs["Dimensions"])[:2])
        self.texel = tuple(self.div(1, x) for x in self.size)

    def sample(self, uv, repeat=False):
        n = materials.node(self.t, "CompositorNodeMapUV", 0)
        if repeat:
            for side in ("Extension X", "Extension Y"):
                n.inputs[side].default_value = "Extend"
        self.wire(self.start.outputs[0], n.inputs["Image"])
        self.wire(self.combine(*self.parts(uv)[:2], 1), n.inputs["UV"])
        separate = self.make("SeparateColor", n.outputs[0])
        alpha = separate.outputs[3]
        return self.combine(*(self.div(ch, alpha) for ch in separate.outputs[:3])), alpha


def screen_matte(g, p, project, uv, color):
    """Single ring of neighbors shared by the screen and edge stages.
    One coherent source footprint also works when an image effect precedes us.
    """
    grow = p["屏幕收缩/扩展"]
    black, white = p["屏幕强制黑色"], p["屏幕强制白色"]
    pre, roll, soft = p["屏幕预模糊"], p["剪切回滚"], p["屏幕柔和度"]
    boundary, feather = p["边缘扩展"], p["边缘柔和度"]
    radius = reduce(g.maximum, (1, pre, g.abs(grow), black, white, roll, soft, g.abs(boundary), feather))

    def coverage(weight):
        return g.clip(g.div(weight, radius))

    dx, dy = (g.mul(radius, d) for d in g.texel[:2])
    neighbors = []
    for i in range(8):
        a = i * math.pi / 4
        offset = g.combine(g.mul(dx, math.cos(a)), g.mul(dy, math.sin(a)))
        pixel, _ = g.sample(g.vec("ADD", uv, offset), repeat=True)
        neighbors.append(pixel)
    average = g.scale(reduce(lambda x, y: g.vec("ADD", x, y), neighbors), 1 / 8)
    blurred = blend(g, g.mul(0.8, coverage(pre)), color, average)
    raw = g.inv(project.call("主像素", 像素=blurred)[0])
    inputs = {
        "原始遮罩": raw,
        "半径": radius,
        **{
            f"邻近 {i + 1}": g.inv(project.call(f"取样 {i + 1}", 像素=x)[0])
            for i, x in enumerate(neighbors)
        },
    }
    inputs.update(
        (name, p[name])
        for name in (
            "剪切黑色",
            "剪切白色",
            "剪切回滚",
            "屏幕收缩/扩展",
            "屏幕柔和度",
            "屏幕强制黑色",
            "屏幕强制白色",
            "边缘扩展",
            "边缘柔和度",
            "边缘硬度",
        )
    )
    k = Kernel(g, "Keylight · 屏幕遮罩", inputs)
    process_matte(k, k)
    matte, edge = k.call("屏幕遮罩和边缘")
    return blurred, raw, matte, edge


def process_matte(g, p):
    radius = p["半径"]

    def coverage(weight):
        return g.clip(g.div(weight, radius))

    grow = p["屏幕收缩/扩展"]
    black, white = p["屏幕强制黑色"], p["屏幕强制白色"]
    roll, soft = p["剪切回滚"], p["屏幕柔和度"]
    boundary, feather = p["边缘扩展"], p["边缘柔和度"]
    raw = p["原始遮罩"]
    samples = [p[f"邻近 {i + 1}"] for i in range(8)]
    low, high = reduce(g.minimum, samples), reduce(g.maximum, samples)
    maximum = g.maximum(high, raw)
    minimum = g.minimum(low, raw)
    extent = g.minus(maximum, minimum)
    average = g.mul(0.125, reduce(g.add, samples))
    restore = g.mul(coverage(roll), g.clip(g.mul(extent, 2)))
    result = g.choose(restore, clip(g, p, raw), raw)
    # Prefer the surrounding region for isolated dark/light specks.
    result = g.choose(
        g.mul(coverage(black), g.op("GREATER_THAN", low, 0.55)), result, g.maximum(result, low)
    )
    result = g.choose(
        g.mul(coverage(white), g.op("LESS_THAN", high, 0.45)), result, g.minimum(result, high)
    )
    result = g.choose(coverage(grow), result, g.maximum(result, clip(g, p, maximum)))
    result = g.choose(coverage(g.mul(grow, -1)), result, g.minimum(result, clip(g, p, minimum)))
    matte = g.choose(g.mul(0.8, coverage(soft)), result, clip(g, p, average))
    edge = g.mul(4, g.mul(matte, g.inv(matte)))
    edge = g.maximum(edge, g.mul(matte, extent))
    edge = g.choose(coverage(boundary), edge, g.maximum(edge, g.mul(maximum, extent)))
    edge = g.choose(coverage(g.mul(boundary, -1)), edge, g.mul(edge, minimum))
    edge = g.choose(coverage(feather), edge, g.mul(4, g.mul(average, g.inv(average))))
    edge = g.pow(g.clip(edge), g.pow(4, g.minus(0.5, p["边缘硬度"])))
    g.returns(遮罩=g.clip(matte), 边缘=edge)


def correct(g, p, color, edge=False):
    prefix = "边缘" if edge else ""

    def control(s):
        return p[prefix + s]

    intensity = brightness(g, color)
    gray = bw(g, intensity)
    saturated = blend(g, control("饱和度"), gray, color)
    contrast = g.maximum(0.001, g.add(1, control("对比度")))
    lift = g.add(g.mul(0.5, g.inv(contrast)), control("亮度"))
    new = g.vec("ADD", g.scale(saturated, contrast), bw(g, lift))
    # Primaries reduce excess. Complementaries increase the deficient channel.
    components = g.parts(new)
    target = control("抑制")
    balance = control("抑制平衡")
    amount = control("抑制数量")
    corrected = []
    for i, x in enumerate(components):
        a, b = components[(i + 1) % 3], components[(i + 2) % 3]
        limit = g.choose(balance, g.minimum(a, b), g.maximum(a, b))
        value = g.choose(g.test(target, i + 2), x, g.minimum(x, limit))
        value = g.choose(g.test(target, i + 5), value, g.maximum(x, limit))
        corrected.append(g.choose(amount, x, value))
    # A neutral balance applies no cast. Hue is a direction on the color wheel.
    hue = g.mul(control("平衡色相"), math.pi / 180)
    bias = g.combine(*(g.op("COSINE", g.minus(hue, angle * math.tau / 3)) for angle in range(3)))
    result = g.vec("ADD", g.combine(*corrected), g.scale(bias, g.mul(intensity, control("平衡饱和度"))))
    return blend(g, p["启用" + prefix + "颜色校正"], color, g.vec("MAXIMUM", result, ZERO))


def replace(g, p, prefix, src, prev, before, after):
    method = p[prefix + "替换方法"]
    color = p[prefix + "替换颜色"]
    soft = g.div(brightness(g, src), g.maximum(0.00001, brightness(g, color)))
    tint = g.scale(color, g.choose(g.test(method, 4), 1, soft))
    delta = g.minus(after, before)
    restore = g.scale(src, g.mul(g.test(method, 2), delta))
    add = g.scale(tint, g.mul(g.op("GREATER_THAN", method, 2.5), g.maximum(0, delta)))
    return g.vec("ADD", prev, g.vec("ADD", restore, add))


def status(g, raw, matte, filled, combined):
    level = g.choose(g.op("GREATER_THAN", combined, 0.00001), 0, 0.5)
    level = g.choose(g.op("GREATER_THAN", combined, 0.99999), level, 1)
    screen = bw(g, level)
    for a, b, tint in (
        (raw, matte, (0, 1, 0)),
        (matte, filled, (0, 0, 1)),
        (filled, combined, (0.35, 0, 0)),
    ):
        changed = g.op("GREATER_THAN", g.abs(g.minus(b, a)), 0.0001)
        screen = blend(g, changed, screen, tint)
    return screen


def build(g):
    p = controls(g)
    uv, source, alpha = crop(g, p)
    bias = blend(g, p["锁定两种偏差"], p["阿尔法偏差"], p["溢出偏差"])
    project = Kernel(
        g,
        "Keylight · 屏幕色分离",
        {
            "像素": source,
            "偏差": bias,
            "屏幕颜色": p["屏幕颜色"],
            "屏幕平衡": p["屏幕平衡"],
            "屏幕增益": p["屏幕增益"],
        },
    )
    screen = Screen(project, project, project["偏差"])
    project.returns(强度=screen.ratio(project["像素"]))
    blurred, raw, matte, edge = screen_matte(g, p, project, uv, source)
    source_alpha = p["来源阿尔法"]
    inside = g.maximum(mask(g, p, "内部蒙版"), g.mul(alpha, g.test(source_alpha, 2)))
    outside = mask(g, p, "外部蒙版")
    filled = g.maximum(inside, matte)
    combined = g.mul(g.inv(outside), filled)
    final_alpha = g.mul(combined, g.choose(g.test(source_alpha, 3), 1, alpha))

    amount = project.call("溢出抑制", 像素=blurred, 偏差=p["溢出偏差"])[0]
    clean = g.vec("MAXIMUM", ZERO, g.vec("SUBTRACT", source, g.scale(p["屏幕颜色"], amount)))
    # Replace color where processing has changed the original key. The
    # internal sum is premultiplied, shader colors are straight RGB.
    clean = replace(g, p, "", source, clean, raw, matte)
    clean = replace(g, p, "内部", source, clean, matte, filled)
    clean = g.scale(clean, g.div(1, g.maximum(filled, 0.00001)))
    clean = g.vec("MAXIMUM", clean, ZERO)

    def settings(src, prefix):
        return {
            "原色": src,
            "启用颜色校正": p["启用" + prefix + "颜色校正"],
            **{
                k: p[prefix + k]
                for k in (
                    "饱和度",
                    "对比度",
                    "亮度",
                    "抑制",
                    "抑制平衡",
                    "抑制数量",
                    "平衡色相",
                    "平衡饱和度",
                )
            },
        }

    grading = Kernel(g, "Keylight · 颜色校正", settings(clean, ""))
    grading.returns(颜色=correct(grading, grading, grading["原色"]))
    foreground = grading.call("前景颜色校正")[0]
    corrected = grading.call("源图像颜色校正", 原色=source)[0]
    boundary = grading.call("边缘颜色校正", **settings(foreground, "边缘"))[0]
    final = blend(g, edge, foreground, boundary)
    final = g.scale(final, g.choose(p["无预乘结果"], final_alpha, 1))
    result = Kernel(
        g,
        "Keylight · 视图",
        {
            "视图": p["视图"],
            "源图像": source,
            "已校正": corrected,
            "来源透明度": alpha,
            "原始遮罩": raw,
            "屏幕遮罩": matte,
            "边缘": edge,
            "内部": inside,
            "外部": outside,
            "填充": filled,
            "组合遮罩": combined,
            "最终透明度": final_alpha,
            "输出": final,
        },
    )
    views(result, *[result[name] for name in result.bindings])
    color, g.opacity = result.call("查看结果")
    return color


def views(
    g,
    view,
    source,
    corrected,
    alpha,
    raw,
    matte,
    edge,
    inside,
    outside,
    filled,
    combined,
    final_alpha,
    final,
):
    intermediate = g.test(view, 10)
    result = blend(g, intermediate, final, source)
    result = blend(g, g.test(view, 9), result, status(g, raw, matte, filled, combined))
    for index, value in ((8, final_alpha), (7, outside), (6, inside), (5, matte), (4, edge), (2, alpha)):
        result = blend(g, g.test(view, index), result, bw(g, value))
    result = blend(g, g.test(view, 3), result, corrected)
    result = blend(g, g.test(view, 1), result, source)
    classic = g.add(g.test(view, 1), g.test(view, 3))
    opacity = g.choose(classic, g.choose(g.op("GREATER_THAN", view, 9.5), 1, final_alpha), alpha)
    g.returns(颜色=result, 透明度=opacity)


def ordered(controls):
    """Keep each mask menu beside its own controls in the inspector."""
    menus = {}
    for key, ch in controls:
        if ch.label in {"内部蒙版", "外部蒙版"}:
            ch.section = ch.label
            menus[ch.label] = key, ch
            continue
        if ch.section in menus:
            yield menus.pop(ch.section)
        yield key, ch
