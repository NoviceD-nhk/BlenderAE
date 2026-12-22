# SPDX-License-Identifier: GPL-3.0-or-later
import os
from functools import lru_cache

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    StringProperty,
)

from . import (
    animation,
    blending,
    curve_files,
    engine,
    icc_fx,
    lighting,
    materials,
    model,
    native_groups,
    workspace,
)
from .timing import Span, nearest, rate, timeline_bounds, timeline_offset


def finish(ctx, *, sync=True):
    scene = ctx.scene
    for row in scene.bae.layers:
        if row.kind == "INSTANCE":
            from . import instances
            instances.sync(scene, row)
        if row.obj and row.obj.get("bae_anchor_lock"):
            from . import force_anchor

            force_anchor.refresh(scene, row)
        if row.obj and row.obj.get("bae_audio_stack"):
            from . import audiofx

            audiofx.sync(scene, row)
        if row.remap or (row.obj and row.obj.get("bae_time_pending")):
            if row.sound:
                engine.update_media(scene, row)
            if row.source:
                from . import compositions

                compositions.retime(scene, row)
            if row.obj and "bae_time_pending" in row.obj:
                del row.obj["bae_time_pending"]
    for row in scene.bae.layers:
        for fx in materials.effects(row.obj):
            if fx.node_tree.get("bae_inputs"):
                from . import references

                references.refresh(scene, row.obj, fx)
            if fx.node_tree.get("bae_temporal") and (row.kind == "FLAT" or fx["kind"] == "TIME_DIFF"):
                from . import temporal

                temporal.sync(row.obj, fx, scene, flat_only=row.kind == "FLAT")
            if fx.node_tree.get("bae_signal"):
                from . import sound_view

                sound_view.update(scene, row, fx)
    from . import layer_stack

    layer_stack.sync(scene)
    scene.frame_set(scene.frame_current, subframe=scene.frame_subframe)
    if sync:
        model.sync_view(scene)
    workspace.redraw(ctx)


@lru_cache(maxsize=8)
def _camera_choices(candidates):
    # RNA retains the strings returned by dynamic enum callbacks.
    return [(str(uid), name, "", "CAMERA_DATA", uid) for uid, name in candidates]


def _scene_cameras(self, ctx):
    if not ctx:
        return []
    return _camera_choices(tuple((o.session_uid, o.name) for o in native_groups.cameras(ctx.scene)))


class BAE_OT_start(bpy.types.Operator):
    bl_idname = "bae.start"
    bl_label = "打开 Blender AE"
    bl_description = "进入独立的中文图层动画工作区"
    mode: EnumProperty(
        name="打开方式",
        items=[
            ("NEW", "新建空白合成", "保留当前场景，创建独立的主合成"),
            ("CURRENT", "使用当前场景", "在现有场景为物体建立时间轴，保留原生材质和相机"),
        ],
    )
    camera: EnumProperty(name="合成摄像机", items=_scene_cameras, options={"SKIP_SAVE"})

    def draw(self, ctx):
        self.layout.prop(self, "mode", expand=True)
        if self.mode == "CURRENT":
            cameras = native_groups.cameras(ctx.scene)
            if len(cameras) > 1:
                self.layout.prop(self, "camera")
            elif cameras:
                self.layout.label(text="沿用摄像机　" + cameras[0].name, icon="CAMERA_DATA")

    def invoke(self, ctx, event):
        if ctx.scene.bae.version:
            return self.execute(ctx)
        cameras = native_groups.cameras(ctx.scene)
        if cameras:
            current = ctx.scene.camera if ctx.scene.camera in cameras else cameras[0]
            self.camera = str(current.session_uid)
        return ctx.window_manager.invoke_props_dialog(self, width=350, title="打开 Blender AE")

    def execute(self, ctx):
        if ctx.mode != "OBJECT":
            self.report({"WARNING"}, "请先退出编辑模式")
            return {"CANCELLED"}
        if not ctx.scene.bae.version:
            if self.mode == "CURRENT":
                camera = None
                if self.properties.is_property_set("camera"):
                    chosen = self.camera
                    camera = next((o for o in native_groups.cameras(ctx.scene) if str(o.session_uid) == chosen), None)
                    if not camera:
                        self.report({"WARNING"}, "所选摄像机已移除，请重新选择")
                        return {"CANCELLED"}
                engine.adopt(ctx.scene, camera=camera)
            else:
                ctx.window.scene = engine.new_scene()
        workspace.start(ctx)
        return {"FINISHED"}


