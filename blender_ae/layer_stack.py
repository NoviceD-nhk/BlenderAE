# SPDX-License-Identifier: GPL-3.0-or-later
"""Split the render only at operations that need the pixels underneath.

Untouched layers share an EEVEE pass. The main view layer remains intact for
selection, orbiting and native editing. The compositor reads the additional
render layers, and the live camera preview draws those same layers on the GPU.
"""

from dataclasses import dataclass, field

import bpy

from . import adjustment, compositions, deform, engine, materials, mixmath

TAG = "bae_pass_id"
OWNER = "bae_layer_stack"
SWITCH = "bae_previous_render"
TRANS = "bae_pass_surface"
WORLD = "bae_world_holdout"


@dataclass
class Part:
    mode: str
    rows: list
    objects: list
    index: int = 0
    depth: bool = False
    atop: bool = False
    clips: list = field(default_factory=list)
    path: tuple = ()

    @property
    def row(self):
        return self.rows[0]

    @property
    def effect(self):
        return adjustment.tree(self.objects[0] if self.objects else self.row.obj)


def walk(parts):
    for p in parts:
        yield p
        yield from walk(p.clips)


def layout(scene):
    """Collect adjacent, ordinary geometry into one draw. A clipping group
    is blended into the rest only after its base and children are combined."""
    parts = []

    def collect(rows, path=(), proxies=None):
        def make(row):
            route = tuple(r.name for r in path[1:]) + (row.name,)
            if proxies is None:
                obj = row.obj
                objects = [obj]
                instances = None
                if row.kind == "COMP":
                    instances = {
                        tuple(o["bae_route"].split("/")): o
                        for o in compositions.proxy_objects(scene, row.name)
                    }
                    objects.extend(
                        o
                        for o in instances.values()
                        if o.type not in {"EMPTY", "CAMERA", "LIGHT", "SPEAKER"}
                    )
            else:
                instances = proxies
                obj = instances.get(route)
                objects = [obj] if obj else []
                if row.kind == "COMP":
                    objects.extend(
                        o
                        for key, o in instances.items()
                        if len(key) > len(route)
                        and key[: len(route)] == route
                        and o.type not in {"EMPTY", "CAMERA", "LIGHT", "SPEAKER"}
                    )
            mode = "ADJUST" if row.kind == "ADJUST" else row.blend
            return Part(mode, [row], objects, atop=row.preserve_alpha, path=path), instances

        for row, *clips in mixmath.clusters(reversed(list(rows))):
            p, instances = make(row)
            if (
                row.kind == "COMP"
                and row.source
                and instances
                and not row.obj.get("bae_cine")
                and not clips
                and not p.atop
                and p.mode == "NORMAL"
            ):
                collect(row.source.bae.layers, path + (row,), instances)
                continue
            for clipped in clips:
                item, _ = make(clipped)
                item.atop = True
                p.clips.append(item)
            if (
                parts
                and not p.atop
                and not parts[-1].atop
                and not p.clips
                and not parts[-1].clips
                and parts[-1].mode == p.mode == "NORMAL"
            ):
                parts[-1].rows.extend(p.rows)
                parts[-1].objects.extend(p.objects)
            else:
                parts.append(p)

    collect(scene.bae.layers)
    enable = scene.render.film_transparent
    index = 0
    for part in walk(parts):
        if part.mode in mixmath.CUT | mixmath.DISSOLVE | {"ALPHA_ADD", "ADJUST"} or part.atop or part.clips:
            enable = False
        if part.mode != "ADJUST" or (
            index and (adjustment.region(part.row) or part.path and part.row.obj.type == "MESH")
        ):
            index += 1
            part.index = index
            if index > 1 and enable:
                part.depth = True
    return parts


def needed(parts):
    below = False
    for p in parts:
        if p.mode == "ADJUST":
            if p.index or p.path:
                return True
            below = True
        elif p.mode != "NORMAL" or p.atop or p.clips or below:
            return True
    return False


def active(scene, part):
    if not compositions.permitted(part.row.id_data, part.row):
        return False
    time = scene.frame_current_final
    for parent in part.path:
        if not compositions.permitted(parent.id_data, parent) or not parent.first <= time < parent.end:
            return False
        time = compositions.sample(parent.id_data, parent, time)
    return part.row.first <= time < part.row.end


def current(scene):
    return next((e for e in scene.compositor_effects if e.node_group and e.node_group.get(OWNER)), None)


def layers(scene):
    return {v[TAG]: v for v in scene.view_layers if TAG in v}


def collections(scene):
    return {c[TAG]: c for c in scene.collection.children if TAG in c}


