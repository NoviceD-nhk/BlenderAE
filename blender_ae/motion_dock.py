# SPDX-License-Identifier: GPL-3.0-or-later
"""Animation dock header, tool grid, favorites and panel options."""

from . import canvas as ui
from . import motion_icons
from .motion_tools import ORDER, TOOLS


def header(c, ctx):
    p = ctx.scene.bae
    w = c.width
    from . import motion

    expanded = motion.is_expanded(ctx)
    # Keep the restore control available on every page. The dedicated pane
    # has a maximize button; the combined right dock needs one only when
    # maximized manually, so narrow layouts keep their existing tab space.
    restore_w = 104 if expanded and w >= 320 else 24 if expanded or c.role == "MOTION" else 0
    usable = w - restore_w
    # On expanded panes the Back control goes first (like Blender's topbar),
    # away from the upper-right native Focus Mode exit/action zone.
    offset = restore_w if expanded else 0
    large = usable >= 226
    tabs = [
        ("HOME", "动画控制" if large else "动画"),
        ("BIND", "绑定"),
        ("TOOLS", "工具"),
        ("FOCUS", "分组"),
        ("COLOR", "配色"),
    ]
    x = offset + 8
    extra = 23 if large else 0
    dx = (usable - 32 - extra) / len(tabs)
    c.rect(0, 0, w, 27, ui.PANEL)
    for key, title in tabs:
        dw = dx + (extra if key == "HOME" else 0)
        c.tab(
            x, 0, min(51 if len(title) > 2 else 28, dw - 2), title, p.motion_page == key, "motion_page", key
        )
        x += dw
    c.menu(offset + usable - 14, 12, "motion_page", "MORE")
    if expanded and restore_w > 24:
        c.btn(4, 3, restore_w - 6, 21, "恢复布局 / Esc", "motion_panel", bg=ui.LINE)
    elif restore_w:
        c.iconbtn(2 if expanded else usable + 1, 3, restore_w - 4, 21,
                  "BACK" if expanded else "UI_FULL", "motion_panel", col=ui.TEXT, size=13)
    if p.motion_page == "BIND":
        from . import puppet_ui

        puppet_ui.page(c, ctx, w, 28)
    elif p.motion_page == "TOOLS":
        tools(c, p)
    elif p.motion_page == "FOCUS":
        from . import motion_focus

        motion_focus.draw(c, ctx.scene)
    elif p.motion_page == "COLOR":
        from . import motion_color

        motion_color.draw(c, ctx.scene)
    elif p.motion_page == "EASE":
        from . import motion_easing

        motion_easing.draw(c, p)
    elif p.motion_page == "MORE":
        more(c, ctx)
    else:
        return False
    return True


def tools(c, p):
    w, h = c.width, c.height
    c.rect(0, 27, w, h - 27, "303030")
    hover = c.hover[1] if c.hover[:1] == ("motion_tool",) else ""
    x0 = 6
    cols = 8 if w >= 490 else 4
    rows = len(ORDER) // cols
    cw = (w - x0 * 2) / cols
    footer = 47 if h >= 357 else 26
    ch = min(81, (h - 33 - footer) / rows)
    size = min(23, max(11, ch * 0.48))
    fav = p.motion_fast.split()
    for i, t in enumerate(ORDER):
        title, _, _ = TOOLS[t]
        x = x0 + i % cols * cw
        y = 30 + (i // cols) * ch
        if i % cols == 0 and i and (cols == 8 or (i // cols) % 2 == 0):
            c.rect(x, y - 0.35, w - 2 * x0, 0.75, "222222")
        col = ui.TEXT
        if hover == t:
            c.rect(x + 1, y + 2, cw - 2, ch - 4, "424242")
            col = ui.BLUE
        cy = y + ch * 0.5
        show = ch >= 32
        motion_icons.draw(c, t, x + cw * 0.5, cy - (7.2 if show else 0), size, col)
        if show:
            fs = min(10.6, max(9.3, (cw - 3) / len(title)))
            c.label(x + cw * 0.5, cy + size * 0.5 + 1.9, title, col, fs, cw - 2, "CENTER")
        if t in fav:
            c.dot(x + cw - 5, y + 6, 1.45, ui.BLUE)
        c.hit(x, y, cw, ch, "motion_tool", t)
    y = h - footer
    c.rect(0, y, w, footer, "232323")
    title, info = ("常用工具", "按住 Ctrl 单击可固定到首页，最多 6 个")
    if hover in TOOLS:
        label, en, info = TOOLS[hover]
        title = label + "   " + en
    if footer > 30:
        c.label(10, y + 13, title, ui.TEXT, 10.45, w - 18)
        c.label(10, y + 32, info, ui.DIM, 10, w - 15)
    else:
        c.label(8, y + 13, title, ui.TEXT, 10.45, w - 16)


def favorites(c, p, y):
    fav = [x for x in p.motion_fast.split() if x in TOOLS]
    if not fav or not p.motion_shortcuts:
        return 0
    w = c.width
    c.rect(0, y, w, 28, "2c2c2c")
    dx = min(39, (w - 8) / len(fav))
    for i, t in enumerate(fav):
        x = (w - len(fav) * dx) * 0.5 + dx * i
        cmd = ("motion_tool", t)
        motion_icons.draw(c, t, x + 0.5 * dx, y + 14, 18, ui.BLUE if cmd == c.hover else ui.TEXT)
        c.hit(x, y, dx, 28, *cmd)
    return 28


def more(c, ctx):
    p = ctx.scene.bae
    w = c.width
    c.rect(0, 27, w, c.height - 27, "292929")
    step = max(18, min(25, (c.height - 97) / 10))
    y = 31
    from . import motion

    toggle_title = "恢复布局" if motion.is_expanded(ctx) else "收起动画控制" if c.role == "RIGHT" else "最大化动画控制"
    for name, cmd in (
        ("返回动画控制", ("motion_page", "HOME")),
        (toggle_title, ("motion_panel",)),
        ("合成设置", ("settings",)),
        ("缓动预设", ("motion_page", "EASE")),
        ("错开图层选项", ("motion_tool", "stagger")),
    ):
        c.btn(6, y, w - 12, step, name, *cmd, bg=None)
        y += step
    c.rect(10, y + 3, w - 20, 1, ui.BORDER)
    y += 8
    c.label(12, y + 10, "锚点范围", ui.DIM, 10.4)
    dx = (w - 66) / 3
    for i, (key, label) in enumerate((("LAYER", "图层"), ("GROUP", "选区"), ("COMP", "合成"))):
        c.btn(
            59 + dx * i,
            y,
            dx - 1,
            20,
            label,
            "anchor_range",
            key,
            col=ui.BLUE if p.anchor_range == key else ui.TEXT,
        )
    y += 24
    c.label(13, y + 11, "首页显示", ui.DIM, 10.6)
    y += 21
    for field, name in (
        ("motion_graph", "曲线"),
        ("motion_anchor", "锚点"),
        ("motion_sliders", "缓动和间隔"),
        ("motion_shortcuts", "常用工具"),
        ("motion_strip", "时间标尺"),
    ):
        cmd = ("motion_option", field)
        if c.hover == cmd:
            c.rect(6, y, w - 12, step, ui.HOVER)
        c.label(30, y + 11, name, ui.TEXT, 10.6, w - 43)
        c.stroke(12, y + 6, 10, 10, ui.DIM)
        if getattr(p, field):
            c.polyline([(13.5, y + 10.8), (16, y + 13.4), (20.8, y + 8)], ui.BLUE, 1.5)
        c.hit(6, y, w - 12, step, *cmd)
        y += step
