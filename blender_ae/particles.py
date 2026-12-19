# SPDX-License-Identifier: GPL-3.0-or-later
"""Layer-local particles. Native instances share a small, unlinked point mesh."""

import numpy as np

from . import emit, materials, warp
from .shatter import attr, digest
from .simgeo import COVER, FADE, GAIN, INK, RAD, TEXTURE, UV

SIZE = "bae_particle_size"
FORM = "bae_particle_shape"
SCALE = "bae_particle_scale"
EULER = "bae_particle_rotation"
CENTER = "bae_particle_coord"
CROP = "bae_particle_crop"
KIND = "bae_particle_style"
ORIGIN = "bae_particle_inherit"
ALPHA = "bae_particle_alpha"
SQUARES = ("运动方形", "带纹理的正方形", "带纹理的圆盘", "带纹理的渐隐圆盘")
TYPES = (
    "线条",
    "星形",
    "着色球体",
    "渐隐球体",
    "着色渐隐球体",
    "气泡",
    "运动多边形",
    "三角形",
    "四边形",
    "立方体",
    "四面体",
    "带纹理的三角形",
    "带纹理的四边形",
    "凸透镜",
    "凹透镜",
    "渐隐透镜",
    "暗渐隐透镜",
    "气泡透镜",
    *SQUARES,
)
FORMS = (0, 1, 2, 2, 2, 2, 3, 3, 4, 5, 6, 3, 4, 2, 2, 2, 2, 2, 4, 4, 7, 2)
OPACITY = ("恒定", "快速淡出", "淡出", "淡入", "淡入淡出", "振荡")
COLOR = ("出生到死亡", "源颜色到死亡", "出生到源颜色", "保持源颜色", "自定义渐变")
FLOOR = ("忽略", "冰面滑行", "黏住", "反弹")


def points_source(g, title):
    mesh = warp.point_source(g, [])
    mesh.node.label = title
    obj = mesh.node.inputs["Object"].default_value
    obj.name = title
    obj.data.name = title
    return mesh


def controls(g):
    world = g.kind == "PARTICLE_WORLD"
    metal = g.kind == "MERCURY"
    g.control("出生率", 38 if metal else 280, 0, 100000, "个/秒")
    g.fixed(g.control("寿命", 2, 0.01, 1000, "s"))
    g.fixed(g.int("随机种子", 1, 0, 100000))
    g.point("位置", 0.0, 0.0)
    g.describe("位置", "m", "发射器")
    if world:
        g.control("位置 Z", 0, -1000, 1000, "m", "发射器")
    for axis in "XYZ" if world else "XY":
        g.control("半径 " + axis, 1.2 if metal and axis == "X" else 0.08, 0, 1000, "m", "发射器")
    g.option("动画", 1, emit.MOVEMENT[g.kind])
    g.describe("动画", "", "物理")
    g.control("速度", 1.8 if metal else 3, -10000, 10000, "m/s", "物理")
    g.control("继承速度", 0, -1000, 1000, "%", "物理")
    g.control("重力", 2, -10000, 10000, "m/s²", "物理")
    g.control("阻力", 0, 0, 100, "", "物理")
    g.control("方向", 0, -36000, 36000, "°", "物理")
    g.control("附加", 25, -2000, 2000, "%", "物理")
    if world:
        for title, default in (("附加角度", 45), ("倾角", 0), ("重力方向", 180), ("重力倾角", 0)):
            g.control(title, default, -36000, 36000, "°", "物理")
        g.control("延迟释放", 0, 0, 100, "%", "物理")
        g.option("地板", 1, FLOOR)
        g.describe("地板", "", "地板")
        g.control("地板高度", -g.h * 0.44, -1000, 1000, "m", "地板")
        g.control("反弹量", 55, 0, 100, "%", "地板")
        g.control("反弹随机量", 10, 0, 100, "%", "地板")
    if metal:
        g.control("水滴影响", 35, 0, 100, "%", "水滴")
        g.option("影响贴图", 1, ("逐渐缩小", "逐渐增大", "先增大后缩小", "快速缩小", "恒定"))
        g.describe("影响贴图", "", "水滴")
        g.control("出生大小", 0.19, 0, 3, "m", "水滴")
        g.control("死亡大小", 0.31, 0, 3, "m", "水滴")
        return
    g.option("粒子类型", 3 if world else 1, TYPES if world else TYPES[:-4])
    g.describe("粒子类型", "", "粒子")
    g.map_slot("纹理图层", False)
    g.control("纹理散射", 0, 0, 99, "%", "粒子")
    g.boolean("对齐运动方向")
    g.describe("对齐运动方向", "", "粒子")
    g.control("旋转速度", 40, -36000, 36000, "°/s", "粒子")
    g.control("初始旋转", 0, -36000, 36000, "°", "粒子")
    for title, default in (("出生大小", 0.13), ("死亡大小", 0.045)):
        g.control(title, default, 0.001, 100, "m", "粒子")
    g.control("大小差异", 30, 0, 100, "%", "粒子")
    g.option("不透明度贴图", 2, OPACITY)
    g.control("最大不透明度", 100, 0, 100, "%", "粒子")
    g.boolean("继承源 Alpha")
    g.option("颜色贴图", 1, COLOR)
    for title, default in (
        ("出生颜色", (1.0, 0.76, 0.08)),
        ("死亡颜色", (1.0, 0.07, 0.016)),
        ("中间颜色", (0.99, 0.33, 0.015)),
    ):
        g.parameter(title, default)
        g.describe(title, "", "粒子")
    for label in ("不透明度贴图", "继承源 Alpha", "颜色贴图"):
        g.describe(label, "", "粒子")