def object_parts(scene, parts):
    return {obj: item.index for item in walk(parts) if item.index for obj in item.objects}


def relocate(scene, belong, groups):
    # Never edit the memberships of unrelated native objects or user collections.
    root = engine.container(scene)
    managed = [root, *groups.values()]
    for c in managed:
        for obj in list(c.objects):
            dest = groups.get(belong.get(obj), root)
            if dest == c:
                continue
            if obj.name not in dest.objects:
                dest.objects.link(obj)
            c.objects.unlink(obj)


def background(scene, active):
    """For opaque film the world belongs only to the bottom pass. A hidden
    camera-aligned holdout just inside the far clip clears it on later passes."""
    group = next((c for c in scene.collection.children if c.get(WORLD)), None)
    if not active or scene.render.film_transparent or not scene.camera:
        if group:
            for obj in list(group.objects):
                if obj.get(WORLD) and len(obj.users_collection) == 1:
                    data = obj.data
                    bpy.data.objects.remove(obj, do_unlink=True)
                    if not data.users:
                        bpy.data.meshes.remove(data)
            if not group.objects and not group.children:
                bpy.data.collections.remove(group)
        return
    if not group:
        group = bpy.data.collections.new("合成 · 世界背景")
        group[WORLD] = True
        scene.collection.children.link(group)
    obj = next((o for o in group.objects if o.get(WORLD)), None)
    if not obj:
        obj = bpy.data.objects.new("合成 · 透明底", engine.flat_mesh("合成底板", 2, 2))
        obj["bae_helper"] = True
        obj[WORLD] = True
        obj.hide_select = True
        obj.visible_shadow = False
        group.objects.link(obj)
    follow_camera(scene, obj)
    for view in scene.view_layers:
        branch = view.layer_collection.children.get(group.name)
        if not branch:
            continue
        visible = view.get(TAG, 0) > 1
        branch.exclude = not visible
        if visible:
            branch.holdout = True


def follow_camera(scene, obj=None):
    camera = scene.camera
    if not camera:
        return
    if obj is None:
        if scene.render.film_transparent:
            return
        group = next((c for c in scene.collection.children if c.get(WORLD)), None)
        if not group:
            return
        obj = next((o for o in group.objects if o.get(WORLD)), None)
        if not obj:
            return
    if obj.parent != camera:
        obj.parent = camera
    z = camera.data.clip_end * 0.998
    if abs(obj.location.z + z) > 0.0001:
        obj.location.z = -z
    if abs(obj.scale.x - z * 12) > 0.0001:
        obj.scale = (z * 12, z * 12, 1.0)


def combined_layers(scene, parts, views):
    total = max((p.index for p in parts), default=0)
    for part in parts:
        if part.depth and part.index == total:
            views[-total] = next((v for v in scene.view_layers if SWITCH in v), scene.view_layers[0])
    return views


def prepare(scene, parts, belong):
    groups = collections(scene)
    views = layers(scene)
    ids = {p.index for p in walk(parts) if p.index}
    subpasses = {clip.index for p in parts for clip in p.clips}
    masks = {p.index for p in parts if p.index and p.mode == "ADJUST"}
    subpasses |= masks
    # An adjustment breaks the stack of layers that can intersect in 3D.
    seen = set()
    under = {}
    for part in parts:
        if part.mode == "ADJUST":
            seen.clear()
        elif part.index:
            under[part.index] = seen.copy()
            if part.mode not in mixmath.CUT:
                seen.add(part.index)
    last = max(ids)
    views_required = ids | {-p.index for p in parts if p.depth and p.index != last}
    use_final = any(p.depth and p.index == last for p in parts)
    for v in scene.view_layers:
        if TAG not in v and SWITCH not in v and v.use:
            v[SWITCH] = True
        if SWITCH in v:
            v.use = use_final
    for index in sorted(ids):
        if index in groups:
            continue
        group = bpy.data.collections.new(f"图层合成 · {index:02d}")
        group[TAG] = index
        group["bae_objects"] = True
        scene.collection.children.link(group)
        groups[index] = group
    relocate(scene, belong, groups)
    for index in set(views) - views_required:
        scene.view_layers.remove(views.pop(index))
    for index in set(groups) - ids:
        c = groups.pop(index)
        if not c.objects and not c.children and c.users == 1:
            bpy.data.collections.remove(c)
    for v in scene.view_layers:
        if TAG in v:
            continue
        for key, c in groups.items():
            layer = v.layer_collection.children.get(c.name)
            if layer and layer.exclude != (key in masks):
                layer.exclude = key in masks
    for index in sorted(views_required):
        if index not in views:
            v = scene.view_layers.new(f"合成画面 · {index:02d}")
            v[TAG] = index
            views[index] = v
        v = views[index]
        for key, c in groups.items():
            layer = v.layer_collection.children.get(c.name)
            if not layer:
                continue
            # Lower layers act as holdouts. Move one physically in front of a
            # blended layer and the front surface still hides the rear one.
            hold = index > 0 and index not in subpasses and key in under.get(index, ())
            exclude = (key != index and not hold) if index > 0 else key > abs(index)
            if layer.exclude != exclude:
                layer.exclude = exclude
            if not exclude and layer.holdout != hold:
                layer.holdout = hold
        v.use = True
    background(scene, True)
    return combined_layers(scene, parts, views)


