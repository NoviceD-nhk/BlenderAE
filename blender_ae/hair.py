# SPDX-License-Identifier: GPL-3.0-or-later
"""CC Hair approximation with deterministic follicles and tapered 3D strands."""

from . import materials
from .fragments import GRAY, random_vector
from .projector import vector_mix
from .simgeo import COVER, FADE, GAIN, INK, RAD, ROOT_ALPHA, UV


def map_height(g, slot, coord, prop):
    color, alpha = g.sample(slot, coord)
    rgb = g.parts(color)
    hsv = materials.node(g.t, "FunctionNodeSeparateColor", 0)
    hsv.mode = "HSV"
    g.wire(color, hsv.inputs[0])
    high = g.maximum(rgb[0], g.maximum(rgb[1], rgb[2]))
    low = g.minimum(rgb[0], g.minimum(rgb[1], rgb[2]))
    return g.pick(
        prop,
        (
            *rgb,
            alpha,
            g.vec("DOT_PRODUCT", color, GRAY),
            g.mul(0.5, g.add(high, low)),
            hsv.outputs[0],
            hsv.outputs[1],
        ),
    )


def root_direction(g, uv, seed):
    strength = g.percentage("贴图强度", 100, -10000, 10000)
    prop = g.option("贴图属性", 5, ("红色", "绿色", "蓝色", "Alpha", "明亮度", "亮度", "色相", "饱和度"))
    softness = g.control("贴图柔和度", 2, 0, 2048, "px")
    noise = g.percentage("添加杂色", 26, 0, 1000)
    pitch = g.add(1, softness)
    step = g.mul(g.px, pitch)
    # Centred differences are taken independently at each root, never at the tips.
    heights = []
    for i, d in enumerate(((1 / g.w, 0, 0), (-1 / g.w, 0, 0), (0, 1 / g.h, 0), (0, -1 / g.h, 0))):
        coord = g.vec("ADD", uv, g.scale(d, step))
        heights.append(map_height(g, "贴图图层" if i == 0 else 0, coord, prop))
    scale = g.mul(strength, g.div(42.0, pitch))
    slope = g.combine(
        g.mul(scale, g.minus(heights[1], heights[0])), g.mul(scale, g.minus(heights[3], heights[2])), 1.0
    )
    for label in ("贴图强度", "贴图属性", "贴图柔和度", "添加杂色"):
        g.describe(label, "", "毛流贴图")
    return g.vec("NORMALIZE", g.vec("ADD", slope, g.scale(random_vector(g, g.index, seed), noise)))


def shading(g, curve):
    height = g.control("灯光高度", 1, -100, 100, "", "灯光")
    a = g.mul(RAD, g.control("灯光方向", -40, -36000, 36000, "°", "灯光"))
    ambient = g.percentage("环境光", 72, 0, 500)
    diffuse = g.percentage("漫反射", 40, 0, 500)
    spec = g.percentage("镜面反射", 18, 0, 500)
    rough = g.percentage("粗糙度", 40, 1)
    for name in ("环境光", "漫反射", "镜面反射", "粗糙度"):
        g.describe(name, "", "明暗")
    tangent = g.geo("InputTangent").outputs[0]
    light = g.vec("NORMALIZE", g.combine(g.sine(a), g.op("COSINE", a), height))
    half = g.vec("NORMALIZE", g.vec("ADD", light, (0.0, 0.0, 1.0)))

    def response(v):
        cosine = g.vec("DOT_PRODUCT", tangent, v)
        return g.clip(g.inv(g.mul(cosine, cosine)))

    broad = g.mul(diffuse, g.op("SQRT", response(light)))
    bright = g.mul(spec, g.pow(response(half), g.div(2, g.mul(rough, rough))))
    return g.store(curve, GAIN, g.minus(g.add(ambient, g.add(broad, bright)), 1.0))


def build(g):
    length = g.control("长度", 32, 0.01, 10000, "px")
    radius = g.control("粗细", 0.85, 0.01, 1000, "px")
    weight = g.percentage("重量", 55, -2000, 2000)
    constant = g.boolean("恒定质量")
    density = g.control("密度", 40, 0, 20000, "根/千像素")
    seed = g.int("随机种子", 1, 0, 100000)
    uv = g.uv_at(g.pos)
    direction = root_direction(g, uv, seed)
    tint = g.parameter("毛发颜色", (0.19, 0.084, 0.042))
    inherited = g.percentage("颜色继承", 85)
    opacity = g.percentage("毛发不透明度", 100)
    for name in ("毛发颜色", "颜色继承", "毛发不透明度"):
        g.describe(name, "", "毛发颜色")
    color, alpha = g.sample("-", uv)
    color = vector_mix(g, inherited, tint, color)
    count = g.minimum(28000, g.mul(0.001 * g.size[0] * g.size[1], density))
    position = g.vec("MULTIPLY", random_vector(g, g.index, g.add(19, seed)), (g.w * 0.5, g.h * 0.5, 0))
    pts = g.op2("Points", {"Count": count, "Position": position})
    pts = g.op2(
        "DeleteGeometry", {"Geometry": pts, "Selection": g.op("LESS_THAN", alpha, 0.001)}, domain="POINT"
    )
    pts = g.store(pts, UV, uv, "FLOAT_VECTOR")
    pts = g.store(pts, "bae_grow", direction, "FLOAT_VECTOR")
    pts = g.store(pts, INK, color, "FLOAT_COLOR")
    strand = g.op2("CurvePrimitiveLine", {"Start": (0, 0, 0), "End": (0, 0, 1)})
    detail = g.int("分段", 9, 3, 25)
    strand = g.op2("ResampleCurve", {"Curve": strand, "Count": detail})
    group = g.op2("InstanceOnPoints", {"Points": pts, "Instance": strand})
    curves = g.op2("RealizeInstances", {"Geometry": group})
    factor = g.geo("SplineParameter").outputs[0]
    base = g.vec("MULTIPLY_ADD", g.attr(UV, "FLOAT_VECTOR"), (g.w, g.h, 0), (-0.5 * g.w, -0.5 * g.h, 0))
    mass = g.switch("FLOAT", constant, g.mul(1 / 28.0, g.mul(length, radius)), 1.0)
    bend = g.mul(-1, g.mul(factor, g.mul(mass, weight)))
    v = g.vec("NORMALIZE", g.vec("ADD", g.attr("bae_grow", "FLOAT_VECTOR"), g.combine(0, bend, 0)))
    arc = g.scale(v, g.mul(g.px, g.mul(length, factor)))
    curves = g.set_position(curves, g.vec("ADD", base, arc))
    curves = shading(g, curves)
    curves = g.op2("SetCurveRadius", {"Curve": curves, "Radius": g.inv(g.mul(0.94, g.mul(factor, factor)))})
    mesh = g.tube(curves, g.mul(g.px, radius), 4)
    mesh = g.store(mesh, COVER, 1.0)
    mesh = g.store(mesh, FADE, g.inv(opacity))
    mesh = g.store(mesh, ROOT_ALPHA, 1.0)
    return g.uvmap(mesh)
