# SPDX-License-Identifier: GPL-3.0-or-later
"""Project, effects palette and layer inspector panels."""

import bpy

from . import canvas as ui
from . import materials, model, workspace
from .canvas import BLUE, BORDER, DIM, FIELD, GOLD, LINE, PANEL, PICK, TEXT, TOP
from .timeline import color_field, num, value_field
from .timing import clock, rate


def icon(c, x, y, key):
    c.rect(x, y, 26, 18, "17191e")
    if key in ("noise", "grain", "cloud", "grid"):
        import math

        k = {"noise": 2.35, "grain": 7.85, "cloud": 0.4, "grid": 1}[key]
        for i in range(10):
            for j in range(6):
                h = math.sin((i + 0.5) * k + math.cos((j + 1) * k + i * k * 0.54)) * math.cos(j * k * 1.5)
                l = (200 if (i + j) % 2 else 55) if key == "grid" else int(132 + 105 * h)
                c.rect(x + i * 2.6, y + j * 3, 2.6, 3, f"{l:02x}" * 3)
    elif key in ("hue", "sun", "mono", "invert", "curve"):
        for i in range(8):
            p = 7 - i if key == "invert" else (i * i / 7 if key == "curve" else i)
            color = f"{int(28 + 30 * p):02x}" * 3
            if key == "hue":
                color = ("e3696d", "eca55e", "e2d671", "7ac47c", "50c5c2", "4e94ce", "876be0", "ce71ba")[i]
            c.rect(x + i * 3.25, y, 3.25, 18, color)
        if key == "sun":
            c.dot(x + 13, y + 9, 5, "f6f1bf")
    elif key == "plus":
        c.rect(x + 7, y + 8, 12, 2, BLUE)
        c.rect(x + 12, y + 3, 2, 12, BLUE)
    elif key == "nodes":
        for i, j in [(4, 4), (10, 9), (17, 3)]:
            c.stroke(x + i, y + j, 5, 6, "90cf9b")
        c.line(x + 9, y + 7, x + 10, y + 11, DIM)
        c.line(x + 15, y + 11, x + 17, y + 7, DIM)
    elif key == "ball":
        c.dot(x + 13, y + 9, 7, "5680a6")
        c.dot(x + 12, y + 8, 5, "8bb6dc")
        c.dot(x + 10, y + 7, 2, "c3e3ef")
    elif key == "array":
        for i in range(3):
            c.rect(x + 3 + i * 7, y + 5, 5, 8, "98bde8")
    else:
        c.polygon(((x + 5, y + 5), (x + 12, y + 2), (x + 21, y + 5), (x + 14, y + 8)), "c2e0ff")
        c.polygon(((x + 5, y + 5), (x + 14, y + 8), (x + 14, y + 16), (x + 5, y + 13)), "87acce")
        c.polygon(((x + 14, y + 8), (x + 21, y + 5), (x + 21, y + 13), (x + 14, y + 16)), "567199")


def header(c, title):
    c.rect(0, 0, c.width, 31, TOP)
    c.label(12, 15, title, TEXT, 12, c.width - 24)
    c.rect(12, 28, 77, 2, BLUE)
    c.rect(0, 30, c.width, 1, BORDER)


def draw_right(c, ctx):
    p = ctx.scene.bae
    w, h = c.width, c.height
    c.rect(0, 0, w, h, PANEL)
    area = workspace.node_area(ctx)
    if area:
        from .nodes import library

        entries = library(area.spaces.active)
        title = "添加节点"
    elif model.active(ctx.scene) and model.active(ctx.scene).kind == "ADJUST":
        from .adjustment import PRESETS

        entries = PRESETS
        title = "调整层效果"
    else:
        entries = materials.LIBRARY
        title = "效果和预设"
    header(c, title)
    c.rect(9, 40, w - 18, 23, FIELD)
    c.dot(21, 50, 4.8, DIM)
    c.dot(21, 50, 3.6, FIELD)
    c.line(24, 53, 28, 57, DIM, 1.5)
    c.label(
        34, 51, p.query or ("搜索节点" if area else "搜索效果或预设"), TEXT if p.query else DIM, 11, w - 69
    )
    c.hit(9, 40, w - 18, 23, "search")
    if p.query:
        c.btn(w - 29, 40, 20, 22, "×", "clear", bg=None)
    c.top = 70
    c.bottom = h - 26
    y = c.top - p.library_scroll
    groups = {}
    for key, (cat, name, symbol) in entries.items():
        if p.query.casefold() not in (cat + name + key).casefold():
            continue
        groups.setdefault(cat, []).append((key, name, symbol))
    for cat, items in groups.items():
        collapsed = cat in p.folded.split("|") and not p.query
        if c.top - 11 < y < c.bottom - 9:
            c.rect(0, y, w, 23, "353639")
            c.arrow(15, y + 11, not collapsed)
            c.label(28, y + 11, cat, TEXT, 11, w - 70)
            c.label(w - 16, y + 11, str(len(items)), DIM, 10, align="RIGHT")
            c.hit(0, y, w, 23, "fold", cat)
        y += 23
        if collapsed:
            continue
        for key, name, symbol in items:
            if c.top - 4 <= y < c.bottom - 12:
                if ui.drag.get("item") == key:
                    c.rect(0, y, w, 28, PICK)
                icon(c, 25, y + 5, symbol)
                c.label(61, y + 14, name, TEXT, 11.2, w - 73)
                c.hit(6, y, w - 12, 28, "node" if area else "effect", key)
            y += 28
    if not groups:
        c.label(17, 90, "没有匹配的内容", DIM, 11.5)
    c.top, c.bottom = 0, h
    c.scrollbar(w - 7, 70, h - 96, p.library_scroll, y + p.library_scroll - h + 32)
    c.rect(0, h - 26, w, 26, TOP)
    c.rect(0, h - 26, w, 1, BORDER)
    info = "单击添加，或拖到节点编辑器" if area else "双击添加，或拖到目标图层"
    c.label(10, h - 13, info, DIM, 10.4, w - 16)


