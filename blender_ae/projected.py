# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent cameras for nested 3D artwork.

An occurrence evaluates a private set of retimed object proxies. EEVEE draws
its camera straight into a generated GPU texture in the viewport. For final
rendering Blender renders that scene as a dependency of the main compositor.
The outer mesh provides an inverse UV map, including geometry modifiers and
pins. No image sequence, secondary render process or intermediate files.
"""

import bpy

from . import collapsed, compositions, engine, flat, layer_stack, materials

TAG = "bae_shot"
COORD = "bae_coord_pass"


LINK = "bae_nested_scene"
HOST = "bae_host_scene"
BRANCH = "bae_branch"


def path(stage):
    """Resolve original timeline rows from stable IDs. An instance may be
    evaluated as a proxy several compositions below the active scene."""
    uid = stage.get(TAG)
    if not uid:
        return []
    branch = stage.get(BRANCH)
    for parent in bpy.data.scenes:
        row = parent.bae.layers.get(uid)
        if not row or not (branch or row.stage == stage):
            continue
        chain = [(parent, row)]
        if branch:
            for name in branch.split("/"):
                parent = row.source
                row = parent.bae.layers.get(name) if parent else None
                if not row or not row.source:
                    return []
                chain.append((parent, row))
        return chain
    return []


def owner(stage):
    chain = path(stage)
    return chain[-1][1] if chain else None


def proxy_map(stage):
    return {
        tuple(obj["bae_route"].split("/")): obj for obj in compositions.proxy_objects(stage, stage[TAG])
    }


def camera(stage, row):
    if row.kind == "COMP":
        collapsed.camera(stage, row)
        return
    chain = path(stage)
    local = compositions.local_time(chain, stage.frame_current_final)
    candidates = [
        r for r in row.source.bae.layers if r.kind == "CAMERA" and r.enabled and r.first <= local < r.end
    ]
    if not row.source.bae.auto_camera:
        candidates = [r for r in row.source.bae.layers if r.kind == "CAMERA" and r.obj == row.source.camera]
    if candidates:
        obj = proxy_map(stage).get(tuple(r.name for _, r in chain[1:]) + (candidates[0].name,))
    else:
        obj = next((o for o in stage.objects if o.get("bae_stage_camera")), None)
    if obj and stage.camera != obj:
        stage.camera = obj


def match_time(scene, *, canvas=True):
    if canvas and scene.get("bae_2d_canvas"):
        from . import layer_space

        layer_space.match_time(scene)
    if bpy.app.background or bpy.app.is_job_running("RENDER"):
        return
    for r in scene.bae.layers:
        if r.stage:
            r.stage.frame_set(scene.frame_current, subframe=scene.frame_subframe)
            camera(r.stage, r)
    if scene.get("bae_has_nested"):
        for obj in scene.objects:
            nested = obj.get(LINK)
            if nested:
                nested.frame_set(scene.frame_current, subframe=scene.frame_subframe)


def uv_modifier(obj):
    return next(
        (m for m in obj.modifiers if m.type == "NODES" and m.node_group and m.node_group.get(COORD)), None
    )


def coordinates(obj):
    if uv_modifier(obj):
        return
    group = next((g for g in bpy.data.node_groups if g.get(COORD)), None)
    if not group:
        mat = bpy.data.materials.new("预合成 · 渲染坐标")
        if not mat.node_tree:
            mat.use_nodes = True
        mat[COORD] = True
        t = mat.node_tree
        t.nodes.clear()
        uv = materials.node(t, "ShaderNodeTexCoord", -480, 120)
        emission = materials.node(t, "ShaderNodeEmission", -180, 40)
        output = materials.node(t, "ShaderNodeOutputMaterial", 80, 40)
        # Keep a gutter for negative UVs outside a shadow/blur's source card.
        from .deform import Graph

        coords = Graph(t).vec("MULTIPLY_ADD", uv.outputs["UV"], (0.5, 0.5, 0.0), (0.25, 0.25, 0.0))
        t.links.new(coords, emission.inputs[0])
        t.links.new(emission.outputs[0], output.inputs[0])
        group = bpy.data.node_groups.new("预合成 · 渲染坐标", "GeometryNodeTree")
        group[COORD] = True
        group.interface.new_socket(name="几何数据", in_out="INPUT", socket_type="NodeSocketGeometry")
        group.interface.new_socket(name="几何数据", in_out="OUTPUT", socket_type="NodeSocketGeometry")
        entry = materials.node(group, "NodeGroupInput", -400, 0)
        node = materials.node(group, "GeometryNodeSetMaterial", -180, 0)
        node.inputs["Material"].default_value = mat
        exit = materials.node(group, "NodeGroupOutput", 100, 0)
        group.links.new(entry.outputs[0], node.inputs[0])
        group.links.new(node.outputs[0], exit.inputs[0])
    mod = obj.modifiers.new("预合成 · 渲染坐标", "NODES")
    mod.node_group = group
    mod.show_viewport = False
    mod.show_render = True


def image(obj):
    t = materials.tree_for(obj)
    n = t.nodes.get("BA.Flat") if t else None
    if not n or not n.node_tree or not n.node_tree.get(TAG):
        return
    tex = n.node_tree.nodes.get("BA.Image")
    return tex.image if tex else None


def picture(stage):
    t = bpy.data.node_groups.new("内部摄像机 · 画面", "ShaderNodeTree")
    t["bae_flat"] = True
    t[TAG] = True
    t.interface.new_socket(name="颜色", in_out="OUTPUT", socket_type="NodeSocketColor")
    t.interface.new_socket(name="透明度", in_out="OUTPUT", socket_type="NodeSocketFloat")
    uv = materials.node(t, "ShaderNodeTexCoord", -560, 0)
    tex = materials.node(t, "ShaderNodeTexImage", -320, 0, "Image")
    w, h = stage.render.resolution_x, stage.render.resolution_y
    scale = min(1.0, 2048 / max(w, h))
    pixels = bpy.data.images.new(
        "预览 · " + stage.name,
        width=max(2, round(w * scale)),
        height=max(2, round(h * scale)),
        alpha=True,
        float_buffer=True,
    )
    pixels.colorspace_settings.name = "Non-Color"
    pixels.alpha_mode = "PREMUL"
    pixels[TAG] = stage[TAG]
    tex.image = pixels
    tex.interpolation = "Closest"
    tex.extension = "CLIP"
    out = materials.node(t, "NodeGroupOutput", 0, 0)
    t.links.new(uv.outputs["UV"], tex.inputs[0])
    t.links.new(tex.outputs["Color"], out.inputs[0])
    t.links.new(tex.outputs["Alpha"], out.inputs[1])
    return t


def build(scene, row):
    if row.stage:
        release(scene, row)
    instantiate(scene, row.obj, [(scene, row)])


def instantiate(scene, surface, chain):
    row = chain[-1][1]
    src = row.source
    nested = len(chain) > 1
    if not src.camera:
        src.camera = compositions.default_camera(src)
    shared = row.kind == "COMP"
    view = scene if shared else src
    stage = bpy.data.scenes.new(("折叠变换 · " if shared else "独立画面 · ") + row.title)
    if nested:
        surface[LINK] = stage
        scene["bae_has_nested"] = True
        stage[HOST] = scene
        stage[BRANCH] = "/".join(r.name for sc, r in chain[1:])
    else:
        row.stage = stage
    stage[TAG] = chain[0][1].name
    stage.bae.width = src.bae.width
    stage.render.engine = src.render.engine
    stage.world = view.world
    stage.view_settings.view_transform = src.view_settings.view_transform
    stage.frame_start = scene.frame_start
    stage.frame_end = scene.frame_end
    for attr in (
        "resolution_x",
        "resolution_y",
        "pixel_aspect_x",
        "pixel_aspect_y",
        "film_transparent",
        "filter_size",
        "compositor_device",
    ):
        setattr(stage.render, attr, getattr(view.render, attr))
    for attr in ("fps", "fps_base", "resolution_percentage"):
        setattr(stage.render, attr, getattr(scene.render, attr))
    stage.render.use_sequencer = False
    stage.eevee.taa_render_samples = scene.eevee.taa_render_samples
    stage.eevee.taa_samples = scene.eevee.taa_samples
    root = engine.container(stage)
    if shared:
        stage.render.film_transparent = True
        if not scene.camera:
            scene.camera = compositions.default_camera(scene)
        collapsed.lights(stage)
        collapsed.install(surface)
    else:
        reference = compositions.default_camera(src)
        cam = reference.copy()
        cam.parent = None
        cam["bae_stage_camera"] = True
        cam["bae_helper"] = True
        root.objects.link(cam)
        compositions.native_time_curve(cam, chain)
        stage.camera = cam
    compositions.spawn(stage, surface if shared else None, chain, root)
    camera(stage, row)
    stage.frame_set(scene.frame_current, subframe=scene.frame_subframe)
    with bpy.context.temp_override(scene=stage, view_layer=stage.view_layers[0]):
        stage.view_layers[0].update()
        layer_stack.sync(stage)
        stage.view_layers[0].update()
    previous = image(surface)
    coordinates(surface)
    flat.install(scene, row, picture(stage), proxy=surface if nested else None)
    if not nested:
        engine.set_range(row, compositions.permitted(scene, row))
    if previous and previous.get(TAG) == stage[TAG] and not previous.users:
        bpy.data.images.remove(previous)


def release(scene, row):
    stage = row.stage
    if not stage or stage.get(TAG) != row.name:
        return
    dispose(scene, row.obj, stage, row)


def dispose(scene, surface, stage, row=None):
    root = stage[TAG]
    if any(w.scene == stage for w in bpy.context.window_manager.windows):
        raise ValueError("正在另一个窗口中查看独立画面，请先返回主合成")
    group = layer_stack.current(scene)
    if group:
        from . import uv_shader

        uv_shader.clear_passes(group.node_group)
        group.node_group.nodes.clear()
        group.node_group["bae_plan"] = ""
    if row:
        row.stage = None
    elif LINK in surface:
        del surface[LINK]
        if not any(o.get(LINK) for o in scene.objects):
            del scene["bae_has_nested"]
    if not bpy.app.background:
        from . import live_adjust, live_mix

        live_mix.release(stage.session_uid)
        live_adjust.sync(stage, ())
    record = layer_stack.current(stage)
    if record:
        layer_stack.clear(stage, record)
    compositions.remove_proxies(stage, root)
    for obj in list(stage.objects):
        if (obj.get("bae_stage_camera") or collapsed.SOURCE in obj) and len(obj.users_scene) == 1:
            bpy.data.objects.remove(obj, do_unlink=True)
    groups = list(stage.collection.children)
    bpy.data.scenes.remove(stage)
    for c in groups:
        if c.get("bae_objects") and not c.objects and not c.children and not c.users:
            bpy.data.collections.remove(c)
    collapsed.remove(surface)
    mod = uv_modifier(surface)
    if mod:
        group = mod.node_group
        surface.modifiers.remove(mod)
        if not group.users:
            mat = next(
                (
                    n.inputs["Material"].default_value
                    for n in group.nodes
                    if n.bl_idname == "GeometryNodeSetMaterial"
                ),
                None,
            )
            bpy.data.node_groups.remove(group)
            if mat and mat.get(COORD) and not mat.users:
                bpy.data.materials.remove(mat)
    pic = image(surface)
    if pic and pic.get(TAG) == root and not pic.use_fake_user:
        # Sample groups may share the occurrence's generated texture.
        bpy.data.images.remove(pic, do_unlink=True)


def retime(scene, row):
    if row.stage and not update(row.stage, scene, row):
        build(scene, row)


def update(stage, scene, row):
    for obj in compositions.proxy_objects(stage, row.name):
        route = obj["bae_route"].split("/")
        src = row.source
        chain = [(scene, row)]
        for name in route[:-1]:
            inner = src.bae.layers.get(name)
            if not inner or not inner.source:
                return False
            chain.append((src, inner))
            src = inner.source
        child = src.bae.layers.get(route[-1])
        if not child:
            return False
        if not compositions.clock_proxy(obj, chain, src, child):
            return False
        compositions.visible_driver(obj, chain, src, child)
        compositions.update_media(stage, chain, child, obj)
    layer_stack.sync(stage)
    return True


def compose(t, g, part, coordinates):
    stage = part.stage
    record = layer_stack.current(stage)
    if record:
        n = materials.node(t, "CompositorNodeGroup", -1200, -530)
        n.node_tree = record.node_group
    else:
        n = materials.node(t, "CompositorNodeRLayers", -1200, -530)
        n.scene = stage
        n.layer = stage.view_layers[0].name
    # The UV render pass contains pre-multiplied texture coordinates.
    u, v, _, coverage = layer_stack.rgba(t, coordinates)
    divisor = g.op("MAXIMUM", coverage, 1.0e-7)
    uv = materials.node(t, "ShaderNodeCombineXYZ", -50, -300)
    for j, d in enumerate((u, v)):
        t.links.new(g.op("DIVIDE", d, divisor), uv.inputs[j])
    from .uv_shader import Surface

    coords = g.vec("MULTIPLY_ADD", uv.outputs[0], (2.0, 2.0, 0.0), (-0.5, -0.5, 0.0))
    return Surface(t, g, part, coords, n.outputs[0]).evaluate(coverage)
