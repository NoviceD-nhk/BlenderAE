# SPDX-License-Identifier: GPL-3.0-or-later
"""Coons patches for the layer's four edges and for the editable distortion mesh.

Mesh controls live on an unlinked auxiliary mesh (one vertex plus four tangent
offsets per knot). Native geometry nodes sample that data by index. This keeps
31 x 31 patches the same graph size as one patch, with no frame-change Python.
"""

import math

import bpy
from mathutils import Vector

from . import animation, materials

BEZIER = "BEZIER_WARP"
MESH = "MESH_WARP"
LIQUID = "LIQUIFY"

# Coordinates go left-to-right and top-to-bottom in the controls. Local Y is up.
BEZIER_POINTS = (
    ("上左顶点", 0, 0),
    ("上左切点", 1, 0),
    ("上右切点", 2, 0),
    ("右上顶点", 3, 0),
    ("右上切点", 3, 1),
    ("右下切点", 3, 2),
    ("下右顶点", 3, 3),
    ("下右切点", 2, 3),
    ("下左切点", 1, 3),
    ("左下顶点", 0, 3),
    ("左下切点", 0, 2),
    ("左上切点", 0, 1),
)
DIRECTIONS = ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1))
TITLES = ("顶点", "左切线", "右切线", "上切线", "下切线")


def data_object(tree):
    n = tree.nodes.get("BA.WarpPoints")
    return n.inputs["Object"].default_value if n else None


def copy_points(tree):
    source = data_object(tree)
    if source:
        clone = source.copy()
        clone.data = source.data.copy()
        animation.isolate(clone.data)
        tree.nodes["BA.WarpPoints"].inputs["Object"].default_value = clone


def release(obj):
    if obj and not obj.users:
        mesh = obj.data
        bpy.data.objects.remove(obj)
        if not mesh.users:
            bpy.data.meshes.remove(mesh)


def point_source(g, values):
    mesh = bpy.data.meshes.new("变形控制点")
    mesh.from_pydata(values, [], [])
    mesh.update()
    source = bpy.data.objects.new("变形控制点", mesh)
    info = g.geo("ObjectInfo")
    info.name = "BA.WarpPoints"
    info.label = "控制点数据"
    info.inputs["Object"].default_value = source
    return info.outputs["Geometry"]


def at(g, data, index):
    n = g.geo("SampleIndex", domain="POINT", data_type="FLOAT_VECTOR")
    g.wire(data, n.inputs["Geometry"])
    g.wire(g.geo("InputPosition").outputs[0], n.inputs["Value"])
    g.wire(index, n.inputs["Index"])
    return n.outputs[0]


def resolution(g, sub, default=5):
    n = materials.node(g.t, "FunctionNodeInputInt", -700)
    n.name = "BA.GridDetail"
    n.label = "网格细分"
    n.integer = default
    g.wire(n.outputs[0], sub.inputs["Level"])


