# SPDX-License-Identifier: GPL-3.0-or-later
"""Open an exchange scene as an editable Blender composition, with per-instance controls."""

import math
from pathlib import Path

import bpy
import numpy as np
from mathutils import Euler

from . import (
    animation,
    c4d_mesh,
    c4d_reader,
    canvas,
    compositions,
    engine,
    materials,
    model,
)
from .c4d_reader import number, vector
from .timing import rate

CODE = "E05.00"
PASSES = ("完整画面", "基础颜色", "法线", "轮廓")
UNSUPPORTED = {5105: "天空", 5122: "背景", 1025800: "脚本", 5101: "样条"}
CAMERA = "bae_cine_camera"
LAYERS = "bae_cine_hidden"


def native(item, doc):
    opts = item.properties
    name = item.name
    if item.kind == 5103:
        data = bpy.data.cameras.new(name)
        data.sensor_fit = "HORIZONTAL"
        data.sensor_width = max(1.0, min(100.0, number(opts.get(1006), 36.0)))
        data.lens = max(1.0, min(5000.0, number(opts.get(500), 36.0)))
        data.shift_x = number(opts.get(1118))
        data.shift_y = number(opts.get(1119)) * doc.height / doc.width
        data.display_size = 0.35
        data.clip_start = 0.005
        data.clip_end = 10000.0
        return data, "CAMERA"
    if item.kind == 5102:
        light = {1: "SPOT", 2: "SPOT", 3: "SUN", 4: "SUN", 8: "AREA"}.get(number(opts.get(90002)), "POINT")
        data = bpy.data.lights.new(name, light)
        data.color = vector(opts.get(90000), (1.0, 1.0, 1.0))
        data.energy = (3.0 if light == "SUN" else 360.0) * max(0.0, number(opts.get(90001), 1.0))
        if light == "AREA":
            data.size = max(0.01, number(opts.get(100011), 200.0) * c4d_mesh.UNIT)
        return data, "LIGHT"
    if item.kind == 5178 and isinstance(opts.get(2111), str):
        data = engine.text_data(name, opts[2111])
        data.size = max(0.01, number(opts.get(2115), 200.0) * c4d_mesh.UNIT)
        return data, "TEXT"
    shape = c4d_mesh.shape(item)
    if shape:
        return shape, "MESH" if isinstance(shape, bpy.types.Mesh) else "OBJECT"
    return None, "NULL"


def scale_lights(source, objects):
    # C4D's default omnidirectional lights can have no attenuation. Match the
    # illumination around the nearest object instead of assuming a fixed wattage.
    targets = [o for o in objects if o.type in {"MESH", "FONT", "CURVE"}]
    if not targets:
        return
    source.view_layers[0].update()
    lows = []
    highs = []
    for obj in targets:
        local = np.array(obj.bound_box)
        corners = local @ np.array(obj.matrix_world.to_3x3()).T + np.array(obj.matrix_world.translation)
        lows.append(corners.min(axis=0))
        highs.append(corners.max(axis=0))
    for light in objects:
        if light.type != "LIGHT" or light.data.type == "SUN":
            continue
        pos = np.array(light.matrix_world.translation)
        dist = np.linalg.norm(pos - np.clip(pos, lows, highs), axis=1).min()
        light.data.energy *= float(np.clip(32.0 * max(0.45, dist) ** 2 / 360.0, 0.01, 1.0e7))


def keyframes(row, item, fps):
    if not item.tracks:
        return
    data = animation.channels(row)
    for (name, index), samples in item.tracks.items():
        if name not in data:
            continue
        ch = data[name]
        factor = 1.0
        if name == "P":
            factor = c4d_mesh.UNIT * c4d_mesh.BASIS[index]
        elif name == "R":
            factor = (1.0, 1.0, -1.0)[index]
            index = (1, 0, 2)[index]
        elif name == "T" and row.kind == "LIGHT":
            factor = row.obj.data.energy / max(0.001, number(item.properties.get(90001), 1.0))
        ch.insert(samples[0][0] * fps, index)
        curve = ch.fcurves(index)[0]
        if len(samples) > 1:
            curve.keyframe_points.add(len(samples) - 1)
        for point, (t, value, lt, lv, rt, rv, style) in zip(curve.keyframe_points, samples):
            point.co = t * fps, value * factor
            point.interpolation = {2: "LINEAR", 3: "CONSTANT"}.get(style, "BEZIER")
            point.handle_left_type = point.handle_right_type = "FREE"
            point.handle_left = ((t + min(0.0, lt)) * fps, (value + lv) * factor)
            point.handle_right = ((t + max(0.0, rt)) * fps, (value + rv) * factor)
        curve.update()
        ch.owner.update_tag()


