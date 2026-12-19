# SPDX-License-Identifier: GPL-3.0-or-later
"""Procedural shape presets. Every element is built from editable paths,
fills, strokes, primitive meshes and repeaters on one timeline layer."""

import math

import bpy

from . import engine, layerfx, materials
from .timing import nearest, rate

PI = math.pi
TAU = math.tau
KIND = "VECTOR_ART"
INK = "bae_art_ink"
ANIMATED = {
    "P09.02",
    "P09.03",
    "P09.04",
    "P09.05",
    "P09.06",
    "P09.07",
    "P09.09",
    "P09.11",
    "P09.12",
    "P09.13",
    "P09.15",
    "P09.16",
    "P09.24",
    "P09.25",
    "P09.26",
    *(f"P11.{k:02d}" for k in range(7)),
    *(f"P12.{k:02d}" for k in (0, 2, 3, 4, 5, 6)),
}


class Art(layerfx.LayerGraph):
    def __init__(self, code, name):
        super().__init__(name, KIND)
        self.code = code
        self.t["bae_preset"] = code
        p = self.parameter
        self.u = self.mul(0.01, p("进度", 0, 0, 100)) if code in ANIMATED and code != "P09.02" else None
        self.zoom = self.mul(0.01, p("大小", 100, 0, 10000))
        self.angle = self.mul(-PI / 180, p("旋转", 0, -360000, 360000))
        self.main = p("主色", (0.92, 0.88, 0.72))
        self.accent = p("强调色", (0.985, 0.18, 0.045))
        self.axis = None
        self.parts_drawn = []
        self.index = self.geo("InputIndex").outputs[0]
        self.position = self.geo("InputPosition").outputs[0]
        self.phase = self.mul(self.u, TAU) if self.u is not None else None

    def op2(self, kind, inputs, **attrs):
        n = self.geo(kind, **attrs)
        for k, v in inputs.items():
            self.wire(v, n.inputs[k])
        return n.outputs[0]

    def rot(self, angle):
        node = materials.node(self.t, "FunctionNodeEulerToRotation", 0)
        self.wire(self.combine(0, 0, angle), node.inputs[0])
        return node.outputs[0]

    def point3(self, x, y, z=0):
        if all(isinstance(v, (int, float)) for v in (x, y, z)):
            return (x, y, z)
        return self.combine(x, y, z)

    def polar(self, r, a):
        return self.mul(r, self.op("COSINE", a)), self.mul(r, self.sine(a))

    def move(self, shape, x=0, y=0, angle=None, sx=None, sy=None, z=0):
        ports = {"Geometry": shape, "Translation": self.point3(x, y, z)}
        if angle is not None:
            ports["Rotation"] = self.rot(angle)
        if sx is not None:
            ports["Scale"] = self.point3(sx, sy if sy is not None else sx, 1)
        return self.op2("Transform", ports)

    def union(self, *parts):
        n = self.geo("JoinGeometry")
        for part in reversed(parts):
            self.wire(part, n.inputs[0])
        return n.outputs[0]

    def add_part(self, shape, color=None, **transform):
        # Stagger surfaces within one element by a microscopic depth increment.
        shape = self.move(shape, z=len(self.parts_drawn) * 0.000004, **transform)
        shape = layerfx.write_attribute(
            self, shape, INK, self.main if color is None else color, "FLOAT_COLOR"
        )
        self.parts_drawn.append(shape)

    def rect(self, w, h):
        return self.op2("CurvePrimitiveQuadrilateral", {"Width": w, "Height": h})

    def circle(self, r, res=96):
        return self.op2("CurvePrimitiveCircle", {"Resolution": res, "Radius": r})

    def arc(self, r, sweep, start=0):
        return self.op2(
            "CurveArc", {"Resolution": 96, "Radius": r, "Start Angle": start, "Sweep Angle": sweep}
        )

    def star(self, n, inner, outer, twist=0):
        return self.op2(
            "CurveStar", {"Points": n, "Inner Radius": inner, "Outer Radius": outer, "Twist": twist}
        )

    def fill(self, shape):
        return self.op2("FillCurve", {"Curve": shape})

    def box(self, w, h):
        return self.fill(self.rect(w, h))

    def dot(self, r, segments=64):
        return self.fill(self.circle(r, segments))

    def stroke(self, path, width=1):
        if self.axis is None:
            self.axis = self.parameter("描边宽度", 0.048, 0.001, 1)
        h = self.mul(self.axis, width * 0.5)
        profile = self.op2(
            "CurvePrimitiveLine",
            {"Start": self.combine(h, 0, 0), "End": self.combine(self.mul(h, -1), 0, 0)},
        )
        return self.op2("CurveToMesh", {"Curve": path, "Profile Curve": profile})

    def line(self, a, b, width=1):
        return self.stroke(
            self.op2("CurvePrimitiveLine", {"Start": self.point3(*a), "End": self.point3(*b)}), width
        )

    def field(self, n, xy, cycle=True):
        points = self.op2("MeshLine", {"Count": n})
        t = self.div(self.index, n if cycle else n - 1)
        x, y = xy(t)
        points = self.set_position(points, self.point3(x, y))
        path = self.op2("MeshToCurve", {"Mesh": points})
        return self.op2("SetSplineCyclic", {"Curve": path, "Cyclic": True}) if cycle else path

    def repeat(self, shape, count, x, y, rotation=None, sx=None, sy=None):
        points = self.op2("MeshLine", {"Count": count})
        points = self.set_position(points, self.point3(x, y))
        args = {"Points": points, "Instance": shape}
        if rotation is not None:
            args["Rotation"] = self.rot(rotation)
        if sx is not None:
            args["Scale"] = self.point3(sx, sy if sy is not None else sx, 1)
        instances = self.op2("InstanceOnPoints", args)
        return self.op2("RealizeInstances", {"Geometry": instances})

    def ring(self, part, count, radius, offset=0, rotate=True, spin=0):
        angle = self.add(self.mul(self.index, self.div(TAU, count)), offset)
        return self.repeat(
            part, count, *self.polar(radius, angle), self.add(angle, spin) if rotate else None
        )

    def rosette(self, count, inner, outer, lobes=1, twist=0):
        def radial(t):
            a = self.mul(TAU, t)
            v = self.mul(0.5, self.add(1, self.sine(self.add(self.mul(a, count), twist))))
            r = self.choose(self.pow(v, lobes), inner, outer)
            return self.polar(r, a)

        return self.field(320, radial)

    def knob(self, label, value=8, limit=128):
        port = layerfx.new_socket(self.t, label, "NodeSocketInt")
        port.min_value, port.max_value, port.default_value = 1, limit, value
        return self.start.outputs[label]

    def graph(self, obj):
        code, index = self.code[:3], int(self.code[-2:])
        if code == "P09":
            self.elements(index)
        if code == "P10":
            self.symbol(index)
        if code == "P11":
            self.motion(index)
        if code == "P12":
            self.background(index)
        art = self.move(self.union(*self.parts_drawn), angle=self.angle, sx=self.zoom)
        # Emit a standard face-corner UV layer for the usual material effects.
        uv = self.vec("MULTIPLY_ADD", self.position, (0.5, 0.5, 0), (0.5, 0.5, 0))
        uvnode = self.geo("StoreNamedAttribute", domain="CORNER", data_type="FLOAT2")
        uvnode.inputs["Name"].default_value = "UVMap"
        self.wire(art, uvnode.inputs[0])
        self.wire(uv, uvnode.inputs["Value"])
        n = self.geo("SetMaterial")
        n.name = "BA.ArtMaterial"
        self.wire(uvnode.outputs[0], n.inputs[0])
        n.inputs["Material"].default_value = obj.active_material
        return n.outputs[0]

    def symbol(self, k):
        draw = self.add_part
        accent = self.accent
        if k == 0:
            arm = self.stroke(self.rosette(7, 0.28, 0.86, 2.8, 0.3), 0.75)
            draw(self.move(arm, angle=0.1))
            draw(arm, accent, angle=0.44, sx=0.76)
            draw(self.stroke(self.star(7, 0.09, 0.25), 0.48))
        elif k == 1:
            self.alien(0)
        elif k == 2:
            edge = self.repeat(self.box(0.132, 0.05), 8, self.minus(self.mul(self.index, 0.198), 0.693), 0)
            for i in range(4):
                draw(
                    edge,
                    accent if i % 2 else self.main,
                    x=0.79 * math.sin(i * PI / 2),
                    y=-0.79 * math.cos(i * PI / 2),
                    angle=i * PI / 2,
                )
        elif k == 3:
            draw(self.dot(0.125), accent)
            for i in range(1, 7):
                draw(self.stroke(self.circle(i * 0.13 + 0.05), 1.15), accent if i % 2 == 0 else self.main)
        elif k == 4:
            draw(self.stroke(self.arc(0.73, PI), 2))
            draw(self.stroke(self.arc(0.73, PI * 0.81, PI * 1.09), 0.65), accent)
            draw(self.dot(0.11), accent, x=-0.73)
        elif k == 5:
            draw(self.ring(self.stroke(self.arc(0.76, TAU * 0.27), 2.3), 3, 0))
            draw(self.ring(self.stroke(self.arc(0.55, TAU * 0.2, 0.35), 3), 3, 0), accent)
        elif k in {6, 7, 8}:
            if k == 6:
                bracket = self.union(self.box(0.46, 0.07), self.move(self.box(0.07, 0.42), x=0.195, y=0.19))
                for i in range(4):
                    a = i * PI / 2
                    draw(
                        bracket,
                        x=0.6 * math.cos(a) + 0.79 * math.sin(a),
                        y=0.6 * math.sin(a) - 0.79 * math.cos(a),
                        angle=a,
                    )
            elif k == 7:
                draw(self.stroke(self.circle(0.71), 1.4))
            else:
                draw(self.stroke(self.rect(1.44, 1.44), 1.4))
            draw(self.ring(self.box(0.52, 0.059), 4, 0.65))
            draw(self.dot(0.083, 4 if k == 8 else 32), accent)
        elif k == 9:
            blade = self.fill(
                self.op2(
                    "CurveArc",
                    {"Resolution": 25, "Radius": 0.83, "Sweep Angle": PI * 0.245, "Connect Center": True},
                )
            )
            draw(self.ring(blade, self.knob("叶片数", 6, 36), 0.09, 0.25))
            draw(self.dot(0.28), accent)
            draw(self.dot(0.095))
        elif k in {10, 19}:
            petals = self.knob("花瓣数", 8 if k == 10 else 17, 64)
            if k == 10:
                draw(self.fill(self.rosette(petals, 0.26, 0.92, 0.54)))
            else:
                draw(self.ring(self.move(self.dot(0.395), sy=0.238, sx=1), petals, 0.52))
            draw(self.dot(0.265 if k == 10 else 0.215), accent)
            draw(self.dot(0.067))
        elif k in {11, 20}:
            self.gear(self.knob("齿数", 12 if k == 11 else 3, 60), k == 20)
        elif k in {12, 13, 15, 16}:
            rays = self.knob("光芒数", {12: 32, 13: 16, 15: 4, 16: 8}[k], 80)
            if k == 12:
                draw(self.fill(self.rosette(rays, 0.34, 0.97, 3.5)))
            else:
                draw(self.fill(self.star(rays, 0.46 if k == 13 else 0.153, 0.98, 0.07 if k == 13 else 0)))
            draw(self.dot(0.36 if k in {12, 13} else 0.107), accent)
            if k == 13:
                draw(self.stroke(self.circle(0.29)))
        elif k == 14:
            self.mandala(0)
        elif k in {17, 18}:
            for sign in (-1, 1):
                part = self.stroke(self.arc(0.92, 1.89, -0.945), 1.5)
                draw(part, x=-sign * 0.24, angle=0 if sign == 1 else PI)
                if k == 18:
                    draw(part, accent, x=-sign * 0.24, angle=0 if sign == 1 else PI, sx=1.21)
            if k == 17:
                draw(self.line((-0.22, -0.58), (0.22, 0.58), 1.4), accent)

    def alien(self, phase):
        angle = self.mul(0.11, self.sine(phase))
        self.add_part(
            self.fill(self.rosette(3, 0.65, 0.91, 0.48, 0)), self.main, angle=angle, sy=0.89, sx=1
        )
        self.add_part(self.stroke(self.arc(0.24, PI, PI), 1.2), self.accent, y=-0.19)
        blink = self.maximum(0.08, self.abs(self.op("COSINE", phase)))
        for i in (-1, 1):
            self.add_part(
                self.dot(0.222),
                self.accent,
                x=i * 0.35,
                y=0.1,
                angle=i * 0.54,
                sx=1,
                sy=self.mul(0.55, blink),
            )
            self.add_part(self.dot(0.059), x=i * 0.31, y=0.11, sx=blink)

    def gear(self, teeth, three=False):
        r = self.parameter("内孔半径", 0.25, 0.01, 0.53)
        body = self.fill(self.union(self.circle(0.68), self.circle(r)))
        self.add_part(body)
        self.add_part(self.ring(self.box(0.36, 0.4 if three else 0.19), teeth, 0.722))
        self.add_part(self.stroke(self.circle(0.486), 1.26), self.accent)
        self.add_part(self.ring(self.dot(0.06), 3 if three else 6, 0.485))

    def mandala(self, phase):
        n = self.knob("重复次数", 12, 42)
        petal = self.stroke(self.circle(0.41, 64), 0.68)
        petal = self.move(petal, sx=1, sy=0.54)
        self.add_part(self.ring(petal, n, 0.46, phase))
        self.add_part(self.ring(petal, n, 0.32, self.mul(-1, phase), spin=0.37), self.accent, sx=0.78)
        self.add_part(self.stroke(self.circle(0.24), 0.91))
        self.add_part(self.fill(self.star(6, 0.08, 0.18)), self.accent, angle=phase)

    def motion(self, k):
        phase = self.phase
        if k == 0:
            self.alien(phase)
        elif k == 1:
            n = self.knob("细胞数", 7, 42)
            size = self.add(0.14, self.mul(0.11, self.op("COSINE", phase)))
            self.add_part(self.ring(self.stroke(self.circle(size), 1.2), n, 0.52, phase))
            self.add_part(self.ring(self.dot(size), n, 0.5, self.mul(-1, phase)), self.accent, sx=0.6)
        elif k == 2:

            def knot(t):
                a = self.mul(TAU, t)
                x = self.mul(0.82, self.sine(self.add(self.mul(3, a), phase)))
                y = self.mul(0.73, self.sine(self.mul(2, a)))
                return x, y

            self.add_part(self.stroke(self.field(256, knot), 1.43))
            self.add_part(self.stroke(self.field(256, knot), 0.7), self.accent, sx=0.72, angle=phase)
        elif k == 3:
            self.mandala(phase)
        elif k == 4:
            for j in range(5):
                a = self.add(phase, j * PI / 5)
                sy = self.add(0.65, self.mul(0.26, self.sine(a)))
                self.add_part(
                    self.stroke(self.rect(1.18, 1.24), 0.63),
                    self.accent if j % 2 else self.main,
                    angle=self.mul(a, 0.45),
                    sx=0.96,
                    sy=sy,
                )
        elif k == 5:
            n = self.knob("重复次数", 21, 80)
            rect = self.stroke(self.rect(0.9, 0.9), 0.47)
            self.add_part(self.ring(rect, n, 0.46, phase, spin=self.mul(phase, 0.75)))
            self.add_part(
                self.ring(rect, n, 0.42, self.mul(-1, phase), spin=self.mul(phase, -0.5)),
                self.accent,
                sx=0.65,
            )
        elif k == 6:
            size = self.add(0.65, self.mul(0.33, self.op("COSINE", phase)))
            self.add_part(self.fill(self.star(4, 0.135, 1)), angle=self.mul(phase, 0.5), sx=size)
            self.add_part(
                self.fill(self.star(4, 0.112, 0.8)),
                self.accent,
                angle=self.mul(-1, phase),
                sx=self.minus(1.38, size),
            )

    def clock(self):
        sec = self.parameter("时间（秒）", 36630, -1e6, 1e6)
        draw = self.add_part
        draw(self.stroke(self.circle(0.893), 1.5))
        draw(self.ring(self.box(0.06, 0.013), 60, 0.78))
        draw(self.ring(self.box(0.147, 0.038), 12, 0.74))
        for length, width, period in ((0.4, 0.078, 43200), (0.615, 0.043, 3600), (0.69, 0.021, 60)):
            a = self.minus(PI / 2, self.mul(TAU / period, sec))
            hand = self.move(self.box(length, width), x=length / 2)
            draw(hand, self.accent if period == 60 else self.main, angle=a)
        draw(self.dot(0.085), self.accent)
        draw(self.dot(0.034))

    def chart(self, k):
        draw = self.add_part
        data = [
            self.mul(self.mul(0.01, self.parameter("数据 " + str(j), value, 0, 100)), self.u)
            for j, value in enumerate((42, 71, 48, 91, 58), 1)
        ]
        if k == 13:
            for j, val in enumerate(data[:4]):
                arc = self.arc(0.9 - 0.208 * j, self.mul(-TAU, val), PI / 2)
                draw(self.stroke(arc, 3.35), self.main if j % 2 else self.accent)
        elif k == 26:
            for j, val in enumerate(data):
                a = PI * 0.5 + TAU * j / 5
                wedge = self.op2(
                    "CurveArc",
                    {
                        "Resolution": 36,
                        "Radius": self.add(0.06, self.mul(val, 0.92)),
                        "Start Angle": a + 0.036,
                        "Sweep Angle": TAU / 5 - 0.072,
                        "Connect Center": True,
                    },
                )
                draw(self.fill(wedge), self.main if j % 2 else self.accent)
            draw(self.dot(0.17))
        else:
            draw(self.box(1.9, 0.03), y=-0.78)
            last = 0.0
            for i, val in enumerate(data):
                x = -0.72 + i * 0.36
                h = self.maximum(0.001, self.mul(1.6, val))
                y = self.minus(h, 0.76)
                if k == 24:
                    draw(
                        self.box(0.264, h),
                        self.main if i != 3 else self.accent,
                        x=x,
                        y=self.minus(self.mul(0.5, h), 0.76),
                    )
                else:
                    if i:
                        draw(self.line((x - 0.36, last), (x, y), 1.3))
                    draw(self.dot(0.083), self.accent, x=x, y=y)
                    last = y

    def pin(self, k):
        draw = self.add_part
        scale = 1
        y = 0
        if k == 3:
            bounce = self.abs(self.sine(self.phase))
            y = self.mul(0.39, bounce)
            scale = 0.79
            draw(self.dot(0.58), x=0, y=-0.79, sy=0.12, sx=self.minus(1, self.mul(0.5, bounce)))
        if k == 11:
            scale = self.maximum(
                0.004,
                self.add(
                    self.u, self.mul(self.inv(self.u), self.mul(1.25, self.sine(self.mul(PI, self.u))))
                ),
            )
        lower = self.move(self.fill(self.circle(0.629, 3)), y=-0.233, angle=-PI / 2)
        top = self.move(self.dot(0.565), y=0.257)
        draw(self.union(lower, top), self.accent, sx=scale, y=y)
        draw(self.dot(0.278), y=self.add(y, self.mul(0.262, scale)), sx=scale)
        if k == 11:
            draw(self.ring(self.box(0.19, 0.045), 9, 0.883), sx=scale)

    def elements(self, k):
        draw = self.add_part
        accent = self.accent
        if k in {0, 1, 17, 21}:
            width = self.parameter("宽度", 1.83, 0.1, 20)
            height = self.parameter("高度", 0.73, 0.1, 20)
            shape = self.rect(width, height)
            if k == 0:
                draw(self.fill(shape))
                draw(self.stroke(shape, 1.1), accent)
            if k == 1:
                draw(
                    self.repeat(self.box(width, 0.072), 7, 0, self.minus(self.mul(self.index, 0.13), 0.39)),
                    accent,
                )
                draw(self.box(self.mul(width, 0.82), height))
            if k == 17:
                draw(self.stroke(shape, 0.77))
                for x, y in ((1, 1), (1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (-1, 1), (0, 1)):
                    draw(
                        self.box(0.11, 0.11),
                        accent,
                        x=self.mul(0.5 * x, width),
                        y=self.mul(0.5 * y, height),
                    )
            if k == 21:
                draw(self.fill(shape), accent, x=0.055, y=-0.055)
                draw(self.fill(shape))
        elif k == 2:
            self.clock()
        elif k in {3, 11, 14}:
            self.pin(k)
        elif k == 4:
            n = self.knob("线条数", 14, 64)
            r = self.add(0.073, self.mul(0.78, self.u))
            size = self.maximum(0.005, self.mul(0.38, self.sine(self.mul(PI, self.u))))
            draw(self.ring(self.box(size, 0.057), n, r, self.mul(0.22, self.u)))
            draw(self.ring(self.dot(0.046), n, self.mul(0.83, r), 0.15), accent)
        elif k in {5, 6, 12}:
            n = self.knob("重复次数", 19 if k == 12 else 11, 128)
            t = self.frac(self.add(self.div(self.index, n), self.u))
            x = self.minus(self.mul(t, 1.94), 0.97)
            pulse = self.maximum(0.04, self.sine(self.mul(PI, t)))
            square = (
                self.dot(0.073, 32)
                if k == 6
                else self.box(0.06 if k == 12 else 0.132, 1.58 if k == 12 else 0.132)
            )
            draw(self.repeat(square, n, x, 0, sx=pulse))
            if k != 12:
                draw(self.repeat(square, n, self.mul(-1, x), -0.27, sx=pulse), accent)
        elif k == 7:
            n = self.knob("横杆数", 17, 64)
            t = self.div(self.index, self.maximum(1, self.minus(n, 1)))
            y = self.minus(self.mul(1.78, t), 0.89)
            wave = self.sine(self.add(self.mul(TAU * 1.33, t), self.phase))
            x = self.mul(0.504, wave)
            draw(self.repeat(self.box(1, 0.026), n, 0, y, sx=self.abs(self.mul(2, x)), sy=1))
            for i in (-1, 1):
                draw(
                    self.repeat(self.dot(0.055, 16), n, self.mul(x, i), y), self.main if i == 1 else accent
                )
        elif k == 8:
            cross = self.union(self.box(0.165, 0.035), self.box(0.035, 0.165))
            grid = self.repeat(cross, 6, self.minus(self.mul(0.318, self.index), 0.795), 0)
            draw(self.repeat(grid, 6, 0, self.minus(self.mul(0.318, self.index), 0.795)))
        elif k == 9:
            path = self.rect(1.72, 1.36)
            draw(self.stroke(path, 0.5))
            points = self.geo("CurveToPoints", mode="COUNT")
            self.wire(path, points.inputs[0])
            self.wire(36, points.inputs["Count"])
            active = self.frac(self.minus(self.div(self.index, 9), self.u))
            dot = self.dot(0.058, 16)
            light = self.op2(
                "InstanceOnPoints",
                {"Points": points.outputs[0], "Instance": dot, "Scale": self.combine(active, active, 1)},
            )
            draw(self.op2("RealizeInstances", {"Geometry": light}), accent)
        elif k == 10:
            for i, (x, y, w, h) in enumerate(
                (
                    (-0.535, 0.53, 0.75, 0.76),
                    (0.44, 0.53, 0.98, 0.76),
                    (-0.72, -0.392, 0.38, 1),
                    (-0.02, -0.392, 0.85, 1),
                    (0.712, -0.392, 0.43, 1),
                )
            ):
                draw(self.box(w, h), accent if i in {0, 4} else self.main, x=x, y=y)
        elif k in {13, 24, 25, 26}:
            self.chart(k)
        elif k == 15:
            t = self.div(self.index, 16)
            x = self.minus(self.mul(1.38, t), 0.69)
            a = self.add(self.mul(t, TAU), self.phase)
            y = self.mul(0.37, self.sine(a))
            draw(
                self.repeat(
                    self.stroke(self.rect(0.395, 0.72), 0.43),
                    17,
                    x,
                    y,
                    rotation=self.mul(0.42, self.op("COSINE", a)),
                )
            )
        elif k == 16:
            v = self.minus(self.mul(1.58, self.u), 0.82)
            draw(self.line((-0.83, 0), (v, 0), 1.57))
            draw(self.fill(self.circle(0.248, 3)), accent, x=v, angle=0)
        elif k == 18:
            draw(self.fill(self.rosette(self.knob("波纹数量", 18, 64), 0.8, 0.958, 0.48)))
            draw(self.stroke(self.circle(0.669)), accent)
        elif k == 19:
            side = self.repeat(self.dot(0.056, 16), 11, self.minus(self.mul(self.index, 0.15), 0.75), 0)
            draw(self.box(1.64, 1.64))
            for j in range(4):
                a = PI * j * 0.5
                draw(side, x=0.815 * math.sin(a), y=0.815 * math.cos(a), angle=a)
            draw(self.stroke(self.rect(1.28, 1.28)), accent)
        elif k == 20:
            draw(self.stroke(self.rosette(self.knob("波纹数量", 16, 64), 0.76, 0.92, 0.44), 1.85))
            draw(self.stroke(self.circle(0.648), 0.65), accent)
        elif k == 22:
            cross = self.boolean("十字光标")
            vertices = (
                (-0.51, 0.817),
                (-0.51, -0.39),
                (-0.18, -0.126),
                (0.061, -0.68),
                (0.312, -0.569),
                (0.053, -0.031),
                (0.508, -0.031),
            )

            def cursor(_):
                x = y = 0
                for j, (a, b) in enumerate(vertices):
                    test = self.test(self.index, j)
                    x = self.add(x, self.mul(test, a))
                    y = self.add(y, self.mul(test, b))
                return x, y

            arrow = self.fill(self.field(len(vertices), cursor))
            plus = self.union(self.box(1.3, 0.17), self.box(0.17, 1.3))
            draw(self.switch("GEOMETRY", cross, arrow, plus))
        elif k == 23:
            draw(self.fill(self.star(self.knob("角数", 14, 72), 0.716, 0.977)), accent)
            draw(self.stroke(self.circle(0.58), 0.74))
            draw(self.fill(self.star(5, 0.18, 0.44)))

    def background(self, k):
        draw = self.add_part
        accent = self.accent
        if k == 0:
            n = self.knob("方框数", 86, 400)

            def random(seed):
                node = materials.node(self.t, "FunctionNodeRandomValue", 0)
                node.data_type = "FLOAT"
                self.wire(seed, node.inputs["Seed"])
                self.wire(self.index, node.inputs["ID"])
                return next(v for v in node.outputs if v.enabled)

            x = self.minus(self.mul(3.4, random(1)), 1.7)
            y = self.minus(self.mul(2, self.frac(self.add(random(2), self.u))), 1)
            f = self.add(0.2, random(3))
            draw(self.repeat(self.box(0.135, 0.135), n, x, y, sx=f))
            draw(self.repeat(self.stroke(self.rect(0.23, 0.23), 0.3), 30, self.mul(x, -1), y, sx=f), accent)
        elif k == 1:
            for i in (0, 1):
                draw(
                    self.stroke(self.rect(3.47 - 0.202 * i, 1.89 - 0.202 * i), 0.5 if i else 0.99),
                    accent if i else self.main,
                )
        elif k == 2:
            n = self.knob("重复次数", 13, 42)
            petal = self.fill(self.star(5, 0.18, 0.35, 0.23))
            for j, radius in enumerate((0.25, 0.77, 1.32, 1.79)):
                draw(
                    self.ring(
                        petal, n, radius, self.mul(self.phase, (-1 if j % 2 else 1) * 0.37), spin=self.phase
                    ),
                    accent if j % 2 else self.main,
                )
        elif k in {3, 4, 5}:
            n = self.knob("重复次数", 29, 88)
            t = self.div(self.index, n)
            a = self.add(self.phase, self.mul(t, TAU))
            if k == 4:
                x = self.minus(self.mul(3.6, t), 1.72)
                y = self.mul(0.245, self.sine(a))
                connection = self.line((-0.52, -0.866), (0.52, 0.866), 0.43)
                draw(self.repeat(connection, n, x, y, rotation=self.mul(0.59, self.sine(a))))
                draw(self.repeat(self.dot(0.038, 16), n, x, y), accent)
            else:
                mesh = self.star(5, 0.415, 0.866) if k == 5 else self.circle(0.589)
                r = self.add(0.284, self.mul(0.145, self.sine(self.phase)))
                draw(self.ring(self.stroke(mesh, 0.31), n, r, self.phase, spin=self.mul(self.phase, -0.3)))
                draw(self.ring(self.dot(0.046, 24), n, self.add(r, 0.59), self.phase), accent)
        elif k == 6:
            n = self.knob("光线数", 17, 80)
            ray = self.op2(
                "CurveArc",
                {"Radius": 2.77, "Resolution": 12, "Sweep Angle": self.div(PI, n), "Connect Center": True},
            )
            draw(self.ring(self.fill(ray), n, 0, self.phase))
            draw(self.dot(0.49), accent)


def sync_material(obj):
    t = materials.tree_for(obj)
    if not t:
        return
    art = [
        m
        for m in obj.modifiers
        if layerfx.kind_of(m) == KIND
        or (layerfx.kind_of(m) == "TEXT_MOTION" and m.node_group.get("bae_glyph_ink"))
    ]
    for m in art:
        node = m.node_group.nodes.get("BA.ArtMaterial")
        if node and node.inputs["Material"].default_value != obj.active_material:
            node.inputs["Material"].default_value = obj.active_material
    color = t.nodes.get("BA.ArtSource")
    if art and not color:
        v = materials.node(t, "ShaderNodeAttribute", -1400, -535, "ArtColor")
        v.attribute_name = INK
        color = materials.node(t, "ShaderNodeMixRGB", -1070, -535, "ArtSource")
        t.links.new(v.outputs["Alpha"], color.inputs[0])
        t.links.new(t.nodes["BA.Info"].outputs["Color"], color.inputs[1])
        t.links.new(v.outputs["Color"], color.inputs[2])
    if not art and color:
        t.nodes.remove(color)
        v = t.nodes.get("BA.ArtColor")
        if v:
            t.nodes.remove(v)
    materials.rewire(obj, materials.effects(obj))


def apply(scene, row, code):
    from .catalog import RECORDS

    if row and row.locked:
        raise ValueError("请先解锁图层")
    title = RECORDS[code].label
    if (
        not row
        or not row.obj
        or row.kind not in {"SHAPE", "SOLID"}
        or any(layerfx.kind_of(m) == KIND for m in row.obj.modifiers)
    ):
        row = engine.create(scene, "RECT", title, first=scene.frame_current)
    obj = row.obj
    g = Art(code, title)
    mod = None
    try:
        mod = g.put(obj, g.graph(obj))
        obj.modifiers.move(obj.modifiers.find(mod.name), 0)
        sync_material(obj)
        if code in ANIMATED:
            first = scene.frame_current if row.first <= scene.frame_current < row.end - 1 else row.first
            clock = code == "P09.02"
            if clock:
                last = min(scene.frame_end, row.end - 1)
            else:
                last = min(
                    scene.frame_end,
                    row.end - 1,
                    first + nearest((3 if code[:3] in {"P11", "P12"} else 1.6) * rate(scene)),
                )
            ch = next(
                ch
                for _, ch in materials.mod_controls(mod)
                if ch.label == ("时间（秒）" if clock else "进度")
            )
            if last > first:
                for t, v in (
                    (first, 36630 if clock else 0),
                    (last, 36630 + (last - first) / rate(scene) if clock else 100),
                ):
                    ch.set(0, v)
                    ch.insert(t)
                row.expanded = "U"
                scene.frame_set(scene.frame_current)
            else:
                ch.set(0, 36630 if clock else 100)
        return mod
    except Exception:
        if mod:
            obj.modifiers.remove(mod)
        if not g.t.users:
            bpy.data.node_groups.remove(g.t)
        sync_material(obj)
        raise
