# SPDX-License-Identifier: GPL-3.0-or-later
"""Timeline key selection, timing and a Blender-independent clipboard.

Copy plain values so a paste never depends on pointers into a mutable action.
Coordinates in the selection are (layer uid, property tag, frame). Axis
membership stays on the individual native curves even for a combined diamond.
"""

from collections import defaultdict
from dataclasses import dataclass
from struct import Struct

from . import animation, materials, model
from . import canvas as ui
from .timing import rate

_FLOAT = Struct("f")

clipboard = None


def quantized(t):
    # Blender stores key times as floats. Match Channel.times after a drag.
    return round(_FLOAT.unpack(_FLOAT.pack(t))[0], 4)


def highlight(scene, keys, target=None, *, sync=True):
    selection = ui.key_selection
    selection.clear()
    selection.update(keys)
    selection.target = target
    if not sync:
        return
    ids = {uid for uid, tag, t in keys}
    if target:
        ids.add(target[0])
    if not ids:
        return
    p = scene.bae
    for r in p.layers:
        r.selected = r.name in ids and not r.locked
    if p.focus not in ids:
        p.focus = next((r.name for r in p.layers if r.selected), "")
    model.sync_view(scene)


def property_click(scene, uid, tag, shift):
    row = scene.bae.layers[uid]
    if row.locked:
        return
    ch = animation.resolve(row, tag)
    if not ch or not ch.keyable:
        return
    keys = {(uid, tag, k) for k in ch.times()}
    if shift:
        existing = set(ui.key_selection)
        keys = existing - keys if keys and keys <= existing else existing | keys
    highlight(scene, keys, None if shift else (uid, tag))


def marquee(scene, canvas, origin, xy, initial):
    x1, x2 = sorted((origin[0], xy[0]))
    y1, y2 = sorted((origin[1], xy[1]))
    ui.drag["marquee"] = (x1, y1, x2, y2)
    hits = set()
    for l, t, r, b, cmd in canvas.hits:
        if cmd[0] not in {"key", "graph_key"}:
            continue
        if x1 <= (l + r) * 0.5 <= x2 and y1 <= (t + b) * 0.5 <= y2:
            row = scene.bae.layers.get(cmd[1])
            if row and not row.locked:
                hits.add(tuple(cmd[1:4]))
    highlight(scene, hits ^ initial, sync=False)


def adjacent(scene, mode):
    old = set(ui.key_selection)
    if mode != "equal" and len(old) != 1:
        raise ValueError("请先选中一个关键帧")
    keys = set()
    for uid, tag, t in old:
        r = scene.bae.layers.get(uid)
        if not r or r.locked:
            continue
        ch = animation.resolve(r, tag)
        if not ch:
            continue

        def signature(k):
            return tuple((fc.array_index, round(pt.co.y, 5)) for fc, pt in ch.keys_at(k))

        for k in ch.times():
            if (
                (mode == "previous" and k < t)
                or (mode == "following" and k > t)
                or (mode == "equal" and signature(k) == signature(t))
            ):
                keys.add((uid, tag, k))
    highlight(scene, keys)


def grouped(keys):
    by = defaultdict(set)
    for uid, tag, time in keys:
        by[uid, tag].add(time)
    return by


