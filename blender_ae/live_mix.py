# SPDX-License-Identifier: GPL-3.0-or-later
"""Draw the layer stack at the current camera frame, entirely in GPU memory."""

from pathlib import Path

import gpu
from gpu_extras.batch import batch_for_shader

from . import compositions, layer_stack, mixmath

_sessions = {}
_shaders = {}
_tables = {}
running = False


def release(uid=None):
    for key in list(_sessions):
        if uid is None or uid == key[0]:
            old = _sessions.pop(key)
            try:
                old.target.free()
            except (ReferenceError, RuntimeError):
                pass
    if uid is None:
        _shaders.clear()
        _tables.clear()


def shader(key, fragment, uniforms=(), textures=(("FLOAT_2D", "baseImage"), ("FLOAT_2D", "topImage"))):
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


N = 48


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
    if len(_tables) >= 3:
        _tables.pop(next(iter(_tables)))
    _tables[key] = tex
    return tex


DISPLAY = """
void main(){
    vec4 pixel=texture(canvasImage,uvBAE);
    vec3 color=max(pixel.rgb/max(pixel.a,1.e-7)*exposureBAE,vec3(0.0));
    vec3 indexBAE=clamp(log2(vec3(1.)+color*128.)/13.,0.,1.);
    vec3 displayBAE=texture(displayCube,(indexBAE*47.+.5)/48.).rgb;
    displayBAE=pow(max(displayBAE,vec3(0.)),vec3(gammaBAE));
    vec2 p=floor(gl_FragCoord.xy/8.);
    vec3 matte=vec3((.137+.032*mod(p.x+p.y,2.))*gridBAE);
    vec3 valueBAE=mix(matte,displayBAE,clamp(pixel.a,0.,1.));
    // Blender's viewport framebuffer applies the final sRGB encoding.
    vec3 linearBAE=mix(valueBAE/12.92,pow((valueBAE+.055)/1.055,vec3(2.4)),greaterThan(valueBAE,vec3(.04045)));
    imageBAE=vec4(linearBAE,1.);
}
"""


