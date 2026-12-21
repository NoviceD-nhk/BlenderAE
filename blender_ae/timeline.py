# SPDX-License-Identifier: GPL-3.0-or-later
from dataclasses import dataclass
from math import cos, floor, sin

from . import canvas as ui
from . import icons, layer_space, levels, markers, materials, model, motion_blur, waveforms, workspace
from . import property_groups as groups
from .canvas import (
    BG,
    BLUE,
    BORDER,
    DIM,
    FIELD,
    FOCUS,
    GOLD,
    KEY,
    QUIET,
    TEXT,
    TOP,
)
from .timing import clock, nearest, rate, ticks

ROW = 20
HEAD = 73
FOOT = 16


@dataclass
class Track:
    left: float
    right: float
    first: float
    px: float

    def x(self, frame):
        return self.left + (frame - self.first) * self.px

    def frame(self, x):
        return nearest(self.first + (x - self.left) / self.px)


def num(value, precision=2):
    if not round(value, precision):
        return "0"
    return f"{value:.{precision}f}".rstrip("0").rstrip(".") if precision else str(int(value))


def value_field(c, x, y, w, row, tag, channel, i, value, bg, axis=False):
    driven = bool(channel.drivers(i))
    command = ("parameter", row.name, tag, i)
    tint = ("cf9af8" if driven else TEXT) if not row.locked else QUIET
    if channel.boolean:
        x = x + w - 15
        c.checkbox(x, y, value)
        if driven:
            c.stroke(x, y - 6, 12, 12, tint)
        c.hit(x - 5, y - 9, 22, 18, *(command if driven else ("check_value", row.name, tag)))
        return
    if channel.choices:
        idx = max(0, min(len(channel.choices) - 1, int(value) - 1))
        c.rounded(x, y - 8, w, 16, ui.FIELD, 2.5)
        c.label(x + 4, y, channel.choices[idx], tint, 9.6, w - 18)
        c.arrow(x + w - 7, y, True, DIM)
        c.hit(x, y - 9, w, 18, *(command if driven else ("pick_value", row.name, tag)))
        return
    cmd = command if driven else ("value", row.name, tag, i)
    hot = ui.typing.get("cmd") == cmd
    if not hot and c.hover == cmd:
        c.rect(x, y + 6.8, w, 0.65, BLUE)
    if axis:
        on = bool(channel.fcurves(i))
        labels = getattr(channel, "axis_labels", "RGBA" if channel.is_color else "XYZW")
        width = 24 if len(labels[i]) > 1 else 12
        c.label(
            x + width / 2 - 1,
            y,
            labels[i],
            BLUE if on else DIM,
            9.6,
            align="CENTER",
        )
        c.hit(x - 2, y - 8, width + 1, 16, "axis", row.name, tag, i)
        x += width
        w -= width
    if hot:
        c.rounded(x - 1, y - 8.5, w + 2, 17, ui.ACCENT, 3)
        c.rounded(x, y - 7.5, w, 15, FIELD, 2.3)
        text = ui.typing.get("text", "")
        if ui.typing.get("replace"):
            c.rect(x + 1, y - 7, w - 2, 14, "365f88")
        c.label(x + w - 2, y, text[-12:] + "|", TEXT, 10.5, w - 2, "RIGHT")
    else:
        c.rounded(x-1, y-7.7, w+1, 15.4, ui.HOVER if c.hover == cmd else FIELD, 2.5)
        val = num(value, 0 if channel.integer else 2)
        c.label(x + w - 3, y, val + channel.unit, tint, 9.9, w - 2, "RIGHT")
    c.hit(x - 1, y - 8, w + 2, 16, *cmd)


def display_hex(values):
    def display(value):
        value = max(0, min(1, value))
        return round(255 * (12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055))

    return "".join(f"{display(v):02x}" for v in values[:3])


def color_field(c, x, y, w, row, tag, ch):
    rgb = display_hex(ch.values())
    if row.name and not ch.drivers():
        w -= 20
        c.iconbtn(
            x + w + 3, y - 9, 18, 18, "UI_EYEDROPPER", "sample_color", row.name, tag, col=DIM, size=14
        )
    c.rect(x, y - 7, w, 14, rgb)
    driven = bool(ch.drivers())
    c.stroke(x, y - 7, w, 14, "cf9af8" if driven else QUIET)
    c.hit(x - 2, y - 10, w + 4, 20, "parameter" if driven else "color", row.name, tag)


def property_rows(r):
    return [item for item in groups.display(r) if isinstance(item, tuple)]


# AE-style labels identify a layer type in the table and on its exposure bar.
STRIPS = {
    "MOVIE": "af9ec8",
    "IMAGE": "beabc8",
    "PSD": "a0c4c4",
    "SOUND": "93c0a0",
    "SOLID": "e4a298",
    "SHAPE": "9fc8d5",
    "LIGHT": "e5cf8d",
    "CAMERA": "c29cca",
    "NULL": "ce8585",
    "MESH": "91b5d2",
    "OBJECT": "a0b6cb",
    "TEXT": "dc9992",
    "GEOMETRY": "8cbfb6",
    "ADJUST": "d29bd0",
    "COMP": "b99c73",
    "FLAT": "b99c73",
    "FIELD": "c19ac8",
}