class BAE_OT_load(bpy.types.Operator):
    bl_idname = "bae.load"
    bl_label = "导入到图层时间轴"
    bl_description = "从当前帧开始导入媒体，每个素材占一行"
    bl_options = {"UNDO"}
    directory: StringProperty(subtype="DIR_PATH", options={"SKIP_SAVE", "HIDDEN"})
    files: CollectionProperty(type=bpy.types.OperatorFileListElement, options={"SKIP_SAVE", "HIDDEN"})
    exr_sequence: BoolProperty(
        name="EXR 序列",
        description="选择首帧会连续读取到编号中断处，多选可指定首尾帧",
        default=False,
        options={"SKIP_SAVE"},
    )
    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})
    filter_glob: StringProperty(
        default=";".join("*" + s for s in engine.EXTS.split(";")), options={"HIDDEN"}
    )

    def invoke(self, ctx, event):
        if self.files or self.filepath:
            return self.execute(ctx)
        ctx.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        files = [os.path.join(self.directory, f.name) for f in self.files] or [self.filepath]
        successes = 0
        if self.exr_sequence:
            from . import exr

            try:
                exr.sequence(ctx.scene, files)
                successes = 1
                files = []
            except (ValueError, RuntimeError, OSError) as exc:
                self.report({"WARNING"}, str(exc))
                return {"CANCELLED"}
        for path in files:
            try:
                engine.load(ctx.scene, path)
                successes += 1
            except (ValueError, RuntimeError, OSError, EOFError) as exc:
                msg = str(exc) if isinstance(exc, ValueError) else "无法读取该素材或格式不受支持"
                self.report({"WARNING"}, os.path.basename(path) + "  " + msg)
        if not successes:
            return {"CANCELLED"}
        p = ctx.scene.bae
        if p.source_view:
            from . import footage

            footage.close(ctx)
        current = model.active(ctx.scene)
        cine = bool(current and current.obj and current.obj.get("bae_cine"))
        if not cine and current and current.asset_id:
            p.project_selection = "|".join(r.asset_id for r in model.selection(ctx.scene) if r.asset_id)
            p.project_filter = ""
        p.tab, p.scroll, p.inspector_scroll = ("FX" if cine else "PROJECT"), 0, 0
        finish(ctx)
        return {"FINISHED"}


class BAE_FH_media(bpy.types.FileHandler):
    bl_idname = "BAE_FH_media"
    bl_label = "导入为图层"
    bl_import_operator = "bae.load"
    bl_file_extensions = engine.EXTS

    @classmethod
    def poll_drop(cls, ctx):
        return workspace.here(ctx) and ctx.area and workspace.role(ctx.area) in ("TIME", "LEFT")


FORMS = {
    "SOLID": "纯色层",
    "TEXT": "文字图层",
    "NULL": "空对象",
    "ADJUST": "调整图层",
    "CAMERA": "摄像机",
    "LIGHT": "灯光",
    "GEOMETRY": "几何节点图层",
    **engine.SHAPES,
}


class BAE_OT_create(lighting.LightFields, bpy.types.Operator):
    bl_idname = "bae.create"
    bl_label = "新建图层"
    bl_options = {"UNDO"}
    form: StringProperty(options={"SKIP_SAVE"}, default="SOLID")
    place_at: BoolProperty(default=False, options={"SKIP_SAVE", "HIDDEN"})
    cursor: FloatVectorProperty(size=3, options={"SKIP_SAVE", "HIDDEN"})
    view_angles: FloatVectorProperty(size=3, options={"SKIP_SAVE", "HIDDEN"})
    title: StringProperty(name="名称", options={"SKIP_SAVE"})
    body: StringProperty(name="文字内容", default="文字", options={"SKIP_SAVE"})
    color: FloatVectorProperty(
        name="颜色", subtype="COLOR", default=(0.16, 0.42, 0.88), min=0, max=1, size=3
    )
    width: FloatProperty(name="宽度", min=0.001, max=10000, default=2, unit="LENGTH")
    height: FloatProperty(name="高度", min=0.001, max=10000, default=2, unit="LENGTH")

    def invoke(self, ctx, event):
        self.title = FORMS.get(self.form, "图层")
        if self.form == "ADJUST":
            bpy.ops.bae.post_add("INVOKE_DEFAULT", kind="ADJUST")
            return {"CANCELLED"}
        if self.form == "TEXT" and workspace.here(ctx):
            bpy.ops.bae.type_text(
                "INVOKE_DEFAULT", place_at=self.place_at, cursor=self.cursor, view_angles=self.view_angles
            )
            return {"CANCELLED"}
        if self.form == "LIGHT":
            self.title = lighting.TYPES[self.light_type]
            return ctx.window_manager.invoke_props_dialog(
                self, width=386, title="新建灯光", confirm_text="创建"
            )
        if self.form == "SOLID":
            self.width = ctx.scene.bae.width
            self.height = self.width * engine.aspect(ctx.scene)
        if self.form in {"SOLID", "TEXT", "RECT", "ELLIPSE", "STAR", "TRIANGLE"}:
            return ctx.window_manager.invoke_props_dialog(self, width=340, title="新建" + self.title)
        return self.execute(ctx)

    def draw(self, ctx):
        u = self.layout
        u.use_property_split = True
        u.prop(self, "title")
        if self.form == "LIGHT":
            lighting.draw(self, u, creating=True)
            return
        if self.form == "TEXT":
            u.prop(self, "body")
        else:
            u.prop(self, "width")
            u.prop(self, "height")
        u.prop(self, "color")

    def execute(self, ctx):
        size = (self.width, self.height)
        if self.form in {"SOLID", "ADJUST"} and not (
            self.properties.is_property_set("width") or self.properties.is_property_set("height")
        ):
            size = None
        row = engine.create(
            ctx.scene,
            self.form,
            self.title or None,
            color=(*self.color, 1),
            light_type=self.light_type,
            size=size,
            text=self.body,
        )
        if self.form == "LIGHT":
            lighting.apply(self, row.obj.data, creating=True)
        if self.place_at and row.obj:
            row.obj.location = self.cursor
            row.obj.rotation_euler = self.view_angles
        ctx.scene.bae.scroll = 0
        if self.form == "CAMERA":
            workspace.refresh_camera(ctx)
        elif self.form == "NULL":
            from . import viewer

            viewer.prepare_null(ctx, row, place=not self.place_at)
        elif self.form in {*engine.SHAPES, "SOLID", "TEXT", "GEOMETRY"}:
            from . import toolbar

            toolbar.choose(ctx, "SELECT")
        finish(ctx)
        return {"FINISHED"}