def blobs(g, points):
    vox = g.div(g.w, g.int("网格精度", 165, 40, 420))
    data = g.op2("MeshToPoints", {"Mesh": points}, mode="VERTICES")
    sdf = g.op2("PointsToSDFGrid", {"Points": data, "Radius": g.attr(SIZE), "Voxel Size": vox})
    grid = g.op2("SDFGridFillet", {"Grid": sdf, "Iterations": g.int("融合平滑", 4, 0, 16)})
    mesh = g.op2("GridToMesh", {"Grid": grid, "Threshold": 0, "Adaptivity": 0.04})
    mesh = g.op2("SetShadeSmooth", {"Mesh": mesh})
    height = g.control("灯光高度", 0.8, -100, 100, "", "灯光")
    a = g.mul(RAD, g.control("灯光方向", -35, -36000, 36000, "°", "灯光"))
    intensity = g.percentage("灯光强度", 100, 0, 500)
    color = g.parameter("灯光颜色", (1.0, 1.0, 1.0))
    ambient = g.percentage("环境光", 60, 0, 500)
    diffuse = g.percentage("漫反射", 53, 0, 500)
    spec = g.percentage("镜面反射", 96, 0, 500)
    rough = g.percentage("粗糙度", 23, 1, 100)
    metal = g.percentage("金属", 72)
    for label in ("灯光强度", "灯光颜色", "环境光", "漫反射", "镜面反射", "粗糙度", "金属"):
        g.describe(label, "", "灯光")
    normal = g.geo("InputNormal").outputs[0]
    reflection = g.vec("REFLECT", (0, 0, -1), normal)
    rx, ry, _ = g.parts(reflection)
    uv = g.vec("ADD", g.uv_at(g.pos), g.scale(g.combine(rx, ry, 0), 0.33))
    uv = g.vec("MINIMUM", g.vec("MAXIMUM", uv, (0.001, 0.001, 0)), (0.999, 0.999, 0))
    mesh = g.uvmap(mesh, uv)
    light = g.vec("NORMALIZE", g.combine(g.sine(a), g.op("COSINE", a), height))
    broad = g.mul(diffuse, g.clip(g.vec("DOT_PRODUCT", normal, light)))
    bright = g.mul(
        spec, g.pow(g.clip(g.vec("DOT_PRODUCT", reflection, light)), g.div(1, g.mul(rough, rough)))
    )
    fresnel = g.pow(g.inv(g.abs(g.parts(normal)[2])), 3)
    amount = g.clip(g.mul(intensity, g.add(bright, g.mul(0.48, g.mul(metal, fresnel)))))
    tone = g.add(ambient, g.mul(intensity, broad))
    mesh = g.store(mesh, INK, color, "FLOAT_COLOR")
    mesh = g.store(mesh, COVER, amount)
    return g.store(mesh, GAIN, g.minus(g.add(tone, amount), 1.0))


