# SPDX-License-Identifier: GPL-3.0-or-later
"""Color wheel, fill/stroke, palettes and ASE import in the animation panel."""

import colorsys
import json
import math

import bpy
from bpy.props import StringProperty

from . import ase, catalog, dialogs, model, timeline, workspace
from . import canvas as ui
from . import motion_ink as ink

DEFAULT = '[{"label":"常用颜色","colors":["FFFFFF","C2C2C2","646464","161616","FFCDC9","EF5A55","FF9E3B","FFD46E","63DBAE","3D9DFF","746DEA","D697FD"]}]'


def palettes(p):
    return json.loads(p.motion_palettes or DEFAULT)


def store(p, items, current):
    p.motion_palettes = json.dumps(items, ensure_ascii=False, separators=(",", ":"))
    p.motion_palette = current % len(items)
    p.motion_swatch_page = 0


def rgba(code):
    code = code.strip().lstrip("#")
    if len(code) == 3:
        code = "".join(c * 2 for c in code)
    if len(code) not in (6, 8) or not all(c in "0123456789abcdefABCDEF" for c in code):
        raise ValueError("请输入 3、6 或 8 位十六进制色值")
    return (
        *[ase.decode(v / 255) for v in bytes.fromhex(code[:6])],
        int(code[6:], 16) / 255 if len(code) == 8 else 1.0,
    )


def hsva(p, values):
    h, s, v = colorsys.rgb_to_hsv(*(ase.encode(c) for c in values[:3]))
    return (h if s > 1e-6 else p.motion_hue, s, v, values[3] if len(values) > 3 else 1.0)


def paint(s, values, channels=None, commit=True):
    for ch in channels or ink.targets(s):
        ink.write(ch, values, s.frame_current_final if commit else None)


class Drag:
    def __init__(self, s, cmd):
        self.cmd = cmd
        self.channels = ink.targets(s)
        self.orig = [ch.values() for ch in self.channels]
        self.initial = list(hsva(s.bae, self.orig[0]))
        self.hue = s.bae.motion_hue

    def move(self, s, x, y):
        _, mode, u, v, size = self.cmd
        vals = self.initial[:]
        p = s.bae
        if mode == "disk":
            dx, dy = (x - u) / size, (y - v) / size
            vals[0] = (math.atan2(-dy, dx) / math.tau) % 1
            vals[1] = min(1, math.hypot(dx, dy))
            if vals[2] < 0.0001:
                vals[2] = 1.0
        else:
            vals[mode] = ase.clip((x - u) / size)
        p.motion_hue = vals[0]
        paint(s, (*map(ase.decode, colorsys.hsv_to_rgb(*vals[:3])), vals[3]), self.channels, False)

    def restore(self, s):
        for ch, vals in zip(self.channels, self.orig):
            ink.write(ch, vals)
        s.bae.motion_hue = self.hue

    def finish(self, s):
        for ch in self.channels:
            ink.write(ch, ch.values(), s.frame_current_final)


def target(s, which):
    p = s.bae
    rows = model.picked(s)
    if which == "STROKE":
        if any(r.kind not in {"SHAPE", "SOLID", "TEXT"} for r in rows):
            raise ValueError("请选择形状、纯色或文字图层添加描边")
        for r in rows:
            m = ink.add(r, p.motion_ink)
            m.show_viewport = m.show_render = True
    else:
        for r in rows:
            if r.kind in {"IMAGE", "MOVIE", "PSD"} and not ink.channel(r):
                node = catalog.apply(s, r, "E09.15")
                node.inputs["填充颜色"].default_value = p.fill_ink[:]
    p.motion_target = which


