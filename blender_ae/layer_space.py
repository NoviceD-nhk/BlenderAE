# SPDX-License-Identifier: GPL-3.0-or-later
"""Switch a layer between world space and the composition's orthographic canvas.

A native Copy Transforms constraint reads a private, unlinked transform. Neither
the object's action nor its parenting is overwritten. The two poses survive a
round trip, including when a file is rendered without the add-on.
"""

import math

import bpy
from mathutils import Matrix, Vector

from . import animation, materials, model

CONTROL = "bae_2d_transform"
STAGE = "bae_2d_canvas"
HELPER = "bae_2d_aux"
RESTORE = "bae_2d_restore_lights"


def supported(row):
    return bool(
        row and row.obj and (
            row.kind in model.CARDS or row.kind in {"MESH", "GEOMETRY"}
            or row.native_parts or row.kind == "OBJECT" and row.obj.type in {"CURVE", "SURFACE"}
        )
    )


def transform(row):
    if row.is_2d and (control := row.obj.get(CONTROL)):
        return control
    return row.obj


def projection(scene, matrix):
    """Capture the local camera scale at the pivot, including shifted lenses."""
    camera = scene.camera
    if not camera:
        return matrix, 1.0
    m = camera.matrix_world.normalized().inverted_safe() @ matrix
    frame = camera.data.view_frame(scene=scene)
    width = max(v.x for v in frame) - min(v.x for v in frame)
    center = sum(frame, Vector()) / 4
    factor = scene.bae.width / width
    x, y, z = m.translation
    if camera.data.type != "ORTHO":
        if z >= -1e-6:
            m.translation = (0, 0, 0)
            return m, 1.0
        zoom = abs(center.z / z)
    else:
        zoom = 1
    m.translation = ((x * zoom - center.x) * factor, (y * zoom - center.y) * factor, 0)
    return m, zoom * factor


def inherit_keys(obj, control, flat, factor):
    """Copy editable axes once, keeping interpolation, easing and handles."""
    bag = animation.bag(obj)
    if not bag:
        return
    for src in bag.fcurves:
        path, i = src.data_path, src.array_index
        if (
            path not in {"location", "scale", "rotation_euler"}
            or (path == "location" or flat and path == "scale") and i == 2
            or flat and path == "rotation_euler" and i != 2
        ):
            continue
        if not animation.bag(control):
            control.keyframe_insert(data_path=path, index=i, frame=0)
            target = animation.bag(control)
            target.fcurves.remove(target.fcurves[0])
        fc = animation.bag(control).fcurves.new_from_fcurve(src)
        mul = 1.0 if path == "rotation_euler" else factor
        offset = getattr(control, path)[i] - getattr(obj, path)[i] * mul
        if abs(mul - 1) < 1e-7 and abs(offset) < 1e-7:
            continue
        for pt in fc.keyframe_points:
            left, y, right = pt.handle_left.y, pt.co.y, pt.handle_right.y
            pt.co.y = y * mul + offset
            pt.handle_left.y = left * mul + offset
            pt.handle_right.y = right * mul + offset
        fc.update()


def new_transform(scene, row):
    obj = row.obj
    m, factor = projection(scene, obj.matrix_world.copy())
    control = bpy.data.objects.new("二维变换 · " + row.title, None)
    control["bae_helper"] = True
    control.location = (*m.translation.xy, 0)
    flat = row.kind in model.CARDS
    if flat:
        # A foreshortened plane becomes a rectangle. Preserve the on-screen
        # length and heading of X and the perpendicular component of Y.
        x, y = m.col[0].xy, m.col[1].xy
        if x.length < 1e-5 or abs(x.cross(y)) < 1e-5:
            control.rotation_euler.z = obj.rotation_euler.z
            control.scale = (obj.scale.x * factor, obj.scale.y * factor, 1)
        else:
            sign = -1 if obj.scale.x < 0 else 1
            control.rotation_euler.z = math.atan2(sign * x.y, sign * x.x)
            control.scale = (sign * x.length * factor, sign * x.cross(y) / x.length * factor, 1)
    else:
        _, rotation, scale = m.decompose()
        control.rotation_euler = rotation.to_euler("XYZ", obj.rotation_euler)
        control.scale = scale * factor
    inherit_keys(obj, control, flat, factor)
    obj[CONTROL] = control
    return control


