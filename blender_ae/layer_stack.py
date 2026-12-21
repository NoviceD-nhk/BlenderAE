# SPDX-License-Identifier: GPL-3.0-or-later
"""Split the render only at operations that need the pixels underneath.

Untouched layers share an EEVEE pass. The main view layer remains intact for
selection, orbiting and native editing. The compositor reads the additional
render layers, and the live camera preview draws those same layers on the GPU.
"""

from dataclasses import dataclass, field

import bpy

from . import adjustment, compositions, deform, engine, layer_space, materials, mixmath, model, motion_blur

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
    matte: object = field(default=None, repr=False, compare=False)
    only: bool = False
    blur: bool = False

    @property
    def stage(self):
        return self.objects[0].get("bae_nested_scene") or self.row.stage if self.objects else self.row.stage

    @property
    def canvas(self):
        return self.row.is_2d

    @property
    def split(self):
        return (
            self.row.is_matte or bool(self.row.matte_id) or bool(self.row.stage)
            or self.row.kind == "FLAT" or self.blur or self.canvas and self.row.kind not in model.CARDS
        )

    @property
    def scope(self):
        return tuple(r.name for r in self.path)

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


def layout(scene, *, preview=False):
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
                # The live compositor reads the existing view layer as one
                # image. Avoid walking every imported part on each redraw.
                if row.native_parts and not preview:
                    objects.extend(
                        p.obj for p in row.native_parts
                        if p.obj and p.obj != obj and p.obj.type not in {"EMPTY", "CAMERA", "LIGHT", "SPEAKER"}
                    )
                elif row.kind == "COMP" and not row.native_parts:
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
            blur = motion_blur.enabled(scene, row, path)
            return Part(mode, [row], objects, atop=row.preserve_alpha, path=path, blur=blur), instances

        for row, *clips in mixmath.clusters(reversed(list(rows))):
            p, instances = make(row)
            if (
                row.kind == "COMP"
                and row.source
                and instances
                and not row.obj.get("bae_cine")
                and not clips
                and not p.split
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
                and parts[-1].canvas == p.canvas
                and not parts[-1].atop
                and not p.split
                and not parts[-1].split
                and not p.clips
                and not parts[-1].clips
                and parts[-1].mode == p.mode == "NORMAL"
            ):
                parts[-1].rows.extend(p.rows)
                parts[-1].objects.extend(p.objects)
            else:
                parts.append(p)

    if scene.get("bae_shot"):
        from . import projected

        chain = tuple(r for _, r in projected.path(scene))
        if chain:
            collect(chain[-1].source.bae.layers, chain, projected.proxy_map(scene))
    else:
        collect(scene.bae.layers)
    sources = {(p.scope, p.row.name): p for p in walk(parts) if p.row.is_matte}
    for part in walk(parts):
        if part.row.matte_id:
            part.matte = sources.get((part.scope, part.row.matte_id))
        if part.row.is_matte:
            part.only = not compositions.permitted(part.row.id_data, part.row)
    enable = scene.render.film_transparent
    index = 0
    for part in walk(parts):
        if (
            part.mode in mixmath.CUT | mixmath.DISSOLVE | {"ALPHA_ADD", "ADJUST"}
            or part.atop
            or part.clips
            or part.split or part.canvas
        ):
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
    if len(parts) == 1:
        p = parts[0]
        if (
            p.row.kind == "FLAT"
            and not p.canvas
            and not p.blur
            and not p.stage
            and not p.row.is_matte
            and not p.matte
            and not p.clips
            and not p.atop
            and p.mode == "NORMAL"
        ):
            return False
    below = False
    for p in parts:
        if p.mode == "ADJUST":
            if p.index or p.path:
                return True
            below = True
        elif p.canvas or p.mode != "NORMAL" or p.atop or p.clips or below or p.split:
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


def release_links(scene, root, groups):
    """Only remove links we made. Preserve every native collection membership."""
    records = scene.bae.pass_links
    for state in records:
        obj = state.obj
        if not obj:
            continue
        temporary = [c for c in (root, *groups.values()) if obj.name in c.objects]
        if state.master or len(obj.users_collection) == len(temporary):
            if obj.name not in scene.collection.objects:
                scene.collection.objects.link(obj)
        for c in temporary:
            c.objects.unlink(obj)
    records.clear()


