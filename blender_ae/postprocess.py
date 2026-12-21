# SPDX-License-Identifier: GPL-3.0-or-later
"""Native scene-compositor layers, independent of the 3D scene.

The 5.3 Scene Effects stack is authoritative; groups are genuine Blender
CompositorNodeTree datablocks. Existing mesh-backed AE rows are not migrated
automatically. Internal node values are editable and animatable in the node editor.
"""
from types import SimpleNamespace
from time import monotonic

import bpy
from bpy.props import EnumProperty, FloatProperty, FloatVectorProperty, StringProperty

TAG = "bae_post_effect"
TITLES = {"SOLID": "纯色叠加", "ADJUST": "调整图层"}


def effects(scene):
    return [e for e in scene.compositor_effects if e.node_group and e.node_group.get(TAG)]


def managed(effect):
    return bool(effect.node_group and (effect.node_group.get("bae_layer_stack") or effect.node_group.get("bae_adjust")))


def ensure_order(scene):
    """Generated legacy composition must precede new post layers.
    Preserve the native order of post layers, and do not recreate any effect.
    """
    if not effects(scene):
        return
    for effect in list(scene.compositor_effects):
        if not managed(effect):
            continue
        current = list(scene.compositor_effects)
        first_post = next(i for i, e in enumerate(current) if e.node_group and e.node_group.get(TAG))
        if current.index(effect) > first_post:
            with bpy.context.temp_override(scene=scene):
                result = bpy.ops.scene.move_compositor_effect_to_index(name=effect.name, index=first_post)
            if "FINISHED" not in result:
                raise RuntimeError("无法整理合成器图层顺序")


def make_tree(kind, name, color=(.16, .42, .88, 1), opacity=1.0):
    """One valid native effect group; no objects, meshes or materials."""
    tree = bpy.data.node_groups.new(name, "CompositorNodeTree")
    try:
        tree.interface.new_socket(name="Image", in_out="INPUT", socket_type="NodeSocketColor")
        tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        tree.allow_usage_in_scene_compositor_effect = True
        tree[TAG] = kind
        src = tree.nodes.new("NodeGroupInput")
        src.location = (-520, 0)
        out = tree.nodes.new("NodeGroupOutput")
        out.location = (440, 0)
        if kind == "SOLID":
            solid = tree.nodes.new("CompositorNodeRGB")
            solid.label = "纯色 / Color"
            solid.location = (-520, -200)
            solid.outputs[0].default_value = color
            merge = tree.nodes.new("CompositorNodeAlphaOver")
            merge.label = "不透明度 / Opacity"
            merge.location = (80, 0)
            merge.inputs["Factor"].default_value = opacity
            tree.links.new(src.outputs[0], merge.inputs["Background"])
            tree.links.new(solid.outputs[0], merge.inputs["Foreground"])
            tree.links.new(merge.outputs[0], out.inputs[0])
        elif kind == "ADJUST":
            grade = tree.nodes.new("CompositorNodeBrightContrast")
            grade.label = "调整 / Add effects here"
            grade.location = (-240, 60)
            grade.inputs["Brightness"].default_value = 0
            grade.inputs["Contrast"].default_value = 0
            tree.links.new(src.outputs[0], grade.inputs[0])
            merge = tree.nodes.new("ShaderNodeMix")
            merge.data_type = "RGBA"
            merge.label = "不透明度 / Opacity"
            merge.location = (100, 0)
            merge.inputs[0].default_value = opacity
            tree.links.new(src.outputs[0], merge.inputs[6])
            tree.links.new(grade.outputs[0], merge.inputs[7])
            tree.links.new(merge.outputs[2], out.inputs[0])
        else:
            raise ValueError(kind)
        return tree
    except Exception:
        bpy.data.node_groups.remove(tree)
        raise


def create(scene, kind, name="", color=(.16, .42, .88, 1), opacity=1.0):
    tree = make_tree(kind, name or TITLES[kind], color, opacity)
    effect = None
    try:
        effect = scene.compositor_effects.new(name or TITLES[kind])
        effect.node_group = tree
        effect.enable_for_render = True
        effect.enable_for_preview = True
        scene.compositor_effects.active = effect
        ensure_order(scene)
    except Exception:
        if effect:
            scene.compositor_effects.remove(effect)
        if not tree.users:
            bpy.data.node_groups.remove(tree)
        raise
    return effect


def open_editor(ctx, effect=None):
    from . import workspace

    scene = ctx.scene
    if not effect:
        records = effects(scene)
        active = scene.compositor_effects.active
        effect = active if active in records else (records[-1] if records else None)
    if not effect:
        # Explicitly offer creation instead of silently changing the project.
        bpy.ops.wm.call_menu(name="BAE_MT_post")
        return
    scene.compositor_effects.active = effect
    if workspace.here(ctx):
        workspace.show_nodes(ctx, effect.node_group)
        area = workspace.node_area(ctx)
        if area:
            sp = area.spaces.active
            sp.pin = False
            sp.node_tree_sub_type = "SCENE"
            sp.show_region_ui = True

            def present():
                if area not in list(bpy.context.screen.areas) or area.type != "NODE_EDITOR":
                    return
                sidebar = next((r for r in area.regions if r.type == "UI"), None)
                if sidebar:
                    sidebar.active_panel_category = "后期合成"
                with bpy.context.temp_override(area=area, region=workspace.region(area)):
                    bpy.ops.node.view_all()
                area.tag_redraw()

            # The general node editor performs its own initial zoom. Fit the
            # graph again after switching to the native postproduction sidebar.
            workspace.later(present, 0.35)
    else:
        # On the native compositor editor, selection follows the Scene Effects list.
        if ctx.area and ctx.area.type == "NODE_EDITOR":
            ctx.area.spaces.active.pin = False
            ctx.area.spaces.active.show_region_ui = True
    workspace.redraw(ctx)


