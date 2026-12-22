# SPDX-License-Identifier: GPL-3.0-or-later
"""Serializable composition state. Layer.name is a stable ID, never a list index."""

import uuid

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    IntVectorProperty,
    PointerProperty,
    StringProperty,
)

# Order doubles as the colour key in the timeline.
LABELS = {
    "IMAGE": ("图像", "b49ade"),
    "MOVIE": ("视频", "a28bdd"),
    "PSD": ("PSD", "56c7bc"),
    "SOUND": ("音频", "84c399"),
    "SOLID": ("纯色层", "d08077"),
    "TEXT": ("文字", "e89b87"),
    "SHAPE": ("形状", "79c1cb"),
    "MESH": ("模型", "80b1e2"),
    "LIGHT": ("灯光", "edc171"),
    "CAMERA": ("摄像机", "9faadb"),
    "NULL": ("空对象", "df807c"),
    "INSTANCE": ("关联预合成", "70b4d9"),
    "GROUP": ("集合预合成", "56afa5"),
    "SHOT": ("镜头", "df9c53"),
    "COMP": ("预合成", "8397ec"),
    "OBJECT": ("物体", "8cb9df"),
    "FLAT": ("预合成", "8397ec"),
    "ADJUST": ("调整图层", "e5a0d0"),
    "FIELD": ("力场", "fbab78"),
    "GEOMETRY": ("几何节点", "86c991"),
}
CARDS = {"IMAGE", "MOVIE", "SOLID", "SHAPE", "PSD", "TEXT", "FLAT"}


class BAENativePart(bpy.types.PropertyGroup):
    obj: PointerProperty(type=bpy.types.Object)
    restore_view: BoolProperty()
    restore_render: BoolProperty()


class BAELayer(bpy.types.PropertyGroup):
    obj: PointerProperty(type=bpy.types.Object)
    source: PointerProperty(type=bpy.types.Scene)
    folder: StringProperty()
    collection: PointerProperty(type=bpy.types.Collection)
    instance_group: PointerProperty(type=bpy.types.Collection)
    shot_camera: PointerProperty(type=bpy.types.Object)
    stage: PointerProperty(type=bpy.types.Scene)
    kind: StringProperty(default="OBJECT")
    path: StringProperty(subtype="FILE_PATH")
    label: StringProperty()
    strip_color: StringProperty(name="标签颜色")
    sound: StringProperty()
    media_length: FloatProperty(default=0)
    media_fps: FloatProperty(default=0)
    first: IntProperty()
    end: IntProperty(default=1)
    origin: FloatProperty()
    stretch: FloatProperty(default=100, min=-10000, max=10000)
    enabled: BoolProperty(default=True)
    frame_mix: IntProperty(name="帧混合", default=0, min=0, max=2)
    motion_blur: BoolProperty(name="运动模糊", default=False, options=set())
    is_2d: BoolProperty(name="二维图层", default=False, options=set())
    audio_switch: IntProperty(default=-1, min=-1, max=1)
    solo: BoolProperty(default=False)
    locked: BoolProperty(default=False)
    selected: BoolProperty(default=False)
    scale_linked: BoolProperty(name="等比缩放", default=True, options=set())
    expanded: StringProperty()
    open_groups: StringProperty()
    closed_groups: StringProperty()
    hidden_props: StringProperty()
    solo_props: StringProperty()
    managed: BoolProperty(default=True)
    # Older files do not distinguish Layout additions from adopted scene objects.
    layout_added: BoolProperty(default=False, options={"HIDDEN"})
    native_parts: CollectionProperty(type=BAENativePart)
    native_hidden: BoolProperty(options={"HIDDEN"})
    native_curves: BoolProperty(options={"HIDDEN"})
    native_bounds: FloatVectorProperty(size=6, options={"HIDDEN"})
    # Mirror visibility only for properties which are not already animated.
    vis_channels: StringProperty()
    initial_hide: BoolProperty()
    initial_render_hide: BoolProperty()
    initial_lock: BoolProperty()
    remap: BoolProperty()
    blend: StringProperty(default="NORMAL")
    preserve_alpha: BoolProperty(name="保留下方透明度")
    clipping: BoolProperty(name="剪贴到下方图层")
    matte_mode: StringProperty(default="NONE")
    matte_id: StringProperty()
    is_matte: BoolProperty(default=False, options={"HIDDEN"})
    original_layer_id: StringProperty()
    asset_id: StringProperty()

    @property
    def title(self):
        if self.label:
            return self.label
        if self.obj:
            return self.obj.name
        return "源物体已移除"


class BAEViewLink(bpy.types.PropertyGroup):
    obj: PointerProperty(type=bpy.types.Object)
    master: BoolProperty(default=False)


class BAEFootage(bpy.types.PropertyGroup):
    """One immutable media source. Layer effects, keys and trims live on BAELayer."""

    kind: StringProperty()
    label: StringProperty(name="名称")
    folder: StringProperty()
    path: StringProperty(subtype="FILE_PATH")
    image: PointerProperty(type=bpy.types.Image)
    sound: PointerProperty(type=bpy.types.Sound)
    width: IntProperty()
    height: IntProperty()
    fps: FloatProperty()
    seconds: FloatProperty()
    color: FloatVectorProperty(size=4, subtype="COLOR", default=(1, 1, 1, 1))
    psd_id: StringProperty()
    rect: IntVectorProperty(size=4)
    frame_in: IntProperty(min=0)
    frame_out: IntProperty(min=0)
    sequence: StringProperty()
    system: StringProperty()


