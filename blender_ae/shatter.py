# SPDX-License-Identifier: GPL-3.0-or-later
"""Shatter. Solve first contact when input curves change, animate natively thereafter."""

from math import ceil
from zlib import crc32

import numpy as np

from . import fracture, materials, paintdata, references, warp
from .fragments import random_vector, shade
from .simgeo import BACK, COVER, FADE, INK, RAD, selector
from .timing import rate

POS = "bae_shatter_center"
V = "bae_shatter_velocity"
BIRTH = "bae_shatter_birth"
TAG = "bae_shatter_id"
AREA = "bae_shatter_area"
PATTERN = ("玻璃", "砖块", "正方形", "六边形", "三角形", "自定义")
AXES = ("自由", "无", "X", "Y", "Z", "XY", "XZ", "YZ")
TEXTURES = ("图层", "颜色", "着色图层", "图层和不透明度", "颜色和不透明度", "着色图层和不透明度")
FORCE = ("位置", "深度", "半径", "强度")
LAYOUT = ("图案", "重复次数", "方向", "原点", "随机种子", "固定白色拼贴")
COLLISIONS = ("碎片阈值", "反转渐变", *(name + " " + i for i in ("1", "2") for name in FORCE))


def render_wire(g, base, rings, view):
    lines = g.op2("MeshToCurve", {"Mesh": base})
    mesh = g.tube(lines, 0.52 * g.px)
    mesh = g.store(mesh, COVER, 1)
    mesh = g.store(mesh, INK, (0.8, 0.86, 0.92), "FLOAT_COLOR")
    for curve in rings:
        line = g.tube(curve, 1.2 * g.px)
        line = g.store(line, COVER, 1)
        line = g.store(line, INK, (0.01, 0.28, 1.0), "FLOAT_COLOR")
        mesh = g.join(mesh, g.switch("GEOMETRY", g.op("GREATER_THAN", view, 3), None, line))
    return mesh


def surface(g, base, depth):
    cap = g.set_position(base, g.combine(0, 0, g.mul(-1.0, depth)), True)
    rear = g.op2("FlipFaces", {"Mesh": cap})
    side = g.geo("ExtrudeMesh", mode="FACES")
    g.wire(cap, side.inputs["Mesh"])
    side.inputs["Offset Scale"].default_value = 1
    g.wire(g.combine(0, 0, depth), side.inputs["Offset"])
    side.inputs["Individual"].default_value = True
    mesh = g.store(side.outputs["Mesh"], "bae_wall", side.outputs["Side"], "BOOLEAN", "FACE")
    solid = g.join(mesh, rear)
    data = g.switch("GEOMETRY", g.op("GREATER_THAN", depth, 0.000001), base, solid)
    data = g.uvmap(data, g.uv_at(g.pos))
    data = g.store(data, BACK, 1)
    g.map_slot("背面图层")
    tint = g.parameter("材质颜色", (0.38, 0.42, 0.51))
    fade = g.inv(g.percentage("材质不透明度"))
    front = g.option("正面模式", 1, TEXTURES)
    edge = g.option("侧面模式", 2, TEXTURES)
    back = g.option("背面模式", 1, TEXTURES)
    z = g.parts(g.geo("InputNormal").outputs[0])[2]
    mode = g.switch("INT", g.op("LESS_THAN", z, 0), front, back)
    mode = g.switch("INT", g.attr("bae_wall", "BOOLEAN"), mode, edge)
    alpha = g.mul(g.op("GREATER_THAN", mode, 3), fade)
    cover = g.pick(mode, (0, 1, 0.5, 0, 1, 0.5))
    data = g.store(data, COVER, cover, "FLOAT", "FACE")
    data = g.store(data, INK, tint, "FLOAT_COLOR", "FACE")
    return g.store(data, FADE, alpha, "FLOAT", "FACE")