def inputs(g):
    def disc(vertices):
        return g.op2("MeshCircle", {"Vertices": vertices, "Radius": 0.5}, fill_type="NGON")

    square = g.op2("MeshGrid", {"Size X": 1.0, "Size Y": 1.0, "Vertices X": 2, "Vertices Y": 2})
    line = g.set_position(square, g.vec("MULTIPLY", g.pos, (0.13, 1.0, 1.0)))
    star = g.set_position(disc(8), g.scale(g.pos, g.choose(g.op("MODULO", g.index, 2), 1, 0.29)))
    ball = g.op2("MeshIcoSphere", {"Radius": 0.5, "Subdivisions": 2})
    ball = g.op2("SetShadeSmooth", {"Mesh": ball})
    cube = g.op2("MeshCube", {"Size": (0.8, 0.8, 0.8)})
    tetra = g.op2("MeshCone", {"Vertices": 3, "Radius Bottom": 0.58, "Radius Top": 0.0, "Depth": 0.82})
    tetra = g.set_position(tetra, (0.0, 0.0, -0.31), True)
    # links.new prepends to a multi-input. Insert backwards to keep form IDs.
    node = g.geo("GeometryToInstance")
    for mesh in reversed((line, star, ball, disc(3), square, cube, tetra, disc(20))):
        inst = g.store(mesh, CENTER, g.pos, "FLOAT_VECTOR")
        g.wire(inst, node.inputs["Geometry"])
    return node.outputs[0]


def render_points(g, pts):
    uv = g.attr(UV, "FLOAT_VECTOR")
    source, alpha = g.sample("-", uv)
    inherit = g.attr(ALPHA, "BOOLEAN")
    ok = g.switch("BOOLEAN", inherit, True, g.op("GREATER_THAN", alpha, 0.0001))
    rgb = g.attr(INK, "FLOAT_COLOR")
    fraction = g.attr(ORIGIN)
    color = g.vec("ADD", rgb, g.scale(source, fraction))
    pts = g.store(pts, INK, color, "FLOAT_COLOR")
    pts = g.store(pts, FADE, g.inv(g.mul(g.inv(g.attr(FADE)), g.switch("FLOAT", inherit, 1.0, alpha))))
    rotation = materials.node(g.t, "FunctionNodeEulerToRotation", 0)
    g.wire(g.attr(EULER, "FLOAT_VECTOR"), rotation.inputs[0])
    data = g.op2(
        "InstanceOnPoints",
        {
            "Points": pts,
            "Selection": ok,
            "Pick Instance": True,
            "Instance Index": g.attr(FORM, "INT"),
            "Instance": inputs(g),
            "Rotation": rotation.outputs[0],
            "Scale": g.attr(SCALE, "FLOAT_VECTOR"),
        },
    )
    mesh = g.op2("RealizeInstances", {"Geometry": data})
    k = g.attr(KIND, "INT")
    normal = g.geo("InputNormal").outputs[0]
    nz = g.abs(g.parts(normal)[2])
    local = g.attr(CENTER, "FLOAT_VECTOR")
    crop = g.attr(CROP, "FLOAT_VECTOR")
    x, y, size = g.parts(crop)
    tc = g.vec("ADD", g.combine(x, y, 0), g.scale(local, size))
    lens = g.mul(g.op("GREATER_THAN", k, 13.5), g.op("LESS_THAN", k, 18.5))
    bend = g.choose(g.test(k, 15), 0.08, -0.08)
    refract = g.vec("ADD", g.uv_at(g.pos), g.scale(local, bend))
    tex = g.switch("VECTOR", lens, tc, refract)
    tex = g.vec("MULTIPLY", tex, (1.0, 1.0, 0.0))
    mesh = g.uvmap(mesh, tex)
    fade = g.pick(
        k, (1, 1, 1, nz, nz, g.inv(nz), 1, 1, 1, 1, 1, 1, 1, 1, 1, nz, nz, g.inv(nz), 1, 1, 1, nz)
    )
    dim = g.choose(nz, 0.3, 1.0)
    gain = g.pick(k, (1, 1, dim, 1, dim, 1, 1, 1, 1, dim, dim, 1, 1, 1, 1, 1, 0.4, 1, 1, 1, 1, 1))
    mesh = g.store(mesh, GAIN, g.minus(gain, 1.0))
    mesh = g.store(mesh, FADE, g.inv(g.mul(fade, g.inv(g.attr(FADE)))))
    return mesh


