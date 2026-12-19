# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender-style project tree, effects library and stack controls."""

import bpy

from . import canvas as ui
from . import icons, materials, model, workspace
from .canvas import (
    ACCENT,
    BLUE,
    BORDER,
    CARD,
    DIM,
    FIELD,
    GOLD,
    LINE,
    PANEL,
    PICK,
    QUIET,
    TEXT,
    TOP,
)
from .timeline import color_field, num, value_field
from .timing import clock, rate

SAMPLES = {
    "NOISE",
    "CLOUD",
    "FINE",
    "CHECK",
    "BRIGHT",
    "HUE",
    "GAMMA",
    "MONO",
    "INVERT",
    "GLOW",
    "BLUR",
    "BLOOM",
    "EXPOSURE",
}
CATEGORY_COLORS = {
    "输入": "df8296",
    "输出": "df8296",
    "颜色": "dbcb79",
    "颜色校正": "dbcb79",
    "着色器": "8fc779",
    "几何": "70ceb1",
    "网格": "70ceb1",
    "纹理": "e7a568",
    "矢量": "9aacf6",
    "转换器": "83b7df",
    "组": "adce76",
    "生成": "e7a568",
    "修改器": "83a9f5",
    "物理模拟": "d19cea",
    "自制": "91cc7e",
}
LARGE = 26


def header(c):
    c.rect(0, 0, c.width, LARGE, TOP)
    c.rect(0, LARGE - 0.66, c.width, 0.66, BORDER)


def row_bg(c, y, h, cmd, selected=False, side=4):
    hot = c.hover == cmd
    if selected or hot:
        c.rounded(side, y, c.width - 2 * side, h, PICK if selected else "4a4a4a", 3)
    c.hit(side, y, c.width - 2 * side, h, *cmd)