class Retime:
    """Move a selection as one unit without overwriting unrelated keys."""

    def __init__(self, scene, keys):
        self.frames = {}
        self.times = {}
        for (uid, tag), selected in grouped(keys).items():
            row = scene.bae.layers.get(uid)
            if not row or not row.obj or row.locked:
                continue
            ch = animation.resolve(row, tag)
            if not ch:
                continue
            times = selected.intersection(ch.times())
            if not times:
                continue
            self.times[uid, tag] = {k: k for k in times}
            for fc in ch.fcurves():
                for pt in fc.keyframe_points:
                    k = round(pt.co.x, 4)
                    if k in times:
                        self.frames[uid, tag, fc.array_index, k] = (
                            pt.handle_left.x - pt.co.x,
                            pt.handle_right.x - pt.co.x,
                        )
        all_times = {t for times in self.times.values() for t in times}
        self.first = min(all_times, default=0)
        self.last = max(all_times, default=0)
        self.count = len(all_times)
        self.moved = False

    def apply(self, scene, delta=0, scale=1.0, pivot=0):
        if scale <= 0 or not self.count:
            return False
        # Validate all layers before changing any curve.
        plans = []
        for (uid, tag), previous in self.times.items():
            row = scene.bae.layers.get(uid)
            if not row or row.locked or not row.obj:
                return False
            ch = animation.resolve(row, tag)
            if not ch:
                return False
            target = {k: quantized(pivot + (k - pivot) * scale + delta) for k in previous}
            old = set(previous.values())
            if not old <= set(ch.times()):
                return False
            fixed = set(ch.times()) - old
            merged = sorted(fixed.union(target.values()))
            if len(merged) != len(fixed) + len(previous) or any(
                b - a < 0.0001 for a, b in zip(merged, merged[1:])
            ):
                return False
            plans.append((uid, tag, ch, {v: k for k, v in previous.items()}, target))
        selection = set()
        for uid, tag, ch, back, target in plans:
            animation.isolate(ch.owner)
            for fc in ch.fcurves():
                for point in fc.keyframe_points:
                    source = back.get(round(point.co.x, 4))
                    if source is None:
                        continue
                    left, right = self.frames[uid, tag, fc.array_index, source]
                    t = target[source]
                    point.co.x = t
                    point.handle_left.x = t + scale * left
                    point.handle_right.x = t + scale * right
                fc.update()
            ch.owner.update_tag()
            self.times[uid, tag] = target
            selection.update((uid, tag, t) for t in target.values())
        self.moved = bool(delta or scale != 1.0)
        highlight(scene, selection, sync=False)
        return True

    def drag(self, scene, frame, delta, *, scale=False, snap=False):
        if snap:
            delta = scene.frame_current + scene.frame_subframe - frame
        if scale and self.count >= 3 and frame in (self.first, self.last):
            fixed = self.first if frame == self.last else self.last
            return self.apply(scene, scale=(frame + delta - fixed) / (frame - fixed), pivot=fixed)
        return self.apply(scene, delta)


@dataclass
class Point:
    axis: int
    t: float
    value: float
    left: tuple
    right: tuple
    interpol: str
    easing: str
    extra: tuple

    @classmethod
    def read(cls, index, pt):
        x, y = pt.co

        def handle(h, kind):
            return h.x - x, h.y - y, kind

        return cls(
            index,
            round(x, 4),
            y,
            handle(pt.handle_left, pt.handle_left_type),
            handle(pt.handle_right, pt.handle_right_type),
            pt.interpolation,
            pt.easing,
            (pt.amplitude, pt.back, pt.period, pt.type),
        )

    def write(self, pt, time, scale, value_scale, segment):
        pt.co = (time, self.value * value_scale)
        pt.interpolation = segment.interpol
        pt.amplitude, pt.back, pt.period, pt.type = segment.extra[:3] + (self.extra[3],)
        pt.easing = segment.easing
        if scale < 0:
            pt.easing = {"EASE_IN": "EASE_OUT", "EASE_OUT": "EASE_IN"}.get(pt.easing, pt.easing)
        left, right = (self.left, self.right) if scale > 0 else (self.right, self.left)
        pt.handle_left_type = pt.handle_right_type = "FREE"
        pt.handle_left = (time + left[0] * scale, pt.co.y + left[1] * value_scale)
        pt.handle_right = (time + right[0] * scale, pt.co.y + right[1] * value_scale)
        pt.handle_left_type, pt.handle_right_type = left[2], right[2]


def identify(row, tag):
    """Effects on two layers have distinct IDs. Address repeated effects by ordinal."""
    if not tag.startswith("fx:"):
        return
    _, identifier, port = tag.split(":", 2)
    counts = defaultdict(int)
    for n in materials.effects(row.obj):
        kind = n["kind"]
        if n["bae_fx"] == identifier:
            return kind, counts[kind], port
        counts[kind] += 1


def destination(row, group, target):
    if target:
        return target
    if not group.effect:
        return group.tag
    kind, index, port = group.effect
    options = [n for n in materials.effects(row.obj) if n["kind"] == kind]
    if index >= len(options):
        return group.tag
    if port == "weight":
        from . import fx_mix

        fx_mix.prepare(options[index])
        materials.rewire(row.obj, materials.effects(row.obj))
    return f"fx:{options[index]['bae_fx']}:{port}"


def signature(channel):
    return (len(channel.indices), channel.is_color, channel.boolean, tuple(channel.choices))