def overview(source, camera, objects):
    """Frame camera-less scenes, including an edge-on ground plane."""
    source.view_layers[0].update()
    bounds = [
        np.array(o.bound_box) @ np.array(o.matrix_world.to_3x3()).T + np.array(o.matrix_world.translation)
        for o in objects
        if o.type in {"MESH", "FONT", "CURVE"} and not o.hide_render and o.get("bae_c4d_type") != 5104
    ]
    if not bounds:
        return
    corners = np.concatenate(bounds)
    low, high = corners.min(axis=0), corners.max(axis=0)
    center = (low + high) * 0.5
    view = np.array((0.56, 0.52, 1.0))
    view /= np.linalg.norm(view)
    from mathutils import Vector

    rot = Vector(-view).to_track_quat("-Z", "Y")
    oriented = (corners - center) @ np.array(rot.to_matrix())
    half_angle = np.array((0.5, 0.5 * engine.aspect(source)))
    depth = max(0.1, np.max((np.abs(oriented[:, :2]) / half_angle) * 1.22 + oriented[:, 2:]))
    camera.rotation_euler = rot.to_euler("XYZ")
    camera.location = center + view * depth
    camera.data.clip_start = min(0.01, depth * 0.01)
    camera.data.clip_end = max(1000.0, depth * 5.0)


def generators(doc, objects, skipped):
    for item, obj in zip(doc.objects, objects):
        current = item.parent
        while current >= 0:
            parent, control = doc.objects[current], objects[current]
            p = parent.properties
            if parent.kind == 5142 and obj.type == "MESH":
                m = obj.modifiers.new("对称", "MIRROR")
                m.mirror_object = control
                axis = {0: 2, 1: 0, 2: 1}.get(number(p.get(1000), 1), 0)
                m.use_axis = tuple(i == axis for i in range(3))
                m.use_mirror_merge = bool(number(p.get(1001), 1))
                m.merge_threshold = max(0.0, number(p.get(1002), 0.01) * c4d_mesh.UNIT)
            if parent.kind == 1007455 and obj.type == "MESH":
                m = obj.modifiers.new("细分曲面", "SUBSURF")
                limit = max(
                    0, min(4, int(math.log(max(1.0, 500000.0 / max(1, len(obj.data.polygons))), 4)))
                )
                m.levels = min(limit, max(0, int(number(p.get(1000), 2))))
                m.render_levels = min(limit, max(0, int(number(p.get(1001), 3))))
                if p.get(1003) == 2109:
                    m.subdivision_type = "SIMPLE"
            if parent.kind == 5116:
                if obj.type in {"CURVE", "FONT"}:
                    distance = np.linalg.norm(vector(p.get(1002), (0.0, 0.0, 20.0)))
                    obj.data.extrude = float(distance) * c4d_mesh.UNIT * 0.5
                else:
                    skipped.add("挤出")
            current = parent.parent


