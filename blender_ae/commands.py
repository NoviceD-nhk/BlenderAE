# SPDX-License-Identifier: GPL-3.0-or-later
import bpy
from bpy.props import StringProperty

from . import (
    animation,
    canvas,
    catalog,
    engine,
    fx_apply,
    fx_stack,
    live_mix,
    materials,
    model,
    motion_color,
    motion_easing,
    motion_focus,
    motion_tools,
    property_groups,
    workspace,
)
from .dialogs import finish
from .timing import Span, timeline_bounds

OK = {"FINISHED"}
UI = {"CANCELLED"}


def zoom(ctx, times, centre=None):
    s = ctx.scene
    p = s.bae
    start, stop = timeline_bounds(s)
    n = max(1, stop - start)
    c = canvas.current(ctx)
    if c and c.track and centre is not None:
        f = c.track.frame(centre)
        ratio = (centre - c.track.left) / max(1, c.track.right - c.track.left)
    else:
        f = s.frame_current
        ratio = 0.5
    p.zoom = min(max(1, p.zoom * times), max(1, n / 3))
    p.view_start = max(start, min(stop - n / p.zoom, f - n / p.zoom * ratio))


def set_work(s, side, t):
    start, stop = timeline_bounds(s)
    if not s.use_preview_range:
        s.use_preview_range = True
        s.frame_preview_start, s.frame_preview_end = start, stop - 1
    if side == "in":
        s.frame_preview_start = max(start, min(t, s.frame_preview_end))
    else:
        s.frame_preview_end = min(stop - 1, max(t, s.frame_preview_start))


def show_props(s, key, append=False, previous=None):
    rows = model.selection(s)
    if not rows:
        rows = [r for r in s.bae.layers if r.folder == s.bae.scope]
    if key in {"D", "W"}:
        from . import levels

        rows = [r for r in rows if levels.present(r)]
    if previous:
        for r in rows:
            if r.name in previous:
                r.expanded = previous[r.name]
    opened = any(key in r.expanded for r in rows)
    for r in rows:
        r.hidden_props = ""
        if key in property_groups.FILTERS:
            r.closed_groups = ""
        if append:
            r.expanded = r.expanded.replace(key, "") + ("" if opened else key)
        else:
            r.expanded = "" if r.expanded == key else key
    s.bae.scroll = 0
    focus = model.active(s)
    if focus:
        s.bae.scroll = max(0, (s.bae.layers.find(focus.name) - 3) * 22)
    canvas.key_selection.clear()


def run(ctx, cmd, report):
    try:
        return _run(ctx, cmd)
    except (ValueError, RuntimeError, KeyError, TypeError, ReferenceError, OSError) as exc:
        import traceback

        if isinstance(exc, ValueError):
            msg = str(exc)
        else:
            traceback.print_exc()
            msg = "操作未完成，请检查选择、材质或当前编辑模式"
        report({"WARNING"}, msg)
        return UI
    finally:
        workspace.redraw(ctx)


