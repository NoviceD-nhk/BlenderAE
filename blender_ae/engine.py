# SPDX-License-Identifier: GPL-3.0-or-later
"""Scene editing operations. Each UI gesture owns its undo boundary."""

import math
import os

import bmesh
import bpy
from mathutils import Vector

from . import animation, layer_space, materials, model, physics
from .timing import Span, nearest, rate

SHAPES = {
    "RECT": "矩形",
    "ELLIPSE": "椭圆",
    "STAR": "星形",
    "TRIANGLE": "三角形",
    "CUBE": "立方体",
    "SPHERE": "球体",
    "CONE": "圆锥",
    "CYLINDER": "圆柱",
    "TORUS": "圆环",
}
SOUND = {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac", ".opus"}
MOVIES = {".mov", ".mp4", ".avi", ".mkv", ".webm", ".m4v", ".mpeg", ".mpg", ".mxf"}
STILLS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp", ".exr", ".tga", ".hdr"}
EXTS = ";".join(sorted(SOUND | MOVIES | STILLS | {".psd", ".psb", ".c4d"}))


def configure(scene, *, width=1920, height=1080, fps=30, duration=300):
    from . import icc_fx

    scene.bae.scene_profiles = icc_fx.project_compensation()
    scene.bae.version = 1
    scene.bae.native_indexed = True
    scene.frame_start, scene.frame_end = 0, duration - 1
    scene.render.fps, scene.render.fps_base = fps, 1.0
    scene.render.resolution_x, scene.render.resolution_y = width, height
    scene.render.resolution_percentage = 100
    scene.render.engine = "BLENDER_EEVEE"
    # New compositions are usually pixel-aligned cards. EEVEE's wide default
    # reconstruction filter partially clears even a full-size opaque solid.
    scene.render.filter_size = 0.75
    scene.view_settings.view_transform = "Standard"
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.sync_mode = "AUDIO_SYNC"
    scene.render.compositor_device = "GPU"
    scene.render.use_sequencer = False
    if not scene.world:
        scene.world = bpy.data.worlds.new(scene.name + " · 环境")
        scene.world.color = (0.13, 0.13, 0.13)
    scene.frame_set(0)


def new_scene(name="主合成", camera=True, **kwargs):
    scene = bpy.data.scenes.new(name)
    configure(scene, **kwargs)
    if camera:
        create(scene, "CAMERA", "摄像机")
    return scene


def container(scene):
    for c in scene.collection.children:
        if c.get("bae_objects") and not c.get("bae_pass_id") and c.users <= 1:
            return c
    c = bpy.data.collections.new("BA · " + scene.name)
    c["bae_objects"] = True
    scene.collection.children.link(c)
    return c


def add_row(scene, obj, kind, *, managed=True, first=None, duration=None, index=0, select=True):
    p = scene.bae
    p.version = 1
    rows = p.layers
    uid = model.unique()
    r = rows.add()
    r.name, r.obj, r.kind, r.managed = uid, obj, kind, managed
    r.initial_hide = obj.hide_viewport
    r.initial_render_hide = obj.hide_render
    r.initial_lock = obj.hide_select
    r.enabled = not obj.hide_viewport
    r.locked = obj.hide_select
    r.first = scene.frame_start if first is None else first
    r.origin = r.first
    r.end = max(r.first + 1, scene.frame_end + 1) if duration is None else r.first + max(1, duration)
    if managed:
        obj["bae_id"] = uid
        if kind in model.CARDS:
            # Import order is bottom to top even when refresh is batched.
            p["depth_serial"] = p.get("depth_serial", 0) + 1
            r["initial_depth"] = (p["depth_serial"] - 1) * 0.000025
    if index == 0 and kind != "ADJUST":
        # Keep an existing run of top adjustments in place on import.
        index = next((i for i, item in enumerate(rows) if item.kind != "ADJUST"), 0)
    if index < len(rows) - 1:
        rows.move(len(rows) - 1, index)
        r = rows[index]
    if p.scope and kind not in {"GROUP", "SHOT", "SOUND", "ADJUST", "COMP", "FLAT"}:
        from . import sequences
        sequences.join_scope(scene, r)
    if select:
        model.select(scene, r, sync=False)
    return r


def sync_layout(ctx):
    """Reconcile returned native objects in the active composition, by identity."""
    from . import native_groups

    scene = ctx.scene
    p = scene.bae
    if not p.version or scene.get("bae_shot"):
        return False
    objects = set(scene.objects)
    rows = p.layers
    helpers = native_groups.physics_helpers(objects)
    changed = native_groups.reconcile(scene, objects, helpers)
    old = native_groups.members(rows)
    detached = p.detached_objects
    for i in reversed(range(len(detached))):
        if detached[i].obj not in objects or detached[i].obj in old:
            detached.remove(i)
    omitted = {ref.obj for ref in detached}
    additions = [
        o
        for o in scene.objects
        if o not in old
        and o not in helpers
        and o not in omitted
        and not o.library
        and not o.get("bae_proxy")
        and not o.get("bae_helper")
    ]
    missing = [i for i, r in enumerate(rows) if not r.managed and r.obj not in objects]
    if not missing and not additions and not changed:
        return False

    before = [r.name for r in model.picked(scene)]
    active = ctx.view_layer.objects.active
    selected = set(ctx.selected_objects or ())
    for i in reversed(missing):
        r = rows[i]
        if r.obj:
            detach(r)
        for other in rows:
            if other.matte_id == r.name:
                from . import blending

                blending.remove_matte(other, refresh=False)
        rows.remove(i)
    native_groups.add(scene, additions, layout=True)
    chosen = [r.name for r in rows if not r.locked and (
        r.obj in selected or any(part.obj in selected for part in r.native_parts)
    )]
    focused = native_groups.find(rows, active)
    focus = focused.name if focused and focused.name in chosen else None
    model.select_ids(scene, chosen or before, focus=focus, sync=False)
    from . import canvas, timeline

    canvas.key_selection.clear()
    if p.focus:
        timeline.reveal(ctx, p.focus)
    refresh(scene)
    return True


def native_kind(obj):
    return {"CAMERA": "CAMERA", "LIGHT": "LIGHT", "EMPTY": "NULL", "MESH": "MESH", "FONT": "TEXT"}.get(
        obj.type, "OBJECT"
    )


def adopt(scene, objects=None, *, camera=None):
    """Explicit opt-in for native objects. No deletion or replacement of native materials."""
    from . import native_groups

    # Native files may be saved outside their playback range. Normalize the
    # initial playhead before creating full-range layers, otherwise refresh
    # toggles every grouped object off and makes large scenes unresponsive.
    if objects is None and not scene.bae.version:
        frame = max(scene.frame_start, min(scene.frame_current, scene.frame_end))
        if frame != scene.frame_current:
            scene.frame_set(frame)
    scene.bae.version = 1
    rows = scene.bae.layers
    existing = native_groups.members(rows)
    additions = [
        obj for obj in (scene.objects if objects is None else objects)
        if obj not in existing and not obj.library and not obj.get("bae_proxy") and not obj.get("bae_helper")
    ]
    if objects is None:
        scene.bae.native_indexed = True
        helpers = native_groups.physics_helpers(scene.objects)
        additions = [o for o in additions if o not in helpers]
        cameras = native_groups.cameras(scene)
        preferred = camera or scene.camera
        if cameras:
            scene.camera = preferred if preferred in cameras else cameras[0]
            if scene.camera.library or scene.camera.hide_viewport:
                scene.bae.auto_camera = False
            elif scene.camera in additions:
                additions.remove(scene.camera)
                additions.insert(0, scene.camera)
    native_groups.add(scene, additions, group=objects is None)
    if additions and rows:
        model.select(scene, rows[-1], sync=False)
    refresh(scene)


def aspect(scene):
    r = scene.render
    return r.resolution_y * r.pixel_aspect_y / (r.resolution_x * r.pixel_aspect_x)


def flat_mesh(name, w, h, form="RECT"):
    mesh = bpy.data.meshes.new(name)
    if form == "RECT":
        points = [(-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)]
    else:
        n = {"STAR": 10, "ELLIPSE": 96, "TRIANGLE": 3}[form]
        points = []
        for i in range(n):
            r = 0.23 if form == "STAR" and i % 2 else 0.5
            a = math.pi * 0.5 + i * 2 * math.pi / n
            points.append((r * math.cos(a), r * math.sin(a)))
    mesh.from_pydata([(x * w, y * h, 0) for x, y in points], [], [list(range(len(points)))])
    mesh.update()
    uv = mesh.uv_layers.new(name="UVMap")
    for loop in mesh.loops:
        x, y = points[loop.vertex_index]
        uv.uv[loop.index].vector = (x + 0.5, y + 0.5)
    return mesh


def solid_mesh(name, form):
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    if form == "SPHERE":
        bmesh.ops.create_uvsphere(bm, u_segments=48, v_segments=24, radius=1)
    elif form == "CUBE":
        bmesh.ops.create_cube(bm, size=1.8)
    elif form == "TORUS":
        n, m = 64, 20
        verts = []
        for i in range(n):
            a = 2 * math.pi * i / n
            for j in range(m):
                b = 2 * math.pi * j / m
                r = 0.95 + 0.26 * math.cos(b)
                verts.append(bm.verts.new((r * math.cos(a), r * math.sin(a), 0.26 * math.sin(b))))
        for i in range(n):
            for j in range(m):
                bm.faces.new(
                    [
                        verts[(u % n) * m + (v % m)]
                        for u, v in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))
                    ]
                )
    else:
        bmesh.ops.create_cone(
            bm, cap_ends=True, segments=48, radius1=1, radius2=0 if form == "CONE" else 1, depth=2
        )
    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()
    if form in {"SPHERE", "TORUS"}:
        for p in mesh.polygons:
            p.use_smooth = True
    # A stable local projection for procedural effects even on generated geometry.
    uv = mesh.uv_layers.new(name="UVMap")
    for l in mesh.loops:
        v = mesh.vertices[l.vertex_index].co
        uv.uv[l.index].vector = (v.x * 0.4 + 0.5, v.y * 0.4 + 0.5)
    return mesh