class BAE_MT_shapes(bpy.types.Menu):
    bl_idname = "BAE_MT_shapes"
    bl_label = "形状图层"

    def draw(self, ctx):
        u = self.layout
        u.operator_context = "INVOKE_DEFAULT"
        for i, (key, title) in enumerate(engine.SHAPES.items()):
            if i in (0, 4):
                if i:
                    u.separator()
                u.label(text="立体形状" if i else "平面形状")
            u.operator("bae.create", text=title).form = key


class BAE_MT_fields(bpy.types.Menu):
    bl_idname = "BAE_MT_fields"
    bl_label = "力场图层"

    def draw(self, ctx):
        from .physics import FIELDS

        for key, label in FIELDS.items():
            self.layout.operator("bae.create", text=label).form = key


class BAE_MT_new(bpy.types.Menu):
    bl_idname = "BAE_MT_new"
    bl_label = "新建图层"

    def draw(self, ctx):
        u = self.layout
        u.operator_context = "INVOKE_DEFAULT"
        if not ctx.scene.bae.scope:
            u.operator("bae.shot", text="镜头预合成…", icon="CAMERA_DATA")
            u.operator("bae.action", text="打开三维运镜示例 · 归航", icon="PLAY").action = "beacon_demo"
            u.operator("bae.action", text="打开三镜头示例 · 日轨", icon="PLAY").action = "shot_demo"
            u.operator("bae.action", text="打开双木偶示例 · 同拍", icon="PLAY").action = "duet_demo"
            u.separator()
        u.menu("BAE_MT_shapes")
        u.menu("BAE_MT_fields")
        for key in ("SOLID", "TEXT", "NULL", "CAMERA", "LIGHT", "GEOMETRY"):
            if key == "NULL":
                u.separator()
            u.operator("bae.create", text=FORMS[key]).form = key
        u.separator()
        u.menu("BAE_MT_post", text="后期合成（纯色叠加／调整）")
        u.separator()
        u.operator("bae.load", text="导入素材…")


TITLES = {
    "source_folder": "新建项目文件夹",
    "source_rename": "重命名项目项",
    "source_remove": "从项目中移除",
    "project_search": "搜索项目",
    "layer_search": "搜索图层",
    "settings": "合成设置",
    "new_comp": "新建合成",
    "layer_settings": "图层设置",
    "search": "搜索",
    "goto": "转到时间",
    "stretch": "时间伸缩",
    "nest": "预合成",
    "help": "快捷键与操作",
}


def _length(self, ctx):
    if self.kind != "stretch" or self.syncing or not self.reference or self.end <= self.start:
        return
    self.syncing = True
    try:
        self.frames = max(1, nearest((self.end - self.start) * abs(self.percent / self.reference)))
    finally:
        self.syncing = False


def _percent(self, ctx):
    if self.kind != "stretch" or self.syncing or not self.reference or self.end <= self.start:
        return
    self.syncing = True
    try:
        sign = -1 if self.percent < 0 else 1
        self.percent = sign * abs(self.reference) * self.frames / (self.end - self.start)
    finally:
        self.syncing = False


def _full_length_still(layer, start, end):
    # Sharing an out point with the composition does not link their durations.
    if (layer.folder or layer.locked or not layer.obj or layer.source or layer.media_length
            or layer.kind not in {"IMAGE", "PSD", "SOLID", "TEXT", "SHAPE", "MESH"}
            or (layer.first, layer.end) != (start, end)):
        return False
    for owner in animation.owners(layer.obj):
        data = owner.animation_data
        if data and (data.action or data.nla_tracks or any(
            fc.data_path not in {"hide_render", "hide_viewport"} for fc in data.drivers
        )):
            return False
    return True


