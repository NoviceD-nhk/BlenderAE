# SPDX-License-Identifier: GPL-3.0-or-later
"""Spherical filters, projections and colour fields in layer coordinates."""

import math

from . import channels
from . import projector as pr
from .effect_time import seconds
from .filter_loop import Loop
from .kernel import Kernel
from .timefx import integer

HALF = (0.5, 0.5, 0)


class SphereMap:
    """Remove the stereo layout before projection, restore the same eye at lookup."""

    def __init__(self, g):
        self.g = g
        mode = g.option("帧布局", 1, ("单眼", "立体 · 上下", "立体 · 并排"))
        h = g.parameter("水平视场", 360, 1, 360)
        v = g.parameter("垂直视场", 180, 1, 180)
        pr.describe(g, "帧布局", section="画面")
        pr.describe(g, ("水平视场", "垂直视场"), "°", "画面")
        is_filter = g.kind in {"VR_BLUR", "VR_SHARPEN", "VR_DENOISE", "VR_GLOW"}
        if is_filter:
            g = Kernel(g, "全景画面", {"坐标": g.uv, "帧布局": mode, "水平视场": h, "垂直视场": v})
            self.g = g
            g._uv = g["坐标"]
            mode, h, v = g["帧布局"], g["水平视场"], g["垂直视场"]
        self.spans = g.combine(g.div(h, 360), g.div(v, 180), 1)
        sx, sy = g.test(mode, 3), g.test(mode, 2)
        self.size = g.combine(g.add(1, sx), g.add(1, sy), 1)
        double = g.vec("MULTIPLY", g.uv, self.size)
        self.eye = g.vec("FLOOR", double)
        self.local = g.vec("FRACTION", double)
        self.radius = g.mul(g.div(h, g.size[0]), g.mul(pr.RAD, g.add(1, sx)))
        if is_filter:
            k = Kernel(g, "全景方向", {"坐标": self.local, "视场": self.spans})
            uv = k.vec("MULTIPLY_ADD", k.vec("SUBTRACT", k["坐标"], HALF), k["视场"], HALF)
            k.returns(方向=pr.sphere(k, uv))
            g.returns(方向=k.call("经纬度转方向")[0], 弧度=self.radius, 视场=self.spans, 布局=self.size, 眼位=self.eye)
            self.normal, self.radius, self.spans, self.size, self.eye = g.call("全景画面与视场")
            self.g = g.parent
            return
        self.normal = self.direction(self.local)
        ex, ey, _ = g.parts(self.eye)
        self.index = g.add(g.mul(sx, g.minus(ex, 0.5)), g.mul(sy, g.minus(0.5, ey)))
        self.aspect = g.mul(g.size[0] / g.size[1], g.div(g.add(1, sy), g.add(1, sx)))

    def direction(self, local):
        g = self.g
        return pr.sphere(g, g.vec("MULTIPLY_ADD", g.vec("SUBTRACT", local, HALF), self.spans, HALF))

    def point(self, name, x, y):
        g = self.g
        from .photofx import point, to_uv

        loc = point(g, name, x * g.extent[0], y * g.extent[1])
        return self.direction(to_uv(g, loc))

    def coord(self, direction):
        g = self.g
        uv = pr.lonlat(g, direction)
        return g.vec("ADD", g.vec("DIVIDE", g.vec("SUBTRACT", uv, HALF), self.spans), HALF)

    @staticmethod
    def eye_uv(g, uv, size, eye):
        px = g.vec("MULTIPLY", size, (g.texel[0] * 0.5, g.texel[1] * 0.5, 0))
        # Avoid pulling a colour from the other eye across their shared edge.
        c = g.vec("MINIMUM", g.vec("SUBTRACT", (1, 1, 0), px), g.vec("MAXIMUM", uv, px))
        return g.vec("DIVIDE", g.vec("ADD", c, eye), size)

    def sample_uv(self, uv):
        g = self.g
        color, a = g.sample(self.eye_uv(g, uv, self.size, self.eye))
        return color, g.mul(a, pr.inside(g, uv))

    def sample(self, normal):
        return self.sample_uv(self.coord(normal))

    def directions(self, count, radius):
        # Keep all products before the selector. Recomputing the angles
        # inside the repeat zone changes rounding at the stereo seam.
        table = Kernel(self.g, "球面采样表", {"方向": self.normal, "弧度": self.radius, "半径": radius})
        r = table.minimum(table.mul(table["弧度"], table["半径"]), 1.5)
        east = table.vec("NORMALIZE", table.vec("CROSS_PRODUCT", (0, 1, 0), table["方向"]))
        north = table.vec("CROSS_PRODUCT", table["方向"], east)
        axes = {"中心": table["方向"], "水平": east, "竖直": north, "角度": r}
        pack = table.t.nodes.new("NodeCombineBundle")
        pack.label = "球面坐标系"
        k = Kernel(table, "球面偏移", {"坐标系": pack.outputs[0], "偏移": (0, 0, 0)})
        basis = k.t.nodes.new("NodeSeparateBundle")
        basis.label = "球面坐标系"
        for label, value in axes.items():
            kind = "FLOAT" if value.type == "VALUE" else value.type
            pack.bundle_items.new(kind, label)
            basis.bundle_items.new(kind, label)
            table.wire(value, pack.inputs[label])
        k.wire(k["坐标系"], basis.inputs[0])
        x, y, distance = k.parts(k["偏移"])
        center, horizontal, vertical, angle = basis.outputs[:4]
        delta = k.vec("ADD", k.scale(horizontal, x), k.scale(vertical, y))
        v = k.mul(angle, distance)
        k.returns(方向=k.vec("ADD", k.scale(center, k.op("COSINE", v)), k.scale(delta, k.sine(v))))
        directions = {}
        for i in range(1, count + 1):
            angle = i * 2.39996323
            point = (math.cos(angle), math.sin(angle), math.sqrt((i - 0.5) / count))
            name = f"方向 {i:02d}"
            result = k.call(name, 偏移=point)[0]
            result.node.hide = True
            directions[name] = result
        table.returns(**directions)
        return table.call("球面采样方向")

    def project(self, direction):
        k = Kernel(self.g, "球面投影", {
            "方向": direction, "视场": self.spans, "布局": self.size, "眼位": self.eye,
        })
        direction = Kernel(k, "经纬度", {"方向": k["方向"]})
        direction.returns(经纬度=pr.lonlat(direction, direction["方向"]))
        lonlat = direction.call("方向转经纬度")[0]
        uv = k.vec("ADD", k.vec("DIVIDE", k.vec("SUBTRACT", lonlat, HALF), k["视场"]), HALF)
        k.returns(坐标=self.eye_uv(k, uv, k["布局"], k["眼位"]), 范围=pr.inside(k, uv))
        coord, inside = k.call("投影与接缝")
        color, alpha = self.g.sample(coord)
        return color, self.g.mul(alpha, inside)

    def filter(self):
        g = self.g
        kind = g.kind
        if kind == "VR_SHARPEN":
            r = 1.5
            sharp = g.mul(0.01, g.parameter("锐化量", 35, 0, 1000))
            pr.describe(g, "锐化量", "%")
        elif kind == "VR_DENOISE":
            r = g.parameter("半径", 2, 0, 80)
            threshold = g.parameter("杂色级别", 0.12, 0.0001, 1)
            noise = g.option("杂色类型", 1, ("颜色和亮度", "仅亮度", "仅颜色"))
        elif kind == "VR_GLOW":
            r = g.parameter("发光半径", 12, 0, 2000)
            threshold = channels.opacity(g, "发光阈值", 60)
            intensity = g.parameter("发光强度", 1, 0, 25)
        else:
            r = g.parameter("模糊度", 5, 0, 2000)
        count = 12 if kind != "VR_SHARPEN" else 6
        directions = self.directions(count, r)

        def contribution(c, a):
            weight = None
            if kind == "VR_DENOISE":
                d = g.vec("DISTANCE", c, g.color)
                weight = g.div(1, g.add(1, g.pow(g.div(d, threshold), 2)))
            elif kind == "VR_GLOW":
                c = g.scale(c, g.feather(channels.gray(g, c), threshold, 0.15))
            return c, a, weight

        loop = Loop(g, count)
        first = contribution(g.color, g.opacity)
        c, a, weight = contribution(*self.project(loop.vector(directions)))
        color, alpha = loop.average(c, a, weight=weight, first=first)
        if kind == "VR_DENOISE":
            l1 = channels.gray(g, color)
            diff = channels.rgb(g, g.minus(l1, g.gray))
            return channels.pick(
                g, noise, (color, g.vec("ADD", g.color, diff), g.vec("SUBTRACT", color, diff)), True
            )
        if kind == "VR_GLOW":
            lit = g.scale(color, g.mul(intensity, alpha))
            g.opacity = g.maximum(g.opacity, g.clip(channels.gray(g, lit)))
            return g.vec("ADD", g.color, lit)
        if kind == "VR_SHARPEN":
            return pr.vector_mix(g, g.mul(-1, sharp), g.color, color)
        g.opacity = alpha
        return color

    def blend(self, color):
        g = self.g
        amount = channels.opacity(g, "不透明度", 100)
        blend = g.option("混合模式", 1, tuple(k for k, v in channels.MIXES))
        return g.mix(amount, g.color, channels.blend(g, blend, g.color, color))

    def gradients(self):
        g = self.g
        count = integer(g, "点数", 4, 2, 8)
        power = g.parameter("渐变强度", 2, 0.01, 20)
        blend = g.parameter("渐变混合", 0.72, 0.001, 1)
        colors = (
            (0.038, 0.063, 0.28),
            (0.1, 0.49, 0.72),
            (0.93, 0.26, 0.21),
            (0.98, 0.7, 0.21),
            (0.05, 0.68, 0.33),
            (0.27, 0.09, 0.42),
            (0.67, 0.14, 0.45),
            (0.67, 0.81, 0.97),
        )
        points = (
            (-0.3, 0.22),
            (-0.18, -0.24),
            (0.25, 0.1),
            (0.03, 0.26),
            (-0.48, 0.1),
            (0.26, -0.22),
            (0.44, -0.35),
            (0.02, -0.08),
        )
        total = 0
        result = (0, 0, 0)
        for i, ((x, y), swatch) in enumerate(zip(points, colors), 1):
            point = self.point("点 " + str(i), x, y)
            color = g.parameter("颜色 " + str(i), swatch)
            pr.describe(g, ("点 " + str(i), "颜色 " + str(i)), section="渐变点 " + str(i))
            dist = g.mul(0.5, g.inv(g.clip(g.mul(0.5, g.add(1, g.vec("DOT_PRODUCT", point, self.normal))))))
            weight = g.pow(g.maximum(0.005, dist), g.mul(-1, g.minimum(8, g.div(power, blend))))
            w = g.mul(weight, g.op("GREATER_THAN", count, i - 0.5))
            total = g.add(total, w)
            result = g.vec("ADD", result, g.scale(color, w))
        return self.blend(g.scale(result, g.div(1, g.maximum(total, 1.0e-8))))

    def noise(self):
        g = self.g
        kind = g.option("分形类型", 1, ("基本", "柔和线性", "动态", "漩涡", "岩石", "湍流"))
        contrast = g.mul(0.01, g.parameter("对比度", 120, 0, 2000))
        brightness = g.mul(0.01, g.parameter("亮度", 0, -100, 100))
        invert = g.checkbox("反转")
        detail = g.parameter("复杂度", 5, 0, 15)
        phase = g.mul(1 / 360, g.parameter("演化", 0, -1e6, 1e6))
        scale = g.div(440, g.parameter("缩放", 100, 0.1, 1e5))
        spin = pr.angles(g)
        rough = g.mul(0.01, g.parameter("子影响", 55, 0, 100))
        speed = g.parameter("随机速度", 0, -100, 100)
        pr.describe(g, ("对比度", "亮度", "子影响", "缩放"), "%")
        point = pr.rotate(g, self.normal, spin)
        q = g.noise(
            point, scale, detail, rough, g.add(phase, g.mul(speed, seconds(g))), g.mul(3, g.test(kind, 4))
        )
        v = channels.pick(
            g,
            kind,
            (q, g.pow(q, 1.6), g.fract_abs(q), q, g.pow(g.fract_abs(q), 0.5), g.fract_abs(g.mul(3, q))),
        )
        v = g.clip(g.add(g.add(0.5, brightness), g.mul(g.minus(v, 0.5), contrast)))
        return self.blend(channels.rgb(g, g.choose(invert, v, g.inv(v))))

    def spectrum(self):
        g = self.g
        poi = self.point("兴趣点", 0, 0)
        amount = [
            g.parameter(label, v, -180, 180)
            for label, v in zip(("红色色差", "绿色色差", "蓝色色差"), (-1, 0, 1))
        ]
        dist = g.mul(g.parameter("衰减距离", 75, 0.01, 180), pr.RAD)
        pr.describe(g, ("红色色差", "绿色色差", "蓝色色差", "衰减距离"), "°")
        inverse = g.checkbox("反转衰减")
        dot = g.vec("DOT_PRODUCT", self.normal, poi)
        factor = g.clip(g.div(g.op("ARCCOSINE", g.minimum(1, g.maximum(-1, dot))), dist))
        factor = g.choose(inverse, factor, g.inv(factor))
        tangent = g.vec("NORMALIZE", g.vec("SUBTRACT", poi, g.scale(self.normal, dot)))
        rgb = []
        for i, v in enumerate(amount):
            theta = g.mul(g.mul(pr.RAD, v), factor)
            d = g.vec("ADD", g.scale(self.normal, g.op("COSINE", theta)), g.scale(tangent, g.sine(theta)))
            c, _ = self.sample(d)
            rgb.append(g.parts(c)[i])
        return g.combine(*rgb)

    def glitch(self):
        g = self.g
        point = self.point("兴趣点", 0, 0)
        focus = channels.opacity(g, "兴趣点缩放", 100)
        amount = channels.opacity(g, "主振幅", 35)
        scale = g.parameter("区块大小", 18, 1, 1000)
        distort = g.parameter("扭曲", 0.5, 0, 4)
        speed = g.parameter("速度", 7, 0, 120)
        seed = g.parameter("随机种子", 0, -1000, 1000)
        noise = channels.opacity(g, "杂色量", 8)
        phase = g.add(seed, g.op("FLOOR", g.mul(seconds(g), speed)))
        cube = g.vec("FLOOR", g.scale(self.normal, scale))
        v = g.parts(self.normal)[1]
        stripe = g.combine(0, g.op("FLOOR", g.mul(v, g.mul(2, scale))), 0)
        n = g.white(cube, phase)
        band = g.minus(g.white(stripe, phase), 0.5)
        distance = g.vec("DISTANCE", point, self.normal)
        active = g.mul(amount, g.clip(g.mul(2, g.minus(g.mul(2, focus), g.mul(0.5, distance)))))
        offset = g.mul(g.mul(active, distort), g.add(band, g.mul(2, g.minus(n, 0.5))))
        color, g.opacity = self.sample(pr.rotate(g, self.normal, g.combine(0, offset, 0)))
        grain = g.vec("SUBTRACT", g.white(self.normal, phase, True), (0.5, 0.5, 0.5))
        return g.vec("ADD", color, g.scale(grain, g.mul(noise, active)))

    def rotation(self):
        g = self.g
        rot = pr.angles(g, ("倾斜 X", "平移 Y", "滚转 Z"))
        inverse = g.checkbox("反转旋转")
        normal = pr.vector_mix(
            g, inverse, pr.rotate(g, self.normal, rot, True), pr.rotate(g, self.normal, rot)
        )
        color, g.opacity = self.sample(normal)
        return color

    def plane_to_sphere(self):
        g = self.g
        angle = g.parameter("缩放角度", 75, 1, 179)
        offset = g.mul(g.mul(g.parameter("立体视差", 0, -90, 90), pr.RAD), self.index)
        fade = g.parameter("羽化", 0, 0, 500)
        pr.describe(g, ("缩放角度", "立体视差"), "°")
        source = pr.angles(g, ("源旋转 X", "源旋转 Y", "源旋转 Z"))
        project = pr.angles(g, ("投影旋转 X", "投影旋转 Y", "投影旋转 Z"))
        rot = g.vec("ADD", project, g.combine(0, offset, 0))
        ray = pr.rotate(g, self.normal, rot, True)
        # Intersect with the tilted source plane at unit distance. Rotating
        # the source is distinct from rotating the projection around the eye.
        normal = pr.rotate(g, pr.EYE, source)
        t = g.div(g.parts(normal)[2], g.vec("DOT_PRODUCT", ray, normal))
        hit = pr.rotate(g, g.vec("SUBTRACT", g.scale(ray, t), pr.EYE), source, True)
        scale = g.div(0.5, g.op("TANGENT", g.mul(pr.RAD / 2, angle)))
        uv = g.vec("MULTIPLY_ADD", hit, g.combine(scale, g.mul(scale, g.size[0] / g.size[1]), 0), HALF)
        color, a = g.sample(uv, 1)
        x, y, _ = g.parts(g.vec("ABSOLUTE", g.vec("SUBTRACT", uv, HALF)))
        d = g.minimum(g.mul(g.size[0], g.minus(0.5, x)), g.mul(g.size[1], g.minus(0.5, y)))
        g.opacity = g.mul(
            a, g.mul(g.op("GREATER_THAN", t, 0), g.feather(d, g.mul(0.5, fade), g.add(fade, 1)))
        )
        return color

    def perspective(self, angle):
        g = self.g
        point = g.vec("SUBTRACT", self.local, HALF)
        p = g.mul(2, g.op("TANGENT", g.mul(angle, pr.RAD / 2)))
        return g.vec(
            "NORMALIZE", g.vec("MULTIPLY_ADD", point, g.combine(p, g.div(p, self.aspect), 0), pr.EYE)
        )

    def sphere_to_plane(self):
        g = self.g
        angle = g.parameter("取景角度", 90, 1, 179)
        pr.describe(g, "取景角度", "°")
        rot = pr.angles(g, ("倾斜 X", "平移 Y", "滚转 Z"))
        color, g.opacity = self.sample(pr.rotate(g, self.perspective(angle), rot))
        return color

    def converter(self):
        g = self.g
        formats = (
            "等距柱状",
            "鱼眼 · 全天幕",
            "球形贴图",
            "立方体 · 水平十字",
            "立方体 · 垂直十字",
            "透视平面",
        )
        src = g.option("输入格式", 1, formats)
        dst = g.option("输出格式", 2, formats)
        angle = g.parameter("平面视角", 90, 1, 179)
        pr.describe(g, "平面视角", "°")
        rot = pr.angles(g, ("倾斜 X", "平移 Y", "滚转 Z"))
        pos = g.scale(g.vec("SUBTRACT", self.local, HALF), 2)
        r = g.vec("LENGTH", pos)
        axis = g.vec("NORMALIZE", pos)
        fisheye = g.test(dst, 2)
        disk = g.add(fisheye, g.test(dst, 3))
        theta = g.choose(fisheye, g.mul(2, g.op("ARCSINE", g.minimum(r, 1))), g.mul(r, math.pi / 2))
        direction = g.vec("ADD", g.scale(axis, g.sine(theta)), g.combine(0, 0, g.op("COSINE", theta)))
        direction = pr.vector_mix(g, disk, self.normal, direction)
        valid = g.choose(disk, 1, g.op("LESS_THAN", r, 1))
        for i, vertical in ((4, False), (5, True)):
            cube, mask = cross_direction(g, self.local, vertical)
            direction = pr.vector_mix(g, g.test(dst, i), direction, cube)
            valid = g.choose(g.test(dst, i), valid, mask)
        direction = pr.vector_mix(g, g.test(dst, 6), direction, self.perspective(angle))
        normal = pr.rotate(g, direction, rot)
        x, y, z = g.parts(normal)
        bearing = g.vec("NORMALIZE", g.combine(x, y))
        t = g.op("ARCCOSINE", g.minimum(1, g.maximum(-1, z)))
        uv = self.coord(normal)
        fish = g.vec("ADD", HALF, g.scale(bearing, g.mul(t, 1 / math.pi)))
        ball = g.vec("ADD", HALF, g.scale(bearing, g.mul(0.5, g.sine(g.mul(0.5, t)))))
        plane = g.mul(0.5, g.div(1, g.mul(g.op("TANGENT", g.mul(angle, pr.RAD / 2)), z)))
        plane_uv = g.vec("MULTIPLY_ADD", g.combine(x, y), g.combine(plane, g.mul(plane, self.aspect)), HALF)
        for i, c in enumerate(
            (fish, ball, pr.cube_uv(g, normal, False), pr.cube_uv(g, normal, True), plane_uv), 2
        ):
            uv = pr.vector_mix(g, g.test(src, i), uv, c)
        valid = g.mul(valid, g.inv(g.mul(g.add(g.test(src, 2), g.test(src, 6)), g.op("LESS_THAN", z, 0))))
        color, a = self.sample_uv(uv)
        g.opacity = g.mul(valid, a)
        return color


