# SPDX-License-Identifier: GPL-3.0-or-later
from dataclasses import dataclass
from math import floor

from . import animation, icons, materials, model, workspace
from . import canvas as ui
from .canvas import (
    ACCENT,
    BG,
    BLUE,
    BORDER,
    CARD,
    DIM,
    FIELD,
    FOCUS,
    GOLD,
    KEY,
    LINE,
    QUIET,
    TEXT,
    TOP,
)
from .timing import clock, nearest, rate, ticks

ROW = 19
HEAD = 63
FOOT = 18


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
    cmd = ("value", row.name, tag, i)
    hot = ui.typing.get("cmd") == cmd
    active = bool(channel.fcurves(i))
    if not hot:
        c.rounded(
            x - 1,
            y - 7.6,
            w + 1,
            15.2,
            "68727e" if c.hover == cmd else ("465a6a" if active else "505050"),
            2.2,
        )
    if axis:
        on = bool(channel.fcurves(i))
        c.label(
            x + 5,
            y,
            ("RGBA" if channel.is_color else "XYZW")[i],
            ("ff9b9c", "a8dd83", "9ac6ff", "e6ddad")[i] if on else DIM,
            9.6,
            align="CENTER",
        )
        c.hit(x - 2, y - 9, 14, 18, "axis", row.name, tag, i)
        x += 12
        w -= 12
    if hot:
        c.rect(x - 1, y - 8.5, w + 2, 17, FIELD)
        c.stroke(x - 1, y - 8.5, w + 2, 17, BLUE)
        text = ui.typing.get("text", "")
        if ui.typing.get("replace"):
            c.rect(x + 1, y - 7, w - 2, 14, "365f88")
        c.label(x + w - 2, y, text[-12:] + "|", TEXT, 10.5, w - 2, "RIGHT")
    else:
        val = num(value, 0 if channel.integer else 2)
        c.label(x + w - 3, y, val + channel.unit, TEXT if not row.locked else QUIET, 9.9, w - 2, "RIGHT")
    c.hit(x - 1, y - 9, w + 2, 18, *cmd)


def color_field(c, x, y, w, row, tag, ch):
    def display(value):
        value = max(0, min(1, value))
        return round(255 * (12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055))

    rgb = "".join(f"{display(v):02x}" for v in ch.values()[:3])
    c.rect(x, y - 7, w, 14, rgb)
    c.stroke(x, y - 7, w, 14, QUIET)
    c.hit(x - 2, y - 10, w + 4, 20, "color", row.name, tag)


def property_rows(r):
    if not r.expanded or not r.obj:
        return []
    props = list(animation.channels(r).items())
    if "E" in r.expanded or "U" in r.expanded:
        props += list(materials.controls(r.obj))
    if "U" in r.expanded:
        return [(k, v) for k, v in props if v.fcurves()]

    def visible(k):
        if k.startswith("pin:"):
            return "I" in r.expanded
        if k.startswith("mask:"):
            return "V" in r.expanded
        return k in r.expanded or (len(k) > 1 and "E" in r.expanded)

    return [(k, v) for k, v in props if visible(k)]


# Blender Dark sequencer and native data-block colours.
STRIPS = {
    "MOVIE": "526e90",
    "IMAGE": "794f80",
    "PSD": "417b70",
    "SOUND": "397657",
    "SOLID": "8c5762",
    "SHAPE": "37747e",
    "LIGHT": "8a6d38",
    "CAMERA": "635c8c",
    "NULL": "795653",
    "MESH": "496681",
    "OBJECT": "53677c",
    "TEXT": "887044",
    "GEOMETRY": "346f63",
    "ADJUST": "734d74",
    "COMP": "596a41",
    "FLAT": "596a41",
    "FIELD": "6d567d",
}