def surface(g, w, h, sub, kind):
    resolution(g, sub)
    pos = g.geo("InputPosition").outputs[0]
    uv = g.vec("MULTIPLY_ADD", pos, (1 / w, -1 / h, 0), (0.5, 0.5, 0))
    uv.node.name = "BA.LayerCoordinates"
    u, v = g.parts(uv)[:2]
    if kind == MESH:
        g.t["bae_grid"] = [4, 4]
        g.t["bae_active_knot"] = 12
        g.t["bae_extent"] = [w, h]
        pts = point_source(g, regular(4, 4, w, h))
        dims = []
        for key, caption in (("BA.Columns", "列数"), ("BA.Rows", "行数")):
            node = materials.node(g.t, "ShaderNodeValue", -700)
            node.name, node.label = key, caption
            node.outputs[0].default_value = 4
            dims.append(node.outputs[0])

        def cell(coord, size):
            value = g.mul(coord, size)
            i = g.minimum(g.maximum(0, g.op("FLOOR", value)), g.minus(size, 1))
            return i, g.minus(value, i)

        ix, u = cell(u, dims[0])
        iy, v = cell(v, dims[1])
        stride = g.mul(5, g.add(dims[0], 1))
        origin = g.add(g.mul(ix, 5), g.mul(iy, stride))

        def knot(index, dx, dy):
            anchor = at(g, pts, index)
            offset = lambda axis: g.vec("ADD", anchor, at(g, pts, g.add(index, axis)))
            return anchor, offset(dx), offset(dy)

        a, ar, ad = knot(origin, 2, 4)
        b, bl, bd = knot(g.add(origin, 5), 1, 4)
        c, cr, cu = knot(g.add(origin, stride), 2, 3)
        d, dl, du = knot(g.add(g.add(origin, stride), 5), 1, 3)
    else:
        controls = [g.point(label, w * (x / 3 - 0.5), h * (0.5 - y / 3)) for label, x, y in BEZIER_POINTS]
        a, ar, bl, b, bd, du, d, dl, cr, c, cu, ad = controls

    def add(x, y):
        return g.vec("ADD", x, y)

    def sub2(x, y):
        return g.vec("SUBTRACT", x, y)

    def lerp(a, b, t):
        return add(a, g.scale(sub2(b, a), t))

    def bezier(a, b, c, d, t):
        s = g.inv(t)
        left = add(g.scale(a, s), g.scale(b, g.mul(t, 3)))
        right = add(g.scale(d, t), g.scale(c, g.mul(s, 3)))
        return add(g.scale(left, g.mul(s, s)), g.scale(right, g.mul(t, t)))

    top = bezier(a, ar, bl, b, u)
    bottom = bezier(c, cr, dl, d, u)
    left = bezier(a, ad, cu, c, v)
    right = bezier(b, bd, du, d, v)
    bilinear = lerp(lerp(a, b, u), lerp(c, d, u), v)
    coons = sub2(add(lerp(top, bottom, v), lerp(left, right, u)), bilinear)
    # The boundary remains cubic for every elasticity. Only the interior moves.
    setting = g.option("弹性", 2, ("生硬", "正常", "松散", "液态"))
    center = g.mul(g.mul(g.mul(u, g.inv(u)), g.mul(v, g.inv(v))), 16)
    elastic = g.mul(center, g.mul(g.minus(setting, 2), 0.35))
    dest = add(coons, g.scale(sub2(coons, bilinear), elastic))
    return add(dest, g.combine(0, 0, g.parts(pos)[2]))


def regular(cols, rows, w, h):
    verts = []
    for j in range(rows + 1):
        for i in range(cols + 1):
            verts.append((w * (i / cols - 0.5), h * (0.5 - j / rows), 0.0))
            verts.extend((w * dx / (cols * 3), -h * dy / (rows * 3), 0.0) for dx, dy in DIRECTIONS[1:])
    return verts


def available(cols, rows, knot):
    x, y = knot % (cols + 1), knot // (cols + 1)
    for i, (dx, dy) in enumerate(DIRECTIONS):
        if 0 <= x + dx <= cols and 0 <= y + dy <= rows:
            yield knot * 5 + i


class Vertex(animation.Channel):
    # A depsgraph refresh can replace the MeshVertex array. Keep the ID and
    # a stable index, never an RNA reference into a previous array.
    @property
    def path(self):
        return f"vertices[{self.attr}].co"

    def values(self):
        return list(self.holder.vertices[int(self.attr)].co[:2])

    def set(self, index, value):
        if not math.isfinite(value):
            raise ValueError("请输入有效数字")
        self.holder.vertices[int(self.attr)].co[index] = max(self.lower, min(value, self.upper))
        self.holder.update()


def channel(m, index):
    t = m.node_group
    cols, rows = t["bae_grid"]
    obj = data_object(t)
    if not obj or index < 0 or index >= len(obj.data.vertices):
        return None
    knot, k = divmod(index, 5)
    row, col = divmod(knot, cols + 1)
    return Vertex(
        obj.data, str(index), f"{TITLES[k]} {row + 1} · {col + 1}", (0, 1), unit="m", indexed=True
    )


def tag(m, index):
    return f"warp:{m.name}:{index}"


