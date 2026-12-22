# SPDX-License-Identifier: GPL-3.0-or-later
"""Draw the layer stack at the current camera frame, entirely in GPU memory."""

from pathlib import Path

import bpy
import gpu
from bpy.app.handlers import persistent
from gpu_extras.batch import batch_for_shader

from . import compositions, layer_stack, live_cards, mixmath, native_stack

_sessions = {}
_shaders = {}
_tables = {}
running = False
_pending = set()
_queued = set()
_native = {}
_seek = None


def seek(scene, frame, *, subframe=0.0):
    """Use Blender's own step operator for integral interactive timeline seeks."""
    global _seek
    previous, _seek = _seek, set()
    try:
        if (not bpy.app.background and bpy.context.scene == scene and moving(bpy.context)
                and not subframe and not scene.frame_subframe and bpy.ops.screen.frame_offset.poll()):
            if 'FINISHED' in bpy.ops.screen.frame_offset('EXEC_DEFAULT', False, delta=frame-scene.frame_current):
                return
        scene.frame_set(frame, subframe=subframe)
    finally:
        _seek = previous


def first_evaluation(scene):
    # Never memoize across events. A second edit at the same time must evaluate.
    if _seek is None:
        return True
    key = scene.session_uid, scene.frame_current, scene.frame_subframe
    if key in _seek:
        return False
    _seek.add(key)
    return True


def reload_layers():
    """Saved compositor passes need their own evaluated view layers after a reload."""
    _native.clear()
    _pending.clear()
    _queued.clear()
    _pending.update(s.session_uid for s in bpy.data.scenes if s.bae.version and layer_stack.current(s))


def prepare(ctx):
    s = ctx.scene
    if not s or s.session_uid not in _pending:
        return
    # GPUOffScreen.draw_view3d can dereference a missing evaluated view layer
    # in Blender 5.3.1. Run updates outside all draw callbacks first.
    layer_stack.sync(s)
    layer_stack.interactive(ctx, None)
    if aux := s.get("bae_2d_canvas"):
        aux.frame_set(s.frame_current, subframe=s.frame_subframe)
    ctx.view_layer.update()
    _pending.discard(s.session_uid)


def ready(ctx):
    uid = ctx.scene.session_uid
    if uid not in _pending:
        aux = ctx.scene.get("bae_2d_canvas")
        if not aux or all(view.depsgraph for view in aux.view_layers):
            return True
        _pending.add(uid)
    if uid not in _queued:
        import bpy

        from . import workspace

        _queued.add(uid)

        def load():
            c = bpy.context
            if c.window and c.scene and c.scene.session_uid == uid:
                prepare(c)
                workspace.redraw(c)
            _queued.discard(uid)

        workspace.later(load)
    return False


def invalidate(uid):
    _native.pop(uid, None)
    for (scene, _), screen in _sessions.items():
        if uid == scene:
            screen.cards.clear()


def release(uid=None):
    if uid is None:
        _native.clear()
    else:
        _native.pop(uid, None)
    for key in list(_sessions):
        if uid is None or uid == key[0]:
            old = _sessions.pop(key)
            try:
                old.target.free()
                if old.pair:
                    old.pair.free()
            except (ReferenceError, RuntimeError):
                pass
    if uid is None:
        _shaders.clear()
        _tables.clear()


def shader(key, fragment, uniforms=(), textures=(("FLOAT_2D", "baseImage"), ("FLOAT_2D", "topImage")),
           *, uniform_block=None):
    if key not in _shaders:
        iface = gpu.types.GPUStageInterfaceInfo("bae_layer_coords")
        iface.smooth("VEC2", "uvBAE")
        info = gpu.types.GPUShaderCreateInfo()
        info.vertex_in(0, "VEC2", "pointBAE")
        info.vertex_out(iface)
        info.fragment_out(0, "VEC4", "imageBAE")
        for i, (kind, name) in enumerate(textures):
            info.sampler(i, kind, name)
        for kind, name in uniforms:
            info.push_constant(kind, name)
        if uniform_block:
            typename, name, fields = uniform_block
            info.typedef_source("struct " + typename + " { " + fields + " };")
            info.uniform_buf(0, typename, name)
        info.vertex_source("void main(){uvBAE=pointBAE*0.5+0.5;gl_Position=vec4(pointBAE,0.,1.);}")
        info.fragment_source(fragment)
        handle = gpu.shader.create_from_info(info)
        quad = batch_for_shader(
            handle, "TRI_STRIP", {"pointBAE": ((-1.0, -1.0), (1.0, -1.0), (-1.0, 1.0), (1.0, 1.0))}
        )
        _shaders[key] = handle, quad
    return _shaders[key]


