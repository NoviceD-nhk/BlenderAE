# SPDX-License-Identifier: GPL-3.0-or-later
"""Edit native, animated masks without replacing paths or their layer references."""

from math import isclose

from mathutils import Vector

from . import animation, deform, paths


def source(ch, axis):
    if not ch:
        return 0, None
    curves = ch.fcurves(axis)
    return ch.values()[axis], curves[0] if curves and curves[0].keyframe_points else None


def editable(*channels):
    for ch in channels:
        if ch and (
            ch.holder.is_linked
            or ch.drivers()
            or any(f.modifiers or f.sampled_points or f.mute or f.lock for f in ch.fcurves())
        ):
            raise ValueError("这个顶点有外部连线、表达式或受保护的动画，暂时无法改点数")


def shape(fc):
    return tuple(
        (
            k.co.x,
            k.interpolation,
            k.handle_left.x if j and fc.keyframe_points[j - 1].interpolation == "BEZIER" else None,
            k.handle_right.x if k.interpolation == "BEZIER" else None,
        )
        for j, k in enumerate(fc.keyframe_points)
    )


def blend(weights, sources):
    """A linear combination of animated channels. Keep exact temporal handles
    for compatible keys. When axes have unrelated timings, only subdivide
    intervals whose interpolation error is visible at typical working sizes.
    """
    pairs = [(w, v, f) for w, (v, f) in zip(weights, sources) if abs(w) > 1e-10]
    default = sum(w * v for w, v, _ in pairs)
    const = sum(w * v for w, v, f in pairs if not f)
    curves = [(w, f) for w, _, f in pairs if f]
    if not curves:
        return default, [], "CONSTANT"
    ref = curves[0][1]
    timing = shape(ref)
    points = []
    extend = (
        ref.extrapolation if all(f.extrapolation == ref.extrapolation for _, f in curves) else "CONSTANT"
    )
    if all(row[1] in {"LINEAR", "BEZIER", "CONSTANT"} for row in timing) and all(
        shape(f) == timing for _, f in curves[1:]
    ):
        for j, k in enumerate(ref.keyframe_points):

            def combined(field):
                return const + sum(w * getattr(f.keyframe_points[j], field).y for w, f in curves)

            points.append(
                (
                    k.co.x,
                    combined("co"),
                    k.interpolation,
                    (k.handle_left.x, combined("handle_left")),
                    (k.handle_right.x, combined("handle_right")),
                )
            )
        return default, points, extend

    def value(t):
        return const + sum(w * f.evaluate(t) for w, f in curves)

    def segment(a, va, b, vb, depth=0):
        mid = (a + b) * 0.5
        vm = value(mid)
        if (
            depth < 12
            and len(points) < 4096
            and b - a > 0.001
            and max(
                abs(vm - (va + vb) * 0.5),
                abs(value((a + mid) * 0.5) - (0.75 * va + 0.25 * vb)),
                abs(value((mid + b) * 0.5) - (0.25 * va + 0.75 * vb)),
            )
            > 0.00015
        ):
            segment(a, va, mid, vm, depth + 1)
            segment(mid, vm, b, vb, depth + 1)
        else:
            points.append((a, va, "LINEAR", None, None))

    times = sorted({k.co.x for _, f in curves for k in f.keyframe_points})
    for a, b in zip(times, times[1:]):
        segment(a, value(a), b, value(b))
    points.append((times[-1], value(times[-1]), "LINEAR", None, None))
    return default, points, extend


def write(ch, signals):
    for axis, (val, points, extend) in enumerate(signals):
        ch.set(axis, val)
        if not points:
            continue
        ch.insert(points[0][0], axis)
        f = ch.fcurves(axis)[0]
        f.extrapolation = extend
        if len(points) > 1:
            f.keyframe_points.add(len(points) - 1)
        for k, (t, v, mode, left, right) in zip(f.keyframe_points, points):
            k.co = (t, v)
            k.interpolation = mode
            if left:
                k.handle_left_type = k.handle_right_type = "FREE"
                k.handle_left, k.handle_right = left, right
        f.update()