def text_data(name, text):
    d = bpy.data.curves.new(name, "FONT")
    d.body = text
    d.align_x, d.align_y = "CENTER", "CENTER"
    d.size = 1.0
    ensure_text_font(d)
    return d


def ensure_text_font(d):
    if d.font and d.font.filepath and d.font.filepath != "<builtin>":
        return
    if any(ord(ch) > 255 for ch in d.body):
        for path in (
            os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts/msyh.ttc"),
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/STHeiti Light.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        ):
            if os.path.isfile(path):
                try:
                    d.font = bpy.data.fonts.load(path, check_existing=True)
                    break
                except RuntimeError:
                    pass


def camera_plane(scene, *, evaluate=True, camera=None):
    """A screen-aligned basis in world space, plus world units per comp unit.

    Legacy/new AE cameras retain their original width-based depth. Native shot
    cameras place newly generated overlays near the front of the frustum so
    existing geometry does not occlude a new 2D layer. No camera parenting:
    later camera animation and native 3D editing retain their normal semantics.
    """
    camera = camera or scene.camera
    if not camera or camera.data.type not in {"PERSP", "ORTHO"}:
        return None
    if evaluate:
        scene.view_layers[0].update()
        if bpy.context.scene == scene:
            camera = camera.evaluated_get(bpy.context.evaluated_depsgraph_get())
    data = camera.data
    frame = data.view_frame(scene=scene)
    width = max(v.x for v in frame) - min(v.x for v in frame)
    if width <= 1e-8:
        return None
    d0 = abs(frame[0].z)
    ideal = scene.bae.width * d0 / width if data.type == "PERSP" else scene.bae.width
    near, far = data.clip_start, data.clip_end
    if not (camera.get("bae_id") or camera.get("bae_helper")):
        ideal = min(ideal, max(near * 3.0, near + 0.02))
    margin = min((far - near) * 0.25, max(near * 0.1, 0.001))
    depth = max(near + margin, min(far - margin, ideal))
    factor = depth / d0 if data.type == "PERSP" else 1.0
    center = Vector(((max(v.x for v in frame) + min(v.x for v in frame)) * factor * 0.5,
                     (max(v.y for v in frame) + min(v.y for v in frame)) * factor * 0.5, -depth))
    rotation = camera.matrix_world.to_quaternion()
    basis = rotation.to_matrix().to_4x4()
    basis.translation = camera.matrix_world.translation + rotation @ center
    return basis, width * factor / scene.bae.width, depth - near