def draw_right(c, ctx):
    p = ctx.scene.bae
    w, h = c.width, c.height
    c.rect(0, 0, w, h, PANEL)
    area = workspace.node_area(ctx)
    item = model.active(ctx.scene)
    if area:
        from .nodes import library

        entries = library(area.spaces.active)
        title = {"GeometryNodeTree": "几何节点", "CompositorNodeTree": "合成节点"}.get(
            area.spaces.active.tree_type, "着色器节点"
        )
        glyph = "NODETREE"
    elif item and item.kind == "ADJUST":
        from .adjustment import PRESETS

        entries = PRESETS
        title = "调整层效果"
        glyph = "SEQ_STRIP_MODIFIER"
    else:
        entries = materials.LIBRARY
        title = "效果和预设"
        glyph = "SHADERFX"
    header(c)
    c.icon(14, 12.5, glyph, ui.DATA if area else ui.MODIFIER, 16)
    c.label(28, 12.5, title, TEXT, 10.8, w - 73)
    if area:
        c.iconbtn(w - 25, 3, 20, 19, "BACK", "leave_nodes", bg=FIELD)
    else:
        c.iconbtn(w - 27, 3, 21, 19, "ADD", "custom", bg=FIELD)
    c.rounded(7, 31, w - 14, 20, BORDER if c.hover != ("search",) else LINE, 4.5)
    c.rounded(7.7, 31.7, w - 15.4, 18.6, FIELD, 4)
    c.icon(18, 41, "VIEWZOOM", DIM, 14)
    c.label(
        30,
        41,
        p.query or ("搜索节点" if area else "搜索效果或预设"),
        TEXT if p.query else QUIET,
        10.6,
        w - 58,
    )
    c.hit(7, 31, w - 14, 20, "search")
    if p.query:
        c.iconbtn(w - 28, 31, 19, 20, "X", "clear", size=13)
    groups = {}
    query = p.query.casefold()
    for key, (cat, name, symbol) in entries.items():
        if query not in (cat + name + key).casefold():
            continue
        groups.setdefault(cat, []).append((key, name, symbol))
    c.top, c.bottom = 56, h - 20
    folded = set(p.folded.split("|")) if not query else set()
    line = 19.5 if area else 21
    total = sum(24 + (0 if cat in folded else line * len(items) + 4) for cat, items in groups.items())
    maximum = max(0, total - (c.bottom - c.top))
    scroll = min(p.library_scroll, maximum)
    y = c.top - scroll
    end = w - (9 if maximum else 5)
    for cat, items in groups.items():
        closed = cat in folded
        tint = CATEGORY_COLORS.get(cat, ui.MODIFIER if area else DIM)
        if y + 20 >= c.top and y < c.bottom:
            c.rounded(4, y, end - 4, 20, LINE if c.hover == ("fold", cat) else CARD, 3.7)
            c.arrow(14, y + 10, not closed, TEXT)
            c.label(26, y + 10, cat, TEXT, 10.5, end - 60)
            c.label(end - 8, y + 10, str(len(items)), DIM, 9.7, align="RIGHT")
            c.hit(4, y, end - 4, 20, "fold", cat)
        y += 20
        if not closed:
            block = line * len(items)
            c.rounded(5, y, end - 6, block + 3, "262626", 3)
            y += 1.5
            for key, name, symbol in items:
                cy = y + line * 0.5
                cmd = ("node" if area else "effect", key)
                if cy >= c.top + 6 and cy <= c.bottom - 6:
                    if ui.drag.get("item") == key or c.hover == cmd:
                        c.rounded(
                            6, y, end - 8, line, ACCENT if ui.drag.get("item") == key else "454545", 2.5
                        )
                    if area:
                        c.icon(23, cy, icons.node(key), tint, 15)
                    elif key in SAMPLES:
                        c.sample(24, cy, key)
                    else:
                        c.icon(
                            24,
                            cy,
                            icons.EFFECT.get(key, symbol if symbol.isupper() else "SHADERFX"),
                            tint,
                            15.5,
                        )
                    start = 39 if area else 43
                    c.label(start, cy, name, TEXT, 10.4, end - start - 6)
                    c.hit(5, y, end - 5, line, *cmd)
                y += line
            y += 2.5
        y += 4
    if not groups:
        c.label(w / 2, 80, "没有匹配的内容", DIM, 10.6, w - 24, "CENTER")
    c.top, c.bottom = 0, h
    c.scrollbar(w - 6, 56, h - 76, scroll, maximum)
    c.rect(0, h - 19, w, 19, TOP)
    c.rect(0, h - 19, w, 0.67, BORDER)
    c.icon(13, h - 9.6, "GRIP_V", DIM, 13)
    c.label(25, h - 9.5, "单击或拖入节点编辑器" if area else "双击添加，或拖到图层", DIM, 9.6, w - 29)