def _run(ctx, cmd):
    op, *args = cmd
    s = ctx.scene
    p = s.bae
    r = model.active(s)
    t = s.frame_current
    if op in {"new_shot", "ripple"}:
        if op == "new_shot":
            bpy.ops.bae.shot("INVOKE_DEFAULT")
        else:
            bpy.ops.bae.ripple("INVOKE_DEFAULT")
        return UI
    if op in {"ungroup", "visit_shot"}:
        from . import sequences
        if op == "ungroup":
            sequences.dissolve(s, r)
            canvas.status["text"] = "已解除集合，保留原控制器和动画"
        else:
            target = p.layers[args[0]]
            model.select(s, target, sync=False)
            s.frame_set(args[1])
        finish(ctx)
        return OK
    if op == "track_menu":
        from . import track_points
        track_points.show_menu(ctx)
        return UI
    if op == "pin_remove":
        from . import point_tools

        if args:
            row = p.layers.get(args[0])
            tags = [args[1]]
        else:
            row = r
            tags = point_tools.pin_selection(r) if r and point_tools.state.get("uid") == r.name else []
        point_tools.remove_selected(ctx, row, tags)
        return OK
    if op == "puppet":
        from . import point_tools, puppet_ui

        if args[0] == "END":
            point_tools.stop(s)
            return UI
        return OK if puppet_ui.start(ctx, *args) else UI
    if op == "motion_ease":
        return OK if motion_easing.action(ctx, *args) else UI
    if op == "anchor_range":
        p.anchor_range = args[0]
        p.motion_page = "HOME"
        return UI
    if op == "motion_color":
        return OK if motion_color.action(ctx, *args) else UI
    if op == "focus_motion":
        return OK if motion_focus.action(ctx, *args) else UI
    if op == "motion_tool":
        return OK if motion_tools.start(ctx, *args) else UI
    if op == "motion_option" and args[0] in {
        "motion_graph",
        "motion_anchor",
        "motion_sliders",
        "motion_shortcuts",
        "motion_strip",
    }:
        field = args[0]
        setattr(p, field, not getattr(p, field))
        return OK
    if op == "motion_page":
        p.motion_page = args[0]
        return UI
    if op in {"fx_stack", "fx_reset", "fx_color", "fx_popup"}:
        if op != "fx_stack":
            if not r or not r.obj or r.locked:
                return UI
            fx_stack.select(s, r, args[0])
            if op == "fx_reset":
                fx_stack.focus(p, r, [args[0]])
            args = [{"fx_reset": "reset", "fx_color": "labels", "fx_popup": "menu"}[op]]
        return OK if fx_stack.run(ctx, *args) else UI
    if op == "tone_action" and r and r.obj and not r.locked:
        from . import curve_editor

        if curve_editor.action(ctx, r, *args):
            finish(ctx, sync=False)
            return OK
        return UI
    if op == "hist_channels" and r and r.obj:
        n = next((fx for fx in materials.effects(r.obj) if fx["bae_fx"] == args[0]), None)
        if n:
            n["bae_hist_colors"] = not n.get("bae_hist_colors", True)
        return UI
    if op in {"strip_label", "strip_color"}:
        from . import timeline

        row = p.layers.get(args[0])
        if not row or row.locked:
            return UI
        if op == "strip_label":
            if not row.selected:
                model.select(s, row)

            def labels(menu, context):
                def button(title, value, icon="NONE"):
                    b = menu.layout.operator("bae.action", text=title, icon=icon)
                    b.action, b.uid, b.option = "strip_color", row.name, value

                button("选择标签组", "SELECT", "RESTRICT_SELECT_OFF")
                menu.layout.separator()
                button("按图层类型", "", "FILE_REFRESH")
                for i, (title, color) in enumerate(timeline.COLORS, 1):
                    button(
                        title + ("  ✓" if color == row.strip_color else ""), color, f"STRIP_COLOR_{i:02d}"
                    )

            ctx.window_manager.popup_menu(labels, title="标签颜色")
            return UI
        if args[1] == "SELECT":
            model.select_ids(
                s,
                [r.name for r in p.layers if timeline.strip_color(r) == timeline.strip_color(row)],
                focus=row.name,
            )
            canvas.key_selection.clear()
            return UI
        if not args[1] or args[1] in {v for _, v in timeline.COLORS}:
            for target in model.selection(s, unlocked=True) if row.selected else [row]:
                target.strip_color = args[1]
            return OK
        return UI
    if op in {"layer_select", "layer_reorder", "layer_reveal", "select_children", "invert_layers"}:
        from . import timeline

        if op == "layer_select":
            timeline.arrange(ctx, *args)
        elif op == "layer_reorder":
            if model.reorder(s, direction=args[0], edge=args[1]):
                engine.refresh(s)
                selected = model.selection(s)
                timeline.reveal(ctx, selected[0 if args[0] < 0 else -1].name)
                finish(ctx)
                return OK
        elif op == "layer_reveal":
            first = next((r for _, r in timeline.listing(p) if r.selected), None)
            if first:
                timeline.reveal(ctx, first.name, top=True)
        else:
            parents = {r.obj for r in model.selection(s) if r.obj}
            model.select_ids(
                s,
                [
                    row.name
                    for row in p.layers
                    if not row.locked
                    and (
                        not row.selected
                        if op == "invert_layers"
                        else row.selected or row.obj and row.obj.parent in parents
                    )
                ],
            )
            canvas.key_selection.clear()
        return UI
    if op in {"lock_layers", "unlock_all", "layer_eyes", "solo_only"}:
        from . import blending, levels

        selected = model.selection(s, unlocked=True)
        if op == "unlock_all":
            for row in p.layers:
                row.locked = False
        elif op == "lock_layers":
            for row in selected:
                row.locked = True
            model.select(s, None, sync=False)
            canvas.key_selection.clear()
        elif op == "solo_only":
            target = p.layers[args[0]]
            if target.locked:
                return UI
            active = not target.solo or any(row.solo and row.name != target.name for row in p.layers)
            for row in p.layers:
                row.solo = active and row.name == target.name
        else:
            for row in selected:
                if row.kind != "SOUND":
                    levels.toggle(row, "enabled")
        engine.refresh(s)
        finish(ctx)
        return OK
    if op == "clear_parts":
        canvas.key_selection.clear()
        fx_stack.focus(p, r, [])
        return UI
    if op in {"layer_cut", "layer_copy", "layer_paste", "layer_here"}:
        from . import layer_clip

        if op in {"layer_copy", "layer_cut"}:
            count = layer_clip.copy(s, cut=op == "layer_cut")
            if op == "layer_copy":
                canvas.status["text"] = f"已复制 {count} 个图层"
                return UI
            canvas.status["text"] = f"已剪切 {count} 个图层"
        else:
            created = layer_clip.paste(s, at=t if op == "layer_here" else None)
            canvas.status["text"] = f"已粘贴 {len(created)} 个图层"
            p.scroll = max(0, (p.layers.find(created[0]) - 3) * 22)
        canvas.key_selection.clear()
        finish(ctx)
        return OK
    if op in {
        "key_copy",
        "key_cut",
        "key_paste",
        "key_reverse",
        "key_nudge",
        "property_click",
        "key_adjacent",
    }:
        from . import keys

        if op == "property_click":
            p.graph_focus = ""
            p.graph_span = 0
            if args[1].startswith("pin:") and not args[2]:
                from . import point_tools

                point_tools.focus_pin(s, p.layers[args[0]], args[1])
            keys.property_click(s, *args)
            return UI
        if op == "key_adjacent":
            keys.adjacent(s, args[0])
            return UI
        if op in {"key_copy", "key_cut"}:
            keys.copy(s)
            if op == "key_cut":
                return _run(ctx, ("delete",))
            return UI
        if op == "key_nudge":
            keys.key_nudge(s, args[0])
        else:
            keys.paste(s, reverse=op == "key_reverse")
        finish(ctx)
        return OK
    if op == "key_jump":
        from . import keys

        keys.jump_visible(s, args[0])
        return UI
    if op in {"ease", "ease_in", "ease_out"} and canvas.key_selection:
        from . import keys

        keys.ease(s, op)
        finish(ctx)
        return OK
    if op == "footage":
        from . import footage

        return footage.action(ctx, args[0])
    if op.startswith("source_"):
        from . import project_ops

        return project_ops.run(ctx, op, args)
    if p.source_view and op in {"enter", "back", "nest", "camera_view", "leave_nodes", "sample", "play"}:
        from . import footage

        footage.close(ctx)
    if op in {"new_mark", "edit_mark", "remove_mark"}:
        from . import markers

        if op == "new_mark":
            markers.add(s)
        elif op == "edit_mark":
            uid = args[0] if args else (r.name if r else "")
            key = args[1] if len(args) > 1 else ""
            selected = markers.target(s, uid)
            if not key:
                key = next((m["id"] for m in markers.marks(selected, s) if abs(m["time"] - t) < 0.001), "")
            bpy.ops.bae.marker("INVOKE_DEFAULT", uid=uid, key=key)
            return UI
        else:
            markers.remove(s, *args)
        finish(ctx, sync=False)
        return OK
    if op in {"parameter", "bind"}:
        from . import expressions

        row = p.layers.get(args[0])
        if not row or not row.obj or row.locked:
            return UI
        if op == "parameter":
            expressions.menu(ctx, row, *args[1:])
            return UI
        expressions.bind(s, row, args[1])
        finish(ctx, sync=False)
        return OK
    if op == "cine":
        from . import cineware

        cineware.action(s, r, *args)
        finish(ctx)
        return OK
    if op == "shading":
        from . import preview

        preview.set_shading(ctx, args[0])
        return UI
    if op == "viewer":
        from . import toolbar

        toolbar.choose(ctx, *args)
        return UI
    if op == "track":
        from . import tracking

        task, _, target = args[1].partition("|")
        if tracking.action(ctx, r, args[0], task, target):
            finish(ctx)
            return OK
        return UI
    if op == "fit_fx":
        if not r or not r.obj or r.locked:
            return UI
        from . import enhance

        enhance.fit(s, r, args[0], int(args[1]))
        finish(ctx, sync=False)
        return OK
    if op == "lettering":
        bpy.ops.bae.lettering("INVOKE_DEFAULT", uid=args[0], modifier=args[1])
        return UI
    if op == "icc":
        from . import icc_fx

        if icc_fx.action(ctx, r, *args):
            finish(ctx)
            return OK
        return UI
    if op == "reset_hsl":
        from . import curve_files, grade_hsl

        grade_hsl.reset(curve_files.effect(ctx, *args), s.frame_current_final)
        finish(ctx, sync=False)
        return OK
    if op == "clear_table":
        from . import color_tables

        row = p.layers.get(args[0])
        if row and not row.locked:
            for n in materials.effects(row.obj):
                if n.get("bae_fx") == args[1]:
                    color_tables.reset(n, args[2])
                    finish(ctx, sync=False)
                    return OK
        return UI
    if op == "table":
        bpy.ops.bae.color_table(
            "INVOKE_DEFAULT", uid=args[0], fx=args[1], slot=args[2] if len(args) > 2 else ""
        )
        return UI
    if op == "mesh_options":
        bpy.ops.bae.mesh_options("INVOKE_DEFAULT", uid=args[0], modifier=args[1])
        return UI
    if op == "sample_color":
        bpy.ops.bae.sample_color("INVOKE_DEFAULT", uid=args[0], tag=args[1])
        return UI
    if op == "color":
        bpy.ops.bae.color("INVOKE_DEFAULT", uid=args[0], tag=args[1])
        return UI
    if op in {"check_value", "pick_value", "set_value"}:
        row = p.layers.get(args[0])
        if not row or row.locked:
            return UI
        tag = args[1].rsplit("|", 1)[0] if op == "set_value" else args[1]
        channel = animation.resolve(row, tag)
        if not channel:
            return UI
        if op == "pick_value" and channel.choices:

            def draw(menu, context):
                for i, name in enumerate(channel.choices, 1):
                    if name == "—":
                        menu.layout.separator()
                        continue
                    b = menu.layout.operator(
                        "bae.action", text=name, icon="CHECKMARK" if channel.values()[0] == i else "NONE"
                    )
                    b.action = "set_value"
                    b.uid = row.name
                    b.option = f"{tag}|{i}"

            ctx.window_manager.popup_menu(draw, title=channel.label)
            return UI
        if op == "check_value" and channel.boolean:
            value = 1 - int(channel.values()[0])
        elif op == "set_value" and channel.choices:
            value = int(args[1].rsplit("|", 1)[1])
            if not 1 <= value <= len(channel.choices) or channel.choices[value - 1] == "—":
                return UI
        else:
            return UI
        channel.set(0, value)
        channel.auto(t, 0)
        channel.owner.update_tag()
        finish(ctx, sync=False)
        return OK
    if op == "type_text":
        bpy.ops.bae.type_text("INVOKE_DEFAULT", uid=args[0] if args else "")
        return UI
    if op in {"font_menu", "font_refresh", "font_close", "load_font", "font_choice"}:
        from . import fonts

        if op == "font_choice":
            fonts.choose(ctx, args[0], args[1])
            return OK
        if op == "font_close":
            p.font_picker = ""
            workspace.redraw(ctx)
        elif op == "load_font":
            bpy.ops.bae.load_font("INVOKE_DEFAULT", uid=args[0])
        else:
            fonts.show(ctx, p.layers.get(args[0]), refresh=op == "font_refresh")
        return UI
    if op == "type_align":
        from . import text_edit

        row = p.layers.get(args[0])
        if not text_edit.editable(row):
            return UI
        row.obj.data.align_x = args[1]
        text_edit.sync(row, ensure=False)
        finish(ctx, sync=False)
        return OK
    if op in {"search", "project_search", "layer_search", "font_search"}:
        bpy.ops.bae.search_inline("INVOKE_DEFAULT", scope=op)
        return UI
    if op in {
        "settings",
        "new_comp",
        "layer_settings",
        "goto",
        "help",
        "nest",
        "stretch",
    }:
        if op in {"layer_settings", "stretch"} and not (args or r):
            return UI
        bpy.ops.bae.dialog("INVOKE_DEFAULT", kind=op, uid=args[0] if args else (r.name if r else ""))
        return UI
    if op in {"camera_channels", "camera_move"}:
        from . import camera_motion, toolbar

        if op == "camera_move" and args[0] == p.pointer:
            toolbar.choose(ctx, "SELECT")
            return UI
        new_layer = bool(s.camera and s.camera.get("bae_main_view"))
        camera_motion.focus(ctx)
        if op == "camera_move":
            toolbar.choose(ctx, args[0])
            canvas.status["text"] = camera_motion.TIPS[args[0]]
        return OK if new_layer else UI
    if op == "parent_drop":
        uid, dest = args
        source = p.layers.get(uid)
        parent = p.layers.get(dest) if dest else None
        if not source or source.locked or (dest and (not parent or not parent.obj)):
            return UI
        batch = model.selection(s, unlocked=True) if source.selected else [source]
        batch = [row for row in batch if row.obj and row.kind != "SOUND" and row != parent]
        # Validate the entire selection before modifying the first object.
        for row in batch:
            engine.validate_parent(row, parent)
        for row in batch:
            engine.set_parent(row, parent)
        finish(ctx)
        return OK
    if op in {"pick_parent", "pick_matte", "set_parent", "set_matte"}:
        from . import blending

        row = p.layers.get(args[0])
        if not row or not row.obj or row.locked:
            raise ValueError("请先解锁图层")
        if op.startswith("pick_"):
            title = {"pick_parent": "父级和链接", "pick_matte": "轨道遮罩"}[op]

            def draw(menu, context):
                layout = menu.layout

                def choice(text, action, value, current):
                    b = layout.operator("bae.action", text=text, icon="CHECKMARK" if current else "NONE")
                    b.action = action
                    b.uid = row.name
                    b.option = value

                matte = op == "pick_matte"
                action = "set_matte" if matte else "set_parent"
                choice("无", action, "", not (row.matte_id if matte else row.obj.parent))
                if matte and row.matte_id:
                    for value, name, _ in blending.MATTES[1:]:
                        choice(name, action, row.matte_id + "|" + value, row.matte_mode == value)
                    layout.separator()
                owner = p.layers.get(row.folder)
                if not matte and owner and owner.obj:
                    choice("上级控制器 · " + owner.title, action, owner.name, row.obj.parent == owner.obj)
                candidates = (r for r in p.layers if matte or r.folder == row.folder)
                for i, target in enumerate(candidates):
                    if not target.obj or target == row or target.kind == "SOUND":
                        continue
                    if matte and not blending.visual(target):
                        continue
                    if not matte:
                        try:
                            engine.validate_parent(row, target)
                        except ValueError:
                            continue
                    choice(
                        f"{i + 1}  {target.title}",
                        action,
                        target.name,
                        row.matte_id == target.name if matte else row.obj.parent == target.obj,
                    )

            ctx.window_manager.popup_menu(draw, title=title)
            return UI
        value = args[1]
        if op == "set_parent":
            return _run(ctx, ("parent_drop", row.name, value))
        else:
            source, _, mode = value.partition("|")
            mode = mode or (row.matte_mode if row.matte_mode != "NONE" else "ALPHA")
            blending.set_matte(s, row, p.layers.get(source) if source else None, mode if source else "NONE")
        finish(ctx)
        return OK
    if op in {"snap", "align", "stagger", "curve", "null"}:
        from . import motion

        if op == "snap":
            motion.snap(ctx, args[0])
        elif op == "align":
            motion.align(ctx, args[0])
        elif op == "curve":
            motion.shape_keys(s, args[0])
        elif op == "null":
            motion_tools.action(ctx, "null")
            return OK
        else:
            motion.stagger(s)
        finish(ctx)
        return OK
    if op == "preview_grid":
        p.show_grid = not p.show_grid
        if not s.render.film_transparent:
            canvas.status["text"] = "透明背景已关闭，可在合成设置中开启"
    elif op == "snapshot":
        from . import preview

        preview.scheduled.discard(s.session_uid)
        preview.thumbs[s.session_uid] = None
        canvas.status["text"] = "已选择当前画面作为项目缩略图"
    elif op == "columns":
        p.column_mode = not p.column_mode
    elif op == "parent_column":
        p.column_parent = not p.column_parent
    elif op == "graph":
        from . import graph

        graph.configure(s, *args)
    elif op == "motion_panel":
        from . import motion

        # Changing the screen while Blender iterates its areas during a mouse
        # event can invalidate the next area. Run on the next main-loop turn.
        screen = ctx.screen.as_pointer()
        def toggle_panel():
            ctx = bpy.context
            if ctx.screen and ctx.screen.as_pointer() == screen:
                area = next((a for a in ctx.screen.areas if workspace.role(a) == "MOTION"), None)
                if area:
                    with ctx.temp_override(area=area, region=workspace.region(area)):
                        motion.toggle(ctx)
        workspace.later(toggle_panel, 0)
    elif op == "beacon_demo":
        from . import beacon_demo

        ctx.window.scene = beacon_demo.create()
        canvas.status["text"] = "主时间轴可直接推拉、平移、摇摄 · V 退出运镜"
        workspace.refresh_camera(ctx)
        return OK
    elif op in {"shot_demo", "duet_demo"}:
        from . import shot_demo
        ctx.window.scene = shot_demo.duet() if op == "duet_demo" else shot_demo.create()
        canvas.status["text"] = ("双击蓝色副本进入动作源 · 右侧木偶在第 48–66 帧定格"
                                 if op == "duet_demo" else "单击镜头跳转，双击进入，拖动分界线调整切点")
        workspace.refresh_camera(ctx)
        return OK
    elif op == "sample":
        from .example import create_example

        ctx.window.scene = create_example()
        workspace.refresh_camera(ctx)
        return OK
    elif op == "create_menu":
        bpy.ops.wm.call_menu(name="BAE_MT_new")
    elif op == "context":
        bpy.ops.wm.call_menu(name="BAE_MT_layer")
    elif op == "load":
        bpy.ops.bae.load("INVOKE_DEFAULT")
    elif op == "reload_psd" and r and r.kind == "PSD":
        from . import psd

        try:
            count, skipped = psd.reload(s, r)
        except OSError:
            raise ValueError("无法读取原始 PSD 文件，请检查路径")
        canvas.status["text"] = f"已更新 {count} 个同源图层" + (
            f"，跳过 {skipped} 层（来源或边界已变化）" if skipped else ""
        )
        finish(ctx)
        return OK
    elif op == "solid":
        bpy.ops.bae.create("INVOKE_DEFAULT", form="SOLID")
        return UI
    elif op == "adjust":
        bpy.ops.bae.post_add("INVOKE_DEFAULT", kind="ADJUST")
        return UI
    elif op == "post_open":
        from . import postprocess
        postprocess.open_editor(ctx)
        return UI
    elif op in {"motion_blur", "motion_blur_master"}:
        from . import motion_blur

        if op == "motion_blur_master":
            p.motion_blur_master = not p.motion_blur_master
            canvas.status["text"] = (
                "合成运动模糊已开启" if p.motion_blur_master else "合成运动模糊已关闭，保留各图层设置"
            )
        else:
            row = p.layers.get(args[0])
            if not motion_blur.supported(row) or row.locked:
                return UI
            enabled = not row.motion_blur
            rows = model.selection(s, unlocked=True) if row.selected else [row]
            for item in rows:
                if motion_blur.supported(item):
                    item.motion_blur = enabled
            canvas.status["text"] = ("已开启图层运动模糊" if enabled else "已关闭图层运动模糊") + (
                "（合成运动模糊已关闭）" if enabled and not p.motion_blur_master else ""
            )
        finish(ctx)
        return OK
    elif op in {"frame_mix", "frame_blending"}:
        from . import frame_mix

        if op == "frame_blending":
            p.frame_blending = not p.frame_blending
            canvas.status["text"] = (
                "合成帧混合已开启" if p.frame_blending else "合成帧混合已关闭，保留各图层设置"
            )
        else:
            result = frame_mix.set_mode(s, args[0])
            if result is None:
                return UI
            canvas.status["text"] = (
                "图层帧混合 · " + result + ("（合成帧混合已关闭）" if not p.frame_blending else "")
            )
        finish(ctx)
        return OK
    elif op == "accept_lights" and args:
        row = p.layers.get(args[0])
        lit = materials.accepts_lights(row)
        if lit is None or row.locked:
            return UI
        materials.set_accepts_lights(row, not lit)
        canvas.status["text"] = "不受灯光影响" if lit else "受灯光影响"
        return OK
    elif op == "collapse" and args:
        from . import flat

        row = p.layers[args[0]]
        if row.locked:
            return UI
        flat.toggle(s, row)
        finish(ctx)
        return OK
    elif op == "enter" and args:
        from . import compositions

        target = p.layers[args[0]]
        if target.instance_group:
            target = p.layers.get(target.get("source_group", ""))
            if not target:
                raise ValueError("找不到源集合")
        if target.collection:
            from . import sequences
            sequences.navigate(s, target)
            finish(ctx)
            return UI
        compositions.enter(ctx, p.layers[args[0]])
    elif op == "back":
        from . import compositions

        if p.scope:
            from . import sequences
            sequences.navigate(s)
            finish(ctx)
            return UI
        compositions.back(ctx)
    elif op == "leave_nodes":
        workspace.leave_nodes(ctx)
    elif op == "node":
        from . import nodes

        nodes.add(ctx, *args)
        return OK
    elif op in {"tab", "fx_tab"}:
        if op == "fx_tab":
            model.select(s, p.layers[args[0]])
        p.tab = "FX" if op == "fx_tab" else args[0]
        p.inspector_scroll = 0
    elif op == "clear":
        if args and args[0] == "font_search":
            p.font_filter = ""
            p.font_scroll = p.font_index = 0
        elif args and args[0] == "project_search":
            p.project_filter = ""
            p.inspector_scroll = 0
        elif args and args[0] == "layer_search":
            p.layer_filter = ""
            p.scroll = 0
        else:
            p.query = ""
            p.library_scroll = 0
    elif op == "audition":
        from . import audition

        audition.toggle(args[0])
        return UI
    elif op == "library":
        from . import audition

        audition.stop()
        fx_apply.clear(p)
        p.library_tab = args[0]
        p.library_filter = ""
        p.library_scroll = 0
        p.query = ""
    elif op == "catalog_filter":
        if args:
            fx_apply.clear(p)
            p.library_filter = "" if args[0] == "全部" else args[0]
            p.library_scroll = 0
        else:

            def draw(menu, context):
                stats = catalog.statistics("P" if p.library_tab == "PRESET" else "E")
                for state, count in [("全部", sum(stats.values())), *stats.items()]:
                    if not count:
                        continue
                    b = menu.layout.operator(
                        "bae.action",
                        text=f"{state}     {count} 项",
                        icon="CHECKMARK" if (p.library_filter or "全部") == state else "BLANK1",
                    )
                    b.action, b.uid = "catalog_filter", state

            ctx.window_manager.popup_menu(draw, title="按实现程度筛选", icon="FILTER")
    elif op == "catalog_info":
        code = args[0]
        info = catalog.RECORDS[code]
        status = catalog.status(code)

        def draw(menu, context):
            import textwrap

            layout = menu.layout
            layout.label(text=info.alias)
            layout.label(text=info.category + "    ·    " + status)
            alt = catalog.OFFICIAL_ZH.get(code)
            if alt and alt not in {info.alias, info.label}:
                layout.label(text="目录名称    " + alt)
            layout.separator()
            if status == "待实现":
                layout.label(text="已收录名称，尚无 Blender 实现")
                return
            for line in textwrap.wrap(catalog.hint(code), width=26):
                layout.label(text=line)
            if status == "近似":
                layout.label(text="独立实现，参数与画面可能有差异。")
            layout.separator()
            b = layout.operator(
                "bae.action",
                text="应用到选中图层" if code not in catalog.VECTORS else "创建形状图层",
                icon="ADD",
            )
            b.action, b.uid = "add", code

        ctx.window_manager.popup_menu(draw, title=info.label, icon="INFO")
    elif op in {"compose", "mask_ref"}:
        from . import fx_mix

        if not r or not r.obj or r.locked:
            return UI
        fx = next((f for f in materials.effects(r.obj) if f["bae_fx"] == args[0]), None)
        if not fx:
            return UI
        if op == "compose":
            fx_mix.prepare(fx)
            materials.rewire(r.obj, materials.effects(r.obj))
            key = "params:" + args[0] + ":" + fx_mix.HEADING
            p.folded = "|".join(sorted(set(p.folded.split("|")) | {key}))
        elif not fx_mix.toggle(ctx, r, fx, args[1] if len(args) > 1 and args[1] != "" else None):
            return UI
        finish(ctx)
        return OK
    elif op in {"fold", "stack_fold"}:
        if args and args[0] in {"dock:samples", "dock:library"}:
            from . import audition

            audition.stop()
        parts = set(p.folded.split("|"))
        parts.symmetric_difference_update([fx_stack.fold_token(r, args[0])] if op == "stack_fold" else args)
        p.folded = "|".join(sorted(parts))
        if op == "stack_fold" or (args and str(args[0]).startswith("params:")):
            fx_stack.reveal(ctx, remeasure=True)
    elif op == "camera_view":
        workspace.toggle_camera(ctx)
        return UI
    elif op == "camera_fit":
        workspace.refresh_camera(ctx)
        return UI
    elif op == "camera_zoom_menu":
        def draw(menu, context):
            layout = menu.layout
            for pct in (0, 12.5, 25, 50, 100, 200, 400):
                b = layout.operator("bae.action", text=f"{pct:g}%" if pct else "适应窗口")
                b.action, b.uid = "camera_zoom_set", str(pct)
        ctx.window_manager.popup_menu(draw, title="预览缩放")
        return UI
    elif op == "camera_zoom_set":
        workspace.camera_zoom(ctx, float(args[0]))
        return UI
    elif op in {"tool", "pin", "pen"}:
        from . import point_tools

        point_tools.activate(s, *(args or (op.upper(),)))
    elif op == "add_mask":
        from . import point_tools

        point_tools.activate(s, "PEN", "NEW")
    elif op in {"clear_pins", "clear_mask", "clear_masks"} and r and not r.locked:
        from . import deform, point_tools

        deform.remove(r, {"clear_pins": "PIN", "clear_masks": "ALL_MASKS", "clear_mask": "PEN"}[op])
        point_tools.stop(s)
        finish(ctx)
        return OK
    elif op in {"expand", "expand_all"}:
        if op == "expand_all":
            rows = model.selection(s) or [r for r in p.layers if r.folder == p.scope]
            collapse = any(row.expanded for row in rows)
        else:
            rows = [p.layers[args[0]]]
            collapse = bool(rows[0].expanded)
        for row in rows:
            if collapse:
                row.expanded = ""
            else:
                property_groups.expand(row, deep=op == "expand_all" or (len(args) > 1 and args[1]))
        if op == "expand" and not collapse:
            from . import timeline

            timeline.reveal(ctx, rows[0].name, include_properties=True)
    elif op == "branch":
        property_groups.toggle(p.layers[args[0]], *args[1:])
    elif op == "hide_prop":
        property_groups.hide(p.layers[args[0]], args[1])
        canvas.key_selection.clear()
    elif op == "prop_solo":
        property_groups.solo(s, *args)
    elif op == "prop_key":
        if property_groups.key_toggle(s, *args):
            finish(ctx, sync=False)
            return OK
    elif op == "step":
        frame = t + args[0]
        if p.scope:
            start, stop = timeline_bounds(s)
            frame = max(start, min(stop - 1, frame))
        live_mix.seek(s, frame)
    elif op in {"first", "last"}:
        start, stop = timeline_bounds(s)
        if s.use_preview_range:
            start, stop = s.frame_preview_start, s.frame_preview_end + 1
        live_mix.seek(s, start if op == "first" else stop - 1)
    elif op == "play":
        bpy.ops.screen.animation_play()
    elif op == "zoom":
        zoom(ctx, 1.5 ** args[0])
    elif op == "reveal":
        zoom(ctx, 1)
    elif op == "fit":
        p.zoom = 1
        p.view_start = timeline_bounds(s)[0]
    elif op == "work":
        set_work(s, args[0], t)
    elif op == "full":
        bpy.ops.screen.screen_full_area(use_hide_panels=True)
    elif op == "props":
        show_props(s, *args)
        if r and ctx.screen:
            from . import timeline

            timeline.reveal(ctx, r.name, top=True)
    elif op == "hide_waveform":
        row = p.layers[args[0]]
        row.expanded = row.expanded.replace("W", "")
    elif op == "scale_link":
        row = p.layers[args[0]]
        if row.locked:
            return UI
        row.scale_linked = not row.scale_linked
        return OK
    elif op == "flag":
        row = p.layers[args[0]]
        attr = args[1]
        if row.locked and attr != "locked":
            return UI
        from . import levels

        on = levels.enabled(row) if attr == "audio_switch" else getattr(row, attr)
        for target in model.selection(s, unlocked=True) if row.selected else [row]:
            if attr == "audio_switch" and (not levels.present(target) or target.kind == "SOUND"):
                continue
            if attr == "enabled" and (row.kind == "SOUND") != (target.kind == "SOUND"):
                continue
            active = levels.enabled(target) if attr == "audio_switch" else getattr(target, attr)
            if active == on:
                levels.toggle(target, attr)
            if attr == "locked" and target.locked:
                target.selected = False
                if p.focus == target.name:
                    p.focus = ""
        if attr == "locked" and not on:
            canvas.key_selection.clear()
        engine.refresh(s)
        finish(ctx)
        return OK
    elif op in {"axis", "clock", "jump", "diamond"}:
        t += s.frame_subframe
        row = p.layers[args[0]]
        if row.locked:
            return UI
        ch = animation.resolve(row, args[1])
        if not ch or not ch.keyable:
            return UI
        if op == "jump":
            times = [f for f in ch.times() if (f - t) * args[2] > 0]
            if times:
                frame = min(times, key=lambda f: abs(t - f))
                live_mix.seek(s, int(frame // 1), subframe=frame % 1)
            return UI
        if op in {"axis", "clock"}:
            ch.toggle(t, args[2] if op == "axis" else None)
        elif ch.keys_at(t):
            ch.delete(t)
        else:
            ch.insert(t)
        canvas.key_selection.clear()
        finish(ctx, sync=False)
        return OK
    elif op in {"delete", "linear", "hold"} and canvas.key_selection:
        for uid, tag, time in list(canvas.key_selection):
            row = p.layers.get(uid)
            if not row or row.locked:
                continue
            ch = animation.resolve(row, tag)
            if ch:
                if op == "delete":
                    ch.delete(time)
                else:
                    ch.ease(time, {"linear": "LINEAR", "hold": "CONSTANT"}[op])
        if op == "delete":
            canvas.key_selection.clear()
        finish(ctx)
        return OK
    elif op == "delete" and canvas.key_selection.target:
        canvas.key_selection.clear()
        return UI
    elif op in {"duplicate", "split", "delete"}:
        ids = [row.name for row in model.selection(s, unlocked=True)]
        if op == "split" and not ids:
            ids = [row.name for row in p.layers if row.folder == p.scope and not row.locked]
        if not ids:
            return UI
        if op == "duplicate" and len(ids) == 1 and p.layers[ids[0]].kind in {"GROUP", "INSTANCE"}:
            from . import instances
            instances.duplicate(s, p.layers[ids[0]])
            finish(ctx)
            return OK
        if op != "delete" and any(p.layers[k].collection or p.layers[k].instance_group for k in ids):
            raise ValueError("请进入集合，选择要复制或分割的成员")
        if op == "split":
            ids = [k for k in ids if p.layers[k].first < t < p.layers[k].end]
            if not ids:
                raise ValueError("播放头应位于所选图层内部")
        if op == "delete":
            for uid in ids:
                engine.delete(s, p.layers[uid])
        else:
            clones = {}
            for uid in ids:
                new = engine.duplicate(s, p.layers[uid], t if op == "split" else None)
                clones[uid] = new.name
            from . import layer_clip

            layer_clip.relink({p.layers[k].obj: p.layers[v].obj for k, v in clones.items()})
            layer_clip.reconnect(s, clones)
            model.select_ids(s, list(clones.values()), sync=False)
            engine.refresh(s)
        finish(ctx)
        return OK
    elif op in {"reverse_layer", "stretch_edge"}:
        edits = []
        for row in model.selection(s, unlocked=True):
            span = Span.read(row)
            new = span.reverse() if op == "reverse_layer" else span.stretch_edge(args[0], t)
            edits.append((row, new))
        if not edits:
            return UI
        canvas.key_selection.clear()
        for row, new in edits:
            engine.change_span(s, row, new)
        finish(ctx)
        return OK
    elif op in {"in", "out", "align_in", "align_out", "align_start", "align_end"}:
        for row in model.selection(s, unlocked=True):
            span = Span.read(row)
            if op.startswith("align"):
                start, stop = timeline_bounds(s)
                frame = start if op == "align_start" else stop - 1 if op == "align_end" else t
                new = span.shift(frame - (row.first if op in {"align_in", "align_start"} else row.end - 1))
            else:
                bounds = None if row.remap else span.bounds(row.media_length)
                new = span.trim(op, t if op == "in" else t + 1, bounds)
            engine.change_span(s, row, new)
        finish(ctx)
        return OK
    elif op == "all":
        canvas.key_selection.clear()
        model.select_ids(s, [row.name for row in p.layers if row.folder == p.scope and not row.locked])
    elif op == "select_none":
        model.select(s, None)
        canvas.key_selection.clear()
    elif op == "remove_effects":
        return OK if fx_apply.remove_all(ctx) else UI
    elif op == "repeat":
        return OK if fx_apply.repeat(ctx, args[0]) else UI
    elif op in {"add", "custom"}:
        codes = ("CUSTOM",) if op == "custom" else (args[0],) if isinstance(args[0], str) else args[0]
        before = args[1] if len(args) > 1 else ""
        single = op == "custom" or (len(args) > 2 and args[2])
        return OK if fx_apply.apply(ctx, codes, single=single, before=before) else UI
    elif op in {"fxop", "nodes", "material", "remap"}:
        if not r or not r.obj or r.locked:
            raise ValueError("请先选择一个未锁定的图层")
        if op == "remap":
            rows = [row for row in model.selection(s, unlocked=True) if engine.can_remap(row)]
            if not rows:
                raise ValueError("请选择视频、声音、序列或预合成图层")
            # In a mixed selection a single command enables all eligible rows.
            turn_on = not all(row.remap for row in rows)
            for row in rows:
                if row.remap != turn_on:
                    engine.remap(s, row)
            canvas.key_selection.clear()
            finish(ctx)
            return OK
        if op == "material":
            if not r.obj.active_material:
                if r.obj.type not in {"MESH", "FONT", "CURVE"}:
                    raise ValueError("此图层没有可编辑的材质")
                materials.create(r.obj, lit=True)
            mat = r.obj.active_material
            if not mat.node_tree:
                mat.use_nodes = True
            workspace.show_nodes(ctx, mat.node_tree, r.obj)
            p.query = ""
            p.library_scroll = 0
            return UI
        if op == "fxop":
            if args[0].startswith("ctrl:"):
                from . import expressions

                if args[1] == "toggle":
                    bpy.ops.bae.controller("INVOKE_DEFAULT", uid=r.name, ident=args[0][5:])
                    return UI
                expressions.change(s, r, *args)
            elif args[0].startswith("au:"):
                from . import audiofx

                audiofx.change(s, r, *args)
            else:
                materials.change(r.obj, *args)
            if p.tool == "CORNER" and args[1] in {"toggle", "delete"}:
                from . import point_tools

                if args[0] == "m:" + point_tools.state.get("modifier", ""):
                    point_tools.stop(s)
            if args[1] == "delete" and p.fx_focus == args[0]:
                fx_stack.focus(p, r, [])
            fx_stack.reveal(ctx, args[0], remeasure=True)
        elif op == "nodes":
            ref = args[0]
            if ref.startswith("m:"):
                tree = r.obj.modifiers[ref[2:]].node_group
            else:
                tree = next(n.node_tree for n in materials.effects(r.obj) if n["bae_fx"] == ref)
            workspace.show_nodes(ctx, tree, r.obj)
            p.library_scroll = 0
            p.query = ""
            return UI
        finish(ctx)
        return OK
    return UI


class BAE_OT_action(bpy.types.Operator):
    bl_idname = "bae.action"
    bl_label = "图层操作"
    bl_options = {"UNDO"}
    action: StringProperty(options={"SKIP_SAVE"})
    uid: StringProperty(options={"SKIP_SAVE"})
    option: StringProperty(options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, ctx):
        return workspace.here(ctx)

    def execute(self, ctx):
        return run(ctx, (self.action, self.uid, self.option) if self.uid else (self.action,), self.report)


class BAE_MT_layer(bpy.types.Menu):
    bl_idname = "BAE_MT_layer"
    bl_label = "图层操作"

    def draw(self, ctx):
        l = self.layout
        from . import keys

        if canvas.key_selection:
            for label, op in [
                ("剪切关键帧    Ctrl X", "key_cut"),
                ("复制关键帧    Ctrl C", "key_copy"),
                *(
                    (("粘贴关键帧    Ctrl V", "key_paste"), ("反向粘贴    Ctrl Shift V", "key_reverse"))
                    if keys.clipboard
                    else ()
                ),
                ("关键帧缓动    F9", "ease"),
                ("缓入    Shift F9", "ease_in"),
                ("缓出    Ctrl Shift F9", "ease_out"),
                ("线性关键帧", "linear"),
                ("保持关键帧", "hold"),
                ("删除关键帧", "delete"),
            ]:
                l.operator("bae.action", text=label).action = op
            l.separator()
            for mode, label in [
                ("equal", "选择值相同的关键帧"),
                ("previous", "选择前面的关键帧"),
                ("following", "选择后面的关键帧"),
            ]:
                if mode != "equal" and len(canvas.key_selection) != 1:
                    continue
                b = l.operator("bae.action", text=label)
                b.action, b.uid = "key_adjacent", mode
            return
        from . import fx_clip, layer_clip

        l.menu("BAE_MT_new")
        if any(row.locked for row in ctx.scene.bae.layers):
            l.operator("bae.action", text="全部解锁    Ctrl Shift L").action = "unlock_all"
        if layer_clip.clipboard:
            l.operator("bae.action", text="粘贴图层    Ctrl V").action = "layer_paste"
            l.operator("bae.action", text="在当前时间粘贴    Ctrl Alt V").action = "layer_here"
        if fx_clip.clipboard and model.active(ctx.scene):
            b = l.operator("bae.action", text="粘贴效果    Ctrl V")
            b.action, b.uid = "fx_stack", "paste"
        if keys.clipboard:
            l.operator("bae.action", text="粘贴关键帧    Ctrl V").action = "key_paste"
            l.operator("bae.action", text="反向粘贴    Ctrl Shift V").action = "key_reverse"
        r = model.active(ctx.scene)
        if not r:
            l.operator("bae.action", text="添加合成标记    *").action = "new_mark"
            l.operator("bae.action", text="合成设置").action = "settings"
            return
        for label, op in [
            ("图层设置    Ctrl Shift Y", "layer_settings"),
            ("反选图层", "invert_layers"),
            ("选择子图层", "select_children"),
            ("锁定图层    Ctrl L", "lock_layers"),
            ("添加图层标记    *", "new_mark"),
            ("剪切图层    Ctrl X", "layer_cut"),
            ("复制图层    Ctrl C", "layer_copy"),
            ("创建关联副本    Ctrl D" if r.kind in {"GROUP", "INSTANCE"} else "创建副本    Ctrl D", "duplicate"),
            ("分割图层    Ctrl Shift D", "split"),
            ("预合成    Ctrl Shift C", "nest"),
            ("时间伸缩", "stretch"),
            ("时间反向图层    Ctrl Alt R", "reverse_layer"),
            ("编辑材质", "material"),
            ("添加自制效果", "custom"),
        ]:
            l.operator("bae.action", text=label).action = op
        if r.collection:
            l.separator()
            if r.kind == "SHOT":
                l.operator("bae.action", text="联动调整镜头时长…").action = "ripple"
            l.operator("bae.action", text="解除集合并保留控制器").action = "ungroup"
        l.operator("bae.action", text="错开所选图层").action = "stagger"
        if r.source or r.asset_id:
            l.operator("bae.action", text="在项目中显示图层源").action = "source_reveal"
        if engine.can_remap(r):
            l.operator("bae.action", text=("关闭" if r.remap else "启用") + "时间重映射").action = "remap"
        if r.kind == "PSD":
            l.operator("bae.action", text="从原 PSD 更新同源图层").action = "reload_psd"
        from . import deform

        if r.kind in deform.SUPPORTED | {"ADJUST"} and r.obj and r.obj.type == "MESH":
            l.separator()
            l.operator("bae.action", text="钢笔蒙版").action = "pen"
            if r.kind != "ADJUST":
                l.operator("bae.action", text="图钉工具").action = "pin"
            if deform.mask_node(r.obj):
                from . import paths

                l.operator("bae.action", text="再画一条蒙版路径").action = "add_mask"
                l.operator("bae.action", text="移除当前蒙版").action = "clear_mask"
                if len(paths.indices(deform.mask_node(r.obj))) > 1:
                    l.operator("bae.action", text="移除全部蒙版").action = "clear_masks"
            if deform.pin_modifier(r.obj):
                l.operator("bae.action", text="移除全部图钉").action = "clear_pins"
        l.separator()
        targets = model.selection(ctx.scene, unlocked=True)
        remove = [row.managed or engine.can_delete_layout_object(row) for row in targets]
        if not any(remove):
            label = "移出时间轴，保留原物体"
        elif not all(remove):
            label = "删除图层，保留受保护的原物体"
        else:
            label = "删除图层和物体" if any(row.layout_added for row in targets) else "删除图层"
        l.operator("bae.action", text=label).action = "delete"


CLASSES = [
    motion_color.BAE_OT_palette,
    motion_easing.BAE_OT_motion_ease,
    motion_focus.BAE_OT_motion_group,
    *motion_tools.CLASSES,
    BAE_OT_action,
    BAE_MT_layer,
    fx_stack.BAE_OT_effect_name,
]
