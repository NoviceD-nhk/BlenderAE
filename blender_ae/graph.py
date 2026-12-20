# SPDX-License-Identifier: GPL-3.0-or-later
"""Value and temporal velocity graphs inside the layer timeline.

A plot only reads Blender curves. Never keep RNA references in the canvas:
undo, rebuilding an effect and deleting a layer can all replace those curves.
"""

from dataclasses import dataclass
from math import ceil, floor, hypot, isfinite, log10

from . import animation, materials, model
from . import canvas as ui
from .timing import rate

PALETTE = ("ed6467", "79ca7a", "659df7", "e7c653", "bc89eb", "68ced1")
SELECT = "ffcc47"
BEFORE = -1
AFTER = 1


def configure(scene, mode="toggle", value=""):
    p = scene.bae
    if mode == "toggle":
        p.graph_open = not p.graph_open
        return
    if mode == "kind":
        p.graph_kind = value
    if mode == "all":
        p.graph_all = not p.graph_all
    if mode == "reference":
        p.graph_reference = not p.graph_reference
        return
    if mode == "snap":
        p.snapping = not p.snapping
        return
    p.graph_center = 0
    p.graph_span = 0
    p.graph_focus = value if mode == "focus" and value != p.graph_focus else ""


def tracks(scene, rows):
    chosen = {(uid, tag) for uid, tag, t in ui.key_selection}
    if ui.key_selection.target:
        chosen.add(ui.key_selection.target)
    shown = {}
    for _, row, prop in rows:
        if row.selected and isinstance(prop, tuple):
            tag, ch = prop
            if ch.fcurves():
                shown[row.name, tag] = ch
    result = {}
    for row in model.selection(scene):
        if not row.obj:
            continue
        uid = row.name
        if not scene.bae.graph_all:
            if chosen:
                for layer, key in sorted(chosen):
                    if layer == uid:
                        ch = shown.get((uid, key)) or animation.resolve(row, key)
                        if ch and ch.fcurves():
                            result[uid, key] = ch
                continue
            visible = {k: ch for k, ch in shown.items() if k[0] == uid}
            if visible:
                result.update(visible)
                continue
        for tag, ch in animation.channels(row).items():
            if ch.fcurves():
                result[uid, tag] = ch
        for tag, ch in materials.controls(row.obj):
            if ch.fcurves():
                result[uid, tag] = ch
    return result


def spatial(tag, ch):
    return len(ch.indices) > 1 and (
        tag in {"P", "A"} or tag.startswith(("pin:", "mask:", "warp:")) or ch.unit == "m"
    )


def velocity(point, other, side):
    """Derivative in native units per frame, evaluated from one side of a key."""
    interp = (other if side < 0 else point).interpolation
    if interp == "CONSTANT":
        return 0.0
    if interp == "BEZIER":
        h = point.handle_left if side < 0 else point.handle_right
        dx = h.x - point.co.x
        if abs(dx) > 1e-6:
            return (h.y - point.co.y) / dx
    return (other.co.y - point.co.y) / (other.co.x - point.co.x)