def scale(ch, factor):
    """Scale values including manually edited easing."""
    if not ch:
        return
    for j, v in enumerate(ch.values()):
        ch.set(j, v * factor)
    for f in ch.fcurves():
        for k in f.keyframe_points:
            v, a, b = k.co.y, k.handle_left.y, k.handle_right.y
            k.co.y = v * factor
            k.handle_left.y = a * factor
            k.handle_right.y = b * factor
        f.update()


def ratio(n, i, j, factor):
    prop = f"bae_arm_{i}_{j}"
    current = n.get(prop, 1.0) * factor
    if not isclose(current, 1, abs_tol=1e-6):
        n[prop] = current
    elif prop in n:
        del n[prop]


def sides(n, i, u, v, ch):
    tag = paths.tag
    incoming, factor = paths.incoming(n, i, v)
    a = ch.get(tag(i, f"handle:{u}"))
    b = ch.get(tag(i, ("handle:in:" if incoming == "入手柄" else "handle:") + str(v)))
    return a, b, factor


def shorten(n, i, u, v, t, ch, undo=False):
    a, b, factor = sides(n, i, u, v, ch)
    left = 1 / t if undo else t
    right = 1 / (1 - t) if undo else 1 - t
    if a:
        scale(a, left)
        if not paths.socket(n, i, f"入手柄 {u + 1}"):
            ratio(n, i, u, 1 / left)
    if b:
        if factor > 0:
            scale(b, right)
        else:
            ratio(n, i, v, right)


def shift(n, i, begin, delta):
    # Rename in the direction of free space. The associated sockets, curves,
    # key handles and external links remain at their original Blender index.
    length = paths.count(n, i)
    order = range(length - 1, begin - 1, -1) if delta > 0 else range(begin, length)
    ports = n.node_tree.interface.items_tree
    for j in order:
        for key in ("蒙版点", "手柄", "入手柄"):
            slot = ports.get(paths.name(i, f"{key} {j + 1}"))
            if slot:
                slot.name = paths.name(i, f"{key} {j + delta + 1}")
        for key in ("arm", "cut"):
            attr = f"bae_{key}_{i}_{j}"
            if attr in n:
                n[f"bae_{key}_{i}_{j + delta}"] = n[attr]
                del n[attr]
    n["points" if not i else f"points_{i}"] = length + delta


def active(row):
    n = deform.mask_node(row.obj)
    if not n or row.locked:
        raise ValueError("请先选择可编辑的钢笔路径")
    animation.isolate(n.id_data)
    paths.migrate(row.obj, n, False)
    return n, paths.selected(n), dict(paths.channels(row.obj))


def refresh(row, n):
    from . import keys

    keys.highlight(None, (), sync=False)
    row.hidden_props = ""
    paths.rebuild(row.obj, n)
    row.obj.update_tag()


def insert(row, j, t):
    """de Casteljau subdivision, including the closing segment and split arms."""
    n, i, ch = active(row)
    length = paths.count(n, i)
    if not 0 <= j < length or (j == length - 1 and not paths.is_closed(n, i)):
        raise ValueError("开放路径首尾没有连接")
    k = (j + 1) % length
    t = min(0.9999, max(0.0001, t))
    u = 1 - t
    a, b, factor = sides(n, i, j, k, ch)
    sources = (ch[paths.tag(i, str(j))], ch[paths.tag(i, str(k))], a, b)
    editable(*sources)
    curved = bool(a or b)

    def data(w):
        return [blend(w, [source(c, axis) for c in sources]) for axis in (0, 1)]

    if curved:
        weights = (u * u * (1 + 2 * t), t * t * (1 + 2 * u), 3 * u * u * t, 3 * u * t * t * factor)
        r = (u * u, t * (1 + u), u * u, 2 * u * t * factor)
        arm = data([a - b for a, b in zip(r, weights)])
    else:
        weights = (u, t, 0, 0)
    pos = data(weights)
    shorten(n, i, j, k, t, ch)
    at = j + 1
    shift(n, i, at, 1)
    paths.add_point(n, i, f"蒙版点 {at + 1}", [s[0] for s in pos])
    if curved:
        paths.add_point(n, i, f"手柄 {at + 1}", [s[0] for s in arm])
        ratio(n, i, at, t / u)
        n[f"bae_cut_{i}_{at}"] = t
    ch = dict(paths.channels(row.obj))
    write(ch[paths.tag(i, str(at))], pos)
    if curved:
        write(ch[paths.tag(i, f"handle:{at}")], arm)
    refresh(row, n)
    return at


