# SPDX-License-Identifier: GPL-3.0-or-later
"""Run an adjustment on the current stack with Blender's own GPU compositor.

A generated image is a bridge between the viewport framebuffer and an unlit
quad. Its GPU texture is updated directly. The image is never packed, read
back, or saved to disk. Normal stacks and unrestricted top adjustments don't
need an extra pass. The view-only scene references the *same* compositor tree
as the real render, including the user's edits and keyframes.
"""

import bpy
from mathutils import Matrix

from . import adjust_masks, engine, materials

TAG = "bae_preview_adjust"
GROUP = "bae_stack_id"


def sources(scene):
    uid = scene.get(GROUP)
    if not uid:
        return {}
    return {s[TAG]: s for s in bpy.data.scenes if s.get(GROUP) == uid and TAG in s}


def body(stage):
    effect = next(iter(stage.compositor_effects), None)
    t = effect.node_group if effect else None
    return t.nodes["BA.LiveBody"].node_tree if t and t.get(TAG) else t


def remove(scene):
    if TAG not in scene:
        return
    if any(w.scene == scene for w in bpy.context.window_manager.windows):
        return
    objects = [o for o in scene.objects if o.get(TAG)]
    wrapped = [e.node_group for e in scene.compositor_effects if e.node_group and e.node_group.get(TAG)]
    bpy.data.scenes.remove(scene)
    for wrapper in wrapped:
        if wrapper.users:
            continue
        bpy.data.node_groups.remove(wrapper)
    for o in objects:
        if o.users:
            continue
        data = o.data
        mat = o.active_material
        pic = mat.node_tree.nodes["BA.Image"].image if mat and mat.get(TAG) else None
        bpy.data.objects.remove(o)
        if data and data.get(TAG) and not data.users:
            if isinstance(data, bpy.types.Mesh):
                bpy.data.meshes.remove(data)
            elif isinstance(data, bpy.types.Camera):
                bpy.data.cameras.remove(data)
        if mat and mat.get(TAG) and not mat.users:
            bpy.data.materials.remove(mat)
        if pic and pic.get(TAG) and not pic.users:
            bpy.data.images.remove(pic)


def split(t, source):
    # The viewport compositor caches Image nodes across draws, separately
    # from the current GPU texture. Split a single side-by-side render in
    # the compositor instead, preserving the original pixel dimensions.
    from . import deform

    g = deform.Graph(t)
    info = materials.node(t, "CompositorNodeImageInfo", -1020, -360)
    t.links.new(source, info.inputs[0])
    sep = materials.node(t, "ShaderNodeSeparateXYZ", -820, -340)
    t.links.new(info.outputs["Dimensions"], sep.inputs[0])
    w = g.op("MULTIPLY", 0.5, sep.outputs[0])
    result = []
    for side in range(2):
        n = materials.node(t, "CompositorNodeCrop", -440, 170 - 300 * side)
        t.links.new(source, n.inputs["Image"])
        if side:
            t.links.new(w, n.inputs["X"])
        t.links.new(w, n.inputs["Width"])
        t.links.new(sep.outputs[1], n.inputs["Height"])
        result.append(n.outputs[0])
    return result


def pair(screen, pic, mask):
    import gpu

    from .live_mix import shader

    tex = gpu.texture.from_image(pic)
    fb = gpu.types.GPUFrameBuffer(color_slots=tex)
    handle, batch = shader(
        "ADJUST_FEED",
        "void main(){vec2 xy=vec2(fract(uvBAE.x*2.),uvBAE.y);imageBAE=uvBAE.x<.5 ? texture(baseImage,xy) : texture(topImage,xy);}",
    )
    handle.bind()
    handle.uniform_sampler("baseImage", screen.color)
    handle.uniform_sampler("topImage", screen.colors[mask])
    with fb.bind():
        gpu.state.viewport_set(0, 0, tex.width, tex.height)
        gpu.state.blend_set("NONE")
        batch.draw(handle)
    if screen.pair is None:
        w, h = screen.size
        screen.pair = gpu.types.GPUOffScreen(w * 2, h, format="RGBA16F")
    return screen.pair


