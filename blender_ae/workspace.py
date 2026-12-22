# SPDX-License-Identifier: GPL-3.0-or-later
"""A dedicated duplicate of the workspace. Never edit the source layout or user prefs."""

import traceback

import bpy

from . import model

TAG = "bae_workspace_v1"
_build = None
_ready = False
_node = None
_starting = False
_callbacks = set()
revision = 0


def here(ctx):
    return bool(
        ctx.workspace and ctx.workspace.get(TAG) and ctx.scene and ctx.scene.bae.version and not _starting
    )


def redraw(ctx=None):
    global revision
    revision += 1
    ctx = ctx or bpy.context
    if ctx.screen:
        from . import gizmo

        ae = here(ctx)
        for area in ctx.screen.areas:
            if ae and area.type == "VIEW_3D":
                gizmo.configure(ctx, area)
            if area.type in {"DOPESHEET_EDITOR", "IMAGE_EDITOR", "VIEW_3D", "NODE_EDITOR"}:
                area.tag_redraw()


def region(area):
    return next((r for r in area.regions if r.type == "WINDOW"), None)


def later(func, seconds=0.04):
    def execute():
        _callbacks.discard(execute)
        try:
            func()
        except Exception:
            traceback.print_exc()

    _callbacks.add(execute)
    bpy.app.timers.register(execute, first_interval=seconds)


def role(area):
    if area.type == "IMAGE_EDITOR":
        # Blender suppresses navigation gizmos in fullscreen. Motion's unique
        # repeat+pin signature must survive that temporary display change.
        if area.spaces.active.show_repeat and area.spaces.active.use_image_pin:
            return "MOTION"
        if not area.spaces.active.show_repeat and not area.spaces.active.show_gizmo_navigate:
            return "FOOTAGE"
        if area.spaces.active.show_repeat and not area.spaces.active.show_gizmo_navigate:
            return "TOOLS"
        if area.spaces.active.show_repeat:
            return "MOTION" if area.spaces.active.use_image_pin else "TIME"
        return "LEFT" if area.spaces.active.use_image_pin else "RIGHT"
    return ""


def editor(area, value):
    area.type = "IMAGE_EDITOR"
    sp = area.spaces.active
    sp.use_image_pin = value in {"LEFT", "MOTION"}
    # Empty image editors have no built-in playback head above POST_PIXEL. A saved
    # per-space switch identifies the time panel even in a maximized area.
    sp.show_repeat = value in {"TIME", "MOTION", "TOOLS"}
    sp.show_gizmo_navigate = value != "TOOLS"
    sp.overlay.show_overlays = False
    sp.show_gizmo = False
    sp.show_region_ui = False
    sp.show_region_toolbar = False
    sp.show_region_header = False


def view(area, camera=True):
    area.type = "VIEW_3D"
    sp = area.spaces.active
    sp.show_region_toolbar = False
    sp.show_region_ui = False
    sp.show_region_tool_header = False
    sp.show_region_header = False
    sp.overlay.show_overlays = False
    sp.show_gizmo = False
    # Cold opening a huge native Cycles scene should load the editing layout
    # before allocating/compiling its expensive rendered preview.
    scene = bpy.context.scene
    heavy = scene.render.engine == "CYCLES" and len(scene.objects) > 10000
    sp.shading.type = "SOLID" if heavy else "RENDERED"
    sp.shading.use_scene_world_render = True
    sp.shading.use_scene_lights_render = True
    sp.shading.use_compositor = "CAMERA"
    sp.lock_camera = False
    sp.use_local_camera = False
    if camera and bpy.context.scene.camera:
        sp.region_3d.view_perspective = "CAMERA"
        fit_camera(area, bpy.context.scene)