def project(c, ctx):
    s = ctx.scene
    p = s.bae
    w, h = c.width, c.height
    c.btn(10, 42, (w - 26) / 2, 24, "导入素材", "load", bg="385577")
    c.btn(16 + (w - 26) / 2, 42, (w - 26) / 2, 24, "新建合成", "new_comp", bg=LINE)
    c.rect(10, 77, w - 20, 55, "212225")
    c.rect(19, 89, 41, 26, "434864")
    c.stroke(19, 89, 41, 26, "9dabe2")
    c.stroke(26, 93, 27, 17, "9dabe2")
    c.label(70, 93, s.name, TEXT, 11.4, w - 88)
    c.label(
        70,
        111,
        f"{s.render.resolution_x} × {s.render.resolution_y}  ·  {num(rate(s))} 帧/秒",
        DIM,
        10,
        w - 78,
    )
    c.hit(10, 77, w - 20, 55, "settings")
    c.rect(0, 143, w, 23, "36373b")
    c.label(12, 154, "合成与素材", DIM, 10.6)
    c.label(w - 15, 154, "类型", DIM, 10.6, align="RIGHT")
    c.top, c.bottom = 166, h - 28
    y = c.top - p.inspector_scroll
    for target in bpy.data.scenes:
        if not target.bae.version or target.bae.is_source:
            continue
        if y >= c.top - 4 and y < h - 34:
            if target == s:
                c.rect(0, y, w, 24, PICK)
            c.stroke(12, y + 7, 13, 10, "a7b2ff")
            c.label(32, y + 12, target.name, TEXT, 11, w - 104)
            c.label(w - 14, y + 12, "主合成", DIM, 10, align="RIGHT")
            c.hit(0, y, w, 24, "project", target.name)
        y += 24
    for r in p.layers:
        if r.kind not in {"IMAGE", "MOVIE", "SOUND", "PSD", "COMP", "FLAT"}:
            continue
        if y >= c.top - 4 and y < h - 34:
            if r.selected:
                c.rect(0, y, w, 24, PICK)
            label, color = model.LABELS[r.kind]
            c.rect(17, y + 7, 10, 10, color)
            c.label(34, y + 12, r.title, TEXT, 11, w - 100)
            c.label(w - 14, y + 12, label, DIM, 10, align="RIGHT")
            c.hit(0, y, w, 24, "asset", r.name)
        y += 24
    c.top, c.bottom = 0, h
    c.scrollbar(w - 7, 166, h - 194, p.inspector_scroll, y + p.inspector_scroll - h + 28)
    c.rect(0, h - 28, w, 28, TOP)
    c.btn(7, h - 24, 83, 20, "合成设置", "settings", bg=None, col=DIM)
    c.label(w - 12, h - 14, clock(s.frame_end - s.frame_start + 1, rate(s)), DIM, 10.3, align="RIGHT")


