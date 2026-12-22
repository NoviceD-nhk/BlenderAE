# SPDX-License-Identifier: GPL-3.0-or-later
"""One scene and one clock. Folders are a timeline scope, cuts are camera markers."""
import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty
from . import canvas, engine, model
from .timing import Span, nearest, rate

GROUPS = {"GROUP", "SHOT"}
PREFIX = "BAE.Cut."


def ancestors(p, row):
    seen = set()
    while row.folder and row.folder not in seen:
        seen.add(row.folder)
        row = p.layers.get(row.folder)
        if not row:
            return
        yield row


def visible_row(p, row):
    if row.folder == p.scope:
        return row
    return next((parent for parent in ancestors(p, row) if parent.folder == p.scope), None)


def contents(p, row):
    children = {}
    for item in p.layers:
        children.setdefault(item.folder, []).append(item)
    pending = [row.name]
    while pending:
        for item in children.pop(pending.pop(), []):
            yield item
            if item.kind in GROUPS:
                pending.append(item.name)


def navigate(scene, group=None):
    p = scene.bae
    old = p.layers.get(p.scope)
    if group and group.kind not in GROUPS:
        raise ValueError("请选择集合或镜头")
    target = group.name if group else old.folder if old else ""
    parent = p.layers.get(target)
    canvas.key_selection.clear()
    view = old if old else p
    view["sequence_view"] = (p.zoom, p.view_start, float(p.scroll))
    view["sequence_work"] = (int(scene.use_preview_range), scene.frame_preview_start, scene.frame_preview_end)
    p.scope = target
    if p.pointer in {"DOLLY", "TRUCK", "PAN_TILT"}:
        p.pointer = "SELECT"
    p.layer_filter = p.motion_focus = p.motion_shy = ""
    view = parent if parent else p
    start, end = (parent.first, parent.end) if parent else (scene.frame_start, scene.frame_end + 1)
    # Entry is always Fit. Going up restores the exact view we left.
    if not group and "sequence_view" in view:
        zoom, first, scroll = view["sequence_view"]
        p.zoom, p.view_start, p.scroll = zoom, first, int(scroll)
    else:
        p.zoom, p.view_start, p.scroll = 1, start, 0
    work = None if group else view.get("sequence_work")
    use, a, b = work if work is not None else (bool(parent), start, end - 1)
    if use:
        scene.use_preview_range = True
        scene.frame_preview_start = a
        scene.frame_preview_end = b
    else:
        scene.use_preview_range = False
    model.select(scene, None if group else old, sync=False)
    if parent and not parent.first <= scene.frame_current < parent.end:
        scene.frame_set(parent.first)
    canvas.status["text"] = ("正在编辑 " + parent.title + " · 双击子集合进入，左上角返回"
                             if parent else "已返回主时间轴")


def move_link(obj, target, previous):
    if obj.name not in target.objects:
        target.objects.link(obj)
    if previous and previous != target and obj.name in previous.objects:
        previous.objects.unlink(obj)


def join_scope(scene, row):
    """Called only on layer creation. Never scan/reparent objects on playback."""
    p = scene.bae
    parent = p.layers.get(p.scope)
    if not parent or not parent.collection or not row.obj or not row.managed:
        return
    row.folder = parent.name
    move_link(row.obj, parent.collection, engine.container(scene))
    if parent.kind != "SHOT" and not row.obj.parent:
        row.obj.parent = parent.obj
        row.obj.matrix_parent_inverse = parent.obj.matrix_world.inverted_safe()
    if row.kind != "MOVIE" and row.first == scene.frame_start and row.end == scene.frame_end + 1:
        row.origin = row.first = parent.first
        row.end = parent.end


