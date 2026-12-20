# SPDX-License-Identifier: GPL-3.0-or-later
"""Geometry effects on the same inspector clipboard as material effects.

Coordinates and tangents are authored in layer space. Keep their relative
placement and keyframe handles on differently sized destination planes.
"""

import bpy
import numpy as np

from . import animation, catalog, keys, layerfx, materials, model, warp
from .timing import rate

MOTIONS = frozenset(catalog.MOTION_PRESETS.values())


def geometry(n):
    return isinstance(n, bpy.types.NodesModifier)


def managed(m):
    return layerfx.kind_of(m) in layerfx.CORNERS | layerfx.SHADOWS | MOTIONS | {"STABILIZE"}


def entries(obj):
    if obj:
        yield from (m for m in obj.modifiers if managed(m))
        yield from materials.effects(obj)


def key(n):
    return "m:" + n.name if geometry(n) else n["bae_fx"]


def name(n):
    return n.node_group.get("bae_title", n.name) if geometry(n) else n.label


def info(n):
    return n.node_group if geometry(n) else n


def sockets(m):
    ports = {
        s.identifier: s
        for s in m.node_group.interface.items_tree
        if s.item_type == "SOCKET" and s.in_out == "INPUT"
    }
    for tag, ch in materials.mod_controls(m):
        if tag.startswith("mod:") and not ch.added:
            port = ports.get(tag.rsplit(":", 1)[1])
            if port is not None and hasattr(port, "default_value"):
                yield port, ch


def reset(m):
    for port, ch in sockets(m):
        if not ch.drivers():
            ch.disable()
            ch.holder.value = port.default_value
    tree = m.node_group
    if layerfx.kind_of(m) == "STABILIZE":
        from . import stabilize_motion

        tree[stabilize_motion.TARGET_ID] = ""
        m.id_data.update_tag()
        return
    if obj := warp.data_object(tree):
        mesh = obj.data
        animation.isolate(mesh)
        if b := animation.bag(mesh):
            for fc in list(b.fcurves):
                if fc.data_path.startswith("vertices[") and fc.data_path.endswith("].co"):
                    b.fcurves.remove(fc)
        if tree.get("bae_grid"):
            coords = np.array(warp.regular(*tree["bae_grid"], *tree["bae_extent"]), np.float32)
        else:
            coords = np.zeros((len(mesh.vertices), 3), np.float32)
        if len(coords) == len(mesh.vertices):
            mesh.vertices.foreach_set("co", coords.ravel())
            mesh.update()
    m.id_data.update_tag()


def clone(tree):
    group = materials.clone_graph(tree)
    warp.copy_points(group)
    return group


def release(t):
    obj = warp.data_object(t)
    if t and not t.users:
        bpy.data.node_groups.remove(t)
        warp.release(obj)


def capture(cls, scene, row, m, snapshot):
    from .fx_clip import TAG, Parameter

    ports = [Parameter.read(port, ch) for port, ch in sockets(m)]
    tree = m.node_group
    token = ""
    if snapshot:
        tree = clone(tree)
        token = model.unique()
        tree.name = ".剪贴板 · " + token
        tree[TAG] = token
    attrs = {"size": tuple(row.obj.get("bae_size", (1.0, 1.0))), "uid": key(m)}
    return cls(
        row.name,
        rate(scene),
        tree.name,
        token,
        layerfx.kind_of(m),
        name(m),
        not m.show_viewport,
        attrs,
        ports,
        True,
    )


def validate(row, record):
    from . import bounds

    obj = row.obj
    if row.locked or not obj or row.kind == "ADJUST":
        raise ValueError("请选择可编辑的画面图层")
    if record.kind == "STABILIZE" and row.kind != "MOVIE":
        raise ValueError("变形稳定器需要视频图层")
    if record.kind in layerfx.CORNERS:
        if obj.type != "MESH" or not obj.get("bae_size") or min(obj["bae_size"]) <= 0:
            raise ValueError("变形需要有宽度和高度的平面图层")
    elif record.kind in MOTIONS and obj.type not in {"MESH", "FONT", "CURVE"}:
        raise ValueError("请先选择文字、平面或三维模型图层")
    elif record.kind in layerfx.SHADOWS:
        if (
            not materials.tree_for(obj)
            or bounds.rectangular(obj)
            or obj.type not in {"MESH", "FONT", "CURVE"}
        ):
            raise ValueError("几何投影需要文字、非矩形形状或模型图层")


