# SPDX-License-Identifier: GPL-3.0-or-later
"""Cards, spheres and flying shards. All animation is evaluated in layer space."""

from itertools import permutations
from math import pi

from .projector import vector_mix
from .simgeo import BACK, COVER, GAIN, INK, RAD, ROOT_ALPHA, UV

CENTER = "bae_piece_origin"
GRAY = (0.2126, 0.7152, 0.0722)


def split(g, data):
    data = g.op2("SplitEdges", {"Mesh": data})
    data = g.store(data, CENTER, g.pos, "FLOAT_VECTOR", "FACE")
    return data, g.attr(CENTER, "FLOAT_VECTOR"), g.geo("InputMeshIsland").outputs[0]


def permute(g, vector, labels, actions, option):
    """Share common prefixes when the user switches the transform order."""
    orders = list(permutations(range(3)))
    mode = g.start.outputs.get(option) or g.option(
        option, 1, tuple(" → ".join(labels[i] for i in order) for order in orders)
    )
    steps = {(): vector}

    def result(order):
        if order not in steps:
            steps[order] = actions[order[-1]](result(order[:-1]))
        return steps[order]

    return g.pick(mode, [result(order) for order in orders], "VECTOR")


def cards(g):
    mode = g.option("行和列", 1, ("独立", "列跟随行"))
    ny = g.int("行", 10, 1, 1000)
    nx = g.int("列", 16, 1, 1000)
    data, c, _ = split(g, g.grid(g.switch("INT", g.test(mode, 2), nx, ny), ny))
    data = g.uvmap(data, g.uv_at(g.pos))
    data = g.store(data, BACK, 1)
    g.sample("背面图层", None, optional=True)
    choices = ["无"]
    source = [0.0]
    for i in ("1", "2"):
        color, alpha = g.sample("渐变图层 " + i, g.uv_at(c), optional=True)
        for name, value in zip(
            ("强度", "红色", "绿色", "蓝色", "Alpha"),
            (g.vec("DOT_PRODUCT", color, GRAY), *g.parts(color), alpha),
        ):
            choices.append(name + " " + i)
            source.append(g.minus(g.mul(value, 2.0), 1.0))

    def prop(axis, name, multiplier, offset, unit, limit):
        label = axis + " " + name
        pick = g.option(label + "来源", 1, choices)
        g.describe(label + "来源", "", label)
        k = g.control(label + "倍增", multiplier, -limit, limit, unit, label)
        d = g.control(label + "偏移", offset, -limit, limit, unit, label)
        return g.add(d, g.mul(g.pick(pick, source), k))

    delta = g.combine(*(prop(a, "位置", 1, 0, "m", 1000) for a in "XYZ"))
    angles = [g.mul(RAD, prop(a, "旋转", 90, 0, "°", 36000)) for a in "XYZ"]
    scale = g.combine(*(g.mul(0.01, prop(a, "缩放", 100, 100, "%", 5000)) for a in "XY"), 1.0)

    def axis(i):
        def rotate(v):
            n = g.make("VectorRotate")
            n.rotation_type = "XYZ"[i] + "_AXIS"
            g.wire(v, n.inputs["Vector"])
            g.wire(angles[i], n.inputs["Angle"])
            return n.outputs[0]

        return rotate

    def rotate(v):
        return permute(g, v, "XYZ", [axis(i) for i in range(3)], "旋转顺序")

    local = g.vec("SUBTRACT", g.pos, c)
    shifted = permute(
        g,
        local,
        ("缩放", "旋转", "位置"),
        (lambda v: g.vec("MULTIPLY", v, scale), rotate, lambda v: g.vec("ADD", v, delta)),
        "变换顺序",
    )
    data = g.set_position(data, g.vec("ADD", c, shifted))
    return shade(g, data, g.percentage("明暗", 0, -100, 100))


def shade(g, data, amount, domain="POINT"):
    normal = g.geo("InputNormal").outputs[0]
    edge = g.inv(g.abs(g.parts(normal)[2]))
    return g.store(data, GAIN, g.mul(-1, g.mul(edge, amount)), domain=domain)