def derivative(fc):
    """Use dy/du divided by dx/du. Finite differences between nearby Blender
    floats visibly jitter on slow movement and long shots. Keep a fallback for
    imported easing functions and native F-curve modifiers."""
    from bisect import bisect_right

    pts = fc.keyframe_points
    times = [pt.co.x for pt in pts]
    polynomials = {}
    modified = bool(fc.modifiers)

    def approximate(t):
        dt = max(0.045, abs(t) * 0.00012)
        return (fc.evaluate(t + dt) - fc.evaluate(t - dt)) / (2 * dt)

    def cubic(a, b):
        duration = b.co.x - a.co.x
        h1 = a.handle_right - a.co
        h2 = b.co - b.handle_left
        # As in Blender's F-curve evaluator, a handle may not extend past
        # the neighboring key in time. Shorten it along its own direction.
        for h in (h1, h2):
            if abs(h.x) > duration:
                h *= duration / abs(h.x)
        x1, x2 = h1.x / duration, h2.x / duration
        y1, y2 = h1.y, h2.y
        d = b.co.y - a.co.y
        return (
            3 * x1,
            3 * (1 - 2 * x1 - x2),
            3 * (x1 + x2) - 2,
            3 * y1,
            3 * (d - 2 * y1 - y2),
            3 * (y1 + y2) - 2 * d,
        )

    def evaluate(t):
        if modified:
            return approximate(t)
        idx = bisect_right(times, t) - 1
        if idx < 0 or idx >= len(pts) - 1:
            return 0.0 if fc.extrapolation == "CONSTANT" else approximate(t)
        if idx not in polynomials:
            a, b = pts[idx], pts[idx + 1]
            if a.interpolation == "BEZIER":
                polynomials[idx] = cubic(a, b)
            elif a.interpolation in {"LINEAR", "CONSTANT"}:
                polynomials[idx] = velocity(a, b, AFTER)
            else:
                polynomials[idx] = None
        coeff = polynomials[idx]
        if coeff is None:
            return approximate(t)
        if isinstance(coeff, float):
            return coeff
        duration = times[idx + 1] - times[idx]
        a, b, c, d, e, f = coeff
        x = (t - times[idx]) / duration
        u = x
        low, high = 0.0, 1.0
        for _ in range(18):
            error = (a + (b + c * u) * u) * u - x
            if abs(error) < 1.0e-10:
                break
            if error > 0:
                high = u
            else:
                low = u
            gradient = a + u * (2 * b + 3 * c * u)
            estimate = u - error / gradient if abs(gradient) > 1e-9 else high
            u = estimate if low < estimate < high else (low + high) * 0.5
        dx = duration * (a + u * (2 * b + 3 * c * u))
        return (d + u * (2 * e + 3 * f * u)) / dx if abs(dx) > 1.0e-9 else approximate(t)

    return evaluate


@dataclass
class Trace:
    uid: str
    tag: str
    axis: int
    name: str
    unit: str
    color: str
    speed: bool
    # Continuous sample runs, editable key points (time, value, side) and handles.
    runs: list
    points: list
    handles: list

    @property
    def key(self):
        return self.uid + "|" + self.tag + "|" + str(self.axis)


def samples(trace, curves, times, start, end, scale, px):
    """Sample the actual F-curves. Split discontinuities so a hold is not drawn
    as a ramp and the acceleration at a cut is never presented as velocity."""

    derivatives = [derivative(fc) for fc in curves] if trace.speed else []

    def value(t):
        if not trace.speed:
            return curves[0].evaluate(t) * scale
        deriv = [evaluate(t) for evaluate in derivatives]
        return (hypot(*deriv) if trace.axis == -1 else deriv[0]) * scale

    selected = ui.key_selection
    # Map times once; deep paths can have several hundred keys per axis.
    table = [{round(pt.co.x, 4): (i, pt) for i, pt in enumerate(fc.keyframe_points)} for fc in curves]

    def edge(t, side):
        speeds = []
        for fc, by_time, evaluate in zip(curves, table, derivatives):
            if t not in by_time:
                speeds.append(evaluate(t))
                continue
            idx, pt = by_time[t]
            if 0 <= idx + side < len(by_time):
                speeds.append(velocity(pt, fc.keyframe_points[idx + side], side))
        if not speeds:
            return None
        return (hypot(*speeds) if trace.axis == -1 else speeds[0]) * scale

    bounds = {}
    for t in times:
        if trace.speed:
            before, after = edge(t, BEFORE), edge(t, AFTER)
            bounds[t] = (before or 0.0, after or 0.0)
            if before is not None and after is not None and abs(before - after) > 0.00005:
                trace.points.extend(((t, before, BEFORE), (t, after, AFTER)))
            else:
                trace.points.append((t, after if after is not None else before or 0.0, 0))
        else:
            v = table[0][t][1].co.y * scale
            bounds[t] = (v, v)
            trace.points.append((t, v, 0))
        if (trace.uid, trace.tag, t) not in selected:
            continue
        for side in (BEFORE, AFTER):
            for fc, by_time in zip(curves, table):
                if t not in by_time:
                    continue
                i, pt = by_time[t]
                if not 0 <= i + side < len(by_time):
                    continue
                segment = fc.keyframe_points[i - 1] if side < 0 else pt
                if segment.interpolation != "BEZIER":
                    continue
                handle = pt.handle_left if side < 0 else pt.handle_right
                base = bounds[t][side > 0]
                trace.handles.append((t, base, side, handle.x, base if trace.speed else handle.y * scale))
                break
    # Horizontal extrapolation at the edges uses Blender's own extrapolation.
    stops = [start] + [t for t in times if start < t < end] + [end]
    for a, b in zip(stops, stops[1:]):
        if b <= a:
            continue
        low = bounds[a][1] if a in bounds else value(a)
        high = bounds[b][0] if b in bounds else value(b)
        hold = all(a in by_time and by_time[a][1].interpolation == "CONSTANT" for by_time in table)
        if hold:
            high = low
        run = [(a, low)]
        simple = (
            hold
            or b <= times[0]
            or a >= times[-1]
            or all(a in by_time and by_time[a][1].interpolation == "LINEAR" for by_time in table)
        )
        if not simple:
            n = min(640, max(2, ceil((b - a) * px / 2.25)))
            for j in range(1, n):
                t = a + (b - a) * j / n
                run.append((t, value(t)))
        run.append((b, high))
        trace.runs.append(run)