def build(g):
    view = g.option("视图", 1, ("已渲染", "正视线框", "线框", "正视线框和力场", "线框和力场"))
    show = g.option("渲染", 1, ("全部", "未破碎图层", "碎片"))
    g.fixed(g.option("图案", 1, PATTERN))
    g.map_slot("自定义碎片图")
    g.fixed(g.boolean("固定白色拼贴", True))
    g.fixed(g.int("重复次数", 15, 1, 80))
    g.fixed(g.control("方向", 0, -360.0, 360.0, "°"))
    g.fixed(g.point("原点", 0.0, 0.0))
    depth = g.control("挤出深度", 0.07, 0, 200, "m")
    seed = g.fixed(g.int("随机种子", 1, 0, 1000000))
    for label in (*LAYOUT, "挤出深度"):
        g.describe(label, "", "形状")
    rings = []
    for i in ("1", "2"):
        group = "力 " + i
        center = g.point("位置 " + i, 0.0, 0.0)
        g.describe("位置 " + i, "m", group)
        z = g.control("深度 " + i, 0.18 if i == "1" else 0, -100, 100, "m", group)
        r = g.control("半径 " + i, g.w * 0.22 if i == "1" else 0, 0, 1000, "m", group)
        g.control("强度 " + i, 4, -1000, 1000, "m/s", group)
        section = g.op("SQRT", g.maximum(0, g.minus(g.mul(r, r), g.mul(z, z))))
        ring = g.op2("CurvePrimitiveCircle", {"Resolution": 144, "Radius": section}, mode="RADIUS")
        rings.append(g.set_position(ring, g.vec("ADD", center, (0, 0, 0.01)), True))
    g.control("碎片阈值", 100, 0, 100, "%", "渐变")
    g.map_slot("渐变图层")
    g.fixed(g.boolean("反转渐变"))
    g.describe("反转渐变", "", "渐变")
    spin = g.mul(RAD, g.control("旋转速度", 240, -36000, 36000, "°/s"))
    axis = g.option("翻滚轴", 1, AXES)
    noise = g.percentage("随机量", 10)
    friction = g.control("黏度", 0.35, 0, 100)
    variation = g.percentage("质量差异", 30)
    gravity = g.control("重力", 3, -1000, 1000, "m/s²")
    az = g.mul(RAD, g.control("重力方向", 180, -36000, 36000, "°"))
    el = g.mul(RAD, g.control("重力倾角", 0, -90, 90, "°"))
    for label in ("旋转速度", "翻滚轴", "随机量", "黏度", "质量差异", "重力", "重力方向", "重力倾角"):
        g.describe(label, "", "物理")
    base = warp.point_source(g, [])
    base.node.label = "碎片轮廓与初始速度"
    base.node.inputs["Object"].default_value.name = "碎片初始数据"
    base.node.inputs["Object"].default_value.data.name = "碎片轮廓"
    data = surface(g, base, depth)
    c = g.vec("ADD", g.attr(POS, "FLOAT_VECTOR"), g.combine(0, 0, g.mul(-0.5, depth)))
    velocity = g.attr(V, "FLOAT_VECTOR")
    idx = g.attr(TAG, "INT")
    dt = g.minus(g.time(), g.attr(BIRTH))
    hit = g.op("GREATER_THAN", dt, -0.00001)
    visible = g.pick(show, (1, g.inv(hit), hit))
    data = g.op2("DeleteGeometry", {"Geometry": data, "Selection": g.inv(visible)}, domain="POINT")
    dt = g.maximum(dt, 0)
    # Exact integration of gravity and linear drag, with a stable zero-drag branch.
    use_drag = g.op("GREATER_THAN", friction, 0.0001)
    damp = g.div(g.inv(g.op("EXPONENT", g.mul(-1, g.mul(friction, dt)))), friction)
    travel = g.switch("FLOAT", use_drag, dt, damp)
    fall = g.switch("FLOAT", use_drag, g.mul(0.5, g.mul(dt, dt)), g.div(g.minus(dt, travel), friction))
    gravity_vec = g.combine(
        g.mul(g.sine(az), g.op("COSINE", el)), g.mul(g.op("COSINE", az), g.op("COSINE", el)), g.sine(el)
    )
    accel = g.scale(gravity_vec, g.mul(gravity, fall))
    mass = g.choose(variation, 1, g.minimum(5.0, g.op("INVERSE_SQRT", g.maximum(0.001, g.attr(AREA)))))
    speed = g.vec("LENGTH", velocity)
    perturb = g.scale(random_vector(g, idx, seed), g.mul(noise, speed))
    motion = g.scale(g.vec("ADD", velocity, perturb), g.mul(travel, mass))
    axes = g.pick(
        axis,
        ((1, 1, 1), (0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0), (1, 0, 1), (0, 1, 1)),
        "VECTOR",
    )
    random = random_vector(g, idx, g.add(42, seed))
    rate_factor = g.add(1.0, g.mul(noise, g.random(idx, g.add(13, seed), -1.0, 1.0)))
    angles = g.scale(
        g.vec("NORMALIZE", g.vec("MULTIPLY", axes, random)),
        g.mul(g.mul(travel, spin), g.mul(mass, rate_factor)),
    )
    local = g.spin(g.vec("SUBTRACT", g.pos, c), angles)
    data = g.set_position(data, g.vec("ADD", g.vec("ADD", local, c), g.vec("ADD", motion, accel)))
    rendered = shade(g, data, g.percentage("明暗", 60), "FACE")
    wirebase = g.switch("GEOMETRY", g.test(g.op("MODULO", view, 2), 0), data, base)
    return g.switch("GEOMETRY", g.test(view, 1), render_wire(g, wirebase, rings, view), rendered)