COLORS = (
    ("红色", "db7673"),
    ("橙色", "dc9468"),
    ("黄色", "dfbe64"),
    ("绿色", "95b87e"),
    ("蓝色", "75b8de"),
    ("紫色", "b39adf"),
    ("桃红", "d48ca7"),
    ("棕色", "c59f81"),
    ("灰色", "aaaaaa"),
)


def strip_color(r):
    return r.strip_color or STRIPS.get(r.kind, "aca99c")


def toolbar(c, ctx):
    s = ctx.scene
    p = s.bae
    w = c.width
    editing = workspace.node_area(ctx)
    c.rect(0, 0, w, HEAD, TOP)
    x = 13
    if editing or p.nav_parent:
        c.btn(
            x,
            2,
            70,
            20,
            "返回合成" if editing else "上级合成",
            "leave_nodes" if editing else "back",
            icon="BACK",
            bg=None,
            col=BLUE,
        )
        x += 84
    else:
        c.tab(x, 0, 53, "合成设置", False, "settings")
        x += 73
    labelw = min(167, max(42, ui.text_width(s.name, round(11.6 * c.scale)) / c.scale + 6))
    c.rect(x, 7.5, 9, 9, "ac9b7d")
    c.tab(x + 19, 0, labelw, s.name, True, "settings")
    x += 19 + labelw
    c.menu(x + 8, 12, "context")
    x += 39
    actions = [
        ("新建图层", ("create_menu",), "ADD", 68),
        ("导入", ("load",), "IMPORT", 47),
        ("预合成", ("nest",), "UI_COMP", 57),
        ("分割", ("split",), "SPLIT_VERTICAL", 46),
    ]
    if not editing and not any(workspace.role(a) == "TOOLS" for a in ctx.screen.areas):
        actions.extend(
            [("钢笔蒙版", ("tool", "PEN"), "GREASEPENCIL", 68), ("图钉", ("tool", "PIN"), "PINNED", 46)]
        )
    for title, cmd, glyph, width in actions:
        if x + width > w - 100:
            break
        selected = cmd[0] == "tool" and p.tool == cmd[1]
        c.btn(x, 2, width, 20, title, *cmd, bg=None, icon=glyph, col=BLUE if selected else DIM, size=10.8)
        x += width + 4
    if not editing and x + 91 < w - 27:
        c.btn(x, 2, 75, 20, "编辑材质", "material", icon="MATERIAL", bg=None, col=DIM, size=10.8)
    if not any(workspace.role(a) == "TOOLS" for a in ctx.screen.areas):
        c.iconbtn(w - 29, 3, 20, 18, "HELP", "help", col=DIM, size=13)


# Small spiral with a tangent, drawn at the same UI scale as the layer switches.
_WHIP = tuple(
    ((0.65 + k * 0.106) * cos(k * 0.25 - 10.8), (0.65 + k * 0.106) * sin(k * 0.25 - 10.8))
    for k in range(44)
) + ((6.2, 4.5),)


def whip(c, x, y, color):
    c.polyline([(x + dx, y + dy) for dx, dy in _WHIP], color, 1.18)


def parent_target(c, rows, uid, x, y):
    if not (0 <= x < c.width - 8 and HEAD <= y < c.height - FOOT):
        return None
    for low, high, key in c.row_hits:
        if low <= y < high and key != uid:
            row = rows.get(key)
            if row and row.obj and row.kind != "SOUND":
                return key
    return None


def columns(p, left):
    # Hide the widest columns first when the splitter approaches a narrow panel.
    links = p.column_mode and left >= 424
    grip = 20 if p.column_mode and p.column_parent else 0
    width = min(110, max(61, int(left * 0.145)))
    matte = left - (width if links and p.column_parent else grip)
    mode = matte - width if links and left >= (548 if p.column_parent else 468) else matte
    stretch = mode - (69 if mode < matte else 0)
    flags = stretch - 67
    return flags, stretch, mode, matte


def blur_icon(c, x, y, color, scale=1.0):
    for offset, opacity in ((-3, "60"), (0, "a0"), (3, "ff")):
        c.dot(x + offset * scale, y, 3.1 * scale, color[:6] + opacity)


