# SPDX-License-Identifier: GPL-3.0-or-later
"""Pick a chain on the artwork, and animate the end handles in the same viewport."""

import math

from mathutils import Vector

from . import canvas as ui
from . import deform, layerfx, model, point_tools, puppet, sway, workspace
from .dialogs import finish

TOOL = "PUPPET"
state = point_tools.state
LABELS = {**puppet.NAMES, **sway.NAMES}


def active_modifier(r):
    m = r.obj.modifiers.get(state.get("modifier", ""))
    return m if m and layerfx.kind_of(m) in LABELS else None


def pin_chain(scene, r):
    pins = list(deform.pin_channels(r.obj))
    chosen = (
        point_tools.pin_selection(r)
        if scene.bae.tool == "PIN" and state.get("uid") == r.name
        else {tag for uid, tag, _ in ui.key_selection if uid == r.name and tag.startswith("pin:")}
    )
    if len(chosen) == 3:
        pins = [(tag, ch) for tag, ch in pins if tag in chosen]
    return [ch.values() for _, ch in pins] if len(pins) == 3 else []


def start(ctx, kind, modifier="", manual=False):
    scene = ctx.scene
    p = scene.bae
    r = model.active(scene)
    obj = puppet.check(r)
    mod = obj.modifiers.get(modifier) if modifier else None
    if modifier:
        if not mod or layerfx.kind_of(mod) not in LABELS:
            raise ValueError("找不到可编辑的绑定")
        kind = layerfx.kind_of(mod)
    elif kind in puppet.JOINTS:
        mod = next((m for m in obj.modifiers if layerfx.kind_of(m) in puppet.JOINTS), None)
        if mod and layerfx.kind_of(mod) != kind:
            raise ValueError(f"当前图层已有{LABELS[layerfx.kind_of(mod)]}，请在绑定列表移除后再换类型")
    created = False
    if not mod and not manual and kind in puppet.JOINTS and (points := pin_chain(scene, r)):
        mod = puppet.bind(scene, r, kind, points)
        created = True
    elif kind in {"FROM_PINS", "CLOTH"}:
        selected = point_tools.pin_selection(r) if p.tool == "PIN" and state.get("uid") == r.name else set()
        mod = sway.from_pins(
            scene, r, selected if len(selected) >= 2 else (), "STRAND" if kind == "FROM_PINS" else "CLOTH"
        )
        kind = layerfx.kind_of(mod)
        created = True
    elif not mod and kind == "SWAY":
        mod = sway.bind(scene, r, kind=kind)
        created = True
    if kind not in LABELS:
        raise ValueError("请选择手臂、身体、腿脚或自动摇摆")
    ui.key_selection.clear()
    p.pointer = "SELECT"
    p.tool = TOOL
    state.clear()
    state.update(uid=r.name, rig=kind, points=[], modifier=mod.name if mod else "")
    if mod:
        reveal(ctx, r, mod)
    else:
        workspace.redraw(ctx)
    return created


def reveal(ctx, r, mod):
    from . import property_groups

    p = ctx.scene.bae
    p.tab = "FX"
    p.inspector_scroll = 0
    r.expanded = "E"
    r.hidden_props = ""
    property_groups.reveal(r, "m:" + mod.name)
    p.scroll = p.layers.find(r.name) * 22
    state.update(modifier=mod.name, points=[])
    finish(ctx, sync=False)


def guides(m):
    kind = layerfx.kind_of(m)
    controls = puppet.controls(m)
    if kind in puppet.JOINTS:
        first, middle, last = puppet.JOINTS[kind]
        a, b, c = puppet.pose(m)
        target = puppet.planar(controls[last][1].values())
        yield controls[first][0], a, first
        yield "bend", b, middle
        yield controls[last][0], c, last
        if (target - c).length > 0.0005:
            yield controls[last][0], target, "目标"
    else:
        for name in sway.tags(m.node_group["bae_guide_count"]):
            key, ch = controls[name]
            yield key, puppet.planar(ch.values()), name