@dataclass
class Group:
    tag: str
    label: str
    sig: tuple
    effect: tuple
    factor: float
    points: list


def snapshot(scene):
    layers = {}
    times = []
    for (uid, tag), selected in grouped(ui.key_selection).items():
        row = scene.bae.layers.get(uid)
        if not row or not row.obj or row.locked:
            continue
        ch = animation.resolve(row, tag)
        if not ch:
            continue
        points = [
            Point.read(ch.indices.index(fc.array_index), pt)
            for fc in ch.fcurves()
            for pt in fc.keyframe_points
            if round(pt.co.x, 4) in selected
        ]
        if points:
            group = Group(tag, ch.label, signature(ch), identify(row, tag), ch.factor, points)
            layers.setdefault(uid, []).append(group)
            times.extend(p.t for p in points)
    if not times:
        raise ValueError("请选择要复制的关键帧")
    records = [(r.name, layers[r.name]) for r in scene.bae.layers if r.name in layers]
    return (records, rate(scene), min(times), max(times)), len(times)


def copy(scene):
    global clipboard
    data, count = snapshot(scene)
    from . import fx_clip, layer_clip

    layer_clip.clear()
    fx_clip.clear()
    clipboard = data
    return count


def matching_rows(scene, records):
    selected = model.selection(scene, unlocked=True)
    if not selected:
        selected = [scene.bae.layers.get(uid) for uid, _ in records]
        if any(not r or r.locked for r in selected):
            raise ValueError("请先选择接收关键帧的图层")
    if len(records) == 1:
        return [(row, records[0][1]) for row in selected]
    if len(records) != len(selected):
        raise ValueError(f"请按顺序选择 {len(records)} 个目标图层")
    return [(row, groups) for row, (_, groups) in zip(selected, records)]


def paste(scene, reverse=False, *, source=None):
    if not (source or clipboard):
        raise ValueError("请先复制关键帧")
    records, fps, first, last = source or clipboard
    target = None if source else ui.key_selection.target
    anchor = last if reverse else first
    ratio = rate(scene) / fps * (-1 if reverse else 1)
    now = scene.frame_current + scene.frame_subframe
    selection = set()
    plan = []
    destinations = (
        [(scene.bae.layers[uid], groups) for uid, groups in records]
        if source
        else matching_rows(scene, records)
    )
    for row, groups in destinations:
        for group in groups:
            override = target[1] if target and target[0] == row.name and len(groups) == 1 else None
            tag = destination(row, group, override)
            ch = animation.resolve(row, tag)
            if not ch or not ch.keyable or signature(ch) != group.sig:
                raise ValueError(f"「{row.title}」没有与「{group.label}」匹配的属性")
            if ch.drivers():
                raise ValueError(f"「{ch.label}」正在被驱动")
            if not override and tag == "T" and group.label != ch.label:
                raise ValueError(f"请选择与「{group.label}」匹配的属性")
            if group.effect and not override and group.label != ch.label:
                raise ValueError("目标效果已经修改，请先选择对应属性")
            plan.append((row, tag, ch, group))

    for row, tag, ch, group in plan:
        animation.isolate(ch.owner)
        by_axis = defaultdict(list)
        for pt in group.points:
            by_axis[ch.indices[pt.axis]].append(pt)
        for index, points in by_axis.items():
            if not ch.fcurves(index):
                ch.insert(quantized(now + (points[0].t - anchor) * ratio), index)
            curves = ch.fcurves(index)
            if not curves:
                raise ValueError(f"无法写入「{ch.label}」")
            fc = curves[0]
            # Grow the collection once. Adding a point can invalidate every
            # previously retrieved RNA pointer in this F-curve.
            existing = {round(pt.co.x, 4): i for i, pt in enumerate(fc.keyframe_points)}
            new = []
            for j, point in enumerate(points):
                time = quantized(now + (point.t - anchor) * ratio)
                segment = points[j - 1] if reverse and j > 0 else point
                offset = existing.get(time)
                if offset is None:
                    offset = len(fc.keyframe_points) + len(new)
                    new.append((offset, time, point, segment))
                else:
                    point.write(fc.keyframe_points[offset], time, ratio, group.factor / ch.factor, segment)
                selection.add((row.name, tag, time))
            if new:
                fc.keyframe_points.add(len(new))
                for offset, time, point, segment in new:
                    point.write(fc.keyframe_points[offset], time, ratio, group.factor / ch.factor, segment)
            fc.update()
        ch.owner.update_tag()
        branch = (
            "I"
            if tag.startswith("pin:")
            else "V"
            if tag.startswith("mask:")
            else tag
            if len(tag) == 1
            else "E"
        )
        if branch not in row.expanded and "U" not in row.expanded:
            row.expanded += branch
        if branch == "E":
            from . import property_groups as groups

            groups.reveal(row, groups.item_id(tag))
    highlight(scene, selection)
    return len(selection)


