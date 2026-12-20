# SPDX-License-Identifier: GPL-3.0-or-later
"""Pull a layer's source UVs back through editable, ordered spatial effects.

Mapping nodes are on a separate reverse path. A displacement therefore acts
on earlier procedural textures, never on a generator placed AFTER it, and
does not introduce a dependency cycle into the forward color chain.
"""

from math import pi, tau

import bpy

from . import catalog, materials
from .deform import Graph, new_socket
from .shaderfx import Shader


class Spatial(Shader):
    def __init__(self, t, kind):
        Graph.__init__(self, t)
        self.kind = kind
        self._xy = None
        self.alpha = False
        t["bae_mapping"] = True
        new_socket(t, "图层坐标", "NodeSocketVector")
        new_socket(t, "采样坐标", "NodeSocketVector", True)
        self.start = materials.node(t, "NodeGroupInput", -750)
        self.end = materials.node(t, "NodeGroupOutput", 430)
        self._uv = self.start.outputs[0]

    def spin(self, x, y, angle):
        c, s = self.op("COSINE", angle), self.sine(angle)
        return self.minus(self.mul(x, c), self.mul(y, s)), self.add(self.mul(y, c), self.mul(x, s))


def expression(g):
    k, p = g.kind, g.parameter
    u, v = g.xy
    if k == "OFFSET":
        return g.combine(
            g.frac(g.minus(u, p("横向偏移", 0.25, -100, 100))),
            g.frac(g.minus(v, p("纵向偏移", 0, -100, 100))),
        )
    if k in {"MOSAIC", "GRIDDER"}:
        values = []
        for axis, label, count in [(u, "水平块数", 48), (v, "垂直块数", 27)]:
            size = g.op("ROUND", p(label, count, 1, 8000))
            cell = g.div(g.add(g.op("FLOOR", g.mul(axis, size)), 0.5), size)
            if k == "GRIDDER":
                cell = g.add(cell, g.mul(g.minus(axis, cell), p("放大倍率", 1.55, 0.1, 8)))
            values.append(cell)
        return g.combine(*values)
    if k == "HEX":
        # A triangular lattice gives six nearest neighbours. Split alternate rows
        # into two candidate grids and choose the closest center.
        size = p("密度", 32, 1, 500)
        height = g.mul(size, 0.57735)
        x, y = g.mul(u, size), g.mul(v, height)
        a, b = g.op("ROUND", x), g.op("ROUND", y)
        c, d = g.add(g.op("FLOOR", x), 0.5), g.add(g.op("FLOOR", y), 0.5)

        def norm(px, py):
            return g.add(g.pow(g.abs(g.minus(px, x)), 2), g.mul(3, g.pow(g.abs(g.minus(py, y)), 2)))

        toggle = g.op("LESS_THAN", norm(c, d), norm(a, b))
        return g.combine(
            g.div(g.add(a, g.mul(toggle, g.minus(c, a))), size),
            g.div(g.add(b, g.mul(toggle, g.minus(d, b))), height),
        )
    if k in {"TILER", "RETILE", "MOTION_TILE"}:
        pairs = []
        for axis, n, m in [(u, "横向重复", "水平偏移"), (v, "纵向重复", "垂直偏移")]:
            coord = g.add(g.mul(axis, p(n, 2 if k != "RETILE" else 3, 0.01, 500)), p(m, 0, -100, 100))
            if k == "MOTION_TILE" and n == "纵向重复":
                shift = g.op("MODULO", g.op("FLOOR", g.mul(u, p("横向重复", 2))), 2)
                coord = g.add(coord, g.mul(shift, p("相位", 0.25, -10, 10)))
            pairs.append(g.frac(coord) if k == "TILER" else g.inv(g.fract_abs(g.mul(0.5, coord))))
        return g.combine(*pairs)
    if k == "TURBULENT_DISPLACE":
        n = g.noise(
            g.uv,
            p("缩放", 6, 0.01, 500),
            p("复杂度", 3, 0, 15),
            0.62,
            p("演化", 0, -500, 500),
            p("扭曲", 0.9, 0, 50),
            True,
        )
        x, y, _ = g.parts(n)
        strength = p("数量", 0.26, -5, 5)
        return g.combine(
            g.add(u, g.mul(g.minus(x, 0.5), strength)), g.add(v, g.mul(g.minus(y, 0.5), strength))
        )
    if k in {"SCATTER", "SCATTERIZE"}:
        density = p("密度", 610 if k == "SCATTER" else 98, 0.1, 5000)
        n = g.white(g.vec("FLOOR", g.scale(g.uv, density)), p("随机种子", 0, -999, 999), True)
        a, b, _ = g.parts(n)
        strength = p("散布", 0.052 if k == "SCATTER" else 0.2, 0, 3)
        if k == "SCATTERIZE":
            strength = g.mul(strength, g.feather(u, p("起始位置", 0.3), p("过渡", 0.38)))
        return g.combine(
            g.add(u, g.mul(g.minus(a, 0.5), strength)), g.add(v, g.mul(g.minus(b, 0.5), strength))
        )
    cx, cy = p("中心 X", 0.5, -2, 3), p("中心 Y", 0.5, -2, 3)
    x, y = g.minus(u, cx), g.minus(v, cy)
    if k in {"WAVE", "MIRROR", "SPLIT", "SPLIT_2"}:
        angle = g.op("RADIANS", p("角度", 0, -720, 720))
        x, y = g.spin(x, y, angle)
        if k == "WAVE":
            phase = g.add(g.mul(x, p("波数", 5, 0, 200)), p("相位", 0, -100, 100))
            y = g.add(y, g.mul(g.sine(g.mul(tau, phase)), p("波高", 0.04, -5, 5)))
        elif k == "MIRROR":
            x = g.mul(g.abs(x), g.minus(g.mul(p("反向", 0), 2), 1))
        else:
            mask = g.op("SIGN", x)
            if k == "SPLIT":
                x = g.add(x, g.mul(mask, p("间距", 0.05, -1, 1)))
            else:
                y = g.add(y, g.mul(mask, p("位移", 0.15, -1, 1)))
        x, y = g.spin(x, y, g.mul(angle, -1))
    elif k in {"SLANT", "WARP", "BEND_IT", "BENDER"}:
        if k == "SLANT":
            x = g.minus(x, g.mul(y, p("倾斜", 0.35, -10, 10)))
        elif k == "WARP":
            y = g.minus(y, g.mul(g.inv(g.mul(4, g.mul(x, x))), p("弯曲", 0.11, -2, 2)))
        elif k == "BEND_IT":
            f = g.clip(g.div(y, p("长度", 0.5, 0.001, 3)))
            x, y = g.spin(x, y, g.mul(f, g.op("RADIANS", p("弯曲", 35, -360, 360))))
        else:
            x = g.minus(x, g.mul(g.sine(g.mul(y, pi)), p("弯曲", 0.15, -1, 1)))
    elif k == "TRANSFORM":
        x = g.minus(x, p("位置 X", 0, -100, 100))
        y = g.minus(y, p("位置 Y", 0, -100, 100))
        x, y = g.spin(x, y, g.op("RADIANS", g.mul(-1, p("旋转", 0, -36000, 36000))))
        x = g.div(x, p("缩放 X", 0.85, 0.0001, 100))
        y = g.div(y, p("缩放 Y", 0.85, 0.0001, 100))
    else:
        r = g.radius(x, y)
        if k == "POLAR":
            u = g.frac(g.add(g.div(g.angle(x, y), tau), p("相位", 0.5, -10, 10)))
            return g.combine(u, g.mul(r, p("半径倍率", 2, 0.01, 20)))
        if k == "KALEIDO":
            repeats = p("镜像数量", 6, 1, 100)
            a = g.mul(repeats, g.add(g.div(g.angle(x, y), tau), g.div(p("旋转", 0, -720, 720), 360)))
            a = g.mul(g.fract_abs(a), g.div(pi, repeats))
            x, y = g.mul(r, g.op("COSINE", a)), g.mul(r, g.sine(a))
        else:
            radius = p("半径", 0.49, 0.00001, 5)
            t = g.clip(g.div(r, radius))
            falloff = g.inv(t)
            if k == "TWIRL":
                a = g.op("RADIANS", p("旋转角度", 170, -3600, 3600))
                x, y = g.spin(x, y, g.mul(a, g.mul(falloff, falloff)))
            else:
                if k == "MAGNIFY":
                    f = g.inv(g.feather(r, radius, p("羽化", 0.036)))
                    factor = g.inv(g.mul(f, g.inv(g.div(1, p("放大倍数", 2, 0.05, 100)))))
                elif k == "BULGE":
                    factor = g.minus(1, g.mul(p("高度", 0.8, -4, 1), g.pow(falloff, 1.8)))
                elif k == "SPHERE":
                    f = g.op("SQRT", g.maximum(0, g.inv(g.mul(t, t))))
                    factor = g.div(1, g.add(1, g.mul(p("强度", 1, -0.95, 4), f)))
                elif k in {"OPTICS", "LENS"}:
                    strength = p("镜头畸变", 0.58 if k == "OPTICS" else -0.8, -4, 4)
                    factor = g.add(
                        1,
                        g.mul(
                            strength,
                            g.pow(g.div(r, radius), 2) if k == "OPTICS" else g.mul(falloff, g.add(1, t)),
                        ),
                    )
                elif k in {"RIPPLE", "PULSE"}:
                    phase = g.minus(g.mul(r, p("频率", 10, 0.01, 200)), p("相位", 0, -100, 100))
                    ripple = g.mul(g.sine(g.mul(phase, tau)), p("振幅", 0.029, -1, 1))
                    if k == "PULSE":
                        falloff = g.inv(g.feather(g.abs(g.minus(r, radius)), p("宽度", 0.094), 0.09))
                    factor = g.add(1, g.div(g.mul(falloff, ripple), g.maximum(0.001, r)))
                else:
                    raise ValueError("暂时不支持这种扭曲")
                x, y = g.mul(x, factor), g.mul(y, factor)
    return g.combine(g.add(x, cx), g.add(y, cy))