def toolbar(c, ctx):
    scene = ctx.scene
    p = scene.bae
    w = c.width
    editing = workspace.node_area(ctx)
    c.rect(0, 0, w, 26, TOP)
    c.rect(0, 25.3, w, 0.7, BORDER)
    c.iconbtn(6, 3, 21, 19, "ACTION", "settings", bg=FIELD)
    x = 31
    if editing:
        c.btn(x, 3, 69, 19, "返回合成", "leave_nodes", bg=ACCENT, icon="BACK")
        x += 73
    if p.nav_parent:
        c.btn(x, 3, 69, 19, "上级合成", "back", bg=LINE, icon="BACK")
        x += 73
    c.rounded(x, 3, 96, 19, FIELD if c.hover != ("settings",) else CARD)
    c.icon(x + 10, 12.5, "SEQ_STRIP_META", DIM, 14)
    c.label(x + 21, 12.3, scene.name, TEXT, 10.5, 70)
    c.hit(x, 3, 96, 19, "settings")
    x += 101
    stop = w - 172 if w > 670 else w - 76
    for label, op, sym, width in [
        ("新建图层", "create_menu", "ADD", 70),
        ("导入", "load", "IMPORT", 46),
        ("预合成", "nest", "GROUP", 58),
        ("分割", "split", "SPLIT_VERTICAL", 48),
    ]:
        if x + width > stop:
            break
        c.btn(x, 3, width, 19, label, op, icon=sym, bg=None)
        x += width + 1
    if x + 29 < stop:
        c.iconbtn(x, 3, 20, 19, "SETTINGS", "settings", col=DIM)
        x += 26
    if x + 113 < stop and not editing:
        c.rect(x, 6, 0.7, 13, LINE)
        x += 6
        for label, key, sym, width in [
            ("钢笔蒙版", "PEN", "GREASEPENCIL", 69),
            ("图钉", "PIN", "PINNED", 46),
        ]:
            c.btn(x, 3, width, 19, label, "tool", key, icon=sym, bg=ACCENT if p.tool == key else "424242")
            x += width + 2
    if w > 670:
        if stop - x > 136:
            c.label(
                stop - 8,
                12.5,
                f"{scene.render.resolution_x} × {scene.render.resolution_y}   {num(rate(scene))} 帧/秒",
                DIM,
                9.7,
                stop - x - 12,
                "RIGHT",
            )
        c.btn(w - 171, 3, 79, 19, "摄像机视图", "camera_view", icon="VIEW_CAMERA", bg=None)
        c.btn(w - 91, 3, 66, 19, "编辑材质", "material", icon="MATERIAL", icon_col=ui.SHADING, bg=None)
    else:
        c.iconbtn(w - 72, 3, 20, 19, "VIEW_CAMERA", "camera_view")
        c.iconbtn(w - 50, 3, 20, 19, "MATERIAL", "material", col=ui.SHADING)
    c.iconbtn(w - 25, 3, 20, 19, "HELP", "help", col=DIM)


