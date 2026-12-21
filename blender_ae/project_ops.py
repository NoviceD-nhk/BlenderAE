# SPDX-License-Identifier: GPL-3.0-or-later
"""Project gestures and source actions. All coordinates below are editor-local."""

import bpy

from . import canvas, model, project, workspace


def press(op, ctx, event, c, cmd):
    from . import commands, input

    uid = cmd[1]
    selected = project.selection(ctx.scene)
    op.project_multi = not (event.ctrl or event.shift) and uid in selected
    if not op.project_multi:
        project.select(ctx.scene, uid, toggle=event.ctrl, extend=event.shift, order=c.project_order)
    if op.double and not event.shift and not event.ctrl:
        return commands.run(ctx, ("source_open", uid), op.report)
    return input.start_drag(op, ctx, event, c, cmd, *input.point(ctx, event, c))


def target(ctx, event, *, final=False):
    scene = ctx.scene
    for a in ctx.screen.areas:
        reg = workspace.region(a)
        if not reg:
            continue
        px, py = event.mouse_x - reg.x, event.mouse_y - reg.y
        if not (0 <= px < reg.width and 0 <= py < reg.height):
            continue
        if a.type == "VIEW_3D":
            from mathutils import Matrix

            from . import engine, viewer

            # No depsgraph evaluation on every source-drag mouse movement.
            plane = engine.camera_plane(scene, evaluate=final)
            with ctx.temp_override(area=a, region=reg):
                position = viewer.under(ctx, (px, py), plane[0].inverted_safe() if plane else Matrix.Identity(4))
                if position is not None and plane:
                    position /= plane[1]
            return (
                "source_place",
                {"position": tuple(position.xy) if position is not None else (0, 0), "snap": event.shift},
            )
        c = canvas.views.get(a.as_pointer())
        if not c:
            continue
        x, y = c.coords(px, py)
        if c.role == "TIME":
            from . import timeline

            if y < 25 or y > c.height - timeline.FOOT:
                return
            index = len(scene.bae.layers)
            row = next(((t, b, uid) for t, b, uid in c.row_hits if t <= y < b), None)
            if row:
                top, bottom, uid = row
                if event.alt:
                    canvas.drag["replace"] = uid
                    return ("source_replace", uid)
                index = scene.bae.layers.find(uid)
                if y >= (top + bottom) * 0.5:
                    index += 1
            elif y < timeline.HEAD:
                index = 0
            canvas.drag["insert_row"] = index
            at = scene.frame_current
            if c.track and x >= c.track.left:
                if not event.shift:
                    at = min(scene.frame_end, max(scene.frame_start, c.track.frame(x)))
                canvas.drag["insert_frame"] = at
            return ("source_place", {"index": index, "at": at})
        if c.role == "LEFT" and scene.bae.tab == "PROJECT":
            cmd = c.find(x, y)
            if cmd and cmd[0] == "source":
                key = cmd[1]
                item = project.items().get(key)
                if not item or not (item.scene or item.kind == "FOLDER"):
                    return
                canvas.drag["bin_target"] = key
                return ("source_move" if not item.scene else "source_to_scene", key)
            if not cmd or cmd[0] in {"source_open", "settings"}:
                return ("source_move", "")
    return None


def move(op, ctx, event):
    for key in ("insert_frame", "insert_row", "replace", "bin_target"):
        canvas.drag.pop(key, None)
    op.target = target(ctx, event)
    workspace.redraw(ctx)


def release(op, ctx, event):
    from . import commands

    dest = target(ctx, event, final=True) if op.moved else None
    canvas.drag.clear()
    if not op.moved and op.project_multi:
        project.select(ctx.scene, op.cmd[1])
    if dest:
        return commands.run(ctx, dest, op.report)
    workspace.redraw(ctx)
    return commands.UI