def action(ctx, op, arg=None):
    s = ctx.scene
    p = s.bae
    palettes_ = palettes(p)
    number = p.motion_palette % len(palettes_)
    colors = palettes_[number]["colors"]
    if op in {"hex", "new", "import", "rename"}:
        bpy.ops.bae.palette("INVOKE_DEFAULT", op=op)
        return False
    if op == "page":
        p.motion_swatch_page = max(0, p.motion_swatch_page + arg)
    elif op == "switch":
        p.motion_palette = (number + arg) % len(palettes_)
        p.motion_swatch_page = 0
    elif op == "swatch":
        paint(s, rgba(colors[arg]))
    elif op == "set":
        paint(s, rgba(arg))
    elif op == "remove":
        if arg is not None and 0 <= arg < len(colors):
            colors.pop(arg)
        else:
            raise ValueError("按住 Alt 单击要移除的色块")
        store(p, palettes_, number)
    elif op == "save":
        vals = ink.active(s)[2].values()
        code = timeline.display_hex(vals).upper()
        if len(vals) > 3 and vals[3] < 0.999:
            code += ase.hexcode(vals[3:])
        if code not in colors:
            colors.append(code)
        store(p, palettes_, number)
        p.motion_swatch_page = (len(colors) - 1) // 12
    elif op == "target":
        target(s, arg)
    elif op == "swap":
        if model.picked(s):
            target(s, "STROKE")
            target(s, "FILL")
            pairs = [(ink.channel(r)[1], ink.channel(r, True)[1]) for r in model.picked(s)]
        else:
            pairs = [(ink.active(s, False)[2], ink.active(s, True)[2])]
        if any(a.drivers() or b.drivers() for a, b in pairs):
            raise ValueError("颜色由控制器驱动")
        for a, b in pairs:
            left, right = a.values(), b.values()
            ink.write(a, right, s.frame_current_final)
            ink.write(b, left, s.frame_current_final)
    elif op == "toggle":
        if p.motion_target == "STROKE":
            for r in model.picked(s):
                m = ink.stroke(r.obj)
                if m:
                    m.show_render = m.show_viewport = not m.show_viewport
        else:
            from . import engine

            for r in model.picked(s):
                r.enabled = not r.enabled
            engine.refresh(s)
    elif op == "wheel":
        p.motion_wheel = not p.motion_wheel
    elif op == "grid":
        p.motion_grid = not p.motion_grid
    else:
        raise ValueError("无法识别配色操作")
    if op in {"target", "toggle", "swap", "set", "swatch"}:
        dialogs.finish(ctx, sync=False)
    return True


class BAE_OT_palette(bpy.types.Operator):
    bl_idname = "bae.palette"
    bl_label = "色板"
    bl_options = {"UNDO", "INTERNAL"}
    op: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    label: StringProperty(name="名称", options={"SKIP_SAVE"})
    filepath: StringProperty(subtype="FILE_PATH")
    filter_glob: StringProperty(default="*.ase", options={"HIDDEN"})

    def invoke(self, ctx, event):
        p = ctx.scene.bae
        data = palettes(p)
        if self.op == "import":
            ctx.window_manager.fileselect_add(self)
            return {"RUNNING_MODAL"}
        if self.op == "hex":
            self.label = timeline.display_hex(ink.active(ctx.scene)[2].values()).upper()
        elif self.op == "rename":
            self.label = data[p.motion_palette % len(data)]["label"]
        else:
            self.label = "色板 " + str(len(data) + 1)
        return ctx.window_manager.invoke_props_dialog(
            self,
            width=260,
            title={"hex": "输入十六进制色值", "rename": "色板重命名"}.get(self.op, "新建色板"),
            confirm_text="确定",
        )

    def draw(self, ctx):
        if self.op != "import":
            self.layout.prop(self, "label", text="色值" if self.op == "hex" else "名称")

    def execute(self, ctx):
        s = ctx.scene
        p = s.bae
        data = palettes(p)
        try:
            if self.op == "import":
                i = len(data)
                data.extend(ase.load(bpy.path.abspath(self.filepath)))
                store(p, data, i)
            elif self.op == "hex":
                paint(s, rgba(self.label))
            elif self.label.strip():
                if self.op == "rename":
                    i = p.motion_palette % len(data)
                    data[i]["label"] = self.label.strip()
                    store(p, data, i)
                else:
                    store(p, data + [dict(label=self.label.strip(), colors=[])], -1)
            else:
                raise ValueError("请填写名称")
        except (ValueError, OSError) as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}
        workspace.redraw(ctx)
        return {"FINISHED"}