def make_group(scene, title, ids, first, end, kind):
    p = scene.bae
    parent = p.layers.get(p.scope)
    previous = parent.collection if parent else engine.container(scene)
    group = bpy.data.collections.new(title)
    group["bae_objects"] = True
    previous.children.link(group)
    control = bpy.data.objects.new(title, None)
    control.empty_display_size = .45
    group.objects.link(control)
    if parent and parent.kind != "SHOT":
        control.parent = parent.obj
    index = min((p.layers.find(uid) for uid in ids), default=0)
    row = engine.add_row(scene, control, kind, index=index, first=first, duration=end-first)
    row.folder = p.scope
    row.collection = group
    for uid in ids:
        item = p.layers[uid]
        item.folder = row.name
        if item.instance_group:
            group.children.link(item.instance_group)
            if item.instance_group.name in previous.children:
                previous.children.unlink(item.instance_group)
        if item.collection:
            group.children.link(item.collection)
            if item.collection.name in previous.children:
                previous.children.unlink(item.collection)
        else:
            move_link(item.obj, group, previous)
        # The inserted controller has an identity local transform. Preserve
        # the original parent inverse, action and local channels verbatim.
        if kind == "SHOT":
            continue
        if item.obj.parent == control.parent:
            item.obj.parent = control
        elif control.parent and item.obj.parent is None:
            item.obj.parent = control
            item.obj.matrix_parent_inverse = parent.obj.matrix_world.inverted_safe()
    return row


def validate(scene, ids):
    p = scene.bae
    chosen = [p.layers[k] for k in ids]
    parent = p.layers.get(p.scope)
    roots = {r.obj for r in chosen}
    for r in chosen:
        if (r.folder != p.scope or not r.obj or r.locked or r.native_parts or r.source
                or r.kind in {"SHOT", "ADJUST", "SOUND"} or r.obj.library
                or len(r.obj.users_scene) != 1):
            raise ValueError("请在当前层级选择可编辑的独立物体或普通集合，音频及镜头留在主时间轴")
        if r.obj.parent and r.obj.parent not in roots and r.obj.parent != (parent.obj if parent else None):
            raise ValueError("请把现有父级和子级一起预合成")
    if any(r.folder == p.scope and r.obj and r.obj not in roots and r.obj.parent in roots for r in p.layers):
        raise ValueError("请把子级一起预合成，以免移动时漏掉子级动画")
    if any(r.matte_id and ((r.name in ids) != (r.matte_id in ids)) for r in p.layers):
        raise ValueError("请把遮罩和被遮罩图层一起预合成")


def nest(scene, title):
    rows = model.selection(scene)
    if not rows:
        raise ValueError("请先选择图层")
    ids = [r.name for r in rows]
    validate(scene, ids)
    row = make_group(scene, title, ids, min(r.first for r in rows), max(r.end for r in rows), "GROUP")
    engine.refresh(scene)
    return row


def shots(scene):
    return sorted((r for r in scene.bae.layers if r.kind == "SHOT"), key=lambda r: r.first)


def cuts(scene):
    """Latest in-point wins overlaps. Resume an underlying shot at the out-point."""
    rows = [r for r in shots(scene) if r.enabled and r.shot_camera and r.shot_camera.name in scene.objects]
    bounds = sorted({scene.frame_start, scene.frame_end + 1} | {
        t for r in rows for t in (r.first, r.end) if scene.frame_start < t <= scene.frame_end})
    spans = []
    for a, b in zip(bounds, bounds[1:]):
        r = next((r for r in reversed(rows) if r.first <= a < r.end), None)
        if spans and spans[-1][2] == r:
            spans[-1] = spans[-1][0], b, r
        else:
            spans.append((a, b, r))
    return spans


def camera_cuts(scene, spans):
    """Resolve local precomp cameras in the gaps between explicit shots.

    Camera selection is separate from post-processing and shot ownership.
    Use the first enabled camera in layer order within the ancestor ranges.
    """
    p = scene.bae
    cameras = []
    for r in p.layers:
        if r.kind != "CAMERA" or not r.folder or not r.obj or r.obj.name not in scene.objects:
            continue
        if any(parent.kind == "SHOT" for parent in ancestors(p, r)):
            continue
        enabled, start, end = effective(r, r.enabled, set())
        if enabled and start < end:
            cameras.append((start, end, r.obj))
    for start, end, shot in spans:
        if shot or not cameras:
            yield start, end, shot.shot_camera if shot else None
            continue
        bounds = sorted({start, end} | {t for a, b, _ in cameras for t in (a, b) if start < t < end})
        for a, b in zip(bounds, bounds[1:]):
            yield a, b, next((cam for lo, hi, cam in cameras if lo <= a < hi), None)