class Screen:
    def __init__(self, w, h):
        self.size = w, h
        self.target = gpu.types.GPUOffScreen(w, h, format="RGBA16F")
        self.alpha = gpu.types.GPUTexture((w, h), format="R16F")
        self.coverage = gpu.types.GPUFrameBuffer(color_slots=self.alpha)
        self.colors = [gpu.types.GPUTexture((w, h), format="RGBA16F") for i in range(2)]
        self.buffers = [gpu.types.GPUFrameBuffer(color_slots=tex) for tex in self.colors]
        self.index = 0
        self.mattes = {}

    @property
    def color(self):
        return self.colors[self.index]

    def free_slot(self, *used):
        for i in range(len(self.colors)):
            if i not in used and i not in self.mattes.values():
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
        handle.uniform_sampler("baseImage", self.colors[base])
        handle.uniform_sampler("topImage", self.target.texture_color if top is None else self.colors[top])
        if part.depth:
            handle.uniform_sampler("coverageBAE", self.alpha)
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

    def write(self, pic):
        """Update a generated material input without crossing back to the CPU."""
        tex = gpu.texture.from_image(pic)
        fb = gpu.types.GPUFrameBuffer(color_slots=tex)
        handle, batch = shader(
            "COPY", "void main(){imageBAE=texture(pixelsBAE,uvBAE);}", textures=(("FLOAT_2D", "pixelsBAE"),)
        )
        handle.bind()
        handle.uniform_sampler("pixelsBAE", self.color)
        with fb.bind():
            gpu.state.viewport_set(0, 0, tex.width, tex.height)
            gpu.state.blend_set("NONE")
            batch.draw(handle)

    def fill(self, ctx, part):
        from . import projected

        stage = part.row.stage
        pic = projected.image(part.objects[0])
        if not pic or not stage or not stage.camera:
            return
        w, h = pic.size
        scale = min(1.0, max(self.size) / max(w, h))
        size = max(2, round(w * scale)), max(2, round(h * scale))
        screen = session(ctx, stage, size)
        if screen.render(ctx, stage):
            screen.write(pic)

    def render(self, ctx, scene=None):
        scene = scene or ctx.scene
        graph = ctx.evaluated_depsgraph_get() if scene == ctx.scene else scene.view_layers[0].depsgraph
        camera = scene.camera.evaluated_get(graph)
        mat = camera.matrix_world.normalized().inverted_safe()
        w, h = self.size
        projection = camera.calc_matrix_camera(
            graph, x=w, y=h, scale_x=scene.render.pixel_aspect_x, scale_y=scene.render.pixel_aspect_y
        )
        self.index = 0
        with self.buffers[0].bind():
            self.buffers[0].clear(color=(0.0, 0.0, 0.0, 0.0))

        self.mattes.clear()
        if not layer_stack.current(scene):
            self.target.draw_view3d(
                scene,
                scene.view_layers[0],
                ctx.space_data,
                ctx.region,
                mat,
                projection,
                do_color_management=False,
                draw_background=not scene.render.film_transparent,
            )
            self.index = self.save()
            return True
        parts = layer_stack.layout(scene)
        views = layer_stack.combined_layers(scene, parts, layer_stack.layers(scene))

        def source(part, *held):
            if part.index in self.mattes:
                return self.mattes[part.index]
            mask = source(part.matte, *held) if part.matte else None
            if part.row.stage:
                self.fill(ctx, part)
            self.target.draw_view3d(
                scene,
                views[part.index],
                ctx.space_data,
                ctx.region,
                mat,
                projection,
                do_color_management=False,
                draw_background=False,
            )
            slot = None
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
                handle.uniform_sampler("topImage", self.target.texture_color)
                handle.uniform_sampler("baseImage", self.colors[mask])
                handle.uniform_float("channelBAE", float(mode.startswith("LUMA")))
                handle.uniform_float("invertBAE", float(mode.endswith("INV")))
                slot = self.execute(handle, batch, self.index, mask, *held)
            if part.row.is_matte:
                if slot is None:
                    slot = self.save(*held)
                self.mattes[part.index] = slot
            return slot

        if 0 in views:
            self.target.draw_view3d(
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
        filled = 0 in views
        for part in parts:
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
                    self.target.draw_view3d(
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
            if part.depth:
                whole = views.get(-part.index)
                if not whole:
                    return False
                self.target.draw_view3d(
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
            front = source(part)
            if part.clips:
                if front is None:
                    front = self.save()
                for child in part.clips:
                    if child.only or (child.mode in mixmath.CUT and not layer_stack.active(scene, child)):
                        continue
                    top = source(child, front)
                    front = self.combine(scene, child, front, top)
            self.index = self.combine(scene, part, self.index, front)
        return True

    def display(self, scene, x, y, w, h):
        table = display_table(scene)
        handle, batch = shader(
            "DISPLAY",
            DISPLAY,
            (("FLOAT", "exposureBAE"), ("FLOAT", "gammaBAE"), ("FLOAT", "gridBAE")),
            (("FLOAT_2D", "canvasImage"), ("FLOAT_3D", "displayCube")),
        )
        handle.bind()
        handle.uniform_sampler("canvasImage", self.color)
        handle.uniform_sampler("displayCube", table)
        handle.uniform_float("exposureBAE", 2.0**scene.view_settings.exposure)
        handle.uniform_float("gammaBAE", 1.0 / max(0.01, scene.view_settings.gamma))
        handle.uniform_float("gridBAE", float(scene.bae.show_grid and scene.render.film_transparent))
        gpu.state.viewport_set(x, y, w, h)
        gpu.state.blend_set("NONE")
        batch.draw(handle)


def session(ctx, scene, size):
    key = scene.session_uid, ctx.window.as_pointer()
    screen = _sessions.get(key)
    if not screen or screen.size != size:
        if screen:
            release(scene.session_uid)
        screen = _sessions[key] = Screen(*size)
    return screen


def draw(ctx, c, box):
    global running
    if running:
        return False
    scene = ctx.scene
    if not layer_stack.current(scene) or not scene.camera or ctx.space_data.shading.type != "RENDERED":
        return False
    x, top, right, bottom = box
    x, y = round(x * c.scale), round(c.px_height - bottom * c.scale)
    w, h = round(right * c.scale) - x, round(c.px_height - top * c.scale) - y
    if w < 2 or h < 2:
        return False
    scale = min(1.0, max(1, scene.render.resolution_x) / w, max(1, scene.render.resolution_y) / h)
    size = max(2, round(w * scale)), max(2, round(h * scale))
    previous = gpu.state.viewport_get()
    previous_blend = gpu.state.blend_get()
    previous_depth = gpu.state.depth_test_get()
    running = True
    try:
        gpu.state.depth_test_set("NONE")
        screen = session(ctx, scene, size)
        if not screen.render(ctx):
            return False
        screen.display(scene, previous[0] + x, previous[1] + y, w, h)
        return True
    finally:
        gpu.state.depth_test_set(previous_depth)
        gpu.state.blend_set(previous_blend)
        gpu.state.viewport_set(*previous)
        running = False
