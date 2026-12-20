# SPDX-License-Identifier: GPL-3.0-or-later
"""Multiple masks in one material. Appending never changes existing animation paths."""

import bpy

from . import animation, materials
from . import deform as d
from .shaderfx import Shader

MODES = ("无", "相加", "相减", "交集", "变亮", "变暗", "差值")
ACTIVE = "bae_active_path"
IDS = "bae_path_ids"
MEASURE = "路径测量"
ALL = "全部路径"
SEQUENCE = "顺序路径"


def indices(n):
    if not n:
        return ()
    if IDS not in n:
        return (0,)
    return tuple(int(i) for i in n[IDS].split(",") if i)


def selected(n):
    ids = indices(n)
    return ids[min(len(ids) - 1, max(0, int(n.get(ACTIVE, 1)) - 1))] if ids else 0


def count(n, i):
    return int(n.get("points" if i == 0 else f"points_{i}", 0))


def title(i):
    return f"蒙版 {i + 1}"


def name(i, label):
    return f"{i + 1} · {label}" if i else label


def tag(i, key):
    return f"mask:p{i}:{key}" if i else f"mask:{key}"


def socket(n, i, label):
    return n.inputs.get(name(i, label))


def incoming(n, i, j):
    """Source of the incoming offset. Legacy masks mirror their one handle."""
    if socket(n, i, f"入手柄 {j + 1}"):
        return "入手柄", 1.0
    return "手柄", -float(n.get(f"bae_arm_{i}_{j}", 1.0))


def graph_incoming(g, n, i, j):
    # The segment kernel subtracts its second arm by convention.
    label, factor = incoming(n, i, j)
    arm = g.start.outputs.get(name(i, f"{label} {j + 1}"))
    return g.scale(arm, -factor) if arm and factor != -1 else arm


def spare(n, slot):
    # Input indices are part of animation and driver data paths. Removing a
    # socket in the middle silently transfers later curves to the wrong point.
    # Park a removed vector until another edit needs it, preserving indices.
    port = n.node_tree.interface.items_tree[slot.name]
    slot.hide = True
    port.hide_value = True
    port.name = ".备用向量 " + port.identifier
    n["bae_spare"] = int(n.get("bae_spare", 0)) + 1


def add_point(n, i, key, p):
    port = None
    if n.get("bae_spare", 0) > 0:
        port = next((s for s in n.node_tree.interface.items_tree if s.name.startswith(".备用向量 ")), None)
    if port:
        port.name = name(i, key)
        port.hide_value = False
        n.inputs[port.name].hide = False
        n["bae_spare"] -= 1
    else:
        port = d.new_socket(n.node_tree, name(i, key), "NodeSocketVector")
    port.default_value = (*p[:2], 0)
    n.inputs[port.name].default_value = port.default_value


def arm_key(n, i, j, side):
    label, factor = incoming(n, i, j) if side < 0 else ("手柄", 1)
    key = f"handle:in:{j}" if label == "入手柄" else f"handle:{j}"
    return tag(i, key), 1 / factor


def split_arm(row, i, j, *, defer=False):
    """Copy a mirrored handle including its animated easing before splitting."""
    from . import keys

    n = d.mask_node(row.obj)
    label, factor = incoming(n, i, j)
    if label == "入手柄":
        return False
    original = animation.resolve(row, tag(i, f"handle:{j}"))
    if not original or original.drivers():
        return False
    pos = [v * factor for v in original.values()]
    curves = [
        (fc.array_index, fc.extrapolation, [keys.Point.read(fc.array_index, k) for k in fc.keyframe_points])
        for fc in original.fcurves()
    ]
    add_point(n, i, f"入手柄 {j + 1}", pos)
    target = animation.resolve(row, tag(i, f"handle:in:{j}"))
    for index, extended, points in curves:
        if not points:
            continue
        target.insert(points[0].t, index)
        fc = target.fcurves(index)[0]
        fc.extrapolation = extended
        if len(points) > 1:
            fc.keyframe_points.add(len(points) - 1)
        for pt, entry in zip(fc.keyframe_points, points):
            entry.write(pt, entry.t, 1, factor, entry)
        fc.update()
    if not defer:
        rebuild(row.obj, n)
    return True


def undo_arm(row, i, j):
    n = d.mask_node(row.obj)
    ch = animation.resolve(row, tag(i, f"handle:in:{j}"))
    if not ch:
        return
    ch.disable()
    spare(n, socket(n, i, f"入手柄 {j + 1}"))
    rebuild(row.obj, n)