def _main_camera(scene, rows):
    """Keep uncovered spans independent of every shot, including disabled shots."""
    p = scene.bae
    reserved = {r.shot_camera for r in rows}
    reserved.update(r.obj for r in p.layers if r.kind == "CAMERA" and r.folder)
    base = p.base_camera
    if base and (base in reserved or base.name not in scene.objects):
        base = None
    if not base or base.get("bae_main_view"):
        # A real main camera takes priority over the implicit default view.
        base = next((r.obj for r in p.layers if r.kind == "CAMERA" and r.enabled
                     and r.obj and r.obj not in reserved and r.obj.name in scene.objects), base)
    if not base:
        from . import compositions

        base = next((ob for ob in scene.objects if ob.get("bae_main_view") and ob not in reserved), None)
        if not base:
            # Do not insert a layer while the timeline is iterating its rows.
            base = compositions.new_default_camera(scene, "主合成 · 相机")
            base["bae_main_view"] = True
    if p.base_camera != base:
        p.base_camera = base
    return base


def repair_gap_markers(scene):
    """Older files could save a shot's animated camera on the following gap."""
    if not scene.bae.get("has_shots"):
        return
    shot_cameras = {r.shot_camera for r in shots(scene)}
    for start, end, camera in camera_cuts(scene, cuts(scene)):
        marker = scene.timeline_markers.get(PREFIX + str(start))
        if camera:
            if not marker or marker.frame != start or marker.camera != camera:
                sync_cuts(scene)
                # Previously these cameras were hidden before the cut. Blender
                # must see the camera before it evaluates the new frame.
                for r in scene.bae.layers:
                    if r.kind == "CAMERA" and r.folder:
                        engine.set_range(r, r.enabled)
                return
            continue
        if (marker and marker.frame == start and marker.camera
                and marker.camera == scene.bae.base_camera and marker.camera not in shot_cameras):
            continue
        # Legacy inserts were positioned in front of the animated shot camera.
        # Preserve their original framing without editing any object or key.
        old_camera = marker.camera if marker else None
        sync_cuts(scene)
        base = scene.bae.base_camera
        if old_camera and old_camera in shot_cameras and base and base.get("bae_main_view"):
            from mathutils import Vector

            for layer in scene.bae.layers:
                obj = layer.obj
                if (layer.folder or not obj or layer.kind not in model.CARDS
                        or not start <= layer.first < end or "bae_plane_location" not in obj
                        or "bae_plane_rotation" not in obj or "bae_plane_normal" not in obj):
                    continue
                base.rotation_euler = obj["bae_plane_rotation"]
                distance = scene.bae.width * obj.get("bae_plane_scale", 1.0)
                base.location = Vector(obj["bae_plane_location"]) + Vector(obj["bae_plane_normal"]) * distance
                break
        return


def sync_cuts(scene):
    from . import postprocess

    p = scene.bae
    markers = scene.timeline_markers
    managed = {m.name: m for m in markers if m.name.startswith(PREFIX)}
    rows = shots(scene)
    if not rows:
        if not p.get("has_shots"):
            return
        postprocess.sync_cuts(scene, [])
        p.auto_camera = p.previous_auto_camera
        if p.base_camera:
            scene.camera = p.base_camera
        p.base_camera = None
        del p["has_shots"]
        for m in managed.values():
            markers.remove(m)
        return
    # All marker edits happen at edit time. Blender handles playback and rendering.
    p.auto_camera = False
    spans = cuts(scene)
    postprocess.sync_cuts(scene, spans)
    views = list(camera_cuts(scene, spans))
    fallback = _main_camera(scene, rows) if any(cam is None for _, _, cam in views) else None
    for start, end, camera in views:
        camera = camera or fallback
        name = PREFIX + str(start)
        marker = managed.pop(name, None) or markers.new(name, frame=start)
        if marker.frame != start:
            marker.frame = start
        if marker.camera != camera:
            marker.camera = camera
        if start <= scene.frame_current < end and scene.camera != camera:
            scene.camera = camera
    for m in managed.values():
        markers.remove(m)