def share_native(scene, root, groups, belong, parts):
    # Keep native models, their modifiers, materials and animation live.
    # Only our generated render views exclude the original branches. The
    # working view and any other scenes retain all native memberships.
    managed = {root, *groups.values()}
    outside = [c for c in scene.collection.children if c not in managed and not c.get(WORLD)]
    required = {obj for obj in belong if not any(c in managed for c in obj.users_collection)}
    if not required:
        return set()
    hidden = set()
    others = set()
    for c in outside:
        if not any(o.name in c.all_objects for o in required):
            continue
        hidden.add(c)
        others.update(
            o
            for o in c.all_objects
            if o not in belong
            and o.name not in scene.collection.objects
            and not any(parent in managed for parent in o.users_collection)
        )
    # A light in the same collection must still light the model. Non-timeline
    # assets in that branch retain a single appearance in the bottom image.
    base = next((p.index for p in parts if p.index and not p.only and p.mode != "ADJUST"), None)
    for obj in others:
        if base and obj.type not in {"CAMERA", "LIGHT", "EMPTY", "SPEAKER", "LIGHT_PROBE"}:
            belong[obj] = base
    for obj in required | others:
        record = scene.bae.pass_links.add()
        record.obj = obj
        record.master = obj.name in scene.collection.objects
        dest = groups.get(belong.get(obj), root)
        if obj.name not in dest.objects:
            dest.objects.link(obj)
        # The master collection cannot be excluded from a view layer. This
        # is the one link temporarily moved and is saved with its object ID.
        if record.master:
            scene.collection.objects.unlink(obj)
    return hidden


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
        visible = view.get(TAG, 0) > 0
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
    if aux := scene.get(layer_space.STAGE):
        views.update(layers(aux))
    total = max((p.index for p in parts), default=0)
    for part in parts:
        if part.depth and part.index == total:
            views[-total] = next((v for v in scene.view_layers if SWITCH in v), scene.view_layers[0])
    return views


def prepare(scene, parts, belong):
    groups = collections(scene)
    views = layers(scene)
    ids = {p.index for p in walk(parts) if p.index}
    canvas = {p.index for p in walk(parts) if p.canvas}
    subpasses = {clip.index for p in parts for clip in p.clips}
    masks = {p.index for p in parts if p.index and p.mode == "ADJUST"}
    masks |= {p.index for p in walk(parts) if p.only}
    subpasses |= masks
    subpasses |= {p.index for p in walk(parts) if p.row.is_matte}
    # An adjustment breaks the stack of layers that can intersect in 3D.
    seen = set()
    under = {}
    for part in parts:
        if part.only:
            continue
        if part.canvas or part.mode == "ADJUST" or part.matte or part.stage or part.row.kind == "FLAT":
            seen.clear()
        elif part.index:
            under[part.index] = seen.copy()
            if part.mode not in mixmath.CUT:
                seen.add(part.index)
    last = max(ids)
    views_required = (ids - canvas) | {-p.index for p in parts if p.depth and p.index != last}
    blurred = {p.index for p in walk(parts) if p.blur}
    if not scene.render.film_transparent:
        views_required.add(0)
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
    root = engine.container(scene)
    release_links(scene, root, groups)
    hidden = share_native(scene, root, groups, belong, parts)
    relocate(scene, belong, groups)
    layer_space.prepare(scene, walk(parts), groups)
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
        v.use_motion_blur = not blurred or index in blurred
        for branch in v.layer_collection.children:
            c = branch.collection
            if c.get("bae_objects") or c.get(WORLD):
                continue
            if branch.exclude != (c in hidden):
                branch.exclude = c in hidden
        for key, c in groups.items():
            layer = v.layer_collection.children.get(c.name)
            if not layer:
                continue
            # Lower layers act as holdouts. Move one physically in front of a
            # blended layer and the front surface still hides the rear one.
            hold = index > 0 and index not in subpasses and key in under.get(index, ())
            exclude = key in canvas or ((key != index and not hold) if index > 0 else key > abs(index))
            if layer.exclude != exclude:
                layer.exclude = exclude
            if not exclude and layer.holdout != hold:
                layer.holdout = hold
        v.use = True
    background(scene, True)
    return combined_layers(scene, parts, views)