def ruler(c, ctx, left, tr):
    s = ctx.scene
    p = s.bae
    t = s.frame_current
    fps = rate(s)
    c.label(9, 37, clock(t, fps), BLUE, 13.1, 89)
    c.label(9, 50, f"{t:05}  {fps:g} fps", DIM, 9.4, 92)
    c.hit(2, 27, 91, 29, "goto")
    isolated = bool(p.motion_focus or p.motion_solo or p.motion_hide)
    gap = 60 if isolated else 0
    if isolated:
        c.btn(102, 32, 57, 18, "退出聚焦", "focus_motion", "reset", col=BLUE, bg=FIELD, size=10)
    c.search(102 + gap, 32, max(0, left - 250 - gap), p.layer_filter, "layer_search")
    for i, (glyph, op) in enumerate(
        (
            ("UI_COLUMNS", "columns"),
            ("ACTION", "context"),
            ("ZOOM_SELECTED", "reveal"),
            ("UI_FILM", "frame_blending"),
            ("", "motion_blur_master"),
            ("UI_GRAPH", "graph"),
        )
    ):
        x = left - 138 + 22 * i
        if op == "motion_blur_master":
            c.btn(x, 30, 21, 21, "", op, bg=None)
            blur_icon(c, x + 10.5, 40.5, BLUE if p.motion_blur_master else DIM, 1.25)
            continue
        c.iconbtn(
            x,
            30,
            21,
            21,
            glyph,
            op,
            col=BLUE
            if (op == "graph" and p.graph_open) or (op == "frame_blending" and p.frame_blending)
            else DIM,
            size=15,
        )
    c.rect(0, 57, left, 16, ui.RULER)
    c.rect(0, 57, left, 0.65, BORDER)
    for x, ic in ((7, "UI_VISIBILITY"), (20, "UI_SPEAKER"), (46, "UI_LOCK")):
        c.icon(x, 65, ic, DIM, 12)
    c.dot(33, 65, 3.1, DIM)
    c.icon(71, 65, "UI_LABEL", DIM, 12.5)
    flags, stretch, mode, matte = columns(p, left)
    c.label(90, 65, "#", DIM, 10.5, align="CENTER")
    c.label(108, 65, "源名称", DIM, 11, max(12, flags - 162))
    for x in (56, 80, 103, flags - 54, flags - 28, flags - 14, flags, flags + 18, stretch, mode, matte):
        if x < left:
            c.rect(x, 59, 0.72, 12, BORDER)
    c.icon(flags - 46, 65, "UI_SUN", DIM, 11.6)
    c.icon(flags - 21, 65, "UI_FILM", DIM, 11.6)
    c.label(flags - 34, 64.8, "fx", DIM, 10.8, align="CENTER")
    blur_icon(c, flags - 7, 65, DIM)
    c.label(flags + 9, 65, "2D", DIM, 10.2, align="CENTER")
    c.label(flags + 24, 65, "伸缩", DIM, 10.8, 42)
    if mode > stretch:
        c.label(stretch + 6, 65, "模式", DIM, 10.8, 62)
    if matte > mode:
        c.label(mode + 5, 65, "轨道遮罩", DIM, 10.8, matte - mode - 7)
    if left - matte == 20:
        whip(c, matte + 9, 65, DIM)
    elif left > matte:
        c.label(matte + 6, 65, "父级和链接", DIM, 10.8, left - matte - 8)
    # View range navigator, time ruler and preview range are three separate bands.
    wa = s.frame_preview_start if s.use_preview_range else s.frame_start
    wb = s.frame_preview_end + 1 if s.use_preview_range else s.frame_end + 1
    lo, hi = max(tr.left, tr.x(wa)), min(tr.right, tr.x(wb))
    nav = tr.right - tr.left
    n = max(1, s.frame_end + 1 - s.frame_start)
    first = tr.left + nav * (tr.first - s.frame_start) / n
    end = first + nav / p.zoom
    c.rounded(tr.left - 6, 30, nav + 12, 7, FIELD, 3)
    c.rounded(first, 30, end - first, 7, ui.SCROLL, 3)
    c.hit(tr.left, 28, nav, 11, "navigator", "slide")
    for pos, side in ((first, "in"), (end, "out")):
        c.rect(pos - (5 if side == "in" else 0), 30, 5, 7, BLUE)
        c.hit(pos - 5, 28, 10, 11, "navigator", side)
    c.hit(left + 4, 39, tr.right - left, HEAD - 39, "scrub")
    c.rect(tr.left, 39, nav, 34, ui.RULER)
    if hi > lo:
        c.rect(lo, 56, hi - lo, 12, ui.RANGE)
    if tr.left <= tr.x(wa) < tr.right:
        c.rect(lo - 5, 56, 4.4, 12, BLUE)
        c.hit(lo - 6, 55, 10, 14, "work", "in")
    if tr.left < tr.x(wb) <= tr.right + 1:
        c.rect(hi + 0.6, 56, 4.4, 12, BLUE)
        c.hit(hi - 4, 55, 10, 14, "work", "out")
    step = ticks(tr.px, fps)
    tick = floor(tr.first / step) * step
    major = []
    while tr.x(tick) < tr.right:
        x = tr.x(tick)
        if x >= tr.left - 0.5:
            major.append(x)
            sec = tick // round(fps)
            label = (
                (f"{sec // 60}:{sec % 60:02}s" if sec >= 60 else f"{sec:02}s")
                if tick % round(fps) == 0
                else f"{tick}f"
            )
            c.rect(x, 51, 0.67, 4, ui.TICK)
            if tr.right - x > 15 and abs(tr.x(t) - x) > 12:
                c.label(max(x, tr.left + 9), 45.7, label, DIM, 9.4, None, "CENTER")
        for i in range(1, 10):
            a = x + step * tr.px * i / 10
            if tr.left <= a < tr.right and step >= 5 and (step * tr.px > 95 or i % 2 == 0):
                c.rect(a, 52 if i == 5 else 53, 0.6, 3 if i == 5 else 2, QUIET)
        tick += step
    c.rect(0, HEAD - 0.7, c.width, 0.7, BORDER)
    markers.paint(c, tr, 56, scene=s)
    return major, wa, wb