def build(kind):
    code = next(key for key, k in catalog.SPATIAL.items() if k == kind)
    t = bpy.data.node_groups.new(catalog.RECORDS[code].label, "ShaderNodeTree")
    try:
        g = Spatial(t, kind)
        g.finish(expression(g))
    except Exception:
        bpy.data.node_groups.remove(t)
        raise
    return t


def expose(n):
    nt = n.node_tree
    if nt.get("bae_uv"):
        return n.inputs.get("效果坐标")
    sources = [
        link.to_socket
        for node in nt.nodes
        if node.bl_idname == "ShaderNodeTexCoord"
        for link in node.outputs["UV"].links
    ]
    if not sources:
        return
    entry = next((node for node in nt.nodes if node.bl_idname == "NodeGroupInput"), None)
    if entry is None:
        if not nt.get("bae_flat"):
            return
        entry = materials.node(nt, "NodeGroupInput", -1470, 300)
    edited = materials.edited(n)
    port = new_socket(nt, "效果坐标", "NodeSocketVector")
    port.hide_value = True
    for socket in sources:
        nt.links.new(entry.outputs["效果坐标"], socket)
    nt["bae_uv"] = True
    if not edited:
        materials.seal(nt)
    return n.inputs.get("效果坐标")


def route(t, src, stack):
    maps = [n for n in stack if n.node_tree.get("bae_mapping")]
    uv = t.nodes.get("BA.UV")
    if (
        src.name != "BA.FrameMix"
        and not t.nodes.get("BA.Edges")
        and not t.nodes.get("BA.ReverseCoord")
        and not uv
        and not maps
        and not any(n.node_tree.get("bae_filter") for n in stack)
    ):
        return
    if not uv:
        uv = materials.node(t, "ShaderNodeTexCoord", -1650, 480, "UV")
    uv.location = (-1110 - (len(stack) + len(maps)) * 230, 510)
    current = uv.outputs["UV"]
    i = 0
    for n in reversed(stack):
        if n.node_tree.get("bae_mapping"):
            t.links.new(current, n.inputs[0])
            i += 1
            n.location = (uv.location.x + i * 230, 510)
            if not n.mute:
                current = n.outputs[0]
        else:
            socket = expose(n)
            if socket is not None:
                t.links.new(current, socket)
    if src.name in {"BA.Image", "BA.FrameMix"}:
        if add := t.nodes.get("BA.ReverseCoord"):
            t.links.new(current, add.inputs[0])
            t.links.new(add.outputs[0], src.inputs["Vector"])
        else:
            t.links.new(current, src.inputs["Vector"])
        if edge := t.nodes.get("BA.Edges"):
            t.links.new(current, edge.inputs["Vector"])
    elif src.name == "BA.Flat":
        socket = expose(src)
        if socket is not None:
            t.links.new(current, socket)
    from . import fx_mix

    fx_mix.mapped(t, t.nodes.get("BA.Mask"), stack, current, uv.outputs["UV"])