def new_shot(scene, title, first, duration, mode="PERSP", ids=(), spacing=0, camera=None):
    p = scene.bae
    if p.scope:
        raise ValueError("请返回主合成创建镜头")
    if duration < 1 or first < scene.frame_start or first + duration > 1048575:
        raise ValueError("镜头区间超出场景范围")
    if any(m.camera and not m.name.startswith(PREFIX) for m in scene.timeline_markers):
        raise ValueError("当前场景已有手动机位标记，请先整理或移除，避免与镜头轨道冲突")
    if any(r.first == first for r in shots(scene)):
        raise ValueError("此帧已有镜头，请修改入点或追加到末尾")
    validate(scene, ids)
    if mode == "EXISTING" and (not camera or camera.type != "CAMERA" or camera.name not in scene.objects):
        raise ValueError("请选择当前场景中的摄像机")
    if not p.get("has_shots"):
        p.base_camera = scene.camera
        p.previous_auto_camera = p.auto_camera
        p["has_shots"] = True
    end = first + duration
    scene.frame_end = max(scene.frame_end, end - 1)
    group = make_group(scene, title, ids, first, end, "SHOT")
    uid = group.name
    if mode != "EXISTING":
        cam = engine.create(scene, "CAMERA", title + " · 相机", first=first, duration=duration, defer_refresh=True)
        group = p.layers[uid]
        camera = cam.obj
        cam.folder = uid
        move_link(camera, group.collection, engine.container(scene))
        camera.data.type = mode
        camera.data.ortho_scale = p.width
        if spacing and not ids:
            group.obj.location.x = max((r.obj.location.x for r in shots(scene) if r.name != uid),
                                       default=-spacing) + spacing
            # A newly created, non-active scene does not evaluate matrix_world
            # until activated. Store the set origin for newly added objects.
            group.obj.matrix_world = group.obj.matrix_basis
            camera.location.x = group.obj.location.x
    group.shot_camera = camera
    engine.refresh(scene)
    scene.frame_set(first)
    navigate(scene, group)
    model.select(scene, None, sync=False)
    return group


def effective(row, enabled, solos):
    p = row.id_data.bae
    start, end = row.first, row.end
    for item in (row, *ancestors(p, row)):
        start, end = max(start, item.first), min(end, item.end)
        enabled &= item.enabled and (item.folder not in solos or item.solo or item.kind == "CAMERA")
    return enabled, start, end


def strip_plan(items, pivot, factor, delta):
    """Validate before mutating. Single native Action clips keep their original keys."""
    from . import animation

    moves = []
    seen = set()
    for item in items:
        for owner in animation.owners(item.obj):
            if owner in seen or not owner.animation_data:
                continue
            seen.add(owner)
            for track in owner.animation_data.nla_tracks:
                if not track.strips:
                    continue
                strip = track.strips[0]
                if (len(track.strips) != 1 or track.lock or strip.type != "CLIP"
                        or strip.modifiers or any(fc.modifiers for fc in strip.fcurves)
                        or owner.animation_data.use_tweak_mode):
                    raise ValueError("请先退出 NLA 调整模式并整理为每轨一个未锁定的动作片段")
                start = pivot + (strip.frame_start - pivot) * factor + delta
                scale = strip.scale * factor
                if not .0001 <= scale <= 1000 or (strip.frame_end - strip.frame_start)*factor < 1:
                    raise ValueError("NLA 片段超出可用伸缩范围")
                moves.append((strip, start, scale))
    return moves