class BAE_OT_dialog(lighting.LightFields, bpy.types.Operator):
    bl_idname = "bae.dialog"
    bl_label = "图层与合成"
    bl_options = {"UNDO"}
    kind: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    uid: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    title: StringProperty(name="名称", options={"SKIP_SAVE"})
    width: IntProperty(name="宽度", min=4, max=16384, default=1920)
    height: IntProperty(name="高度", min=4, max=16384, default=1080)
    duration: IntProperty(name="持续帧数", min=2, max=1048574, default=300)
    fps: IntProperty(name="每秒帧数", min=1, max=240, default=30)
    pos: IntProperty(name="帧", min=-1048574, max=1048574)
    percent: FloatProperty(
        name="伸缩比例",
        subtype="PERCENTAGE",
        min=-10000,
        max=10000,
        default=100,
        update=_length,
        precision=3,
        options={"SKIP_SAVE"},
    )
    frames: IntProperty(
        name="新持续帧数", min=1, max=1048574, default=1, update=_percent, options={"SKIP_SAVE"}
    )
    reference: FloatProperty(default=0, options={"HIDDEN", "SKIP_SAVE"})
    syncing: BoolProperty(default=False, options={"HIDDEN", "SKIP_SAVE"})
    hold: EnumProperty(
        name="保持位置",
        items=[
            ("in", "图层入点", "移动出点"),
            ("current", "当前帧", "缩放时保留播放头处的画面"),
            ("out", "图层出点", "移动入点"),
        ],
        options={"SKIP_SAVE"},
    )
    color: FloatVectorProperty(name="颜色", size=3, subtype="COLOR", min=0, max=1)
    accept_lights: BoolProperty(
        name="受灯光影响",
        description="关闭后按图层颜色和效果显示，保留三维形状和原有材质设置",
        default=True,
        options={"SKIP_SAVE"},
    )
    parent: StringProperty(name="父级", options={"SKIP_SAVE"})
    projection: EnumProperty(name="相机投影", items=[
        ("PERSP", "透视", "沿相机视线推拉可改变构图"),
        ("ORTHO", "正交", "用正交比例控制画面大小")], options={"SKIP_SAVE"})
    clipping: BoolProperty(name="剪贴到下方图层", description="与下方连续的剪贴图层共用底层的透明度")
    preserve_alpha: BoolProperty(name="保留下方透明度", description="只在下方所有图层合成后可见的区域混合")
    matte_source: StringProperty(name="遮罩来源", options={"SKIP_SAVE"})
    matte_mode: EnumProperty(name="轨道遮罩", items=blending.MATTES)
    body: StringProperty(name="文字内容", options={"SKIP_SAVE"})
    start: IntProperty(name="入点")
    end: IntProperty(name="出点（不含）")
    extend: BoolProperty(
        name="同步调整铺满主合成的顶层静态图层",
        description="只调整从合成首帧铺到末帧的未锁定静态素材。镜头、预合成和内部图层保持原时长",
        default=False,
        options={"SKIP_SAVE"},
    )
    engine: EnumProperty(
        name="渲染引擎", items=[("BLENDER_EEVEE", "EEVEE 实时渲染", ""), ("CYCLES", "Cycles 路径追踪", "")]
    )
    transparent: BoolProperty(name="透明背景", default=True)
    scene_profiles: BoolProperty(
        name="场景参照补偿",
        default=True,
        description="对项目中选择「使用项目设置」的颜色配置文件转换器生效",
        options={"SKIP_SAVE"},
    )

    def invoke(self, ctx, event):
        s = ctx.scene
        r = s.bae.layers.get(self.uid)
        self.title = s.name
        self.width = s.render.resolution_x
        self.height = s.render.resolution_y
        self.fps = round(rate(s))
        self.duration = s.frame_end + 1 - s.frame_start
        self.transparent = s.render.film_transparent
        self.scene_profiles = icc_fx.project_compensation()
        self.engine = s.render.engine if s.render.engine == "CYCLES" else "BLENDER_EEVEE"
        self.pos = s.frame_current - timeline_offset(s)
        if self.kind == "source_folder":
            self.title = "新建文件夹"
        elif self.kind == "source_rename":
            from . import project

            entry = project.items().get(self.uid)
            if not entry:
                return {"CANCELLED"}
            self.title = entry.title
        elif self.kind == "source_remove":
            from . import project

            records = project.items()
            chosen = [records[k] for k in project.selection(s) if k in records]
            if not chosen:
                return {"CANCELLED"}
            if any(x.scene for x in chosen):
                self.report({"WARNING"}, "请选择素材或文件夹")
                return {"CANCELLED"}
            uses = sum(1 for x in chosen for _ in project.uses(x))
            self.title = f"将移除 {len(chosen)} 项" + (f"，包括引用它们的 {uses} 个图层" if uses else "")
        elif self.kind == "new_comp":
            self.title = "合成"
        elif self.kind in {"search", "project_search", "layer_search"}:
            self.title = {
                "search": s.bae.query,
                "project_search": s.bae.project_filter,
                "layer_search": s.bae.layer_filter,
            }[self.kind]
        elif self.kind == "nest":
            self.title = "预合成"
        elif r and r.obj:
            self.title = r.title
            offset = timeline_offset(s)
            self.start, self.end = r.first - offset, r.end - offset
            self.reference = r.stretch
            self.percent = r.stretch
            self.color = r.obj.color[:3]
            if (lit := materials.accepts_lights(r)) is not None:
                self.accept_lights = lit
            self.parent = r.obj.parent.name if r.obj.parent else ""
            if r.kind == "CAMERA" and r.obj.data.type in {"ORTHO", "PERSP"}:
                self.projection = r.obj.data.type
            self.matte_mode = r.matte_mode
            self.clipping, self.preserve_alpha = r.clipping, r.preserve_alpha
            src = s.bae.layers.get(r.matte_id)
            self.matte_source = src.obj.name if src and src.obj else ""
            if r.obj.type == "LIGHT" and self.kind == "layer_settings":
                lighting.load(self, r.obj.data)
            if r.obj.type == "FONT":
                self.body = r.obj.data.body
        return ctx.window_manager.invoke_props_dialog(
            self, width=410, title=TITLES[self.kind], confirm_text="确定" if self.kind != "help" else "关闭"
        )

    def draw(self, ctx):
        u = self.layout
        s = ctx.scene
        r = s.bae.layers.get(self.uid)
        u.use_property_split = True
        if self.kind in {"source_rename", "source_folder"}:
            u.activate_init = True
            u.prop(self, "title")
        elif self.kind == "source_remove":
            u.label(text=self.title, icon="QUESTION")
            u.label(text="磁盘上的文件保持不变。文件夹内未选中的项目会保留。")
        elif self.kind in {"settings", "new_comp"}:
            for k in (
                "title",
                "width",
                "height",
                "fps",
                "duration",
                "engine",
                "transparent",
                "scene_profiles",
            ):
                u.prop(self, k)
            u.label(text=f"时长   {self.duration / self.fps:.3f} 秒")
            if self.kind == "settings":
                u.prop(self, "extend")
        elif self.kind == "stretch":
            u.label(text=f"{self.title}    原持续时间 {self.end - self.start} 帧")
            u.prop(self, "percent", slider=False)
            u.prop(self, "frames")
            u.prop(self, "hold", expand=True)
            try:
                new = Span.read(r).retime(self.percent, self.hold, s.frame_current_final)
                actual = new.end - new.first
                if actual != self.frames:
                    u.label(text=f"按比例取整为 {actual} 帧", icon="INFO")
                offset = timeline_offset(s)
                u.label(text=f"入点 {new.first - offset}    出点 {new.end - 1 - offset}    {actual / rate(s):.3f} 秒")
                u.label(text="负数倒放，关键帧随图层伸缩")
            except ValueError as exc:
                u.label(text=str(exc), icon="ERROR")
        elif self.kind == "layer_settings" and r and r.obj:
            u.prop(self, "title")
            if r.kind == "CAMERA" and r.obj.data.type in {"ORTHO", "PERSP"}:
                u.prop(self, "projection", expand=True)
                u.label(text="正交比例控制取景大小" if self.projection == "ORTHO" else "位置控制推拉，焦距控制视角")
            if r.obj.type == "LIGHT":
                lighting.draw(self, u)
            if r.obj.type == "FONT":
                u.label(text="源文本")
                u.textbox(self, "body", text="", initial_visible_lines=3)
            if r.kind in {"TEXT", "SOLID", "MESH", "SHAPE", "GEOMETRY"} and materials.tree_for(r.obj):
                u.prop(self, "color")
            if materials.accepts_lights(r) is not None:
                u.prop(self, "accept_lights")
            if r.kind != "SOUND":
                u.prop_search(self, "parent", s, "objects")
            if blending.visual(r) and r.kind != "COMP":
                if r.kind == "PSD" or r.clipping:
                    u.prop(self, "clipping")
                if not self.clipping:
                    u.prop(self, "preserve_alpha")
            if blending.visual(r):
                u.prop(self, "matte_mode")
                if self.matte_mode != "NONE":
                    u.prop_search(self, "matte_source", s, "objects")
            u.prop(self, "start")
            u.prop(self, "end")
            u.prop(self, "percent")
            if r.path:
                u.label(text="来源  " + bpy.path.display_name_from_filepath(r.path))
        elif self.kind in {"search", "project_search", "layer_search"}:
            u.activate_init = True
            u.prop(self, "title", text="关键词")
        elif self.kind == "goto":
            u.activate_init = True
            u.prop(self, "pos")
        elif self.kind == "nest":
            u.prop(self, "title")
            u.label(text="在当前场景建立集合与整体控制器，保留原物体和动画")
            u.label(text="双击进入内部时间轴，可嵌套，所有层共用场景时间")
        elif self.kind == "help":
            from . import agent_bridge

            u.use_property_split = False
            agent_bridge.draw(u)
            for k, val in [
                ("空格", "播放或暂停"),
                ("Ctrl + 空格", "搜索效果，按回车添加到所选图层"),
                ("V / H / Z / C", "选择、抓手、缩放、环绕视图"),
                ("W / Y / Q / G", "旋转、锚点、形状、钢笔蒙版"),
                ("Ctrl + T / B / P", "文字、画笔、图钉"),
                ("Ctrl + Shift + H", "显示或隐藏图层控件"),
                ("P / S / R / A / T", "位置、缩放、旋转、锚点、不透明度"),
                ("按住 Shift 加属性键", "同时展开多个属性"),
                ("U / E", "动画属性 / 效果参数"),
                ("M / MM / F / TT", "蒙版路径、全部、羽化、不透明度"),
                ("UU / EE / SS / PP", "改动、表达式、所选属性、图钉"),
                ("Ctrl + Alt + T / RR", "切换 / 展开时间重映射"),
                ("Ctrl + Alt + R", "时间反向图层"),
                ("单击数值 / 左右拖动", "输入 / 连续调节，按住 Shift 微调"),
                ("秒表 / 单击轴名", "整组动画 / 单轴动画"),
                ("菱形 / F9", "添加或删除关键帧 / 缓动"),
                ("Ctrl + D / Ctrl + Shift + D", "复制 / 分割图层"),
                ("Ctrl + Shift + C", "预合成"),
                ("Alt + [ / ]", "将入点或末帧裁剪到当前帧"),
                ("B / N", "工作区起点 / 终点"),
                ("Ctrl + 滚轮 / 中键拖动", "缩放或平移时间轴"),
                ("中键拖动预览 / 小键盘 0", "环绕观察 / 摄像机视图"),
                ("~", "最大化或还原鼠标下的区域"),
                ("Esc", "取消当前操作"),
            ]:
                row = u.row()
                col = row.split(factor=0.39)
                col.label(text=k)
                col.label(text=val)

    def execute(self, ctx):
        s = ctx.scene
        r = s.bae.layers.get(self.uid)
        try:
            if self.kind == "help":
                return {"CANCELLED"}
            if self.kind in {"settings", "new_comp"}:
                if self.kind == "new_comp":
                    if s.bae.source_view:
                        from . import footage

                        footage.close(ctx)
                    s = engine.new_scene(
                        self.title or "合成",
                        width=self.width,
                        height=self.height,
                        duration=self.duration,
                        fps=self.fps,
                    )
                    ctx.window.scene = s
                else:
                    old_end = s.frame_end + 1
                    if self.fps != round(rate(s)) and any(
                        x.sound or x.kind == "MOVIE" for x in s.bae.layers
                    ):
                        raise ValueError("请在导入音视频之前设置合成帧率")
                    s.name = self.title or s.name
                    s.render.resolution_x, s.render.resolution_y = self.width, self.height
                    if self.fps != round(rate(s)):
                        s.render.fps, s.render.fps_base = self.fps, 1
                    s.frame_end = s.frame_start + self.duration - 1
                    if self.extend and old_end != s.frame_end + 1:
                        for layer in s.bae.layers:
                            if _full_length_still(layer, s.frame_start, old_end):
                                layer.end = s.frame_end + 1
                    engine.refresh(s)
                if s.render.engine != self.engine:
                    s.render.engine = self.engine
                s.render.film_transparent = self.transparent
                if self.properties.is_property_set("scene_profiles"):
                    icc_fx.set_compensation(self.scene_profiles)
                workspace.refresh_camera(ctx)
            elif self.kind in {"layer_settings", "stretch"} and r and r.obj:
                if r.locked:
                    raise ValueError("图层已锁定")
                old = Span.read(r)
                if self.kind == "layer_settings":
                    offset = timeline_offset(s)
                    new = Span(self.start + offset, self.end + offset, old.origin, old.stretch)
                    new.retime(self.percent)
                    bounds = new.bounds(r.media_length)
                    if not r.remap and bounds and (new.first < bounds[0] or new.end > bounds[1]):
                        raise ValueError("超出素材时长，请调整入点或出点")
                    original = r.obj.parent.name if r.obj.parent else ""
                    source = next(
                        (a for a in s.bae.layers if a.obj and a.obj.name == self.matte_source), None
                    )
                    update_matte = self.matte_mode != r.matte_mode or (
                        self.matte_mode != "NONE" and (not source or source.name != r.matte_id)
                    )
                    if update_matte:
                        blending.validate(s, r, source, self.matte_mode)
                    if original != self.parent:
                        parent = next(
                            (a for a in s.bae.layers if a.obj and a.obj.name == self.parent), None
                        )
                        if self.parent and not parent:
                            raise ValueError("父级必须是当前合成中的图层")
                        engine.set_parent(r, parent)
                    if self.properties.is_property_set("accept_lights"):
                        materials.set_accepts_lights(r, self.accept_lights)
                    r.obj.name = self.title or r.obj.name
                    if (r.kind == "CAMERA" and r.obj.data.type in {"ORTHO", "PERSP"}
                            and self.properties.is_property_set("projection")):
                        r.obj.data.type = self.projection
                    if r.obj.type == "LIGHT":
                        lighting.apply(self, r.obj.data)
                    if r.obj.type == "FONT":
                        from . import text_edit

                        if r.obj.data.body != self.body:
                            r.obj.data.body = self.body
                        text_edit.sync(r)
                    if r.kind in {"TEXT", "SOLID", "MESH", "SHAPE", "GEOMETRY"} and materials.tree_for(
                        r.obj
                    ):
                        r.obj.color = (*self.color, r.obj.color[3])
                    r.clipping = self.clipping
                    r.preserve_alpha = self.preserve_alpha
                    if update_matte:
                        blending.set_matte(s, r, source, self.matte_mode)
                    engine.change_span(s, r, new)
                hold = self.hold if self.kind == "stretch" else "in"
                new = Span.read(r).retime(self.percent, hold, s.frame_current_final)
                if new != Span.read(r):
                    from . import canvas

                    canvas.key_selection.clear()
                    engine.change_span(s, r, new)
            elif self.kind in {"source_rename", "source_folder", "source_remove"}:
                from . import project

                entry = project.items().get(self.uid)
                label = self.title.strip()
                if self.kind == "source_remove":
                    if s.bae.source_view in project.selection(s):
                        from . import footage

                        footage.close(ctx)
                    project.remove(project.selection(s))
                    project.select(s, "")
                elif not label:
                    raise ValueError("请输入名称")
                elif self.kind == "source_folder":
                    parent = self.uid if entry and entry.kind == "FOLDER" else ""
                    created = project.folder(s, label, parent=parent)
                    project.select(s, created.name)
                    s.bae.project_filter = ""
                    if parent:
                        project.organize(s, [created.name], parent)
                elif entry:
                    if entry.scene:
                        entry.scene.name = label
                    else:
                        entry.asset.label = label
            elif self.kind == "project_search":
                s.bae.project_filter = self.title.strip()
                s.bae.inspector_scroll = 0
            elif self.kind == "layer_search":
                s.bae.layer_filter = self.title.strip()
                s.bae.scroll = 0
            elif self.kind == "search":
                s.bae.query = self.title.strip()
                s.bae.library_scroll = 0
                if not workspace.node_area(ctx):
                    s.bae.folded = "|".join(key for key in s.bae.folded.split("|") if key != "dock:library")
                    s.bae.dock_motion = False
            elif self.kind == "goto":
                first, stop = timeline_bounds(s)
                s.frame_set(max(first, min(stop - 1, self.pos + first)) if s.bae.scope else self.pos)
            elif self.kind == "nest":
                from . import sequences

                sequences.nest(s, self.title or "预合成")
        except (ValueError, RuntimeError) as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}
        finish(ctx)
        return {"FINISHED"}