def inspector(c, ctx, r):
    p = ctx.scene.bae
    w, h = c.width, c.height
    if not r or not r.obj:
        c.label(14, 59, "请在时间轴中选择图层", DIM, 11, w - 24)
        return
    obj = r.obj
    c.label(11, 47, r.title, TEXT, 12, w - 93)
    c.btn(w - 77, 36, 67, 22, "图层设置", "layer_settings", r.name, col=BLUE, bg=LINE)
    c.top, c.bottom = 65, h - 29
    y = c.top - p.inspector_scroll
    items = [(True, "m:" + m.name, m) for m in materials.modifiers(obj)]
    items.extend((False, n["bae_fx"], n) for n in materials.effects(obj))
    if obj.rigid_body:
        from .physics import rig_controls

        c.rect(0, y, w, 26, "383a3f")
        if y >= c.top - 4 and y < c.bottom - 14:
            c.eye(14, y + 12, obj.rigid_body.enabled, "383a3f")
            c.hit(4, y, 22, 25, "fxop", "rig", "toggle")
            c.label(29, y + 12, "主动刚体" if obj.rigid_body.type == "ACTIVE" else "固定碰撞体", TEXT, 11)
            c.btn(w - 36, y, 25, 23, "×", "fxop", "rig", "delete", bg=None)
        y += 26
        for tag, ch in rig_controls(obj):
            if y >= c.top - 4 and y < c.bottom - 10:
                c.stopwatch(17, y + 11, bool(ch.fcurves()), PANEL)
                c.hit(6, y, 23, 22, "clock", r.name, tag)
                c.label(33, y + 11, ch.label, DIM, 11, w - 110)
                value_field(c, w - 77, y + 11, 64, r, tag, ch, 0, ch.values()[0], PANEL)
            y += 22
    if not items and not obj.rigid_body:
        c.label(12, 91, "从右侧拖入效果或双击添加", DIM, 11, w - 24)
    section = None
    for mod, uid, fx in items:
        title = ("物理模拟" if fx.type == "CLOTH" else "修改器") if mod else "图层效果"
        if section != title:
            section = title
            c.rect(0, y, w, 23, FIELD)
            c.label(10, y + 11, title, DIM, 10.8)
            y += 23
            if mod and fx.type != "CLOTH":
                c.label(10, y + 11, "按修改器顺序先处理模型", DIM, 10.1, w - 18)
                y += 22
        name = fx.name if mod else fx.label or fx.name
        shown = fx.show_viewport if mod else not fx.mute
        c.rect(0, y, w, 25, "383a3f")
        if y >= c.top - 4 and y < c.bottom - 14:
            c.eye(14, y + 12, shown, "383a3f")
            c.hit(4, y, 22, 25, "fxop", uid, "toggle")
            c.label(29, y + 12, name, TEXT if shown else DIM, 11, w - 117)
            c.btn(w - 82, y + 1, 22, 23, "↑", "fxop", uid, "up", bg=None)
            c.btn(w - 59, y + 1, 22, 23, "↓", "fxop", uid, "down", bg=None)
            c.btn(w - 36, y + 1, 25, 23, "×", "fxop", uid, "delete", bg=None)
        y += 25
        if not mod or fx.type == "NODES":
            c.btn(11, y + 3, 69, 19, "编辑节点", "nodes", uid, bg=LINE, col=BLUE, size=10)
            if not mod and materials.edited(fx):
                c.label(89, y + 12, "已编辑", GOLD, 10.6, w - 100)
            y += 25
        controls = materials.mod_controls(fx) if mod else materials.fx_controls(fx)
        for tag, ch in controls:
            vector = len(ch.indices) > 1 and not ch.is_color
            if y > c.top - 5 and y < c.bottom - 9:
                c.stopwatch(17, y + 11, bool(ch.fcurves()), PANEL)
                c.hit(6, y, 23, 22, "clock", r.name, tag)
                c.label(33, y + 11, ch.label, DIM, 10.8, w - (47 if vector else 113))
                if ch.is_color:
                    color_field(c, w - 78, y + 11, 60, r, tag, ch)
                elif not vector:
                    value_field(c, w - 77, y + 11, 64, r, tag, ch, 0, ch.values()[0], PANEL)
            y += 22
            if vector:
                if y > c.top - 5 and y < c.bottom - 9:
                    span = (w - 41) / len(ch.indices)
                    for i, val in zip(ch.indices, ch.values()):
                        value_field(
                            c, 30 + i * span, y + 11, span - 4, r, tag, ch, i, val, PANEL, axis=True
                        )
                y += 22
        y += 4
    c.top, c.bottom = 0, h
    c.scrollbar(w - 7, 65, h - 94, p.inspector_scroll, y + p.inspector_scroll - h + 34)
    c.rect(0, h - 29, w, 29, TOP)
    c.btn(9, h - 25, w - 18, 21, "＋ 添加自制效果", "custom", col=BLUE, bg=LINE)


def draw_left(c, ctx):
    p = ctx.scene.bae
    c.rect(0, 0, c.width, c.height, PANEL)
    c.rect(0, 0, c.width, 31, TOP)
    c.rect(0, 30, c.width, 1, BORDER)
    for x, w, title, tag in ((7, 61, "项目", "PROJECT"), (77, 86, "效果控件", "FX")):
        c.btn(x, 0, w, 28, title, "tab", tag, col=TEXT if tag == p.tab else DIM, bg=None, size=11.8)
        if tag == p.tab:
            c.rect(x + 5, 28, w - 10, 2, BLUE)
    if p.tab == "PROJECT":
        project(c, ctx)
    else:
        inspector(c, ctx, model.active(ctx.scene))
