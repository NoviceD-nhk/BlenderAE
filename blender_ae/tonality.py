# SPDX-License-Identifier: GPL-3.0-or-later
"""Tone operations on unassociated, scene-linear RGB and on alpha.

Both the material and adjustment paths use these functions. The channel
picker controls visibility; switching it never loses the other four curves.
"""

CHANNELS = ("RGB", "红色", "绿色", "蓝色", "Alpha")
PREFIX = ("", "红色", "绿色", "蓝色", "Alpha ")
STOPS = ("输入黑色", "输入白色", "灰度系数", "输出黑色", "输出白色")
CLIP = ("剪切以输出黑色", "剪切以输出白色")
KINDS = {"LEVELS", "LEVELS_RGB", "CURVES"}
MAPPING = "BA.ToneRGB"
ALPHA = "BA.ToneAlpha"
SELECTIVE = ("色相与饱和度", "色相与色相", "色相与亮度", "亮度与饱和度", "饱和度与饱和度")
HUE_AXES = range(5, 8)
SECTION = "色相饱和度曲线"


def mapping_name(index):
    if 5 <= index < 10:
        return "BA.ToneSelect" + str(index - 5)
    return ALPHA if index == 4 else MAPPING


def rgb_count(t):
    return 4 if t.get("bae_lumetri") else 5


def registered(t):
    return t.get("bae_curves") or t.get("bae_lumetri")


def levels(g):
    from .basic_color import describe

    g.t["bae_levels"] = True
    individual = g.kind == "LEVELS_RGB"
    g.option("通道", 1, CHANNELS)
    sets = []
    for i, (channel, prefix) in enumerate(zip(CHANNELS, PREFIX)):
        values = []
        for suffix, default in zip(STOPS, (0, 1, 1, 0, 1)):
            name = prefix + suffix
            gamma = suffix == STOPS[2]
            values.append(g.parameter(name, default, 0.1 if gamma else -32, 10 if gamma else 32))
            describe(
                g,
                name,
                step=0.01 if gamma else 1 / 255,
                section=channel if individual else "",
                show="" if individual else f"通道={i + 1}",
            )
        sets.append(values)
    # Blender shaders and the compositor operate in float, even on footage
    # stored as 8-bit. The third choice keeps negative and HDR values.
    black, white = [g.test(g.option(k, 3, ("打开", "关闭", "为 32 bpc 颜色关闭")), 1) for k in CLIP]

    def transfer(x, controls):
        left, right, gamma, lo, hi = controls
        delta = g.minus(right, left)
        divisor = g.choose(g.op("LESS_THAN", g.abs(delta), 0.000001), delta, 0.000001)
        u = g.div(g.minus(x, left), divisor)
        u = g.choose(black, u, g.maximum(u, 0))
        u = g.choose(white, u, g.minimum(u, 1))
        # A signed continuation avoids invalid pow() on negative HDR samples.
        exp = g.div(1, g.maximum(0.1, gamma))
        v = g.mul(g.op("SIGN", u), g.pow(g.abs(u), exp))
        return g.add(lo, g.mul(g.minus(hi, lo), v))

    color = g.combine(*(transfer(transfer(x, sets[0]), one) for x, one in zip(g.parts(g.color), sets[1:4])))
    g.opacity = g.clip(transfer(g.opacity, sets[4]))
    return color


def curves(g):
    from .basic_color import describe

    g.t["bae_curves"] = True
    g.option("通道", 1, CHANNELS)
    strength = g.parameter("强度", 1)
    describe(g, "强度", step=0.005)
    rgb = g.make("RGBCurve", strength, g.color)
    alpha = g.make("FloatCurve", strength, g.opacity)
    for node, name, label in ((rgb, MAPPING, "RGB 曲线"), (alpha, ALPHA, "Alpha 曲线")):
        node.name = name
        node.label = label
        node.mapping.initialize()
        # Native curve tables span 256 intervals. Align them with all 256
        # byte codes 0..255, even for alternating black/white AMP samples.
        node.mapping.clip_max_x = 256 / 255
        node.mapping.update()
        node.width = 255
    g.opacity = g.clip(alpha.outputs[0])
    return rgb.outputs[0]


def curve(t, index):
    node = t.nodes.get(mapping_name(index))
    if not node or not hasattr(node, "mapping"):
        raise ValueError("曲线节点已在节点编辑器中更改")
    mapping = node.mapping
    return mapping, mapping.curves[(3, 0, 1, 2)[index] if index < 4 else 0]


def set_points(t, index, values, style="AUTO"):
    mapping, c = curve(t, index)
    points = c.points
    while len(points) > 2:
        points.remove(points[-2])
    for point, pos in zip(points, (values[0], values[-1])):
        point.location = pos
        point.handle_type = style
    for x, y in values[1:-1]:
        points.new(x, y).handle_type = style
    mapping.update()
    t["bae_curve_version"] = t.get("bae_curve_version", 0) + 1
    t.update_tag()


def reset(t):
    from . import curve_motion

    for index in range(rgb_count(t)):
        curve_motion.discard(t, index)
        set_points(t, index, [(0, 0), (1, 1)])
    if t.get("bae_lumetri"):
        for index in range(5, 10):
            curve_motion.discard(t, index)
            set_points(t, index, [(0, 0.5), (1, 0.5)])