def strip(c, r, y, tr):
    start, end = tr.x(r.first), tr.x(r.end)
    l, u = max(start, tr.left), min(end, tr.right)
    if l >= u:
        return
    hot = c.hover[:2] == ("bar", r.name)
    color = strip_color(r) if r.enabled else "686868"
    # A thin, continuous exposure strip; the name is already in the channel list.
    # Keep the full row hit target for trimming and dragging.
    edge = TEXT if r.selected or hot else BORDER
    c.rounded(l, y + 3, u - l, ROW - 6, edge, 3)
    c.rounded(l + .8, y + 3.8, u - l - 1.6, ROW - 7.6, color, 2.4)
    c.hit(l, y, u - l, ROW, "bar", r.name)
    handle = min(4.5, (u - l) * 0.22)
    for q, side in ((start, "in"), (end, "out")):
        if tr.left - 1 <= q <= tr.right + 1:
            c.hit(q - handle, y, handle * 2, ROW, "trim", r.name, side)
            if u - l > 15:
                c.rect(
                    q + (2 if side == "in" else -3),
                    y + 5,
                    0.8,
                    ROW - 10,
                    BLUE if c.hover == ("trim", r.name, side) else "00000047",
                )
    markers.paint(c, tr, y + 1, row=r)


def layer_row(c, p, r, i, y, left, tr, bg):
    cy = y + ROW * 0.5
    flags, stretch, mode, matte = columns(p, left)
    c.hit(58, y, flags - 113, ROW, "select", r.name)
    for x, key, glyph, on in (
        (7, "enabled", "UI_VISIBILITY", r.enabled),
        (20, "audio_switch", "UI_SPEAKER", levels.enabled(r)),
        (33, "solo", "", r.solo),
        (46, "locked", "UI_LOCK", r.locked),
    ):
        if key == "audio_switch" and (r.kind == "SOUND" or not levels.present(r)):
            continue
        hot = c.hover == ("flag", r.name, key)
        if key == "enabled" and r.kind == "SOUND":
            x, glyph = 20, "UI_SPEAKER"
        if key == "enabled" and r.kind != "SOUND" and not on:
            glyph = "HIDE_ON"
        elif key == "locked" and not on:
            glyph = "UNLOCKED"
        if glyph:
            c.icon(x, cy, glyph, TEXT if on or hot else QUIET, 12)
        elif on or hot:
            c.dot(x, cy, 3.1, TEXT)
        else:
            c.dot(x, cy, 1.7, QUIET)
        if key != "enabled" or r.kind != "SOUND":
            c.hit(x - 6, y, 12.4, ROW, "flag", r.name, key)
        else:
            c.hit(1, y, 25, ROW, "flag", r.name, key)
    c.arrow(60, cy, bool(r.expanded), DIM)
    c.hit(54, y, 13, ROW, "expand", r.name)
    c.rounded(68, cy - 4.5, 9, 9, strip_color(r), 1.5)
    c.hit(67, y, 12, ROW, "strip_label", r.name)
    c.label(96, cy, str(i + 1), DIM, 10.1, 17, "RIGHT")
    # Match Blender's selection: one blue row, bright name, no second gray
    # highlight rectangle and no black label on the selected layer.
    fg = ui.SELECT_TEXT if r.selected else (QUIET if r.locked or not r.enabled else TEXT)
    icon_col = fg if r.selected or not r.enabled else ui.OBJECT
    c.icon(113, cy, icons.layer(r), icon_col, 12)
    c.label(124, cy, r.title, fg, 10.6, max(2, flags - 180))
    for x in (56, 80, 103, flags - 54, flags - 28, flags - 14, flags, flags + 18, stretch, mode, matte):
        if x < left and x in (56, 103, flags - 14, flags, flags + 18, stretch, mode, matte):
            c.rect(x, y, 0.6, ROW, BORDER)
    if r.source and not r.native_parts:
        c.iconbtn(
            flags - 53,
            y,
            13,
            ROW,
            "UI_SUN",
            "collapse",
            r.name,
            col=GOLD if r.kind == "COMP" else QUIET,
            size=12,
        )
    elif (lit := materials.accepts_lights(r)) is not None:
        c.iconbtn(
            flags - 53, y, 13, ROW, "LIGHT", "accept_lights", r.name, col=GOLD if lit else QUIET, size=12
        )
    if r.obj and (
        r.obj.get("bae_audio_stack")
        or r.obj.get("bae_controllers")
        or materials.effects(r.obj)
        or any(materials.modifiers(r.obj))
    ):
        c.label(flags - 34, cy, "fx", TEXT, 10.5, align="CENTER")
        c.hit(flags - 41, y, 13, ROW, "fx_tab", r.name)
    if layer_space.supported(r):
        hot = not r.locked and c.hover == ("layer_2d", r.name)
        c.rounded(flags + 1.5, cy - 6.5, 15, 13, "245a93" if r.is_2d else ui.HOVER if hot else "292929", 2)
        if r.is_2d or hot:
            c.label(flags + 9, cy, "2D", "e1f2ff" if r.is_2d else DIM, 9.3, align="CENTER")
        c.hit(flags, y, 18, ROW, "layer_2d", r.name)
    if motion_blur.supported(r):
        hot = c.hover == ("motion_blur", r.name)
        c.rect(flags - 12.5, cy - 5.5, 11, 11, ui.HOVER if hot else "292929")
        if r.motion_blur or hot:
            col = BLUE if r.motion_blur and p.motion_blur_master else QUIET if r.motion_blur else DIM
            blur_icon(c, flags - 7, cy, col, 0.88)
        c.hit(flags - 14, y, 14, ROW, "motion_blur", r.name)
    if r.kind == "MOVIE" or (r.obj and r.obj.get("bae_exr_sequence")):
        x = flags - 21
        hot = c.hover == ("frame_mix", r.name)
        c.rect(x - 5.5, cy - 5.5, 11, 11, ui.HOVER if hot else "292929")
        col = TEXT if p.frame_blending else QUIET
        if r.frame_mix:
            if r.frame_mix == 2:
                c.line(x - 4.6, cy + 4.6, x + 4.6, cy - 4.6, col, 1.35)
            else:
                for j in (-4.6, -0.95, 2.7):
                    c.line(x + j, cy - j, x + j + 1.9, cy - j - 1.9, col, 1.35)
        elif hot:
            c.icon(x, cy, "UI_FILM", DIM, 10.5)
        c.hit(flags - 28, y, 14, ROW, "frame_mix", r.name)
    c.label(
        stretch - 5,
        cy,
        num(r.stretch) + "%",
        BLUE if r.stretch != 100 or c.hover == ("stretch", r.name) else TEXT,
        10,
        44,
        "RIGHT",
    )
    c.hit(flags + 18, y, 49, ROW, "stretch", r.name)
    from .blending import MODES

    def cell(x, end, label, command):
        if end <= x:
            return
        c.rounded(x + 1.5, y + 2.5, end - x - 3, ROW - 5, ui.HOVER if c.hover == (command, r.name) else FIELD, 2.5)
        c.label(x + 5, cy, label, TEXT, 10, end - x - 17)
        c.arrow(end - 7, cy, True, QUIET)
        c.hit(x + 1, y, end - x - 2, ROW, command, r.name)

    if r.obj and r.kind not in {"SOUND", "CAMERA", "LIGHT", "FIELD", "NULL", "ADJUST", "COMP"}:
        cell(stretch, mode, next((name for val, name, _ in MODES if val == r.blend), "正常"), "pick_blend")
    if r.obj and r.kind not in {"SOUND", "CAMERA", "LIGHT", "FIELD", "NULL", "ADJUST"}:
        src = p.layers.get(r.matte_id)
        if src and matte - mode >= 59:
            cell(mode, matte - 27, src.title, "pick_matte")
            luma = r.matte_mode.startswith("LUMA")
            inv = r.matte_mode.endswith("INV")
            for x, on, next_mode, channel in (
                (
                    matte - 26,
                    luma,
                    ("ALPHA" if luma else "LUMA") + ("_INV" if inv else ""),
                    "亮" if luma else "α",
                ),
                (matte - 13, inv, ("LUMA" if luma else "ALPHA") + ("" if inv else "_INV"), "反"),
            ):
                cmd = ("set_matte", r.name, src.name + "|" + next_mode)
                c.rect(x, y + 1.6, 12, ROW - 3, ui.HOVER if c.hover == cmd else "202020")
                c.label(
                    x + 6,
                    cy,
                    channel,
                    BLUE if on else DIM,
                    9 if len(channel) == 1 and channel != "α" else 12,
                    12,
                    "CENTER",
                )
                c.hit(x, y, 12, ROW, *cmd)
        else:
            cell(mode, matte, src.title if src else "无", "pick_matte")
    if r.obj and r.kind != "SOUND" and left > matte:
        cmd = ("parent_wire", r.name)
        hot = c.hover == cmd or ui.drag.get("parent_wire", ())[0:1] == (r.name,)
        whip(c, matte + 8.5, cy, QUIET if r.locked else BLUE if hot else TEXT if r.obj.parent else DIM)
        c.hit(matte + 1, y, 16, ROW, *cmd)
        if left - matte > 20:
            cell(matte + 17, left, r.obj.parent.name if r.obj.parent else "无", "pick_parent")
    if not p.graph_open:
        strip(c, r, y, tr)
    if ui.drag.get("replace") == r.name:
        c.stroke(1, y, c.width - 12, ROW, BLUE, 1.15)