def project(c, ctx):
    s = ctx.scene
    p = s.bae
    w, h = c.width, c.height
    width = (w - 17) / 2
    c.btn(6, 31, width, 20, "导入素材", "load", icon="IMPORT", bg=LINE)
    c.btn(11 + width, 31, width, 20, "新建合成", "new_comp", icon="ADD", bg=LINE)
    c.rounded(5, 57, w - 10, 39, "212121", 3)
    c.icon(22, 76, "RENDER_RESULT", ui.DATA, 22)
    c.label(42, 68, s.name, TEXT, 10.8, w - 49)
    c.label(
        42,
        84,
        f"{s.render.resolution_x} × {s.render.resolution_y}   {num(rate(s))} 帧/秒",
        DIM,
        9.3,
        w - 47,
    )
    c.hit(6, 57, w - 12, 39, "settings")
    c.top, c.bottom = 101, h - 21
    comps = [sc for sc in bpy.data.scenes if sc.bae.version and not sc.bae.is_source]
    rows = [("主合成", comps), ("当前合成", list(p.layers))]
    total = sum(22 + len(r) * 18 for _, r in rows)
    maximum = max(0, total - (c.bottom - c.top))
    scroll = min(p.inspector_scroll, maximum)
    y = c.top - scroll
    c.rect(0, c.top, w, c.bottom - c.top, TOP)
    for group, items in rows:
        c.rect(0, y, w, 20, CARD)
        c.label(10, y + 10, group, TEXT, 10.3, w - 50)
        c.label(w - 16, y + 10, str(len(items)), DIM, 9.5, align="RIGHT")
        y += 21
        for i, r in enumerate(items):
            if c.top - 5 < y < c.bottom - 9:
                if group == "主合成":
                    name, icon, color, selected, cmd = (
                        r.name,
                        "SCENE_DATA",
                        ui.DATA,
                        r == s,
                        ("project", r.name),
                    )
                else:
                    name, icon, color, selected, cmd = (
                        r.title,
                        icons.layer(r),
                        model.LABELS.get(r.kind, model.LABELS["OBJECT"])[1],
                        r.selected,
                        ("asset", r.name),
                    )
                if i % 2:
                    c.rect(0, y, w, 18, "ffffff04")
                row_bg(c, y, 18, cmd, selected, side=2)
                c.icon(16, y + 9, icon, TEXT if selected else color, 14)
                c.label(30, y + 8.7, name, TEXT if selected else "d4d4d4", 10.3, w - 58)
                if group == "主合成":
                    c.iconbtn(w - 30, y, 19, 18, "SETTINGS", "settings", size=12)
                else:
                    c.iconbtn(
                        w - 30,
                        y,
                        19,
                        18,
                        "HIDE_OFF" if r.enabled else "HIDE_ON",
                        "flag",
                        r.name,
                        "enabled",
                        col=DIM,
                        size=13,
                    )
            y += 18
        y += 1
    c.top, c.bottom = 0, h
    c.scrollbar(w - 6, 101, h - 122, scroll, maximum)
    c.rect(0, h - 20, w, 20, TOP)
    c.rect(0, h - 20, w, 0.7, BORDER)
    c.btn(4, h - 19, 69, 18, "合成设置", "settings", bg=None, icon="SETTINGS", size=9.7)
    c.label(w - 9, h - 10, clock(s.frame_end - s.frame_start + 1, rate(s)), DIM, 9.5, align="RIGHT")