class BAE_OT_color(bpy.types.Operator):
    bl_idname = "bae.color"
    bl_label = "编辑效果颜色"
    bl_options = {"UNDO"}
    uid: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    tag: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    color: FloatVectorProperty(
        name="颜色", size=4, subtype="COLOR", min=0, soft_max=1, default=(1, 1, 1, 1), options={"SKIP_SAVE"}
    )

    def channel(self, ctx):
        if not self.uid:
            from . import toolbar

            return toolbar.setting(ctx.scene.bae, self.tag)
        row = ctx.scene.bae.layers.get(self.uid)
        if not row or row.locked or not row.obj:
            return None
        ch = animation.resolve(row, self.tag)
        return ch if ch and ch.is_color else None

    def invoke(self, ctx, event):
        ch = self.channel(ctx)
        if not ch:
            return {"CANCELLED"}
        self.original = tuple(ch.values())
        self.color = (*self.original, 1)[:4]
        return ctx.window_manager.invoke_props_dialog(self, width=295, title=ch.label, confirm_text="确定")

    def draw(self, ctx):
        self.layout.template_color_picker(self, "color", value_slider=True)
        self.layout.prop(self, "color", text="颜色")
        self.layout.prop(self, "color", index=3, text="不透明度", slider=True)

    def apply_color(self, ctx, values, commit=False):
        ch = self.channel(ctx)
        if not ch:
            return False
        for index in ch.indices:
            ch.set(index, values[index])
        if commit:
            armed = {fc.array_index for fc in ch.fcurves()}
            if armed:
                for i in armed:
                    ch.insert(ctx.scene.frame_current, i)
        ch.owner.update_tag()
        workspace.redraw(ctx)
        return True

    def check(self, ctx):
        return self.apply_color(ctx, self.color)

    def cancel(self, ctx):
        if hasattr(self, "original"):
            self.apply_color(ctx, self.original)

    def execute(self, ctx):
        if not self.apply_color(ctx, self.color, True):
            return {"CANCELLED"}
        finish(ctx, sync=False)
        return {"FINISHED"}