def make_source(scene, doc, title):
    duration = max(
        math.ceil((scene.frame_end - scene.frame_start + 1) * doc.fps / rate(scene)),
        min(1048573, round(doc.duration * doc.fps) + 1),
    )
    source = engine.new_scene(
        title, camera=False, width=doc.width, height=doc.height, fps=round(doc.fps), duration=duration
    )
    source.render.fps_base = round(doc.fps) / doc.fps
    source.bae.width = scene.bae.width
    objects = []
    lookup = {item.identity: item for item in doc.objects if item.identity}
    cameras = []
    collection = engine.container(source)
    skipped = set(doc.skipped)
    try:
        for item in doc.objects:
            target = (
                lookup.get(c4d_reader.link(item.properties.get(1001)))
                if item.kind == 5126 and item.mesh is None
                else None
            )
            if target and target.kind != 5126:
                data, kind = native(target, doc)
            else:
                data, kind = native(item, doc)
            obj = bpy.data.objects.new(item.name, data)
            collection.objects.link(obj)
            if item.parent >= 0:
                obj.parent = objects[item.parent]
            obj.location = c4d_mesh.convert(item.position)
            obj.scale = item.scale
            obj.rotation_mode = "ZXY"
            obj.rotation_euler = (item.rotation[1], item.rotation[0], -item.rotation[2])
            obj["bae_c4d_type"] = item.kind
            if kind in {"MESH", "TEXT", "OBJECT"}:
                color_name, color = doc.colors.get(
                    item.material or (target.material if target else None), ("材质", (0.55, 0.55, 0.55))
                )
                obj.color = (*color, 1.0)
                if kind == "MESH":
                    materials.add_anchor(obj)
                mat = materials.create(obj, lit=True)
                mat.name = color_name
            elif kind == "NULL":
                obj.empty_display_size = 0.16
                if item.kind not in {5140, 5116, 5142, 1007455} and item.kind in c4d_reader.NAMES:
                    skipped.add(UNSUPPORTED.get(item.kind, c4d_reader.NAMES[item.kind]))
            row = engine.add_row(source, obj, kind, index=len(objects))
            row.enabled = item.visible
            objects.append(obj)
            if kind == "CAMERA" and item.visible:
                cameras.append(row.name)
        if not any(obj.type != "EMPTY" for obj in objects):
            raise ValueError("未找到可转换的网格、灯光或摄像机")
        generators(doc, objects, skipped)
        scale_lights(source, objects)
        if not cameras:
            fallback = engine.create(source, "CAMERA", "场景概览")
            overview(source, fallback.obj, objects)
        else:
            source.camera = source.bae.layers[cameras[0]].obj
        for obj, item in zip(objects, doc.objects):
            keyframes(source.bae.layers[obj["bae_id"]], item, doc.fps)
        if skipped:
            source["bae_skipped"] = "、".join(sorted(skipped)[:12])
        engine.refresh(source)
        source.frame_set(0)
        first = next((r for r in source.bae.layers if r.kind == "MESH"), source.bae.layers[0])
        model.select(source, first, sync=False)
        return source
    except Exception:
        discard(source)
        raise


def discard(source):
    """Remove only objects that belong to the uncommitted import."""
    owned = [o for o in source.objects if len(o.users_scene) == 1 and o.get("bae_id")]
    data = {o.data for o in owned if o.data}
    mats = {o.active_material for o in owned if o.active_material}
    collections = [c for c in source.collection.children if c.get("bae_objects") and c.users == 1]
    world = source.world
    bpy.data.scenes.remove(source)
    for obj in owned:
        bpy.data.objects.remove(obj, do_unlink=True)
    for block in collections:
        if block.users == 0:
            bpy.data.collections.remove(block)
    for group in (data, mats, {world}):
        unused = [d for d in group if d and d.users == 0]
        if unused:
            bpy.data.batch_remove(ids=unused)


def enabled(row):
    return bool(row and row.kind == "COMP" and row.source and row.obj and row.obj.get("bae_cine"))


def cameras(row):
    return [r for r in row.source.bae.layers if r.obj and r.kind == "CAMERA"]


def apply(scene, row, preferred=True):
    if not row or not row.obj or row.kind != "COMP" or not row.source or row.locked:
        raise ValueError("请导入 .c4d 文件，或选择共享三维空间的预合成")
    obj = row.obj
    if not obj.get("bae_cine"):
        obj["bae_cine"] = True
        choices = cameras(row)
        obj[CAMERA] = next((c.name for c in choices if c.enabled), "") if preferred else ""
        obj["bae_cine_sync"] = False
        obj["bae_cine_pass"] = 0
        obj[LAYERS] = ""
        compositions.rebuild(scene, row)
        engine.refresh(scene)
    return row


def load(scene, path, first):
    path = Path(path)
    doc = c4d_reader.load(path)
    title = path.stem
    source = make_source(scene, doc, title)
    obj = None
    row = None
    try:
        obj = bpy.data.objects.new(title, None)
        engine.container(scene).objects.link(obj)
        obj.empty_display_size = 0.4
        length = max(1, round((source.frame_end + 1) * rate(scene) / rate(source)))
        row = engine.add_row(scene, obj, "COMP", first=first, duration=length)
        row.source = source
        row.path = str(path)
        row.media_length = length
        apply(scene, row)
        if source.get("bae_skipped"):
            canvas.status["text"] = "未转换  " + source["bae_skipped"]
        return row
    except Exception:
        if row:
            engine.delete(scene, row)
        elif obj:
            bpy.data.objects.remove(obj, do_unlink=True)
        discard(source)
        raise


def proxy(scene, row, uid):
    return next(
        (o for o in scene.objects if o.get(compositions.TAG) == row.name and o.get("bae_route") == uid),
        None,
    )


def camera(scene, row):
    uid = row.obj.get(CAMERA, "")
    if uid:
        child = row.source.bae.layers.get(uid)
        if child and child.enabled and not hidden(row, child):
            return proxy(scene, row, uid)
    return None