def overlay(ctx, r):
    mod = active_modifier(r)
    kind = state.get("rig")
    if kind not in LABELS:
        return
    c = ui.Canvas(ctx, "POINTS")
    if mod:
        items = list(guides(mod))
    else:
        names = puppet.JOINTS.get(kind, ("发根", "发梢"))
        items = [(None, p, names[i]) for i, p in enumerate(state["points"])]
    previous = None
    ink = "69c4ff" if kind in puppet.JOINTS else "ffd260"
    for i, (key, p, label) in enumerate(items):
        q = point_tools.project(ctx, r.obj, p)
        if q is None:
            continue
        x, y = c.coords(*q)
        color = "ffa352" if key == "bend" or label == "目标" else ink
        if previous:
            c.line(*previous, x, y, "1c2731", 3.2)
            c.line(*previous, x, y, color, 1.35)
        previous = (x, y)
    for i, (key, p, label) in enumerate(items):
        q = point_tools.project(ctx, r.obj, p)
        if q is None:
            continue
        x, y = c.coords(*q)
        color = "ffa352" if key == "bend" or label == "目标" else ink
        s = 6 if key == "bend" else 7
        c.dot(x, y, s + 1.4, "142230")
        c.dot(x, y, s, color)
        c.dot(x, y, s - 2.1, "273541")
        if key != "bend":
            c.dot(x, y, 1.8, color)
        if label != "目标":
            width = 10.5 * len(label) + 8
            left = x + 11 if x + width + 11 < c.width else x - width - 11
            c.rect(left, y - 8, width, 16, "14171bec")
            c.label(left + 4, y, label, ui.TEXT, 10.3, width - 5)
    if not mod:
        names = puppet.JOINTS.get(kind, ("发根", "发梢"))
        step = min(len(items), len(names) - 1)
        message = f"{LABELS[kind]}    {step + 1} / {len(names)}    点击{names[step]}    ·    退格撤回    ·    Esc 取消"
    elif kind in puppet.JOINTS:
        first, mid, end = puppet.JOINTS[kind]
        message = f"拖动{first}或{end}打帧    ·    点击{mid}换向    ·    Esc 退出"
    else:
        message = "拖动控制点调整位置    ·    空格预览    ·    Esc 退出"
    width = min(c.width - 24, ui.text_width(message, round(10.5 * c.scale)) / c.scale + 21)
    c.rect(12, 48, width, 22, "151515e8")
    c.label(22, 59, message, ui.TEXT, 10.5, width - 18)
    c.finish()


def invoke(op, ctx, r, event):
    mod = active_modifier(r)
    if event.type in {"RET", "NUMPAD_ENTER"}:
        point_tools.stop(ctx.scene)
        return {"CANCELLED"}
    pos = point_tools.unproject(ctx, r.obj, event.mouse_x, event.mouse_y)
    if pos is None:
        return {"CANCELLED"}
    if not mod:
        if state.get("modifier"):
            point_tools.stop(ctx.scene)
            return {"CANCELLED"}
        points = state["points"]
        if any((Vector(pos) - Vector(other)).length < 0.0001 for other in points):
            raise ValueError("控制点太近，请换个位置")
        kind = state["rig"]
        pending = [*points, pos]
        if len(pending) < (3 if kind in puppet.JOINTS else 2):
            points.append(pos)
            workspace.redraw(ctx)
            return {"CANCELLED"}
        if kind in puppet.JOINTS:
            mod = puppet.bind(ctx.scene, r, kind, pending)
        else:
            mod = sway.bind(ctx.scene, r, pending)
        reveal(ctx, r, mod)
        return {"FINISHED"}
    distance = 15 * ctx.preferences.system.ui_scale
    selected = None
    for key, p, _ in guides(mod):
        xy = point_tools.project(ctx, r.obj, p)
        if xy is None:
            continue
        d = (xy - Vector((event.mouse_region_x, event.mouse_region_y))).length
        if d < distance:
            selected, distance = key, d
    if selected == "bend":
        channel = puppet.connectors(mod)["反向弯曲"]
        channel.set(0, 1 - int(channel.values()[0]))
        channel.auto(ctx.scene.frame_current, 0)
        finish(ctx, sync=False)
        return {"FINISHED"}
    if selected:
        point_tools.begin_drag(op, r, [selected], pos)
        if op.grid_edit:
            ctx.window_manager.modal_handler_add(op)
            return {"RUNNING_MODAL"}
    return {"CANCELLED"}


