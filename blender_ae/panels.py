# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender-style project tree, effects library and stack controls."""

import bpy

from . import canvas as ui
from . import catalog, icons, materials, model, workspace
from .canvas import (
    BLUE,
    BORDER,
    CARD,
    DIM,
    GOLD,
    PANEL,
    QUIET,
    TEXT,
    TOP,
)
from .timeline import STRIPS, color_field, num, value_field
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


def section(c, y, title, key, opened):
    cmd = ("fold", key)
    if c.hover == cmd:
        c.rect(0, y, c.width, 24, "2a2a2a")
    c.rect(0, y, c.width, 1.1, "171717")
    c.label(11, y + 12.2, title, TEXT if opened else DIM, 11.35, c.width - 42)
    c.menu(c.width - 22, y + 12.2, *cmd)
    c.hit(0, y, c.width, 24, *cmd)
    return y + 24


def draw_right(c, ctx):
    p = ctx.scene.bae
    w, h = c.width, c.height
    c.rect(0, 0, w, h, PANEL)
    area = workspace.node_area(ctx)
    if p.dock_motion and not area:
        from .motion import draw

        return draw(c, ctx)
    item = model.active(ctx.scene)
    adjusting = item and item.kind == "ADJUST"
    folded = set(p.folded.split("|"))
    y = 0
    if area:
        from .nodes import library

        entries = library(area.spaces.active)
        title = {"GeometryNodeTree": "几何节点", "CompositorNodeTree": "合成节点"}.get(
            area.spaces.active.tree_type, "着色器节点"
        )
        c.tab(10, 0, 66, title, True, "search")
        c.menu(86, 12, "search")
        c.iconbtn(w - 30, 3, 21, 19, "BACK", "leave_nodes", col=DIM)
        y = 30
    else:
        compact = h < 400
        if not compact:
            show = "dock:properties" in folded
            y = section(c, y, "属性 · " + (item.title if item else "无选择项"), "dock:properties", show)
            if show and item:
                c.btn(8, y, 60, 19, "图层设置", "layer_settings", item.name, bg=None, col=DIM)
                c.btn(73, y, 60, 19, "编辑材质", "material", bg=None, col=DIM)
                c.btn(138, y, min(62, w - 140), 19, "效果控件", "fx_tab", item.name, bg=None, col=DIM)
                y += 22
            show = "dock:info" not in folded
            y = section(c, y, "信息", "dock:info", show)
            if show:
                if item and item.obj:
                    color = STRIPS.get(item.kind, "998f7f")
                    c.rect(12, y + 3, 10, 10, color)
                    c.label(
                        32,
                        y + 8,
                        "入点  "
                        + str(item.first)
                        + "     出点  "
                        + str(item.end - 1)
                        + "     时长  "
                        + str(item.end - item.first)
                        + " 帧",
                        DIM,
                        10,
                        w - 42,
                    )
                else:
                    r = ctx.scene.render
                    c.rect(12, y + 3, 10, 10, "090909")
                    c.label(
                        32,
                        y + 8,
                        f"{r.resolution_x} × {r.resolution_y}     {num(rate(ctx.scene))} 帧/秒",
                        DIM,
                        10,
                        w - 42,
                    )
                y += 19
        show = "dock:preview" not in folded
        y = section(c, y, "预览", "dock:preview", show)
        if show:
            x = max(12, min(39, w * 0.16))
            for n, (icon, cmd) in enumerate(
                (
                    ("REW", ("first",)),
                    ("FRAME_PREV", ("step", -1)),
                    ("PAUSE" if ctx.screen.is_animation_playing else "PLAY", ("play",)),
                    ("FRAME_NEXT", ("step", 1)),
                    ("FF", ("last",)),
                )
            ):
                c.iconbtn(x + n * 21, y, 21, 19, icon, *cmd, col=DIM, size=13)
            y += 22
        show = "dock:library" not in folded
        y = section(c, y, "调整图层效果" if adjusting else "效果和预设", "dock:library", show)
        aligned = "dock:align" in folded
        end = h - 25 - (64 if aligned else 0)
        if not show:
            from .motion import align_panel

            align_panel(c, section(c, y, "对齐", "dock:align", True))
            return
        if not compact or h > 304:
            section(c, end, "对齐", "dock:align", aligned)
            if aligned:
                from .motion import align_panel

                align_panel(c, end + 24)
        else:
            end = h
        if adjusting:
            from .adjustment import PRESETS

            entries = PRESETS
        else:
            entries = {}
            start = 9
            for key, title, width in (
                ("EFFECT", "效果", 28),
                ("PRESET", "动画预设", 52),
                ("MODEL", "三维", 28),
            ):
                c.tab(start, y, width, title, p.library_tab == key, "library", key)
                start += width + 12
            if p.library_tab != "MODEL":
                c.iconbtn(
                    w - 30,
                    y + 2,
                    18,
                    18,
                    "FILTER",
                    "pending",
                    col=BLUE if p.include_pending else DIM,
                    size=13,
                )
            y += 28
    c.search(7, y, w - 14, p.query)
    y += 23
    groups = {}
    state = {}
    query = p.query.casefold()
    if area or adjusting or p.library_tab == "MODEL":
        if not area and not adjusting:
            entries = {k: v for k, v in materials.LIBRARY.items() if v[0] in {"修改器", "物理模拟", "自制"}}
        for key, (cat, name, symbol) in entries.items():
            if query not in (cat + name + key).casefold():
                continue
            groups.setdefault(cat, []).append((key, name, symbol))
    else:
        if p.library_tab == "EFFECT":
            for key in ("NOISE", "FINE", "CLOUD", "GAMMA"):
                cat, name, symbol = materials.LIBRARY[key]
                if not query or (key != "NOISE" and query in (name + key).casefold()):
                    groups.setdefault("常用", []).append((key, name, symbol))
                    if key == "NOISE":
                        state[key] = "近似"
        for r in catalog.search(p.library_tab, query, p.include_pending):
            state[r.code] = catalog.status(r.code)
            groups.setdefault(r.category, []).append(
                (r.code, r.label, "ACTION" if r.code.startswith("P") else "SHADERFX")
            )
    c.top, c.bottom = y, (h if area else end) - 19

    def fold_key(cat):
        return ("nodes:" if area else "fx:" + p.library_tab + ":") + cat

    def closed(cat):
        if query:
            return False
        default = not (area or adjusting or p.library_tab == "MODEL" or cat in {"常用", "快速动画 · 进入"})
        return default != (fold_key(cat) in folded)

    line = 17.8
    total = sum(18 + (0 if closed(cat) else line * len(items)) for cat, items in groups.items())
    maximum = max(0, total - (c.bottom - c.top))
    scroll = min(p.library_scroll, maximum)
    y -= scroll
    edge = w - (9 if maximum else 4)
    footer = ""
    for cat, items in groups.items():
        opened = not closed(cat)
        tint = CATEGORY_COLORS.get(cat, ui.MODIFIER if area else DIM)
        if y >= c.top - 6 and y + 14 < c.bottom + 2:
            cmd = ("fold", fold_key(cat))
            if c.hover == cmd:
                c.rect(0, y, edge, 18, ui.HOVER)
            c.arrow(9, y + 9, opened, DIM)
            c.icon(24, y + 9, "FILE_FOLDER", tint if area else "aaa79f", 12.7)
            c.label(36, y + 8.8, cat, TEXT, 10.85, edge - 61)
            c.label(edge - 6, y + 8.9, str(len(items)), QUIET, 9.5, align="RIGHT")
            if not query:
                c.hit(0, y, edge, 18, *cmd)
        y += 18
        if not opened:
            continue
        for key, name, symbol in items:
            cy = y + line * 0.5
            if cy >= c.top + 5 and cy <= c.bottom - 5:
                status = state.get(key, "")
                disabled = status == "待实现"
                cmd = ("node" if area else ("catalog_info" if disabled else "effect"), key)
                if ui.drag.get("item") == key or c.hover == cmd:
                    c.rect(0, y, edge, line, "424242" if not disabled else "303030")
                    if key in catalog.RECORDS:
                        item_info = catalog.RECORDS[key]
                        footer = item_info.alias + " · " + status
                kind = catalog.FX.get(key, key)
                if area:
                    c.icon(26, cy, icons.node(key), tint, 13.5)
                elif key in catalog.VECTORS:
                    c.icon(30, cy, key, "ffffff", 15)
                elif kind in SAMPLES:
                    c.sample(30, cy, kind)
                elif symbol == "SHADERFX":
                    c.label(30, cy, "fx", QUIET if disabled else TEXT, 10.7, align="CENTER")
                else:
                    c.icon(
                        30,
                        cy,
                        icons.EFFECT.get(kind, symbol if symbol.isupper() else "SHADERFX"),
                        QUIET if disabled else DIM,
                        13,
                    )
                start = 39 if area else 47
                mark = status if status != "可用" else ""
                c.label(
                    start,
                    cy,
                    name,
                    QUIET if disabled else TEXT,
                    10.45,
                    edge - start - ((59 if len(mark) > 3 else 36) if mark else 6),
                )
                if mark:
                    c.label(edge - 4, cy, mark, QUIET if disabled else "9facae", 9.1, align="RIGHT")
                c.hit(5, y, edge - 5, line, *cmd)
            y += line
    if not groups:
        c.label(12, c.top + 17, "没有匹配的内容", DIM, 10.5, w - 24)
    upper, base = c.top, c.bottom
    c.top, c.bottom = 0, h
    c.scrollbar(w - 6, upper, base - upper, scroll, maximum)
    c.rect(0, base, w, 0.7, "181818")
    if area:
        c.label(10, base + 9.5, "单击或拖入节点编辑器", DIM, 9.9, w - 16)
    elif adjusting or p.library_tab == "MODEL":
        c.label(10, base + 9.5, "双击添加，或拖到图层", DIM, 9.9, w - 16)
    else:
        count, total = catalog.coverage("P" if p.library_tab == "PRESET" else "E")
        if footer:
            c.label(9, base + 9.5, footer, DIM, 9.6, w - 14)
        else:
            c.label(9, base + 9.5, f"已接入 {count} / {total}", DIM, 9.6, w - 86)
            c.label(
                w - 11,
                base + 9.5,
                "隐藏待实现" if p.include_pending else "显示待实现",
                BLUE if p.include_pending else DIM,
                9.6,
                align="RIGHT",
            )
        c.hit(w - 74, base, 74, 18, "pending")


