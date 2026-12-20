# SPDX-License-Identifier: GPL-3.0-or-later
"""Layer markers live in source time. Composition markers stay on the ruler."""

import json

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty

from . import animation, materials, model
from .timing import Span, nearest, rate

KEY = "bae_markers"
CUE = "距标记（秒）"
FADE = "重叠进度"
SINCE = "入点后时间"
UNTIL = "出点前时间"
FPS = "图层合成帧率"

COLORS = ("d8d8d8", "ee8073", "f4c572", "93cb87", "86b6e8", "c6a4dd")


def target(scene, uid):
    row = scene.bae.layers.get(uid) if uid else None
    if uid and (not row or not row.obj or row.locked):
        raise ValueError("目标图层已锁定或已移除")
    return row


def read(owner):
    if not owner or not owner.get(KEY):
        return []
    return json.loads(owner[KEY])


def marks(row=None, scene=None):
    active = read(row.obj if row else scene)
    if row:
        for m in active:
            m["time"] = row.origin + m["time"] * row.stretch / 100.0
            m["duration"] = m["duration"] * abs(row.stretch) / 100.0
        active.sort(key=lambda m: m["time"])
    return active


def lookup(scene, uid, key):
    r = target(scene, uid)
    return next((m for m in marks(r, scene) if m["id"] == key), None)


def write(scene, uid, time, comment="", duration=0, color=0, key="", *, replace=True):
    row = target(scene, uid)
    owner = row.obj if row else scene
    items = read(owner)
    local = Span.read(row).source(time) if row else time
    duration = duration * 100.0 / abs(row.stretch) if row else duration
    clash = next((m for m in items if abs(m["time"] - local) < 0.001 and m["id"] != key), None)
    if clash and not replace:
        return None
    if clash and not key:
        return clash["id"]
    key = key or model.unique()
    items = [m for m in items if m["id"] != key and m != clash]
    items.append(dict(id=key, time=local, comment=comment, duration=duration, color=color))
    items.sort(key=lambda m: m["time"])
    owner[KEY] = json.dumps(items, ensure_ascii=False, separators=(",", ":"))
    if row:
        sync(scene, row)
    return key


def remove(scene, uid, key):
    row = target(scene, uid)
    owner = row.obj if row else scene
    owner[KEY] = json.dumps([m for m in read(owner) if m["id"] != key], ensure_ascii=False)
    if row:
        sync(scene, row)


def add(scene):
    rows = model.selection(scene, unlocked=True)
    if not rows:
        if model.selection(scene):
            raise ValueError("请先解锁所选图层")
        return [write(scene, "", scene.frame_current)]
    return [write(scene, r.name, scene.frame_current) for r in rows]


def curve(sock, keys, default, now, extend):
    ch = animation.Channel(sock, "default_value", sock.name)
    ch.disable()
    if not keys:
        sock.default_value = default
        return
    sock.default_value = keys[0][1]
    ch.insert(keys[0][0])
    f = ch.fcurves()[0]
    f.keyframe_points.add(len(keys) - 1)
    f.keyframe_points.foreach_set("co", [v for pair in keys for v in pair])
    for point in f.keyframe_points:
        point.interpolation = "LINEAR"
    f.extrapolation = "LINEAR" if extend else "CONSTANT"
    f.update()
    sock.default_value = f.evaluate(now)
    f.id_data.update_tag()


def sync(scene, row):
    if not row.obj or not row.obj.get("bae_behavior"):
        return
    for mod in row.obj.modifiers:
        if (
            mod.type == "NODES"
            and mod.node_group
            and (mod.node_group.get("bae_layerfx") == "TRIM_PATHS" or mod.node_group.get("bae_time_motion"))
        ):
            from . import trim

            trim.sync(scene, row, mod)
    points = None
    for fx in materials.effects(row.obj):
        kind = fx.get("kind", "")
        if fx.node_tree.get("bae_span_clock"):
            fps = rate(scene)
            signature = repr((row.first, row.end, row.stretch, row.origin, fps))
            if fx.get("bae_curve_key") == signature:
                continue
            for label, edge, sign in ((SINCE, row.first, 1), (UNTIL, row.end, -1)):
                if socket := fx.inputs.get(label):
                    keys = [(edge, 0), (edge + fps, sign)]
                    curve(socket, keys, 0, scene.frame_current_final, True)
            if socket := fx.inputs.get(FPS):
                socket.default_value = fps
            fx["bae_curve_key"] = signature
            continue
        if kind.startswith("MARK_") and (socket := fx.inputs.get(CUE)):
            if points is None:
                times = [m["time"] for m in marks(row)]
                points = cue_points(times, rate(scene))
            keys, default, extend = points, 1.0e6, True
        elif kind in {"BELOW_IN", "BELOW_OUT"} and (socket := fx.inputs.get(FADE)):
            rows = scene.bae.layers
            i = rows.find(row.name) + 1
            below = rows[i] if i < len(rows) else None
            keys, default, extend = [], 1.0, False
            if below and kind == "BELOW_IN" and row.first < below.end:
                keys = [(row.first, 0.0), (below.end, 1.0)]
            if below and kind == "BELOW_OUT" and row.end > below.first:
                keys = [(below.first, 1.0), (row.end, 0.0)]
        else:
            continue
        signature = repr((row.origin, row.stretch, keys))
        if fx.get("bae_curve_key") == signature:
            continue
        curve(socket, keys, default, scene.frame_current_final, extend)
        fx["bae_curve_key"] = signature