def preview_parts(scene, include_disabled=False):
    """Adapters for the existing native GPU adjustment bridge in split renders."""
    for effect in effects(scene):
        if include_disabled or effect.enable_for_preview:
            row = SimpleNamespace(name="post:" + effect.name, title=effect.name)
            yield SimpleNamespace(mode="ADJUST", path=(), row=row, effect=effect.node_group)


_queued = set()
_stamps = {}


def _signature(scene):
    from . import node_controls
    seen = set()
    def graph(tree):
        if tree.session_uid in seen:
            return ()
        seen.add(tree.session_uid)
        children = tuple(graph(n.node_tree) for n in tree.nodes
                         if getattr(n, "node_tree", None))
        return (tree.session_uid, node_controls.fingerprint(tree),
                tuple(node_controls.values(tree).items()), children)
    return tuple((e.name, e.enable_for_preview, graph(e.node_group)) for e in effects(scene))


def preview_ready(ctx, scene):
    """Keep the native GPU adjustment bridge synchronized after node edits.
    Native helper depsgraphs must be refreshed outside POST_PIXEL drawing.
    """
    from . import live_adjust, layer_stack, workspace
    existing = live_adjust.sources(scene)
    wanted = {live_adjust.key(p): p for p in preview_parts(scene, include_disabled=True)}
    stale = any(name.startswith("post:") and name not in wanted for name in existing)
    if not wanted and not stale:
        _stamps.pop(scene.session_uid, None)
        return True
    ready = all(existing.get(name) and live_adjust.body(existing[name]) == part.effect
                for name, part in wanted.items())
    uid = scene.session_uid
    tick = monotonic()
    previous = _stamps.get(uid)
    # A single editor redraw after a socket edit may fall inside the old
    # throttle interval. Check the current graph even on that last draw.
    signature = _signature(scene)
    changed = previous is not None and signature != previous[1]
    graph_changed = changed and tuple((name, graph) for name, _, graph in signature) != tuple((name, graph) for name, _, graph in previous[1])
    _stamps[uid] = (tick, signature)
    if (not ready or changed or stale) and uid not in _queued:
        _queued.add(uid)
        def sync():
            try:
                parent = next((s for s in bpy.data.scenes if s.session_uid == uid), None)
                if parent:
                    # Scene Effects' viewport compositor caches are scoped to
                    # their auxiliary scene. Rebuild only tagged post preview
                    # scenes when a native group changed, not the parent or
                    # legacy adjustment proxies. The persistent native node
                    # group remains intact and editable.
                    if graph_changed:
                        for name, stage in list(live_adjust.sources(parent).items()):
                            if name.startswith("post:"):
                                live_adjust.remove(stage)
                    layer_stack.sync(parent)
                    for name, stage in live_adjust.sources(parent).items():
                        if name.startswith("post:"):
                            for effect in stage.compositor_effects:
                                if effect.node_group:
                                    effect.node_group.update_tag()
                            stage.update_tag()
                        stage.frame_set(parent.frame_current, subframe=parent.frame_subframe)
                        with bpy.context.temp_override(scene=stage, view_layer=stage.view_layers[0]):
                            stage.view_layers[0].update()
                    workspace.redraw()
                    # The compositor's native GPU cache can be refreshed on the
                    # following event-loop turn; redraw once more without user input.
                    workspace.later(workspace.redraw, .08)
            finally:
                _queued.discard(uid)
        workspace.later(sync)
    return ready and not graph_changed and not stale


class BAE_OT_post_add(bpy.types.Operator):
    bl_idname = "bae.post_add"
    bl_label = "新建后期图层"
    bl_options = {"UNDO"}
    kind: EnumProperty(items=[("SOLID", "纯色叠加", ""), ("ADJUST", "调整图层", "")], default="ADJUST")
    title: StringProperty(name="名称")
    color: FloatVectorProperty(name="颜色", subtype="COLOR", size=3, min=0, max=1, default=(.16,.42,.88))
    opacity: FloatProperty(name="不透明度", subtype="FACTOR", min=0, max=1, default=1)

    @classmethod
    def poll(cls, ctx):
        return bool(ctx.scene and hasattr(ctx.scene, "compositor_effects"))

    def invoke(self, ctx, event):
        self.title = TITLES[self.kind]
        return ctx.window_manager.invoke_props_dialog(self, width=340, title="新建" + self.title)

    def draw(self, ctx):
        self.layout.use_property_split = True
        self.layout.prop(self, "title")
        if self.kind == "SOLID":
            self.layout.prop(self, "color")
        self.layout.prop(self, "opacity")

    def execute(self, ctx):
        from . import workspace, layer_stack
        effect = create(ctx.scene, self.kind, self.title, (*self.color, 1), self.opacity)
        layer_stack.sync(ctx.scene)
        if not bpy.app.background and ctx.area:
            open_editor(ctx, effect)
        workspace.redraw(ctx)
        return {"FINISHED"}


