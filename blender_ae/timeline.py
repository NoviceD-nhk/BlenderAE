# SPDX-License-Identifier: GPL-3.0-or-later
from dataclasses import dataclass
from math import floor

from . import animation, materials, model, workspace
from . import canvas as ui
from .canvas import (
    ACCENT,
    BG,
    BLUE,
    BORDER,
    DIM,
    FIELD,
    FOCUS,
    GOLD,
    KEY,
    LINE,
    PANEL,
    QUIET,
    TEXT,
    TOP,
)
from .timing import clock, nearest, rate, ticks

ROW = 22
HEAD = 68
FOOT = 22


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
    if axis:
        on = bool(channel.fcurves(i))
        c.label(
            x + 5,
            y,
            ("RGBA" if channel.is_color else "XYZW")[i],
            BLUE if on else QUIET,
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
        c.label(x + w - 3, y, val + channel.unit, BLUE if not row.locked else QUIET, 10.8, w - 2, "RIGHT")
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


def toolbar(c, ctx):
    scene = ctx.scene
    p = scene.bae
    w = c.width
    c.rect(0, 0, w, 29, TOP)
    c.rect(0, 28, w, 1, BORDER)
    x = 8
    if workspace.node_area(ctx):
        c.btn(x, 4, 80, 20, "‹ 返回合成", "leave_nodes", bg="265987")
        x += 88
    if p.nav_parent:
        c.btn(x, 4, 87, 20, "‹ 上级合成", "back", col=BLUE, bg=FIELD)
        x += 94
    c.rect(x + 1, 9, 10, 10, "9196e9")
    c.stroke(x + 4, 6, 10, 10, TEXT)
    c.label(x + 21, 13, scene.name, TEXT, 11.7, 110)
    c.rect(x, 26, 128, 2, BLUE)
    c.hit(x, 1, 128, 25, "settings")
    x += 139
    for label, cmd, wid in [
        ("+  新建图层", "create_menu", 83),
        ("导入", "load", 44),
        ("预合成", "nest", 60),
        ("分割", "split", 45),
        ("合成设置", "settings", 68),
    ]:
        if x + wid > w - 155:
            break
        c.btn(x, 4, wid, 20, label, cmd, bg="3a3d42")
        x += wid + 4
    if w - x > 340 and not workspace.node_area(ctx):
        for title, name in [("钢笔蒙版", "PEN"), ("图钉", "PIN")]:
            c.btn(x, 4, 64, 20, title, "tool", name, bg="296094" if p.tool == name else LINE)
            x += 68
    if w - x > 409:
        c.label(
            w - 238,
            14,
            f"{scene.render.resolution_x} × {scene.render.resolution_y}   ·   {num(rate(scene))} 帧/秒",
            DIM,
            10.4,
            align="RIGHT",
        )
    c.btn(w - 221, 4, 86, 20, "摄像机视图", "camera_view", bg=None, col=DIM)
    c.btn(w - 133, 4, 75, 20, "编辑材质", "material", bg=None, col=BLUE)
    c.btn(w - 56, 4, 49, 20, "帮助", "help", bg=None, col=DIM)


def draw_time(c, ctx):
    s = ctx.scene
    p = s.bae
    w, h = c.width, c.height
    t = s.frame_current
    fps = rate(s)
    length = max(1, s.frame_end + 1 - s.frame_start)
    left = min(max(342, w * p.split), max(205, w - 160))
    right = w - 10
    visible = length / p.zoom
    start = max(s.frame_start, min(s.frame_end + 1 - visible, p.view_start))
    tr = Track(left + 6, right, start, max(0.00001, (right - left - 6) / visible))
    c.track = tr
    c.rect(0, 0, w, h, BG)
    toolbar(c, ctx)
    c.rect(0, 29, w, 38, PANEL)
    c.label(11, 40, clock(t, fps), BLUE, 14.7)
    c.hit(5, 29, 109, 22, "goto")
    c.label(120, 41, f"第 {t} 帧", DIM, 10.7)
    cx = left - 143
    c.btn(cx, 31, 30, 18, "◂ ▏", "step", -1, bg=None, size=12)
    playing = ctx.screen.is_animation_playing
    c.btn(cx + 32, 30, 32, 20, "Ⅱ" if playing else "▶", "play", bg=None, col=BLUE, size=13)
    c.btn(cx + 66, 31, 30, 18, "▕ ▸", "step", 1, bg=None, size=12)
    c.btn(left - 41, 31, 35, 18, "定位", "reveal", bg=LINE, size=10.5)
    c.rect(0, 51, left, 16, "34363a")
    c.label(7, 59, "显", DIM, 9)
    c.label(27, 59, "独", DIM, 9)
    c.label(46, 59, "锁", DIM, 9)
    c.label(67, 59, "#", DIM, 10)
    c.label(113, 59, "图层名称", DIM, 10.4)
    c.label(left - 43, 59, "伸缩", DIM, 10.3, align="CENTER")
    c.rect(left, 29, w - left, 39, "28292c")
    # Work area and ruler.
    c.rect(left + 6, 32, right - left - 6, 5, "60636b")
    wa = s.frame_preview_start if s.use_preview_range else s.frame_start
    wb = s.frame_preview_end + 1 if s.use_preview_range else s.frame_end + 1
    lo, hi = max(tr.left, tr.x(wa)), min(right, tr.x(wb))
    c.rect(lo, 32, hi - lo, 5, "a1a6b0")
    c.hit(left + 4, 30, right - left + 1, 37, "scrub")
    if tr.left <= tr.x(wa) < right:
        c.rect(lo, 31, 3, 7, BLUE)
        c.hit(lo - 3, 29, 9, 10, "work", "in")
    if tr.left < tr.x(wb) <= right + 1:
        c.rect(hi - 3, 31, 3, 7, BLUE)
        c.hit(hi - 6, 29, 9, 10, "work", "out")
    step = ticks(tr.px, fps)
    tick = floor(start / step) * step
    major = []
    while tr.x(tick) < right:
        x = tr.x(tick)
        if x >= tr.left - 0.5:
            major.append(x)
            label = f"{tick // round(fps)} 秒" if tick % round(fps) == 0 else f"{tick} 帧"
            c.rect(x, 56, 1, 11, "90949a")
            c.label(x + 5, 49, label, DIM, 10.2, right - x - 5)
        for i in range(1, 5):
            a = x + step * tr.px * i / 5
            if tr.left <= a < right and step >= 5:
                c.rect(a, 62, 1, 5, "5f6269")
        tick += step
    c.rect(0, 67, w, 1, BORDER)
    rows = []
    for i, r in enumerate(p.layers):
        rows.append((i, r, None))
        rows.extend((i, r, ch) for ch in property_rows(r))
    bottom = h - FOOT
    c.rect(0, HEAD, left, bottom - HEAD, "27282a")
    c.rect(left, HEAD, w - left, bottom - HEAD, "202124")
    maximum = max(0, len(rows) * ROW - (bottom - HEAD))
    y0 = HEAD - min(p.scroll, maximum)
    c.top, c.bottom = HEAD, bottom
    # Only draw full hit targets within the viewport, never bleed text into the header.
    for j, (i, r, prop) in enumerate(rows):
        y = y0 + j * ROW
        if y + ROW <= HEAD or y >= bottom:
            continue
        center = y + ROW * 0.5
        if prop:
            bg = "2c3036" if r.selected else "28292c"
            c.rect(0, y, left, ROW, bg)
        else:
            bg = FOCUS if r.selected else ("333437" if i % 2 == 0 else "303134")
            c.rect(0, y, left, ROW, bg)
            c.rect(
                left, y, w - left, ROW, "2c313a" if r.selected else ("252628" if i % 2 == 0 else "222326")
            )
        c.rect(0, y + ROW - 1, w, 1, "1c1d1f")
        for x in major:
            c.rect(x, y, 1, ROW, "3a3b3f")
        if center < HEAD + 5 or center > bottom - 5:
            continue
        c.row_hits.append((y, y + ROW, r.name))
        if prop is None:
            label, color = model.LABELS.get(r.kind, model.LABELS["OBJECT"])
            c.hit(60, y, left - 132, ROW, "select", r.name)
            c.eye(12, center, r.enabled, bg)
            c.hit(1, y, 20, ROW, "flag", r.name, "enabled")
            if r.solo:
                c.dot(32, center, 4, GOLD)
            else:
                c.dot(32, center, 3.8, QUIET)
                c.dot(32, center, 2.7, bg)
            c.hit(22, y, 19, ROW, "flag", r.name, "solo")
            c.lock(51, center, r.locked, bg)
            c.hit(42, y, 18, ROW, "flag", r.name, "locked")
            c.label(75, center, str(i + 1), DIM, 10.6, align="RIGHT")
            c.arrow(87, center, bool(r.expanded), TEXT)
            c.hit(78, y, 18, ROW, "expand", r.name)
            c.rect(99, center - 5, 10, 10, color)
            c.label(116, center, r.title, QUIET if r.locked or not r.enabled else TEXT, 11.5, left - 200)
            if r.source:
                c.label(left - 83, center, "☀", GOLD if r.kind == "COMP" else QUIET, 13)
                c.hit(left - 90, y, 21, ROW, "collapse", r.name)
            elif r.obj and materials.effects(r.obj):
                c.label(left - 90, center, "效果", BLUE, 9.8)
                c.hit(left - 92, y, 24, ROW, "fx_tab", r.name)
            c.rect(left - 68, y, 1, ROW, "242529")
            c.label(left - 12, center, num(r.stretch) + "%", BLUE, 10.6, 54, "RIGHT")
            c.hit(left - 66, y, 59, ROW, "stretch", r.name)
            a, b = tr.x(r.first), tr.x(r.end)
            l, u = max(a, tr.left), min(b, right)
            if l < u:
                c.rect(l, y + 2, max(1, u - l), ROW - 5, color if r.enabled else "5d616a")
                if not r.selected:
                    c.rect(l, y + 2, u - l, ROW - 5, "13162230")
                if r.selected:
                    c.stroke(l, y + 2, u - l, ROW - 5, "e0e7fc", 1)
                c.hit(l, y, u - l, ROW, "bar", r.name)
                if u - l > 48:
                    c.label(l + 9, center - 0.7, r.title, "161b26", 10.5, u - l - 18)
                handle = min(5, (u - l) * 0.23)
                for q, side in ((a, "in"), (b, "out")):
                    if tr.left - 1 <= q <= right + 1:
                        c.hit(q - handle, y, handle * 2, ROW, "trim", r.name, side)
                        c.rect(q + (2 if side == "in" else -3), y + 5, 1, ROW - 11, "23273380")
            if ui.drag.get("reorder") == r.name:
                c.rect(0, y, w, 2, BLUE)
        else:
            tag, ch = prop
            times = ch.times()
            present = any(abs(k - t) < 0.001 for k in times)
            c.label(14, center, "‹", DIM if times else QUIET, 14)
            c.diamond(33, center, 4.7, BLUE if present else DIM)
            if not present:
                c.diamond(33, center, 3.4, bg)
            c.label(46, center, "›", DIM if times else QUIET, 14)
            c.hit(5, y, 18, ROW, "jump", r.name, tag, -1)
            c.hit(24, y, 18, ROW, "diamond", r.name, tag)
            c.hit(42, y, 18, ROW, "jump", r.name, tag, 1)
            c.stopwatch(88, center, bool(times), bg)
            c.hit(77, y, 21, ROW, "clock", r.name, tag)
            width = min(229, max(139, left - 152)) if len(ch.indices) > 1 and not ch.is_color else 96
            c.label(104, center, ch.label, DIM, 11, left - width - 115)
            cell = width / len(ch.indices)
            if ch.is_color:
                color_field(c, left - 75, center, 57, r, tag, ch)
            for m, (ind, val) in enumerate(zip(ch.indices, ch.values()) if not ch.is_color else []):
                value_field(
                    c,
                    left - width - 6 + m * cell,
                    center,
                    cell - 5,
                    r,
                    tag,
                    ch,
                    ind,
                    val,
                    bg,
                    len(ch.indices) > 1,
                )
            for k in times:
                x = tr.x(k)
                if tr.left - 1 <= x <= right:
                    selected = (r.name, tag, k) in ui.key_selection
                    c.diamond(x, center, 6, FIELD)
                    c.diamond(
                        x, center, 4.8, GOLD if selected else (KEY if r.first <= k < r.end else QUIET)
                    )
                    c.hit(x - 7, center - 8, 14, 16, "key", r.name, tag, k)
    if not rows:
        c.label(
            left + 24, HEAD + 31, "拖入图片、视频或音频，或点击「新建图层」开始", DIM, 12, w - left - 30
        )
    c.top, c.bottom = 0, h
    c.rect(left - 2, 29, 2, bottom - 29, BORDER)
    c.hit(left - 4, 30, 8, bottom - 30, "divider")
    c.scrollbar(w - 7, HEAD, bottom - HEAD, p.scroll, maximum)
    x = tr.x(t)
    if tr.left - 1 <= x <= right:
        c.rect(x, 49, 1.45, bottom - 49, ACCENT)
        c.polygon(((x - 6, 37), (x + 6, 37), (x + 6, 46), (x, 52), (x - 6, 46)), ACCENT)
        c.hit(x - 6, 37, 12, 20, "scrub")
    c.rect(0, bottom, w, FOOT, TOP)
    c.rect(0, bottom, w, 1, BORDER)
    c.label(10, h - 11, f"{len(p.layers)} 个图层", DIM, 10.6)
    hint = ui.status.get("text", "") or "P 位置   S 缩放   R 旋转   T 不透明度   A 锚点   U 关键帧"
    c.label(99, h - 11, hint, DIM, 10.3, left - 108)
    c.btn(left + 7, bottom + 2, 22, 18, "−", "zoom", -1, bg=None, size=15)
    c.btn(left + 34, bottom + 2, 44, 18, "适配", "fit", bg=LINE, size=10.4)
    c.btn(left + 82, bottom + 2, 22, 18, "+", "zoom", 1, bg=None, size=15)
    c.label(left + 113, h - 11, f"{num(p.zoom, 1)}×", DIM, 10.5)
    if w - left > 355:
        c.label(
            w - 13,
            h - 11,
            f"工作区  {wa} – {wb - 1} 帧    ·    {num((wb - wa) / fps)} 秒",
            DIM,
            10.4,
            align="RIGHT",
        )