def align_plane(scene, obj, *, first=None):
    camera = scene.camera
    if (first is not None and first != scene.frame_current and not scene.bae.scope
            and scene.bae.get("has_shots")):
        # A timeline drop can land in a gap while the playhead is still in a shot.
        from . import sequences

        for start, end, view in sequences.camera_cuts(scene, sequences.cuts(scene)):
            if start <= first < end:
                camera = view or scene.bae.base_camera
                break
    plane = camera_plane(scene, camera=camera)
    if not plane:
        return
    basis, scale, margin = plane
    obj.location = basis.translation
    obj.rotation_euler = basis.to_euler()
    # Keep the visible scale properties at 100% while preserving the internal
    # composition units used by media dimensions, masks, and layer effects.
    obj.delta_scale = (scale,) * 3
    obj["bae_plane_location"] = tuple(obj.location)
    obj["bae_plane_rotation"] = tuple(obj.rotation_euler)
    obj["bae_plane_normal"] = tuple(basis.to_3x3().col[2])
    obj["bae_plane_scale"] = scale
    obj["bae_plane_margin"] = margin


def layer_offset(obj, offset):
    """Resolve an initial 2D composition-local offset to world coordinates."""
    if "bae_plane_location" not in obj:
        return Vector(offset)
    from mathutils import Euler

    basis = Euler(obj["bae_plane_rotation"], "XYZ").to_matrix()
    return Vector(obj["bae_plane_location"]) + basis @ (Vector(offset) * obj["bae_plane_scale"])


