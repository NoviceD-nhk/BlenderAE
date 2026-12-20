# SPDX-License-Identifier: GPL-3.0-or-later
"""Selection, stack editing and drag placement for the Effects panel."""

import bpy
from bpy.props import StringProperty

from . import canvas as ui
from . import fx_clip, materials, model, workspace
from . import fx_geometry as geo

LABELS = (
    ("无", ""),
    ("红色", "db7673"),
    ("黄色", "dfbe64"),
    ("水绿", "81c5b0"),
    ("蓝色", "779bd4"),
    ("淡紫", "ab8aca"),
    ("桃红", "d48ca7"),
    ("橙色", "dc9468"),
    ("绿色", "95b87e"),
)


def fold_token(row, uid):
    return row.name + ":" + uid if uid.startswith("m:") and row else uid


def selected(p, row):
    return set(filter(None, p.fx_selected.split("|"))) if row and row.name == p.fx_owner else set()


def focus(p, row, ids, uid=None):
    p.fx_selected = "|".join(ids)
    p.fx_owner = row.name if ids else ""
    p.fx_focus = uid or next(iter(ids), "")
    if ids:
        ui.key_selection.clear()


def select(scene, row, uid, shift=False, ctrl=False):
    p = scene.bae
    ids = [geo.key(node) for node in geo.entries(row.obj)]
    if uid not in ids:
        return False
    old = selected(p, row)
    if shift and old and p.fx_focus in ids:
        i, j = sorted((ids.index(p.fx_focus), ids.index(uid)))
        focus(p, row, ids[i : j + 1], p.fx_focus)
    elif ctrl:
        old.symmetric_difference_update((uid,))
        focus(p, row, [key for key in ids if key in old], uid if uid in old else None)
    elif uid not in old:
        focus(p, row, [uid])
    else:
        p.fx_focus = uid
    return not shift and not ctrl


def nodes(scene, row):
    ids = selected(scene.bae, row)
    return [n for n in geo.entries(row.obj) if geo.key(n) in ids]


def key(event, p, row):
    if event.alt:
        return None
    k = event.type
    if k == "V" and event.ctrl and not event.shift and fx_clip.clipboard:
        return ("fx_stack", "paste")
    if k == "A" and event.ctrl:
        return ("fx_stack", "all")
    if not selected(p, row):
        return None
    if event.ctrl:
        action = {"D": "duplicate", "C": "copy", "X": "cut"}.get(k) if not event.shift else None
    else:
        action = {
            "UP_ARROW": "prev",
            "DOWN_ARROW": "next",
            "DEL": "delete",
            "BACK_SPACE": "delete",
            "RET": "rename",
            "F2": "rename",
            "ESC": "none",
        }.get(k)
    return ("fx_stack", action) if action else None


def move(obj, items, before):
    all_fx = materials.effects(obj)
    geos = [n for n in items if geo.geometry(n)]
    if geos:
        geo.move(obj, geos, before)
        items = [n for n in items if not geo.geometry(n)]
    if before.startswith("m:") and all_fx:
        before = geo.key(all_fx[0])
    if not items:
        return
    index = next((i for i, n in enumerate(all_fx) if n["bae_fx"] == before), len(all_fx))
    order = (
        [n for n in all_fx[:index] if n not in items]
        + items
        + [n for n in all_fx[index:] if n not in items]
    )
    if order != all_fx:
        materials.rewire(obj, order)


def header(c, p, row, n, y):
    key = geo.key(n)
    w = c.width
    hot = c.hover == ("fx_header", key)
    on = key in selected(p, row)
    c.fx_rows.append((key, y))
    if on or hot:
        c.rect(21, y, w - 118, 20, ui.PICK if on else ui.HOVER)
    col = geo.info(n).get("bae_label", "")
    if col:
        c.rect(25, y + 5, 10, 10, col)
        c.stroke(25, y + 5, 10, 10, "141414", 0.7)
    c.hit(21, y, w - 117, 20, "fx_header", key)
    c.hit(21, y, 18, 20, "fx_color", key)
    c.iconbtn(w - 95, y + 1, 17, 18, "UI_SPIN", "fx_reset", key, size=12.2, col=ui.DIM)
    return on, col