def build(g):
    controls(g)
    points = points_source(g, "水滴" if g.kind == "MERCURY" else "粒子发射数据")
    if g.kind == "MERCURY":
        return blobs(g, points)
    mesh = render_points(g, points)
    return g.switch("GEOMETRY", g.boolean("与原始图层合成"), mesh, g.join(g.geometry, mesh))


def write(mesh, pos):
    if len(mesh.vertices) != len(pos):
        mesh.clear_geometry()
        if len(pos):
            mesh.vertices.add(len(pos))
    if len(pos):
        mesh.vertices.foreach_set("co", np.asarray(pos, dtype=np.float32).ravel())


def colors(mesh, a):
    t = a.age_ratio
    start = a.sample("出生颜色")[:, :3]
    end = a.sample("死亡颜色")[:, :3]
    mode = a.ctl.choices("颜色贴图", a.born)
    start[mode == 1] = 0
    end[mode == 2] = 0
    tint = emit.lerp(start, end, t)
    tint[mode == 3] = 0.0
    if (mode == 4).any():
        middle = a.sample("中间颜色")[:, :3]
        rgb = np.where(
            (t < 0.5)[:, None], emit.lerp(start, middle, 2 * t), emit.lerp(middle, end, 2 * t - 1)
        )
        tint[mode == 4] = rgb[mode == 4]
    fraction = np.choose(mode, (0.0, 1.0 - t, t, 1.0, 0.0))
    attr(mesh, ORIGIN, "FLOAT", fraction)
    attr(mesh, INK, "FLOAT_COLOR", np.c_[tint, np.ones(len(t))])