def traces(scene, items, tr, reference=False):
    p = scene.bae
    end = tr.first + (tr.right - tr.left) / tr.px
    result = []
    many = len({i[0] for i in items}) > 1
    for j, ((uid, tag), ch) in enumerate(items.items()):
        spatial_speed = spatial(tag, ch)
        speed = (spatial_speed if p.graph_kind == "AUTO" else p.graph_kind == "SPEED") ^ reference
        curves = sorted((f for f in ch.fcurves() if f.keyframe_points), key=lambda f: f.array_index)
        if not curves:
            continue
        grouped = speed and spatial_speed
        name = (p.layers[uid].title + " · " if many else "") + ch.label
        for segment in [curves] if grouped else ([fc] for fc in curves):
            axis = -1 if grouped else segment[0].array_index
            indexed = len(ch.indices) > 1 and not grouped
            suffix = " " + ("RGBA" if ch.is_color else "XYZW")[axis] if indexed and axis < 4 else ""
            unit = ch.unit + ("/秒" if speed and ch.unit else "单位/秒" if speed else "")
            color = PALETTE[(axis if indexed else (j + 3 if j else 0)) % len(PALETTE)]
            trace = Trace(uid, tag, axis, name + suffix, unit, color, speed, [], [], [])
            times = sorted({round(pt.co.x, 4) for fc in segment for pt in fc.keyframe_points})
            samples(
                trace, segment, times, tr.first, end, ch.factor * (rate(scene) if speed else 1.0), tr.px
            )
            result.append(trace)
    return result


@dataclass(frozen=True)
class Scale:
    top: float
    bottom: float
    center: float
    span: float

    @property
    def pixels(self):
        return (self.bottom - self.top) / self.span

    def y(self, value):
        return (self.top + self.bottom) * 0.5 - (value - self.center) * self.pixels

    def at(self, y):
        return self.center + ((self.top + self.bottom) * 0.5 - y) / self.pixels


def scale(curves, top, bottom):
    values = [v for g in curves for run in g.runs for t, v in run if isfinite(v)]
    low, high = min(values, default=0.0), max(values, default=1.0)
    if curves and any(g.speed for g in curves):
        low, high = min(0.0, low), max(0.0, high)
    span = high - low
    if span < 1.0e-6:
        span = max(0.5, abs(high) * 0.1)
    return Scale(top, bottom, (high + low) * 0.5, span * 1.28)


def grid(c, tr, v, major, unit):
    # Calibrate the labels to a familiar 1, 2 or 5 times a power of ten.
    for x in major:
        c.rect(x, v.top, 0.7, v.bottom - v.top, "363636")
    raw = max(1e-12, 34 / v.pixels)
    decade = 10 ** floor(log10(raw))
    step = next(s * decade for s in (1, 2, 5, 10) if s * decade >= raw * (1 - 1e-9))
    for i in range(ceil(v.at(v.bottom) / step), floor(v.at(v.top) / step) + 1):
        y = v.y(i * step)
        c.rect(tr.left, y, tr.right - tr.left, 0.75, "666666" if not i else "434343")
        if y > v.top + 9:
            c.label(tr.left + 6, y - 6, f"{i * step:.5g}" + unit, ui.DIM, 9.4, 84)