class BAE_OT_controller(bpy.types.Operator):
    bl_idname = "bae.controller"
    bl_label = "编辑表达式控制"
    bl_options = {"UNDO"}
    uid: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    ident: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    title: StringProperty(name="名称", options={"SKIP_SAVE"})
    options: StringProperty(name="菜单项", options={"SKIP_SAVE"})

    def invoke(self, ctx, event):
        from . import expressions

        row = ctx.scene.bae.layers.get(self.uid)
        if not row or row.locked:
            return {"CANCELLED"}
        item = expressions.find(row.obj, self.ident)
        if not item:
            return {"CANCELLED"}
        self.title = item["name"]
        self.dropdown = "options" in item and item.get("preset") != "P04.08"
        self.options = "、".join(item.get("options", []))
        return ctx.window_manager.invoke_props_dialog(self, width=330, confirm_text="确定")

    def draw(self, ctx):
        self.layout.prop(self, "title")
        if self.dropdown:
            self.layout.prop(self, "options")
            self.layout.label(text="用顿号分隔菜单项，按顺序从 1 开始编号")

    def execute(self, ctx):
        from . import expressions

        row = ctx.scene.bae.layers.get(self.uid)
        if not row or row.locked:
            return {"CANCELLED"}
        try:
            expressions.configure(row.obj, self.ident, self.title, self.options.split("、"))
        except ValueError as e:
            self.report({"WARNING"}, str(e))
            return {"CANCELLED"}
        finish(ctx, sync=False)
        return {"FINISHED"}