def retime(scene, row, old, new, *, snapshot=None):
    """Apply a positive affine edit once per descendant. Trimming only changes exposure."""
    from . import animation

    factor = new.stretch / old.stretch
    delta = new.origin - old.origin

    def at(frame):
        return new.origin + (frame - old.origin) * factor

    if factor != 1 or delta:
        if factor <= 0:
            raise ValueError("集合暂不支持整体倒放，请对内部图层操作")
        items = list(contents(scene.bae, row))
        # Quantize from the drag start. Repeated tiny mouse moves must not
        # accumulate whole-frame drift in descendant in/out points.
        baseline = snapshot[row.name] if snapshot else old
        ratio = new.stretch / baseline.stretch

        def sample(t):
            return new.origin + (t - baseline.origin) * ratio

        changes = []
        for item in items:
            src = snapshot[item.name] if snapshot else Span.read(item)
            start = nearest(sample(src.first))
            changes.append((item, Span(start, max(start+1, nearest(sample(src.end))), sample(src.origin),
                                       src.stretch * ratio)))
        strips = strip_plan([row, *items], old.origin, factor, delta)
        for strip, start, scale in strips:
            strip.frame_start_ui = start
            strip.scale = scale
            for fc in strip.fcurves:
                for point in fc.keyframe_points:
                    x, left, right = point.co.x, point.handle_left.x, point.handle_right.x
                    point.co.x = at(x)
                    point.handle_left.x = at(left)
                    point.handle_right.x = at(right)
                fc.update()
        animation.transform_keys(row.obj, old.origin, factor, delta)
        for item, span in changes:
            animation.transform_keys(item.obj, old.origin, factor, delta)
            span.store(item)
            if item.sound or item.kind == "MOVIE":
                engine.update_media(scene, item)
    new.store(row)
    engine.refresh(scene)


def cut_snapshot(p, *ids):
    return {item.name: Span.read(item) for key in ids
            for item in (p.layers[key], *contents(p, p.layers[key]))}


def roll(scene, left, right, saved, delta):
    """Change a contiguous cut without resampling or moving any actions."""
    p = scene.bae
    a, b = saved[left], saved[right]
    cut = max(a.first + 1, min(b.end - 1, a.end + delta))
    p.layers[left].end = p.layers[right].first = cut
    for key in (left, right):
        for item in contents(p, p.layers[key]):
            span = saved[item.name]
            if not item.media_length:
                if key == left and span.end == a.end:
                    item.end = max(span.end, cut)
                if key == right and span.first == b.first:
                    item.first = min(span.first, cut)
    engine.refresh(scene)


def ripple(scene, row, length):
    if not row or row.kind != "SHOT" or length < 1 or row.locked:
        raise ValueError("请选择一个未锁定的镜头")
    delta = row.first + length - row.end
    following = [r for r in shots(scene) if r.first > row.first]
    if any(r.locked or r.first < row.end for r in following):
        raise ValueError("请先解锁后续镜头并消除重叠")
    for shot in following:
        strip_plan([shot, *contents(scene.bae, shot)], shot.origin, 1, delta)
    if not delta:
        return
    # Only full-length visual members should hold their last pose on extension.
    for item in contents(scene.bae, row):
        if delta > 0 and item.end == row.end and not item.media_length:
            item.end += delta
    row.end += delta
    scene.frame_end = max(scene.frame_end, max([row.end] + [r.end+delta for r in following])-1)
    for item in following:
        engine.change_span(scene, item, Span.read(item).shift(delta))
    engine.refresh(scene)


def dissolve(scene, row):
    """Keep the controller as a normal null so animated parenting survives."""
    p = scene.bae
    if not row or not row.collection or row.locked:
        raise ValueError("请选择未锁定的集合")
    if any(r.get("source_group") == row.name for r in p.layers):
        raise ValueError("此集合有正在使用的关联副本，请先移除副本")
    parent = p.layers.get(row.folder)
    target = parent.collection if parent else engine.container(scene)
    group = row.collection
    for child in p.layers:
        if child.folder == row.name:
            child.folder = row.folder
    for child in list(group.children):
        if child.name not in target.children:
            target.children.link(child)
        group.children.unlink(child)
    for obj in list(group.objects):
        move_link(obj, target, group)
    row.collection = None
    row.shot_camera = None
    row.kind = "NULL"
    if group.name in target.children:
        target.children.unlink(group)
    if not group.users:
        bpy.data.collections.remove(group)
    engine.refresh(scene)