def remove(row, j):
    n, i, ch = active(row)
    length = paths.count(n, i)
    if not 0 <= j < length or length <= (3 if paths.is_closed(n, i) else 2):
        raise ValueError("闭合路径至少保留三个点，开放路径至少保留两个点")
    channels = [ch.get(paths.tag(i, key + str(j))) for key in ("", "handle:", "handle:in:")]
    editable(*channels)
    t = n.get(f"bae_cut_{i}_{j}")
    if t and j > 0 and (j + 1 < length or paths.is_closed(n, i)):
        # Undo the end-arm scaling only for a still intact subdivision.
        # If someone has reshaped the new vertex or deleted a neighbour,
        # reconnect the current handles as for any hand-drawn point.
        k = (j + 1) % length
        a, b, factor = sides(n, i, j - 1, k, ch)
        u = 1 - t
        p = Vector(ch[paths.tag(i, str(j - 1))].values())
        q = Vector(ch[paths.tag(i, str(k))].values())
        h = Vector(a.values()) / t if a else Vector((0, 0))
        g = Vector(b.values()) * factor / u if b else Vector((0, 0))
        expected = p + (q - p) * (t * t * (1 + 2 * u)) + 3 * t * u * (h * u + g * t)
        arm = (p + h) * (u * u) + (q + g) * (2 * t * u) + q * (t * t) - expected
        actual = Vector(channels[0].values())
        if (
            channels[1]
            and not channels[2]
            and (actual - expected).length < 0.0008
            and (Vector(channels[1].values()) - arm).length < 0.0008
        ):
            editable(a, b)
            shorten(n, i, j - 1, k, t, ch, undo=True)
    for c in channels:
        if c:
            c.disable()
            paths.spare(n, c.holder)
    for key in ("arm", "cut"):
        attr = f"bae_{key}_{i}_{j}"
        if attr in n:
            del n[attr]
    shift(n, i, j + 1, -1)
    refresh(row, n)


def natural(points, j, closed):
    a, b = points[(j - 1) % len(points)], points[(j + 1) % len(points)]
    if not closed and j == 0:
        return (b - points[j]) / 3
    if not closed and j == len(points) - 1:
        return (points[j] - a) / 3
    length = min((points[j] - a).length, (points[j] - b).length) / 3
    return (b - a).normalized() * length


