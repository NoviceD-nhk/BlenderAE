# SPDX-License-Identifier: GPL-3.0-or-later
"""Drag transactions for the timeline graph. Handles are real Blender handles."""

from math import hypot

from . import animation, graph, keys, markers
from . import canvas as ui
from .timing import nearest, rate


def closest(candidates, v, distance):
    v0 = min(candidates, key=lambda x: abs(x - v), default=None)
    return v0 if v0 is not None and abs(v0 - v) < distance else None


def detail(scene, uid, tag):
    row = scene.bae.layers.get(uid)
    return animation.resolve(row, tag) if row and row.obj and not row.locked else None


def time_edges(scene, selection):
    times = {scene.frame_current + scene.frame_subframe, scene.frame_start, scene.frame_end}
    if scene.use_preview_range:
        times.update((scene.frame_preview_start, scene.frame_preview_end))
    times.update(m["time"] for m in markers.marks(scene=scene))
    for (uid, tag), chosen in keys.grouped(selection).items():
        row = scene.bae.layers.get(uid)
        if not row or not row.obj:
            continue
        times.update((row.first, row.end - 1))
        times.update(m["time"] for m in markers.marks(row))
        ch = animation.resolve(row, tag)
        if ch:
            times.update(set(ch.times()) - chosen)
    return times


def key_index(fc, time):
    return next((i for i, pt in enumerate(fc.keyframe_points) if abs(pt.co.x - time) < 0.0001), None)


def set_handle(points, idx, side, length, slope):
    pt = points[idx]
    segment = points[idx - 1] if side < 0 else pt
    if segment.interpolation != "BEZIER":
        if side < 0:
            segment.handle_right_type = "VECTOR"
        else:
            points[idx + 1].handle_left_type = "VECTOR"
        segment.interpolation = "BEZIER"
    # Avoid changing the opposite handle when editing a linked native key.
    other = "handle_right" if side < 0 else "handle_left"
    if getattr(pt, other + "_type") == "ALIGNED":
        setattr(pt, other + "_type", "FREE")
    name = "handle_left" if side < 0 else "handle_right"
    setattr(pt, name + "_type", "FREE")
    dx = side * length
    setattr(pt, name, (pt.co.x + dx, pt.co.y + dx * slope))


def tangent_edit(curves, axis, at, side, duration, value, speed, factor):
    # A spatial speed is the length of a vector. Preserve the direction of the
    # previous velocity; at a stationary point use the next chord direction.
    work = []
    for fc in curves:
        if axis != -1 and fc.array_index != axis:
            continue
        i = key_index(fc, at)
        pts = fc.keyframe_points
        if i is None or not 0 <= i + side < len(pts):
            continue
        pt = pts[i]
        adj = pts[i + side]
        span = abs(adj.co.x - pt.co.x)
        old = pt.handle_left if side < 0 else pt.handle_right
        segment = adj if side < 0 else pt
        initial = abs(old.x - pt.co.x) if segment.interpolation == "BEZIER" else span / 3
        length = max(0.001 * span, min(0.999 * span, initial if duration is None else duration))
        work.append(
            (
                fc,
                i,
                length,
                span,
                graph.velocity(pt, adj, side),
                (adj.co.y - pt.co.y) / (adj.co.x - pt.co.x),
            )
        )
    if not work:
        return None
    if axis == -1:
        direction = [v[4] for v in work]
        if hypot(*direction) < 1e-8:
            direction = [v[5] for v in work]
        norm = hypot(*direction)
        if norm < 1.0e-8:
            return None
        slopes = [max(0.0, value) / factor * delta / norm for delta in direction]
    elif speed:
        slopes = [value / factor]
    else:
        curve, index, length = work[0][:3]
        slopes = [(value / factor - curve.keyframe_points[index].co.y) / (side * length)]
    for (fc, index, length, span, _, _), slope in zip(work, slopes):
        set_handle(fc.keyframe_points, index, side, length, slope)
    return work[0][2] / work[0][3]


