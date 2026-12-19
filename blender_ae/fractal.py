# SPDX-License-Identifier: GPL-3.0-or-later
"""Layer-space fractal noise. The pattern recipes are native approximations.

Use the undeformed source pixel grid, never a world-space texture or camera
coordinates. Evolution moves through the other dimensions of 4D Perlin noise.
"""

import math

import bpy

from . import layerfx, materials
from .deform import new_socket
from .shaderfx import Shader

FRACTALS = (
    "基本",
    "湍流平滑",
    "湍流基本",
    "湍流锐化",
    "动态",
    "动态渐进",
    "动态扭转",
    "最大值",
    "脏污",
    "涡旋",
    "岩石",
    "阴天",
    "地形",
    "辅助比例",
    "小凹凸",
    "字符串",
    "线程",
)
BLENDS = (
    "无",
    "正常",
    "相加",
    "相乘",
    "滤色",
    "叠加",
    "柔光",
    "强光",
    "颜色减淡",
    "颜色加深",
    "变暗",
    "变亮",
    "差值",
    "排除",
    "色相",
    "饱和度",
    "发光度",
)
MODES = (
    "ADD",
    "MULTIPLY",
    "SCREEN",
    "OVERLAY",
    "SOFT_LIGHT",
    "HARD_LIGHT",
    "DODGE",
    "BURN",
    "DARKEN",
    "LIGHTEN",
    "DIFFERENCE",
    "EXCLUSION",
    "HUE",
    "SATURATION",
    "VALUE",
)
SECTIONS = {
    **dict.fromkeys(
        ("旋转", "统一缩放", "缩放", "缩放宽度", "缩放高度", "偏移（湍流）", "透视位移"), "变换"
    ),
    **dict.fromkeys(("子影响", "子缩放", "子旋转", "子位移", "中心辅助比例"), "子设置"),
    **dict.fromkeys(("循环演化", "循环（旋转次数）", "随机植入"), "演化选项"),
}


def decorate(ch):
    ch.section = SECTIONS.get(ch.label, "")
    if ch.indexed and not ch.is_color:
        ch.indices = (0, 1)
        ch.step, ch.unit = 0.5, "px"
    elif ch.label in {"旋转", "子旋转", "演化"}:
        ch.step, ch.unit = 0.5, "°"
    elif ch.label in {"缩放", "缩放宽度", "缩放高度", "子缩放", "子影响", "不透明度"}:
        ch.step, ch.unit = 0.5, "%"
    elif ch.label in {"亮度", "对比度"}:
        ch.step = 0.5


def apply_blend(g, base, pattern, mode, alpha):
    # A greyscale layer still participates in the RGB and HSV blend modes.
    out = pattern
    for i, method in enumerate(MODES, 3):
        if method == "HARD_LIGHT":
            color = g.mix(1, pattern, base, "OVERLAY")
        else:
            color = g.mix(1, base, pattern, method)
        out = g.mix(g.test(mode, i), out, color)
    return g.mix(g.mul(alpha, g.inv(g.test(mode, 1))), base, out)


