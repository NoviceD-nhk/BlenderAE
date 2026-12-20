# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared preview, sample boxes and selective blending for the three grain effects."""

from . import grain_samples as analysis
from . import photofx, references, timefx
from .basic_color import blend
from .kernel import Kernel
from .keylight import brightness, bw
from .projector import describe

MASK = "蒙版图层"
GREY = (127 / 255,) * 3
WHITE = (1.0, 1.0, 1.0)
OPTIONS = {
    "DENOISE": ("预览", "杂色样本", "混合遮罩", "最终输出"),
    "GRAIN": ("预览", "混合遮罩", "最终输出"),
    "MATCH_GRAIN": ("预览", "杂色样本", "补偿范例", "混合遮罩", "最终输出"),
}


def shown(n, name):
    if name.startswith("样本 ") and name.split()[-1].isdecimal():
        return (
            n.inputs["样本选择"].default_value == 2
            and int(name.split()[-1]) <= n.inputs["样本数量"].default_value
        )
    if name in {"红色强度", "绿色强度", "蓝色强度", "饱和度"} and n.inputs.get("单色"):
        return not n.inputs["单色"].default_value
    if name == "色度抑制":
        return n.inputs["模式"].default_value == 1
    if name in {"时间滤波数量", "运动敏感度"}:
        return n.inputs["启用"].default_value
    if name == "方框颜色":
        return n.inputs["显示方框"].default_value
    if name in {"匹配颜色", "匹配容差", "匹配柔和度", "反转匹配"}:
        return n.inputs["匹配颜色使用"].default_value > 2
    return True


def box(g, center, w, h):
    diff = g.vec("SUBTRACT", g.uv, center)
    px, py = g.parts(
        g.vec(
            "ABSOLUTE",
            g.vec("MULTIPLY", diff, g.pixel_scale if hasattr(g, "pixel_scale") else (*g.size, 0)),
        )
    )[:2]
    return g.maximum(g.minus(px, g.mul(w, 0.5)), g.minus(py, g.mul(h, 0.5)))


def line(g, d):
    return g.clip(g.minus(1.0, g.abs(d)))


