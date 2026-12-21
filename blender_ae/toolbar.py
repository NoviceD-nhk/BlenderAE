# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared tool choices for the header and the composition viewer."""

from types import SimpleNamespace

import bpy

from . import canvas as ui
from . import engine, model, workspace

FORMS = ("RECT", "ELLIPSE", "TRIANGLE", "STAR")
NAMES = {
    "SCALE": "缩放工具（Blender 原生）",
    "MOVE": "位移工具（Blender 原生）",
    "SELECT": "选择工具   V",
    "HAND": "抓手工具   H",
    "ZOOM": "缩放工具   Z",
    "SPIN": "旋转工具   W",
    "ORBIT": "环绕视图   C",
    "ANCHOR": "锚点工具   Y",
    "TEXT": "文字工具   Ctrl T",
    "PEN": "钢笔蒙版   G",
    "PIN": "图钉   Ctrl P",
    "BRUSH": "画笔   Ctrl B",
    **{k: engine.SHAPES[k] + "工具   Q" for k in FORMS},
}
KEYS = {
    "V": "SELECT",
    "H": "HAND",
    "Z": "ZOOM",
    "W": "SPIN",
    "C": "ORBIT",
    "Y": "ANCHOR",
    "Q": "FORM",
    "G": "PEN",
}
CONTROL = {"T": "TEXT", "P": "PIN", "B": "BRUSH"}


OPTIONS = SimpleNamespace(name="", locked=False)


def setting(p, tag):
    from .animation import Channel

    if tag in {"fill_ink", "brush_ink", "motion_ink"}:
        return Channel(
            p,
            tag,
            "填充颜色" if tag == "fill_ink" else ("描边颜色" if tag == "motion_ink" else "画笔颜色"),
            (0, 1, 2, 3),
            indexed=True,
            is_color=True,
            lower=0,
            keyable=False,
        )
    if tag in {"ease_in", "ease_out"}:
        return Channel(
            p,
            tag,
            "缓入" if tag == "ease_in" else "缓出",
            step=0.5,
            unit="%",
            lower=0,
            upper=100,
            keyable=False,
        )
    if tag == "stagger":
        return Channel(
            p, tag, "间隔", step=0.25, unit=" 帧", lower=0, upper=10000, integer=True, keyable=False
        )
    if tag == "brush_size":
        return Channel(p, tag, "画笔大小", step=0.25, unit="px", lower=0.01, upper=2000, keyable=False)
    if tag == "brush_hardness":
        return Channel(p, tag, "画笔硬度", step=0.5, unit="%", lower=0, upper=100, keyable=False)


def choose(ctx, tool):
    from . import point_tools

    s = ctx.scene
    p = s.bae
    if tool == "SNAP":
        p.snapping = not p.snapping
    elif tool == "AUTO_KEY":
        s.tool_settings.use_keyframe_insert_auto = not s.tool_settings.use_keyframe_insert_auto
    elif tool == "BOUNDS":
        p.show_handles = not p.show_handles
    elif tool == "FORMS":
        bpy.ops.wm.call_menu(name="BAE_MT_shapes")
    elif tool == "HOME":
        p.tab = "PROJECT"
        p.inspector_scroll = 0
        workspace.refresh_camera(ctx)
    elif tool == "EFFECTS":
        p.tab = "FX"
        p.inspector_scroll = 0
        p.folded = "|".join(key for key in p.folded.split("|") if key != "dock:library")
    else:
        if tool == "FORM":
            if p.pointer in FORMS and not p.tool:
                p.form_tool = FORMS[(FORMS.index(p.form_tool) + 1) % len(FORMS)]
            tool = p.form_tool
        if tool in {"PEN", "PIN"}:
            point_tools.activate(s, tool)
            p.pointer = "SELECT"
        else:
            if p.tool:
                point_tools.stop(s)
            if tool == "ANCHOR":
                from .animation import anchor_info

                row = model.active(s)
                if not row or not row.obj or not anchor_info(row.obj)[0]:
                    raise ValueError("请先选中有锚点的图层")
            p.pointer = tool
            if tool in FORMS:
                p.form_tool = tool
            ui.status.clear()
    workspace.redraw(ctx)