def glyph(c, x, y, kind, col):
    if kind in puppet.JOINTS:
        pts = {
            "ARM": ((-10, -3), (-2, 8), (9, -8)),
            "LEG": ((-6, -10), (5, -1), (0, 10)),
            "BODY": ((0, 10), (-3, 0), (1, -10)),
        }[kind]
        coords = [(x + a, y + b) for a, b in pts]
        c.polyline(coords, col, 1.6)
        for a, b in coords:
            c.dot(a, b, 3.2, col)
            c.dot(a, b, 1.65, ui.PANEL)
    elif kind == "STRAND":
        for j in range(3):
            c.polyline(
                [(x - 9 + j * 6 + math.sin(i * 0.39 + j * 0.5) * 3.4, y - 11 + i) for i in range(23)],
                col,
                1.25,
            )
    elif kind == "SWAY":
        c.polyline(
            [(x - 12, y - 9), (x + 6, y - 9), (x + 12, y + 8), (x - 5, y + 8), (x - 12, y - 9)], col, 1.4
        )
        c.dot(x - 3, y - 9, 2.5, col)
    else:
        c.icon(x, y, "PINNED", col, 20)


def page(c, ctx, w, y):
    r = model.active(ctx.scene)
    x = 12
    c.rect(0, y, w, 29, ui.PANEL)
    c.label(x, y + 14, r.title if r else "选择一个人物图层", ui.TEXT, 11.5, w - 24)
    y += 36
    picking = state.get("rig") if ctx.scene.bae.tool == TOOL and not state.get("modifier") else None
    instructions = ""
    if picking in LABELS:
        steps = puppet.JOINTS.get(picking, ("发根", "发梢"))
        index = min(len(steps) - 1, len(state.get("points", [])))
        instructions = f"{index + 1}/{len(steps)}   在画面点{steps[index]}"
    elif (
        r
        and r.obj
        and not r.locked
        and pin_chain(ctx.scene, r)
        and not any(layerfx.kind_of(m) in puppet.JOINTS for m in r.obj.modifiers)
    ):
        instructions = "按图钉顺序绑定   Shift 重新点选"
    for name, options in [
        ("三点绑定", [("ARM", "手臂"), ("BODY", "身体"), ("LEG", "腿脚")]),
        ("自动摇摆", [("STRAND", "发丝"), ("FROM_PINS", "沿图钉"), ("SWAY", "整层")]),
    ]:
        c.label(x, y + 8, name, ui.DIM, 10.7)
        if instructions and name == ("自动摇摆" if picking in sway.NAMES else "三点绑定"):
            c.label(68, y + 8, instructions, ui.BLUE, 9.25, w - 73)
        else:
            c.rect(66, y + 8, w - 78, 1, "242424")
        y += 24
        for i, (kind, label) in enumerate(options):
            ww = (w - 12) / 3
            cx = 6 + ww * (i + 0.5)
            cmd = ("puppet", kind)
            active = ctx.scene.bae.tool == TOOL and state.get("rig") == kind
            col = ui.BLUE if active or c.hover == cmd else ui.TEXT
            glyph(c, cx, y + 12, kind, col)
            c.label(cx, y + 39, label, col, 10.8, ww - 3, "CENTER")
            c.hit(cx - ww / 2, y - 3, ww, 51, *cmd)
        y += 58
    if not r or not r.obj:
        return
    mods = [m for m in r.obj.modifiers if layerfx.kind_of(m) in LABELS]
    if mods:
        c.rect(0, y, w, 24, ui.PANEL)
        c.label(x, y + 12, "当前图层", ui.TEXT, 10.8, w - 22)
        y += 25
    for m in mods:
        if y + 24 > c.height:
            break
        selected = ctx.scene.bae.tool == TOOL and state.get("modifier") == m.name
        if selected:
            c.rect(0, y, w, 24, "405365")
        c.iconbtn(
            6,
            y,
            20,
            22,
            "HIDE_OFF" if m.show_viewport else "HIDE_ON",
            "fxop",
            "m:" + m.name,
            "toggle",
            size=14,
        )
        c.btn(26, y, w - 51, 24, m.name, "puppet", "EDIT", m.name, bg=None, size=10.7)
        c.iconbtn(w - 22, y, 18, 22, "X", "fxop", "m:" + m.name, "delete", size=13)
        y += 24
    if ctx.scene.bae.tool == TOOL:
        c.btn(8, y + 10, w - 16, 22, "完成     Enter", "puppet", "END", bg=ui.PANEL, size=11)