def project(c, ctx):
    from . import preview

    s = ctx.scene
    p = s.bae
    w, h = c.width, c.height
    r = s.render
    top = 33
    thumb = min(104, w * 0.406)
    th = thumb * r.resolution_y / max(1, r.resolution_x)
    if th > 79:
        thumb, th = thumb * 79 / th, 79
    c.rect(6, top, thumb, th, "070707")
    preview.thumbnail(c, s, 6, top, thumb, th)
    x = thumb + 13
    c.label(x, top + 6, s.name, TEXT, 11, w - x - 12)
    c.label(x, top + 20, f"{r.resolution_x} × {r.resolution_y}  (1.00)", DIM, 9.8, w - x - 5)
    c.label(x, top + 34, clock(s.frame_end - s.frame_start + 1, rate(s)), DIM, 9.8, w - x - 4)
    c.label(x, top + 47, f"{num(rate(s))} 帧/秒", DIM, 9.8, w - x - 4)
    c.hit(4, top, w - 9, max(th, 55), "settings")
    y = max(top + th + 11, min(125, h * 0.274))
    c.search(5, y, w - 11, p.project_filter, "project_search")
    y += 24
    namecol = w * 0.57
    c.rect(0, y, w, 17, "282828")
    for x in (8, namecol, namecol + 20, w - 35):
        c.rect(x, y + 3, 0.68, 11, "131313")
    c.label(14, y + 8.5, "名称", DIM, 10.7)
    c.polygon(
        (
            (namecol + 5, y + 4),
            (namecol + 10, y + 4),
            (namecol + 15, y + 9),
            (namecol + 10, y + 14),
            (namecol + 5, y + 9),
        ),
        DIM,
    )
    c.dot(namecol + 7.4, y + 6.6, 0.9, TOP)
    c.label(namecol + 25, y + 8.5, "类型", DIM, 10.7, w - namecol - 60)
    c.label(w - 30, y + 8.5, "大小", DIM, 10.4)
    c.top, c.bottom = y + 17, h - 20
    query = p.project_filter.casefold()
    rows = []
    for scene in bpy.data.scenes:
        if scene.bae.version and not scene.bae.is_source:
            rows.append(
                (scene.name, "合成", "SEQ_STRIP_META", "ac9b7d", scene == s, ("project", scene.name))
            )
    if p.is_source:
        rows.append((s.name, "预合成", "SEQ_STRIP_META", "ac9b7d", True, ("settings",)))
    # Project assets stay separate from the timeline's light/camera/model list.
    seen = set()
    for item in p.layers:
        if (
            not item.source
            and not item.path
            and item.kind not in {"SOLID", "PSD", "IMAGE", "MOVIE", "SOUND"}
        ):
            continue
        key = (item.source.name if item.source else item.title, item.path)
        if key in seen:
            continue
        seen.add(key)
        title, color = model.LABELS.get(item.kind, model.LABELS["OBJECT"])
        rows.append((item.title, title, icons.layer(item), color, False, ("asset", item.name)))
    rows = [row for row in rows if not query or query in (row[0] + row[1]).casefold()]
    maximum = max(0, 16 * len(rows) - (c.bottom - c.top))
    scroll = min(p.inspector_scroll, maximum)
    y = c.top - scroll
    for name, kind, glyph, color, active, cmd in rows:
        if y >= c.top - 3 and y < c.bottom - 7:
            if active or c.hover == cmd:
                c.rect(0, y, w - 4, 15.5, "353535")
                c.rect(3, y, namecol - 4, 15.5, ui.PICK if active else ui.HOVER)
            c.icon(13, y + 7.8, glyph, "292929" if active else DIM, 12)
            if kind == "合成":
                for k, tint in enumerate(("c46262", "6b965d", "6487ab")):
                    c.rect(9 + k * 2.5, y + 5.5, 2.4, 4.7, tint)
            c.label(23, y + 7.6, name, "171717" if active else TEXT, 10.4, namecol - 25)
            c.rect(namecol + 5, y + 3.5, 9, 9, color)
            c.label(namecol + 25, y + 7.6, kind, DIM, 10, w - namecol - 33)
            c.hit(0, y, w - 7, 16, *cmd)
        y += 16
    top = c.top
    c.top, c.bottom = 0, h
    c.scrollbar(w - 6, top, h - top - 20, scroll, maximum)
    c.rect(0, h - 20, w, 0.7, BORDER)
    for index, (glyph, action) in enumerate(
        (("FILE_FOLDER", "load"), ("SEQ_STRIP_META", "new_comp"), ("SETTINGS", "settings"))
    ):
        c.iconbtn(3 + index * 21, h - 19, 20, 18, glyph, action, col=DIM, size=13)
    c.btn(70, h - 19, 56, 18, "新建合成", "new_comp", col=DIM, bg=None, size=10)
    if w > 180:
        c.btn(w - 55, h - 19, 50, 18, "打开示例", "sample", col=DIM, bg=None, size=9.8)