def fit_camera(area, scene):
    """Keep a small matte at the sides and clear the composition header and footer."""
    from math import sqrt

    from .engine import aspect

    reg = region(area)
    w, h = (reg.width, reg.height) if reg and reg.height > 50 else (area.width, area.height)
    ui = bpy.context.preferences.system.ui_scale
    ratio = aspect(scene)
    target = max(1, min(w - 6 * ui, (h - 76 * ui) / ratio))
    factor = target * max(1, ratio) / max(1, w, h)
    area.spaces.active.region_3d.view_camera_zoom = 50 * (2 * sqrt(factor) - sqrt(2))
    area.spaces.active.region_3d.view_camera_offset = (0, 6.25 * ui / max(1, h * factor))


def build_layout(win, previous):
    global _ready, _starting
    for _ in range(30):
        if win.workspace != previous:
            break
        yield 0.05
    if win.workspace == previous:
        raise RuntimeError("工作区复制失败，原布局保持不变")
    ws = win.workspace
    ws.name = "Blender AE"
    ws.use_pin_scene = False
    screen = win.screen
    areas = screen.areas

    # Make sure that area operators only ever target our newly created screen.
    def safe():
        if win.screen != screen or win.workspace != ws:
            raise RuntimeError("已退出工作区，停止调整布局")

    def operate(a, op, **kw):
        safe()
        with bpy.context.temp_override(window=win, area=a, region=region(a)):
            if "FINISHED" not in op(**kw):
                raise RuntimeError(f"无法调整 {a.type} 区域")

    # Split a single viewport at the desired ratio. area_move.poll() depends
    # on the current window event and can fail on a normal Explorer launch
    # before the mouse has entered the new window. Keep the original layout
    # intact and perform all splits on our duplicate.
    while len(areas) > 1:
        safe()
        candidates = sorted(
            areas, key=lambda a: (a.type == "VIEW_3D", a.type == "DOPESHEET_EDITOR", a.width * a.height)
        )
        before = len(areas)
        for a in candidates:
            try:
                operate(a, bpy.ops.screen.area_close)
                break
            except RuntimeError:
                continue
        yield 0.045
        if len(areas) >= before:
            raise RuntimeError("请从布局工作区打开 Blender AE")
    if len(areas) == 1:
        safe()
        areas[0].type = "VIEW_3D"
        operate(areas[0], bpy.ops.screen.area_split, direction="HORIZONTAL", factor=0.38)
        yield 0.05
    safe()
    bottom, top = sorted(areas, key=lambda a: a.y)
    editor(bottom, "TIME")
    top.type = "VIEW_3D"
    yield 0.05
    safe()
    strip = None

    def panels():
        return [a for a in areas if a != bottom and a != strip]

    def central():
        return max(panels(), key=lambda a: a.width)

    w = top.width
    unit = bpy.context.preferences.system.ui_scale
    if top.height / unit > 215:
        operate(
            top,
            bpy.ops.screen.area_split,
            direction="HORIZONTAL",
            factor=1.0 - max(22.0, 23.0 * unit) / top.height,
        )
        yield 0.055
        safe()
        strip = max(areas, key=lambda a: a.y)
        editor(strip, "TOOLS")
        yield 0.04
        safe()
    wide = w / unit >= 1320
    factor = min(0.24, max(0.185, 206 * unit / max(1, w)))
    reserve = 0.194 if wide else 0
    operate(central(), bpy.ops.screen.area_split, direction="VERTICAL", factor=factor)
    yield 0.05
    operate(
        central(),
        bpy.ops.screen.area_split,
        direction="VERTICAL",
        factor=1 - (factor + reserve) / (1 - factor),
    )
    yield 0.06
    if wide:
        operate(
            max(areas, key=lambda a: a.x),
            bpy.ops.screen.area_split,
            direction="VERTICAL",
            factor=reserve / (factor + reserve),
        )
        yield 0.06
    safe()
    left, center, *motion, right = sorted(panels(), key=lambda a: a.x)
    if motion:
        editor(motion[0], "MOTION")
    editor(left, "LEFT")
    editor(right, "RIGHT")
    view(center)
    yield 0.06
    safe()
    fit_camera(center, win.scene)
    ws[TAG] = True
    _starting = False
    _ready = True
    model.sync_view(win.scene)
    redraw()