def mix_shader(mode, depth=False, atop=False):
    textures = (("FLOAT_2D", "baseImage"), ("FLOAT_2D", "topImage"))
    if depth:
        textures += (("FLOAT_2D", "coverageBAE"),)
    fragment = (
        """
    vec4 toLayer(vec4 a,vec4 b,vec2 p){
        float br=a.r,bg=a.g,bb=a.b,ba=a.a;
        float fr=b.r,fg=b.g,fb=b.b,fa=b.a;
        float cx=p.x,cy=p.y;
        """
        + ("float unionAlpha=texture(coverageBAE,uvBAE).r;" if depth else "")
        + mixmath.source(mode, depth, atop)
        + """
    }
    void main(){
        imageBAE=toLayer(texture(baseImage,uvBAE),texture(topImage,uvBAE),uvBAE*fullSize);
    }"""
    )
    return shader((mode, depth, atop), fragment, (("FLOAT", "moment"), ("VEC2", "fullSize")), textures)


N = 64


def display_table(scene):
    import bpy
    import numpy as np
    import PyOpenColorIO as ocio

    view = scene.view_settings
    key = (scene.display_settings.display_device, view.view_transform, view.look)
    if key in _tables:
        return _tables[key]
    path = next(
        (
            p
            for root in ("LOCAL", "SYSTEM")
            if (
                p := Path(bpy.utils.resource_path(root)) / "datafiles/colormanagement/config.ocio"
            ).is_file()
        ),
        None,
    )
    config = ocio.Config.CreateFromFile(str(path)) if path else ocio.GetCurrentConfig()
    group = ocio.GroupTransform()
    if key[2] and key[2] != "None":
        group.appendTransform(
            ocio.LookTransform(src=ocio.ROLE_SCENE_LINEAR, dst=ocio.ROLE_SCENE_LINEAR, looks=key[2])
        )
    group.appendTransform(
        ocio.DisplayViewTransform(src=ocio.ROLE_SCENE_LINEAR, display=key[0], view=key[1])
    )
    transform = config.getProcessor(group).getDefaultCPUProcessor()
    values = (np.exp2(np.linspace(0.0, 13.0, N, dtype=np.float32)) - 1.0) / 128.0
    b, g, r = np.meshgrid(values, values, values, indexing="ij")
    grid = np.stack([r, g, b], axis=-1)
    transform.applyRGB(grid.reshape(-1, 3))
    rgba = np.ones((N, N, N, 4), dtype=np.float32)
    rgba[:, :, :, :3] = grid
    tex = gpu.types.GPUTexture(
        (N, N, N), format="RGBA16F", data=gpu.types.Buffer("FLOAT", rgba.size, rgba.ravel())
    )
    tex.filter_mode(True)
    if len(_tables) >= 3:
        _tables.pop(next(iter(_tables)))
    _tables[key] = tex
    return tex