def source(scene, row, t, i):
    key = t.get(selector(i), references.NONE)
    src = row if key == references.LOCAL else scene.bae.layers.get(key)
    if not src or not src.obj:
        return None, None
    mat = materials.tree_for(src.obj)
    node = mat.nodes.get("BA.Image") if mat else None
    if node and node.image:
        image = node.image
        return (image.as_pointer(), image.filepath_raw, tuple(image.size), image.get("bae_exr_path")), image
    color = tuple(src.obj.color)
    return color, color


def pixels(pic):
    if isinstance(pic, tuple):
        return np.array([[pic]], np.float32)
    if pic.source == "MOVIE":
        from . import film

        return film.pixels(pic, 0).astype(np.float32) / 255
    from . import fill

    return fill.source_data(pic)


def grid(pic, limit=192):
    data = pixels(pic)
    h, w = data.shape[:2]
    if max(w, h) <= limit:
        return data
    scale = limit / max(w, h)

    def at(n):
        return np.minimum(n - 1, ((np.arange(max(1, round(n * scale))) + 0.5) / scale).astype(int))

    return data[at(h)[:, None], at(w)]


def attr(mesh, name, kind, value):
    item = mesh.attributes.get(name) or mesh.attributes.new(name, kind, "POINT")
    dtype = np.int32 if kind == "INT" else np.float32
    item.data.foreach_set(
        {"FLOAT_VECTOR": "vector", "FLOAT_COLOR": "color"}.get(kind, "value"),
        np.asarray(value, dtype=dtype).ravel(),
    )


def digest(value):
    return format(crc32(repr(value).encode()), "08x")


def sampling(channels, first, speed, length):
    curves = {name: ch.fcurves() for name, ch in channels.items()}
    defaults = {name: ch.values() for name, ch in channels.items()}
    last = (max if speed > 0 else min)(
        (point.co.x for curveset in curves.values() for f in curveset for point in f.keyframe_points),
        default=first,
    )
    sign = 1 if speed > 0 else -1
    count = max(0, min(ceil((last - first) * sign), ceil(length)))
    times = np.linspace(0, count * sign, min(count, 3600) + 1)
    for d in times:

        def val(key):
            values = defaults[key].copy()
            for f in curves[key]:
                if f.array_index < len(values):
                    values[f.array_index] = f.evaluate(first + d)
            return values if len(values) > 1 else values[0]

        forces = [
            (*val("位置 " + i), val("深度 " + i), val("半径 " + i), val("强度 " + i)) for i in ("1", "2")
        ]
        yield d / speed, val("碎片阈值") * 0.01, forces