def record(i):
    return f"{MEASURE} {i + 1}"


def is_closed(n, i):
    return bool(n.get(f"closed_{i}", True))


def channels(obj):
    n = d.mask_node(obj)
    ids = indices(n)
    if len(ids) > 1:
        yield (
            "mask:select",
            animation.Channel(
                n,
                ACTIVE,
                "当前蒙版",
                custom=True,
                integer=True,
                choices=tuple(title(i) for i in ids),
                keyable=False,
            ),
        )
    for i in ids:

        def make(label, **settings):
            return animation.Channel(socket(n, i, label), "default_value", name(i, label), **settings)

        if socket(n, i, "模式") and is_closed(n, i):
            yield tag(i, "mode"), make("模式", choices=MODES, integer=True, lower=1, upper=len(MODES))
            yield tag(i, "opacity"), make("不透明度", unit="%", step=0.5, lower=0, upper=100)
        for j in range(count(n, i)):
            for prefix, label in (
                ("", f"蒙版点 {j + 1}"),
                ("handle:", f"手柄 {j + 1}"),
                ("handle:in:", f"入手柄 {j + 1}"),
            ):
                if socket(n, i, label):
                    yield (
                        tag(i, prefix + str(j)),
                        make(label, indices=(0, 1), step=0.01, unit="m", indexed=True),
                    )
        if is_closed(n, i):
            yield tag(i, "soft"), make("羽化", step=0.005, unit="m", lower=0)
            yield tag(i, "grow"), make("扩张", step=0.005, unit="m")
            yield tag(i, "inv"), make("反转", step=0.04, lower=0, upper=1, integer=True, boolean=True)


def visible(n, k):
    if k == "mask:select":
        return True
    i = selected(n)
    return k.startswith(f"mask:p{i}:") if i else not k.startswith("mask:p")


class Builder(Shader):
    def __init__(self, t):
        d.Graph.__init__(self, t)
        self._uv = None
        self.start = materials.node(t, "NodeGroupInput", -960)


def merge(g, previous, edge):
    """Accumulate crossing number, nearest projection, arc coordinate and length."""
    if previous is None:
        return edge
    count, distance, along, total = previous
    crossings, d, s, length = edge
    near = g.op("LESS_THAN", d, distance)
    candidate = g.op("ADD", total, s)
    choose = g.op("ADD", along, g.op("MULTIPLY", near, g.op("SUBTRACT", candidate, along)))
    return g.op("ADD", count, crossings), g.op("MINIMUM", d, distance), choose, g.op("ADD", total, length)


def measure(g, n, i, point, *, close=False):
    size = count(n, i)
    closed = close or is_closed(n, i)
    path = None
    for j in range(size if closed else size - 1):
        k = (j + 1) % size

        def read(index, label):
            return g.start.outputs.get(name(i, f"{label} {index + 1}"))

        a, b = read(j, "蒙版点"), read(k, "蒙版点")
        ha, hb = read(j, "手柄"), graph_incoming(g, n, i, k)
        if close and not k:
            # Close an open trace locally for Smear. Keep its endpoints and
            # their tangents unchanged in strokes and in the mask editor.
            ha = hb = None
        piece = g.make("Group")
        piece.node_tree = d.curve_edge_group() if ha or hb else d.edge_group()
        for inp, source in zip(piece.inputs, (point, a, b, ha, hb)):
            if source is not None:
                g.wire(source, inp)
        path = merge(g, path, piece.outputs[:4])
    crossings, dist, arc, length = path
    if closed:
        inside = g.op("MODULO", crossings, 2)
        sign = g.minus(g.mul(2, inside), 1)
        signed = g.mul(dist, sign)
    else:
        signed = g.mul(-1, dist)
    return signed, dist, arc, length


def combine_mask(g, i, signed, previous, used):
    def get(label):
        return g.start.outputs[name(i, label)]

    m = get("模式")
    value = g.feather(g.add(signed, get("扩张")), 0, get("羽化"))
    a = g.mul(g.abs(g.minus(value, get("反转"))), g.mul(0.01, get("不透明度")))
    # For the first enabled mask subtraction starts on a fully visible layer.
    base = g.choose(used, 1, previous)
    add = g.inv(g.mul(g.inv(previous), g.inv(a)))
    minus = g.mul(base, g.inv(a))
    overlap = g.mul(base, a)
    diff = g.abs(g.minus(a, previous))
    v = previous
    for j, result in enumerate((add, minus, overlap, g.maximum(a, previous), g.minimum(a, base), diff), 2):
        v = g.choose(g.test(m, j), v, result)
    return v, g.maximum(used, g.op("GREATER_THAN", m, 1.5))