def key_nudge(scene, amount):
    shift = Retime(scene, ui.key_selection)
    if not shift.apply(scene, amount):
        raise ValueError("目标时间已有关键帧")


def jump_visible(scene, direction):
    from . import markers, timeline

    times = {
        float(scene.frame_preview_start if scene.use_preview_range else scene.frame_start),
        float(scene.frame_preview_end if scene.use_preview_range else scene.frame_end),
    }
    times.update(m["time"] for m in markers.marks(scene=scene))
    query = scene.bae.layer_filter.casefold()
    for r in scene.bae.layers:
        if (
            query
            and query
            not in (r.title + " " + model.LABELS.get(r.kind, model.LABELS["OBJECT"])[0]).casefold()
        ):
            continue
        times.update(m["time"] for m in markers.marks(r) if r.first <= m["time"] < r.end)
        for tag, ch in timeline.property_rows(r):
            times.update(ch.times())
    now = scene.frame_current + scene.frame_subframe
    options = [k for k in times if (k - now) * direction > animation.EPSILON]
    if options:
        t = min(options, key=lambda k: abs(k - now))
        scene.frame_set(int(t // 1), subframe=t % 1)


def ease(scene, mode):
    """Zero speed on eased sides, with a third of the adjacent duration."""
    for uid, tag, time in sorted(ui.key_selection):
        r = scene.bae.layers.get(uid)
        if not r or r.locked:
            continue
        ch = animation.resolve(r, tag)
        if not ch or ch.boolean or ch.choices:
            continue
        animation.isolate(ch.owner)
        for fc, pt in ch.keys_at(time):
            index = next(i for i, p in enumerate(fc.keyframe_points) if p == pt)
            points = fc.keyframe_points
            x, y = pt.co
            if mode != "ease_out" and index > 0:
                other = points[index - 1]
                if other.interpolation == "LINEAR":
                    other.handle_right_type = "VECTOR"
                other.interpolation = "BEZIER"
                pt.handle_left_type = "FREE"
                pt.handle_left = (x - (x - other.co.x) / 3, y)
            if mode != "ease_in":
                if index + 1 < len(points):
                    other = points[index + 1]
                    if pt.interpolation == "LINEAR":
                        other.handle_left_type = "VECTOR"
                    pt.handle_right_type = "FREE"
                    pt.handle_right = (x + (other.co.x - x) / 3, y)
                pt.interpolation = "BEZIER"
            fc.update()
        ch.owner.update_tag()


def style(channel):
    """Incoming and outgoing interpolation live on different Blender keys."""
    result = {}
    for curve in channel.fcurves():
        prev = None
        for pt in curve.keyframe_points:
            t = round(pt.co.x, 4)
            incoming = prev.interpolation if prev else pt.interpolation
            outgoing = pt.interpolation
            if incoming == "BEZIER" and pt.handle_left_type == "VECTOR":
                incoming = "LINEAR"
            if outgoing == "BEZIER" and pt.handle_right_type == "VECTOR":
                outgoing = "LINEAR"
            pair = incoming, outgoing
            if t not in result or pair != ("LINEAR", "LINEAR"):
                result[t] = pair
            prev = pt
    return result


def icon(c, x, y, radius, styles, color):
    if styles == ("LINEAR", "LINEAR"):
        c.diamond(x, y, radius, color)
        return
    for side, mode in zip((-1, 1), styles):
        dx = radius * side
        if mode == "CONSTANT":
            c.rect(min(x, x + dx), y - radius, radius, radius * 2, color)
        elif mode == "LINEAR":
            c.polygon(((x, y - radius), (x + dx, y), (x, y + radius)), color)
        else:
            for dy in (-radius, radius):
                c.polygon(((x, y), (x + dx * 0.27, y), (x + dx, y + dy), (x, y + dy)), color)