def create(
    scene,
    form,
    name=None,
    *,
    color=(0.28, 0.53, 0.94, 1),
    light_type="AREA",
    size=None,
    text="Blender AE",
    image=None,
    first=None,
    duration=None,
    asset_id="",
    defer_refresh=False,
    align_camera=True,
):
    kind = form
    name = name or SHAPES.get(form, model.LABELS.get(form, ("图层",))[0])
    if form in {"SOLID", "IMAGE", "MOVIE", "PSD", "RECT", "ELLIPSE", "STAR", "TRIANGLE", "ADJUST"}:
        if form in SHAPES:
            kind = "SHAPE"
        w = scene.bae.width
        if size is None:
            size = (2, 2) if kind == "SHAPE" else (w, w * aspect(scene))
        data = flat_mesh(name, *size, form if kind == "SHAPE" else "RECT")
    elif form in SHAPES or form == "GEOMETRY":
        kind = "GEOMETRY" if form == "GEOMETRY" else "MESH"
        data = solid_mesh(name, "CUBE" if form == "GEOMETRY" else form)
    elif form == "LIGHT":
        from . import lighting

        if light_type not in lighting.TYPES:
            raise ValueError("请选择点光、日光、聚光或面光")
        data = bpy.data.lights.new(name, light_type)
        data.energy = lighting.SUN if light_type == "SUN" else lighting.POWER
        if light_type == "AREA":
            data.size = lighting.SIZE
    elif form == "CAMERA":
        data = bpy.data.cameras.new(name)
        data.sensor_fit = "HORIZONTAL"
        data.sensor_width, data.lens = 36, 36
        data.display_size = 0.6
    elif form == "TEXT":
        data = text_data(name, text)
    elif form in physics.FIELDS:
        data = None
        kind = "FIELD"
        if name == "图层":
            name = physics.FIELDS[form]
    elif form in {"NULL", "SOUND", "COMP"}:
        data = None
    else:
        raise ValueError("不支持的图层类型")
    obj = bpy.data.objects.new(name, data)
    if form in SHAPES:
        obj["bae_shape"] = form
    container(scene).objects.link(obj)
    obj.color = color
    if kind == "FIELD":
        physics.field(obj, form)
    if form == "CAMERA":
        obj.location.z = scene.bae.width
        scene.camera = obj
    elif form == "LIGHT":
        obj.location = (-2, 3, 6)
        obj.rotation_euler = (-obj.location).to_track_quat("-Z", "Y").to_euler()
    elif data is None:
        obj.empty_display_type = "PLAIN_AXES"
        obj.empty_display_size = 0.5 if form != "SOUND" else 0.001
    else:
        if data and obj.type == "MESH":
            materials.add_anchor(obj)
        materials.create(obj, image=image, lit=kind in {"MESH", "GEOMETRY"})
        if form in {"SOLID", "IMAGE", "MOVIE", "PSD", "RECT", "ELLIPSE", "STAR", "TRIANGLE", "ADJUST"}:
            obj["bae_size"] = tuple(float(v) for v in size)
        if kind == "GEOMETRY":
            materials.add(obj, "NODES")
        if align_camera and kind in (model.CARDS | {"ADJUST"}):
            align_plane(scene, obj, first=first)
    r = add_row(scene, obj, kind, first=first, duration=duration)
    r.asset_id = asset_id
    if kind == "SOLID" and not asset_id:
        from . import project

        project.remember(r)
    if kind == "ADJUST":
        from . import adjustment

        adjustment.attach(scene, r)
    if kind == "CAMERA" and r.folder:
        owner = scene.bae.layers.get(r.folder)
        if owner and owner.kind == "SHOT":
            obj.location += owner.obj.location
            owner.shot_camera = obj
    if scene.bae.scope and kind in {"MESH", "GEOMETRY", "NULL", "LIGHT"}:
        owner = scene.bae.layers.get(scene.bae.scope)
        if owner and owner.kind == "SHOT":
            obj.location += owner.obj.location
        elif obj.parent:
            obj.location += obj.parent.matrix_world.translation
    if not defer_refresh:
        refresh(scene)
    return r


def sound_strip(scene, r):
    seq = scene.sequence_editor
    strip = seq.strips.get(r.sound) if r.sound and seq else None
    # Older files may contain an empty one-frame placeholder for a silent video.
    if strip and r.kind == "MOVIE" and (not strip.sound or strip.sound.channels == "INVALID"):
        return None
    return strip


def attach_audio(scene, obj, filepath, first):
    seq = scene.sequence_editor_create()
    used = {s.channel for s in seq.strips}
    track = next((i for i in range(1, 129) if i not in used), None)
    if not track:
        raise ValueError("没有空闲音频通道")
    strip = seq.strips.new_sound("BA · " + obj.name, filepath, track, first)
    if not strip.sound or strip.sound.channels == "INVALID":
        silent = strip.sound
        seq.strips.remove(strip)
        if silent and not silent.users:
            bpy.data.sounds.remove(silent)
        raise ValueError("素材没有可读取的音轨")
    from . import levels

    levels.ensure(obj)
    strip.show_waveform = True
    # Match layer time. Pitch correction inserts a moving transient delay.
    strip.pitch_correction = False
    return strip


def load(scene, path, first=None):
    filepath = os.path.abspath(bpy.path.abspath(os.fspath(path)))
    if not os.path.isfile(filepath):
        raise ValueError("素材不存在 " + filepath)
    name = os.path.basename(filepath)
    suffix = os.path.splitext(name)[1].lower()
    first = scene.frame_current if first is None else first
    if suffix == ".c4d":
        from . import cineware

        return cineware.load(scene, filepath, first)
    if suffix in {".psd", ".psb"}:
        from .psd import import_psd

        return import_psd(scene, filepath, first)
    if suffix in SOUND:
        r = create(scene, "SOUND", name, color=(1, 1, 1, 1), first=first)
        try:
            strip = attach_audio(scene, r.obj, filepath, first)
        except Exception:
            delete(scene, r)
            raise
        r.sound = strip.name
        r.media_length = strip.content_duration
        r.end = first + strip.content_duration
    elif suffix in STILLS | MOVIES:
        if suffix == ".exr":
            from . import exr

            img = exr.load(filepath)
        else:
            img = bpy.data.images.load(filepath, check_existing=True)
        w, h = img.size
        if not w or not h:
            raise ValueError("无法解码 " + name)
        kind = "MOVIE" if suffix in MOVIES or img.source == "MOVIE" else "IMAGE"
        fps = rate(scene)
        if kind == "MOVIE":
            # Blender's Image does not report the source fps. Read clip metadata once.
            clip = bpy.data.movieclips.load(filepath, check_existing=False)
            fps, frames = clip.fps or rate(scene), clip.frame_duration
            bpy.data.movieclips.remove(clip)
        scale = scene.bae.width / scene.render.resolution_x
        r = create(
            scene, kind, name, size=(w * scale, h * scale), color=(1, 1, 1, 1), image=img, first=first
        )
        if kind == "MOVIE":
            r.media_fps = fps
            r.media_length = frames * rate(scene) / fps
            r.end = first + max(1, math.ceil(r.media_length - 1e-5))
            try:
                strip = attach_audio(scene, r.obj, filepath, first)
                r.sound = strip.name
            except (ValueError, RuntimeError):
                pass  # A movie without an audio stream is valid.
    else:
        raise ValueError("不支持该素材类型")
    r.path = filepath
    from . import project

    project.remember(r)
    update_media(scene, r)
    refresh(scene)
    return r


