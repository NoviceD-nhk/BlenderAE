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
        # Keep the three coarsest bands separate. Snapping a whole fBm on
        # its finest lattice loses the large blocks. Averaging first also
        # removes the thin contours used by strings and dynamic noise.
        warp = self.add(self.mul(0.12, self.test(kind, 5)), self.mul(0.26, self.test(kind, 6)))
        warp = self.add(
            warp, self.add(self.mul(0.17, self.test(kind, 7)), self.mul(0.31, self.test(kind, 10)))
        )
        xy = self.vec("SINE", self.vec("ADD", self.scale(coord, 3.2), self.combine(w, z, 0)))
        x, y, _ = self.parts(xy)
        coord = self.vec("ADD", coord, self.scale(self.combine(y, self.mul(x, -1)), warp))
        coord = self.vec("MULTIPLY", coord, self.combine(1, self.choose(self.test(kind, 9), 1, 0.1), 1))
        roughness = self.minimum(1, influence)
        shift = self.scale((13.73, -4.29, 0), self.inv(center))

        def octave(pos, level, label, detail=0):
            local = self.interpolation(self.vec("SUBTRACT", pos, parallax), mode, detail)
            xyz = self.vec("ADD", local, self.combine(0.141, 0.721, self.add(z, level * 3.12)))
            n = self.make("TexNoise")
            n.label = label
            n.noise_dimensions = "4D"
            n.normalize = True
            self.wire(xyz, n.inputs["Vector"])
            self.wire(w, n.inputs["W"])
            self.wire(1, n.inputs["Scale"])
            self.wire(detail, n.inputs["Detail"])
            self.wire(roughness, n.inputs["Roughness"])
            self.wire(magnify, n.inputs["Lacunarity"])
            self.wire(0, n.inputs["Distortion"])
            return n.outputs["Fac"]

        def advance(pos):
            sub = self.rotate(self.vec("SUBTRACT", pos, sub_shift), sub_angle)
            return self.vec("ADD", self.scale(sub, magnify), shift)

        base = octave(coord, 0, "基础纹理")
        sub1 = advance(coord)
        second = octave(sub1, 1, "子纹理 · 1")
        sub2 = advance(sub1)
        third = octave(sub2, 2, "子纹理 · 2")
        tail = octave(advance(sub2), 3, "细节纹理", self.maximum(0, self.minus(complexity, 4)))
        # A fractional complexity changes the amplitude of the last band.
        # Sum the remaining amplitudes with the r=1 limit of the series.
        weights = [1]
        for i in (1, 2, 3):
            weights.append(self.mul(self.pow(influence, i), self.clip(self.minus(complexity, i))))
        r = roughness
        count = self.maximum(1, self.minus(complexity, 3))
        geometric = self.div(self.inv(self.pow(r, count)), self.maximum(0.00001, self.inv(r)))
        weights[3] = self.mul(weights[3], self.choose(self.op("GREATER_THAN", r, 0.9999), geometric, count))
        values = (base, second, third, tail)
        total = 1
        for a in weights[1:]:
            total = self.add(total, a)

        def average(channels):
            output = channels[0]
            for v, m in zip(channels[1:], weights[1:]):
                output = self.add(output, self.mul(m, v))
            return self.div(output, total)

        mean = average(values)
        edges = [self.abs(self.minus(v, 0.5)) for v in values]
        highest = base
        for i, v in enumerate(values[1:], 1):
            f = self.minimum(1, self.mul(1.8, weights[i]))
            highest = self.maximum(highest, self.choose(f, base, v))
        return self.style(kind, mean, base, highest, edges, average(edges), second, weights[1])

    def style(self, kind, mean, base, highest, edges, absolute, second, weight):
        # Noise textures are normalized. Restore contrast before mapping
        # types, and keep unclamped values until the overflow stage.
        value = self.add(0.5, self.mul(3.25, self.minus(mean, 0.5)))
        ridge = self.abs(self.minus(self.mul(2, value), 1))
        bumps = self.abs(self.minus(mean, base))
        # Dynamic noise forms moving cell walls. A second contour, weighted
        # by the influence of the first child, branches off the parent.
        coarse = self.abs(self.minus(self.add(self.mul(0.67, base), self.mul(0.33, mean)), 0.5))
        branch = self.abs(self.minus(self.add(self.mul(0.74, second), self.mul(0.26, mean)), 0.5))
        wall = self.minimum(
            coarse,
            self.add(self.mul(1.42, branch), self.mul(0.22, self.inv(self.clip(self.mul(weight, 1.45))))),
        )
        cells = self.inv(self.op("EXPONENT", self.mul(-19, wall)))
        cells = self.add(self.mul(cells, 0.73), self.mul(mean, 0.27))
        trace = self.add(self.mul(base, 0.82), self.add(self.mul(second, 0.13), self.mul(mean, 0.05)))
        # Keep a continuous bright filament at the parent contour and
        # scatter finer flecks to its sides instead of breaking the line.
        d = self.abs(self.sine(self.mul(18, self.minus(trace, 0.5))))
        core = self.op("EXPONENT", self.mul(-12, d))
        specks = self.clip(self.mul(8.1, edges[3]))
        halo = self.mul(self.op("EXPONENT", self.mul(-3.8, d)), self.add(0.37, self.mul(0.9, specks)))
        filament = self.add(core, halo)
        strands = self.strands(self.abs(self.minus(mean, 0.5)), edges[2], 48, 12)
        turbulence = self.add(self.mul(3.55, absolute), self.mul(0.29, ridge))
        variants = {
            2: self.pow(turbulence, 0.84),
            3: turbulence,
            4: self.mul(1.65, self.pow(turbulence, 1.48)),
            5: cells,
            6: self.add(cells, self.mul(0.78, self.minus(base, 0.5))),
            7: self.add(value, self.mul(0.28, self.minus(cells, 0.5))),
            8: self.add(0.5, self.mul(2.2, self.minus(highest, 0.5))),
            10: self.add(0.5, self.mul(0.30, self.sine(self.mul(8, value)))),
            11: self.add(self.mul(0.68, ridge), self.mul(2.55, bumps)),
            12: self.pow(self.clip(value), 0.55),
            13: self.div(self.op("FLOOR", self.mul(9, value)), 8),
            14: self.add(0.5, self.mul(4.4, self.minus(mean, base))),
            15: self.mul(bumps, 4),
            16: filament,
            17: strands,
        }
        out = value
        for i, style in variants.items():
            out = self.choose(self.test(kind, i), out, style)
        return out

    def strands(self, distance, grit, frequency, falloff):
        line = self.abs(self.sine(self.mul(frequency, distance)))
        power = self.mul(self.add(falloff, self.mul(grit, 26)), line)
        return self.mul(self.op("EXPONENT", self.mul(-1, power)), self.add(1, self.mul(grit, 7)))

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