def draw(c, ctx):
    s = ctx.scene
    p = s.bae
    w, h = c.width, c.height
    h0 = min(23.0, h)
    y = (h - h0) * 0.5
    c.rect(0, 0, w, h, ui.PANEL)
    t = p.tool or p.pointer
    tips = {}
    x = 6.0
    gap = 24.5 if w >= 910 else 22.5

    def divider():
        nonlocal x
        c.rect(x + 3, y + 3, 0.85, h0 - 6, ui.BORDER)
        x += 7.0

    def button(symbol, cmd, title, active=False, menu=False):
        nonlocal x
        tips[cmd] = title
        if active:
            c.rounded(x + 1, y + 1.5, gap - 2, h0 - 3, ui.ACCENT, 3)
        c.iconbtn(
            x,
            y,
            gap,
            h0,
            symbol,
            *cmd,
            col=ui.SELECT_TEXT if active else ui.TEXT if c.hover == cmd else ui.DIM,
            size=16.5,
        )
        if menu:
            c.polygon(
                ((x + gap - 6, y + h0 - 1.4), (x + gap - 1, y + h0 - 1.4), (x + gap - 1, y + h0 - 6.4)),
                ui.DIM,
            )
        x += gap

    button("UI_HOME", ("viewer", "HOME"), "项目和合成")
    divider()
    for tool in ("SELECT", "MOVE", "SPIN", "SCALE", "HAND", "ZOOM", "ORBIT", "ANCHOR"):
        icon = {"MOVE": "ORIENTATION_GLOBAL", "SCALE": "DRIVER_TRANSFORM"}.get(tool, "UI_" + tool)
        button(icon, ("viewer", tool), NAMES[tool], t == tool)
        if tool == "ZOOM":
            divider()
    divider()
    for tool in ("FORM", "PEN", "TEXT", "BRUSH", "PIN"):
        name = p.form_tool if tool == "FORM" else tool
        button(
            "UI_" + ("TYPE" if name == "TEXT" else name),
            ("viewer", tool),
            NAMES[name],
            t == name,
            tool == "FORM",
        )
    divider()
    button("UI_CUBE", ("viewer", "FORMS"), "平面和立体形状", menu=True)
    button("UI_CAMERA", ("camera_view",), "切换摄像机 / 自由视图  ·  数字键盘 0", workspace.camera_active(ctx))
    if w > 640:
        button("UI_VIEW", ("viewer", "BOUNDS"), "显示图层控件   Ctrl Shift H", p.show_handles)
        divider()
        cmd = ("viewer", "SNAP")
        c.stroke(x + 7, h * 0.5 - 5.2, 10.4, 10.4, ui.BLUE if p.snapping else ui.DIM, 1.15)
        if p.snapping:
            c.icon(x + 12.2, h * 0.5, "CHECKMARK", ui.BLUE, 11)
        c.label(x + 21, h * 0.5, "吸附", ui.TEXT if p.snapping or c.hover == cmd else ui.DIM, 11.0)
        c.hit(x, y, 50, h0, *cmd)
        tips[cmd] = "移动时吸附边缘、中心和其他图层"
        x += 56
        divider()
        if t in {"MOVE", "SPIN", "SCALE"}:
            active_key=s.tool_settings.use_keyframe_insert_auto
            button("REC", ("viewer", "AUTO_KEY"), "原生自动关键帧（Blender Auto Keying）", active_key)
            divider()
    if t == "PIN" and w - x > 126:
        c.btn(x, y + 1, 69, h0 - 2, "删除图钉", "pin_remove", bg=None, size=10.6)
        x += 72
        c.btn(x, y + 1, 42, h0 - 2, "完成", "viewer", "SELECT", bg=None, size=10.6)
        x += 46
        divider()
    from . import agent_bridge

    right = w - 9
    reserve = 272 if t == "BRUSH" else 115 if t in FORMS else 80
    for title, cmd, span in (
        ("帮助 · AI 已开", ("help",), 86) if agent_bridge.active() else ("帮助", ("help",), 45),
        ("对齐", ("fold", "dock:align"), 48),
        ("动画控制", ("motion_panel",), 70),
        ("效果和预设", ("viewer", "EFFECTS"), 80),
        ("项目", ("tab", "PROJECT"), 48),
    ):
        if right - x < span + reserve:
            break
        right -= span
        c.btn(right, y, span, h0, title, *cmd, bg=None, col=ui.DIM, size=11)
    if right < w - 9:
        c.rect(right - 4, 0, 0.8, h, "131313")
    if t in (*FORMS, "BRUSH") and right - x > 97:
        from .timeline import color_field, value_field

        tag = "brush_ink" if t == "BRUSH" else "fill_ink"
        c.label(x + 9, h * 0.5, "颜色" if t == "BRUSH" else "填充", ui.DIM, 10.5)
        color_field(c, x + 38, h * 0.5, 32, OPTIONS, tag, setting(p, tag))
        x += 78
        if t == "BRUSH":
            for tag, label in (("brush_size", "大小"), ("brush_hardness", "硬度")):
                if right - x < 103:
                    break
                ch = setting(p, tag)
                c.label(x + 8, h * 0.5, label, ui.DIM, 10.5)
                value_field(c, x + 34, h * 0.5, 54, OPTIONS, tag, ch, 0, ch.values()[0], ui.PANEL)
                x += 91.0
        divider()
    hint = tips.get(c.hover, "")
    if not hint and t in FORMS:
        hint = "拖动画形状    Shift 等比    Alt 从中心"
    if not hint and t == "ANCHOR":
        hint = "拖动锚点保持画面位置"
    if not hint and t == "ZOOM":
        hint = "单击放大    Alt 单击缩小"
    if not hint and t in {"MOVE", "SPIN", "SCALE"}:
        hint = "原生变换预览（V 返回完整合成）"
    if not hint and t == "HAND":
        hint = "拖动平移视图"
    if not hint and t == "ORBIT":
        hint = "拖动环绕    数字键盘 0 返回"
    if right - x > 59:
        c.label(x + 9, h * 0.5, hint, ui.DIM, 10.1, right - x - 20)