def appearance(mesh, a):
    t = a.age_ratio
    kind = a.ctl.choices("粒子类型", a.born)
    alpha = a.ctl.choices("不透明度贴图", a.born)
    opacity = np.choose(
        alpha,
        (
            1.0,
            np.minimum(1, (1 - t) * 7.0),
            1.0 - t,
            t,
            np.sin(t * np.pi),
            0.5 - 0.5 * np.cos(t * np.pi * 8.0),
        ),
    )
    opacity *= a.sample("最大不透明度") * 0.01
    tex = np.isin(kind, (11, 12, 13, 14, 15, 16, 17, 19, 20, 21))
    yield_size = a.sample("出生大小") * (1.0 - t) + a.sample("死亡大小") * t
    size = yield_size * (1 + (a.noise(21) * 2 - 1) * a.sample("大小差异") * 0.01)
    scales = emit.vec(size, size, size)
    moving = np.isin(kind, (0, 6, 18))
    scales[moving, 1] += np.linalg.norm(a.velocity_now, axis=1)[moving] * 0.065
    direction = np.arctan2(-a.velocity_now[:, 0], a.velocity_now[:, 1])
    align = (a.sample("对齐运动方向") > 0.5) | moving
    rot = np.deg2rad(a.sample("旋转速度") * a.age + a.sample("初始旋转") * (2 * a.noise(22) - 1.0))
    rot[moving] = 0
    euler = emit.vec(0, 0, rot + np.where(align, direction, 0))
    poly = np.isin(kind, (7, 8, 9, 10, 11, 12))
    euler[poly, :2] = emit.vec(rot * (2 * a.noise(23) - 1), rot * (2 * a.noise(24) - 1))[poly, :2]
    scatter = a.sample("纹理散射") * 0.01
    crop = emit.vec(0.5 + (a.noise(25) - 0.5) * scatter, 0.5 + (a.noise(26) - 0.5) * scatter, 1 - scatter)
    attr(mesh, CROP, "FLOAT_VECTOR", crop)
    attr(mesh, KIND, "INT", kind + 1)
    attr(mesh, FORM, "INT", np.take(FORMS, kind))
    attr(mesh, EULER, "FLOAT_VECTOR", euler)
    attr(mesh, SCALE, "FLOAT_VECTOR", scales)
    attr(mesh, COVER, "FLOAT", ~tex)
    attr(mesh, TEXTURE, "FLOAT", tex)
    attr(mesh, ALPHA, "FLOAT", a.sample("继承源 Alpha"))
    attr(mesh, FADE, "FLOAT", 1.0 - opacity)
    w, h = a.ctl.extent
    attr(mesh, UV, "FLOAT_VECTOR", a.start * (1.0 / w, 1.0 / h, 0) + (0.5, 0.5, 0))
    colors(mesh, a)


def mercury(mesh, a):
    t = a.age_ratio
    mode = a.ctl.choices("影响贴图", a.born)
    shape = np.choose(mode, (1 - t, t, np.sin(t * np.pi), np.minimum(1.0, (1 - t) * 6), 1.0))
    scale = (a.sample("出生大小") * (1 - t) + a.sample("死亡大小") * t) * shape
    # Larger neighbouring blobs attract the small ones. Limit the working set
    # with a spatial hash and refresh it deterministically on timeline seeks.
    factor = a.sample("水滴影响") * 0.01
    coords = a.pos.copy()
    if factor.max() > 0 and len(coords) > 1:
        step = max(0.005, float(scale.max()) * 3)
        tiles = np.floor(coords[:, :2] / step).astype(int)
        buckets = {}
        for i, key in enumerate(tiles):
            buckets.setdefault(tuple(key), []).append(i)
        for (u, v), group in buckets.items():
            near = [i for j in (-1, 0, 1) for k in (-1, 0, 1) for i in buckets.get((u + j, v + k), ())]
            delta = a.pos[None, near, :] - a.pos[group, None, :]
            norm = np.linalg.norm(delta, axis=-1)
            reach = 1.5 * (scale[None, near] + scale[group, None])
            strength = np.maximum(0.0, 1 - norm / np.maximum(reach, 0.0001)) ** 2
            strength *= np.maximum(0, scale[None, near] - scale[group, None]) / np.maximum(
                0.001, scale[group, None]
            )
            movement = (delta * strength[:, :, None]).sum(axis=1) / np.maximum(
                0.4, strength.sum(axis=1, keepdims=True)
            )
            coords[group] += movement * factor[group, None]
    write(mesh, coords)
    attr(mesh, SIZE, "FLOAT", scale)


def update(scene, row, m):
    helper = warp.data_object(m.node_group)
    if not helper:
        return
    mesh = helper.data
    ctl = emit.Controls(scene, row, m)
    if "出生率" not in ctl.channels:
        return
    stamp = digest((ctl.signature(), ctl.first, ctl.scale, ctl.time, ctl.extent))
    if mesh.get("bae_particle_stamp") == stamp:
        return
    a = emit.Flight(ctl)
    if not a.count:
        mesh.clear_geometry()
    elif a.metal:
        mercury(mesh, a)
    else:
        write(mesh, a.pos)
        appearance(mesh, a)
    mesh["bae_particle_stamp"] = stamp
    mesh.update()
    mesh.update_tag()
    helper.update_tag()