def ruler(c, ctx, left, tr):
    s = ctx.scene
    t = s.frame_current
    fps = rate(s)
    cx = left - 127
    c.rect(0, 26, c.width, HEAD - 26, TOP)
    c.rounded(6, 28, min(94, cx - 8), 18, FIELD, 3)
    c.label(11, 37, clock(t, fps), TEXT, 11.3, min(88, cx - 13))
    c.hit(6, 28, min(94, cx - 8), 18, "goto")
    if cx > 156:
        c.label(108, 37, f"{t} 帧", BLUE, 10.5, cx - 111)
    for i, (name, cmd) in enumerate(
        (
            ("REW", ("first",)),
            ("FRAME_PREV", ("step", -1)),
            ("PAUSE" if ctx.screen.is_animation_playing else "PLAY", ("play",)),
            ("FRAME_NEXT", ("step", 1)),
            ("FF", ("last",)),
        )
    ):
        c.iconbtn(
            cx + 19 * i,
            28,
            19,
            18,
            name,
            *cmd,
            bg=ACCENT if i == 2 and ctx.screen.is_animation_playing else FIELD,
            size=14,
        )
    c.iconbtn(left - 27, 28, 21, 18, "ZOOM_SELECTED", "reveal", col=DIM)
    c.rect(0, 48, left, HEAD - 48, CARD)
    for x, name in [(13, "HIDE_OFF"), (31, "SOLO_ON"), (49, "LOCKED")]:
        c.icon(x, 55.8, name, DIM, 12.5)
    c.label(66, 55.4, "#", DIM, 10, align="CENTER")
    c.label(109, 55.4, "图层名称", TEXT, 9.8)
    c.label(left - 32, 55.4, "伸缩", TEXT, 9.8, align="CENTER")
    c.rect(left, 26, c.width - left, HEAD - 26, "202020")
    wa = s.frame_preview_start if s.use_preview_range else s.frame_start
    wb = s.frame_preview_end + 1 if s.use_preview_range else s.frame_end + 1
    lo, hi = max(tr.left, tr.x(wa)), min(tr.right, tr.x(wb))
    c.rounded(tr.left, 28, tr.right - tr.left, 4.5, "414141", 2)
    c.rounded(lo, 28, hi - lo, 4.5, "717171", 2)
    c.hit(left + 4, 26, tr.right - left, HEAD - 26, "scrub")
    if tr.left <= tr.x(wa) < tr.right:
        c.rounded(lo, 27.5, 5, 5.5, DIM, 1)
        c.hit(lo - 3, 26, 11, 8, "work", "in")
    if tr.left < tr.x(wb) <= tr.right + 1:
        c.rounded(hi - 5, 27.5, 5, 5.5, DIM, 1)
        c.hit(hi - 8, 26, 11, 8, "work", "out")
    step = ticks(tr.px, fps)
    tick = floor(tr.first / step) * step
    major = []
    while tr.x(tick) < tr.right:
        x = tr.x(tick)
        if x >= tr.left - 0.5:
            major.append(x)
            label = f"{tick // round(fps)} 秒" if tick % round(fps) == 0 else f"{tick} 帧"
            c.rect(x, 53, 0.7, 10, "868686")
            if abs(tr.x(t) - x) > 23:
                c.label(x + 3, 43, label, DIM, 10, tr.right - x - 4)
        for i in range(1, 10):
            a = x + step * tr.px * i / 10
            if tr.left <= a < tr.right and step >= 5 and (step * tr.px > 95 or i % 2 == 0):
                c.rect(a, 57 if i == 5 else 59, 0.67, 6 if i == 5 else 4, "565656")
        tick += step
    c.rect(0, HEAD - 0.7, c.width, 0.7, BORDER)
    return major, wa, wb


def strip(c, r, y, tr):
    start, end = tr.x(r.first), tr.x(r.end)
    l, u = max(start, tr.left), min(end, tr.right)
    if l >= u:
        return
    hover = c.hover[:2] == ("bar", r.name)
    color = STRIPS.get(r.kind, "596477") if r.enabled else "414141"
    height = ROW - 2.2
    c.rounded(l, y + 1, u - l, height, "f1f1f1" if r.selected else ("b7b7b7" if hover else "111111"), 2.3)
    pad = 1.25 if r.selected else 0.6
    c.rounded(l + pad, y + 1 + pad, u - l - pad * 2, height - pad * 2, color, 1.5)
    c.rect(l + 2, y + 2.5, u - l - 4, 1, "ffffff26")
    c.rect(l + 2, y + height - 2.3, u - l - 4, 1.8, "00000026")
    c.hit(l, y, u - l, ROW, "bar", r.name)
    if u - l > 40:
        c.icon(l + 12, y + ROW / 2, icons.layer(r), "efefef" if r.enabled else DIM, 12.5)
        c.label(l + 22, y + ROW / 2 - 0.2, r.title, "ffffff" if r.enabled else DIM, 9.9, u - l - 31)
    handle = min(4.5, (u - l) * 0.22)
    for q, side in ((start, "in"), (end, "out")):
        if tr.left - 1 <= q <= tr.right + 1:
            c.hit(q - handle, y, handle * 2, ROW, "trim", r.name, side)
            hot = c.hover == ("trim", r.name, side)
            if u - l > 15:
                c.rounded(
                    q + (2 if side == "in" else -4), y + 4, 2, ROW - 8, GOLD if hot else "00000055", 1
                )