def listing(p):
    query = p.layer_filter.casefold()
    focus = set(p.motion_focus.split("|")) if p.motion_focus else set()
    shy = set(p.motion_shy.split()) if p.motion_hide else set()
    for i, r in enumerate(p.layers):
        if (focus and r.name not in focus) or r.name in shy:
            continue
        if (
            not query
            or query in (r.title + " " + model.LABELS.get(r.kind, model.LABELS["OBJECT"])[0]).casefold()
        ):
            yield i, r


def reveal(ctx, uid, *, top=False):
    """Scroll past expanded properties and waveforms, counting real rows."""
    p = ctx.scene.bae
    y = 0
    for _, row in listing(p):
        if row.name == uid:
            break
        y += ROW * (
            1
            + sum(1 for _ in groups.display(row))
            + (3 if "W" in row.expanded and levels.present(row) else 0)
        )
    else:
        return
    if top or y < p.scroll:
        p.scroll = round(y)
        return
    area = next((a for a in ctx.screen.areas if workspace.role(a) == "TIME"), None) if ctx.screen else None
    c = ui.views.get(area.as_pointer()) if area else None
    if c and y + ROW - p.scroll > c.height - FOOT - HEAD:
        p.scroll = max(0, round(y + ROW - c.height + FOOT + HEAD))