def inspector(c, ctx, r):
    p = ctx.scene.bae
    w, h = c.width, c.height
    if not r or not r.obj:
        c.icon(w / 2, 70, "OUTLINER", DIM, 24)
        c.label(w / 2, 98, "请在时间轴选择图层", DIM, 10.6, w - 18, "CENTER")
        return
    from .physics import rig_controls

    obj = r.obj
    c.rounded(5, 31, w - 10, 20, FIELD, 3)
    c.icon(16, 41, icons.layer(r), ui.OBJECT, 14)
    c.label(29, 41, r.title, TEXT, 10.5, w - 59)
    c.iconbtn(w - 27, 31, 21, 20, "SETTINGS", "layer_settings", r.name, size=14)
    c.top, c.bottom = 55, h - 28
    items = []
    if obj.rigid_body:
        rb = obj.rigid_body
        items.append(
            (
                "物理模拟",
                "rig",
                "主动刚体" if rb.type == "ACTIVE" else "固定碰撞体",
                rb.enabled,
                "RIGID_BODY",
                False,
                False,
                list(rig_controls(obj)),
            )
        )
    for m in materials.modifiers(obj):
        kind = "物理模拟" if m.type == "CLOTH" else "修改器"
        items.append(
            (
                kind,
                "m:" + m.name,
                m.name,
                m.show_viewport,
                icons.EFFECT.get(m.type, "MODIFIER"),
                m.type == "NODES",
                False,
                list(materials.mod_controls(m)),
            )
        )
    for n in materials.effects(obj):
        items.append(
            (
                "图层效果",
                n["bae_fx"],
                n.label or n.name,
                not n.mute,
                icons.EFFECT.get(n.get("kind"), "SHADERFX"),
                True,
                materials.edited(n),
                list(materials.fx_controls(n)),
            )
        )
    if not items:
        c.label(w / 2, 82, "双击右侧效果或拖入图层", DIM, 10.4, w - 18, "CENTER")
    section = None
    y = c.top - p.inspector_scroll
    for title, uid, name, enabled, symbol, nodes, edited, controls in items:
        if section != title:
            section = title
            c.label(9, y + 9, title, DIM, 9.8, w - 18)
            c.rect(58, y + 9, w - 70, 0.65, "494949")
            y += 18
            if section == "修改器":
                c.label(9, y + 7, "先处理模型，顺序仅在本组生效", QUIET, 9.1, w - 15)
                y += 16
        closed = uid in p.folded.split("|")
        c.rounded(5, y, w - 13, 20, CARD, 3)
        c.arrow(14, y + 10, not closed)
        c.icon(30, y + 10, symbol, ui.MODIFIER if title == "修改器" else ui.DATA, 14)
        c.label(42, y + 10, name, TEXT if enabled else QUIET, 10.3, w - 122)
        c.hit(6, y, w - 83, 20, "stack_fold", uid)
        c.iconbtn(
            w - 76,
            y + 1,
            17,
            18,
            "HIDE_OFF" if enabled else "HIDE_ON",
            "fxop",
            uid,
            "toggle",
            col=TEXT if enabled else DIM,
            size=13,
        )
        if uid != "rig":
            c.iconbtn(w - 59, y + 1, 16, 18, "TRIA_UP", "fxop", uid, "up", size=12)
            c.iconbtn(w - 43, y + 1, 16, 18, "TRIA_DOWN", "fxop", uid, "down", size=12)
        c.iconbtn(w - 27, y + 1, 17, 18, "X", "fxop", uid, "delete", size=12)
        y += 20
        if closed:
            y += 3
            continue
        block = sum(39 if len(ch.indices) > 1 and not ch.is_color else 20 for tag, ch in controls) + (
            22 if nodes else 0
        )
        c.rounded(5, y, w - 13, block + 6, "252525", 3)
        y += 3
        if nodes:
            c.btn(11, y, 72, 18, "编辑节点", "nodes", uid, icon="NODETREE", bg=LINE, size=10)
            if edited:
                c.label(91, y + 9, "已编辑", GOLD, 9.8, w - 103)
            y += 22
        for tag, ch in controls:
            vector = len(ch.indices) > 1 and not ch.is_color
            if y >= c.top - 3 and y < c.bottom - 8:
                c.iconbtn(
                    8,
                    y + 1,
                    18,
                    18,
                    "TIME",
                    "clock",
                    r.name,
                    tag,
                    col=BLUE if ch.fcurves() else DIM,
                    size=13,
                )
                c.label(29, y + 10, ch.label, TEXT, 9.9, w - (45 if vector else 105))
                if ch.is_color:
                    color_field(c, w - 70, y + 10, 56, r, tag, ch)
                elif not vector:
                    value_field(c, w - 70, y + 10, 56, r, tag, ch, 0, ch.values()[0], CARD)
            y += 20
            if vector:
                if y >= c.top - 3 and y < c.bottom - 8:
                    span = (w - 29) / len(ch.indices)
                    for i, val in zip(ch.indices, ch.values()):
                        value_field(c, 15 + i * span, y + 9, span - 2, r, tag, ch, i, val, CARD, axis=True)
                y += 19
        y += 7
    c.top, c.bottom = 0, h
    c.scrollbar(w - 6, 55, h - 83, p.inspector_scroll, y + p.inspector_scroll - h + 30)
    c.rect(0, h - 28, w, 28, TOP)
    c.btn(6, h - 24, w - 12, 20, "添加自制效果", "custom", icon="ADD", bg=LINE)


def draw_left(c, ctx):
    p = ctx.scene.bae
    w = c.width
    c.rect(0, 0, w, c.height, PANEL)
    header(c)
    for x, width, title, tag, glyph in (
        (5, (w - 12) * 0.41, "项目", "PROJECT", "OUTLINER"),
        (6 + (w - 12) * 0.41, (w - 12) * 0.59, "效果控件", "FX", "SHADERFX"),
    ):
        c.btn(
            x,
            3,
            width,
            19,
            title,
            "tab",
            tag,
            icon=glyph,
            col=TEXT if p.tab == tag else DIM,
            bg=ACCENT if p.tab == tag else FIELD,
            size=10.5,
        )
    if p.tab == "PROJECT":
        project(c, ctx)
    else:
        inspector(c, ctx, model.active(ctx.scene))