def startup_error(exc):
    """Blender timer exceptions otherwise only appear in the system console."""
    traceback.print_exception(exc)
    ctx = bpy.context
    if bpy.app.background or not ctx.window or not ctx.screen:
        return
    detail = " ".join(str(exc).split()) or type(exc).__name__

    def message(menu, context):
        menu.layout.label(text=detail[:105])
        if context.scene and context.scene.bae.version:
            menu.layout.operator("bae.start", text="重新打开 Blender AE", icon="FILE_REFRESH")
        else:
            menu.layout.label(text="请检查工程文件，或从顶栏打开 Blender AE")

    ctx.window_manager.popup_menu(message, title="Blender AE 启动未完成", icon="ERROR")


def step():
    global _build, _starting
    try:
        return next(_build)
    except StopIteration:
        pass
    except Exception as exc:
        startup_error(exc)
    _build = None
    _starting = False
    return None


def start(ctx):
    global _ready, _build, _starting
    if _starting:
        return
    from . import live_mix, project

    project.migrate()
    live_mix.prepare(ctx)
    ws = next((w for w in bpy.data.workspaces if w.get(TAG)), None)
    if ws:
        if ctx.window.workspace != ws:
            ctx.window.workspace = ws
        _ready = True
        later(restore_view)
        return
    prev = ctx.window.workspace
    if ctx.screen.show_fullscreen:
        raise ValueError("请先退出区域最大化")
    if "FINISHED" not in bpy.ops.workspace.duplicate():
        raise RuntimeError("无法复制当前工作区")
    _ready = False
    _starting = True
    _build = build_layout(ctx.window, prev)
    bpy.app.timers.register(step, first_interval=0.1)


def restore_view():
    global _ready
    # Blender restores saved rendered areas in solid shading. Only change
    # the dedicated composition viewport, never a native modeling workspace.
    ctx = bpy.context
    if not ctx.window or not ctx.screen or not here(ctx):
        return
    from . import live_mix

    live_mix.prepare(ctx)
    _ready = True
    for area in ctx.screen.areas:
        if area.type != "VIEW_3D":
            continue
        sp = area.spaces.active
        if sp.region_3d.view_perspective == "CAMERA" and not sp.overlay.show_overlays:
            view(area)
    redraw(ctx)


def composition_area(ctx):
    """Use the viewport under the cursor, or the actual composition from a dock."""
    if ctx.area and ctx.area.type == "VIEW_3D":
        return ctx.area
    if not ctx.screen:
        return None
    return max((a for a in ctx.screen.areas if a.type == "VIEW_3D"),
               key=lambda a: a.width*a.height, default=None)


def camera_active(ctx):
    area = composition_area(ctx)
    return bool(area and area.spaces.active.region_3d.view_perspective == "CAMERA")


def toggle_camera(ctx):
    """Use Blender's own camera toggle, preserving the previous free view."""
    if not here(ctx):
        return
    area = composition_area(ctx)
    if not area or not region(area):
        raise ValueError("请先打开合成预览")
    if not ctx.scene.camera:
        raise ValueError("当前合成没有摄像机")
    sp = area.spaces.active
    sp.use_local_camera = False
    reg = region(area)
    with ctx.temp_override(area=area, region=reg):
        if not bpy.ops.view3d.view_camera.poll():
            raise ValueError("当前无法切换摄像机视角")
        result = bpy.ops.view3d.view_camera()
        if "FINISHED" not in result:
            raise ValueError("摄像机视角切换未完成")
    # Not a scene/transform edit. The native operation remembers angle, pan,
    # zoom and the previous perspective/orthographic state.
    redraw(ctx)