def update_media(scene, row):
    strip = sound_strip(scene, row)
    if strip:
        from . import audio_time

        if not audio_time.sync(strip, [(scene, row)]):
            offset = nearest(row.origin)
            keys = strip.retiming_keys
            keys.reset()
            strip.content_start = offset
            strip.left_handle = offset
            strip.right_handle = offset + max(1, strip.content_duration)
            if abs(row.stretch - 100) > 0.001 and strip.content_duration > 1:
                duration = max(1, nearest(strip.content_duration * row.stretch / 100))
                keys.add(timeline_frame=offset)
                if len(keys) >= 2:
                    keys[-1].timeline_frame = offset + duration
            strip.right_handle = min(row.end, offset + strip.content_duration)
            strip.left_handle = min(row.first, strip.right_handle - 1)
        from . import levels

        levels.bind(strip, row, row.obj)
    if row.kind != "MOVIE" or not row.obj:
        if row.obj and row.frame_mix:
            from . import frame_mix

            frame_mix.sync(row)
        return
    t = materials.tree_for(row.obj)
    node = t.nodes.get("BA.Image") if t else None
    if not node:
        return
    u = node.image_user
    u.use_auto_refresh = True
    u.use_cyclic = True
    u.frame_start = 0
    u.frame_duration = max(1, nearest(row.media_length * row.media_fps / rate(scene)))
    fc = u.driver_add("frame_offset")
    d = fc.driver
    if row.remap:
        bind(d, row.obj, '["bae_seconds"]', "src")
        value = f"src*{row.media_fps:.10g}"
    else:
        clear_variables(d)
        value = f"(frame-({row.origin:.10g}))*{row.media_fps / rate(scene) * 100 / row.stretch:.10g}"
    node["bae_media_clock"] = value
    node["bae_media_fps"] = row.media_fps
    # Blender wraps the scene frame to frame_duration *before* applying frame_offset.
    d.expression = (
        f"max(0,min({u.frame_duration - 1},floor({value}+0.00001)))-(floor(frame)%{u.frame_duration})"
    )
    from . import sampling

    sampling.refresh_image(node)
    from . import temporal

    temporal.refresh(row.obj, scene)
    if row.frame_mix:
        from . import frame_mix

        frame_mix.sync(row)


def clear_variables(driver):
    for v in list(driver.variables):
        driver.variables.remove(v)


def bind(driver, obj, path, name):
    clear_variables(driver)
    v = driver.variables.new()
    v.name = name
    v.type = "SINGLE_PROP"
    v.targets[0].id = obj
    v.targets[0].data_path = path


def driver_for(obj, attr):
    data = obj.animation_data
    return data.drivers.find(attr) if data else None


def set_range(row, enabled, solos=None):
    obj = row.obj
    if not obj:
        return
    if row.native_parts:
        from . import native_groups

        native_groups.visibility(row, enabled and row.first <= row.id_data.frame_current < row.end)
    if row.is_matte:
        enabled = not (row.kind == "COMP" and not row.stage and row.obj.type == "MESH")
    if row.kind == "ADJUST":
        enabled = enabled and bool(obj.get("bae_mask_pass"))
    span = Span.read(row)
    start, end = span.first, span.end
    if row.folder or row.collection:
        from . import sequences
        if solos is None:
            solos = {r.folder for r in row.id_data.bae.layers if r.solo and r.kind != "CAMERA"}
            enabled = row.enabled
        enabled, start, end = sequences.effective(row, enabled, solos)
    # Blender resolves camera markers before evaluating visibility drivers.
    # A camera hidden on the preceding frame would miss its cut in playback.
    if (row.kind == "CAMERA" and row.id_data.bae.get("has_shots")
            and (row.folder or obj == row.id_data.bae.base_camera or any(r.shot_camera == obj for r in row.id_data.bae.layers))):
        enabled = True
        start, end = row.id_data.frame_start, row.id_data.frame_end + 1
    # Merely returning from Layout must not overwrite separate native viewport
    # and render visibility, nor create an action or a driver on the object.
    if (
        not row.managed
        and not row.vis_channels
        and enabled == (not row.initial_hide)
        and start <= row.id_data.frame_start
        and end > row.id_data.frame_end
    ):
        if obj.hide_select != row.locked:
            obj.hide_select = row.locked
        return
    expr = f"frame < {start} or frame >= {end}" if enabled else "True"
    for key, code in (("hide_render", "R"), ("hide_viewport", "V")):
        d = driver_for(obj, key)
        if code not in row.vis_channels:
            b = animation.bag(obj)
            if d or (b and b.fcurves.find(key)):
                continue
            row.vis_channels += code
        if not d:
            d = obj.driver_add(key)
        if d.driver.expression != expr:
            d.driver.expression = expr
            obj.update_tag()
    if obj.hide_select != row.locked:
        obj.hide_select = row.locked
    if row.kind == "INSTANCE":
        from . import instances
        instances.sync(row.id_data, row)