def before(c, y):
    return next((key for key, top in c.fx_rows if y < top + 10), "")


def drop_marker(c, row):
    c.fx_end = max(55, c.fx_end)
    if ui.drag.get("fx_owner") != row.name or "fx_before" not in ui.drag:
        return
    target = ui.drag["fx_before"]
    y = next((y for key, y in c.fx_rows if key == target), c.fx_end)
    y = min(c.bottom - 2, max(c.top + 2, y))
    c.rect(8, y - 1, c.width - 20, 1.5, ui.BLUE)
    c.polygon(((7, y - 4), (13, y), (7, y + 4)), ui.BLUE)


def hover(op, ctx, x, y):
    c = ui.current(ctx)
    if not c or not hasattr(c, "fx_rows"):
        return
    p = ctx.scene.bae
    if x < 0 or x > c.width or y < 45 or y > c.height - 16:
        ui.drag.pop("fx_before", None)
        return
    if y < 70 or y > c.height - 50:
        p.inspector_scroll = round(max(0, min(c.max_scroll, p.inspector_scroll + (14 if y > 70 else -14))))
    ui.drag["fx_before"] = before(c, y)
    ui.drag["fx_owner"] = p.fx_owner


def insertion(ctx, event):
    ui.drag.pop("fx_before", None)
    p = ctx.scene.bae
    if p.tab != "FX":
        return ""
    for area in ctx.screen.areas:
        c = ui.views.get(area.as_pointer())
        if not c or not hasattr(c, "fx_rows"):
            continue
        region = workspace.region(area)
        if not region:
            continue
        x, y = c.coords(event.mouse_x - region.x, event.mouse_y - region.y)
        if 0 < x < c.width and 52 <= y < c.height - 24:
            ui.drag["fx_owner"] = p.focus
            ui.drag["fx_before"] = before(c, y)
            return ui.drag["fx_before"]
    return ""


def reveal(ctx, key=None, *, remeasure=False):
    """Stay at the current scroll offset when folding or deleting. For a newly
    added effect, bring the title and its first few parameters into view."""
    from copy import copy

    from . import panels

    p = ctx.scene.bae
    if p.tab != "FX":
        return
    for area in ctx.screen.areas:
        c = ui.views.get(area.as_pointer())
        if not c or c.role != "LEFT":
            continue
        if remeasure:
            c = copy(c)
            c.vertices, c.colors, c.glyphs, c.texts, c.hits = [], [], [], [], []
            c.max_scroll = 0
            panels.inspector(c, ctx, model.active(ctx.scene))
        old = p.inspector_scroll
        new = old
        for uid, y in getattr(c, "fx_rows", []):
            if uid == key and not 55 <= y < c.height - 111:
                new = old + y - 76
        p.inspector_scroll = round(max(0, min(c.max_scroll, new)))


def popup(ctx, colors=False):
    def menu(self, context):
        def button(text, action, option="", icon="NONE"):
            btn = self.layout.operator("bae.action", text=text, icon=icon)
            btn.action, btn.uid, btn.option = "fx_stack", action, option

        if colors:
            for title, color in LABELS:
                button(title, "color", color)
            return
        button("重命名", "rename")
        button("标签颜色", "labels")
        self.layout.separator()
        button("重置效果", "reset", icon="FILE_REFRESH")
        button("创建副本    Ctrl D", "duplicate", icon="DUPLICATE")
        button("剪切    Ctrl X", "cut")
        button("复制    Ctrl C", "copy", icon="COPYDOWN")
        if fx_clip.clipboard:
            button("粘贴    Ctrl V", "paste", icon="PASTEDOWN")
        self.layout.separator()
        button("删除效果", "delete", icon="X")

    ctx.window_manager.popup_menu(menu, title="效果标签" if colors else "效果操作")