class BAE_OT_lettering(bpy.types.Operator):
    bl_idname = "bae.lettering"
    bl_label = "编辑文字"
    bl_options = {"UNDO"}
    uid: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    modifier: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    body: StringProperty(name="文字", options={"SKIP_SAVE"})
    prefix: StringProperty(name="前缀", options={"SKIP_SAVE"})
    suffix: StringProperty(name="后缀", options={"SKIP_SAVE"})
    font: StringProperty(name="字体", options={"SKIP_SAVE"})
    words: StringProperty(name="词语", options={"SKIP_SAVE"})

    def find(self, ctx):
        row = ctx.scene.bae.layers.get(self.uid)
        m = row.obj.modifiers.get(self.modifier) if row and row.obj and not row.locked else None
        return m.node_group if m and m.type == "NODES" else None

    def invoke(self, ctx, event):
        t = self.find(ctx)
        if not t:
            return {"CANCELLED"}
        n = t.nodes["BA.Letters"]
        f = n.inputs["Font"].default_value
        self.font = f.name if f else ""
        self.words = t.get("bae_dictionary", "")
        for key, attr in (("文字", "body"), ("前缀", "prefix"), ("后缀", "suffix")):
            entry = t.nodes.get("BA." + key)
            if entry:
                setattr(self, attr, entry.string)
        return ctx.window_manager.invoke_props_dialog(self, width=360, confirm_text="确定")

    def draw(self, ctx):
        t = self.find(ctx)
        layout = self.layout
        if t and t.nodes.get("BA.文字"):
            layout.prop(self, "body")
        if t and t.nodes.get("BA.前缀"):
            layout.prop(self, "prefix")
            layout.prop(self, "suffix")
        if t and t.get("bae_dictionary"):
            layout.prop(self, "words")
            layout.label(text="不同词语之间用顿号分隔")
        layout.prop_search(self, "font", bpy.data, "fonts")

    def execute(self, ctx):
        from . import lettering

        t = self.find(ctx)
        if not t:
            return {"CANCELLED"}
        f = bpy.data.fonts.get(self.font)
        if not f:
            self.report({"WARNING"}, "请选择字体")
            return {"CANCELLED"}
        if t.get("bae_dictionary"):
            words = [word.strip() for word in self.words.split("、") if word.strip()]
            if not words:
                self.report({"WARNING"}, "请至少填写一个词")
                return {"CANCELLED"}
            t["bae_dictionary"] = "、".join(words)
        t.nodes["BA.Letters"].inputs["Font"].default_value = f
        for key, attr in (("文字", "body"), ("前缀", "prefix"), ("后缀", "suffix")):
            entry = t.nodes.get("BA." + key)
            if entry:
                entry.string = getattr(self, attr)
        if t.get("bae_lettering") in {"P20.02", "P20.07"}:
            obj = ctx.scene.bae.layers[self.uid].obj
            obj.data.body = self.body
            obj.data.font = f
        lettering.populate(t)
        finish(ctx, sync=False)
        return {"FINISHED"}