CAGE = 12


def samples(length):
    # Keep corners on the sampled contour, including pentagons and octagons.
    if length <= CAGE:
        for a in range(length):
            steps = (a + 1) * CAGE // length - a * CAGE // length
            for j in range(steps):
                yield a, (a + 1) % length, j / steps
    else:
        for j in range(CAGE):
            a, r = divmod(j * length, CAGE)
            yield a, (a + 1) % length, r / CAGE


def guide_points(g, n, i):
    length = count(n, i)

    def read(j, label):
        return g.start.outputs.get(name(i, f"{label} {j + 1}"))

    for a, b, u in samples(length):
        p, q = read(a, "蒙版点"), read(b, "蒙版点")
        ha, hb = read(a, "手柄"), graph_incoming(g, n, i, b)
        if not b and not is_closed(n, i):
            ha = hb = None
        if u == 0:
            yield p
            continue
        t = u * u * (3 - 2 * u) if ha or hb else u
        xy = g.vec("ADD", p, g.scale(g.vec("SUBTRACT", q, p), t))
        if ha:
            xy = g.vec("ADD", xy, g.scale(ha, 3 * u * (1 - u) * (1 - u)))
        if hb:
            xy = g.vec("SUBTRACT", xy, g.scale(hb, 3 * u * u * (1 - u)))
        yield xy


def ensure_guide(obj, n):
    if n and not n.get("bae_guide"):
        n["bae_guide"] = True
        rebuild(obj, n)


def guide(g, label, default):
    measure = measure_socket(g, label, default)
    points = []
    for j in range(CAGE):
        key = f"{MEASURE} · {label}.{j}"
        d.new_socket(g.t, key, "NodeSocketVector").hide_value = True
        points.append(g.start.outputs[key])
    g.t["bae_guide"] = True
    return measure, points


def rebuild(obj, n):
    from . import fx_mix

    t = n.node_tree
    targets = fx_mix.prune(obj, tuple(i for i in indices(n) if is_closed(n, i)))
    used_by_fx = {i for ids in targets.values() for i in ids}
    for port in list(t.interface.items_tree):
        if (
            port.item_type == "SOCKET"
            and port.in_out == "OUTPUT"
            and port.name.startswith(fx_mix.PREFIX)
            and port.name not in targets
        ):
            t.interface.remove(port)
    for key in targets:
        if not n.outputs.get(key):
            d.new_socket(t, key, "NodeSocketFloat", True)
    areas = dict.fromkeys(targets, (0, 0))
    if n.get("bae_guide"):
        for i in indices(n):
            closure = record(i) + ".loop"
            if not is_closed(n, i) and count(n, i) >= 3 and not n.outputs.get(closure):
                d.new_socket(t, closure, "NodeSocketVector", True)
            for j in range(CAGE):
                key = f"{record(i)}.{j}"
                if not n.outputs.get(key):
                    d.new_socket(t, key, "NodeSocketVector", True)
    t.nodes.clear()
    g = Builder(t)
    out = materials.node(t, "NodeGroupOutput", 1000)
    w, h = d.bounds(obj)
    uv = g.start.outputs.get("效果坐标") or g.uv
    point = g.vec("MULTIPLY_ADD", uv, (w, h, 0), (-w * 0.5, -h * 0.5, 0))
    best = single = combined = None
    previous, used, total = 0, 0, 0
    for i in indices(n):
        signed, dist, arc, length = measure(g, n, i, point)
        local = g.combine(signed, arc, length)
        g.wire(local, out.inputs[record(i)])
        if n.get("bae_guide"):
            if not is_closed(n, i) and count(n, i) >= 3:
                sign, _, along, length_closed = measure(g, n, i, point, close=True)
                g.wire(g.combine(sign, along, length_closed), out.inputs[record(i) + ".loop"])
            for j, pt in enumerate(guide_points(g, n, i)):
                g.wire(pt, out.inputs[f"{record(i)}.{j}"])
        order = g.combine(signed, g.add(total, arc), 0)
        total = g.add(total, length)
        if best is None:
            best, single, combined = dist, local, order
        else:
            choose = g.op("LESS_THAN", dist, best)
            best = g.minimum(best, dist)
            single = g.mix(choose, single, local)
            combined = g.mix(choose, combined, order)
        if is_closed(n, i):
            if i in used_by_fx:
                for key, ids in targets.items():
                    if i in ids:
                        areas[key] = combine_mask(g, i, signed, *areas[key])
            else:
                previous, used = combine_mask(g, i, signed, previous, used)
    for key, (area, enabled) in areas.items():
        g.wire(g.choose(enabled, 1, area), out.inputs[key])
    g.wire(g.choose(used, 1, previous), out.inputs[0])
    g.wire(single, out.inputs[ALL])
    g.wire(g.vec("ADD", combined, g.combine(0, 0, total)), out.inputs[SEQUENCE])
    from .sampling import PASS

    for s in g.start.outputs:
        target = out.inputs.get(PASS + s.identifier)
        if target:
            g.wire(s, target)
    g.align_nodes()
    materials.rewire(obj, materials.effects(obj))