def hidden(row, child):
    return child.name in row.obj.get(LAYERS, "").split("|")


def pass_material(obj, which):
    """Render diagnostic passes in EEVEE without changing source materials."""
    if not obj.active_material:
        return
    mat = bpy.data.materials.new(PASSES[which])
    if not mat.node_tree:
        mat.use_nodes = True
    mat["bae_instance"] = True
    t = mat.node_tree
    t.nodes.clear()
    out = materials.node(t, "ShaderNodeOutputMaterial", 240)
    glow = materials.node(t, "ShaderNodeEmission", 0)
    t.links.new(glow.outputs[0], out.inputs[0])
    if which == 1:
        source = materials.node(t, "ShaderNodeObjectInfo", -210)
        t.links.new(source.outputs["Color"], glow.inputs[0])
    elif which == 2:
        normal = materials.node(t, "ShaderNodeNewGeometry", -700)
        transform = materials.node(t, "ShaderNodeVectorTransform", -490)
        transform.vector_type = "NORMAL"
        transform.convert_from = "WORLD"
        transform.convert_to = "CAMERA"
        t.links.new(normal.outputs["Normal"], transform.inputs[0])
        mix = materials.node(t, "ShaderNodeVectorMath", -240)
        mix.operation = "MULTIPLY_ADD"
        mix.inputs[1].default_value = (0.5,) * 3
        mix.inputs[2].default_value = (0.5,) * 3
        t.links.new(transform.outputs[0], mix.inputs[0])
        t.links.new(mix.outputs[0], glow.inputs[0])
    for slot in obj.material_slots:
        slot.link = "OBJECT"
        slot.material = mat


def extract(scene, row, child):
    """Bake the evaluated projection or world transform to independent action slots."""
    from .tracking import bake

    source = proxy(scene, row, child.name)
    if not source:
        raise ValueError("源图层已改变，重新进入场景再返回")
    kind = child.kind if child.kind in {"CAMERA", "LIGHT"} else "NULL"
    name = "提取 · " + child.title
    start = row.first
    duration = row.end - row.first
    current, sub = scene.frame_current, scene.frame_subframe

    def parents(current):
        while current:
            yield current
            current = current.parent

    moving = any(
        o.animation_data
        and (o.animation_data.action or o.animation_data.nla_tracks)
        or o.constraints
        or o.data
        and o.data.animation_data
        for o in parents(source)
    )
    frames = np.arange(row.first, row.end if moving else row.first + 1)
    if not len(frames):
        raise ValueError("没有可提取的帧")
    values = {k: [] for k in ("P", "R", "S")}
    if kind in {"CAMERA", "LIGHT"}:
        values["T"] = []
    prev = Euler()
    try:
        for f in frames:
            scene.frame_set(int(f))
            loc, rot, scale = source.matrix_world.decompose()
            prev = rot.to_euler("XYZ", prev)
            values["P"].append(tuple(loc))
            values["R"].append(tuple(prev))
            values["S"].append(tuple(scale))
            if kind == "CAMERA":
                values["T"].append(source.data.lens)
            if kind == "LIGHT":
                values["T"].append(source.data.energy)
    finally:
        scene.frame_set(current, subframe=sub)
    added = engine.create(scene, kind, name, first=start, duration=duration)
    try:
        if kind in {"CAMERA", "LIGHT"}:
            old = added.obj.data
            added.obj.data = source.data.copy()
            added.obj.data.animation_data_clear()
            if old.users == 0:
                bpy.data.batch_remove(ids=[old])
        controls = animation.channels(added)
        for code, items in values.items():
            if code not in controls:
                continue
            arr = np.array(items)
            if np.allclose(arr, arr[0], rtol=0.0, atol=1.0e-7):
                if code in {"P", "R", "S"}:
                    setattr(
                        added.obj, {"P": "location", "R": "rotation_euler", "S": "scale"}[code], items[0]
                    )
                continue
            bake(controls[code], frames, arr)
        scene.frame_set(current, subframe=sub)
        return added
    except Exception:
        engine.delete(scene, added)
        raise