def clear(scene, record):
    tree = record.node_group
    scene.compositor_effects.remove(record)
    background(scene, False)
    for v in list(scene.view_layers):
        if SWITCH in v:
            v.use = bool(v[SWITCH])
            del v[SWITCH]
        if TAG in v:
            scene.view_layers.remove(v)
    groups = collections(scene)
    relocate(scene, {}, groups)
    for c in groups.values():
        if not c.objects and not c.children and c.users == 1:
            bpy.data.collections.remove(c)
    for fx in scene.compositor_effects:
        if fx.node_group and fx.node_group.get("bae_adjust"):
            fx.enable_for_render = fx.enable_for_preview = True
    for obj in scene.objects:
        if obj.active_material and TRANS in obj.active_material:
            from . import blending

            del obj.active_material[TRANS]
            blending.sync_transparency(obj)
    if not tree.users:
        bpy.data.node_groups.remove(tree)
    if not bpy.app.background:
        from . import live_mix

        live_mix.release(scene.session_uid)


def rgba(t, source):
    sep = materials.node(
        t, "CompositorNodeSeparateColor", source.node.location.x + 205, source.node.location.y
    )
    t.links.new(source, sep.inputs[0])
    return tuple(sep.outputs[:4])


def zero(t):
    n = materials.node(t, "CompositorNodeRGB", -1000, -850)
    n.outputs[0].default_value = (0, 0, 0, 0)
    return n.outputs[0]


def blend(t, g, mode, back, front, combined=None, atop=False, path=()):
    if not back:
        if mode == "NORMAL" and not atop:
            return front
        back = zero(t)
    if mode == "NORMAL" and combined is None and not atop:
        over = materials.node(t, "CompositorNodeAlphaOver", back.node.location.x + 240, 0)
        t.links.new(back, over.inputs[0])
        t.links.new(front, over.inputs[1])
        return over.outputs[0]
    inputs = ()
    if mode in mixmath.DISSOLVE:
        coord = materials.node(t, "CompositorNodeImageCoordinates", -1200, -630)
        t.links.new(front, coord.inputs[0])
        sep = materials.node(t, "ShaderNodeSeparateXYZ", -950, -550)
        t.links.new(coord.outputs["Pixel"], sep.inputs[0])
        n = materials.node(t, "ShaderNodeValue", -940, -900)
        clock = n.outputs[0].driver_add("default_value").driver
        clock.expression = compositions.driver_clock(clock, [(r.id_data, r) for r in path])
        inputs = (sep.outputs[0], sep.outputs[1], n.outputs[0])
    kwargs = {"position": inputs} if inputs else {}
    sockets = mixmath.emit(mode, g, rgba(t, back), rgba(t, front), combined=combined, atop=atop, **kwargs)
    out = materials.node(t, "CompositorNodeCombineColor", max(q.node.location.x for q in sockets) + 230, 0)
    for index, q in enumerate(sockets):
        t.links.new(q, out.inputs[index])
    return out.outputs[0]


def coverage_gate(t, part, scene, result, back):
    if part.mode not in mixmath.CUT:
        return result
    row = part.row
    n = materials.node(t, "CompositorNodeSwitch", result.node.location.x + 220, 0)
    gate = n.inputs["Switch"]
    driver = gate.driver_add("default_value").driver
    hidden = compositions.hidden_at(driver, [(r.id_data, r) for r in (*part.path, row)])
    driver.expression = f"not ({hidden})"
    t.links.new(back or zero(t), n.inputs["Off"])
    t.links.new(result, n.inputs["On"])
    return n.outputs[0]