class Edit:
    def __init__(self, scene, c, cmd, alt):
        self.kind, self.uid, self.tag, self.time, self.axis, self.side, self.speed = cmd
        self.v = c.graph
        self.tr = c.track
        self.selection = set(ui.key_selection)
        self.edges = time_edges(scene, self.selection)
        self.retime = keys.Retime(scene, self.selection)
        self.alt = alt
        self.did_edit = False
        ch = detail(scene, self.uid, self.tag)
        self.unit = ch.unit
        self.factor = ch.factor * (rate(scene) if self.speed else 1)
        self.initial = 0.0
        self.snap_values = set()
        for uid, tag, axis, speed, unit, points in c.graph_curves:
            if speed != self.speed:
                continue
            for t, value, side in points:
                if (uid, tag, axis, t, side) == (self.uid, self.tag, self.axis, self.time, self.side) or (
                    self.kind == "graph_handle"
                    and not side
                    and (uid, tag, axis, t) == (self.uid, self.tag, self.axis, self.time)
                ):
                    self.initial = value
                elif (uid, tag, t) not in self.selection:
                    self.snap_values.add(value)
        self.before = {}
        self.targets = {}
        for (uid, tag), times in keys.grouped(self.selection).items():
            prop = detail(scene, uid, tag)
            if not prop:
                continue
            # Snapshot values and both handles, never pointers into a mutable action.
            self.before[uid, tag] = {
                fc.array_index: {
                    pt.t: pt for pt in (keys.Point.read(fc.array_index, key) for key in fc.keyframe_points)
                }
                for fc in prop.fcurves()
            }
            if prop.unit == self.unit and ((uid, tag) == (self.uid, self.tag) or tag == self.tag):
                self.targets[uid, tag] = times
        ui.drag["fixed_graph"] = self.v

    def restore(self, scene):
        if not self.did_edit:
            return
        if self.retime.moved:
            self.retime.apply(scene)
        for (uid, tag), axes in self.before.items():
            ch = detail(scene, uid, tag)
            if not ch:
                continue
            for fc in ch.fcurves():
                originals = axes.get(fc.array_index, {})
                for pt in fc.keyframe_points:
                    if old := originals.get(round(pt.co.x, 4)):
                        old.write(pt, old.t, 1.0, 1.0, old)
                fc.update()
            ch.owner.update_tag()
        keys.highlight(scene, self.selection, sync=False)

    def move(self, scene, event, dx, dy):
        from .timeline import num

        handle = self.kind == "graph_handle"
        lines = []
        if event.shift:
            if abs(dx) > abs(dy):
                dy = 0
            else:
                dx = 0
        snap = scene.bae.snapping != event.ctrl
        dt = dx / self.tr.px
        dv = -dy / self.v.pixels
        value = self.initial + dv
        if self.speed and self.axis < 0:
            value = max(0.0, value)
            dv = value - self.initial
        if handle:
            ch = detail(scene, self.uid, self.tag)
            if not ch:
                return
            animation.isolate(ch.owner)
            curves = ch.fcurves()
            start = next(
                (
                    self.before[self.uid, self.tag][fc.array_index][self.time]
                    for fc in curves
                    if (self.axis < 0 or fc.array_index == self.axis)
                    and self.time in self.before[self.uid, self.tag][fc.array_index]
                ),
                None,
            )
            if not start:
                return
            initial = start.left if self.side < 0 else start.right
            duration = (initial[0] + dt) * self.side
            if not self.speed:
                value = initial[1] * self.factor + start.value * self.factor + dv
            elif self.axis < 0:
                value = max(0.0, value)
            if snap:
                match = closest([0.0, self.initial], value, 5 / self.v.pixels)
                if match is not None:
                    lines.append(("y", match))
                    value = match
            influence = tangent_edit(
                curves, self.axis, self.time, self.side, duration, value, self.speed, self.factor
            )
            if influence is None:
                return
            for f in curves:
                f.update()
            ch.owner.update_tag()
            text = f"影响 {100 * influence:.1f}%"
        else:
            delta = nearest(dt)
            if snap and dx:
                target = closest(self.edges, self.time + dt, 6 / self.tr.px)
                if target is not None:
                    delta = target - self.time
                    lines.append(("x", target))
            if snap and dy:
                match = closest(self.snap_values | {0.0}, value, 5 / self.v.pixels)
                if match is not None:
                    lines.append(("y", match))
                    value = match
                    dv = match - self.initial
            if not self.retime.drag(scene, self.time, delta, scale=self.alt or event.alt):
                return
            now = self.retime.times[self.uid, self.tag][self.time]
            if self.speed and (dv or self.did_edit):
                ch = detail(scene, self.uid, self.tag)
                curves = ch.fcurves()
                for side in (self.side,) if self.side else (-1, 1):
                    tangent_edit(curves, self.axis, now, side, None, value, True, self.factor)
                for f in curves:
                    f.update()
                ch.owner.update_tag()
            elif not self.speed:
                for (uid, tag), times in self.targets.items():
                    ch = detail(scene, uid, tag)
                    for fc in ch.fcurves(self.axis):
                        records = self.before[uid, tag][fc.array_index]
                        moved = {self.retime.times[uid, tag][t]: records[t] for t in times if t in records}
                        for pt in fc.keyframe_points:
                            start = moved.get(round(pt.co.x, 4))
                            if not start:
                                continue
                            shown = max(ch.lower, min(ch.upper, start.value * ch.factor + dv))
                            raw = shown / ch.factor
                            if ch.integer or ch.boolean:
                                raw = round(raw)
                            if ch.boolean:
                                raw = float(bool(raw))
                            pt.co.y = raw
                            pt.handle_left.y = raw + start.left[1]
                            pt.handle_right.y = raw + start.right[1]
                            if (uid, tag, start.t) == (self.uid, self.tag, self.time):
                                value = raw * ch.factor
                        fc.update()
                    ch.owner.update_tag()
            text = f"{num(now)} 帧"
        self.did_edit = True
        ui.drag["graph_snap"] = lines
        ui.drag["graph_note"] = text + "    " + num(value, 3) + self.unit + ("/秒" if self.speed else "")
        scene.frame_set(scene.frame_current, subframe=scene.frame_subframe)