def action(scene, row, op, arg=""):
    if not enabled(row) or row.locked:
        raise ValueError("请先选择场景图层")
    obj = row.obj
    targets = [row]
    if op in {"camera", "pass"} and obj.get("bae_cine_sync"):
        targets = [
            r
            for r in scene.bae.layers
            if enabled(r) and not r.locked and r.source == row.source and r.obj.get("bae_cine_sync")
        ]
    if op == "extract":
        child = row.source.bae.layers.get(arg)
        if not child or not child.obj:
            raise ValueError("源图层已移除")
        return extract(scene, row, child)
    if op == "sync":
        obj["bae_cine_sync"] = not obj.get("bae_cine_sync")
        return
    if op == "hide":
        keys = set(filter(None, obj.get(LAYERS, "").split("|")))
        keys.symmetric_difference_update({arg})
        obj[LAYERS] = "|".join(sorted(keys))
    elif op == "pass":
        mode = (obj.get("bae_cine_pass", 0) + 1) % len(PASSES)
        for r in targets:
            r.obj["bae_cine_pass"] = mode
    elif op == "camera":
        opts = ["", *(r.name for r in cameras(row))]
        uid = obj.get(CAMERA, "")
        chosen = opts[(opts.index(uid) + 1) % len(opts)] if uid in opts else ""
        for r in targets:
            r.obj[CAMERA] = chosen
    elif op == "refresh":
        if not row.path:
            raise ValueError("这个预合成没有源文件")
        incoming = make_source(scene, c4d_reader.load(bpy.path.abspath(row.path)), Path(row.path).stem)
        row.source = incoming
        choices = cameras(row)
        obj[CAMERA] = choices[0].name if obj.get(CAMERA) and choices else ""
        obj[LAYERS] = ""
        row.media_length = (incoming.frame_end + 1) * rate(scene) / rate(incoming)
    elif op == "remove":
        for key in ("bae_cine", CAMERA, LAYERS, "bae_cine_pass", "bae_cine_sync"):
            if key in obj:
                del obj[key]
    else:
        raise ValueError("场景操作无效")
    for target in targets:
        compositions.rebuild(scene, target)
    engine.refresh(scene)
    scene.frame_set(scene.frame_current)


def panel(c, y, w, row):
    from . import icons
    from .canvas import BLUE, CARD, DIM, GOLD, TEXT

    obj = row.obj
    source = row.source
    c.rect(0, y, w - 6, 21, CARD)
    c.icon(15, y + 10, "SCENE_DATA", DIM, 14)
    c.label(28, y + 10, "CINEWARE 场景", TEXT, 10.8, w - 72)
    c.iconbtn(w - 27, y + 1, 17, 18, "X", "cine", "remove", size=12)
    y += 23
    c.btn(8, y, 76, 18, "进入场景", "enter", row.name, bg=None, col=BLUE, size=10)
    if row.path:
        c.btn(85, y, 81, 18, "重新读取", "cine", "refresh", bg=None, col=BLUE, size=10)
    y += 21
    if source.get("bae_skipped"):
        c.label(11, y + 8, "未转换  " + source["bae_skipped"], GOLD, 9.6, w - 19)
        y += 19
    cam = source.bae.layers.get(obj.get(CAMERA, ""))
    for label, name, op in (
        ("摄像机", cam.title if cam else "合成摄像机", "camera"),
        ("通道", PASSES[obj.get("bae_cine_pass", 0)], "pass"),
        ("同步实例", "开" if obj.get("bae_cine_sync") else "关", "sync"),
    ):
        c.label(15, y + 10, label, TEXT, 10.1, 66)
        c.btn(84, y, max(70, w - 99), 18, name, "cine", op, bg=CARD, col=BLUE, size=10)
        y += 21
    y += 4
    c.rect(0, y, w - 6, 20, CARD)
    c.label(11, y + 10, "场景图层", DIM, 10.1, w - 80)
    c.label(w - 12, y + 10, "提取到合成", DIM, 9.6, 62, "RIGHT")
    y += 22
    for child in source.bae.layers:
        if not child.obj:
            continue
        if c.top - 20 < y < c.bottom:
            shown = not hidden(row, child)
            c.iconbtn(
                6,
                y,
                18,
                18,
                "HIDE_OFF" if shown else "HIDE_ON",
                "cine",
                "hide",
                child.name,
                col=TEXT if shown else DIM,
                size=13,
            )
            c.icon(34, y + 9, icons.layer(child), DIM, 13)
            c.label(48, y + 9, child.title, TEXT if shown else DIM, 10.0, w - 123)
            title = {"CAMERA": "摄像机", "LIGHT": "灯光"}.get(child.kind, "空对象")
            c.btn(w - 69, y, 58, 18, title, "cine", "extract", child.name, bg=None, col=BLUE, size=10)
        y += 20
    return y + 5