class View:
    def __init__(self, g):
        self.g = g
        self.composite = g.t.bl_idname == "CompositorNodeTree"
        g.t["bae_grain_view"] = True
        options = OPTIONS[g.kind]
        self.mode = g.option("查看模式", 1, options)
        self.preview = g.test(self.mode, 1)
        self.show_mask = g.test(self.mode, len(options) - 1)
        center = photofx.to_uv(g, photofx.point(g, "中心"))
        w = timefx.integer(g, "宽度", 200, 50, 1024)
        h = timefx.integer(g, "高度", 200, 50, 1024)
        show = g.checkbox("显示方框", True)
        self.color = g.parameter("方框颜色", WHITE)
        d = box(g, center, w, h)
        self.border = g.mul(line(g, d), show)
        self.inside = g.op("LESS_THAN", d, 0)
        describe(g, ("中心", "宽度", "高度", "显示方框", "方框颜色"), section="预览区域")
        describe(g, ("宽度", "高度"), "px")
        self.samples = None

    def sampling(self, ref=None, alpha=None):
        g = self.g
        if not self.composite:
            g.t["bae_local_data"] = "GRAIN_STATS"
            timefx.integer(g, "源帧", 0, 0, 100000)
        number = timefx.integer(g, "样本数量", 8, 1, analysis.COUNT)
        size = timefx.integer(g, "样本大小", 24, 16, 256)
        frame = g.parameter("采样框颜色", WHITE)
        manual = g.test(g.option("样本选择", 1, ("自动", "手动")), 2)
        describe(g, ("源帧", "样本数量", "样本大小", "采样框颜色", "样本选择"), section="采样")
        describe(g, "样本大小", "px")

        def coord(prefix, i):
            n = g.make("CombineXYZ", 0.5, 0.5, 0)
            n.name = prefix + str(i)
            n.label = ("取样 " if prefix == analysis.AUTO else "补偿 ") + str(i + 1)
            return n.outputs[0]

        regions = []
        marks = []
        dest = []
        for i in range(analysis.COUNT):
            name = f"样本 {i + 1}"
            pos = photofx.to_uv(g, photofx.point(g, name))
            describe(g, name, section="杂色样本点")
            auto = g.initial_point(name, i) if self.composite else coord(analysis.AUTO, i)
            center = blend(g, manual, auto, pos)
            enabled = g.op("GREATER_THAN", number, i + 0.5)
            d = box(g, center, size, size)
            marks.append(g.mul(enabled, line(g, d)))
            if self.composite:
                regions.append(g.mul(enabled, g.op("LESS_THAN", d, 0)))
            if ref is not None:
                dest.append(g.mul(enabled, line(g, box(g, coord(analysis.COMP, i), size, size))))
        from functools import reduce

        stroke = reduce(g.maximum, marks)
        selected = g.test(self.mode, 2)
        self.sample_alpha = g.opacity
        image = g.color
        if ref is not None:
            image = blend(g, selected, g.color, ref)
            self.sample_alpha = g.choose(selected, g.opacity, alpha)
            stroke = g.choose(selected, reduce(g.maximum, dest), stroke)
            selected = g.maximum(selected, g.test(self.mode, 3))
        self.samples = (selected, blend(g, stroke, image, frame))

        if self.composite:
            return g.measure(reduce(g.maximum, regions), manual)

        def sigma(name, label):
            n = g.make("RGB")
            n.name = name
            n.label = label
            n.outputs[0].default_value = (0.0, 0.0, 0.0, 1.0)
            return n.outputs[0]

        src = sigma(analysis.SIGMA, "杂色测量")
        if ref is None:
            return src
        dst = sigma(analysis.DEST, "已有杂色")
        n = g.make("Value")
        n.name = analysis.CORR
        n.label = "通道相关度"
        n.outputs[0].default_value = 0.0
        return src, dst, n.outputs[0]

    def output(self, result):
        g = self.g
        amount = g.mul(0.01, g.parameter("与原始图像混合", 0, 0, 100))
        rule = g.option("结合匹配和蒙版使用", 1, ("相乘", "滤色"))
        radius = g.parameter("模糊遮罩", 0, 0, 100)
        describe(g, ("与原始图像混合", "结合匹配和蒙版使用", "模糊遮罩"), section="与原始图像混合")
        describe(g, "与原始图像混合", "%")
        describe(g, "模糊遮罩", "px")
        mode = g.option(
            "匹配颜色使用",
            3,
            ("关闭", "—", "RGB", "色相", "色度", "明亮度", "红色通道", "绿色通道", "蓝色通道"),
        )
        key = g.parameter("匹配颜色", GREY)
        tolerance = g.parameter("匹配容差", 0.1)
        feather = g.parameter("匹配柔和度", 0.1)
        invert = g.checkbox("反转匹配")
        describe(g, ("匹配颜色使用", "匹配颜色", "匹配容差", "匹配柔和度", "反转匹配"), section="颜色匹配")
        channel = g.option("蒙版模式", 1, ("强度", "Alpha", "反转强度", "反转 Alpha"))
        fit = g.test(g.option("如果蒙版大小不同", 1, ("居中", "伸缩以适合")), 2)
        describe(g, ("蒙版模式", "如果蒙版大小不同"), section=MASK)

        def target(uv):
            return references.reference(g, MASK, uv, stretch=fit, optional=True)

        mask, a = target(g.uv)
        slot = g.t[references.SLOTS].split("|").index(MASK)
        valid = references.presence(g, slot)
        function = Kernel(
            g,
            "颗粒 · 混合遮罩",
            {
                "图层": g.color,
                "蒙版": mask,
                "遮罩": a,
                "启用": valid,
                "颜色": key,
                "匹配模式": mode,
                "容差": tolerance,
                "柔和度": feather,
                "反转": invert,
                "蒙版模式": channel,
                "混合": rule,
            },
        )
        matte(function)
        center = function.call("原始遮罩")[0]
        total = g.mul(center, 2)
        for i, (dx, dy) in enumerate(((1, 0), (0, 1), (-1, 0), (0, -1))):
            uv = g.offset(g.mul(radius, dx * 0.55), g.mul(radius, dy * 0.55))
            rgb, _ = g.sample(uv, repeat=True)
            mask, a = target(uv)
            sample = function.call("遮罩羽化 " + str(i + 1), 图层=rgb, 蒙版=mask, 遮罩=a)[0]
            total = g.add(total, sample)
        white = g.choose(g.clip(radius), center, g.div(total, 6.0))
        applied = blend(g, g.mul(amount, white), result, g.color)
        display = blend(g, self.inside, g.color, applied)
        display = blend(g, self.border, display, self.color)
        rgb = blend(g, self.preview, applied, display)
        if self.samples:
            active, sample = self.samples
            rgb = blend(g, active, rgb, sample)
            g.opacity = g.choose(active, g.opacity, self.sample_alpha)
        g.opacity = g.choose(self.show_mask, g.opacity, 1.0)
        return blend(g, self.show_mask, rgb, bw(g, white))


def matte(g):
    src, key = g["图层"], g["颜色"]
    mode = g["匹配模式"]
    h, s, v = g.split_color(src, "HSV")
    h2, s2, v2 = g.split_color(key, "HSV")
    dh = g.abs(g.minus(h, h2))
    rgb = g.vec("ABSOLUTE", g.vec("SUBTRACT", src, key))
    distance = g.mul(g.vec("LENGTH", rgb), 1 / 3**0.5)
    for choice, d in enumerate(
        (g.mul(2, g.minimum(dh, g.inv(dh))), g.abs(g.minus(s, s2)), g.abs(g.minus(v, v2)), *g.parts(rgb)), 4
    ):
        distance = g.choose(g.test(mode, choice), distance, d)
    fade = g.clip(g.div(g.minus(distance, g["容差"]), g.maximum(0.00001, g["柔和度"])))
    match = g.choose(g["反转"], g.inv(fade), fade)
    channel = g["蒙版模式"]
    intensity = g.mul(g["遮罩"], brightness(g, g["蒙版"]))
    mask = g.choose(g.add(g.test(channel, 2), g.test(channel, 4)), intensity, g["遮罩"])
    mask = g.choose(g.op("GREATER_THAN", channel, 2.5), mask, g.inv(mask))
    valid = g["启用"]
    white = g.choose(g.test(g["混合"], 2), g.mul(mask, match), g.inv(g.mul(g.inv(mask), g.inv(match))))
    white = g.choose(valid, match, white)
    off = g.choose(valid, 1.0, mask)
    g.returns(保留原图=g.clip(g.choose(g.op("GREATER_THAN", mode, 2.5), off, white)))
