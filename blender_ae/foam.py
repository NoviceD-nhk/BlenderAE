# SPDX-License-Identifier: GPL-3.0-or-later
"""Colliding bubbles in a wind field over a luminance height map."""

import numpy as np

from . import dynamics, emit, materials, particles, shatter
from .projector import vector_mix
from .simgeo import COVER, FADE, INK, TEXTURE

MAPS = (0, 2)
REFLECT = "bae_bubble_env"
XY = slice(0, 2)
VEL = slice(2, 4)
LIFE, AGE, BASE, R, ID, PHASE, GROW, STRESS = range(4, 12)


def signature(ctl):
    return None


def build(g):
    view = g.option("视图", 1, ("已渲染", "草稿", "草稿和流动图"))
    g.point("生成器点", 0.0, -0.25 * g.h)
    g.describe("生成器点", "m", "生成器")
    for label, default in (("生成器 X 大小", 0.48 * g.w), ("生成器 Y 大小", 0.1 * g.h)):
        g.control(label, default, 0.0, 1000.0, "m", "生成器")
    g.control("生成器方向", 0, -36000, 36000, "°", "生成器")
    g.control("生成率", 2.5, 0, 1000, "个/次", "生成器")
    g.fixed(g.int("随机种子", 1, 0, 1000000))
    for title, default, lo, hi, unit in (
        ("大小", 0.13, 0.001, 10, "m"),
        ("大小差异", 0.065, 0.0, 10.0, "m"),
        ("寿命", 4.0, 0.01, 3600.0, "s"),
        ("气泡生长速度", 2.5, 0.0, 100.0, ""),
        ("强度", 85.0, 0.0, 100.0, "%"),
    ):
        g.control(title, default, lo, hi, unit, "气泡")
    for title, default, lo, hi, unit in (
        ("初始速度", 1.7, -1000, 1000, "m/s"),
        ("初始方向", 0, -36000, 36000, "°"),
        ("风速", 0.25, -1000, 1000, "m/s"),
        ("风向", 5, -36000, 36000, "°"),
        ("湍流", 0.45, 0.0, 100.0, ""),
        ("摇摆量", 16, 0, 100, "%"),
        ("排斥力", 80.0, 0.0, 100.0, "%"),
        ("破裂速度", 0.4, 0.0, 100.0, "m/s"),
        ("黏度", 0.24, 0.0, 100.0, ""),
        ("黏性", 15.0, 0.0, 100.0, "%"),
    ):
        g.control(title, default, lo, hi, unit, "物理")
    g.control("缩放", 100, 1, 10000, "%")
    g.control("空间大小", 1.0, 0.1, 20.0)
    g.option("混合模式", 1, ("透明", "不透明，旧气泡在上", "不透明，新气泡在上"))
    style = g.option("气泡纹理", 1, ("肥皂泡", "奶油", "玻璃", "彩虹", "用户定义"))
    g.option("气泡方向", 1, ("固定", "物理方向", "沿运动方向"))
    for name in ("混合模式", "气泡纹理", "气泡方向"):
        g.describe(name, "", "渲染")
    reflection = g.percentage("反射强度", 56)
    convergence = g.percentage("反射会聚", 84, -500, 500)
    g.control("流动图陡度", 3.0, -1000, 1000, "", "流动图")
    g.option("流动图适合", 1, ("图层", "空间"))
    g.fixed(g.option("模拟质量", 1, ("正常", "高", "精细")))
    base = g.grid(160, 96)
    # The same first map slot controls both the slope field and the draft overlay.
    guide, _ = g.sample("流动图", g.uv_at(g.pos), optional=True)
    base = g.store(base, INK, guide, "FLOAT_COLOR")
    base = g.store(base, COVER, 1.0)
    base = g.set_position(base, (0.0, 0.0, -0.001), True)
    g.map_slot("气泡纹理图层", False)
    source = particles.points_source(g, "泡沫粒子")
    sphere = g.op2("MeshIcoSphere", {"Radius": 1.0, "Subdivisions": 2})
    tile = g.op2("MeshGrid", {"Size X": 2, "Size Y": 2, "Vertices X": 2, "Vertices Y": 2})
    circle = g.op2("CurvePrimitiveCircle", {"Resolution": 16, "Radius": 1.0}, mode="RADIUS")
    outline = g.tube(circle, 0.044, 3)
    drawn = g.test(view, 1)
    custom = g.mul(drawn, g.test(style, 5))
    shape = g.switch("GEOMETRY", drawn, outline, g.switch("GEOMETRY", custom, sphere, tile))
    shape = g.store(shape, particles.CENTER, g.pos, "FLOAT_VECTOR")
    rotation = materials.node(g.t, "FunctionNodeEulerToRotation", 0)
    g.wire(g.attr(particles.EULER, "FLOAT_VECTOR"), rotation.inputs[0])
    parts = g.op2(
        "InstanceOnPoints",
        {
            "Points": source,
            "Instance": shape,
            "Rotation": rotation.outputs[0],
            "Scale": g.attr(particles.SCALE, "FLOAT_VECTOR"),
        },
    )
    mesh = g.op2("RealizeInstances", {"Geometry": parts})
    loc = g.attr(particles.CENTER, "FLOAT_VECTOR")
    x, y, z = g.parts(loc)
    uv = g.vec("MULTIPLY_ADD", loc, (0.5, 0.5, 0), (0.5, 0.5, 0))
    mesh = g.uvmap(mesh, uv)
    edge = g.inv(g.abs(z))
    rim = g.mul(edge, edge)
    spec = g.pow(g.clip(g.vec("DOT_PRODUCT", loc, (-0.39, 0.56, 0.73))), 18.0)
    fill = g.clip(g.add(g.mul(0.49, spec), g.mul(0.77, rim)))
    phase = g.mul(9.0, g.add(z, g.mul(0.36, x)))
    iridescence = g.combine(*(g.add(0.66, g.mul(0.3, g.sine(g.add(phase, o)))) for o in (0, 2.1, 4.2)))
    tint = g.pick(
        style,
        ((0.48, 0.79, 0.94), (0.98, 0.86, 0.65), (0.77, 0.86, 0.98), iridescence, (1.0, 1.0, 1.0)),
        "VECTOR",
    )
    cast = g.scale(tint, g.add(0.6, g.add(g.mul(0.39, edge), spec)))
    fade = g.pick(style, (0.18, 0.91, 0.1, 0.38, 1.0))
    alpha = g.clip(g.add(fade, fill))
    amt = g.mul(g.attr(REFLECT), reflection)
    reflected = g.vec("ADD", g.uv_at(g.pos), g.scale(g.combine(x, y, 0), g.mul(0.45, convergence)))
    env, _ = g.sample("环境贴图", reflected, optional=True)
    tone = vector_mix(g, g.mul(amt, alpha), cast, env)
    tone = g.switch("VECTOR", drawn, (0.26, 0.74, 1.0), tone)
    opaque = g.op("GREATER_THAN", g.start.outputs["混合模式"], 1.0)
    mesh = g.store(mesh, FADE, g.mul(g.mul(g.inv(alpha), drawn), g.inv(opaque)))
    mesh = g.store(mesh, INK, tone, "FLOAT_COLOR")
    mesh = g.store(mesh, COVER, g.inv(custom))
    mesh = g.store(mesh, TEXTURE, custom)
    return g.switch("GEOMETRY", g.test(view, 3), mesh, g.join(mesh, base))