def refresh(scene):
    from . import blending

    blending.sync_mattes(scene)
    rows = scene.bae.layers
    from . import sequences
    sequences.sync_cuts(scene)
    solos = {r.folder for r in rows if r.solo and r.kind != "CAMERA"}
    solo = "" in solos
    for i, r in enumerate(rows):
        if not r.obj:
            continue
        enabled = r.enabled and (bool(r.folder) or not solo or r.solo or r.kind == "CAMERA")
        if r.kind == "ADJUST":
            from . import adjustment

            adjustment.update(scene, r, enabled)
        set_range(r, enabled and not (r.kind == "COMP" and not r.stage and r.obj.type == "MESH"), solos)
        if r.source:
            from . import compositions

            compositions.retime(scene, r, timing=False)
        # Allocate a depth once. Reordering the timeline must not move existing objects.
        if r.managed and r.kind in model.CARDS and "initial_depth" in r and "bae_depth" not in r.obj:
            z = r.get("initial_depth", 0.0)
            r.obj["bae_depth"] = z
            if "bae_plane_normal" in r.obj:
                # In a rotated shot, stacking moves along the camera normal,
                # not global Z (which can be edge-on to the camera).
                z = min(z, r.obj.get("bae_plane_margin", 1.0) * 0.25)
                delta = Vector(r.obj["bae_plane_normal"]) * z
                if r.obj.parent:
                    parent = r.obj.parent.matrix_world @ r.obj.matrix_parent_inverse
                    delta = parent.to_3x3().inverted_safe() @ delta
                if (r.obj.delta_location - delta).length > 1e-8:
                    r.obj.delta_location = delta
            elif abs(r.obj.delta_location.z - z) > 1e-8:
                r.obj.delta_location.z = z
        strip = sound_strip(scene, r)
        if strip:
            from . import levels

            strip.mute = not levels.enabled(r) or (solo and not r.solo)
    switch_camera(scene)
    from . import markers

    markers.refresh(scene)
    from . import layer_stack

    layer_stack.sync(scene)


def switch_camera(scene):
    select_camera(scene)
    if not scene.render.film_transparent:
        from . import layer_stack

        layer_stack.follow_camera(scene)
    if any(r.kind == "MOVIE" and r.obj and r.obj.get("bae_follow") for r in scene.bae.layers):
        from . import camera_solve

        camera_solve.sync(scene)


def select_camera(scene):
    if not scene.bae.auto_camera:
        return
    for r in scene.bae.layers:
        if not r.obj or not r.enabled or not r.first <= scene.frame_current < r.end:
            continue
        camera = r.obj if r.kind == "CAMERA" else None
        if r.kind == "COMP" and r.source and r.obj.get("bae_cine_camera"):
            from . import cineware

            camera = cineware.camera(scene, r)
        if camera:
            if scene.camera != camera:
                scene.camera = camera
            return
    if scene.bae.is_source:
        neutral = next((o for o in scene.objects if o.type == "CAMERA" and o.get("bae_helper")), None)
        if neutral and scene.camera != neutral:
            scene.camera = neutral


def change_span(scene, row, new, *, snapshot=None):
    old = Span.read(row)
    if new == old:
        return
    if row.collection:
        from . import sequences
        return sequences.retime(scene, row, old, new, snapshot=snapshot)
    scale = new.stretch / old.stretch
    delta = new.origin - old.origin
    if scale != 1 or abs(delta) > 1e-6:
        # Compose translation with retiming, even when the layer was trimmed
        # or a settings dialog changes its start and stretch in one operation.
        animation.transform_keys(row.obj, old.origin, scale, delta)
    new.store(row)
    from . import markers

    markers.refresh(scene)
    if row.source:
        from . import compositions

        compositions.retime(scene, row)
    if row.sound or row.kind == "MOVIE":
        update_media(scene, row)
    enabled = row.enabled and (
        row.solo or row.kind == "CAMERA" or not any(r.solo and r.kind != "CAMERA" for r in scene.bae.layers)
    )
    if row.kind == "ADJUST":
        from . import adjustment

        adjustment.update(scene, row, enabled)
    set_range(row, enabled and not (row.kind == "COMP" and not row.stage and row.obj.type == "MESH"))