def build(parent, part):
    r = part.row
    stage = bpy.data.scenes.new("预览 · " + r.title)
    stage[GROUP] = parent[GROUP]
    stage[TAG] = key(part)
    stage.render.engine = "BLENDER_EEVEE"
    stage.render.film_transparent = True
    stage.render.filter_size = 0.05
    stage.render.compositor_device = "GPU"
    stage.render.resolution_percentage = 100
    stage.eevee.taa_samples = 1
    stage.render.fps = parent.render.fps
    stage.render.fps_base = parent.render.fps_base
    stage.frame_start = parent.frame_start
    stage.frame_end = parent.frame_end
    lens = bpy.data.cameras.new("预览投影")
    lens.type = "ORTHO"
    lens.ortho_scale = 1.0
    lens[TAG] = True
    camera = bpy.data.objects.new(lens.name, lens)
    camera[TAG] = True
    camera.location.z = 1.0
    stage.camera = camera
    stage.collection.objects.link(camera)
    plane = engine.flat_mesh("调整图层 · 输入", 2, 2)
    plane[TAG] = True
    obj = bpy.data.objects.new(plane.name, plane)
    obj[TAG] = True
    stage.collection.objects.link(obj)
    w, h = parent.render.resolution_x, parent.render.resolution_y
    scale = min(1.0, 1280 / max(w, h))
    w, h = max(2, int(w * scale)), max(2, int(h * scale))
    if part.effect.get(adjust_masks.TAG):
        w *= 2
    stage.render.resolution_x = w
    stage.render.resolution_y = h
    img = bpy.data.images.new(plane.name, width=w, height=h, alpha=True, float_buffer=True)
    img[TAG] = True
    img.colorspace_settings.name = "Non-Color"
    img.alpha_mode = "PREMUL"
    mat = materials.create(obj, image=img)
    mat[TAG] = True
    tree = mat.node_tree
    tex = tree.nodes["BA.Image"]
    tex.extension = "EXTEND"
    tex.interpolation = "Closest"
    coord = materials.node(tree, "ShaderNodeTexCoord", -1160, 130)
    tree.links.new(coord.outputs["Window"], tex.inputs[0])
    effect = stage.compositor_effects.new(r.title)
    if part.effect.get(adjust_masks.TAG):
        from . import adjustment

        t, start, end = adjustment.make("预览 · 钢笔蒙版")
        t[TAG] = True
        t.allow_usage_in_scene_compositor_effect = True
        front, mask = split(t, start.outputs[0])
        target = materials.node(t, "CompositorNodeGroup", 0, 0, "LiveBody")
        target.node_tree = part.effect
        t.links.new(front, target.inputs[0])
        t.links.new(mask, target.inputs[adjust_masks.PORT])
        out = materials.node(t, "CompositorNodeScale", 230, 0)
        out.inputs["X"].default_value = 2
        t.links.new(target.outputs[0], out.inputs[0])
        t.links.new(out.outputs[0], end.inputs[0])
        stage[adjust_masks.TAG] = True
        effect.node_group = t
    else:
        effect.node_group = part.effect
    effect.enable_for_render = False
    effect.enable_for_preview = True
    stage.frame_set(parent.frame_current, subframe=parent.frame_subframe)
    with bpy.context.temp_override(scene=stage, view_layer=stage.view_layers[0]):
        stage.view_layers[0].update()
    return stage


def key(part):
    return "/".join(r.name for r in (*part.path, part.row))


def sync(scene, parts):
    if bpy.app.background:
        return
    wanted = {key(p): p for p in parts if p.mode == "ADJUST"}
    if parts:
        from . import postprocess
        wanted.update({key(p): p for p in postprocess.preview_parts(scene, include_disabled=True)})
    if not wanted and not scene.get(GROUP):
        return
    if GROUP not in scene:
        from . import model

        scene[GROUP] = model.unique()
    existing = sources(scene)
    for name, stage in existing.items():
        part = wanted.get(name)
        if (
            not part
            or body(stage) != part.effect
            or bool(part.effect.get(adjust_masks.TAG)) != bool(stage.get(adjust_masks.TAG))
        ):
            remove(stage)
            existing[name] = None
    for name, part in wanted.items():
        if not existing.get(name):
            build(scene, part)
    if not wanted and GROUP in scene:
        del scene[GROUP]


def update(scene):
    if GROUP not in scene or bpy.app.background or bpy.app.is_job_running("RENDER"):
        return
    for aux in sources(scene).values():
        aux.frame_set(scene.frame_current, subframe=scene.frame_subframe)


def run(screen, ctx, part, mask, scene):
    from .live_mix import shader

    stage = sources(scene).get(key(part))
    if not stage:
        return
    plane = next((o for o in stage.objects if o.type == "MESH" and o.get(TAG)), None)
    if not plane:
        return
    pic = plane.active_material.node_tree.nodes["BA.Image"].image
    w, h = screen.size
    target = screen.target
    if mask is not None and stage.get(adjust_masks.TAG):
        target = pair(screen, pic, mask)
        w *= 2
    else:
        screen.write(pic)
    projection = stage.camera.calc_matrix_camera(ctx.evaluated_depsgraph_get(), x=w, y=h)
    target.draw_view3d(
        stage,
        stage.view_layers[0],
        ctx.space_data,
        ctx.region,
        Matrix.Translation((0, 0, -1)),
        projection,
        do_color_management=False,
        draw_background=False,
    )
    if mask is None:
        screen.index = screen.save()
        return
    handle, batch = shader(
        "ADJUST_MASK",
        "void main(){imageBAE=mix(texture(originalBAE,uvBAE),texture(resultBAE,uvBAE),texture(maskBAE,uvBAE).a);}",
        textures=(("FLOAT_2D", "originalBAE"), ("FLOAT_2D", "resultBAE"), ("FLOAT_2D", "maskBAE")),
    )
    handle.bind()
    handle.uniform_sampler("originalBAE", screen.color)
    handle.uniform_sampler("resultBAE", target.texture_color)
    handle.uniform_sampler("maskBAE", screen.colors[mask])
    screen.index = screen.execute(handle, batch, screen.index, mask)