class BAE_OT_post_open(bpy.types.Operator):
    bl_idname = "bae.post_open"
    bl_label = "后期合成"

    def execute(self, ctx):
        open_editor(ctx)
        return {"FINISHED"}


class BAE_OT_post_return(bpy.types.Operator):
    bl_idname = "bae.post_return"
    bl_label = "返回合成预览"

    def execute(self, ctx):
        from . import workspace
        workspace.leave_nodes(ctx)
        return {"FINISHED"}


class BAE_MT_post(bpy.types.Menu):
    bl_idname = "BAE_MT_post"
    bl_label = "后期合成"

    def draw(self, ctx):
        layout = self.layout
        layout.operator_context = "INVOKE_DEFAULT"
        for kind, title in TITLES.items():
            layout.operator("bae.post_add", text=title).kind = kind
        if effects(ctx.scene):
            layout.separator()
            layout.operator("bae.post_open", text="打开后期合成器", icon="NODE_COMPOSITING")


class BAE_PT_post(bpy.types.Panel):
    bl_space_type = "NODE_EDITOR"
    bl_region_type = "UI"
    bl_category = "后期合成"
    bl_label = "后期合成图层"

    @classmethod
    def poll(cls, ctx):
        return bool(ctx.scene and ctx.space_data.tree_type == "CompositorNodeTree"
                    and ctx.space_data.node_tree_sub_type == "SCENE" and hasattr(ctx.scene, "bae") and ctx.scene.bae.version)

    def draw(self, ctx):
        from . import workspace, layer_stack
        layout = self.layout
        row = layout.row(align=True)
        row.operator("bae.post_add", text="纯色", icon="ADD").kind = "SOLID"
        row.operator("bae.post_add", text="调整", icon="ADD").kind = "ADJUST"
        # Native scene effect panel template is registered only in the
        # Properties editor. Here use real RNA controls and native scene ops
        # rather than cloning the panel's hit-testing inside a canvas.
        stack = list(ctx.scene.compositor_effects)
        records = effects(ctx.scene)
        for i, effect in enumerate(records):
            box = layout.box()
            row = box.row(align=True)
            row.operator_context = "EXEC_DEFAULT"
            select = row.operator("scene.set_active_compositor_effect", text="",
                                  icon="NODE_COMPOSITING", depress=effect.is_active)
            select.name = effect.name
            row.prop(effect, "name", text="")
            row.operator("scene.remove_compositor_effect", text="", icon="X").name = effect.name
            row = box.row(align=True)
            row.operator_context = "EXEC_DEFAULT"
            row.prop(effect, "enable_for_preview", text="预览", toggle=True)
            row.prop(effect, "enable_for_render", text="渲染", toggle=True)
            row.separator()
            up = row.row(align=True)
            up.enabled = i > 0
            b = up.operator("scene.move_compositor_effect_to_index", text="", icon="TRIA_UP")
            b.name, b.index = effect.name, stack.index(records[i - 1]) if i > 0 else stack.index(effect)
            down = row.row(align=True)
            down.enabled = i < len(records) - 1
            b = down.operator("scene.move_compositor_effect_to_index", text="", icon="TRIA_DOWN")
            b.name, b.index = effect.name, stack.index(records[i + 1]) if i < len(records) - 1 else stack.index(effect)
            if effect.is_active:
                tree = effect.node_group
                # Use the real node sockets, so Blender's own numeric entry,
                # drag, animation and context-menu behavior works here too.
                for node in tree.nodes:
                    if tree.get(TAG) == "SOLID" and node.bl_idname == "CompositorNodeRGB":
                        box.prop(node.outputs[0], "default_value", text="颜色")
                    elif node.bl_idname == "CompositorNodeAlphaOver":
                        box.prop(node.inputs["Factor"], "default_value", text="不透明度", slider=True)
                    elif node.bl_idname == "ShaderNodeMix" and node.data_type == "RGBA":
                        box.prop(node.inputs[0], "default_value", text="不透明度", slider=True)
                    elif node.bl_idname == "CompositorNodeBrightContrast":
                        box.prop(node.inputs["Brightness"], "default_value", text="亮度")
                        box.prop(node.inputs["Contrast"], "default_value", text="对比度")
        if layer_stack.current(ctx.scene):
            layout.label(text="图层合成之后按顺序处理", icon="INFO")
        if workspace.here(ctx):
            layout.operator("bae.post_return", icon="BACK")


CLASSES = [BAE_OT_post_add, BAE_OT_post_open, BAE_OT_post_return, BAE_MT_post, BAE_PT_post]
