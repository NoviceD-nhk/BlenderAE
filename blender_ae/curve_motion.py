# SPDX-License-Identifier: GPL-3.0-or-later
"""Native F-curves for RGB and alpha curve points.

Blender evaluates CurveMapPoint.location but does not rebuild the mapping
table when that path is animated. Rebuild it at the occurrence's local time
before the depsgraph copies the shader into a render or viewport.
"""

import re
from bisect import bisect_left

from bpy_extras.anim_utils import action_get_channelbag_for_slot

from . import animation, materials, tonality

REGEX = re.compile(
    r'nodes\["BA\.Tone(RGB|Alpha|Select[0-4])"\]\.mapping\.curves\[(\d+)\]\.points\[(\d+)\]\.location$'
)
ACTIVE = "bae_curve_selected"
EPS = 1 / 32768


def decode(path):
    match = REGEX.fullmatch(path)
    if not match:
        return None
    node, channel, position = match.groups()
    channel = int(channel)
    if channel > 3:
        return None
    if node.startswith("Select"):
        return 5 + int(node[-1]), int(position)
    index = 4 if node == "Alpha" else (1, 2, 3, 0)[channel]
    return index, int(position)


def address(index, point):
    name = tonality.mapping_name(index)
    number = (3, 0, 1, 2)[index] if index < 4 else 0
    return f'nodes["{name}"].mapping.curves[{number}].points[{point}].location'


def version(t):
    t["bae_curve_version"] = t.get("bae_curve_version", 0) + 1
    t.update_tag()


def snapshot(t, index):
    _, c = tonality.curve(t, index)
    return [(p.location.x, p.location.y, p.handle_type) for p in c.points]


def restore(t, index, values):
    tonality.set_points(t, index, [p[:2] for p in values])
    m, c = tonality.curve(t, index)
    for p, info in zip(c.points, values):
        p.handle_type = info[2]
    m.update()
    version(t)


def move(t, index, point, x, y):
    m, c = tonality.curve(t, index)
    pts = c.points
    left = pts[point - 1].location.x + EPS if point else 0
    right = pts[point + 1].location.x - EPS if point + 1 < len(pts) else 1
    if index >= 5 and point in (0, len(pts) - 1):
        x = int(point > 0)
        if index in tonality.HUE_AXES:
            pts[-1 if point == 0 else 0].location.y = max(0, min(y, 1))
    pts[point].location = (min(right, max(left, x)), max(0, min(y, 1)))
    m.update()
    version(t)


class Point(animation.Channel):
    axis_labels = ("输入", "输出")

    def __init__(self, t, index, point):
        super().__init__(
            t,
            "location",
            f"{(tonality.CHANNELS + tonality.SELECTIVE)[index]} 曲线 {point + 1}",
            (0, 1),
            factor=255,
            step=1,
            lower=0,
            upper=255,
            indexed=True,
        )
        self.index, self.point = index, point
        if t.get("bae_lumetri"):
            self.section = tonality.SECTION if index >= 5 else "RGB 曲线"
        if index >= 5:
            self.factor = self.upper = 100
            self.step = 0.1
            self.unit = "%"

    @property
    def path(self):
        return address(self.index, self.point)

    def values(self):
        return [
            self.factor * v for v in tonality.curve(self.holder, self.index)[1].points[self.point].location
        ]

    def set(self, i, value):
        xy = [v / self.factor for v in self.values()]
        xy[i] = value / self.factor
        move(self.holder, self.index, self.point, *xy)


def active(n, index):
    _, c = tonality.curve(n.node_tree, index)
    return max(0, min(n.get(ACTIVE + str(index), 0), len(c.points) - 1))


def tag(n, index, point):
    return f"fx:{n['bae_fx']}:curve:{index}:{point}"