def compile_nodes(scene, t, parts, views):
    t.animation_data_clear()
    t.nodes.clear()
    g = deform.Graph(t)

    def read(index, x, y):
        layer = materials.node(t, "CompositorNodeRLayers", x, y, "画面." + str(index))
        layer.scene = scene
        layer.layer = views[index].name
        return layer.outputs["Alpha" if index < 0 else "Image"]

    back = None
    for part in parts:
        if part.mode == "ADJUST":
            if back:
                a = materials.node(t, "CompositorNodeGroup", back.node.location.x + 250, 0)
                a.node_tree = part.effect
                t.links.new(back, a.inputs[0])
                if part.index:
                    mask = read(part.index, a.location.x, -590).node.outputs["Alpha"]
                    mix = materials.node(t, "ShaderNodeMix", a.location.x + 260, 0)
                    mix.data_type = "RGBA"
                    t.links.new(mask, mix.inputs[0])
                    t.links.new(back, mix.inputs[6])
                    t.links.new(a.outputs[0], mix.inputs[7])
                    back = mix.outputs[2]
                else:
                    back = a.outputs[0]
            continue
        x = back.node.location.x + 220 if back else -850
        front = read(part.index, x, -520)
        for clip in part.clips:
            top = read(clip.index, front.node.location.x, -1050)
            node = blend(t, g, clip.mode, front, top, atop=True, path=clip.path)
            front = coverage_gate(t, clip, scene, node, front)
        combined = read(-part.index, x, -1030) if part.depth else None
        result = blend(t, g, part.mode, back, front, combined, part.atop, part.path)
        back = coverage_gate(t, part, scene, result, back)
    if back:
        out = materials.node(t, "NodeGroupOutput", back.node.location.x + 255, 0)
        t.links.new(back, out.inputs[0])


def sync(scene):
    scene_items = scene.bae.layers
    record = current(scene)
    if not record and not any(
        r.blend != "NORMAL" or r.kind in {"ADJUST", "COMP"} or r.clipping or r.preserve_alpha
        for r in scene_items
    ):
        return
    parts = layout(scene)
    adjustment.visibility(scene, parts)
    use_stack = needed(parts) and any(p.index for p in parts)
    if not bpy.app.background:
        from . import live_adjust

        live_adjust.sync(scene, parts if use_stack else ())
    if not use_stack:
        if record:
            clear(scene, record)
        adjustment.direct(scene, parts)
        return
    belong = object_parts(scene, parts)
    signature = str(scene.render.film_transparent) + repr(
        [
            (
                p.mode,
                p.index,
                p.atop,
                len(p.clips),
                tuple(r.name for r in p.rows),
                tuple(
                    (
                        r.name,
                        r.first,
                        r.end,
                        r.origin,
                        r.stretch,
                        r.remap,
                        compositions.permitted(r.id_data, r),
                    )
                    for r in (*p.path, p.row)
                )
                if p.mode in mixmath.CUT | mixmath.DISSOLVE
                else None,
            )
            for p in walk(parts)
        ]
    )
    if record and record.node_group.get("bae_plan") == signature:
        # New proxy objects after editing a precomposition use fresh datablocks.
        if all(
            any(c.get(TAG) == index for c in obj.users_collection)
            for obj, index in belong.items()
            if obj.get("bae_id")
        ):
            return
    if not record:
        tree = bpy.data.node_groups.new("图层合成 · " + scene.name, "CompositorNodeTree")
        tree.interface.new_socket(name="图像", in_out="OUTPUT", socket_type="NodeSocketColor")
        tree[OWNER] = True
        tree.allow_usage_in_scene_compositor_effect = True
        record = scene.compositor_effects.new("图层合成")
        record.node_group = tree
    else:
        tree = record.node_group
    record.enable_for_preview = False
    record.enable_for_render = True
    for effect in scene.compositor_effects:
        if effect.node_group and effect.node_group.get("bae_adjust"):
            effect.enable_for_render = effect.enable_for_preview = False
    views = prepare(scene, parts, belong)
    for obj in belong:
        mat = obj.active_material
        if mat and mat.get("bae") and not mat.get("lit") and TRANS not in mat:
            from . import blending

            mat[TRANS] = True
            blending.sync_transparency(obj)
    compile_nodes(scene, tree, parts, views)
    tree["bae_plan"] = signature
    tree.update_tag()


def interactive(ctx, row):
    """Refresh only the participating view layers during a live drag."""
    scene = ctx.scene
    if row and row.kind == "ADJUST" and bool(row.obj.get("bae_mask_pass")) != adjustment.region(row):
        sync(scene)
    if not current(scene):
        return
    for view in layers(scene).values():
        view.update()
    if scene.get("bae_stack_id"):
        from . import live_adjust

        for aux in live_adjust.sources(scene).values():
            with ctx.temp_override(scene=aux, view_layer=aux.view_layers[0]):
                aux.view_layers[0].update()
