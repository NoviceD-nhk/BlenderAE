# SPDX-License-Identifier: GPL-3.0-or-later
"""Full-frame filters for the 5.3 scene compositor. Each effect has one input and one output."""

from . import materials
from .deform import Graph


class Comp(Graph):
    def __init__(self, t, src):
        super().__init__(t)
        self.left = src
        self.src = src.outputs[0]
        self.x = -280

    def stage(self, kind, source=None, y=80):
        node = materials.node(
            self.t,
            ("ShaderNode" if kind.startswith("Mix") or kind == "CombineXYZ" else "CompositorNode") + kind,
            self.x,
            y,
        )
        if source is not None:
            self.t.links.new(source, node.inputs[0])
        self.x += 222
        return node

    def param(self, n, index, title, default, lo=0, hi=1):
        socket = n.inputs[index]
        kind = "NodeSocketFloat"
        if socket.type in {"INT", "BOOLEAN", "RGBA"}:
            kind = {"INT": "NodeSocketInt", "BOOLEAN": "NodeSocketBool", "RGBA": "NodeSocketColor"}[
                socket.type
            ]
        if isinstance(default, tuple) and socket.type == "VECTOR":
            kind = "NodeSocketVector"
        if title not in self.left.outputs:
            p = self.t.interface.new_socket(name=title, in_out="INPUT", socket_type=kind)
            if kind == "NodeSocketVector":
                p.dimensions = len(socket.default_value)
                default = (*default, 0.0, 0.0)[: len(p.default_value)]
            if kind in {"NodeSocketFloat", "NodeSocketInt"}:
                p.min_value = lo
                p.max_value = hi
            p.default_value = default
        self.t.links.new(self.left.outputs[title], socket)
        return self.left.outputs[title]

    def mix(self, a, b, operation, amount=1, label=None):
        n = self.stage("Mix")
        n.data_type = "RGBA"
        n.blend_type = operation
        n.clamp_factor = False
        self.t.links.new(a, n.inputs[6])
        self.t.links.new(b, n.inputs[7])
        if label:
            self.param(n, 0, label, amount, 0, 2)
        else:
            n.inputs[0].default_value = amount
        return n.outputs[2]

    def blur(self, src, name="半径", amount=6, kind="Gaussian", y=80):
        n = self.stage("Blur", src, y)
        n.inputs["Type"].default_value = kind
        self.param(n, 1, name, amount, 0, 500)
        return n.outputs[0]

    def filter(self, src, mode, amount=0.68):
        n = self.stage("Filter", src)
        n.inputs["Type"].default_value = mode
        self.param(n, 1, "强度", amount)
        return n.outputs[0]

    def alpha(self, color, alpha):
        n = self.stage("SetAlpha", color)
        n.inputs["Type"].default_value = "Replace Alpha"
        self.t.links.new(alpha, n.inputs[1])
        return n.outputs[0]