def controls(n, shown=False):
    t = n.node_tree
    if not t.nodes.get(tonality.MAPPING) or (not t.get("bae_lumetri") and not t.nodes.get(tonality.ALPHA)):
        return
    if not n.inputs.get("通道"):
        return
    current = int(n.inputs["通道"].default_value) - 1
    if not 0 <= current < 5:
        return
    points = set()
    if not dense(tonality.curve(t, current)[1]):
        points.add((current, active(n, current)))
    if t.get("bae_lumetri"):
        for index in range(5, 10):
            if not t.nodes.get(tonality.mapping_name(index)):
                continue
            if not shown or n.get("bae_lumetri_selection") == index:
                points.add((index, active(n, index)))
    if not shown:
        b = animation.bag(t)
        if b:
            for fc in b.fcurves:
                where = decode(fc.data_path)
                if (
                    where
                    and t.nodes.get(tonality.mapping_name(where[0]))
                    and len(tonality.curve(t, where[0])[1].points) != 256
                ):
                    points.add(where)
    for index, point in sorted(points):
        if point < len(tonality.curve(t, index)[1].points):
            yield tag(n, index, point), Point(t, index, point)


def curves(t, index):
    b = animation.bag(t)
    if b:
        for fc in b.fcurves:
            where = decode(fc.data_path)
            if where and where[0] == index:
                yield where[1], fc


def discard(t, index):
    animation.isolate(t)
    bag = animation.bag(t)
    for _, fc in list(curves(t, index)):
        bag.fcurves.remove(fc)
    t.update_tag()


def keys(t, index, frame, *, toggle=False):
    if toggle and any(curves(t, index)):
        discard(t, index)
        return
    _, c = tonality.curve(t, index)
    if dense(c):
        animation.isolate(t)
        for j in range(256):
            t.keyframe_insert(data_path=address(index, j), index=1, frame=frame)
        for _, fc in curves(t, index):
            for p in fc.keyframe_points:
                if abs(p.co.x - frame) < 0.0001:
                    p.interpolation = "LINEAR"
            fc.update()
    else:
        for j in range(len(c.points)):
            Point(t, index, j).insert(frame)
    t.update_tag()


def reindex(t, index, start, shift):
    animation.isolate(t)
    for j, fc in sorted(curves(t, index), key=lambda pair: pair[0], reverse=shift > 0):
        if j >= start:
            fc.data_path = address(index, j + shift)


def remove(t, index, point):
    m, c = tonality.curve(t, index)
    if not 0 < point < len(c.points) - 1:
        raise ValueError("至少保留曲线的起点和终点")
    Point(t, index, point).disable()
    reindex(t, index, point + 1, -1)
    c.points.remove(c.points[point])
    m.update()
    version(t)


def insert(t, index, x, y, frame):
    """Insert a new knot and give prior keys their old response at this X."""
    m, c = tonality.curve(t, index)
    xs = [p.location.x for p in c.points]
    point = bisect_left(xs, x)
    if point == len(xs) or point == 0 or min(x - xs[point - 1], xs[point] - x) < 2 * EPS:
        return min(range(len(xs)), key=lambda j: abs(xs[j] - x))
    fraction = (x - xs[point - 1]) / max(EPS, xs[point] - xs[point - 1])
    tracks = list(curves(t, index))
    samples = []
    if tracks:
        coords = [p.location[:] for p in c.points]
        for stamp in sorted({p.co.x for _, fc in tracks for p in fc.keyframe_points}):
            if abs(stamp - frame) < 0.0001:
                continue
            for ptr, coord in zip(c.points, coords):
                ptr.location = coord
            for j, fc in tracks:
                if j < len(coords):
                    c.points[j].location[fc.array_index] = fc.evaluate(stamp)
            m.update()
            left, right = (p.location.x for p in c.points[point - 1 : point + 1])
            u = left + fraction * (right - left)
            samples.append((stamp, u, m.evaluate(c, u)))
        for ptr, coord in zip(c.points, coords):
            ptr.location = coord
        m.update()
        reindex(t, index, point, 1)
    c.points.new(x, y)
    m.update()
    if tracks:
        ch = Point(t, index, point)
        for stamp, u, value in samples + [(frame, x, y)]:
            c.points[point].location = (u, value)
            ch.insert(stamp)
        m.update()
    version(t)
    return point