class System(dynamics.Simulation):
    def __init__(self, ctl, sources):
        super().__init__(ctl, sources)
        self.hz = 30 * (1, 2, 4)[round(ctl.get("模拟质量")) - 1]
        self.reflect = sources[1] is not None
        self.field = None
        if sources[0] is not None:
            image = shatter.grid(sources[0], 384)
            grey = image[:, :, :3] @ np.array([0.2126, 0.7152, 0.0722])
            if min(grey.shape) > 1:
                gy, gx = np.gradient(grey, self.extent[1] / len(grey), self.extent[0] / grey.shape[1])
                self.field = -np.stack((gx, gy), axis=-1)

    def emit(self, p, dt):
        before = int(self.total)
        self.total += dt * 30 * max(0, p["生成率"])
        count = min(int(self.total) - before, 4096)
        if count <= 0:
            return
        new = np.zeros((count, self.width), float)
        ids = new[:, ID] = np.arange(before, before + count)
        q = lambda i: emit.random(ids, self.seed, i)
        a = np.deg2rad(p["生成器方向"])
        x, y = (q(1) - 0.5) * p["生成器 X 大小"], (q(2) - 0.5) * p["生成器 Y 大小"]
        new[:, 0] = p["生成器点"][0] + np.cos(a) * x + np.sin(a) * y
        new[:, 1] = p["生成器点"][1] + np.cos(a) * y - np.sin(a) * x
        new[:, VEL] = emit.unit(np.deg2rad(p["初始方向"]))[:2] * p["初始速度"]
        new[:, BASE] = np.maximum(0.001, p["大小"] + (2 * q(3) - 1) * p["大小差异"])
        new[:, LIFE] = p["寿命"] * (1 - q(4) * (1.0 - 0.009 * p["强度"]))
        new[:, GROW] = p["气泡生长速度"]
        new[:, PHASE] = q(5) * np.pi * 2
        self.data = np.vstack((self.data, new))[-4096:]

    def collide(self, p, dt):
        a = self.data
        k = p["排斥力"] * 0.01
        stick = p["黏性"] * 0.01
        if k <= 0 or len(a) < 2:
            return
        pairs = dynamics.pairs(a[:, XY], 2.5 * a[:, R].max())
        if not pairs:
            return
        i, j, axis, d = pairs
        r = a[i, R] + a[j, R]
        overlap = r - d
        close = overlap > 0
        impulse = np.where(
            close, np.maximum(0.0, -0.52 * np.sum((a[j, VEL] - a[i, VEL]) * axis, axis=1)), 0.0
        )
        impulse += np.where(close, overlap * 3.0, -stick * np.maximum(0.0, 1.22 * r - d) * 8.0)
        change = (k * impulse)[:, None] * axis
        dynamics.action(a[:, VEL], i, -change)
        dynamics.action(a[:, VEL], j, change)
        correction = axis * (0.42 * k * np.maximum(0.0, overlap))[:, None]
        dynamics.action(a[:, XY], i, -correction)
        dynamics.action(a[:, XY], j, correction)
        pressure = k * dt * np.maximum(0, overlap) / np.maximum(0.001, r)
        a[:, STRESS] += np.bincount(i, pressure, minlength=len(a)) + np.bincount(
            j, pressure, minlength=len(a)
        )
        a[:, STRESS] *= np.exp(-4 * dt)
        pop = a[:, AGE] >= a[:, LIFE]
        pop |= a[:, STRESS] > 0.02 + p["强度"] * 0.005
        if pop.any() and p["破裂速度"] != 0:
            force = p["破裂速度"] * np.maximum(0.0, 1.35 - d / np.maximum(0.001, r))
            dynamics.action(a[:, VEL], j, axis * (force * pop[i])[:, None])
            dynamics.action(a[:, VEL], i, -axis * (force * pop[j])[:, None])
        a[pop, LIFE] = 0.0

    def advance(self, p, dt):
        self.emit(p, dt)
        a = self.data
        if not len(a):
            return
        a[:, AGE] += dt
        a[:, R] = a[:, BASE] * np.clip(0.12 + a[:, AGE] * a[:, GROW], 0, 1)
        wind = emit.unit(np.deg2rad(p["风向"]))[:2] * p["风速"]
        wobble = emit.unit(a[:, PHASE] + a[:, AGE] * 7.5)[:, :2] * p["湍流"]
        force = wind + wobble
        if self.field is not None:
            area = self.extent * (p["空间大小"] if p["流动图适合"] == 2 else 1.0)
            force += dynamics.sample(self.field, 0.5 + a[:, XY] / area) * p["流动图陡度"]
        a[:, VEL] += force * dt
        a[:, VEL] *= np.exp(-dt * p["黏度"])
        a[:, XY] += a[:, VEL] * dt
        self.collide(p, dt)
        visible = np.all(abs(a[:, XY]) <= self.extent * p["空间大小"] * 0.5 + a[:, R, None], axis=1)
        self.data = a[visible & (a[:, LIFE] > a[:, AGE])]

    def write(self, mesh, data, p):
        old_first = p["混合模式"] == 2
        a = data[::-1] if old_first else data
        if not len(a):
            mesh.clear_geometry()
            return
        scale = p["缩放"] * 0.01
        z = np.linspace(0, 0.02, len(a)) if p["混合模式"] != 1 else np.zeros(len(a))
        particles.write(mesh, np.c_[a[:, XY] * scale, z])
        wobble = 1 + np.sin(6.2 * a[:, AGE] + a[:, PHASE]) * p["摇摆量"] * 0.005
        radius = a[:, R] * scale
        thickness = radius if p["混合模式"] == 1 else np.full(len(a), 0.00001)
        shatter.attr(
            mesh, particles.SCALE, "FLOAT_VECTOR", emit.vec(radius * wobble, radius / wobble, thickness)
        )
        angle = np.zeros(len(a))
        if p["气泡方向"] == 2:
            angle = a[:, PHASE] + a[:, AGE] * (np.sin(a[:, PHASE]) + a[:, 2])
        if p["气泡方向"] == 3:
            angle = np.arctan2(-a[:, 2], a[:, 3])
        shatter.attr(mesh, particles.EULER, "FLOAT_VECTOR", emit.vec(0, 0, angle))
        shatter.attr(mesh, REFLECT, "FLOAT", np.full(len(a), float(self.reflect)))