def result(g, k):
    stage, p, src = g.stage, g.param, g.src
    link = g.t.links.new
    if k in {"BILATERAL", "SMART_BLUR"}:
        n = stage("Bilateralblur", src)
        link(src, n.inputs[1])
        p(n, 2, "半径", 5 if k == "BILATERAL" else 8, 0, 128)
        p(n, 3, "颜色阈值", 0.12 if k == "BILATERAL" else 0.055, 0, 10)
    elif k == "LENS_BLUR":
        iris = stage("BokehImage", None, -200)
        p(iris, 0, "光圈叶片", 6, 3, 24)
        p(iris, 2, "圆度", 0.26)
        n = stage("BokehBlur", src)
        link(iris.outputs[0], n.inputs[1])
        p(n, 2, "模糊半径", 8, 0, 500)
    elif k in {"BOX_BLUR", "LEGACY_BLUR"}:
        return g.blur(src, "模糊半径", 7, "Flat" if k == "BOX_BLUR" else "Fast Gaussian")
    elif k in {"CROSS", "INTERLACE"}:
        y = stage("Blur", src)
        p(y, 1, "纵向半径", (0, 7 if k == "CROSS" else 1, 0))
        if k == "INTERLACE":
            return y.outputs[0]
        x = stage("Blur", src, -230)
        p(x, 1, "横向半径", (7, 0, 0))
        return g.mix(x.outputs[0], y.outputs[0], "MIX", 0.5, "交叉混合")
    elif k == "CHANNEL_BLUR":
        sep = stage("SeparateColor", src)
        x = g.x
        values = []
        for i, (name, size) in enumerate(
            zip(("红色半径", "绿色半径", "蓝色半径", "透明度半径"), (11, 4, 0, 0))
        ):
            g.x = x
            b = g.blur(sep.outputs[i], name, size, y=390 - i * 300)
            values.append(stage("RGBToBW", b, 390 - i * 300).outputs[0])
        n = stage("CombineColor")
        for z, v in enumerate(values):
            link(v, n.inputs[z])
    elif k in {"RADIAL_BLUR", "FAST_RADIAL", "CC_RADIAL_BLUR", "DIRECTIONAL"}:
        n = stage("DBlur", src)
        p(n, "Samples", "采样", 6 if k == "FAST_RADIAL" else 12, 1, 64)
        if k == "DIRECTIONAL":
            p(n, "Amount", "距离", 0.045, 0, 3)
            p(n, "Direction", "角度（弧度）", 0.4, -6.29, 6.29)
        else:
            p(n, "Center", "中心", (0.5, 0.5, 0))
            p(n, "Rotation", "旋转（弧度）", 0 if k == "FAST_RADIAL" else 0.18, -6.29, 6.29)
            p(n, "Scale", "缩放", 1 if k == "RADIAL_BLUR" else 1.1, 0.001, 5)
    elif k == "SHARPEN":
        return g.filter(src, "Box Sharpen", 0.35)
    elif k == "UNSHARP":
        blurred = g.blur(src, "半径", 2.5)
        detail = g.mix(src, blurred, "SUBTRACT")
        return g.mix(src, detail, "ADD", 0.75, "数量")
    elif k == "UNPREMULT":
        n = stage("PremulKey", src)
        n.inputs["Type"].default_value = "To Straight"
    elif k in {"CORNER_PIN", "POWER_PIN"}:
        n = stage("CornerPin", src)
        n.inputs["Interpolation"].default_value = "Anisotropic" if k == "POWER_PIN" else "Bilinear"
        for i, name in enumerate(("左上", "右上", "左下", "右下"), 1):
            v = list(n.inputs[i].default_value)
            if i <= 2:
                v[0] += 0.1 if i == 1 else -0.1
            p(n, i, name, tuple(v))
    elif k == "KEYLIGHT":
        n = stage("Keying", src)
        p(n, 1, "屏幕颜色", (0.0, 1.0, 0.0, 1.0))
        p(n, 2, "预模糊", 1, 0, 128)
        p(n, 3, "屏幕平衡", 0.5)
        p(n, 4, "剪切黑色", 0.03)
        p(n, 5, "剪切白色", 0.97)
        p(n, 11, "遮罩扩张", 0, -256, 256)
        p(n, 12, "边缘羽化", 0, -256, 256)
        p(n, 14, "溢色抑制", 0.9)
    elif k in {"HARD_MATTE", "SOFT_MATTE", "KEY_CLEAN", "MINIMAX", "CHOKE", "CHOKE_SIMPLE"}:
        alpha = stage("SeparateColor", src).outputs[3]
        node = stage("DilateErode", alpha)
        node.inputs["Type"].default_value = (
            "Distance" if k in {"HARD_MATTE", "CHOKE_SIMPLE", "MINIMAX"} else "Feather"
        )
        p(node, 1, "扩张 / 收缩", 2 if k == "MINIMAX" else -1, -256, 256)
        edge = node.outputs[0]
        if k in {"SOFT_MATTE", "CHOKE", "KEY_CLEAN"}:
            edge = stage("RGBToBW", g.blur(edge, "柔化", 1.25 if k != "SOFT_MATTE" else 3)).outputs[0]
        if k in {"HARD_MATTE", "KEY_CLEAN"}:
            edge = g.op("ADD", g.op("MULTIPLY", edge, 1.45), -0.225, clamp=True)
            g.x += 460
        if k == "CHOKE":
            second = stage("DilateErode", edge)
            p(second, 1, "二次扩张", 1, -256, 256)
            edge = second.outputs[0]
        return g.alpha(src, edge)
    elif k == "DESPECKLE":
        n = stage("Despeckle", src)
        p(n, 1, "强度", 0.88)
        p(n, 2, "颜色阈值", 0.22)
        p(n, 3, "邻近阈值", 0.5)
    elif k == "DENOISE":
        n = stage("Denoise", src)
        return g.mix(src, n.outputs[0], "MIX", 0.8, "去噪强度")
    elif k in {"SHADOW", "RADIAL_SHADOW"}:
        alpha = stage("SeparateColor", src).outputs[3]
        black = stage("SetAlpha", None, -210)
        black.inputs["Type"].default_value = "Replace Alpha"
        p(black, 0, "阴影颜色", (0.005, 0.005, 0.01, 1))
        strength = p(black, 1, "不透明度", 0.68)
        link(g.op("MULTIPLY", alpha, strength), black.inputs[1])
        if k == "RADIAL_SHADOW":
            n = stage("DBlur", black.outputs[0])
            n.inputs["Samples"].default_value = 10
            p(n, 2, "光源", (0.5, 0.7, 0))
            p(n, 4, "扩散", 1.18, 0.01, 5)
        else:
            n = stage("Translate", black.outputs[0])
            p(n, 1, "水平位移", 10, -2000, 2000)
            p(n, 2, "垂直位移", -12, -2000, 2000)
        shadow = g.blur(n.outputs[0], "柔和度", 7)
        n = stage("AlphaOver", shadow)
        link(src, n.inputs[1])
    elif k == "BRUSH":
        n = stage("Kuwahara", src)
        n.inputs["Type"].default_value = "Anisotropic"
        p(n, 1, "笔触大小", 5, 0, 64)
        p(n, "Sharpness", "锐度", 0.45)
        p(n, "Eccentricity", "方向性", 0.7)
    elif k == "TOON":
        smooth = stage("Kuwahara", src)
        p(smooth, 1, "平滑", 3, 0, 32)
        n = stage("Posterize", smooth.outputs[0])
        p(n, 1, "色阶", 8, 2, 256)
        line = stage("Invert", g.filter(src, "Sobel"))
        return g.mix(n.outputs[0], line.outputs[0], "MULTIPLY", 0.75, "轮廓强度")
    elif k == "EDGES":
        return g.filter(src, "Sobel", 1)
    elif k in {"COLOR_EMBOSS", "EMBOSS"}:
        source = src if k == "COLOR_EMBOSS" else stage("RGBToBW", src).outputs[0]
        return g.filter(source, "Shadow")
    elif k == "SPACE":
        n = stage("ConvertColorSpace", src)
        n.from_color_space = "Linear Rec.709"
        n.to_color_space = "sRGB"
        return g.mix(src, n.outputs[0], "MIX", 1, "混合")
    else:
        raise ValueError("此合成效果未实现")
    return n.outputs[0]


def fill(t, src, out, kind):
    g = Comp(t, src)
    image = result(g, kind)
    t.links.new(image, out.inputs[0])
    out.location.x = max(n.location.x for n in t.nodes if n != out) + 250