def response(t, index):
    m, c = tonality.curve(t, index)
    return [min(1, max(0, m.evaluate(c, j / 255))) for j in range(256)]


def dense(c):
    return len(c.points) == 256 and all(
        p.handle_type == "VECTOR" and abs(p.location.x - j / 255) < EPS for j, p in enumerate(c.points)
    )


def assign(t, index, values, style):
    m, c = tonality.curve(t, index)
    if len(c.points) != len(values):
        tonality.set_points(t, index, values, style)
        return
    for p, pos in zip(c.points, values):
        p.location = pos
        p.handle_type = style
    m.update()
    version(t)


def replace(t, index, values, style, frame):
    """Store the new shape on this frame. A change of topology is sampled
    at each keyed time, never silently destroying an existing animation."""
    m, c = tonality.curve(t, index)
    tracks = list(curves(t, index))
    if not tracks:
        assign(t, index, values, style)
        return
    if len(c.points) == len(values):
        assign(t, index, values, style)
        keys(t, index, frame)
        return
    stamps = sorted(
        {k.co.x for _, fc in tracks for k in fc.keyframe_points if abs(k.co.x - frame) > 0.0001}
    )
    before = [p.location[:] for p in c.points]
    history = {}
    for stamp in stamps:
        for p, coord in zip(c.points, before):
            p.location = coord
        for j, fc in tracks:
            if j < len(c.points):
                c.points[j].location[fc.array_index] = fc.evaluate(stamp)
        m.update()
        history[stamp] = response(t, index)
    # Use the same fixed 256 input levels at all times. This also preserves
    # shapes whose control points moved horizontally over the shot.
    assign(t, index, values, style)
    history[frame] = response(t, index)
    discard(t, index)
    assign(t, index, [(j / 255, y) for j, y in enumerate(history[frame])], "VECTOR")
    keys(t, index, frame)
    for j, fc in curves(t, index):
        for stamp in stamps:
            fc.keyframe_points.insert(stamp, history[stamp][j], options={"FAST"}).interpolation = "LINEAR"
        fc.update()
    version(t)


def sample(t, frame):
    data = t.animation_data
    if not data:
        return
    bag = animation.bag(t)
    if not bag and data.nla_tracks:
        track = data.nla_tracks.get("合成时间")
        if track and track.strips:
            strip = track.strips[0]
            time = strip.fcurves.find("strip_time")
            if time and strip.action and strip.action_slot:
                frame = time.evaluate(frame)
                bag = action_get_channelbag_for_slot(strip.action, strip.action_slot)
    if not bag:
        return
    changed = {}
    for fc in bag.fcurves:
        where = decode(fc.data_path)
        if not where or fc.mute or fc.array_index > 1:
            continue
        index, j = where
        if index not in changed:
            changed[index] = tonality.curve(t, index)
        m, c = changed[index]
        if j < len(c.points):
            c.points[j].location[fc.array_index] = fc.evaluate(frame)
    if not changed:
        return
    for m, c in changed.values():
        # A handle overshoot must not let CurveMapping re-sort animated
        # indices or silently merge neighbouring points.
        low = 0
        for j, point in enumerate(c.points):
            hi = 1 - EPS * (len(c.points) - 1 - j)
            point.location.x = min(hi, max(low, point.location.x))
            low = point.location.x + EPS
        m.update()
    t.update_tag()


def refresh(scene):
    objects = scene.objects
    rows = scene.bae.layers
    if not scene.get("bae_shot") and any(r.native_parts for r in rows):
        # A normal nested composition can have animated proxies outside the
        # timeline. Ordinary native groups need no per-mesh scan during playback.
        if not any(r.native_curves or (r.source and not r.native_parts) for r in rows):
            objects = (r.obj for r in rows if r.obj)
    for obj in objects:
        if not obj.get("bae_tone_curves"):
            continue
        for n in materials.effects(obj):
            if tonality.registered(n.node_tree):
                try:
                    sample(n.node_tree, scene.frame_current_final)
                except (ValueError, KeyError, ReferenceError):
                    # A user may have removed a node in the native editor.
                    continue