def inspector(c, ctx, r):
    p = ctx.scene.bae
    w, h = c.width, c.height
    if not r or not r.obj:
        c.label(12, 47, "未选择图层", QUIET, 11, w - 20)
        return
    from .physics import rig_controls

    obj = r.obj
    c.rect(0, 31, w, 20, PANEL)
    c.icon(16, 41, icons.layer(r), ui.OBJECT, 14)
    c.label(29, 41, r.title, TEXT, 10.5, w - 59)
    c.iconbtn(w - 27, 31, 21, 20, "SETTINGS", "layer_settings", r.name, size=14)
    c.top, c.bottom = 55, h - 28
    items = []
    if obj.get("bae_controllers"):
        from . import expressions

        items.extend(expressions.panels(obj))
    if obj.get("bae_audio_stack"):
        from . import audiofx

        items.extend(audiofx.panels(obj))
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
    from . import layerfx

    corner_ids = {}
    letters = set()
    tables = {}
    path_effects = {}
    upscalers = set()
    crypto_labels = {}
    marker_fx = set()
    for m in sorted(materials.modifiers(obj), key=lambda item: bool(layerfx.kind_of(item))):
        effect = layerfx.kind_of(m)
        if effect in layerfx.CORNERS:
            corner_ids["m:" + m.name] = effect
        kind = "图层效果" if effect else ("物理模拟" if m.type == "CLOTH" else "修改器")
        if effect == "TEXT_MOTION":
            kind = "文字动画"
        if effect and m.node_group.get("bae_lettering"):
            letters.add("m:" + m.name)
        if effect == "VECTOR_ART":
            kind = "形状内容"
        items.append(
            (
                kind,
                "m:" + m.name,
                m.name,
                m.show_viewport,
                "SHADERFX" if effect else icons.EFFECT.get(m.type, "MODIFIER"),
                m.type == "NODES",
                m.type == "NODES" and materials.node_controls.changed(m.node_group),
                list(materials.mod_controls(m)),
            )
        )
    for n in materials.effects(obj):
        if n.get("kind", "").startswith("MARK_"):
            marker_fx.add(n["bae_fx"])
        if n.get("kind") == "EXR_CRYPTO":
            crypto_labels[n["bae_fx"]] = n.node_tree.get("bae_selected", "")
        if n.get("kind") == "UPSCALE":
            upscalers.add(n["bae_fx"])
        if n.node_tree.get("bae_table"):
            tables[n["bae_fx"]] = n
        inputs = []
        if n.node_tree.get("bae_inputs"):
            from . import references

            inputs = list(references.controls(obj, n))
        if n.node_tree.get("bae_paths"):
            from . import paths

            inputs.extend(paths.controls(obj, n))
            path_effects[n["bae_fx"]] = n.get("kind")
        items.append(
            (
                "图层效果",
                n["bae_fx"],
                n.label or n.name,
                not n.mute,
                icons.EFFECT.get(n.get("kind"), "SHADERFX"),
                True,
                materials.edited(n),
                inputs + list(materials.fx_controls(n)),
            )
        )
    if not items and not obj.get("bae_cine"):
        c.label(w / 2, 82, "双击右侧效果或拖入图层", DIM, 10.4, w - 18, "CENTER")
    section = None
    y = c.top - p.inspector_scroll
    if obj.get("bae_cine") and r.source:
        from . import cineware

        y = cineware.panel(c, y, w, r)
    if obj.get("bae_media_error"):
        c.label(9, y + 9, obj["bae_media_error"], GOLD, 9.8, w - 18)
        y += 20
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
        c.rect(0, y, w - 6, 20, CARD)
        c.arrow(14, y + 10, not closed)
        c.icon(30, y + 10, symbol, ui.MODIFIER if title == "修改器" else ui.DATA, 14)
        c.label(42, y + 10, name, TEXT if enabled else QUIET, 10.3, w - 122)
        c.hit(6, y, w - 83, 20, "stack_fold", uid)
        c.iconbtn(
            w - 76,
            y + 1,
            17,
            18,
            "SETTINGS" if uid.startswith("ctrl:") else ("HIDE_OFF" if enabled else "HIDE_ON"),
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
        c.rect(0, y, w - 6, block + 6, PANEL)
        y += 3
        if nodes:
            tracking_mod = obj.modifiers.get(uid[2:]) if uid.startswith("m:") else None
            c.btn(11, y, 72, 18, "编辑节点", "nodes", uid, icon="NODETREE", bg=None, col=BLUE, size=10)
            if uid in path_effects:
                c.btn(87, y, 71, 18, "钢笔路径", "tool", "PEN", bg=None, col=BLUE, size=10)
                if not edited and path_effects[uid] in {"RESHAPE", "SMEAR", "INNER_OUTER"}:
                    c.label(160, y + 9, "蒙版模式设为无", DIM, 9.4, w - 167)
            if uid in letters:
                c.btn(87, y, 72, 18, "编辑文字", "lettering", r.name, uid[2:], bg=None, col=BLUE, size=10)
                if obj.modifiers[uid[2:]].node_group.get("bae_layerfx") == "PATH_TEXT":
                    c.btn(162, y, 65, 18, "调整路径", "tool", "CORNER", uid[2:], bg=None, col=BLUE, size=10)
            if uid in marker_fx and not edited:
                c.btn(87, y, 80, 18, "添加标记  *", "new_mark", bg=None, col=BLUE, size=10)
                if not obj.get("bae_markers"):
                    c.label(170, y + 9, "尚无标记", DIM, 9.6, w - 175)
            if uid in crypto_labels and not edited:
                c.label(91, y + 9, crypto_labels[uid], DIM, 10, w - 98)
            if uid in upscalers:
                c.btn(87, y, 64, 18, "适合宽度", "fit_fx", uid, "0", bg=None, col=BLUE, size=10)
                c.btn(153, y, 64, 18, "适合高度", "fit_fx", uid, "1", bg=None, col=BLUE, size=10)
            if uid in tables:
                label = "选择 LUT" if tables[uid].get("kind") == "LUT" else "选择映射"
                c.btn(88, y, 70, 18, label, "table", r.name, uid, bg=None, col=BLUE, size=10)
                if not edited:
                    c.label(161, y + 9, tables[uid].get("bae_filename", "未选择"), DIM, 9.5, w - 167)
            if uid in corner_ids:
                controls_name = {
                    "BEZIER_WARP": "调整曲线",
                    "MESH_WARP": "调整网格",
                    "LIQUIFY": "使用画笔",
                }.get(corner_ids[uid], "调整四角")
                c.btn(87, y, 71, 18, controls_name, "tool", "CORNER", uid[2:], bg=None, col=BLUE, size=10)
                if corner_ids[uid] in {"MESH_WARP", "BEZIER_WARP"}:
                    tree = obj.modifiers[uid[2:]].node_group
                    label = "品质"
                    if tree.get("bae_grid"):
                        cols, rows = tree["bae_grid"]
                        label = f"{rows} × {cols}"
                    c.btn(
                        161, y, 55, 18, label, "mesh_options", r.name, uid[2:], bg=None, col=BLUE, size=10
                    )
            if edited:
                left = (
                    (219 if corner_ids[uid] in {"MESH_WARP", "BEZIER_WARP"} else 161)
                    if uid in corner_ids
                    else 91
                )
                if uid in tables or uid in letters or uid in path_effects:
                    left = (
                        226
                        if uid in letters
                        and obj.modifiers[uid[2:]].node_group.get("bae_layerfx") == "PATH_TEXT"
                        else 160
                    )
                if uid in upscalers:
                    left = 219
                c.label(left, y + 9, "已编辑", GOLD, 9.8, w - left - 12)
            if tracking_mod and tracking_mod.node_group and tracking_mod.node_group.get("bae_tracking"):
                from . import tracking

                y = tracking.panel(c, y, w, r, tracking_mod)
            else:
                y += 22
        subsection = None
        extra_heading = False
        for tag, ch in controls:
            if ch.added and not extra_heading:
                if y >= c.top - 3 and y < c.bottom - 8:
                    c.label(21, y + 10, "新增参数", DIM, 9.8, w - 34)
                    c.rect(73, y + 10, w - 84, 0.65, "484848")
                y += 20
                extra_heading = True
            if ch.section:
                key = "params:" + uid + ":" + ch.section
                opened = key in p.folded.split("|")
                if ch.section != subsection:
                    if y >= c.top - 3 and y < c.bottom - 8:
                        c.arrow(22, y + 10, opened)
                        c.label(34, y + 10, ch.section, TEXT, 10, w - 44)
                        c.hit(11, y, w - 21, 20, "fold", key)
                    y += 20
                subsection = ch.section
                if not opened:
                    continue
            else:
                subsection = None
            vector = len(ch.indices) > 1 and not ch.is_color
            if y >= c.top - 3 and y < c.bottom - 8:
                if ch.keyable:
                    c.iconbtn(
                        8,
                        y + 1,
                        18,
                        18,
                        "UI_STOPWATCH_ON" if ch.fcurves() else "UI_STOPWATCH",
                        "clock",
                        r.name,
                        tag,
                        col=BLUE if ch.fcurves() else DIM,
                        size=13,
                    )
                value_width = min(110, max(55, w * 0.41)) if ch.choices else 56
                locator = (
                    vector
                    and ch.unit == "m"
                    and len(ch.indices) == 2
                    and (tag.startswith("fx:") or tag.startswith("mod:") and uid not in corner_ids)
                    and obj.get("bae_size")
                )
                c.label(
                    29,
                    y + 10,
                    ch.label,
                    TEXT,
                    9.9,
                    w - (66 if locator else 45 if vector else 49 + value_width),
                )
                if locator:
                    c.iconbtn(
                        w - 38,
                        y,
                        21,
                        20,
                        "PIVOT_CURSOR",
                        "tool",
                        "POINT",
                        tag,
                        col=BLUE if p.tool == "POINT" else DIM,
                        size=15,
                    )
                if ch.is_color:
                    color_field(c, w - 70, y + 10, 56, r, tag, ch)
                elif not vector:
                    value_field(
                        c, w - 14 - value_width, y + 10, value_width, r, tag, ch, 0, ch.values()[0], CARD
                    )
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
    c.rect(0, h - 28, w, 0.7, BORDER)
    if obj.get("bae_controllers") and w >= 183:
        c.label(w - 9, h - 14, "右键参数关联控件", DIM, 9.3, w - 112, "RIGHT")
    c.btn(6, h - 24, 89, 20, "添加自制效果", "custom", icon="ADD", bg=None, col=TEXT)


def draw_left(c, ctx):
    p = ctx.scene.bae
    w = c.width
    c.rect(0, 0, w, c.height, PANEL)
    item = model.active(ctx.scene)
    label = "效果控件" + (("  " + item.title) if item else "（无）")
    span = min(w - 82, max(88, w * 0.51))
    c.tab(12, 0, span, label, p.tab == "FX", "tab", "FX")
    x = span + 27
    c.tab(x, 0, 34, "项目", p.tab == "PROJECT", "tab", "PROJECT")
    c.menu(x + 40, 12, "load" if p.tab == "PROJECT" else "context")
    if p.tab == "PROJECT":
        c.rect(x + 33, 22.5, 14, 1.55, TEXT)
    if p.tab == "PROJECT":
        project(c, ctx)
    else:
        inspector(c, ctx, model.active(ctx.scene))