def stroke(c, view, tr, x, y, x2, y2, col, width):
    if not all(isfinite(i) for i in (x, y, x2, y2)):
        return
    # Clip in graph coordinates. The canvas batch itself also contains text,
    # buttons and the layer list, so using a GPU scissor would clip the UI.
    a, b = 0.0, 1.0
    for start, end, low, high in ((x, x2, tr.left, tr.right), (y, y2, view.top, view.bottom)):
        d = end - start
        if not d:
            if not low <= start <= high:
                return
            continue
        l, h = (low - start) / d, (high - start) / d
        a, b = max(a, min(l, h)), min(b, max(l, h))
        if a >= b:
            return
    c.line(x + a * (x2 - x), y + a * (y2 - y), x + b * (x2 - x), y + b * (y2 - y), col, width)


def lines(c, g, v, tr, reference=False):
    last = None
    for run in g.runs:
        x, y = tr.x(run[0][0]), v.y(run[0][1])
        if last and abs(last[1] - y) > 1:
            stroke(c, v, tr, *last, x, y, "4f4f4f" if reference else g.color + "77", 0.65)
        for time, value in run[1:]:
            r, b = tr.x(time), v.y(value)
            stroke(c, v, tr, x, y, r, b, "757575" if reference else g.color, 0.85 if reference else 1.32)
            x, y = r, b
        last = x, y


def controls(c, g, v, tr):
    from .timeline import num

    for time, value, side, ht, hv in g.handles:
        x, y = tr.x(time), v.y(value)
        a, b = tr.x(ht), v.y(hv)
        stroke(c, v, tr, x, y, a, b, SELECT, 0.85)
        if tr.left <= a <= tr.right and v.top + 3 < b < v.bottom - 3:
            cmd = ("graph_handle", g.uid, g.tag, time, g.axis, side, g.speed)
            c.dot(a, b, 3.25, ui.FIELD)
            c.dot(a, b, 2.35, ui.BLUE if c.hover == cmd else SELECT)
            c.hit(a - 5, b - 5, 10, 10, *cmd)
    for time, value, side in g.points:
        x, y = tr.x(time), v.y(value)
        if not (tr.left - 0.01 <= x <= tr.right and v.top <= y <= v.bottom):
            continue
        selected = (g.uid, g.tag, time) in ui.key_selection
        cmd = ("graph_key", g.uid, g.tag, time, g.axis, side, g.speed)
        hot = cmd == c.hover
        c.rect(x - 3.6, y - 3.6, 7.2, 7.2, "111111")
        c.rect(x - 2.9, y - 2.9, 5.8, 5.8, ui.BLUE if hot else SELECT if selected else g.color)
        if not selected and not hot:
            c.rect(x - 1.6, y - 1.6, 3.2, 3.2, "222222")
        c.hit(x - 5, y - 5, 10, 10, *cmd)
        if hot and not ui.drag:
            note = f"{g.name}  {num(time)} 帧   {num(value, 3)}{g.unit}"
            w = min(tr.right - tr.left - 10, ui.text_width(note, round(9.6 * c.scale)) / c.scale + 14)
            x = max(tr.left + 2, min(tr.right - w, x + 10))
            y = y - 26 if y > v.top + 28 else y + 8
            c.rect(x, y, w, 17, ui.FIELD)
            c.label(x + 6, y + 8.5, note, ui.TEXT, 9.6, w - 10)