def camera_zoom(ctx, percent):
    """Set the native camera viewport magnification without moving the camera."""
    from math import sqrt
    from bpy_extras.view3d_utils import location_3d_to_region_2d

    area = composition_area(ctx)
    reg = region(area) if area else None
    cam = ctx.scene.camera
    if not area or not reg or not cam or not camera_active(ctx):
        raise ValueError("请先切换到摄像机视图")
    rv = area.spaces.active.region_3d
    if percent <= 0:
        fit_camera(area, ctx.scene)
    else:
        world = cam.matrix_world.normalized()
        points = [location_3d_to_region_2d(reg, rv, world @ v)
                  for v in cam.data.view_frame(scene=ctx.scene)]
        if any(point is None for point in points):
            raise ValueError("当前无法计算摄像机画面尺寸")
        width = max(point.x for point in points) - min(point.x for point in points)
        if width <= 0:
            raise ValueError("摄像机画面不可见")
        wanted = ctx.scene.render.resolution_x * percent / 100
        zoom = 50 * ((sqrt(2) + rv.view_camera_zoom / 50) * sqrt(wanted / width) - sqrt(2))
        prop = rv.bl_rna.properties["view_camera_zoom"]
        rv.view_camera_zoom = min(prop.hard_max, max(prop.hard_min, zoom))
    area.tag_redraw()


def refresh_camera(ctx):
    if not here(ctx):
        return
    for a in ctx.screen.areas:
        if a.type == "VIEW_3D" and ctx.scene.camera:
            a.spaces.active.use_local_camera = False
            a.spaces.active.region_3d.view_perspective = "CAMERA"
            a.spaces.active.region_3d.view_camera_offset = (0, 0)
            fit_camera(a, ctx.scene)
    redraw(ctx)


def node_area(ctx):
    return next((a for a in ctx.screen.areas if a.type == "NODE_EDITOR"), None)


def show_nodes(ctx, tree, obj=None):
    global _node
    from . import footage

    footage.close(ctx)
    a = node_area(ctx) or next((a for a in ctx.screen.areas if a.type == "VIEW_3D"), None)
    if not a:
        raise ValueError("请先退出面板最大化")
    if obj:
        ctx.view_layer.objects.active = obj
    a.type = "NODE_EDITOR"
    a.ui_type = tree.bl_idname
    sp = a.spaces.active
    sp.show_region_ui = False
    sp.show_region_toolbar = False
    sp.show_region_header = True
    sp.pin = True
    sp.path.start(tree)
    from . import node_controls

    node_controls.entering(tree)
    _node = tree.name
    # Keep a working camera preview at the left while editing.
    for left in ctx.screen.areas:
        if role(left) == "LEFT":
            view(left)
            break

    def frame():
        if a in list(bpy.context.screen.areas) and a.type == "NODE_EDITOR":
            with bpy.context.temp_override(area=a, region=region(a)):
                bpy.ops.node.view_all()
                if len(tree.nodes) <= 9:
                    for _ in range(3):
                        bpy.ops.view2d.zoom_in()

    later(frame, 0.12)


def leave_nodes(ctx):
    global _node
    area = node_area(ctx)
    if area:
        from . import node_controls

        node_controls.leaving(area.spaces.active.node_tree)
        for a in ctx.screen.areas:
            if a.type == "VIEW_3D" and a.x < area.x:
                editor(a, "LEFT")
        view(area)
        _node = None
        ctx.scene.bae.query = ""
        ctx.scene.bae.library_scroll = 0
        if any(r.stage for r in ctx.scene.bae.layers):
            from . import layer_stack

            layer_stack.sync(ctx.scene)
        redraw(ctx)


def stop():
    global _build, _ready, _starting
    if bpy.app.timers.is_registered(step):
        bpy.app.timers.unregister(step)
    for callback in _callbacks:
        if bpy.app.timers.is_registered(callback):
            bpy.app.timers.unregister(callback)
    _callbacks.clear()
    _build = None
    _starting = _ready = False