class Gesture:
    """One native undo step for a corner conversion, segment or whole path drag."""

    def __init__(self, row, frame, mode, j, location, t=0.5):
        self.n, self.i, self.ch = active(row)
        self.time = frame
        self.mode, self.j, self.t = mode, j, t
        self.start = Vector(location)
        self.created = []
        self.snapshots = {}
        self.moved = False
        self.points = [Vector(c.values()) for c in self.vertices()]
        self.closed = paths.is_closed(self.n, self.i)
        self.pose_times = set()
        for c in self.vertices():
            self.pose_times.update(c.times())
        self.k = (j + 1) % len(self.points)

    def tag(self, j, prefix=""):
        return paths.tag(self.i, prefix + str(j))

    def vertices(self):
        return [self.ch[self.tag(j)] for j in range(paths.count(self.n, self.i))]

    def store(self, ch):
        from .keys import Point

        if ch.path in self.snapshots:
            return
        editable(ch)
        curves = {
            f.array_index: [Point.read(f.array_index, pt) for pt in f.keyframe_points] for f in ch.fcurves()
        }
        self.snapshots[ch.path] = ch, Vector(ch.values()), curves

    def set(self, ch, value):
        _, orig, curves = self.snapshots[ch.path]
        if not self.moved and not curves and self.pose_times:
            # A static arm added to a moving path should not change its
            # shape at the previous and following animated poses.
            before = max((t for t in self.pose_times if t < self.time), default=None)
            after = min((t for t in self.pose_times if t > self.time), default=None)
            for t in (before, after):
                if t is not None:
                    ch.insert(t)
        for axis, v in enumerate(value):
            ch.set(axis, v)
        if curves or self.pose_times:
            ch.insert(self.time)

    def ensure(self, row, j, incoming=False):
        tag = self.tag(j, "handle:in:" if incoming else "handle:")
        if tag in self.ch:
            return self.ch[tag]
        if incoming and self.tag(j, "handle:") in self.ch:
            if not paths.split_arm(row, self.i, j, defer=True):
                raise ValueError("无法拆分受控制的手柄")
        else:
            label = "入手柄" if incoming else "手柄"
            paths.add_point(self.n, self.i, f"{label} {j + 1}", (0, 0))
        self.created.append(tag)
        self.ch = dict(paths.channels(row.obj))
        return self.ch[tag]

    def prepare(self, row):
        if self.mode == "MOVE":
            for c in self.vertices():
                self.store(c)
        elif self.mode == "BEND":
            # Split only the handles facing this segment. Adjacent curves
            # keep their original positions, including keyed handles.
            j, k = self.j, self.k
            left = self.ch.get(self.tag(j, "handle:"))
            right = self.ch.get(self.tag(k, "handle:in:"))
            editable(left, right, self.ch.get(self.tag(k, "handle:")))
            if not left and not right and not self.ch.get(self.tag(k, "handle:")):
                # A straight edge is picked at its linear distance. Once
                # converted to a cubic, invert its zero-arm parameterization.
                from math import asin, sin

                self.t = 0.5 + sin(asin(max(-1, min(1, 2 * self.t - 1))) / 3)
            self.ensure(row, j, True)
            self.a = self.ensure(row, j)
            self.b = self.ensure(row, k, True)
            self.store(self.a)
            self.store(self.b)
        else:
            j = self.j
            a = self.ch.get(self.tag(j, "handle:"))
            b = self.ch.get(self.tag(j, "handle:in:"))
            editable(a, b)
            self.smooth = any(c and Vector(c.values()).length > 1e-6 for c in (a, b))
            self.a = self.ensure(row, j)
            self.store(self.a)
            self.b = b
            if b:
                self.store(b)
        if self.created:
            paths.rebuild(row.obj, self.n)

    def move(self, row, location=None):
        if not self.moved:
            self.prepare(row)
        if self.mode == "MOVE":
            for c in self.vertices():
                self.set(c, self.snapshots[c.path][1] + Vector(location) - self.start)
        elif self.mode == "BEND":
            delta = (Vector(location) - self.start) / max(0.04, 3 * self.t * (1 - self.t))
            for c in (self.a, self.b):
                self.set(c, self.snapshots[c.path][1] + delta)
        else:
            offset = (
                (Vector(location) - self.points[self.j])
                if location is not None
                else (Vector((0, 0)) if self.smooth else natural(self.points, self.j, self.closed))
            )
            self.set(self.a, offset)
            if self.b:
                self.set(self.b, -offset)
        self.moved = True
        row.obj.update_tag()

    def cancel(self, row):
        for ch, orig, curves in self.snapshots.values():
            for axis, v in enumerate(orig):
                ch.set(axis, v)
            for f in ch.fcurves():
                entries = curves.get(f.array_index)
                if not entries:
                    ch.disable(f.array_index)
                    continue
                f.keyframe_points.clear()
                f.keyframe_points.add(len(entries))
                for key, entry in zip(f.keyframe_points, entries):
                    entry.write(key, entry.t, 1, 1, entry)
                f.update()
        for tag in reversed(self.created):
            ch = self.ch[tag]
            ch.disable()
            paths.spare(self.n, ch.holder)
        if self.created:
            paths.rebuild(row.obj, self.n)
        row.obj.update_tag()