def draw(c, scene, rows, major):
    tr = c.track
    p = scene.bae
    top, bottom = c.top, c.bottom
    c.rect(tr.left - 6, top, tr.right - tr.left + 10, bottom - top, "222222")
    if bottom - top < 40:
        return
    items = tracks(scene, rows)
    displayed = traces(scene, items, tr)
    if not displayed:
        c.label(
            (tr.left + tr.right) * 0.5,
            (top + bottom) * 0.5,
            "选择图层或已打帧的属性查看曲线",
            ui.DIM,
            11,
            tr.right - tr.left - 10,
            "CENTER",
        )
        return
    focus = [g for g in displayed if g.key == p.graph_focus]
    visible = focus or displayed
    units = {g.unit for g in visible}
    kind = (
        "速度图"
        if all(g.speed for g in visible)
        else "值图"
        if not any(g.speed for g in visible)
        else "自动"
    )
    c.rect(tr.left - 6, top, tr.right - tr.left + 10, 19, "272727")
    c.label(tr.left + 3, top + 9.5, kind, ui.TEXT, 10, 36)
    x = tr.left + 45
    for g in displayed:
        w = min(153, ui.text_width(g.name, round(10 * c.scale)) / c.scale + 23)
        if x + w > tr.right - 5:
            break
        active = not focus or g in focus
        cmd = ("graph", "focus", g.key)
        if cmd == c.hover or focus and active:
            c.rect(x, top + 1, w, 17, ui.HOVER)
        c.rect(x + 4, top + 6.8, 6, 6, g.color if active else ui.QUIET)
        c.label(x + 14, top + 9.5, g.name, ui.TEXT if active else ui.QUIET, 10, w - 16)
        c.hit(x, top, w, 19, *cmd)
        x += w
    top += 20
    c.top = top
    v = ui.drag.get("fixed_graph")
    if not v:
        v = (
            Scale(top, bottom, p.graph_center, p.graph_span)
            if p.graph_span > 0.0000001
            else scale(visible, top, bottom)
        )
    c.graph = v
    c.graph_curves = [(g.uid, g.tag, g.axis, g.speed, g.unit, g.points) for g in visible]
    grid(c, tr, v, major, next(iter(units)) if len(units) == 1 else "")
    if p.graph_reference:
        ref = traces(scene, items, tr, True)
        refscale = scale(ref, top, bottom)
        for g in ref:
            lines(c, g, refscale, tr, True)
        for y in (top + 14, (top + bottom) * 0.5, bottom - 10):
            c.label(tr.right - 3, y, f"{refscale.at(y):.3g}", ui.QUIET, 9, 60, "RIGHT")
    for g in visible:
        lines(c, g, v, tr)
    for g in reversed(visible):
        controls(c, g, v, tr)
    for orientation, position in ui.drag.get("graph_snap", ()):
        if orientation == "x":
            x = tr.x(position)
            if tr.left <= x <= tr.right:
                c.rect(x, top, 1, bottom - top, "ff9d28")
        else:
            c.rect(tr.left, v.y(position), tr.right - tr.left, 1, "ff9d28")
    note = ui.drag.get("graph_note")
    if note:
        w = min(224, tr.right - tr.left - 14)
        c.rect(tr.right - w - 5, top + 3, w, 17, "141414")
        c.label(tr.right - 12, top + 11.5, note, SELECT, 10, w - 12, "RIGHT")
    c.top = top - 20


def footer(c, p, x, bottom):
    for title, width, op, val, on in (
        ("自动", 32, "kind", "AUTO", p.graph_kind == "AUTO"),
        ("值图", 32, "kind", "VALUE", p.graph_kind == "VALUE"),
        ("速度图", 42, "kind", "SPEED", p.graph_kind == "SPEED"),
        ("全部属性", 53, "all", "", p.graph_all),
        ("参考图", 42, "reference", "", p.graph_reference),
        ("吸附", 32, "snap", "", p.snapping),
        ("适合高度", 53, "height", "", not p.graph_span),
    ):
        if x + width > c.width - 5:
            break
        c.btn(
            x,
            bottom + 1,
            width,
            14,
            title,
            "graph",
            op,
            val,
            bg=None,
            col=ui.BLUE if on else ui.DIM,
            size=9.6,
        )
        x += width + 3


def zoom_height(p, v, y, direction):
    focus = v.at(y)
    p.graph_span = min(1.0e12, max(1.0e-6, v.span / 1.25**direction))
    p.graph_center = focus + (v.center - focus) * p.graph_span / v.span