def retime(owner, scale, offset, ratio=(1.0, 1.0, 1.0)):
    b = animation.bag(owner)
    if not b:
        return
    for fc in b.fcurves:
        factor = ratio[fc.array_index] if fc.data_path.startswith("vertices[") and fc.array_index < 3 else 1
        for point in fc.keyframe_points:
            original = keys.Point.read(fc.array_index, point)
            original.write(point, original.t * scale + offset, scale, factor, original)
        fc.update()


def resize_mapping(t, prior, size):
    node = t.nodes.get("BA.LayerCoordinates")
    if not node:
        # Existing groups authored before the named coordinate node.
        for n in t.nodes:
            if n.bl_idname != "ShaderNodeVectorMath" or n.operation != "MULTIPLY_ADD":
                continue
            sx, sy, sz = n.inputs[1].default_value
            if abs(sx * prior[0] - 1) < 1e-5 and abs(abs(sy) * prior[1] - 1) < 1e-5 and sz == 0:
                node = n
                break
    if node and not node.inputs[1].is_linked:
        flip = -1 if node.inputs[1].default_value[1] < 0 else 1
        node.inputs[1].default_value = (1 / size[0], flip / size[1], 0)
    if test := t.nodes.get("BA.PinDet"):
        test.inputs[1].default_value = max(1e-12, size[0] * size[1] * 1e-7)


def reframe(t, obj, rec, scale, offset):
    prior = rec.attrs["size"]
    size = tuple(obj.get("bae_size", (1.0, 1.0)))
    pixel = layerfx.pixel_size(obj)
    ratio = (size[0] / prior[0], size[1] / prior[1], 1.0)
    if rec.kind in layerfx.CORNERS and size != prior:
        resize_mapping(t, prior, size)
    if rec.kind in layerfx.SHADOWS:
        for name, factor in (("BA.ShadowDistance", 1.0), ("BA.ShadowRadius", 0.215)):
            if node := t.nodes.get(name):
                node.inputs[1].default_value = pixel * factor
    if t.get("bae_time_motion"):
        t["bae_trim_range"] = ""
        if px := t.nodes.get("BA.PixelSize"):
            px.outputs[0].default_value = pixel
    if t.get("bae_extent"):
        t["bae_extent"] = size
    if t.get("bae_liquid"):
        t["bae_liquid"] = [*size, pixel]
    if ratio != (1.0, 1.0, 1.0):
        for socket in t.interface.items_tree:
            if (
                socket.item_type == "SOCKET"
                and socket.in_out == "INPUT"
                and socket.socket_type == "NodeSocketVector"
            ):
                socket.default_value = tuple(v * r for v, r in zip(socket.default_value, ratio))
    if helper := warp.data_object(t):
        mesh = helper.data
        if ratio != (1.0, 1.0, 1.0):
            coords = np.empty(3 * len(mesh.vertices), np.float32)
            mesh.vertices.foreach_get("co", coords)
            coords.reshape(-1, 3)[:] *= ratio
            mesh.vertices.foreach_set("co", coords)
            mesh.update()
        retime(mesh, scale, offset, ratio)
    retime(t, scale, offset)
    return ratio