def draw_time(c, ctx):
    s = ctx.scene
    p = s.bae
    w, h = c.width, c.height
    t = s.frame_current
    fps = rate(s)
    length = max(1, s.frame_end + 1 - s.frame_start)
    left = min(max(329, w * p.split), max(213, w - 144))
    right = w - 11
    visible = length / p.zoom
    start = max(s.frame_start, min(s.frame_end + 1 - visible, p.view_start))
    tr = Track(left + 7, right, start, max(0.00001, (right - left - 7) / visible))
    c.track = tr
    c.rect(0, 0, w, h, BG)
    toolbar(c, ctx)
    major, wa, wb = ruler(c, ctx, left, tr)
    rows = []
    for i, r in enumerate(p.layers):
        rows.append((i, r, None))
        rows.extend((i, r, ch) for ch in property_rows(r))
    bottom = h - FOOT
    c.rect(0, HEAD, left, bottom - HEAD, "282828")
    maximum = max(0, len(rows) * ROW - (bottom - HEAD))
    y0 = HEAD - min(p.scroll, maximum)
    c.top, c.bottom = HEAD, bottom
    for j, (i, r, prop) in enumerate(rows):
        y = y0 + j * ROW
        if y + ROW <= HEAD or y >= bottom:
            continue
        center = y + ROW * 0.5
        if prop:
            bg = "313c4a" if r.selected else "292929"
            c.rect(0, y, left, ROW, bg)
        else:
            bg = FOCUS if r.selected else ("383838" if i % 2 else "333333")
            if c.hover[:2] == ("select", r.name) and not r.selected:
                bg = "494949"
            c.rect(0, y, left, ROW, bg)
            c.rect(
                left, y, w - left, ROW, "282b30" if r.selected else ("212121" if i % 2 == 0 else "1b1b1b")
            )
        c.rect(0, y + ROW - 0.67, w, 0.67, "181818")
        for x in major:
            c.rect(x, y, 0.67, ROW, "373737")
        if center < HEAD + 4 or center > bottom - 4:
            continue
        c.row_hits.append((y, y + ROW, r.name))
        if prop is None:
            _, color = model.LABELS.get(r.kind, model.LABELS["OBJECT"])
            c.hit(57, y, left - 116, ROW, "select", r.name)
            c.iconbtn(
                4,
                y + 1,
                18,
                ROW - 2,
                "HIDE_OFF" if r.enabled else "HIDE_ON",
                "flag",
                r.name,
                "enabled",
                col=TEXT if r.enabled else QUIET,
                size=14,
            )
            c.iconbtn(
                22,
                y + 1,
                18,
                ROW - 2,
                "SOLO_ON" if r.solo else "SOLO_OFF",
                "flag",
                r.name,
                "solo",
                col=GOLD if r.solo else DIM,
                size=14,
            )
            c.iconbtn(
                40,
                y + 1,
                18,
                ROW - 2,
                "LOCKED" if r.locked else "UNLOCKED",
                "flag",
                r.name,
                "locked",
                col=GOLD if r.locked else DIM,
                size=14,
            )
            c.label(71, center, str(i + 1), DIM, 9.8, align="RIGHT")
            c.arrow(81, center, bool(r.expanded))
            c.hit(73, y, 16, ROW, "expand", r.name)
            c.icon(97, center, icons.layer(r), color if r.enabled else QUIET, 15)
            c.label(109, center, r.title, DIM if r.locked or not r.enabled else TEXT, 10.5, left - 194)
            if r.source:
                c.iconbtn(
                    left - 81,
                    y,
                    18,
                    ROW,
                    "LIGHT_SUN",
                    "collapse",
                    r.name,
                    col=GOLD if r.kind == "COMP" else DIM,
                    size=14,
                )
            elif r.obj and (materials.effects(r.obj) or any(materials.modifiers(r.obj))):
                c.iconbtn(left - 81, y, 18, ROW, "SHADERFX", "fx_tab", r.name, col=BLUE, size=14)
            c.rect(left - 61, y, 0.7, ROW, "16161677")
            if c.hover == ("stretch", r.name):
                c.rounded(left - 59, y + 1, 56, ROW - 2, LINE)
            c.label(
                left - 8,
                center,
                num(r.stretch) + "%",
                TEXT if r.stretch == 100 else GOLD,
                10.1,
                51,
                "RIGHT",
            )
            c.hit(left - 60, y, 56, ROW, "stretch", r.name)
            strip(c, r, y, tr)
            if ui.drag.get("reorder") == r.name:
                c.rect(0, y, w, 1.7, BLUE)
        else:
            tag, ch = prop
            times = ch.times()
            present = any(abs(k - t) < 0.001 for k in times)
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
                col=GOLD if present else DIM,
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
                49, y + 1, 19, ROW - 2, "TIME", "clock", r.name, tag, col=BLUE if times else DIM, size=14
            )
            width = min(209, max(132, left - 129)) if len(ch.indices) > 1 and not ch.is_color else 83
            c.label(72, center, ch.label, TEXT, 10.2, left - width - 84)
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
            if len(times) > 1:
                a, b = max(tr.left, tr.x(times[0])), min(right, tr.x(times[-1]))
                c.rect(a, center - 0.5, b - a, 1, "4a4a4a")
            for k in times:
                x = tr.x(k)
                if tr.left - 1 <= x <= right:
                    selected = (r.name, tag, k) in ui.key_selection
                    hot = c.hover == ("key", r.name, tag, k)
                    c.diamond(x, center, 5.6, "101010")
                    c.diamond(
                        x,
                        center,
                        4.45,
                        GOLD if selected or hot else (KEY if r.first <= k < r.end else QUIET),
                    )
                    c.hit(x - 6, center - 8, 12, 16, "key", r.name, tag, k)
    if not rows:
        c.label(left + 21, HEAD + 24, "拖入素材，或点击「新建图层」开始", DIM, 11, w - left - 30)
    c.top, c.bottom = 0, h
    c.rect(left - 1, 26, 1.3, bottom - 26, BORDER)
    c.hit(left - 3, 26, 6, bottom - 26, "divider")
    c.scrollbar(w - 6.5, HEAD, bottom - HEAD, p.scroll, maximum)
    x = tr.x(t)
    if tr.left - 1 <= x <= right:
        c.rect(x - 0.55, 46, 1.3, bottom - 46, "71a8ff")
        width = max(22, 7 * len(str(t)) + 7)
        bx = min(max(left + 1, x - width * 0.5), w - width - 3)
        c.rounded(bx, 35, width, 15, ACCENT, 3)
        c.label(bx + width * 0.5, 42.5, str(t), "ffffff", 10.1, width - 1, "CENTER")
        c.hit(bx, 35, width, 17, "scrub")
    c.rect(0, bottom, w, FOOT, TOP)
    c.rect(0, bottom, w, 0.7, BORDER)
    c.icon(13, bottom + 9, "OUTLINER", DIM, 12)
    c.label(24, bottom + 9, f"{len(p.layers)} 个图层", DIM, 9.4)
    if ui.status.get("text"):
        c.label(87, bottom + 9, ui.status["text"], GOLD, 9.4, left - 92)
    else:
        c.label(
            87, bottom + 9, "P 位置    S 缩放    R 旋转    T 不透明度    U 关键帧", QUIET, 9.3, left - 92
        )
    c.iconbtn(left + 5, bottom + 1, 18, 16, "ZOOM_OUT", "zoom", -1, size=13)
    c.btn(left + 24, bottom + 1, 37, 16, "适配", "fit", bg=None, size=9.7)
    c.iconbtn(left + 62, bottom + 1, 18, 16, "ZOOM_IN", "zoom", 1, size=13)
    c.label(left + 85, bottom + 9, f"{num(p.zoom, 1)}×", DIM, 9.4)
    if w - left > 300:
        c.label(
            w - 12,
            bottom + 9,
            f"工作区  {wa} – {wb - 1} 帧    ·    {num((wb - wa) / fps)} 秒",
            DIM,
            9.6,
            align="RIGHT",
        )