def menu(ctx, uid):
    records = project.items()
    item = records.get(uid)
    if item and uid not in project.selection(ctx.scene):
        project.select(ctx.scene, uid)

    def draw(menu, context):
        u = menu.layout

        def button(text, op, key="", option=""):
            b = u.operator("bae.action", text=text)
            b.action = op
            b.uid = key
            b.option = option

        if item:
            if item.scene:
                button("打开合成", "source_open", uid)
            elif item.kind != "FOLDER":
                button("查看素材", "source_open", uid)
            if item.scene != ctx.scene:
                button("添加到当前合成    Ctrl /", "source_place")
            button("重命名    Enter", "source_rename", uid)
            for sc, row in project.uses(item):
                button(
                    f"在「{sc.name}」中显示  {row.title}", "source_locate", project.scene_key(sc), row.name
                )
            if not item.scene:
                button("从项目中移除", "source_remove")
            u.separator()
        button("新建文件夹", "source_folder")
        button("导入素材    Ctrl I", "load")
        button("新建合成", "new_comp")

    ctx.window_manager.popup_menu(draw, title=item.title if item else "项目")


def show_scene(ctx, destination):
    from . import compositions

    current = ctx.scene
    from . import footage

    footage.close(ctx)
    if current == destination:
        return
    if current.bae.nav_parent == destination.name:
        compositions.back(ctx)
        return
    compositions.update_parents(current)
    child = next((r for r in current.bae.layers if r.source == destination), None)
    if child:
        compositions.enter(ctx, child)
        return
    destination.bae.nav_parent = ""
    destination.bae.nav_layer = ""
    ctx.window.scene = destination
    canvas.key_selection.clear()
    destination.frame_set(destination.frame_current, subframe=destination.frame_subframe)
    workspace.refresh_camera(ctx)


def reveal(scene, row):
    if row.source:
        key = project.scene_key(row.source)
    else:
        entry = project.find(row.asset_id) or project.remember(row)
        if not entry:
            raise ValueError("该图层没有项目素材")
        key = entry.name
    p = scene.bae
    records = project.items()
    p.tab = "PROJECT"
    p.project_filter = ""
    project.select(scene, key)
    folded = set(p.folded.split("|"))
    parent = records[key].parent
    while parent and parent in records:
        folded.discard("bin:" + parent)
        parent = records[parent].parent
    p.folded = "|".join(sorted(folded))
    index = next((i for i, (item, _) in enumerate(project.tree(scene, records)) if item.uid == key), 0)
    p.inspector_scroll = max(0, (index - 2) * 17)


def run(ctx, op, args):
    from . import commands, compositions
    from .dialogs import finish

    scene = ctx.scene
    p = scene.bae
    selected = project.selection(scene)
    key = args[0] if args else (selected[-1] if selected else "")
    if op == "source_sort":
        p.project_sort = "-" + key if p.project_sort == key else key
        p.inspector_scroll = 0
    elif op == "source_place":
        from . import footage

        footage.close(ctx)
        project.place(scene, selected, **(args[0] if args and isinstance(args[0], dict) else {}))
        finish(ctx)
        return commands.OK
    elif op == "source_to_scene":
        sc = project.items()[key].scene
        if not sc:
            return commands.UI
        project.place(sc, selected)
        if sc != scene:
            sc.frame_set(sc.frame_current)
            compositions.update_parents(sc)
        finish(ctx)
        return commands.OK
    elif op == "source_move":
        project.organize(scene, selected, key)
        return commands.OK
    elif op == "source_replace":
        from . import footage

        footage.close(ctx)
        project.replace(scene, selected, key)
        finish(ctx)
        return commands.OK
    elif op == "source_menu":
        menu(ctx, key)
    elif op == "source_reveal":
        row = scene.bae.layers.get(key) if args else model.active(scene)
        if row:
            reveal(scene, row)
    elif op == "source_locate":
        entry = project.items()[key]
        show_scene(ctx, entry.scene)
        row = entry.scene.bae.layers.get(args[1])
        if row and not row.locked:
            model.select(entry.scene, row)
            entry.scene.bae.layer_filter = ""
            entry.scene.bae.scroll = max(0, (entry.scene.bae.layers.find(row.name) - 2) * 17)
    elif op == "source_open":
        item = project.items().get(key)
        if not item:
            return commands.UI
        if item.kind == "FOLDER":
            return commands._run(ctx, ("fold", "bin:" + key))
        if item.scene:
            show_scene(ctx, item.scene)
            project.select(item.scene, key)
        else:
            from . import footage

            footage.open_item(ctx, item)
    elif op in {"source_rename", "source_folder", "source_remove"}:
        if op == "source_remove" and not selected:
            return commands.UI
        bpy.ops.bae.dialog("INVOKE_DEFAULT", kind=op, uid=key)
    return commands.UI