def update(scene, row, mod):
    """No simulation cache on disk. Seeking, copying and stretching are deterministic."""
    t = mod.node_group
    helper = warp.data_object(t)
    if not helper:
        return
    mesh = helper.data
    channels = {ch.label: ch for _, ch in materials.mod_controls(mod) if ch.label in (*LAYOUT, *COLLISIONS)}
    if len(channels) != len(LAYOUT) + len(COLLISIONS):
        return
    w, h = row.obj["bae_size"]

    def value(label):
        return channels[label].values()[0]

    custom_id, custom = source(scene, row, t, 0)
    grad_id, grad = source(scene, row, t, 1)
    shape = digest((w, h, custom_id, [channels[label].values() for label in LAYOUT]))
    speed = row.stretch * 0.01 * rate(scene)
    sig = digest(
        (
            shape,
            grad_id,
            row.origin,
            row.end,
            speed,
            [paintdata.signature(channels[label]) for label in COLLISIONS],
        )
    )
    if mesh.get("bae_shatter_sig") == sig:
        return
    if mesh.get("bae_shatter_shape") != shape:
        kind = round(value("图案"))
        if kind == 6 and custom is not None:
            parts = fracture.custom(w, h, grid(custom), bool(value("固定白色拼贴")))
        else:
            parts = fracture.tiles(
                w,
                h,
                kind,
                round(value("重复次数")),
                value("方向"),
                channels["原点"].values(),
                round(value("随机种子")),
            )
        points, faces, ids, centers, area, locked = fracture.polygon_data(parts)
        if not points:
            raise ValueError("碎片图中没有可以使用的形状")
        mesh.clear_geometry()
        mesh.from_pydata(points, [], faces)
        attr(mesh, POS, "FLOAT_VECTOR", centers[ids])
        attr(mesh, TAG, "INT", ids)
        attr(mesh, AREA, "FLOAT", (area / area.mean())[ids])
        attr(mesh, "bae_fixed", "FLOAT", locked[ids])
        mesh["bae_shatter_shape"] = shape
        points = np.asarray(points)
    else:
        n = len(mesh.vertices)
        points = np.empty((n, 3), np.float32)
        ids = np.empty(n, np.int32)
        centers = np.empty_like(points)
        locked = np.empty(n, np.float32)
        mesh.vertices.foreach_get("co", points.ravel())
        mesh.attributes[TAG].data.foreach_get("value", ids)
        mesh.attributes[POS].data.foreach_get("vector", centers.ravel())
        mesh.attributes["bae_fixed"].data.foreach_get("value", locked)
        first = np.flatnonzero(np.r_[True, ids[:-1] != ids[1:]])
        centers = centers[first]
        locked = locked[first] > 0.5
    gradient = np.ones(len(centers))
    if grad is not None:
        image = pixels(grad)
        y, x = image.shape[:2]
        u = ((centers[:, 0] / w + 0.5) * x).astype(int).clip(0, x - 1)
        v = ((centers[:, 1] / h + 0.5) * y).astype(int).clip(0, y - 1)
        gradient = (image[v, u, :3] @ np.array([0.2126, 0.7152, 0.0722])).clip(0, 1)
        if value("反转渐变"):
            gradient = 1 - gradient
    timeline = sampling(
        {k: channels[k] for k in COLLISIONS},
        row.origin,
        speed,
        row.end - row.origin if speed > 0 else row.origin + 1 - row.first,
    )
    when, vel = fracture.impacts(points, ids, centers, locked, gradient, timeline)
    attr(mesh, BIRTH, "FLOAT", when[ids])
    attr(mesh, V, "FLOAT_VECTOR", vel[ids])
    mesh["bae_shatter_sig"] = sig
    mesh.update()
    mesh.update_tag()
    helper.update_tag()