def wheel(c, x, y, r, h, s, v):
    center = (x * c.scale, c.px_height - y * c.scale)

    def point(theta):
        return ((x + r * math.cos(theta)) * c.scale, c.px_height - (y - r * math.sin(theta)) * c.scale)

    tip = point(0)
    rgb = (v, 0.0, 0.0, 1.0)
    for i in range(1, 73):
        end = point(math.tau * i / 72)
        color = (*colorsys.hsv_to_rgb(i / 72, 1.0, v), 1.0)
        c.vertices.extend((center, tip, end))
        c.colors.extend(((v, v, v, 1.0), rgb, color))
        tip, rgb = end, color
    angle = h * math.tau
    tx = x + math.cos(angle) * s * r
    ty = y - math.sin(angle) * s * r
    c.dot(tx, ty, 4.3, "111111")
    c.dot(tx, ty, 3.4, "efefef")
    c.dot(tx, ty, 2.0, ase.hexcode(colorsys.hsv_to_rgb(h, s, v)))
    c.hit(x - r, y - r, 2 * r, 2 * r, "motion_color_drag", "disk", x, y, r)


def draw(c, s):
    p = s.bae
    w, h = c.width, c.height
    c.rect(0, 27, w, h - 27, "2c2c2c")
    row, tag, ch = ink.active(s)
    vals = ch.values()
    swatch = timeline.display_hex(vals).upper()
    hue, sat, val, alpha = hsva(p, vals)
    stroke = p.motion_target == "STROKE"
    gap = (w - 82) * 0.5
    for i, (title, mode) in enumerate((("填充", "FILL"), ("描边", "STROKE"))):
        x = 7 + i * gap
        cmd = ("motion_color", "target", mode)
        if p.motion_target == mode or c.hover == cmd:
            c.rect(x, 33, gap - 3, 23, "414141")
        color = timeline.display_hex(ink.active(s, i == 1)[2].values())
        c.rect(x + 5, 38, 13, 13, color)
        if i:
            c.rect(x + 8, 41, 7, 7, "282828")
        c.label(x + 22, 44, title, ui.TEXT, 10.5, gap - 24)
        c.hit(x, 32, gap - 3, 25, *cmd)
    c.btn(w - 74, 33, 31, 22, "互换", "motion_color", "swap", bg=None)
    c.btn(w - 40, 33, 36, 22, "显隐", "motion_color", "toggle", bg=None)
    wide = h >= 436
    y = 64
    compact = h < 405
    if p.motion_wheel:
        size = min((w - 93) * 0.5, (h - (229 if compact else 305)) * 0.48, 91)
        size = max(36, size)
        wheel(c, 10 + size, y + size, size, hue, sat, max(0.08, val))
        x = 18 + size * 2
        track = w - x - 10
        ph = 2 * size - 49
        if p.motion_grid:
            for iy in range(6):
                for ix in range(8):
                    bg = 0.37 if (iy + ix) % 2 else 0.58
                    col = ui.rgba(swatch)
                    color = ase.hexcode([bg * (1 - alpha) + v * alpha for v in col[:3]])
                    c.rect(x + track * ix / 8, y + ph * iy / 6, track / 8 + 0.5, ph / 6 + 0.5, color)
        else:
            c.rect(x, y, track, ph, swatch)
        c.hit(x, y, track, ph, "color", row.name, tag)
        c.btn(x, y + ph + 3, track, 20, "#" + swatch, "motion_color", "hex", bg=ui.PANEL, size=10.4)
        c.btn(x, y + ph + 25, track * 0.5 - 1, 20, "黑", "motion_color", "set", "000000")
        c.btn(x + track * 0.5 + 1, y + ph + 25, track * 0.5 - 1, 20, "白", "motion_color", "set", "FFFFFF")
        y += size * 2 + 7
    else:
        c.rect(9, y, w * 0.4, 20, swatch)
        c.hit(9, y, w * 0.4, 20, "color", row.name, tag)
        c.btn(12 + w * 0.4, y, w * 0.6 - 22, 20, "#" + swatch, "motion_color", "hex", bg=ui.PANEL)
        y += 29
    length = w - 98
    for i, (txt, part, unit) in enumerate(
        (("色相", hue, "°"), ("饱和度", sat, "%"), ("明度", val, "%"), ("不透明度", alpha, "%"))
    ):
        if p.motion_wheel and compact and i < 2:
            continue
        x = 50
        divisions = 6 if not i else 1
        for n in range(divisions):

            def rgb(ratio):
                data = [hue, sat, val]
                if not i:
                    data = [ratio, 1.0, 1.0]
                elif i == 3:
                    return (ratio, ratio, ratio, 1.0)
                else:
                    data[i] = ratio
                return (*colorsys.hsv_to_rgb(*data), 1.0)

            c.gradient(
                x + n * length / divisions,
                y + 6,
                length / divisions,
                5,
                rgb(n / divisions),
                rgb((n + 1) / divisions),
            )
        px = x + length * part
        c.stroke(px - 2.4, y + 3, 4.8, 11, "ebebeb", 1.0)
        c.label(8, y + 8, txt, ui.DIM, 10, 42)
        c.label(w - 8, y + 8, str(round(part * (360 if not i else 100))) + unit, ui.BLUE, 10, 41, "RIGHT")
        c.hit(x - 4, y - 1, length + 8, 19, "motion_color_drag", i, x, y, length)
        y += 22 if wide else 19
    if stroke and row.name and (data := ink.width(row)):
        name, ctrl = data
        c.label(9, y + 7, "描边宽度", ui.TEXT, 10.5, w - 105)
        timeline.value_field(c, w - 91, y + 7, 82, row, name, ctrl, 0, ctrl.values()[0], "2c2c2c")
        y += 21
    x = 9
    if row.name:
        c.iconbtn(x, y, 23, 21, "UI_EYEDROPPER", "sample_color", row.name, tag, size=15)
        x += 27
    bw = (w - x - 7) / 3
    for i, (t, op) in enumerate(
        (("滑杆" if compact and p.motion_wheel else "色轮", "wheel"), ("网格", "grid"), ("存色", "save"))
    ):
        c.btn(
            x + bw * i,
            y,
            bw - 2,
            21,
            t,
            "motion_color",
            op,
            bg="363636",
            col=ui.BLUE
            if (op == "grid" and p.motion_grid or op == "wheel" and p.motion_wheel)
            else ui.TEXT,
        )
    y += 29
    data = palettes(p)
    pal = data[p.motion_palette % len(data)]
    colors = pal["colors"]
    c.rect(0, y - 3, w, h - y + 3, "232323")
    c.btn(7, y, 20, 20, "‹", "motion_color", "switch", -1, bg=None, size=15)
    c.btn(27, y, w - 54, 20, pal["label"], "motion_color", "rename", bg=None)
    c.btn(w - 27, y, 20, 20, "›", "motion_color", "switch", 1, bg=None, size=15)
    y += 24
    page = min(p.motion_swatch_page, max(0, (len(colors) - 1) // 12))
    step = (w - 16) / 6
    height = min(28, max(12, (h - y - 32) / 2))
    for i, code in enumerate(colors[page * 12 : page * 12 + 12]):
        x = 8 + step * (i % 6)
        top = y + height * (i // 6)
        cmd = ("motion_color", "swatch", page * 12 + i)
        c.rect(x + 1, top + 1, step - 2, height - 2, code[:6])
        if c.hover == cmd or code[:6] == swatch:
            c.stroke(x, top, step, height, "f7f7f7", 0.85)
        c.hit(x, top, step, height, *cmd)
    y += height * 2 + 4
    if page:
        c.btn(8, y, 22, 20, "‹", "motion_color", "page", -1)
    if (page + 1) * 12 < len(colors):
        c.btn(w - 30, y, 22, 20, "›", "motion_color", "page", 1)
    c.btn(31, y, (w - 64) * 0.5, 20, "新建色板", "motion_color", "new", bg=None)
    c.btn(w * 0.5, y, (w - 64) * 0.5, 20, "导入 ASE", "motion_color", "import", bg=None)
    if y + 43 < h:
        c.label(w * 0.5, y + 35, "按住 Alt 单击删除色块", ui.QUIET, 10, w - 20, "CENTER")