def constraint(obj, control):
    return next((c for c in obj.constraints if c.type == "COPY_TRANSFORMS" and c.target == control), None)


def clone_transform(obj, chain=None):
    src = obj.get(CONTROL)
    if not src:
        return
    target = src.copy()
    if chain:
        from . import compositions

        compositions.native_time_curve(target, chain)
    else:
        animation.isolate(target)
    obj[CONTROL] = target
    if follow := constraint(obj, src):
        follow.target = target


def release_transform(obj):
    control = obj.get(CONTROL)
    if control:
        if follow := constraint(obj, control):
            obj.constraints.remove(follow)
        del obj[CONTROL]
        if not control.users:
            bpy.data.objects.remove(control)


def swap_anchor(row):
    """Keep the inactive pivot and its keyframes on the same object/action."""
    obj = row.obj
    mod, key = animation.anchor_info(obj)
    if not mod:
        return
    socket = getattr(mod.properties.inputs, key, None)
    if not socket:
        return
    channel = animation.Channel(socket, "value", "锚点", (0, 1, 2), indexed=True)
    if channel.drivers():
        return  # Explicit expression bindings continue to drive both spaces.
    key = "bae_alternate_anchor"
    path, parked = channel.path, '["' + key + '"]'
    first = key not in obj
    active = tuple(socket.value)
    saved = active if first else tuple(obj[key])
    obj[key] = active
    socket.value = saved
    bag = animation.bag(obj)
    if not bag or not any(fc.data_path in {path, parked} for fc in bag.fcurves):
        return
    animation.isolate(obj)
    curves = animation.bag(obj).fcurves
    original = [f for f in curves if f.data_path == path]
    if first:
        for fc in original:
            curves.new_from_fcurve(fc, data_path=parked)
    else:
        for fc in list(curves):
            if fc.data_path == parked:
                fc.data_path = path
        for fc in original:
            fc.data_path = parked
    obj.update_tag()


def switch(scene, row, enabled):
    if not supported(row) or row.locked or row.is_2d == enabled:
        return False
    obj = row.obj
    if enabled:
        control = obj.get(CONTROL) or new_transform(scene, row)
        lit = materials.accepts_lights(row)
        if lit:
            materials.set_accepts_lights(row, False)
            obj[RESTORE] = True
        elif lit is None:
            native_surfaces(row, True)
        follow = obj.constraints.new("COPY_TRANSFORMS")
        follow.name = "二维画布"
        follow.target = control
        row.is_2d = True
    else:
        row.is_2d = False
        if control := obj.get(CONTROL):
            if follow := constraint(obj, control):
                obj.constraints.remove(follow)
        if RESTORE in obj:
            materials.set_accepts_lights(row, True)
            del obj[RESTORE]
        else:
            native_surfaces(row, False)
    swap_anchor(row)
    return True


def toggle(scene, row):
    if not supported(row) or row.locked:
        return None
    enabled = not row.is_2d
    rows = model.selection(scene, unlocked=True) if row.selected else [row]
    if enabled:
        scene.view_layers[0].update()
    changed = []
    try:
        for item in rows:
            if switch(scene, item, enabled):
                changed.append(item)
    except Exception:
        for item in reversed(changed):
            switch(scene, item, not enabled)
        raise
    return enabled


# Native meshes may share a material with a 3D neighbour. Use object slots
# and a local copy of the base-colour path, never edit the source node tree.
SLOTS = "bae_2d_materials"
BASE = "bae_2d_original"