def cue_points(times, fps):
    if not times:
        return []
    # A triangular distance function has exact subframe values. It travels
    # through the same NLA retiming as other keyed controls inside a precomp.
    data = [(times[0] - 1, 1 / fps), (times[0], 0.0)]
    for left, right in zip(times, times[1:]):
        data.extend([((left + right) * 0.5, (right - left) * 0.5 / fps), (right, 0.0)])
    return data + [(times[-1] + 1, 1 / fps)]


def refresh(scene):
    for r in scene.bae.layers:
        if r.obj and r.obj.get("bae_behavior"):
            sync(scene, r)


def apply(scene, row, code):
    if not row or not row.obj or row.locked:
        raise ValueError("请选择未锁定的图层")
    from .catalog import BEHAVIOR

    kind = BEHAVIOR[code]
    fx = materials.add(row.obj, kind)
    fx["bae_preset"] = code
    if kind.startswith(("MARK_", "BELOW_")) or fx.node_tree.get("bae_span_clock"):
        row.obj["bae_behavior"] = True
        sync(scene, row)
    return fx


def paint(c, tr, y, row=None, scene=None):
    items = marks(row, scene)
    uid = row.name if row else ""
    lo = max(tr.left, tr.x(row.first)) if row else tr.left
    hi = min(tr.right, tr.x(row.end)) if row else tr.right
    for i, m in enumerate(items):
        x = tr.x(m["time"])
        if not lo <= x < hi:
            continue
        tag = ("mark", uid, m["id"])
        shade = COLORS[m["color"] % len(COLORS)] if c.hover != tag else "ffffff"
        end = min(hi, tr.x(m["time"] + m["duration"]))
        left = max(tr.left, x - 4)
        right = min(tr.right, x + 4)
        if end > x + 2:
            c.rect(x, y + 1, end - x, 2, "282828")
            c.rect(x, y + 1, end - x, 1, shade)
            c.rect(end - 1, y, 1, 6, shade)
        if m["comment"]:
            next_x = tr.x(items[i + 1]["time"]) - 4 if i + 1 < len(items) else hi
            width = min(hi, next_x, x + 12 + len(m["comment"]) * 9) - x - 4
            if width > 10:
                c.rect(x + 4, y, width, 11, "292929df")
                c.label(x + 6, y + 5.6, m["comment"], shade, 9, width - 3)
        c.polygon(((left, y), (right, y), (right, y + 6), (x, y + 11), (left, y + 6)), "303030")
        c.polygon(
            (
                (left + 0.6, y + 0.7),
                (right - 0.6, y + 0.7),
                (right - 0.6, y + 5.5),
                (x, y + 9.6),
                (left + 0.6, y + 5.5),
            ),
            shade,
        )
        c.hit(left, y, right - left, 12, *tag)


class BAE_OT_marker(bpy.types.Operator):
    bl_idname = "bae.marker"
    bl_label = "时间标记"
    bl_options = {"UNDO", "INTERNAL"}
    uid: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    key: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    comment: StringProperty(name="注释", options={"SKIP_SAVE"})
    frame: IntProperty(name="所在帧", options={"SKIP_SAVE"})
    duration: IntProperty(name="持续帧数", min=0, options={"SKIP_SAVE"})
    color: EnumProperty(
        name="标签",
        items=[
            (str(i), name, "") for i, name in enumerate(("灰色", "红色", "橙色", "绿色", "蓝色", "紫色"))
        ],
        options={"SKIP_SAVE"},
    )
    delete: BoolProperty(name="删除此标记", options={"SKIP_SAVE"})

    def invoke(self, ctx, event):
        s = ctx.scene
        m = lookup(s, self.uid, self.key) if self.key else None
        self.frame = nearest(m["time"]) if m else s.frame_current
        if m:
            self.comment = m["comment"]
            self.duration = nearest(m["duration"])
            self.color = str(m["color"])
        return ctx.window_manager.invoke_props_dialog(
            self, width=315, title="图层标记" if self.uid else "合成标记"
        )

    def draw(self, ctx):
        self.layout.prop(self, "comment")
        self.layout.prop(self, "frame")
        self.layout.prop(self, "duration")
        self.layout.prop(self, "color")
        if self.key:
            self.layout.prop(self, "delete")

    def execute(self, ctx):
        try:
            if self.key and self.delete:
                remove(ctx.scene, self.uid, self.key)
            else:
                key = write(
                    ctx.scene,
                    self.uid,
                    self.frame,
                    self.comment,
                    self.duration,
                    int(self.color),
                    self.key,
                    replace=False,
                )
                if not key:
                    self.report({"WARNING"}, "同一帧已有标记")
                    return {"CANCELLED"}
        except ValueError as e:
            self.report({"WARNING"}, str(e))
            return {"CANCELLED"}
        from .dialogs import finish

        finish(ctx, sync=False)
        return {"FINISHED"}