def copy_object(src):
    clone = src.copy()
    animation.isolate(clone)
    if src.get("bae_2d_transform"):
        layer_space.clone_transform(clone)
    if src.data:
        clone.data = src.data.copy()
        animation.isolate(clone.data)
        if getattr(clone.data, "shape_keys", None):
            animation.isolate(clone.data.shape_keys)
    for slot in clone.material_slots:
        mat = slot.material
        if mat:
            m = mat.copy()
            slot.material = m
            animation.isolate(m)
            t = m.node_tree
            if t:
                animation.isolate(t)
                if src.get("bae_exr_sequence") and (pic := t.nodes.get("BA.Image")) and pic.image:
                    pic.image = pic.image.copy()
                    pic.image["bae_exr_path"] = ""
                for n in t.nodes:
                    if (
                        n.get("bae_fx")
                        or n.name in {"BA.Mask", "BA.Flat", "BA.Matte", "BA.FrameMix", "BA.Edges"}
                    ) and n.node_tree:
                        if n.name == "BA.Edges":
                            n.node_tree = n.node_tree.copy()
                        elif n.name == "BA.FrameMix":
                            from . import frame_mix

                            n.node_tree = frame_mix.copy(n.node_tree)
                        elif n.name == "BA.Flat":
                            from . import flat

                            n.node_tree = flat.copy_clock(n.node_tree)
                            animation.isolate(n.node_tree)
                        else:
                            n.node_tree = materials.clone_graph(n.node_tree)
    for m in clone.modifiers:
        if (
            m.type == "NODES"
            and m.node_group
            and not (m.node_group.get("bae_anchor") or m.node_group.get("bae_coord_pass"))
        ):
            m.node_group = m.node_group.copy()
            animation.isolate(m.node_group)
            if n := m.node_group.nodes.get("BA.TrackMaterial"):
                n.inputs["Material"].default_value = clone.active_material
            if n := m.node_group.nodes.get("BA.TrimMaterial"):
                n.inputs["Material"].default_value = clone.active_material
            if m.node_group.nodes.get("BA.WarpPoints"):
                from . import warp

                warp.copy_points(m.node_group)
    if clone.active_material and clone.active_material.get("bae") and not src.get("bae_adjust_tree"):
        if clone.get("bae_sim"):
            from . import simgeo

            simgeo.sync_material(clone)
        if clone.active_material.node_tree.nodes.get("BA.ArtSource"):
            from . import vector_art

            vector_art.sync_material(clone)
        if clone.type == "FONT":
            from . import text_motion

            text_motion.sync(clone, drivers=True)
        stack = materials.effects(clone)
        if any(n.node_tree.get("bae_filter") or n.get("bae_mask_refs") for n in stack):
            materials.rewire(clone, stack)
    if src.get("bae_controllers") and not src.get("bae_adjust_tree"):
        from . import expressions

        expressions.retarget(src, clone)
    return clone


def layer_state(row):
    if row.collection or row.instance_group:
        raise ValueError("请进入集合复制成员，集合控制器不能单独复制或分割")
    if row.locked or not row.obj:
        raise ValueError("图层已锁定或源物体已移除")
    if row.native_parts:
        raise ValueError("请在布局中复制完整的原生模型，组合层不能单独复制或分割")
    fields = (
        "kind",
        "label",
        "strip_color",
        "path",
        "media_length",
        "media_fps",
        "first",
        "end",
        "origin",
        "stretch",
        "enabled",
        "audio_switch",
        "frame_mix",
        "motion_blur",
        "is_2d",
        "solo",
        "scale_linked",
        "expanded",
        "vis_channels",
        "remap",
        "original_layer_id",
        "asset_id",
        "blend",
        "clipping",
        "preserve_alpha",
        "matte_id",
        "matte_mode",
    )
    return {k: getattr(row, k) for k in fields}


def insert_copy(scene, clone, index, fields, source=None):
    container(scene).objects.link(clone)
    if clone.rigid_body and scene.rigidbody_world and scene.rigidbody_world.collection:
        rigid_objects = scene.rigidbody_world.collection.objects
        if clone.name not in rigid_objects:
            rigid_objects.link(clone)
    copy = add_row(scene, clone, fields["kind"], index=index)
    copy.source = source
    for name, value in fields.items():
        setattr(copy, name, value)
    return copy


def duplicate(scene, row, cut=None):
    record = layer_state(row)
    if cut is not None and not row.first < cut < row.end:
        raise ValueError("请将播放头放在图层内部")
    rows = scene.bae.layers
    uid, index = row.name, rows.find(row.name)
    with_sound = bool(sound_strip(scene, row))
    clone = copy_object(row.obj)
    copy = insert_copy(scene, clone, index, record, row.source)
    if copy.kind == "ADJUST":
        from . import adjustment

        adjustment.attach(scene, copy, adjustment.tree(rows[uid].obj))
    if with_sound:
        try:
            from . import audiofx

            sound = sound_strip(scene, rows[uid]).sound
            copy.sound = audiofx.attach(scene, clone, sound, nearest(copy.origin)).name
        except Exception:
            delete(scene, copy)
            raise
    if cut is not None:
        rows[uid].end, copy.first = cut, cut
        update_media(scene, rows[uid])
    update_media(scene, copy)
    if copy.kind == "FLAT":
        from . import flat, projected

        if rows[uid].stage:
            projected.build(scene, copy)
        else:
            flat.retime(scene, copy)
    refresh(scene)
    return copy


def detach(row):
    obj = row.obj
    if obj:
        for attr, code, value in [
            ("hide_viewport", "V", row.initial_hide),
            ("hide_render", "R", row.initial_render_hide),
        ]:
            if code in row.vis_channels:
                obj.driver_remove(attr)
                setattr(obj, attr, value)
        obj.hide_select = row.initial_lock


def can_delete_layout_object(row):
    # Removing an object datablock unlinks it everywhere. Recheck scene users at deletion.
    obj = row.obj
    if row.layout_added and row.native_parts:
        from . import native_groups

        return native_groups.can_remove(row)
    return row.layout_added and obj is not None and not obj.library and layer_space.users(obj) == (row.id_data,)