def unlit(source):
    temp = source.copy() if source else bpy.data.materials.new("二维 · 默认表面")
    temp[HELPER] = True
    if source:
        temp.name = "二维 · " + source.name
        temp[BASE] = source
    if not temp.node_tree:
        temp.use_nodes = True
    tree = temp.node_tree
    nodes = tree.nodes
    output = next((n for n in nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None)
    if not output:
        output = nodes.new("ShaderNodeOutputMaterial")
    shaders = [n for n in nodes if n.type in {"BSDF_PRINCIPLED", "BSDF_DIFFUSE"}]
    if not shaders and output.inputs[0].is_linked and output.inputs[0].links[0].from_node.type == "EMISSION":
        return temp
    if not shaders:
        shaders = [None]
    for shader in shaders:
        # Preserve texture inputs and existing mix/transparent branches.
        if shader and not shader.outputs[0].is_linked:
            continue
        x, y = shader.location if shader else (0, 0)
        emit = materials.node(tree, "ShaderNodeEmission", x, y + 260)
        color = shader.inputs[0] if shader else None
        if color and color.is_linked:
            tree.links.new(color.links[0].from_socket, emit.inputs[0])
        else:
            emit.inputs[0].default_value = color.default_value if color else temp.diffuse_color
        socket = emit.outputs[0]
        alpha = shader.inputs.get("Alpha") if shader else None
        if alpha and (alpha.is_linked or alpha.default_value < 1):
            mix = materials.node(tree, "ShaderNodeMixShader", x + 200, y + 390)
            clear = materials.node(tree, "ShaderNodeBsdfTransparent", x, y + 410)
            if alpha.is_linked:
                tree.links.new(alpha.links[0].from_socket, mix.inputs[0])
            else:
                mix.inputs[0].default_value = alpha.default_value
            tree.links.new(clear.outputs[0], mix.inputs[1])
            tree.links.new(socket, mix.inputs[2])
            socket = mix.outputs[0]
        targets = [link.to_socket for link in shader.outputs[0].links] if shader else [output.inputs[0]]
        for dest in targets:
            tree.links.new(socket, dest)
    return temp


def native_surfaces(row, enabled):
    if row.managed and row.kind in model.CARDS and SLOTS not in row.obj:
        return
    objects = {row.obj}
    objects.update(p.obj for p in row.native_parts if p.obj)
    copies = {}
    empty = set()
    for obj in objects:
        if obj.type not in {"MESH", "CURVE", "FONT", "SURFACE"}:
            continue
        if enabled:
            if SLOTS in obj or not obj.is_editable:
                continue
            if not obj.material_slots:
                if not obj.data.is_editable:
                    continue
                obj.data.materials.append(None)
                obj.data["bae_2d_empty_slot"] = True
            states = []
            for slot in obj.material_slots:
                src = slot.material
                if src not in copies:
                    copies[src] = unlit(src)
                states.append("O" if slot.link == "OBJECT" else "D")
                slot.link = "OBJECT"
                slot.material = copies[src]
            obj[SLOTS] = "".join(states)
        elif SLOTS in obj:
            saved = obj[SLOTS]
            for link, slot in zip(saved, obj.material_slots):
                tmp = slot.material
                if not tmp or not tmp.get(HELPER):
                    continue
                slot.material = tmp.get(BASE) if link == "O" else None
                if link != "O":
                    slot.link = "DATA"
                if not tmp.users:
                    bpy.data.materials.remove(tmp)
            del obj[SLOTS]
            if obj.data.get("bae_2d_empty_slot"):
                empty.add(obj.data)
    # A character can have hundreds of instances sharing a slotless mesh.
    # Check all outside users in one pass, after restoring the full group.
    if any(data.users > 1 for data in empty):
        empty.difference_update({
            o.data for o in bpy.data.objects
            if o.data in empty and o.material_slots and o.material_slots[0].material
        })
    for data in empty:
        if len(data.materials) == 1 and not data.materials[0]:
            data.materials.clear()
        del data["bae_2d_empty_slot"]


def users(obj):
    return tuple(s for s in obj.users_scene if not s.get(HELPER))


def setup(scene, aux):
    # Copy only changes. Setting even an unchanged resolution tags the depsgraph.
    cam = aux.camera
    if cam.data.ortho_scale != scene.bae.width:
        cam.data.ortho_scale = scene.bae.width
    for group, names in (
        ("render", ("engine", "resolution_x", "resolution_y", "resolution_percentage",
                    "pixel_aspect_x", "pixel_aspect_y", "fps", "fps_base", "filter_size",
                    "motion_blur_shutter", "motion_blur_position")),
        ("eevee", ("taa_render_samples", "taa_samples")),
    ):
        src, dst = getattr(scene, group), getattr(aux, group)
        for name in names:
            value = getattr(src, name)
            if value != getattr(dst, name):
                setattr(dst, name, value)
    if scene.render.engine == "CYCLES":
        for attr in ("samples", "use_denoising", "device"):
            if getattr(aux.cycles, attr) != getattr(scene.cycles, attr):
                setattr(aux.cycles, attr, getattr(scene.cycles, attr))


def prepare(scene, parts, groups):
    """One independent camera per composition. Reuse the actual pass collections."""
    from . import layer_stack

    wanted = {p.index: p for p in parts if p.index and p.canvas}
    if not wanted:
        dispose(scene)
        return
    aux = scene.get(STAGE)
    if not aux:
        aux = bpy.data.scenes.new("二维画布 · " + scene.name)
        aux[HELPER] = True
        aux.render.use_sequencer = False
        aux.render.film_transparent = True
        data = bpy.data.cameras.new("二维 · 正交")
        data.type = "ORTHO"
        data.sensor_fit = "HORIZONTAL"
        data.clip_end = 2000
        camera = bpy.data.objects.new(data.name, data)
        camera[HELPER] = True
        camera["bae_helper"] = True
        camera.location.z = 1000
        aux.collection.objects.link(camera)
        aux.camera = camera
        scene[STAGE] = aux
    setup(scene, aux)
    linked = aux.collection.children
    for group in list(linked):
        if group.get(layer_stack.TAG) not in wanted:
            linked.unlink(group)
    views = layer_stack.layers(aux)
    for i, part in wanted.items():
        group = groups[i]
        if group.name not in linked:
            linked.link(group)
        if i not in views:
            free = next((v for v in aux.view_layers if v.get(layer_stack.TAG) not in wanted), None)
            view = free or aux.view_layers.new("二维")
            view[layer_stack.TAG] = i
            view.name = f"二维画面 · {i:02d}"
    with bpy.context.temp_override(scene=aux, view_layer=aux.view_layers[0]):
        aux.view_layers[0].update()
    for view in list(aux.view_layers):
        i = view.get(layer_stack.TAG)
        if i not in wanted:
            aux.view_layers.remove(view)
            continue
        view.use_motion_blur = wanted[i].blur
        for branch in view.layer_collection.children:
            exclude = branch.collection != groups[i]
            if branch.exclude != exclude:
                branch.exclude = exclude
    with bpy.context.temp_override(scene=aux, view_layer=aux.view_layers[0]):
        aux.frame_set(scene.frame_current, subframe=scene.frame_subframe)
        for view in aux.view_layers:
            view.update()


def dispose(scene):
    aux = scene.get(STAGE)
    if not aux or not aux.get(HELPER):
        return
    del scene[STAGE]
    camera = aux.camera
    bpy.data.scenes.remove(aux)
    if camera and camera.get(HELPER) and not camera.users:
        data = camera.data
        bpy.data.objects.remove(camera)
        if not data.users:
            bpy.data.cameras.remove(data)


def match_time(scene):
    aux = scene.get(STAGE)
    if aux and not bpy.app.background and not bpy.app.is_job_running("RENDER"):
        aux.frame_set(scene.frame_current, subframe=scene.frame_subframe)


def interactive(scene):
    aux = scene.get(STAGE)
    if aux:
        with bpy.context.temp_override(scene=aux, view_layer=aux.view_layers[0]):
            for view in aux.view_layers:
                view.update()


def camera_plane(scene):
    """Map canvas units to a plane in the active camera for UI handles only."""
    camera = scene.camera
    if not camera:
        return Matrix.Identity(4)
    frame = camera.data.view_frame(scene=scene)
    center = sum(frame, Vector()) * 0.25
    factor = (max(v.x for v in frame) - min(v.x for v in frame)) / scene.bae.width
    if camera.data.type != "ORTHO":
        center /= factor
        factor = 1
    return (camera.matrix_world.normalized() @ Matrix.Translation(center)
            @ Matrix.Diagonal((factor, factor, factor, 1)))


def to_view(ctx):
    return camera_plane(ctx.scene) if ctx.region_data.view_perspective == "CAMERA" else Matrix.Identity(4)


def view_matrix(ctx, row, world=None):
    if world is None:
        world = row.obj.matrix_world
    if not row.is_2d or ctx.region_data.view_perspective != "CAMERA":
        return world
    plane = world.copy()
    plane[2][3] = 0
    return to_view(ctx) @ plane