class BAEEasing(bpy.types.PropertyGroup):
    influence: FloatVectorProperty(size=2, min=0, max=100)
    heights: FloatVectorProperty(size=2)


class BAEProject(bpy.types.PropertyGroup):
    scope: StringProperty()
    base_camera: PointerProperty(type=bpy.types.Object)
    previous_auto_camera: BoolProperty()

    assets: CollectionProperty(type=BAEFootage)
    project_selection: StringProperty(options={"SKIP_SAVE"})
    project_folder: StringProperty()
    project_sort: StringProperty()
    source_view: StringProperty()
    source_frame: IntProperty(min=0)
    pass_links: CollectionProperty(type=BAEViewLink)
    detached_objects: CollectionProperty(type=BAEViewLink)
    native_indexed: BoolProperty(options={"HIDDEN"})
    version: IntProperty()
    layers: CollectionProperty(type=BAELayer)
    focus: StringProperty()
    picked: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    width: FloatProperty(default=10, min=0.1)
    auto_camera: BoolProperty(default=True)
    scene_profiles: BoolProperty(default=True)
    is_source: BoolProperty()
    nav_parent: StringProperty()
    nav_layer: StringProperty()
    nav_time: IntProperty()
    # Non-animated editor state kept per composition rather than per screen.
    zoom: FloatProperty(default=1.0, min=1, max=4096)
    view_start: FloatProperty()
    scroll: IntProperty(min=0)
    split: FloatProperty(default=0.31, min=0.15, max=0.68)
    tab: StringProperty(default="PROJECT")
    fx_owner: StringProperty(options={"SKIP_SAVE"})
    fx_focus: StringProperty(options={"SKIP_SAVE"})
    fx_selected: StringProperty(options={"SKIP_SAVE"})
    inspector_scroll: IntProperty(min=0)
    library_scroll: IntProperty(min=0)
    query: StringProperty()
    font_picker: StringProperty(options={"SKIP_SAVE"})
    font_filter: StringProperty(options={"SKIP_SAVE"})
    font_scroll: IntProperty(min=0, options={"SKIP_SAVE"})
    font_index: IntProperty(min=0, options={"SKIP_SAVE"})
    project_filter: StringProperty()
    layer_filter: StringProperty()
    frame_blending: BoolProperty(name="启用帧混合", default=True)
    motion_blur_master: BoolProperty(name="启用运动模糊", default=True, options=set())
    column_mode: BoolProperty(default=True)
    column_parent: BoolProperty(default=True)
    graph_open: BoolProperty(default=False)
    graph_kind: StringProperty(default="AUTO")
    graph_focus: StringProperty(default="")
    graph_all: BoolProperty(default=False)
    graph_reference: BoolProperty(default=False)
    graph_center: FloatProperty()
    graph_span: FloatProperty(min=0)
    dock_motion: BoolProperty(default=False)
    motion_page: StringProperty(default="HOME")
    motion_fast: StringProperty()
    motion_target: StringProperty(default="FILL")
    motion_wheel: BoolProperty(default=True)
    motion_grid: BoolProperty(default=True)
    motion_palettes: StringProperty()
    motion_palette: IntProperty(min=0)
    motion_swatch_page: IntProperty(min=0)
    motion_hue: FloatProperty(min=0, max=1)
    motion_ink: FloatVectorProperty(
        name="描边颜色", size=4, subtype="COLOR", min=0, soft_max=1, default=(0.98, 0.98, 0.98, 1)
    )
    motion_graph: BoolProperty(default=True)
    motion_anchor: BoolProperty(default=True)
    motion_sliders: BoolProperty(default=True)
    motion_shortcuts: BoolProperty(default=True)
    motion_strip: BoolProperty(default=True)
    motion_groups: StringProperty(default="[]")
    motion_group: StringProperty()
    motion_focus: StringProperty()
    motion_solo: StringProperty()
    motion_shy: StringProperty()
    motion_hide: BoolProperty()
    motion_focus_start: IntProperty(min=0)
    anchor_range: StringProperty(default="LAYER")
    motion_eases: CollectionProperty(type=BAEEasing)
    motion_ease_page: IntProperty(min=0)
    ease_heights: FloatVectorProperty(size=2, default=(0.0, 0.0))
    anchor_pick: IntProperty(default=4, min=0, max=8)
    ease_in: FloatProperty(default=33, min=0, max=100)
    ease_out: FloatProperty(default=33, min=0, max=100)
    stagger: IntProperty(default=3, min=0, max=10000)
    library_chosen: StringProperty(options={"SKIP_SAVE"})
    library_anchor: StringProperty(options={"SKIP_SAVE"})
    library_tab: StringProperty(default="EFFECT")
    library_filter: StringProperty(default="")
    folded: StringProperty()
    show_help: BoolProperty(default=False)
    show_grid: BoolProperty(default=False)
    tool: StringProperty(default="", options={"SKIP_SAVE"})
    pointer: StringProperty(default="SELECT", options={"SKIP_SAVE"})
    fill_ink: FloatVectorProperty(
        name="填充", size=4, subtype="COLOR", default=(0.16, 0.42, 0.88, 1), min=0, soft_max=1
    )
    brush_ink: FloatVectorProperty(
        name="画笔颜色", size=4, subtype="COLOR", default=(1, 1, 1, 1), min=0, soft_max=1
    )
    brush_size: FloatProperty(name="画笔大小", min=0.01, max=2000, default=4)
    brush_hardness: FloatProperty(name="画笔硬度", min=0, max=100, default=79)
    snapping: BoolProperty(default=False)
    show_handles: BoolProperty(default=True)
    form_tool: StringProperty(default="RECT", options={"SKIP_SAVE"})