class BAE_OT_color_table(bpy.types.Operator):
    bl_idname = "bae.color_table"
    bl_label = "选择颜色映射文件"
    bl_options = {"UNDO"}
    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})
    filter_glob: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    uid: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    fx: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    kind: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    targets: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    before: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    slot: StringProperty(options={"SKIP_SAVE", "HIDDEN"})

    def find(self, ctx):
        row = ctx.scene.bae.layers.get(self.uid)
        if not row or row.locked or not row.obj:
            raise ValueError("图层不可用")
        effect = None
        if self.fx:
            effect = next((n for n in materials.effects(row.obj) if n.get("bae_fx") == self.fx), None)
            if not effect:
                raise ValueError("效果已删除")
            self.kind = effect.get("kind", "")
            if self.kind == "LUMETRI" and self.slot in {"Input", "Look"}:
                self.kind = "LUT"
        if self.kind not in {"AMP", "LUT"}:
            raise ValueError("此效果不支持载入映射")
        return row, effect

    def invoke(self, ctx, event):
        from . import color_tables

        try:
            self.find(ctx)
        except ValueError as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}
        self.filter_glob = ";".join("*." + ext for ext in color_tables.EXTS[self.kind])
        ctx.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        from . import color_tables

        new = None
        try:
            row, fx = self.find(ctx)
            name, data = color_tables.read(self.filepath, self.kind)
            if self.targets and not fx:
                from . import fx_apply

                code = "E06.28" if self.kind == "AMP" else "E21.00"
                fx_apply.apply(
                    ctx, (code,), targets=self.targets.split("|"), table=(name, data), before=self.before
                )
                return {"FINISHED"}
            if not fx:
                new = fx = materials.add(row.obj, self.kind)
            color_tables.apply(fx, name, data, self.slot)
        except (ValueError, OSError, RuntimeError) as exc:
            if new:
                materials.change(row.obj, new["bae_fx"], "delete")
            self.report({"WARNING"}, str(exc) if isinstance(exc, ValueError) else "载入映射失败")
            return {"CANCELLED"}
        ctx.scene.bae.tab = "FX"
        if not self.slot:
            ctx.scene.bae.inspector_scroll = 0
        finish(ctx)
        return {"FINISHED"}


class BAE_OT_mesh_options(bpy.types.Operator):
    bl_idname = "bae.mesh_options"
    bl_label = "变形设置"
    bl_options = {"UNDO"}
    uid: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    modifier: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    rows: IntProperty(name="行数", min=1, max=31, default=4, options={"SKIP_SAVE"})
    columns: IntProperty(name="列数", min=1, max=31, default=4, options={"SKIP_SAVE"})
    quality: IntProperty(name="品质", min=2, max=7, default=5, options={"SKIP_SAVE"})

    def find(self, ctx):
        row = ctx.scene.bae.layers.get(self.uid)
        return row.obj.modifiers.get(self.modifier) if row and row.obj and not row.locked else None

    def invoke(self, ctx, event):
        mod = self.find(ctx)
        if not mod:
            return {"CANCELLED"}
        t = mod.node_group
        self.has_mesh = bool(t.get("bae_grid"))
        if self.has_mesh:
            self.columns, self.rows = t["bae_grid"]
        self.quality = t.get("bae_quality", 5)
        return ctx.window_manager.invoke_props_dialog(self, width=320, title=mod.name, confirm_text="确定")

    def draw(self, ctx):
        if self.has_mesh:
            self.layout.prop(self, "rows")
            self.layout.prop(self, "columns")
            self.layout.label(text="更改行列数会按原关键帧重新取样并线性插值")
        self.layout.prop(self, "quality", slider=True)

    def execute(self, ctx):
        from . import warp

        mod = self.find(ctx)
        if not mod:
            return {"CANCELLED"}
        try:
            warp.resize(mod, self.columns, self.rows, self.quality)
        except ValueError as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}
        finish(ctx, sync=False)
        return {"FINISHED"}


CLASSES = [
    BAE_OT_lettering,
    BAE_OT_color_table,
    curve_files.BAE_OT_curve_file,
    icc_fx.BAE_OT_profile,
    BAE_OT_mesh_options,
    BAE_OT_controller,
    BAE_OT_color,
    BAE_OT_start,
    BAE_OT_load,
    BAE_FH_media,
    BAE_OT_create,
    BAE_MT_shapes,
    BAE_MT_fields,
    BAE_MT_new,
    BAE_OT_dialog,
]