def cross_direction(g, uv, vertical):
    cells = g.vec("MULTIPLY", uv, (3, 4, 0) if vertical else (4, 3, 0))
    i, j, _ = g.parts(g.vec("FLOOR", cells))
    x, y, _ = g.parts(g.vec("MULTIPLY_ADD", g.vec("FRACTION", cells), (2, 2, 0), (-1, -1, 0)))
    mx, my = g.mul(-1, x), g.mul(-1, y)
    row = 2 if vertical else 1
    faces = (
        (1, row, (x, y, 1)),
        (2, row, (1, y, mx)),
        (0, row, (-1, y, x)),
        (1, row + 1, (x, 1, my)),
        (1, row - 1, (x, -1, y)),
        (1, 0, (mx, my, -1)) if vertical else (3, row, (mx, y, -1)),
    )
    valid = 0
    normal = (0, 0, 0)
    for col, line, value in faces:
        ok = g.mul(g.test(i, col), g.test(j, line))
        valid = g.add(valid, ok)
        normal = g.vec("ADD", normal, g.scale(g.combine(*value), ok))
    return g.vec("NORMALIZE", normal), valid


def build(g):
    g.t["bae_wrap_uv"] = True
    pano = SphereMap(g)
    return {
        "VR_ABERRATION": pano.spectrum,
        "VR_GRADIENT": pano.gradients,
        "VR_FRACTAL": pano.noise,
        "VR_GLITCH": pano.glitch,
        "VR_ROTATE": pano.rotation,
        "VR_TO_PLANE": pano.sphere_to_plane,
        "VR_TO_SPHERE": pano.plane_to_sphere,
        "VR_CONVERTER": pano.converter,
    }.get(g.kind, pano.filter)()