def random_vector(g, index, seed):
    return g.combine(*(g.random(index, g.add(seed, i), -1.0, 1.0) for i in range(3)))


def colors(g, uv, spacing):
    mode = g.option("取色", 1, ("清晰", "中等", "平滑"))
    radius = g.mul(g.pick(mode, (0, 0.24, 0.48)), spacing)
    color, opaque = g.sample("-", uv)
    total = g.scale(color, 2.0)
    for x, y in [(-1, -1), (-1, 1), (1, -1), (1, 1)]:
        c, a = g.sample("-", g.vec("ADD", uv, g.scale((x / g.w, y / g.h, 0), radius)))
        opaque = g.minimum(opaque, a)
        total = g.vec("ADD", total, c)
    return g.scale(total, 1 / 6), g.op("GREATER_THAN", opaque, 0.99999)


def balls(g):
    grid, spacing = g.cells(g.control("网格间距", 8, 0.1, 2048, "px"), 24000)
    size = g.percentage("滚珠大小", 100, 0, 2000)
    uv = g.uv_at(g.pos)
    color, visible = colors(g, uv, spacing)
    shade_amount = g.percentage("明暗", 70, -100, 100)
    scatter = g.control("散射", 0, 0, 100000, "px")
    scatter_motion = g.mul(RAD, g.control("散射运动", 0, -36000, 36000, "°"))
    strength = g.control("置换", 0, -100000, 100000, "px")
    mode = g.option(
        "置换属性", 4, ("红色", "绿色", "蓝色", "亮度", "饱和度", "半径", "菱形", "RGB", "球面化")
    )
    angle = g.mul(RAD, g.control("扭曲角度", 0, -36000, 36000, "°"))
    twist = g.option(
        "扭曲属性",
        1,
        (
            "X 轴",
            "Y 轴",
            "中心 X",
            "中心 Y",
            "半径",
            "随机",
            "红色",
            "绿色",
            "蓝色",
            "亮度",
            "菱形",
            "矩形",
            "陀螺",
        ),
    )
    axis = g.option("旋转轴", 2, ("X", "Y", "Z", "XY", "XZ", "YZ", "XYZ", "X15Z", "XY15Z"))
    rotation = g.mul(RAD, g.control("旋转", 0, -36000, 36000, "°"))
    seed = g.int("随机种子", 1, 0, 100000)
    x, y, _ = g.parts(g.vec("MULTIPLY", g.pos, (2 / g.w, 2 / g.h, 0)))
    ax, ay = g.abs(x), g.abs(y)
    radius = g.clip(g.radius(x, y))
    diamond = g.clip(g.add(ax, ay))
    r, v, b = g.parts(color)
    lum = g.vec("DOT_PRODUCT", color, GRAY)
    sat = g.inv(g.div(g.minimum(r, g.minimum(v, b)), g.maximum(0.0001, g.maximum(r, g.maximum(v, b)))))
    dz = g.pick(mode, (r, v, b, lum, sat, radius, diamond, 0, 0))
    disp = g.switch("VECTOR", g.test(mode, 8), g.combine(0, 0, dz), color)
    delta = g.scale(disp, g.mul(strength, g.px))
    # Map longitude and latitude onto the entire sphere.
    a = g.mul(x, pi)
    c = g.mul(y, pi * 0.5)
    globe = g.scale(
        g.combine(
            g.mul(g.sine(a), g.op("COSINE", c)), g.sine(c), g.mul(g.op("COSINE", a), g.op("COSINE", c))
        ),
        min(g.w, g.h) * 0.5,
    )
    coord = g.switch(
        "VECTOR",
        g.test(mode, 9),
        g.vec("ADD", g.pos, delta),
        vector_mix(g, g.mul(0.01, strength), g.pos, globe),
    )
    k = g.pick(
        twist,
        (
            x,
            y,
            ax,
            ay,
            g.inv(radius),
            g.random(g.index, seed),
            g.inv(r),
            g.inv(v),
            g.inv(b),
            g.inv(lum),
            g.inv(diamond),
            g.inv(g.maximum(ax, ay)),
            1,
        ),
    )
    factors = g.pick(
        axis,
        (
            (1, 0, 0),
            (0, 1, 0),
            (0, 0, 1),
            (1, 1, 0),
            (1, 0, 1),
            (0, 1, 1),
            (1, 1, 1),
            (1, 0, 15),
            (1, 1, 15),
        ),
        "VECTOR",
    )
    twist_amount = g.scale(g.switch("VECTOR", g.test(twist, 13), factors, (1, 5, 0)), g.mul(k, angle))
    coord = g.spin(coord, g.vec("ADD", g.scale(factors, rotation), twist_amount))
    scatter_vector = random_vector(g, g.index, g.add(seed, 19))
    circ = g.spin(scatter_vector, g.scale(random_vector(g, g.index, g.add(seed, 8)), scatter_motion))
    coord = g.vec("ADD", coord, g.scale(circ, g.mul(scatter, g.px)))
    points = g.op2("MeshToPoints", {"Mesh": grid}, mode="FACES")
    points = g.store(points, UV, uv, "FLOAT_VECTOR")
    points = g.store(points, INK, color, "FLOAT_COLOR")
    points = g.store(points, COVER, 1)
    points = g.store(points, ROOT_ALPHA, 1)
    points = g.store(points, "bae_opaque", visible, "BOOLEAN")
    points = g.set_position(points, coord)
    detail = g.switch("INT", g.op("GREATER_THAN", g.div(spacing, g.px), 20.0), 2, 3)
    ball = g.op2("MeshIcoSphere", {"Radius": g.mul(0.5, g.mul(spacing, size)), "Subdivisions": detail})
    ball = g.op2("SetShadeSmooth", {"Mesh": ball})
    data = g.op2(
        "InstanceOnPoints",
        {"Points": points, "Instance": ball, "Selection": g.attr("bae_opaque", "BOOLEAN")},
    )
    data = g.op2("RealizeInstances", {"Geometry": data})
    return shade(g, g.uvmap(data), shade_amount)