DISPLAY = """
vec3 forOverlay(vec3 c){
    // 5.3 encodes its 8-bit UI overlay with a 1/2.2 power. Quantise in
    // display space so that the first few steps above black survive.
    vec3 light=pow(clamp(c,0.,1.),vec3(2.2));
    vec3 lo=floor(light*255.)/255.;
    vec3 a=pow(lo,vec3(1./2.2)), b=pow(lo+1./255.,vec3(1./2.2));
    vec3 weight=(c-a)/(b-a);
    float threshold=fract(52.982*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))));
    return lo+vec3(greaterThan(weight,vec3(threshold)))/255.;
}
void main(){
    vec4 pixel=texture(canvasImage,uvBAE);
    if (posterBAE>1.5)pixel.rgb*=pixel.a;
    // The render targets already contain premultiplied light. Composite
    // onto black in scene-linear before applying the display transform.
    vec3 color=max(pixel.rgb*exposureBAE,vec3(0.));
    vec3 indexBAE=clamp(log2(vec3(1.)+color*128.)/13.,0.,1.);
    float n=float(textureSize(displayCube,0).x);
    vec3 displayBAE=texture(displayCube,(indexBAE*(n-1.)+.5)/n).rgb;
    displayBAE=pow(max(displayBAE,vec3(0.)),vec3(gammaBAE));
    vec2 p=floor(gl_FragCoord.xy/8.);
    vec3 matte=vec3((.165+.051*mod(p.x+p.y,2.))*gridBAE);
    // The viewport applies its own overlay encoding. The project thumbnail
    // is stored as a display-space texture for the second editor's canvas.
    if (posterBAE>0.5){imageBAE=vec4(displayBAE,1.);return;}
    if (gridBAE>0.5 && pixel.a<1.){
        vec3 light=pow(displayBAE,vec3(2.2))+pow(matte,vec3(2.2))*(1.-clamp(pixel.a,0.,1.));
        displayBAE=pow(light,vec3(1./2.2));
    }
    imageBAE=vec4(forOverlay(displayBAE),1.);
}
"""


def display(scene, source, x, y, w, h, *, poster=False):
    table = display_table(scene)
    handle, batch = shader(
        "DISPLAY",
        DISPLAY,
        (("FLOAT", "exposureBAE"), ("FLOAT", "gammaBAE"), ("FLOAT", "gridBAE"), ("FLOAT", "posterBAE")),
        (("FLOAT_2D", "canvasImage"), ("FLOAT_3D", "displayCube")),
    )
    handle.bind()
    handle.uniform_sampler("displayCube", table)
    handle.uniform_sampler("canvasImage", source)
    handle.uniform_float("exposureBAE", 2.0**scene.view_settings.exposure)
    handle.uniform_float("gammaBAE", 1.0 / max(0.01, scene.view_settings.gamma))
    handle.uniform_float("gridBAE", float(scene.bae.show_grid and scene.render.film_transparent))
    handle.uniform_float("posterBAE", float(poster))
    gpu.state.viewport_set(x, y, w, h)
    gpu.state.blend_set("NONE")
    batch.draw(handle)


def poster(scene, source, w, h, *, straight=False):
    texture = gpu.types.GPUTexture((w, h), format="RGBA8")
    texture.filter_mode(True)
    previous = gpu.state.viewport_get()
    blend = gpu.state.blend_get()
    depth = gpu.state.depth_test_get()
    try:
        with gpu.types.GPUFrameBuffer(color_slots=texture).bind():
            gpu.state.depth_test_set("NONE")
            display(scene, source, 0, 0, w, h, poster=2 if straight else 1)
    finally:
        gpu.state.depth_test_set(depth)
        gpu.state.blend_set(blend)
        gpu.state.viewport_set(*previous)
    return texture


def clear_grid():
    """In 5.3 POST_PIXEL draws into the transparent overlay. Clear only
    Blender's checkerboard, keeping the EEVEE image underneath untouched."""
    handle, batch = shader("CLEAR_GRID", "void main(){imageBAE=vec4(0.);}", textures=())
    blend = gpu.state.blend_get()
    depth = gpu.state.depth_test_get()
    try:
        gpu.state.blend_set("NONE")
        gpu.state.depth_test_set("NONE")
        batch.draw(handle)
    finally:
        gpu.state.depth_test_set(depth)
        gpu.state.blend_set(blend)