class BAE_OT_effect_name(bpy.types.Operator):
    bl_idname = "bae.effect_name"
    bl_label = "重命名效果"
    bl_options = {"UNDO"}
    title: StringProperty(name="名称", maxlen=63)
    uid: StringProperty(options={"SKIP_SAVE"})

    def invoke(self, ctx, event):
        row = model.active(ctx.scene)
        n = next((n for n in geo.entries(row.obj) if geo.key(n) == self.uid), None) if row else None
        if not n or row.locked:
            return {"CANCELLED"}
        self.title = geo.name(n)
        return ctx.window_manager.invoke_props_dialog(self, width=265)

    def draw(self, ctx):
        self.layout.prop(self, "title")

    def execute(self, ctx):
        row = model.active(ctx.scene)
        if not row or row.locked or not self.title.strip():
            return {"CANCELLED"}
        for n in geo.entries(row.obj):
            if geo.key(n) == self.uid:
                if geo.geometry(n):
                    n.node_group["bae_title"] = self.title.strip()
                else:
                    n.label = self.title.strip()
                workspace.redraw(ctx)
                return {"FINISHED"}
        return {"CANCELLED"}


def run(ctx, action, option=""):
    from .dialogs import finish

    s = ctx.scene
    p = s.bae
    row = model.active(s)
    if not row or not row.obj or row.locked:
        raise ValueError("请先选择未锁定的图层")
    chosen = nodes(s, row)
    if action == "paste":
        targets = model.selection(s, unlocked=True)
        built = fx_clip.insert(s, targets, fx_clip.clipboard)
        if row.name in built:
            focus(p, row, built[row.name])
        p.tab = "FX"
    elif action == "all":
        focus(p, row, [geo.key(n) for n in geo.entries(row.obj)])
        return False
    elif action == "none":
        focus(p, row, [])
        return False
    elif not chosen:
        return False
    elif action in {"menu", "labels"}:
        popup(ctx, action == "labels")
        return False
    elif action == "color":
        if option in {v for _, v in LABELS}:
            for node in chosen:
                geo.info(node)["bae_label"] = option
        return True
    elif action == "rename":
        bpy.ops.bae.effect_name("INVOKE_DEFAULT", uid=p.fx_focus)
        return False
    elif action in {"prev", "next"}:
        names = [geo.key(n) for n in geo.entries(row.obj)]
        index = names.index(p.fx_focus) if p.fx_focus in names else 0
        nxt = names[max(0, min(len(names) - 1, index + (1 if action == "next" else -1)))]
        focus(p, row, [nxt])
        reveal(ctx, nxt)
        return False
    elif action == "reset":
        reconnect = False
        for n in chosen:
            reconnect |= fx_clip.reset(n, row.obj)
        if reconnect:
            materials.rewire(row.obj, materials.effects(row.obj))
    elif action == "move":
        move(row.obj, chosen, option)
    elif action in {"cut", "copy", "delete"}:
        if action != "delete":
            fx_clip.copy(s, row, chosen)
            if action == "copy":
                return False
        ids = [geo.key(n) for n in chosen]
        from . import point_tools

        if s.bae.tool == "CORNER" and "m:" + point_tools.state.get("modifier", "") in ids:
            point_tools.stop(s)
        for uid in reversed(ids):
            materials.change(row.obj, uid, "delete")
        focus(p, row, [])
    elif action == "duplicate":
        records = [fx_clip.Record.capture(s, row, n, False) for n in chosen]
        result = fx_clip.insert(s, [row], records, duplicate=True)
        focus(p, row, result[row.name])
    else:
        return False
    if action in {"duplicate", "paste"} and "E" in row.expanded:
        from . import property_groups

        property_groups.reveal(row, p.fx_focus)
    if action in {"duplicate", "paste"} and p.tool == "CORNER":
        from . import layerfx, point_tools

        if point_tools.state.get("uid") == row.name:
            corners = [
                m for m in nodes(s, row) if geo.geometry(m) and layerfx.kind_of(m) in layerfx.CORNERS
            ]
            if corners:
                point_tools.state["modifier"] = corners[0].name
                point_tools.state["points"] = []
            elif not row.obj.modifiers.get(point_tools.state.get("modifier", "")):
                point_tools.stop(s)
    reveal(ctx, p.fx_focus, remeasure=True)
    finish(ctx)
    return True