def clear(scene, record):
    tree = record.node_group
    motion_blur.configure(scene)
    scene.compositor_effects.remove(record)
    layer_space.dispose(scene)
    background(scene, False)
    for v in list(scene.view_layers):
        if SWITCH in v:
            v.use = bool(v[SWITCH])
            del v[SWITCH]
        if TAG in v:
            scene.view_layers.remove(v)
    groups = collections(scene)
    release_links(scene, engine.container(scene), groups)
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
        from . import uv_shader

        uv_shader.clear_passes(tree)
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


def blend(t, g, mode, back, front, combined=None, atop=False, path=(), scene=None):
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
        clock.expression = compositions.driver_clock(clock, [(r.id_data, r) for r in path], scene)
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
    hidden = compositions.hidden_at(driver, [(r.id_data, r) for r in (*part.path, row)], scene)
    driver.expression = f"not ({hidden})"
    t.links.new(back or zero(t), n.inputs["Off"])
    t.links.new(result, n.inputs["On"])
    return n.outputs[0]


def compile_nodes(scene, t, parts, views):
    from . import uv_shader

    uv_shader.clear_passes(t)
    t.animation_data_clear()
    t.nodes.clear()
    g = deform.Graph(t)

    def read(index, x, y):
        layer = materials.node(t, "CompositorNodeRLayers", x, y, "画面." + str(index))
        layer.scene = views[index].id_data
        layer.layer = views[index].name
        return layer.outputs["Alpha" if index < 0 else "Image"]

    memo = {}

    def source(part, x, y):
        """Read the matte's isolated RGBA. Each consumer shares that pass."""
        if part.index in memo:
            return memo[part.index]
        image = read(part.index, x, y)
        if part.stage:
            from . import projected

            image = projected.compose(t, g, part, image)
        if part.matte:
            matte = source(part.matte, x - 240, y - 800)
            values = rgba(t, matte)
            w = values[3]
            mode = part.row.matte_mode
            if mode.startswith("LUMA"):
                weights = (0.2126, 0.7152, 0.0722)
                luma = [g.op("MULTIPLY", v, coef) for v, coef in zip(values, weights)]
                w = g.op("ADD", luma[0], g.op("ADD", *luma[1:]), clamp=True)
            if mode.endswith("INV"):
                w = g.op("SUBTRACT", 1, w)
            channels = [g.op("MULTIPLY", v, w) for v in rgba(t, image)]
            result = materials.node(
                t, "CompositorNodeCombineColor", max(v.node.location.x for v in channels) + 220, y
            )
            for i, v in enumerate(channels):
                t.links.new(v, result.inputs[i])
            image = result.outputs[0]
        memo[part.index] = image
        return image

    back = read(0, -1230, 0) if 0 in views else None
    for part in parts:
        if part.only:
            continue
        if part.mode == "ADJUST":
            if back:
                a = materials.node(t, "CompositorNodeGroup", back.node.location.x + 250, 0)
                a.node_tree = part.effect
                t.links.new(back, a.inputs[0])
                if part.index:
                    from . import adjust_masks

                    data = read(part.index, a.location.x, -590)
                    if a.inputs.get(adjust_masks.PORT):
                        t.links.new(data, a.inputs[adjust_masks.PORT])
                    mask = data.node.outputs["Alpha"]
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
        front = source(part, x, -520)
        for clip in part.clips:
            if clip.only:
                continue
            top = source(clip, front.node.location.x, -1050)
            node = blend(t, g, clip.mode, front, top, atop=True, path=clip.path, scene=scene)
            front = coverage_gate(t, clip, scene, node, front)
        combined = read(-part.index, x, -1030) if part.depth else None
        result = blend(t, g, part.mode, back, front, combined, part.atop, part.path, scene)
        back = coverage_gate(t, part, scene, result, back)
    if back:
        out = materials.node(t, "NodeGroupOutput", back.node.location.x + 255, 0)
        t.links.new(back, out.inputs[0])