class BAE_OT_shot(bpy.types.Operator):
    bl_idname = "bae.shot"
    bl_label = "新建镜头预合成"
    bl_options = {"UNDO"}

    title: StringProperty(name="名称", default="镜头", options={"SKIP_SAVE"})
    first: IntProperty(name="入点", min=0, options={"SKIP_SAVE"})
    duration: IntProperty(name="持续帧数", min=1, default=90, options={"SKIP_SAVE"})
    mode: EnumProperty(name="相机", default="PERSP", items=[("PERSP", "新建透视", "沿视线移动可产生推拉和视差"),
                                         ("ORTHO", "新建正交", "通过正交比例控制取景大小"),
                                         ("EXISTING", "现有机位", "")])
    camera: StringProperty(name="摄像机", options={"SKIP_SAVE"})
    include: BoolProperty(name="纳入选中图层", default=False, options={"SKIP_SAVE"})
    arrange: BoolProperty(name="沿 X 轴自动排列空布景", default=True)
    spacing: IntProperty(name="间距（米）", default=30, min=1)

    def invoke(self, ctx, event):
        s = ctx.scene
        if s.bae.scope:
            self.report({"WARNING"}, "请返回主合成创建镜头")
            return {"CANCELLED"}
        rows = shots(s)
        self.title = f"镜头 {len(rows)+1:02}"
        self.first = max([s.frame_current] + [r.end for r in rows])
        self.duration = round(rate(s) * 3)
        self.camera = s.camera.name if s.camera else ""
        return ctx.window_manager.invoke_props_dialog(self, width=360, confirm_text="创建并进入")

    def draw(self, ctx):
        u = self.layout
        u.use_property_split = True
        for key in ("title", "first", "duration", "mode"):
            u.prop(self, key)
        if self.mode == "EXISTING":
            u.prop_search(self, "camera", ctx.scene, "objects")
        if model.selection(ctx.scene):
            u.prop(self, "include")
        if not self.include and self.mode != "EXISTING":
            u.prop(self, "arrange")
            if self.arrange:
                u.prop(self, "spacing")
        u.label(text=f"区间  {self.first} – {self.first+self.duration-1} 帧  ·  自动切换机位")
        if self.include:
            u.label(text="选中图层保留原动画时间，请检查是否与镜头重叠")

    def execute(self, ctx):
        from . import dialogs, workspace
        s = ctx.scene
        ids = [r.name for r in model.selection(s)] if self.include else []
        try:
            new_shot(s, self.title.strip() or "镜头", self.first, self.duration, self.mode, ids,
                     self.spacing if self.arrange else 0, s.objects.get(self.camera))
        except ValueError as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}
        dialogs.finish(ctx)
        workspace.refresh_camera(ctx)
        return {"FINISHED"}


class BAE_OT_ripple(bpy.types.Operator):
    bl_idname = "bae.ripple"
    bl_label = "联动调整镜头时长"
    bl_options = {"UNDO"}
    duration: IntProperty(name="持续帧数", min=1, options={"SKIP_SAVE"})

    def invoke(self, ctx, event):
        r = model.active(ctx.scene)
        if not r or r.kind != "SHOT":
            self.report({"WARNING"}, "请先选中镜头")
            return {"CANCELLED"}
        self.duration = r.end - r.first
        return ctx.window_manager.invoke_props_dialog(self, width=340)

    def draw(self, ctx):
        self.layout.prop(self, "duration")
        self.layout.label(text="保持动作速度，同时移动后续镜头及其动画")

    def execute(self, ctx):
        from . import dialogs
        try:
            ripple(ctx.scene, model.active(ctx.scene), self.duration)
        except ValueError as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}
        dialogs.finish(ctx)
        return {"FINISHED"}


CLASSES = [BAE_OT_shot, BAE_OT_ripple]