def arrange(ctx, direction, extend):
    s = ctx.scene
    rows = [r for _, r in listing(s.bae) if not r.locked]
    if not rows:
        return
    selected = [i for i, r in enumerate(rows) if r.selected]
    if selected:
        i = (max(selected) if direction > 0 else min(selected)) + direction
        if not 0 <= i < len(rows):
            return
    else:
        i = 0 if direction > 0 else -1
    row = rows[i]
    model.select(s, row, toggle=bool(extend and selected))
    ui.key_selection.clear()
    reveal(ctx, row.name)


def insert_index(c, rows, y):
    for t, b, uid in c.row_hits:
        if t <= y < b:
            return rows.find(uid) + int(y >= (t + b) * 0.5)
    if c.row_hits and y < c.row_hits[0][0]:
        return rows.find(c.row_hits[0][-1])
    return 0 if y < HEAD else len(rows)


def draw_time(c, ctx):
    s = ctx.scene
    p = s.bae
    w, h = c.width, c.height
    t = s.frame_current
    fps = rate(s)
    length = max(1, s.frame_end + 1 - s.frame_start)
    left = min(max(329, w * p.split), max(213, w - 144))
    right = w - 22
    visible = length / p.zoom
    start = max(s.frame_start, min(s.frame_end + 1 - visible, p.view_start))
    tr = Track(left + 7, right, start, max(0.00001, (right - left - 7) / visible))
    c.track = tr
    c.rect(0, 0, w, h, BG)
    toolbar(c, ctx)
    major, wa, wb = ruler(c, ctx, left, tr)
    rows = []
    for i, r in listing(p):
        rows.append((i, r, None))
        rows.extend((i, r, ch) for ch in groups.display(r))
        if "W" in r.expanded and levels.present(r):
            rows.extend(((i, r, "wave"), (i, r, "skip"), (i, r, "skip")))
    bottom = h - FOOT
    graphing = p.graph_open
    c.rect(0, HEAD, left, bottom - HEAD, TOP)
    maximum = max(0, len(rows) * ROW - (bottom - HEAD))
    y0 = HEAD - min(p.scroll, maximum)
    c.top, c.bottom = HEAD, bottom
    # Render only the visible slice. Include the two prior rows because a
    # waveform occupies three rows, and can still be partially onscreen.
    from math import ceil
    first_row = max(0, floor((HEAD - y0) / ROW) - 2)
    end_row = max(first_row, min(len(rows), ceil((bottom - y0) / ROW)))
    visible_rows = range(first_row, end_row)
    backgrounds = {}
    for j in visible_rows:
        i, r, prop = rows[j]
        y = y0 + j * ROW
        if prop in ("skip", "wave") or y + ROW <= HEAD or y >= bottom:
            continue
        if prop:
            bg = ui.TRACK_SELECTED if r.selected else ui.ROW_SUB
            c.rect(0, y, left, ROW, bg)
        else:
            bg = FOCUS if r.selected else ui.ROW_ALT if i % 2 else ui.ROW
            if c.hover[:2] == ("select", r.name) and not r.selected:
                bg = ui.ROW_HOVER
            c.rect(0, y, left, ROW, bg)
            if r.selected:
                c.rect(left, y, w-left, ROW, ui.TRACK_SELECTED)
        backgrounds[j] = bg
        c.rect(0, y + ROW - 0.6, left, 0.6, BORDER)
    if not graphing:
        # Native Dope Sheet has a continuous time grid, even below the last layer.
        for x in major:
            c.rect(x, HEAD, 0.67, bottom - HEAD, ui.GRID)
    for j in visible_rows:
        i, r, prop = rows[j]
        y = y0 + j * ROW
        if prop == "skip":
            continue
        if prop == "wave":
            if not graphing and y + ROW * 3 > HEAD and y < bottom:
                c.row_hits.append((y, y + ROW * 3, r.name))
                waveforms.timeline(c, r, tr, y, ROW * 3)
            continue
        bg = backgrounds.get(j)
        if bg is None:
            continue
        center = y + ROW * 0.5
        if center < HEAD + 4 or center > bottom - 4:
            continue
        c.row_hits.append((y, y + ROW, r.name))
        if prop is None:
            layer_row(c, p, r, i, y, left, tr, bg)
        elif isinstance(prop, groups.Group):
            groups.draw(c, r, prop, y, left, tr, graphing)
        else:
            tag, ch = prop
            from . import keys

            styles = keys.style(ch)
            times = sorted(styles)
            present = any(abs(k - (t + s.frame_subframe)) < 0.001 for k in times)
            if ch.keyable:
                c.iconbtn(
                    4,
                    y + 1,
                    14,
                    ROW - 2,
                    "TRIA_LEFT",
                    "jump",
                    r.name,
                    tag,
                    -1,
                    col=DIM if times else QUIET,
                    size=11,
                )
                c.iconbtn(
                    18,
                    y + 1,
                    16,
                    ROW - 2,
                    "KEYFRAME_HLT" if present else "KEYFRAME",
                    "diamond",
                    r.name,
                    tag,
                    col=BLUE if present else DIM,
                    size=14,
                )
                c.iconbtn(
                    34,
                    y + 1,
                    14,
                    ROW - 2,
                    "TRIA_RIGHT",
                    "jump",
                    r.name,
                    tag,
                    1,
                    col=DIM if times else QUIET,
                    size=11,
                )
                c.iconbtn(
                    49,
                    y + 1,
                    19,
                    ROW - 2,
                    "TIME",
                    "clock",
                    r.name,
                    tag,
                    col=BLUE if times else DIM,
                    size=14,
                )
            width = min(209, max(132, left - 129)) if len(ch.indices) > 1 and not ch.is_color else 83
            is_pin = tag.startswith("pin:")
            if is_pin:
                from . import point_tools

                width = min(width, max(86, left - 151))
            elif tag == "S":
                width = min(width, left - 129)
            name_end = left - width - (25 if tag == "S" else 8)
            selected_prop = ui.key_selection.target == (r.name, tag)
            if is_pin and p.tool == "PIN" and point_tools.state.get("uid") == r.name:
                selected_prop |= tag in point_tools.pin_selection(r)
            if selected_prop:
                c.rect(69, y, name_end - 69, ROW - 1, FOCUS)
            if is_pin:
                name_end -= 17
            name_x = min(132, max(72, left - width - 80)) if groups.item_id(tag) else 72
            c.label(
                name_x,
                center,
                ch.label,
                ui.SELECT_TEXT if selected_prop else TEXT,
                10.2,
                name_end - name_x - 4,
            )
            if ch.keyable:
                c.hit(69, y, name_end - 69, ROW, "property", r.name, tag)
            if tag == "S":
                c.iconbtn(
                    name_end,
                    y,
                    17,
                    ROW,
                    "UI_CHAIN" if r.scale_linked else "UI_UNCHAIN",
                    "scale_link",
                    r.name,
                    col=QUIET if r.locked else BLUE if r.scale_linked else DIM,
                    size=15,
                )
            elif is_pin and not r.locked:
                button = ("pin_remove", r.name, tag)
                c.iconbtn(
                    left - width - 26,
                    y,
                    16,
                    ROW,
                    "TRASH",
                    *button,
                    col="ff8b7c" if c.hover == button else ui.SELECT_TEXT if selected_prop else DIM,
                    size=12,
                )
            cell = width / len(ch.indices)
            if ch.is_color:
                color_field(c, left - 75, center, 57, r, tag, ch)
            else:
                for m, (ind, val) in enumerate(zip(ch.indices, ch.values())):
                    value_field(
                        c,
                        left - width - 5 + m * cell,
                        center,
                        cell - 2,
                        r,
                        tag,
                        ch,
                        ind,
                        val,
                        bg,
                        len(ch.indices) > 1,
                    )
            if graphing:
                continue
            if len(times) > 1:
                a, b = max(tr.left, tr.x(times[0])), min(right, tr.x(times[-1]))
                c.rect(a, center - 0.5, b - a, 1, "4a4a4a")
            for k in times:
                x = tr.x(k)
                if tr.left - 1 <= x <= right:
                    selected = (r.name, tag, k) in ui.key_selection
                    hot = c.hover == ("key", r.name, tag, k)
                    keys.icon(c, x, center, 5.6, styles[k], "101010")
                    keys.icon(
                        c,
                        x,
                        center,
                        4.45,
                        styles[k],
                        ui.KEY_SELECTED if selected else BLUE if hot else (KEY if r.first <= k < r.end else QUIET),
                    )
                    c.hit(x - 6, center - 8, 12, 16, "key", r.name, tag, k)
    if graphing:
        from . import graph

        graph.draw(c, s, rows, major)
    if box := ui.drag.get("marquee"):
        l, t0, r, b = box
        l, r = max(tr.left, l), min(right, r)
        t0, b = max(HEAD, t0), min(bottom, b)
        if r > l and b > t0:
            c.rect(l, t0, r - l, b - t0, "288ace29")
            c.stroke(l, t0, r - l, b - t0, "8cb9db", 0.75)
    insert = ui.drag.get("insert_row")
    if insert is not None:
        location = next((j for j, (i, _, _) in enumerate(rows) if i >= insert), len(rows))
        bar = max(HEAD, min(bottom - 1.5, y0 + location * ROW))
        c.rect(1, bar, w - 12, 1.45, BLUE)
    if "insert_frame" in ui.drag:
        at = ui.drag["insert_frame"]
        pos = tr.x(at)
        if tr.left - 1 <= pos <= tr.right:
            c.rect(pos, HEAD, 1.3, bottom - HEAD, ui.GOLD)
            tx = min(pos + 4, right - 70)
            c.rect(tx, HEAD + 3, 67, 15, "171717")
            c.label(tx + 4, HEAD + 10, clock(at, fps), ui.GOLD, 10.3)
    if not rows and p.layer_filter:
        c.label(12, HEAD + 18, "没有匹配的图层", DIM, 11, left - 25)
    c.top, c.bottom = 0, h
    c.rect(left - 1, 27, 1.25, bottom - 27, BORDER)
    c.hit(left - 3, 26, 6, bottom - 26, "divider")
    c.rect(right + 5, HEAD, w - right - 5, bottom - HEAD, TOP)
    c.scrollbar(w - 7, HEAD, bottom - HEAD, p.scroll, maximum)
    x = tr.x(t + s.frame_subframe)
    if tr.left - 1 <= x <= right:
        c.rect(x, 45, 1.0, bottom - 45, ui.PLAYHEAD)
        label = str(t)
        width = max(23, ui.text_width(label, round(10.2*c.scale))/c.scale + 10)
        cap_x = min(max(tr.left, x-width/2), right-width)
        c.rounded(cap_x, 39, width, 14, ui.PLAYHEAD, 2.8)
        c.polygon(((x-4, 52), (x+4, 52), (x, 56)), ui.PLAYHEAD)
        c.label(cap_x+width/2, 46, label, ui.SELECT_TEXT, 10.2, width-4, "CENTER")
        c.hit(cap_x, 39, width, 17, "scrub")
    if wire := ui.drag.get("parent_wire"):
        _, x0, y0, x1, y1, target = wire
        if target:
            for low, high, key in c.row_hits:
                if key == target and low <= y1 < high:
                    top = max(HEAD, low)
                    c.rect(1, top, right - 1, min(bottom, high) - top, "2b90ed30")
                    c.stroke(1, top, right - 1, min(bottom, high) - top, BLUE, 1.15)
                    break
        c.line(x0, y0, x1, y1, "111111", 2.6)
        c.line(x0, y0, x1, y1, BLUE, 1.35)
        c.dot(x1, y1, 2.5, BLUE)
    c.rect(0, bottom, w, FOOT, TOP)
    c.rect(0, bottom, w, 0.7, BORDER)
    for i, (glyph, action) in enumerate(
        (("UI_COLUMNS", "columns"), ("ACTION", "settings"), ("UI_EASE", "motion_panel"))
    ):
        c.iconbtn(
            2 + 17 * i,
            bottom + 1,
            16,
            14,
            glyph,
            action,
            size=11.5,
            col=BLUE if i == 0 and p.column_mode else DIM,
        )
    msg = ui.status.get("text")
    if c.hover == ("frame_blending",):
        msg = "启用合成帧混合" if not p.frame_blending else "关闭合成帧混合，保留各图层设置"
    elif c.hover[:1] == ("layer_2d",) and (hovered := p.layers.get(c.hover[1])):
        msg = "二维图层 · 单击恢复三维" if hovered.is_2d else "切换为二维图层 · 不受摄像机和灯光影响"
        if hovered.locked:
            msg = "图层已锁定"
    elif c.hover == ("motion_blur_master",):
        msg = "关闭合成运动模糊，保留各图层设置" if p.motion_blur_master else "启用合成运动模糊"
    elif c.hover[:1] == ("motion_blur",) and (hovered := p.layers.get(c.hover[1])):
        msg = "运动模糊 · 单击关闭" if hovered.motion_blur else "运动模糊 · 单击开启"
        if not p.motion_blur_master:
            msg += "（合成总开关已关闭）"
        if hovered.locked:
            msg = "图层已锁定"
    elif c.hover[:1] == ("accept_lights",) and (hovered := p.layers.get(c.hover[1])):
        msg = "受灯光影响 · 单击关闭" if materials.accepts_lights(hovered) else "不受灯光影响 · 单击开启"
        if hovered.locked:
            msg = "图层已锁定"
    elif c.hover[:1] == ("scale_link",) and (hovered := p.layers.get(c.hover[1])):
        msg = "等比缩放 · 单击可分轴调整" if hovered.scale_linked else "分轴缩放 · 单击可按当前比例联动"
        if hovered.locked:
            msg = "图层已锁定"
    elif c.hover[:1] == ("frame_mix",) and (hovered := p.layers.get(c.hover[1])):
        from . import frame_mix

        msg = (
            "帧混合 · "
            + frame_mix.LABELS[hovered.frame_mix]
            + "　单击切换为"
            + frame_mix.LABELS[(hovered.frame_mix + 1) % 3]
        )
    c.label(
        68,
        bottom + 8,
        msg or f"工作区  {wa} – {wb - 1} 帧    {num((wb - wa) / fps)} 秒",
        DIM,
        9.5,
        left - 73,
    )
    c.iconbtn(left + 2, bottom + 1, 18, 14, "ZOOM_OUT", "zoom", -1, size=11.5, col=DIM)
    c.rect(left + 25, bottom + 7.8, 54, 1.4, FIELD)
    from math import log

    c.dot(left + 25 + 54 * log(p.zoom) / log(max(2, length / 3)), bottom + 8, 4.3, DIM)
    c.dot(left + 25 + 54 * log(p.zoom) / log(max(2, length / 3)), bottom + 8, 2.9, TOP)
    c.hit(left + 22, bottom, 60, 16, "zoom_slider")
    c.iconbtn(left + 81, bottom + 1, 16, 14, "ZOOM_IN", "zoom", 1, size=12, col=DIM)
    c.btn(left + 99, bottom + 1, 33, 14, "适配", "fit", bg=None, col=DIM, size=9.8)
    if graphing:
        graph.footer(c, p, left + 138, bottom)