def polly(g):
    force = g.mul(g.px, g.control("力", 200, -100000, 100000, "px/s"))
    gravity = g.mul(g.px, g.control("重力", 300, -100000, 100000, "px/s²"))
    spin = g.mul(RAD, g.control("旋转速度", 180, -36000, 36000, "°/s"))
    origin = g.point("力中心", 0, 0)
    direction = g.percentage("方向随机量", 25)
    speed = g.percentage("速度随机量", 40)
    spacing = g.fixed(g.control("网格间距", 10, 1, 2048, "px"))
    mode = g.option("物体", 2, ("多边形", "带纹理的多边形", "正方形", "带纹理的正方形"))
    seed = g.int("随机种子", 1, 0, 100000)
    data, _ = g.cells(spacing)
    tri = g.op2("Triangulate", {"Mesh": data})
    data, c, idx = split(g, g.switch("GEOMETRY", g.op("LESS_THAN", mode, 3), data, tri))
    textured = g.op("MODULO", mode, 2)
    data = g.uvmap(data, g.uv_at(g.switch("VECTOR", textured, g.pos, c)))
    v = g.vec("NORMALIZE", g.vec("SUBTRACT", c, origin))
    noise = random_vector(g, idx, seed)
    v = g.vec("NORMALIZE", vector_mix(g, direction, v, noise))
    t = g.maximum(0, g.time())
    move = g.scale(
        v, g.mul(g.mul(t, force), g.add(1, g.mul(speed, g.random(idx, g.add(seed, 17), -1.0, 1.0))))
    )
    drop = g.mul(-0.5, g.mul(gravity, g.mul(t, t)))
    angles = g.scale(random_vector(g, idx, g.add(seed, 9)), g.mul(spin, t))
    local = g.spin(g.vec("SUBTRACT", g.pos, c), angles)
    return g.set_position(
        data, g.vec("ADD", g.vec("ADD", local, c), g.vec("ADD", move, g.combine(0, drop, 0)))
    )


def build(g):
    return {"CARD_DANCE": cards, "BALL_ACTION": balls, "PIXEL_POLLY": polly}[g.kind](g)