def active(scene):
    p = scene.bae
    return p.layers.get(p.focus)


def selection(scene, *, unlocked=False):
    return [r for r in scene.bae.layers if r.folder == scene.bae.scope and r.selected and (not unlocked or not r.locked)]


def picked(scene):
    """Selection order, for operations where the first pick goes on top."""
    rows = {r.name: r for r in selection(scene, unlocked=True)}
    result = [rows.pop(key) for key in scene.bae.picked.split("|") if key in rows]
    return result + list(rows.values())


def select_ids(scene, ids, *, focus=None, sync=True):
    p = scene.bae
    selected = set(ids)
    for r in p.layers:
        r.selected = r.folder == p.scope and not r.locked and r.name in selected
    ids = [uid for uid in ids if uid in p.layers and p.layers[uid].selected]
    p.picked = "|".join(ids)
    p.focus = focus if focus in ids else next(iter(ids), "")
    p.inspector_scroll = 0
    if sync:
        sync_view(scene)


def unique():
    return uuid.uuid4().hex


def select(scene, row, *, toggle=False, extend=False, sync=True):
    p = scene.bae
    if row and row.folder != p.scope:
        from . import sequences
        row = sequences.visible_row(p, row)
        if not row:
            return
    if row and row.locked:
        return
    p.font_picker = ""
    if extend and p.focus and p.layers.find(p.focus) != -1 and row:
        anchor, tip = p.layers.find(p.focus), p.layers.find(row.name)
        a, b = sorted([anchor, tip])
        for i, r in enumerate(p.layers):
            r.selected = r.folder == p.scope and not r.locked and a <= i <= b
        ids = [r.name for r in p.layers if r.selected]
        p.picked = "|".join(reversed(ids) if tip < anchor else ids)
    elif toggle and row:
        ids = [r.name for r in picked(scene) if r.name != row.name]
        row.selected = not row.selected
        if row.selected:
            ids.append(row.name)
        p.picked = "|".join(ids)
    else:
        for r in p.layers:
            r.selected = bool(row and row.name == r.name and not r.locked)
        p.picked = row.name if row else ""
    if not extend or not p.focus:
        p.focus = row.name if row and row.selected else next((r.name for r in p.layers if r.selected), "")
    p.inspector_scroll = 0
    if sync:
        sync_view(scene)


def reorder(scene, *, before=None, direction=0, edge=False):
    """Move complete selected layers, preserving stack order and stable IDs."""
    rows = scene.bae.layers
    group = [r.name for r in selection(scene, unlocked=True)]
    if not group:
        return False
    moving = set(group)
    initial = [r.name for r in rows]
    if before is not None or edge:
        if before is None:
            before = len(rows) if direction > 0 else 0
        slot = sum(key not in moving for key in initial[:before])
        target = [key for key in initial if key not in moving]
        target[slot:slot] = group
    else:
        target = initial.copy()
        walk = range(1, len(target)) if direction < 0 else range(len(target) - 2, -1, -1)
        for i in walk:
            if target[i] in moving and target[i + direction] not in moving:
                target[i], target[i + direction] = target[i + direction], target[i]
    if target == initial:
        return False
    for i, key in enumerate(target):
        if rows[i].name != key:
            rows.move(rows.find(key), i)
    return True


def sync_view(scene):
    if bpy.context.scene != scene or bpy.context.mode != "OBJECT":
        return
    vl = bpy.context.view_layer
    current = active(scene)
    objects = {r.obj for r in selection(scene) if r.obj and not r.locked}
    for obj in list(bpy.context.selected_objects or ()):
        if obj not in objects:
            obj.select_set(False, view_layer=vl)
    for obj in objects:
        if obj.name in vl.objects and obj.visible_get(view_layer=vl):
            obj.select_set(True, view_layer=vl)
    if current and current.obj and current.obj.name in vl.objects:
        vl.objects.active = current.obj
    elif not objects:
        vl.objects.active = None


def classes():
    return [BAENativePart, BAELayer, BAEViewLink, BAEFootage, BAEEasing, BAEProject]


def register():
    bpy.types.Scene.bae = PointerProperty(type=BAEProject)


def unregister():
    del bpy.types.Scene.bae