def shutters(scene, parts):
    motion_blur.configure(scene, (p for p in walk(parts) if not p.canvas))
    if aux := scene.get(layer_space.STAGE):
        motion_blur.configure(aux, (p for p in walk(parts) if p.canvas))


def sync(scene):
    from . import collapsed, postprocess

    collapsed.sync(scene)
    postprocess.ensure_order(scene)
    scene_items = scene.bae.layers
    record = current(scene)
    if (
        not record
        and not scene.get("bae_shot")
        and not any(
            r.stage
            or r.is_2d
            or r.blend != "NORMAL"
            or r.kind in {"ADJUST", "COMP", "FLAT"} and not r.native_parts
            or r.clipping
            or r.preserve_alpha
            or r.matte_id
            or r.motion_blur and scene.bae.motion_blur_master
            for r in scene_items
        )
    ):
        motion_blur.configure(scene)
        return
    parts = layout(scene)
    adjustment.visibility(scene, parts)
    for part in walk(parts):
        if part.canvas:
            for i, obj in enumerate(part.objects):
                if (control := obj.get(layer_space.CONTROL)) and abs(control.delta_location.z - i * 0.01) > 1e-6:
                    control.delta_location.z = i * 0.01
    use_stack = needed(parts) and any(p.index for p in parts)
    if not bpy.app.background:
        from . import live_adjust

        live_adjust.sync(scene, parts if use_stack else ())
    if not use_stack:
        if record:
            clear(scene, record)
        else:
            motion_blur.configure(scene)
        adjustment.direct(scene, parts)
        return
    belong = object_parts(scene, parts)
    from . import uv_shader

    signature = str(scene.render.film_transparent) + repr(
        [
            (
                p.mode,
                p.index,
                p.atop,
                p.blur,
                p.canvas,
                (p.only, p.row.is_matte, p.row.matte_id, p.row.matte_mode),
                uv_shader.signature(p),
                bool(p.mode == "ADJUST" and p.effect and p.effect.get("bae_adjust_paths")),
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
        if all(any(c.get(TAG) == index for c in obj.users_collection) for obj, index in belong.items()):
            if aux := scene.get(layer_space.STAGE):
                layer_space.setup(scene, aux)
            shutters(scene, parts)
            return
    if not record:
        tree = bpy.data.node_groups.new("图层合成 · " + scene.name, "CompositorNodeTree")
        tree.interface.new_socket(name="图像", in_out="OUTPUT", socket_type="NodeSocketColor")
        tree[OWNER] = True
        tree.allow_usage_in_scene_compositor_effect = True
        record = scene.compositor_effects.new("图层合成")
        record.node_group = tree
        postprocess.ensure_order(scene)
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
    shutters(scene, parts)
    compile_nodes(scene, tree, parts, views)
    tree["bae_plan"] = signature
    tree.update_tag()
    if not bpy.app.background:
        # Alternate viewport graphs can still hold evaluated materials and
        # textures from the old stack until explicitly refreshed.
        from . import live_mix

        live_mix.invalidate(scene.session_uid)
        for view in views.values():
            view.update()


def interactive(ctx, row):
    """Refresh only the participating view layers during a live drag."""
    scene = ctx.scene
    if row and row.kind == "ADJUST" and bool(row.obj.get("bae_mask_pass")) != adjustment.region(row):
        sync(scene)
    if row and row.kind == "COMP":
        from . import collapsed

        if collapsed.needs(row) != bool(row.stage):
            sync(scene)
    if not current(scene):
        return
    for item in scene.bae.layers:
        stage = item.stage
        if not stage or row and item.kind != "COMP":
            continue
        if not row:
            layer_space.interactive(stage)
        with ctx.temp_override(scene=stage, view_layer=stage.view_layers[0]):
            for view in stage.view_layers:
                view.update()
    if not row or row.is_2d:
        layer_space.interactive(scene)
    if not row or not row.is_2d or any(r.selected and not r.is_2d for r in scene.bae.layers):
        for view in layers(scene).values():
            view.update()
    if scene.get("bae_stack_id"):
        from . import live_adjust

        for aux in live_adjust.sources(scene).values():
            with ctx.temp_override(scene=aux, view_layer=aux.view_layers[0]):
                aux.view_layers[0].update()
