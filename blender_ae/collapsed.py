# SPDX-License-Identifier: GPL-3.0-or-later
"""Apply a collapsed precomposition's own effects to its isolated camera image."""

import bpy

from . import deform, materials

FRAME = "bae_camera_plane"


def modifier(obj):
    return next(
        (m for m in obj.modifiers if m.type == "NODES" and m.node_group and m.node_group.get(FRAME)), None
    )


def remove(obj):
    existing = modifier(obj)
    if existing:
        tree = existing.node_group
        obj.modifiers.remove(existing)
        if not tree.users:
            bpy.data.node_groups.remove(tree)


def install(obj):
    """Undo the camera projection for the last step only. The inner
    objects already have the layer's transform and the parent's camera.
    The incoming geometry still carries editable UVs, masks and pins.
    """
    if modifier(obj):
        return
    w, h = obj["bae_size"]
    t = bpy.data.node_groups.new("预合成 · 摄像机画框", "GeometryNodeTree")
    t[FRAME] = True
    t.interface.new_socket(name="几何数据", in_out="INPUT", socket_type="NodeSocketGeometry")
    t.interface.new_socket(name="几何数据", in_out="OUTPUT", socket_type="NodeSocketGeometry")

    def create(key, x, y=0):
        return materials.node(t, key, x, y)

    inp = create("NodeGroupInput", -720)
    out = create("NodeGroupOutput", 920)
    cam = create("GeometryNodeInputActiveCamera", -720, -320)
    info = create("GeometryNodeCameraInfo", -500, -490)
    position = create("GeometryNodeInputPosition", -460, -160)
    transform = create("GeometryNodeObjectInfo", -220, -630)
    transform.transform_space = "RELATIVE"
    link = t.links.new
    link(cam.outputs[0], info.inputs[0])
    link(cam.outputs[0], transform.inputs[0])
    inverse = create("FunctionNodeInvertMatrix", -250, -380)
    link(info.outputs["Projection Matrix"], inverse.inputs[0])
    point = create("FunctionNodeProjectPoint", 10, -200)
    normalized = deform.Graph(t).vec("MULTIPLY", position.outputs[0], (2.0 / w, 2.0 / h, 0.0))
    link(normalized, point.inputs[0])
    link(inverse.outputs[0], point.inputs[1])
    local = create("FunctionNodeTransformPoint", 245, -180)
    link(point.outputs[0], local.inputs[0])
    link(transform.outputs["Transform"], local.inputs[1])
    surface = create("GeometryNodeSetPosition", 530, 0)
    link(inp.outputs[0], surface.inputs["Geometry"])
    link(local.outputs[0], surface.inputs["Position"])
    link(surface.outputs[0], out.inputs[0])
    m = obj.modifiers.new("预合成 · 摄像机画框", "NODES")
    m.node_group = t
    m.show_expanded = False


def needs(row):
    from . import animation, paths

    if (
        row.kind != "COMP"
        or not row.obj
        or row.obj.type != "MESH"
        or not row.source
        or row.obj.get("bae_cine")
    ):
        return False
    obj = row.obj
    if row.source.get("bae_psd_group_mask"):
        return True
    if row.matte_id or row.is_matte or row.blend != "NORMAL" or row.preserve_alpha or row.clipping:
        return True
    if abs(obj.color[3] - 1) > 1.0e-6 or any(
        fc.data_path == "color" and fc.array_index == 3 for fc in animation.curves(obj)
    ):
        return True
    if any(r.kind == "ADJUST" and r.enabled for r in row.source.bae.layers):
        return True
    if deform.pin_modifier(obj) or any(not n.mute for n in materials.effects(obj)):
        return True
    if any(m.show_render or m.show_viewport for m in materials.modifiers(obj)):
        return True
    n = deform.mask_node(obj)
    if n:
        for i in paths.indices(n):
            mode = paths.socket(n, i, "模式")
            if paths.is_closed(n, i) and (not mode or mode.default_value > 1 or n.id_data.animation_data):
                return True
    return False


SOURCE = "bae_shared_object"


def reference(source, collection):
    proxy = bpy.data.objects.new("合成 · " + source.name, source.data)
    proxy[SOURCE] = source
    proxy["bae_helper"] = True
    proxy.hide_select = True
    collection.objects.link(proxy)
    c = proxy.constraints.new("COPY_TRANSFORMS")
    c.target = source
    if proxy.type == "LIGHT":
        for key in ("hide_render", "hide_viewport"):
            from . import engine

            d = proxy.driver_add(key).driver
            engine.bind(d, source, key, "hidden")
            d.expression = "hidden"
    return proxy


def lights(stage):
    """Include lights from the containing scene without moving the originals."""
    from . import engine, projected

    row = projected.owner(stage)
    src = stage.get(projected.HOST) or row.id_data
    available = {
        obj for obj in src.objects if obj.type in {"LIGHT", "CAMERA"} and obj.get("bae_proxy") != row.name
    }
    if src.camera:
        available.add(src.camera)
    for p in list(stage.objects):
        if SOURCE not in p:
            continue
        original = p.get(SOURCE)
        if original in available:
            available.remove(original)
            if p.data != original.data:
                p.data = original.data
        else:
            bpy.data.objects.remove(p, do_unlink=True)
    root = engine.container(stage)
    for obj in available:
        reference(obj, root)
    camera(stage, row)


def camera(stage, row):
    parent = stage.get("bae_host_scene") or row.id_data
    target = parent.camera
    if parent.bae.auto_camera:
        target = next(
            (
                r.obj
                for r in parent.bae.layers
                if r.kind == "CAMERA" and r.enabled and r.first <= stage.frame_current_final < r.end
            ),
            target,
        )
    eye = next((o for o in stage.objects if o.type == "CAMERA" and o.get(SOURCE) == target), None)
    if eye and stage.camera != eye:
        stage.camera = eye


def sync(scene):
    """An outer effect, active closed mask, track matte or internal
    adjustment creates a compositing boundary. Undoing it restores intersections.
    """
    from . import compositions, engine, projected

    for row in scene.bae.layers:
        if not row.source or not row.obj:
            continue
        if row.kind == "COMP" and row.obj.type == "MESH":
            if needs(row) != bool(row.stage):
                compositions.rebuild(scene, row)
                engine.set_range(row, compositions.permitted(scene, row) and bool(row.stage))
            if row.stage:
                lights(row.stage)
        if row.stage:
            # Pin and spatial modifiers operate before projection.
            mods = row.obj.modifiers
            frame = modifier(row.obj)
            coords = projected.uv_modifier(row.obj)
            if coords and mods[-1] != coords:
                mods.move(mods.find(coords.name), len(mods) - 1)
            if frame and mods[-2] != frame:
                mods.move(mods.find(frame.name), len(mods) - 2)