def interface(t, i):
    for label, value, low, high in (
        ("羽化", 0.006, 0, 1000),
        ("扩张", 0, -1000, 1000),
        ("反转", 0, 0, 1),
        ("模式", 2, 1, len(MODES)),
        ("不透明度", 100, 0, 100),
    ):
        key = name(i, label)
        if t.interface.items_tree.get(key):
            continue
        slot = d.new_socket(t, key, "NodeSocketInt" if label == "模式" else "NodeSocketFloat")
        slot.min_value, slot.max_value, slot.default_value = low, high, value
    d.new_socket(t, record(i), "NodeSocketVector", True)


def migrate(obj, n, update=True):
    if not n or IDS in n:
        return
    t = n.node_tree
    n[IDS] = "0"
    n[ACTIVE] = 1
    d.new_socket(t, ALL, "NodeSocketVector", True)
    d.new_socket(t, SEQUENCE, "NodeSocketVector", True)
    interface(t, 0)
    n.inputs["模式"].default_value = 2
    n.inputs["不透明度"].default_value = 100
    if update:
        rebuild(obj, n)


def append(row, points, tangents=None, closed=True, *, incoming_arms=(), ratios=(), defer=False):
    obj = row.obj
    if row.kind not in d.SUPPORTED | {"ADJUST"} or not obj or obj.type != "MESH":
        raise ValueError("请选择平面画面图层")
    if len(points) < (3 if closed else 2):
        raise ValueError("闭合蒙版至少需要三个点，开放路径至少需要两个点")
    if tangents is not None and len(tangents) != len(points):
        raise ValueError("蒙版顶点和手柄数量不匹配")
    mt = materials.surface_tree(obj)
    mix = mt.nodes.get("BA.Opacity") if mt else None
    if not mix or not mix.inputs[0].is_linked:
        raise ValueError("当前材质暂不支持蒙版")
    n = d.mask_node(obj)
    if n:
        migrate(obj, n, False)
        t = n.node_tree
        i = int(n.get("bae_next_path", 1))
    else:
        t = bpy.data.node_groups.new(obj.name + " · 钢笔蒙版", "ShaderNodeTree")
        d.new_socket(t, "透明度", output=True)
        d.new_socket(t, ALL, "NodeSocketVector", True)
        d.new_socket(t, SEQUENCE, "NodeSocketVector", True)
        n = materials.node(mt, "ShaderNodeGroup", -250, -480, "Mask")
        n.node_tree = t
        n[IDS] = ""
        i = 0
        old = mix.inputs[0].links[0].from_socket
        prod = materials.node(mt, "ShaderNodeMath", 40, -380, "MaskBlend")
        prod.operation = "MULTIPLY"
        mt.links.new(old, prod.inputs[0])
        mt.links.new(n.outputs[0], prod.inputs[1])
        mt.links.new(prod.outputs[0], mix.inputs[0])
    # Interface defaults do not propagate to already created group instances.
    for label, coords in (("蒙版点", points), ("手柄", tangents or [])):
        for j, p in enumerate(coords):
            if label == "手柄" and abs(p[0]) + abs(p[1]) < 1e-6:
                continue
            add_point(n, i, f"{label} {j + 1}", p)
    for j, arm in enumerate(incoming_arms):
        if arm is not None:
            add_point(n, i, f"入手柄 {j + 1}", arm)
    for j, factor in enumerate(ratios):
        if factor > 1e-6 and abs(factor - 1) > 1e-6:
            n[f"bae_arm_{i}_{j}"] = factor
    interface(t, i)
    for label in ("羽化", "扩张", "反转", "模式", "不透明度"):
        key = name(i, label)
        n.inputs[key].default_value = t.interface.items_tree[key].default_value
    if not closed:
        n.inputs[name(i, "模式")].default_value = 1
    n["points" if i == 0 else f"points_{i}"] = len(points)
    n[f"closed_{i}"] = closed
    n[IDS] = ",".join(str(v) for v in (*indices(n), i))
    n[ACTIVE] = len(indices(n))
    n["bae_next_path"] = i + 1
    if any(f.node_tree.get("bae_guide") for f in materials.effects(obj)):
        n["bae_guide"] = True
    if not defer:
        rebuild(obj, n)
    row.expanded = "V"
    return n


