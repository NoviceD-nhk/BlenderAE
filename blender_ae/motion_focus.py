# SPDX-License-Identifier: GPL-3.0-or-later
"""Named selection groups. Timeline filtering and viewer isolation are independent."""

import json

import bpy
from bpy.props import StringProperty

from . import canvas as ui
from . import dialogs, engine, model


def groups(p):
    ids = {r.name for r in p.layers}
    return [
        dict(item, ids=[key for key in item["ids"] if key in ids]) for item in json.loads(p.motion_groups)
    ]


def save(p, items):
    p.motion_groups = json.dumps(items, ensure_ascii=False, separators=(",", ":"))


def active(p, items=None):
    return next((g for g in (groups(p) if items is None else items) if g["key"] == p.motion_group), None)


def create(s, label, key=""):
    p = s.bae
    data = groups(p)
    label = label.strip()
    if not label:
        raise ValueError("请填写分组名称")
    if key:
        for g in data:
            if g["key"] == key:
                g["label"] = label
    else:
        key = model.unique()
        data.append({"key": key, "label": label, "ids": [r.name for r in model.picked(s)]})
        p.motion_group = key
        p.motion_focus_start = max(0, len(data) - 5)
    save(p, data)
    return key


def restore(s, where="all"):
    p = s.bae
    if where in {"time", "all"}:
        p.motion_focus = ""
    if where in {"view", "all"} and p.motion_solo:
        previous = json.loads(p.motion_solo)
        for r in p.layers:
            r.solo = r.name in previous
        p.motion_solo = ""
        engine.refresh(s)
    if where == "all":
        p.motion_hide = False
        p.scroll = 0


def action(ctx, op, arg=""):
    s = ctx.scene
    p = s.bae
    data = groups(p)
    g = active(p, data)
    now = [r.name for r in model.picked(s)]
    ids = g["ids"] if g else now
    items = [p.layers[k] for k in ids]
    if op in {"new", "rename"}:
        bpy.ops.bae.motion_group("INVOKE_DEFAULT", key=g["key"] if g and op == "rename" else "")
        return False
    if op == "page":
        p.motion_focus_start = max(0, p.motion_focus_start + int(arg))
        return False
    if op == "current":
        p.motion_group = ""
        return False
    if op == "group":
        p.motion_group = arg
        g = active(p, data)
        if g:
            model.select_ids(s, g["ids"])
            ui.key_selection.clear()
        return False
    if op == "reset":
        restore(s)
    elif op in {"add", "remove", "delete", "select"}:
        if not g:
            raise ValueError("请先选择分组")
        if op == "select":
            model.select_ids(s, g["ids"])
            ui.key_selection.clear()
        elif op == "add":
            if not now:
                raise ValueError("请选择要加入的图层")
            g["ids"] = list(dict.fromkeys(ids + now))
        elif op == "remove":
            if not now:
                raise ValueError("请选择要移出的图层")
            g["ids"] = [k for k in ids if k not in now]
        else:
            data.remove(g)
            p.motion_group = ""
        save(p, data)
    elif op == "hide":
        p.motion_hide = not p.motion_hide
        p.scroll = 0
    elif op == "time" and p.motion_focus:
        restore(s, "time")
    elif op == "view" and p.motion_solo:
        restore(s, "view")
    elif not items:
        raise ValueError("请先在时间轴选中图层，或选择有成员的分组")
    elif op == "time":
        p.motion_focus = "|".join(ids)
        p.scroll = 0
    elif op == "view":
        p.motion_solo = json.dumps([r.name for r in p.layers if r.solo])
        for r in p.layers:
            r.solo = r.name in ids
    elif op == "shy":
        shy = set(p.motion_shy.split())
        if set(ids) <= shy:
            shy.difference_update(ids)
        else:
            shy.update(ids)
        p.motion_shy = " ".join(sorted(shy))
    elif op in {"enabled", "locked"}:
        editable = [r for r in items if not r.locked or op == "locked"]
        if not editable:
            raise ValueError("请先解锁图层")
        flag = not all(getattr(r, op) for r in editable)
        for r in editable:
            setattr(r, op, flag)
        if op == "locked":
            model.select_ids(s, [k for k in now if not p.layers[k].locked])
            ui.key_selection.clear()
    else:
        raise ValueError("无效的分组操作")
    if op in {"enabled", "locked", "view", "reset"}:
        engine.refresh(s)
        dialogs.finish(ctx)
    return True


