# SPDX-License-Identifier: GPL-3.0-or-later
"""Save named easing curves with the composition and transfer timing between properties."""

import bpy
from bpy.props import IntProperty, StringProperty

from . import animation, dialogs, keys, motion, workspace
from . import canvas as ui


def read_segment(a, b):
    length = b.co.x - a.co.x
    delta = b.co.y - a.co.y
    if length <= animation.EPSILON or a.interpolation == "CONSTANT":
        return None
    if a.interpolation == "LINEAR":
        return (0.0, 0.0, 0.0, 0.0)
    if a.interpolation != "BEZIER":
        return None

    def percent(n):
        return min(100.0, max(0.0, n * 100 / length))

    incoming = percent(b.co.x - b.handle_left.x)
    outgoing = percent(a.handle_right.x - a.co.x)
    if abs(delta) < 1e-8:
        return incoming, outgoing, 0.0, 0.0
    return incoming, outgoing, (a.handle_right.y - a.co.y) / delta, (b.co.y - b.handle_left.y) / delta


def pick(s):
    """Prefer two selected endpoints and a changing axis, e.g. Y on a vertical move."""
    p = s.bae
    best, score = None, (-1, -1, -1)
    for (uid, tag), times in sorted(keys.grouped(ui.key_selection).items()):
        r = p.layers.get(uid)
        if not r or r.locked or not r.obj:
            continue
        ch = animation.resolve(r, tag)
        if not ch:
            continue
        for fc in ch.fcurves():
            points = list(fc.keyframe_points)
            for a, b in zip(points, points[1:]):
                left = round(a.co.x, 4) in times
                right = round(b.co.x, 4) in times
                if not (left or right):
                    continue
                priority = (int(left) + int(right), int(abs(b.co.y - a.co.y) > 1e-8), int(left))
                if priority > score and (curve := read_segment(a, b)) is not None:
                    best, score = curve, priority
    if best is None:
        raise ValueError("请选择一段线性或贝塞尔关键帧")
    p.ease_in, p.ease_out = best[:2]
    p.ease_heights = best[2:]
    ui.status["text"] = "已吸取缓动，选择其他关键帧即可应用"


def store(p, name, index=-1):
    name = name.strip()
    if not name:
        raise ValueError("请输入预设名称")
    if any(i != index and item.name == name for i, item in enumerate(p.motion_eases)):
        raise ValueError("该名称已存在")
    if index >= 0:
        p.motion_eases[index].name = name
        return
    item = p.motion_eases.add()
    item.name = name
    item.influence = p.ease_in, p.ease_out
    item.heights = p.ease_heights
    p.motion_eases.move(len(p.motion_eases) - 1, 0)
    p.motion_ease_page = 0


def action(ctx, op, index=-1):
    s = ctx.scene
    p = s.bae
    if op in {"new", "rename"}:
        bpy.ops.bae.motion_ease("INVOKE_DEFAULT", index=index)
        return False
    if op == "page":
        p.motion_ease_page = index
        return False
    if op == "pick":
        pick(s)
    elif op == "flat":
        p.ease_heights = (0.0, 0.0)
    elif op == "remove":
        p.motion_eases.remove(index)
    elif op in {"load", "apply"}:
        item = p.motion_eases[index]
        p.ease_in, p.ease_out = item.influence
        p.ease_heights = item.heights
        if op == "apply":
            motion.shape_keys(s, "user")
            dialogs.finish(ctx, sync=False)
        else:
            p.motion_page = "HOME"
    return True


class BAE_OT_motion_ease(bpy.types.Operator):
    bl_idname = "bae.motion_ease"
    bl_label = "缓动预设"
    bl_options = {"UNDO", "INTERNAL"}
    index: IntProperty(default=-1, options={"SKIP_SAVE", "HIDDEN"})
    label: StringProperty(name="名称", options={"SKIP_SAVE"}, maxlen=64)

    def invoke(self, ctx, event):
        items = ctx.scene.bae.motion_eases
        if self.index >= 0:
            self.label = items[self.index].name
        else:
            number = len(items) + 1
            while f"缓动 {number}" in items:
                number += 1
            self.label = f"缓动 {number}"
        return ctx.window_manager.invoke_props_dialog(
            self, width=286, title="重命名缓动预设" if self.index >= 0 else "保存缓动预设"
        )

    def execute(self, ctx):
        try:
            store(ctx.scene.bae, self.label, self.index)
        except ValueError as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}
        workspace.redraw(ctx)
        return {"FINISHED"}