class Fractal(Shader):
    def point(self, name, x=0, y=0):
        port = new_socket(self.t, name, "NodeSocketVector")
        port.default_value = (x, y, 0)
        return self.start.outputs[name]

    def integer(self, name, value, lo, hi):
        port = new_socket(self.t, name, "NodeSocketInt")
        port.min_value, port.max_value, port.default_value = lo, hi, value
        return self.start.outputs[name]

    def rotate(self, coord, angle):
        n = self.make("VectorRotate")
        n.rotation_type = "Z_AXIS"
        self.wire(coord, n.inputs["Vector"])
        self.wire(self.mul(angle, math.pi / 180), n.inputs["Angle"])
        return n.outputs[0]

    def coordinates(self, width, height):
        p = self.parameter
        rotation = p("旋转", 0, -360000, 360000)
        uniform = self.checkbox("统一缩放", True)
        scale = p("缩放", {"NOISE": 100, "CLOUD": 360, "FINE": 12}[self.kind], 1, 10000)
        sx = self.choose(uniform, p("缩放宽度", 100, 1, 10000), scale)
        sy = self.choose(uniform, p("缩放高度", 100, 1, 10000), scale)
        size = self.combine(sx, sy, 1)
        center = (width * 0.5, height * 0.5, 0)
        offset = self.point("偏移（湍流）", *center[:2])
        perspective = self.checkbox("透视位移")
        pixels = self.vec("MULTIPLY_ADD", self.uv, (width, height, 0), (-center[0], -center[1], 0))
        shift = self.vec("MULTIPLY", self.vec("SUBTRACT", offset, center), (1, -1, 0))

        def transform(x):
            return self.vec("DIVIDE", self.rotate(x, rotation), size)

        coord = transform(self.vec("SUBTRACT", pixels, self.scale(shift, self.inv(perspective))))
        parallax = transform(self.scale(shift, perspective))
        return coord, parallax, size

    def evolution(self):
        turns = self.div(self.parameter("演化", 0, -3600000, 3600000), 360)
        loop = self.checkbox("循环演化")
        count = self.integer("循环（旋转次数）", 1, 1, 88)
        seed = self.integer("随机植入", 0, 0, 100000)
        # Reduce the angle before computing sin/cos to close the loop exactly,
        # including when the last sample lands on the first frame of a cycle.
        phase = self.mul(math.tau, self.frac(self.div(turns, count)))
        radius = self.mul(0.46, self.op("SQRT", count))
        z = self.mul(loop, self.mul(radius, self.minus(self.op("COSINE", phase), 1)))
        w = self.choose(loop, self.mul(turns, 1.9), self.mul(radius, self.sine(phase)))
        return self.add(z, self.add(0.317, self.mul(seed, 0.721))), self.add(w, 0.631)

    def interpolation(self, xy, mode, detail):
        # Lock block samples to cell centres. The continuous variants warp
        # the fractional cell coordinates before the Perlin interpolation.
        f = self.vec("FRACTION", xy)
        centered = self.vec("SUBTRACT", f, (0.5, 0.5, 0))
        cubic = self.vec("MULTIPLY", centered, self.vec("MULTIPLY", f, self.vec("SUBTRACT", (1, 1, 0), f)))
        strength = self.minus(self.mul(2, self.test(mode, 4)), self.test(mode, 2))
        continuous = self.vec("ADD", xy, self.scale(cubic, strength))
        # Sample the detail band on its finest resolvable lattice so a
        # high complexity block pattern keeps its smaller cells.
        grid = self.pow(2, self.minimum(8, detail))
        cell = self.vec("FLOOR", self.scale(xy, grid))
        blocks = self.scale(self.vec("ADD", cell, (0.5, 0.5, 0)), self.div(1, grid))
        return self.mix(self.test(mode, 1), continuous, blocks)

    def layers(self, coord, parallax, size, mode, kind):
        p = self.parameter
        complexity = p("复杂度", {"NOISE": 6, "FINE": 2, "CLOUD": 7}[self.kind], 1, 20)
        influence = self.mul(0.01, p("子影响", 70, 0.00001526, 10000))
        magnify = self.div(100, p("子缩放", 56, 10, 10000))
        sub_angle = p("子旋转", 0, -360000, 360000)
        sub_shift = self.vec("DIVIDE", self.vec("MULTIPLY", self.point("子位移"), (1, -1, 0)), size)
        center = self.checkbox("中心辅助比例")
        z, w = self.evolution()
        # Two frequency bands, each evaluated by Blender's native fractal
        # texture. The secondary band gets its own pivot, rotation and offset.
        # Use a smooth domain warp, avoiding four additional Perlin evaluations
        # per octave when an animatable distortion input is not in use.
        coord = self.vec(
            "MULTIPLY",
            coord,
            self.combine(
                self.choose(self.test(kind, 17), 1, 0.13), self.choose(self.test(kind, 9), 1, 0.07), 1
            ),
        )
        warp = self.add(self.mul(0.12, self.test(kind, 5)), self.mul(0.27, self.test(kind, 6)))
        warp = self.add(
            warp, self.add(self.mul(0.42, self.test(kind, 7)), self.mul(0.31, self.test(kind, 10)))
        )
        xy = self.vec("SINE", self.vec("ADD", self.scale(coord, 3.2), self.combine(w, z, 0)))
        x, y, _ = self.parts(xy)
        coord = self.vec("ADD", coord, self.scale(self.combine(y, self.mul(x, -1)), warp))

        def sample(pos, detail, label):
            local = self.interpolation(self.vec("SUBTRACT", pos, parallax), mode, detail)
            xyz = self.vec("ADD", local, self.combine(0.141, 0.721, z))
            n = self.make("TexNoise")
            n.label = label
            n.noise_dimensions = "4D"
            n.normalize = True
            self.wire(xyz, n.inputs["Vector"])
            self.wire(w, n.inputs["W"])
            self.wire(1, n.inputs["Scale"])
            self.wire(detail, n.inputs["Detail"])
            roughness = self.minimum(1, influence)
            roughness = self.mul(roughness, self.choose(self.op("GREATER_THAN", kind, 15.5), 1, 0.59))
            self.wire(roughness, n.inputs["Roughness"])
            self.wire(magnify, n.inputs["Lacunarity"])
            self.wire(0, n.inputs["Distortion"])
            return n.outputs["Fac"]

        reference = sample(coord, 0, "基础纹理")
        sub = self.scale(self.rotate(self.vec("SUBTRACT", coord, sub_shift), sub_angle), magnify)
        sub = self.vec("ADD", sub, self.scale((13.73, -4.29, 0), self.inv(center)))
        amount = self.minus(complexity, 1)
        detail = sample(sub, self.maximum(0, self.minus(amount, 1)), "子纹理")
        # Sum the amplitudes of the sub-octaves, with a separate limit at r=1.
        r = self.minimum(influence, 1)
        geometric = self.div(
            self.inv(self.pow(r, self.maximum(1, amount))), self.maximum(0.00001, self.inv(r))
        )
        weight = self.choose(self.op("GREATER_THAN", r, 0.9999), geometric, self.maximum(1, amount))
        weight = self.mul(self.mul(weight, self.clip(amount)), influence)
        mean = self.div(self.add(reference, self.mul(weight, detail)), self.add(1, weight))
        highest = self.maximum(reference, self.mul(self.clip(amount), detail))
        return self.style(kind, mean, reference, highest)

    def style(self, kind, mean, base, highest):
        # Perlin is normalised by Blender. Restore contrast before generating
        # ridges, strata and strings. Keep HDR values through the overflow stage.
        value = self.add(0.5, self.mul(2.1, self.minus(mean, 0.5)))
        ridge = self.abs(self.minus(self.mul(2, value), 1))
        bumps = self.abs(self.minus(mean, base))
        variants = {
            2: self.pow(ridge, 0.66),
            3: self.mul(1.85, ridge),
            4: self.mul(1.9, self.pow(ridge, 1.6)),
            6: self.add(value, self.mul(0.7, self.minus(base, 0.5))),
            7: self.inv(self.minimum(1, self.mul(1.6, ridge))),
            8: highest,
            10: self.add(0.5, self.mul(0.5, self.sine(self.mul(12, value)))),
            11: self.add(self.mul(0.63, ridge), self.mul(2.2, bumps)),
            12: self.pow(self.clip(value), 0.55),
            13: self.div(self.op("FLOOR", self.mul(9, value)), 8),
            14: self.add(0.5, self.mul(2, self.minus(mean, base))),
            15: self.mul(bumps, 4),
            16: self.exp_strands(value, 7.5),
            17: self.exp_strands(mean, 51),
        }
        out = value
        for i, style in variants.items():
            out = self.choose(self.test(kind, i), out, style)
        return out

    def exp_strands(self, v, frequency):
        return self.pow(self.abs(self.sine(self.mul(frequency, v))), 10)

    def evaluate(self, width, height):
        default = 12 if self.kind == "CLOUD" else 1
        kind = self.option("分形类型", default, FRACTALS)
        mode = self.option("杂色类型", 3, ("块", "线性", "柔和线性", "样条"))
        flip = self.checkbox("反转")
        contrast = self.mul(0.01, self.parameter("对比度", 100, 0, 10000))
        light = self.mul(0.01, self.parameter("亮度", 0, -10000, 10000))
        overflow = self.option("溢出", 4, ("剪切", "柔和固定", "反绕", "允许 HDR 结果"))
        pattern = self.layers(*self.coordinates(width, height), mode, kind)
        v = self.choose(flip, pattern, self.inv(pattern))
        v = self.add(self.add(0.5, light), self.mul(contrast, self.minus(v, 0.5)))
        soft = self.add(0.5, self.mul(0.5, self.op("TANH", self.mul(2, self.minus(v, 0.5)))))
        folded = self.inv(self.fract_abs(self.mul(0.5, v)))
        value = self.choose(self.test(overflow, 1), v, self.clip(v))
        value = self.choose(self.test(overflow, 2), value, soft)
        value = self.choose(self.test(overflow, 3), value, folded)
        alpha = self.mul(0.01, self.parameter("不透明度", 100, 0, 100))
        blend = self.option("混合模式", 2, BLENDS)
        return apply_blend(self, self.color, value, blend, alpha)


def build(obj, kind):
    t = bpy.data.node_groups.new(materials.LIBRARY[kind][1], "ShaderNodeTree")
    try:
        g = Fractal(t, kind)
        pixel = layerfx.pixel_size(obj)
        dim = obj.get("bae_size")
        if dim:
            w, h = [max(1, round(length / pixel)) for length in dim]
        else:
            scene = next(iter(obj.users_scene), bpy.context.scene)
            w, h = scene.render.resolution_x, scene.render.resolution_y
        t["bae_fractal"] = True
        g.finish(g.evaluate(w, h))
        return t
    except Exception:
        bpy.data.node_groups.remove(t)
        raise