def delete(scene, row):
    if row.folder and any(r.get("source_group") for r in scene.bae.layers):
        from . import sequences
        sources = {r.get("source_group") for r in scene.bae.layers}
        if any(g.name in sources for g in sequences.ancestors(scene.bae, row)):
            raise ValueError("源集合仍有关联副本，请先移除副本再删除成员")
    if row.instance_group and not row.locked:
        from . import instances
        instances.remove(row)
    if row.collection:
        from . import sequences
        sequences.dissolve(scene, row)
        return
    if row.obj and row.kind == "CAMERA" and any(r.shot_camera == row.obj for r in scene.bae.layers):
        raise ValueError("该摄像机正被镜头引用，请先解除镜头")
    if row.locked:
        raise ValueError("请先解锁图层")
    from . import expressions

    expressions.removing(scene, row)
    from . import references

    references.removing(scene, row)
    p = scene.bae
    i = p.layers.find(row.name)
    strip = sound_strip(scene, row)
    if strip:
        from . import audiofx

        old = strip.sound
        strip.driver_remove("volume")
        scene.sequence_editor.strips.remove(strip)
        audiofx.drop(old)
    obj = row.obj
    if obj and row.is_2d:
        layer_space.switch(scene, row, False)
    if obj and obj.get(layer_space.CONTROL):
        layer_space.release_transform(obj)
    remove_layout = can_delete_layout_object(row)
    owned = row.managed or remove_layout
    if row.kind == "CAMERA" and obj and obj.get("bae_tracked_source"):
        from . import camera_solve

        camera_solve.sync(scene, removed=obj)
    if owned and obj and obj.rigid_body and bpy.context.scene == scene:
        physics.rigid(obj, "REMOVE")
    if row.kind == "ADJUST":
        from . import adjustment

        adjustment.remove(scene, row)
    for other in p.layers:
        if other.matte_id == row.name:
            from . import blending

            blending.remove_matte(other, refresh=False)
    if row.kind in {"COMP", "FLAT"} and not row.native_parts:
        from . import compositions

        if row.stage:
            from . import projected

            projected.release(scene, row)
        compositions.remove_proxies(scene, row.name)
    if row.native_parts:
        from . import native_groups

        native_groups.release(row, remove_layout)
    elif obj and not owned and not any(ref.obj == obj for ref in p.detached_objects):
        p.detached_objects.add().obj = obj
    detach(row)
    p.layers.remove(i)
    if owned and obj:
        collections = list(obj.users_collection)
        if remove_layout or (
            len(collections) == 1 and collections[0].get("bae_objects") and len(layer_space.users(obj)) == 1
        ):
            from . import warp

            warps = [
                m.node_group
                for m in obj.modifiers
                if m.type == "NODES" and m.node_group and m.node_group.nodes.get("BA.WarpPoints")
            ]
            bpy.data.objects.remove(obj, do_unlink=True)
            for tree in warps:
                if not tree.users:
                    helper = warp.data_object(tree)
                    bpy.data.node_groups.remove(tree)
                    warp.release(helper)
        else:
            for c in collections:
                if c in list(scene.collection.children) and c.get("bae_objects") and c.users == 1:
                    c.objects.unlink(obj)
    model.select(scene, None, sync=False)
    refresh(scene)


def validate_parent(row, parent):
    if not row.obj or row.locked:
        raise ValueError("目标图层不可用")
    obj = row.obj
    if parent and (not parent.obj or parent.kind == "SOUND"):
        raise ValueError("父级物体不可用")
    target = parent.obj if parent else None
    t = target
    while t:
        if t == obj:
            raise ValueError("父级关系不能形成循环")
        t = t.parent
    return obj, target


def set_parent(row, parent):
    obj, target = validate_parent(row, parent)
    if obj.parent == target:
        return
    # Preserve local animation channels. Assigning matrix_world after setting
    # a new parent would be undone by the next evaluation of an animated axis.
    from mathutils import Matrix

    space = Matrix.Identity(4)
    if obj.parent:
        if obj.parent_type == "OBJECT":
            space = obj.parent.matrix_world @ obj.matrix_parent_inverse
        else:
            space = obj.matrix_world @ obj.matrix_basis.inverted_safe()
    world = obj.matrix_world.copy()
    obj.parent = target
    obj.parent_type = "OBJECT"
    if target:
        obj.matrix_parent_inverse = target.matrix_world.inverted_safe() @ space
    else:
        obj.matrix_parent_inverse.identity()
        if obj.animation_data and space.to_3x3().is_identity:
            # The shot may be many metres from the world origin. Keep its
            # translation when the next frame evaluates all three XYZ curves.
            obj.delta_location += space.translation
        else:
            obj.matrix_world = world
    obj.update_tag()


def can_remap(row):
    if row.native_parts:
        return False
    return row.kind in {"COMP", "MOVIE", "FLAT", "SOUND", "INSTANCE"} or bool(
        row.obj and row.obj.get("bae_exr_sequence")
    )


def remap(scene, row):
    if not can_remap(row):
        raise ValueError("普通物体请先预合成")
    o = row.obj
    if row.remap:
        animation.channels(row)["M"].disable()
        row.remap = False
        row.expanded = row.expanded.replace("M", "")
    else:
        row.remap = True
        o["bae_seconds"] = 0.0
        ch = animation.channels(row)["M"]
        span = Span.read(row)
        shift = 1 if row.stretch < 0 else 0
        for f in (row.first - shift, row.end - shift):
            ch.set(0, span.source(f) / rate(scene))
            ch.insert(f)
        row.expanded = "M"
    update_media(scene, row)
    refresh(scene)
    if row.source:
        from . import compositions

        compositions.retime(scene, row)