class BAE_OT_motion_group(bpy.types.Operator):
    bl_idname = "bae.motion_group"
    bl_label = "图层分组"
    bl_options = {"UNDO", "INTERNAL"}
    key: StringProperty(options={"SKIP_SAVE"})
    label: StringProperty(name="名称")

    def invoke(self, ctx, event):
        data = groups(ctx.scene.bae)
        self.label = next((g["label"] for g in data if g["key"] == self.key), f"分组 {len(data) + 1}")
        return ctx.window_manager.invoke_props_dialog(
            self, width=260, title="重命名分组" if self.key else "新建分组", confirm_text="确定"
        )

    def draw(self, ctx):
        self.layout.prop(self, "label")

    def execute(self, ctx):
        if not self.label.strip():
            return {"CANCELLED"}
        create(ctx.scene, self.label, self.key)
        return {"FINISHED"}


def draw(c, s):
    p = s.bae
    w, h = c.width, c.height
    c.rect(0, 27, w, h - 27, "2c2c2c")
    data = groups(p)
    g = active(p, data)
    w0 = w - 16
    selected = model.picked(s)
    ids = g["ids"] if g else [r.name for r in selected]
    rows = [p.layers[k] for k in ids]
    y = 35

    def row(*opts):
        nonlocal y
        width = w0 / len(opts)
        for i, (title, op, on) in enumerate(opts):
            c.btn(
                8 + width * i,
                y,
                width - 2,
                22,
                title,
                "focus_motion",
                op,
                col=ui.BLUE if on else ui.TEXT,
                bg="393939",
            )
        y += 26

    row((f"选择项  {len(selected)}", "current", not g), ("新建分组", "new", False))
    limit = max(1, min(10, int((h - 264) / 24)))
    start = min(p.motion_focus_start, max(0, len(data) - limit))
    shown = data[start : start + limit]
    count = max(1, len(shown))
    c.rect(8, y, w0 - 2, count * 24, "202020")
    if not data:
        c.label(w * 0.5, y + 12, "暂无分组", ui.QUIET, 10, w - 24, "CENTER")
    for i, entry in enumerate(shown):
        top = y + i * 24
        cmd = ("focus_motion", "group", entry["key"])
        if entry == g or c.hover == cmd:
            c.rect(8, top, w0 - 2, 24, "414141" if entry == g else "303030")
            if entry == g:
                c.rect(8, top, 2, 24, ui.BLUE)
        c.icon(22, top + 12, "FILE_FOLDER", ui.DIM, 13)
        c.label(34, top + 12, entry["label"], ui.TEXT, 10.6, w - 82)
        c.label(w - 20, top + 12, str(len(entry["ids"])), ui.DIM, 10.4, 30, "RIGHT")
        c.hit(8, top, w0 - 2, 24, *cmd)
    y += count * 24 + 5
    if len(data) > limit:
        if start:
            c.btn(8, y, 40, 19, "上页", "focus_motion", "page", -limit)
        if start + limit < len(data):
            c.btn(w - 50, y, 40, 19, "下页", "focus_motion", "page", limit)
        c.label(w * 0.5, y + 9, f"{start + 1}–{start + limit} / {len(data)}", ui.DIM, 10, w - 95, "CENTER")
        y += 23
    if g:
        row(("选中", "select", False), ("加入", "add", False), ("移出", "remove", False))
        row(("重命名", "rename", False), ("删除分组", "delete", False))
    c.label(10, y + 12, (g["label"] if g else "已选图层") + f"    {len(rows)} 层", ui.DIM, 10.6, w - 24)
    y += 25
    row(
        ("恢复时间轴" if p.motion_focus else "时间轴聚焦", "time", p.motion_focus),
        ("恢复画面" if p.motion_solo else "画面独显", "view", p.motion_solo),
    )
    row(
        ("可见", "enabled", rows and all(r.enabled for r in rows)),
        ("锁定", "locked", rows and all(r.locked for r in rows)),
        ("消隐", "shy", ids and set(ids) <= set(p.motion_shy.split())),
    )
    row(("隐藏消隐层", "hide", p.motion_hide), ("退出聚焦", "reset", False))
    if y + 21 < h:
        c.label(10, y + 13, "消隐只影响时间轴列表", ui.QUIET, 10, w - 15)