def draw(c, p):
    w, h = c.width, c.height
    c.rect(0, 27, w, h - 27, "292929")
    c.btn(7, 31, 54, 21, "‹ 返回", "motion_page", "HOME", bg=None, col=ui.DIM)
    c.label(w - 12, 42, "缓动预设", ui.TEXT, 11, w - 72, "RIGHT")
    side = min(92, max(67, (h - 195) * 0.48), max(67, w * 0.37))
    motion.graph(
        c, 11, 58, side, side, "user", (p.ease_out * 0.01, p.ease_in * 0.01), heights=p.ease_heights
    )
    from . import timeline, toolbar

    x = side + 18
    for label, y, tag in (("缓入", 67, "ease_in"), ("缓出", 87, "ease_out")):
        c.label(x, y, label, ui.TEXT, 10.5, w - x - 4)
        timeline.value_field(
            c,
            x + 22,
            y,
            min(61, w - x - 30),
            toolbar.OPTIONS,
            tag,
            toolbar.setting(p, tag),
            0,
            getattr(p, tag),
            "292929",
        )
    c.btn(x, 58 + side - 21, w - x - 9, 21, "水平手柄", "motion_ease", "flat", bg=None, col=ui.DIM)
    y = side + 67
    for j, (title, cmd) in enumerate(
        (
            ("吸取缓动", ("motion_ease", "pick")),
            ("保存当前", ("motion_ease", "new")),
            ("自动贝塞尔", ("curve", "auto")),
            ("应用缓动", ("curve", "user")),
        )
    ):
        dx = (w - 14) * 0.5
        c.btn(
            8 + (j % 2) * dx, y + j // 2 * 25, dx - 2, 23, title, *cmd, col=ui.BLUE if j == 3 else ui.TEXT
        )
    y += 59
    c.rect(0, y, w, 1, ui.BORDER)
    rows = max(1, int((h - y - 32) // 37))
    count = len(p.motion_eases)
    last = max(0, (count - 1) // rows)
    page = min(last, p.motion_ease_page)
    y += 4
    if not count:
        c.label(w * 0.5, y + 18, "这里的预设随合成保存", ui.QUIET, 10.2, w - 16, "CENTER")
    for i in range(page * rows, min(count, (page + 1) * rows)):
        item = p.motion_eases[i]
        cmd = ("motion_ease", "load", i)
        c.rect(6, y, w - 12, 35, ui.HOVER if c.hover == cmd else "303030")
        motion.graph(
            c,
            10,
            y + 4,
            28,
            27,
            "user",
            (item.influence[1] * 0.01, item.influence[0] * 0.01),
            heights=item.heights,
            interactive=False,
        )
        c.label(45, y + 10, item.name, ui.TEXT, 10.5, w - 104)
        c.label(45, y + 24, f"{item.influence[0]:.0f}%   {item.influence[1]:.0f}%", ui.DIM, 9.5, w - 99)
        c.hit(7, y, w - 101, 35, *cmd)
        c.btn(w - 94, y + 5, 35, 25, "应用", "motion_ease", "apply", i, bg=None, col=ui.BLUE)
        c.btn(w - 59, y + 5, 32, 25, "改名", "motion_ease", "rename", i, bg=None, col=ui.DIM)
        c.btn(w - 27, y + 5, 20, 25, "×", "motion_ease", "remove", i, bg=None)
        y += 37
    if last:
        c.btn(7, h - 25, 43, 22, "上页", "motion_ease", "page", max(0, page - 1), bg=None)
        c.label(w * 0.5, h - 14, f"{page + 1} / {last + 1}", ui.DIM, 10, 64, "CENTER")
        c.btn(w - 50, h - 25, 43, 22, "下页", "motion_ease", "page", min(page + 1, last), bg=None)