class Screen:
    def __init__(self, w, h):
        self.size = w, h
        self.pair = None
        self.target = gpu.types.GPUOffScreen(w, h, format="RGBA16F")
        self.alpha = gpu.types.GPUTexture((w, h), format="R16F")
        self.coverage = gpu.types.GPUFrameBuffer(color_slots=self.alpha)
        self.colors = [gpu.types.GPUTexture((w, h), format="RGBA16F") for i in range(2)]
        self.buffers = [gpu.types.GPUFrameBuffer(color_slots=tex) for tex in self.colors]
        self.index = 0
        self.mattes = {}
        self.cards = live_cards.Cache(self.size)

    @property
    def color(self):
        return self.colors[self.index]

    def free_slot(self, *used):
        for i in range(len(self.colors)):
            if i not in used and i not in self.mattes.values() and i not in self.cards.slots:
                return i
        tex = gpu.types.GPUTexture(self.size, format="RGBA16F")
        self.colors.append(tex)
        self.buffers.append(gpu.types.GPUFrameBuffer(color_slots=tex))
        return len(self.colors) - 1

    def execute(self, handle, batch, *used):
        slot = self.free_slot(*used)
        with self.buffers[slot].bind():
            gpu.state.viewport_set(0, 0, *self.size)
            gpu.state.blend_set("NONE")
            batch.draw(handle)
        return slot

    def swap(self, handle, batch):
        self.index = self.execute(handle, batch, self.index)

    def combine(self, scene, part, base, top):
        handle, batch = mix_shader(part.mode, part.depth, part.atop)
        handle.bind()
        # Blender 5.3 GL sets the first active sampler again on every
        # call. In this shader bind the base last to keep the R16F
        # coverage pass out of the color channels (see the picker test).
        if part.depth:
            handle.uniform_sampler("coverageBAE", self.alpha)
        handle.uniform_sampler("topImage", self.target.texture_color if top is None else self.colors[top])
        handle.uniform_sampler("baseImage", self.colors[base])
        if part.mode in mixmath.DISSOLVE:
            handle.uniform_float("fullSize", (scene.render.resolution_x, scene.render.resolution_y))
        if part.mode == "DANCING_DISSOLVE":
            time = scene.frame_current_final
            for r in part.path:
                time = compositions.sample(r.id_data, r, time)
            handle.uniform_float("moment", time)
        return self.execute(handle, batch, self.index, base, top)

    def save(self, *used):
        handle, batch = shader(
            "COPY", "void main(){imageBAE=texture(pixelsBAE,uvBAE);}", textures=(("FLOAT_2D", "pixelsBAE"),)
        )
        handle.bind()
        handle.uniform_sampler("pixelsBAE", self.target.texture_color)
        return self.execute(handle, batch, self.index, *used)

    def opaque(self, slot):
        """Test an unchanged bottom pass once. Read one flag per 32×32 tile."""
        handle, batch = shader(
            "OPAQUE",
            """
            void main(){
                ivec2 start=ivec2(gl_FragCoord.xy)*32;
                ivec2 stop=min(start+32,textureSize(pixelsBAE,0));
                imageBAE=vec4(0.);
                for(int y=start.y;y<stop.y;y++)
                    for(int x=start.x;x<stop.x;x++)
                        if(texelFetch(pixelsBAE,ivec2(x,y),0).a!=1.)return;
                imageBAE=vec4(1.);
            }""", textures=(("FLOAT_2D", "pixelsBAE"),)
        )
        handle.bind()
        handle.uniform_sampler("pixelsBAE", self.colors[slot])
        w, h = ((n + 31) // 32 for n in self.size)
        with self.coverage.bind():
            gpu.state.viewport_set(0, 0, w, h)
            gpu.state.blend_set("NONE")
            batch.draw(handle)
            data = self.coverage.read_color(0, 0, w, h, 1, 0, "FLOAT")
            data.dimensions = w * h
            return all(data)

    def write(self, pic, *, raw=False):
        """Update a generated material input without crossing back to the CPU."""
        tex = gpu.texture.from_image(pic)
        fb = gpu.types.GPUFrameBuffer(color_slots=tex)
        handle, batch = shader(
            "COPY", "void main(){imageBAE=texture(pixelsBAE,uvBAE);}", textures=(("FLOAT_2D", "pixelsBAE"),)
        )
        handle.bind()
        handle.uniform_sampler("pixelsBAE", self.target.texture_color if raw else self.color)
        with fb.bind():
            gpu.state.viewport_set(0, 0, tex.width, tex.height)
            gpu.state.blend_set("NONE")
            batch.draw(handle)

    def _draw_raw(self, ctx, *args, **kwargs):
        """Multi-pass sources must not run the final scene compositor separately."""
        from . import postprocess
        if not postprocess.effects(self._raw_parent):
            return self.target.draw_view3d(*args, **kwargs)
        shading = ctx.space_data.shading
        previous = shading.use_compositor
        try:
            shading.use_compositor = "DISABLED"
            self.target.draw_view3d(*args, **kwargs)
        finally:
            shading.use_compositor = previous

    def _postprocess(self, ctx, scene):
        from . import postprocess, live_adjust
        if not postprocess.preview_ready(ctx, scene):
            return False
        for part in postprocess.preview_parts(scene):
            live_adjust.run(self, ctx, part, None, scene)
        return True

    def render(self, ctx, scene=None):
        scene = scene or ctx.scene
        self._raw_parent = scene
        graph = ctx.evaluated_depsgraph_get() if scene == ctx.scene else scene.view_layers[0].depsgraph
        if not graph:
            return False
        camera = scene.camera.evaluated_get(graph)
        mat = camera.matrix_world.normalized().inverted_safe()
        w, h = self.size
        projection = camera.calc_matrix_camera(
            graph, x=w, y=h, scale_x=scene.render.pixel_aspect_x, scale_y=scene.render.pixel_aspect_y
        )
        aux = scene.get("bae_2d_canvas")
        if aux:
            # Blender can accept a null depsgraph here and crash in C++.
            if not aux.camera or not aux.view_layers[0].depsgraph:
                return False
            ortho = aux.camera
            flat_view = ortho.matrix_world.inverted_safe()
            flat_projection = ortho.calc_matrix_camera(
                aux.view_layers[0].depsgraph, x=w, y=h,
                scale_x=scene.render.pixel_aspect_x, scale_y=scene.render.pixel_aspect_y,
            )
        current = layer_stack.current(scene)
        if not current:
            # The only consumer of an unsplit child is its parent material.
            # Send the EEVEE target there without a second full-size GPU copy.
            self.target.draw_view3d(
                scene, scene.view_layers[0], ctx.space_data, ctx.region, mat, projection,
                do_color_management=False, draw_background=not scene.render.film_transparent,
            )
            if scene == ctx.scene:
                self.index = self.save()
            return True
        cards = self.cards
        planes = {}
        parts = None
        plan = None
        if cards.dirty:
            cards.clear()
        if current and scene == ctx.scene and cards.limit >= 2:
            if not cards.recipe:
                parts = layer_stack.layout(scene, preview=True)
                cards.prepare(scene, parts)
            if aux and cards.planes:
                key = cards.key(ctx, graph, flat_view, flat_projection)
                if key:
                    planes = {i: (key[0], (group,)) for i, group in zip(cards.planes, key[1])}
            else:
                plan = cards.key(ctx, graph, mat, projection)
        start = 0
        self.mattes.clear()
        if plan is not None:
            # Every holdout can change the half-float alpha in subsequent
            # passes. Only reuse a contiguous prefix of the *composed* image.
            for i in range(len(plan[1]), 0, -1):
                if i != len(plan[1]) and i not in cards.prefix:
                    continue
                hit = cards.get((plan[0], plan[1][:i]))
                if hit is not None:
                    self.index = hit
                    start = i
                    break
            if start == len(plan[1]):
                return self._postprocess(ctx, scene)
        elif cards.recipe and not planes:
            cards.clear()
        if not start:
            self.index = self.free_slot()
            with self.buffers[self.index].bind():
                self.buffers[self.index].clear(color=(0.0, 0.0, 0.0, 0.0))
        if parts is None:
            parts = layer_stack.layout(scene, preview=True)
        views = layer_stack.combined_layers(scene, parts, layer_stack.layers(scene))

        def source(part, *held):
            if part.index in self.mattes:
                return self.mattes[part.index]
            mask = source(part.matte, *held) if part.matte else None
            if part.stage:
                fill(ctx, part, self.size)
            self._draw_raw(ctx,
                aux if part.canvas else scene,
                views[part.index],
                ctx.space_data,
                ctx.region,
                flat_view if part.canvas else mat,
                flat_projection if part.canvas else projection,
                do_color_management=False,
                draw_background=False,
            )
            slot = None
            if part.blur:
                from . import motion_blur

                slot = motion_blur.preview(self, scene, part, mask, *held)
            if mask is not None:
                mode = part.row.matte_mode
                handle, batch = shader(
                    "MATTE",
                    """
                void main(){
                    vec4 m=texture(baseImage,uvBAE);
                    float luma=clamp(dot(m.rgb,vec3(.2126,.7152,.0722)),0.,1.);
                    float amount=mix(m.a,luma,channelBAE);
                    imageBAE=texture(topImage,uvBAE)*mix(amount,1.-amount,invertBAE);
                }""",
                    (("FLOAT", "channelBAE"), ("FLOAT", "invertBAE")),
                )
                handle.bind()
                handle.uniform_sampler("topImage", self.target.texture_color if slot is None else self.colors[slot])
                handle.uniform_sampler("baseImage", self.colors[mask])
                handle.uniform_float("channelBAE", float(mode.startswith("LUMA")))
                handle.uniform_float("invertBAE", float(mode.endswith("INV")))
                slot = self.execute(handle, batch, self.index, mask, slot, *held)
            if part.row.is_matte:
                if slot is None:
                    slot = self.save(*held)
                self.mattes[part.index] = slot
            return slot

        if 0 in views:
            self._draw_raw(ctx,
                scene,
                views[0],
                ctx.space_data,
                ctx.region,
                mat,
                projection,
                do_color_management=False,
                draw_background=True,
            )
            self.index = self.save()
        filled = 0 in views or start > 0
        opaque = False
        if start:
            base = plan[0], plan[1][:1]
            bottom = cards.get(base)
            if bottom is not None and (cards.opaque is None or cards.opaque[0] != base):
                cards.opaque = (base, self.opaque(bottom))
            opaque = cards.opaque == (base, True)
            if opaque:
                # The union of a fully opaque backdrop and any overlying
                # cards has alpha 1 everywhere. Keep the depth formula.
                with self.coverage.bind():
                    self.coverage.clear(color=(1.0, 0.0, 0.0, 0.0))
        for part in parts[start:]:
            if part.only:
                continue
            if part.mode == "ADJUST":
                if not filled or not layer_stack.active(scene, part):
                    continue
                from . import live_adjust

                mask = None
                if part.index:
                    if part.index not in views:
                        return False
                    self._draw_raw(ctx,
                        scene,
                        views[part.index],
                        ctx.space_data,
                        ctx.region,
                        mat,
                        projection,
                        do_color_management=False,
                        draw_background=False,
                    )
                    mask = self.save()
                live_adjust.run(self, ctx, part, mask, scene)
                continue
            filled = True
            if part.mode in mixmath.CUT and not layer_stack.active(scene, part):
                continue
            view = views.get(part.index)
            if view is None:
                return False
            if part.depth and not opaque:
                whole = views.get(-part.index)
                if not whole:
                    return False
                self._draw_raw(ctx,
                    scene,
                    whole,
                    ctx.space_data,
                    ctx.region,
                    mat,
                    projection,
                    do_color_management=False,
                    draw_background=False,
                )
                handle, batch = shader(
                    "ALPHA",
                    "void main(){imageBAE=vec4(texture(pixelsBAE,uvBAE).a);}",
                    textures=(("FLOAT_2D", "pixelsBAE"),),
                )
                handle.bind()
                handle.uniform_sampler("pixelsBAE", self.target.texture_color)
                with self.coverage.bind():
                    gpu.state.viewport_set(0, 0, w, h)
                    gpu.state.blend_set("NONE")
                    batch.draw(handle)
            key = planes.get(part.index)
            front = cards.get(key) if key else None
            if front is None:
                front = source(part)
                if key:
                    if front is None:
                        front = self.save()
                    cards.put(key, front)
            if part.clips:
                if front is None:
                    front = self.save()
                for child in part.clips:
                    if child.only or (child.mode in mixmath.CUT and not layer_stack.active(scene, child)):
                        continue
                    top = source(child, front)
                    front = self.combine(scene, child, front, top)
            self.index = self.combine(scene, part, self.index, front)
            if plan is not None:
                cards.put((plan[0], plan[1][:part.index]), self.index)
        return self._postprocess(ctx, scene)


def session(ctx, scene, size):
    key = scene.session_uid, ctx.window.as_pointer()
    if scene == ctx.scene:
        # Release isolated inputs of the previous composition in this window.
        for other, previous in _sessions.items():
            if other != key and other[1] == key[1] and previous.cards.saved:
                previous.cards.clear()
                previous.index = 0
                del previous.buffers[2:]
                del previous.colors[2:]
    screen = _sessions.get(key)
    if not screen or screen.size != size:
        if screen:
            release(scene.session_uid)
        screen = _sessions[key] = Screen(*size)
    return screen


def fill(ctx, part, size, *, interactive=False):
    from . import projected

    stage = part.stage
    pic = projected.image(part.objects[0])
    if not pic or not stage or not stage.camera:
        return False
    w, h = pic.size
    scale = min(1.0, max(size) / max(w, h))
    target = session(ctx, stage, (max(2, round(w * scale)), max(2, round(h * scale))))
    graph = stage.view_layers[0].depsgraph
    eevee = (graph.scene_eval.eevee if graph and interactive
             and stage.render.engine == "BLENDER_EEVEE" and not layer_stack.current(stage) else None)
    # Match the viewport's interactive sample on the evaluated child only.
    # Restore even if the GPU context is lost. Never edit the source scene.
    if eevee:
        samples = eevee.taa_samples
        eevee.taa_samples = 1
    try:
        if not target.render(ctx, stage):
            return False
    finally:
        if eevee:
            eevee.taa_samples = samples
    target.write(pic, raw=not layer_stack.current(stage))
    return True


def native_cards(scene, graph, parts):
    """Only coalesce passes when native transparency preserves timeline order."""
    from . import model

    if scene.render.engine != "BLENDER_EEVEE" or not scene.render.film_transparent:
        return False
    camera = scene.camera.evaluated_get(graph)
    if (camera.data.dof.use_dof or not parts or scene.get("bae_has_nested")):
        return False
    view = camera.matrix_world.normalized().inverted_safe()
    previous = -float("inf")
    for part in parts:
        if (part.mode != "NORMAL" or part.canvas or part.path or part.blur or part.atop
                or part.clips or part.matte or part.row.is_matte or part.row.matte_id):
            return False
        for row in part.rows:
            if (not row.managed or row.kind not in model.CARDS or row.kind == "TEXT"
                    or not row.obj or row.obj.name not in graph.view_layer.objects):
                return False
            obj = row.obj.evaluated_get(graph)
            if obj.hide_viewport:
                continue
            mat = obj.active_material
            if (not mat or mat.surface_render_method != "BLENDED" or mat.get("lit")
                    or len(obj.material_slots) != 1 or obj.type != "MESH"):
                return False
            matrix = view @ obj.matrix_world
            box = obj.bound_box
            z = matrix[2][3]
            if (matrix[2][0] or matrix[2][1] or box[0][2] != box[1][2]
                    or box[0][2] != 0 or z <= previous):
                return False
            previous = z
    return True


def moving(ctx):
    from . import canvas

    return ctx.screen and (ctx.screen.is_animation_playing or ctx.screen.is_scrubbing or canvas.drag.get("seek"))


def feed_camera(ctx, parts):
    """Write stage textures before Blender draws the animated main view."""
    from . import canvas

    global running
    c = canvas.current(ctx)
    # Region projection is still from the previous frame in frame_change_post.
    # Projecting the new camera through it would reallocate a target every frame.
    size = getattr(c, "camera_size", None)
    if not size:
        return False
    viewport = gpu.state.viewport_get()
    blend, depth = gpu.state.blend_get(), gpu.state.depth_test_get()
    running = True
    try:
        gpu.state.depth_test_set("NONE")
        return all(fill(ctx, p, size, interactive=True)
                   for p in parts if p.stage and layer_stack.active(ctx.scene, p))
    finally:
        gpu.state.depth_test_set(depth)
        gpu.state.blend_set(blend)
        gpu.state.viewport_set(*viewport)
        running = False


@persistent
def frame_ready(scene, graph=None, *, starting=False):
    """Playback evaluates only the window's view layer. Never draw stale passes."""
    if bpy.app.background or running or not graph or not scene.bae.version:
        return
    from . import workspace

    ctx = bpy.context
    uid = scene.session_uid
    if (not ctx.screen or ctx.scene != scene or not workspace.here(ctx) or graph.view_layer != ctx.view_layer
            or not (starting or moving(ctx))
            or bpy.app.is_job_running("RENDER")):
        return
    _native.pop(uid, None)
    from . import native_ui

    native_ui.advance(ctx)
    if not scene.camera or not layer_stack.current(scene):
        return
    if uid not in _pending and layer_stack.TAG not in ctx.view_layer:
        cameras = [
            a for a in ctx.screen.areas if a.type == "VIEW_3D"
            and a.spaces.active.shading.type == "RENDERED"
            and a.spaces.active.region_3d.view_perspective == "CAMERA"
        ]
        if len(cameras) == 1 and not cameras[0].spaces.active.local_view:
            area = cameras[0]
            parts = layer_stack.layout(scene, preview=True)
            index = native_stack.split(parts)
            if (native_cards(scene, graph, parts[:index])
                    and (index == len(parts) or area.spaces.active.shading.use_compositor != "DISABLED")):
                try:
                    with ctx.temp_override(area=area, region=workspace.region(area)):
                        if ((index == len(parts) or native_stack.update(scene, graph, parts[index:]))
                                and feed_camera(ctx, parts[:index])):
                            _native[uid] = (area.as_pointer(), scene.frame_current_final)
                            return
                except (RuntimeError, ValueError, BufferError, ReferenceError, KeyError):
                    # No drawable GPU context during window/workspace changes.
                    pass
    if native_stack.in_use(scene):
        native_stack.end()
    sync_passes(scene, graph)


def sync_passes(scene, graph=None):
    from . import live_adjust

    # Bring fallback inputs back to the current pose on stop or route change.
    if scene.get("bae_2d_canvas"):
        for aux in (scene["bae_2d_canvas"], *live_adjust.sources(scene).values()):
            if aux.frame_current_final != scene.frame_current_final:
                aux.frame_set(scene.frame_current, subframe=scene.frame_subframe)
    for view in layer_stack.layers(scene).values():
        deps = view.depsgraph
        if deps and deps != graph and deps.scene_eval.frame_current_final != scene.frame_current_final:
            view.update()


@persistent
def playback_start(scene, *_):
    from . import workspace

    if not bpy.app.background and workspace.here(bpy.context):
        native_stack.begin(bpy.context)
        # The screen redraws the starting frame before the first time change.
        frame_ready(scene, bpy.context.evaluated_depsgraph_get(), starting=True)
        workspace.redraw()


@persistent
def playback_end(scene, *_):
    from . import workspace

    native_stack.end()
    if bpy.app.background or not scene:
        return
    _native.pop(scene.session_uid, None)
    if not workspace.here(bpy.context):
        return
    sync_passes(scene)
    workspace.redraw()


def draw(ctx, c, box):
    global running
    if running or not ready(ctx):
        return False
    scene = ctx.scene
    if not layer_stack.current(scene) or not scene.camera or ctx.space_data.shading.type != "RENDERED":
        return False
    x, top, right, bottom = box
    x, y = round(x * c.scale), round(c.px_height - bottom * c.scale)
    w, h = round(right * c.scale) - x, round(c.px_height - top * c.scale) - y
    if w < 2 or h < 2:
        return False
    rx, ry = scene.render.resolution_x, scene.render.resolution_y
    if scene.get("bae_2d_canvas"):
        # Projected corners can round in opposite directions during camera
        # motion. Keep the canvas aspect and its GPU buffers stable.
        scale = min(1.0, max((box[2] - box[0]) * c.scale / rx, (bottom - top) * c.scale / ry))
        size = max(2, round(rx * scale)), max(2, round(ry * scale))
    else:
        scale = min(1.0, rx / w, ry / h)
        size = max(2, round(w * scale)), max(2, round(h * scale))
    c.camera_size = size
    if (_native.get(scene.session_uid) == (ctx.area.as_pointer(), scene.frame_current_final)
            and moving(ctx)):
        return False
    previous = gpu.state.viewport_get()
    previous_blend = gpu.state.blend_get()
    previous_depth = gpu.state.depth_test_get()
    running = True
    try:
        gpu.state.depth_test_set("NONE")
        screen = session(ctx, scene, size)
        if not screen.render(ctx):
            return False
        display(scene, screen.color, previous[0] + x, previous[1] + y, w, h)
        return screen.color
    finally:
        gpu.state.depth_test_set(previous_depth)
        gpu.state.blend_set(previous_blend)
        gpu.state.viewport_set(*previous)
        running = False