def put(scene, row, record, created, first):
    from .fx_clip import TAG

    obj = row.obj
    t = clone(record.original())
    if TAG in t:
        del t[TAG]
    if record.token:
        t.name = record.label
    t["bae_title"] = record.label
    scale = rate(scene) / record.fps
    offset = scene.frame_current + scene.frame_subframe - scale * first if first is not None else 0.0
    try:
        ratio = reframe(t, obj, record, scale, offset)
        m = obj.modifiers.new(layerfx.NAMES.get(record.kind, record.label), "NODES")
        m.node_group = t
    except Exception:
        release(t)
        raise
    created.append((row, key(m)))
    m.show_viewport = m.show_render = not record.muted
    if record.kind == "STABILIZE":
        from . import shot, stabilize_motion

        obj["bae_tracker"] = True
        t.nodes["BA.TrackMaterial"].inputs["Material"].default_value = obj.active_material
        aux = warp.data_object(t)
        aux.data["bae_track_stamp"] = ""
        tex = materials.tree_for(obj).nodes.get("BA.Image")
        if record.origin != row.name:
            from pathlib import Path

            path = (
                Path(bpy.path.abspath(tex.image.filepath, library=tex.image.library))
                if tex and tex.image
                else None
            )
            t[stabilize_motion.TARGET_ID] = ""
            if (
                not path
                or not path.exists()
                or t.get("bae_analysis") != f"{path}|{path.stat().st_mtime_ns}"
            ):
                for k in (
                    "bae_shot_id",
                    "bae_count",
                    "bae_shot",
                    "bae_analysis",
                    "bae_error",
                    "bae_donors",
                ):
                    if k in t:
                        del t[k]
                t["bae_note"] = "素材已更改，请开始分析"
                from . import tracking

                uv = shot.grid(tracking.GRID, (1.0, 1.0))
                pts = (uv - 0.5) * obj["bae_size"]
                mesh = aux.data
                mesh.vertices.foreach_set("co", np.c_[pts, np.zeros(len(pts))].astype(np.float32).ravel())
                indices = np.empty(len(mesh.loops), np.int32)
                mesh.loops.foreach_get("vertex_index", indices)
                mesh.uv_layers[0].uv.foreach_set("vector", uv[indices].astype(np.float32).ravel())
                mesh.update()
        obj.modifiers.move(obj.modifiers.find(m.name), 0)
    elif record.kind in layerfx.CORNERS:
        pivot, _ = animation.anchor_info(obj)
        if pivot:
            obj.modifiers.move(obj.modifiers.find(m.name), obj.modifiers.find(pivot.name))
    elif record.kind in MOTIONS:
        from . import trim

        obj["bae_behavior"] = True
        trim.sync(scene, row, m)
    else:
        layerfx.shadow_material(obj)
    params = {p.key: p for p in record.ports}
    for port, ch in sockets(m):
        if param := params.get(port.identifier):
            param.apply(port, ch, scale, offset, ratio if port.socket_type == "NodeSocketVector" else None)
    layerfx.adjust_mesh(obj)
    obj.update_tag()
    return m


def move(obj, items, before):
    for group in (layerfx.CORNERS, layerfx.SHADOWS, MOTIONS):
        all_items = [m for m in obj.modifiers if layerfx.kind_of(m) in group]
        chosen = [m for m in items if m in all_items]
        if not chosen:
            continue
        index = next((i for i, m in enumerate(all_items) if key(m) == before), len(all_items))
        order = (
            [m for m in all_items[:index] if m not in chosen]
            + chosen
            + [m for m in all_items[index:] if m not in chosen]
        )
        # Preserve non-effect slots such as the anchor and the pin modifier.
        slots = [obj.modifiers.find(m.name) for m in all_items]
        for i, desired in zip(slots, order):
            j = obj.modifiers.find(desired.name)
            if j > i:
                obj.modifiers.move(j, i)
                if j > i + 1:
                    # Move the displaced effect back if there were hidden
                    # modifiers between the two slots.
                    obj.modifiers.move(i + 1, j)
    layerfx.adjust_mesh(obj)


def arrange(row, previous, incoming, duplicate):
    removals = []
    for rec, m in incoming:
        match = [old for old in previous if layerfx.kind_of(old) == rec.kind]
        if duplicate:
            old = next((o for o in match if key(o) == rec.attrs["uid"]), None)
            if old:
                m.node_group["bae_title"] = rec.label + " " + str(len(match) + 1)
                mods = row.obj.modifiers
                mods.move(mods.find(m.name), mods.find(old.name) + 1)
        elif len(match) == 1 and key(match[0]) not in removals:
            old = match[0]
            mods = row.obj.modifiers
            mods.move(mods.find(m.name), mods.find(old.name))
            removals.append(key(old))
    layerfx.adjust_mesh(row.obj)
    return removals