def controls(m):
    t = m.node_group
    obj = data_object(t)
    if not obj:
        return
    cols, rows = t["bae_grid"]
    indices = list(available(cols, rows, int(t["bae_active_knot"])))
    bag = animation.bag(obj.data)
    if bag:
        for fc in bag.fcurves:
            if fc.data_path.startswith("vertices[") and fc.data_path.endswith("].co"):
                i = int(fc.data_path[9:-4])
                if i not in indices:
                    indices.append(i)
    for i in indices:
        ch = channel(m, i)
        if ch:
            yield tag(m, i), ch


def text_controls(m):
    props = {ch.label: (key, ch) for key, ch in materials.mod_controls(m)}
    shape = props["路径形状"][1].values()[0]
    center, location = props["文本位置"]
    offset = Vector(location.values())
    if shape == 3:
        yield center, offset, None
        return
    pts = []
    for label in ("顶点 1", "切点 1", "切点 2", "顶点 2"):
        key, ch = props[label]
        pts.append((key, Vector(ch.values()) + offset))
    yield *pts[0], None
    yield *pts[3], None
    if shape == 1:
        yield *pts[1], pts[0][1]
        yield *pts[2], pts[3][1]


def points(m):
    t = m.node_group
    if t.get("bae_layerfx") == "PATH_TEXT":
        yield from text_controls(m)
        return
    if t.get("bae_layerfx") == BEZIER:
        params = list(materials.mod_controls(m))[:12]
        values = [Vector(ch.values()) for key, ch in params]
        anchors = [0, 3, 6, 9]
        handles = [i for i in range(12) if i % 3]
        for i in anchors + handles:
            yield params[i][0], values[i], None if i in anchors else values[((i + 1) // 3 * 3) % 12]
        return
    obj = data_object(t)
    if not obj:
        return
    vertices = obj.data.vertices
    for i in range(0, len(vertices), 5):
        yield tag(m, i), vertices[i].co.xy, None
    active = t["bae_active_knot"]
    base = vertices[active * 5].co.xy
    for idx in available(*t["bae_grid"], active):
        if idx % 5:
            yield tag(m, idx), base + vertices[idx].co.xy, base


def curves(m):
    t = m.node_group
    if t.get("bae_layerfx") == "PATH_TEXT":
        positions = [pt for tag, pt, base in text_controls(m)]
        if len(positions) == 4:
            a, b, x, y = positions
            yield a, x, y, b
        elif len(positions) == 2:
            a, b = positions
            yield a, a.lerp(b, 1 / 3), a.lerp(b, 2 / 3), b
        elif positions:
            center = positions[0]
            radius = next(ch.values()[0] for tag, ch in materials.mod_controls(m) if ch.label == "半径")
            circle = [Vector((x * radius, y * radius)) for x, y in [(1, 0), (0, 1), (-1, 0), (0, -1)]]
            for i, r in enumerate(circle):
                a, b = center + r, center + circle[(i + 1) % 4]
                yield a, a + circle[(i + 1) % 4] * 0.552285, b + r * 0.552285, b
        return
    if t.get("bae_layerfx") == BEZIER:
        points = [Vector(ch.values()) for key, ch in list(materials.mod_controls(m))[:12]]
        if len(points) == 12:
            for i in range(0, 12, 3):
                yield points[i], points[i + 1], points[i + 2], points[(i + 3) % 12]
        return
    obj = data_object(t)
    if not obj:
        return
    vertices = obj.data.vertices
    cols, rows = t["bae_grid"]
    for idx in range(0, len(vertices), 5):
        y, x = divmod(idx // 5, cols + 1)
        a = vertices[idx].co.xy
        for condition, step, out, incoming in ((x < cols, 5, 2, 1), (y < rows, 5 * (cols + 1), 4, 3)):
            if condition:
                b = vertices[idx + step].co.xy
                yield a, a + vertices[idx + out].co.xy, b + vertices[idx + step + incoming].co.xy, b


def cubic(a, b, c, d, t):
    r = 1 - t
    return (a * r + b * (3 * t)) * (r * r) + (d * t + c * (3 * r)) * (t * t)


def evaluate(points, cols, rows, u, v, elasticity=2):
    x, y = u * cols, v * rows
    i = max(0, min(cols - 1, math.floor(x)))
    j = max(0, min(rows - 1, math.floor(y)))
    a = (j * (cols + 1) + i) * 5
    b = a + 5
    c = a + (cols + 1) * 5
    d = c + 5
    u, v = x - i, y - j

    def edge(i, j, start, end, time):
        return cubic(points[i], points[i] + points[i + start], points[j] + points[j + end], points[j], time)

    top, bottom = edge(a, b, 2, 1, u), edge(c, d, 2, 1, u)
    left, right = edge(a, c, 4, 3, v), edge(b, d, 4, 3, v)
    bilinear = points[a].lerp(points[b], u).lerp(points[c].lerp(points[d], u), v)
    coons = top.lerp(bottom, v) + left.lerp(right, u) - bilinear
    return coons + (coons - bilinear) * (16 * u * (1 - u) * v * (1 - v) * (elasticity - 2) * 0.35)


def resample(points, cols, rows, newcols, newrows):
    out = []
    for j in range(newrows + 1):
        for i in range(newcols + 1):
            u, v = i / newcols, j / newrows
            anchor = evaluate(points, cols, rows, u, v)
            out.append(anchor)
            # Exact endpoint derivative of a cubic, sampled inside the source patch.
            for dx, dy in DIRECTIONS[1:]:
                step = max(1, math.ceil(cols / newcols if dx else rows / newrows))
                x, y = dx / (step * newcols * 3), dy / (step * newrows * 3)
                p, q, r = (evaluate(points, cols, rows, u + x * f, v + y * f) for f in (1, 2, 3))
                out.append(((p - anchor) * 18 - (q - anchor) * 9 + (r - anchor) * 2) * (step / 6))
    return out


def resize(m, cols, rows, quality):
    t = m.node_group
    cols, rows = int(cols), int(rows)
    if not 1 <= rows <= 31 or not 1 <= cols <= 31:
        raise ValueError("行数和列数应为 1 至 31")
    if t.get("bae_layerfx") == MESH and (cols, rows) != tuple(t["bae_grid"]):
        source = data_object(t)
        old = source.data
        if old.animation_data and old.animation_data.drivers:
            raise ValueError("控制点含有驱动，请在更改行列数之前解除关联")
        oldcols, oldrows = t["bae_grid"]
        rest = [v.co.copy() for v in old.vertices]
        base = resample(rest, oldcols, oldrows, cols, rows)
        bag = animation.bag(old)
        curves = []
        if bag:
            curves = [
                (int(fc.data_path[9:-4]), fc.array_index, fc)
                for fc in bag.fcurves
                if fc.data_path.startswith("vertices[") and fc.data_path.endswith("].co")
            ]
        times = sorted({k.co.x for idx, axis, fc in curves for k in fc.keyframe_points})
        new = bpy.data.meshes.new("变形控制点")
        new.from_pydata(base, [], [])
        new.update()
        moved = set()
        samples = []
        for frame in times:
            for idx, axis, fc in curves:
                rest[idx][axis] = fc.evaluate(frame)
            data = resample(rest, oldcols, oldrows, cols, rows)
            samples.append((frame, data))
            for i, (oldpos, newpos) in enumerate(zip(base, data)):
                if (oldpos - newpos).length > 1e-5:
                    moved.add(i)
        if samples:
            for frame, data in samples:
                for idx in moved:
                    new.vertices[idx].co = data[idx]
                    for axis in (0, 1):
                        new.vertices[idx].keyframe_insert("co", index=axis, frame=frame)
            if animation.bag(new):
                for fc in animation.bag(new).fcurves:
                    for k in fc.keyframe_points:
                        k.interpolation = "LINEAR"
            for idx in moved:
                new.vertices[idx].co = base[idx]
        source.data = new
        if not old.users:
            bpy.data.meshes.remove(old)
        t["bae_grid"] = [cols, rows]
        t["bae_active_knot"] = (rows // 2) * (cols + 1) + cols // 2
        t.nodes["BA.Columns"].outputs[0].default_value = cols
        t.nodes["BA.Rows"].outputs[0].default_value = rows
    t["bae_quality"] = min(7, max(2, int(quality)))
    from . import layerfx

    layerfx.adjust_mesh(m.id_data)
    m.id_data.update_tag()