def remove(row, all_paths=False):
    obj = row.obj
    n = d.mask_node(obj)
    if not n:
        return
    i = selected(n)
    for key, ch in channels(obj):
        if key != "mask:select" and (all_paths or visible(n, key)):
            ch.disable()
    rest = tuple(j for j in indices(n) if j != i)
    if rest and not all_paths:
        n[IDS] = ",".join(map(str, rest))
        n[ACTIVE] = min(n[ACTIVE], len(rest))
        rebuild(obj, n)
        return
    nt = materials.surface_tree(obj)
    group = n.node_tree
    prod = nt.nodes.get("BA.MaskBlend")
    if prod:
        if prod.inputs[0].links and prod.outputs[0].links:
            nt.links.new(prod.inputs[0].links[0].from_socket, prod.outputs[0].links[0].to_socket)
        nt.nodes.remove(prod)
    from . import fx_mix

    fx_mix.prune(obj, ())
    if mapped := nt.nodes.get(fx_mix.LAYER_MASK):
        nt.nodes.remove(mapped)
    nt.nodes.remove(n)
    materials.rewire(obj, materials.effects(obj))
    if not group.users:
        bpy.data.node_groups.remove(group)
    row.expanded = row.expanded.replace("V", "")


def measure_socket(g, label="路径", default=ALL):
    labels = g.t.get("bae_paths", "").split("|") if g.t.get("bae_paths") else []
    key = MEASURE + " · " + label
    slot = d.new_socket(g.t, key, "NodeSocketVector")
    slot.hide_value = True
    slot.default_value = (-10000, 0, 0)
    labels.append(label)
    g.t["bae_paths"] = "|".join(labels)
    g.t["bae_target_" + label] = default
    return g.parts(g.start.outputs[key])


def bind(t, n, mask, source=None):
    if source is None:
        source = n
    for label in n.node_tree["bae_paths"].split("|"):
        desired = source.get("bae_target_" + label, source.node_tree.get("bae_target_" + label, ALL))
        key = MEASURE + " · " + label
        target = n.inputs[key]
        if n.inputs.get(key + ".0"):
            for j in range(CAGE):
                src = mask.outputs.get(f"{desired}.{j}") if mask else None
                dst = n.inputs[f"{key}.{j}"]
                if src:
                    t.links.new(src, dst)
                else:
                    for link in list(dst.links):
                        t.links.remove(link)
                    dst.default_value = (0, 0, 0)
        socket = mask.outputs.get(desired) if mask else None
        if mask and source.get("kind") == "SMEAR":
            socket = mask.outputs.get(desired + ".loop") or socket
        if socket:
            t.links.new(socket, target)
        else:
            for link in list(target.links):
                t.links.remove(link)
            target.default_value = (-10000, 0, 0)


class Choose(animation.Channel):
    def values(self):
        current = self.holder.get(self.attr, self.holder.node_tree[self.attr])
        return [self.targets.index(current) + 1 if current in self.targets else 1]

    def set(self, i, shown):
        self.holder[self.attr] = self.targets[round(shown) - 1]
        materials.rewire(self.obj, materials.effects(self.obj))


def controls(obj, fx):
    n = d.mask_node(obj)
    ids = indices(n)
    for label in fx.node_tree["bae_paths"].split("|"):
        field = "bae_target_" + label
        default = fx.node_tree[field]
        if default == ALL:
            options = ["全部蒙版", "依次绘制"]
            targets = [ALL, SEQUENCE]
        else:
            options = ["无"]
            targets = [""]
        options.extend(title(i) for i in ids)
        targets.extend(record(i) for i in ids)
        ch = Choose(fx, field, label, custom=True, integer=True, choices=tuple(options), keyable=False)
        ch.targets, ch.obj = targets, obj
        yield f"fx:{fx['bae_fx']}:{field}", ch
