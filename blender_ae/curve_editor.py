# SPDX-License-Identifier: GPL-3.0-or-later
"""Direct editing for the Curves effect on the scrolling inspector canvas."""

from bisect import bisect_left

import bpy
import numpy as np

from . import canvas as ui
from . import curve_files, tonality, tone_chart, tone_scope
from . import curve_motion as cm

SIZE = (124, 198, 300)
PENCIL = "bae_pencil"
ZOOM = "bae_curve_size"


def clipped(c, x, y, r, b, col, width):
    lo, hi = c.top + 1, c.bottom - 1
    if max(y, b) < lo or min(y, b) > hi:
        return
    if y != b:
        slope = (r - x) / (b - y)
        if not lo <= y <= hi:
            target = min(hi, max(lo, y))
            x, y = x + (target - y) * slope, target
        if not lo <= b <= hi:
            target = min(hi, max(lo, b))
            r, b = r + (target - b) * slope, target
    c.line(x, y, r, b, col, width)


def changed(t, i):
    _, c = tonality.curve(t, i)
    return len(c.points) > 2 or any(abs(p.location.x - p.location.y) > 0.00001 for p in c.points)


def visible(t, i):
    return [k for k in range(4) if k != i and i != 4 and changed(t, k)] + [i]


def panel(c, r, n, y, w):
    t = n.node_tree
    i = tone_chart.index(n)
    try:
        m, curve = tonality.curve(t, i)
        for k in range(tonality.rgb_count(t)):
            tonality.curve(t, k)
    except ValueError:
        return y
    x = 40
    available = w - x - 20
    if available < 83:
        return y
    # Distinct steps even on narrow inspector widths.
    zoom = int(max(0, min(2, n.get(ZOOM, 2))))
    side = min(SIZE[zoom], (0.62, 0.81, 1)[zoom] * available)
    top = y + 26
    bottom = top + side
    if bottom + 48 < c.top or y >= c.bottom:
        return bottom + 48
    uid = n["bae_fx"]
    cmd = ("tone_action", uid)
    pencil = n.get(PENCIL, False) or cm.dense(curve)
    armed = bool(next(cm.curves(t, i), None))
    if y >= c.top - 1 and y + 18 < c.bottom:
        c.iconbtn(
            8,
            y + 1,
            18,
            18,
            "UI_STOPWATCH_ON" if armed else "UI_STOPWATCH",
            *cmd,
            "key",
            col=ui.BLUE if armed else ui.DIM,
            size=13,
        )
    for j, (mode, label) in enumerate((("points", "曲线"), ("pencil", "铅笔"))):
        active = pencil == bool(j)
        c.btn(
            28 + 34 * j,
            y + 1,
            33,
            18,
            label,
            *cmd,
            mode,
            bg=ui.FIELD if active else None,
            col=ui.BLUE if active else ui.DIM,
            size=9.8,
        )
    if available >= 151:
        c.btn(
            99,
            y + 1,
            40,
            18,
            "直方图",
            "hist_channels",
            uid,
            bg=None,
            col=ui.BLUE if n.get("bae_hist_colors", True) else ui.DIM,
            size=9.5,
        )
    for k, label in enumerate(("小", "中", "大")):
        c.btn(
            w - 74 + 19 * k,
            y + 1,
            18,
            18,
            label,
            *cmd,
            k,
            bg=ui.FIELD if zoom == k else None,
            col=ui.BLUE if zoom == k else ui.DIM,
            size=9.6,
        )
    c.rect(x - 1, top - 1, side + 2, side + 2, "0f0f0f")
    c.rect(x, top, side, side, "212121")
    counts, _ = tone_scope.histogram(r, n)
    tone_chart.hist(c, n, x, top, side, side, counts, background=True)
    for k in (1, 2, 3):
        c.rect(x, top + k * side / 4, side, 0.6, "484848")
        c.rect(x + k * side / 4, top, 0.6, side, "484848")
    # Thin reference line and brightness axes, drawn under all channels.
    for k in range(0, round(side), 5):
        end = min(side, k + 2.5)
        clipped(c, x + k, bottom - k, x + end, bottom - end, "808080", 0.85)
    for k in range(72):
        v = round(255 * (1 - k / 71))
        c.rect(x - 11, top + k * side / 72, 6, side / 72, f"{v:02x}" * 3)
    c.gradient(x, bottom + 5, side, 6, (0, 0, 0, 1), (1, 1, 1, 1))
    plot = ("tone_plot", r.name, uid, i)
    c.hit(x - 4, top - 4, side + 8, side + 8, *plot, -1, x, top, side)
    for k in visible(t, i):
        col = tone_chart.COLORS[k] + ("ff" if k == i else "99")
        count = 255 if changed(t, k) else 1
        m, channel = tonality.curve(t, k)
        prev = None
        for j in range(count + 1):
            u = j / count
            pt = (x + side * u, bottom - side * max(0, min(1, m.evaluate(channel, u))))
            if prev:
                clipped(c, *prev, *pt, col, 1.45 if k == i else 0.95)
            prev = pt
    if not pencil and not cm.dense(curve):
        active = cm.active(n, i)
        for j, p in enumerate(curve.points):
            px = x + side * p.location.x
            py = bottom - side * p.location.y
            hot = j == active or c.hover[:5] == (*plot, j)
            color = ui.BLUE if hot else tone_chart.COLORS[i]
            c.rect(px - 3.3, py - 3.3, 6.6, 6.6, "131313")
            c.rect(px - 2.7, py - 2.7, 5.4, 5.4, color)
            c.rect(px - 1.75, py - 1.75, 3.5, 3.5, ui.BLUE if hot else "272727")
            c.hit(px - 5.6, py - 5.6, 11.2, 11.2, *plot, j, x, top, side)
    buttons = (
        ("auto", "自动"),
        ("smooth", "平滑"),
        ("reset", "重置"),
        ("load", "载入…"),
        ("save", "保存…"),
    )
    span = min(54, (w - 36) / len(buttons))
    for k, (op, label) in enumerate(buttons):
        c.btn(
            22 + span * k,
            bottom + 18,
            span - 1,
            19,
            label,
            *cmd,
            op,
            bg=None,
            col=ui.BLUE if k >= 3 else ui.TEXT,
            size=9.8,
        )
    return bottom + 48


def fit(values):
    """Convert a pencil stroke into at most 19 spline knots for ACV."""
    idx = [0, 255]
    levels = np.asarray(values)
    x = np.arange(256)
    while len(idx) < 19:
        errors = np.abs(levels - np.interp(x, idx, levels[idx]))
        pos = int(errors.argmax())
        if errors[pos] < 0.005:
            break
        idx.append(pos)
        idx.sort()
    return [(j / 255, float(levels[j])) for j in idx]


def auto(r, n, index):
    counts, _ = tone_scope.histogram(r, n)
    if counts is None:
        raise ValueError("当前图层还没有可用于自动调整的亮度样本")
    cumulative = (counts[index - 1] if index else counts[:3].sum(axis=0)).cumsum()
    low, mid, high = np.searchsorted(cumulative, np.array([0.005, 0.5, 0.995]) * cumulative[-1]) / 255
    if high - low < 2 / 255:
        raise ValueError("图像亮度范围过窄，无法自动拉伸")
    points = [(0, 0)]
    # Protect the toe and the highlights, and lift or lower the median
    # halfway towards middle grey. This is a local percentile heuristic.
    if low > 0.008:
        points.append((low, 0.016))
    if low + 0.025 < mid < high - 0.025:
        points.append((mid, 0.5 * ((mid - low) / (high - low) + 0.5)))
    if high < 0.992:
        points.append((high, 0.984))
    points.append((1, 1))
    return points


def action(ctx, r, uid, op, *args):
    n = curve_files.effect(ctx, r.name, uid)
    t = n.node_tree
    index = tone_chart.index(n)
    _, c = tonality.curve(t, index)
    frame = ctx.scene.frame_current_final
    if isinstance(op, str) and op.startswith("select_"):
        from . import lumetri_curves

        return lumetri_curves.action(n, op, *args, frame)
    if isinstance(op, int):
        n[ZOOM] = op
        return False
    if op in {"load", "save"}:
        bpy.ops.bae.curve_file("INVOKE_DEFAULT", uid=r.name, fx=uid, saving=op == "save")
        return False
    if op == "key":
        cm.keys(t, index, frame, toggle=True)
        return True
    if op == "remove":
        if index != args[0] or args[1] <= 0 or args[1] >= len(c.points) - 1:
            return False
        cm.remove(t, index, args[1])
        n[cm.ACTIVE + str(index)] = args[1] - 1
        ui.key_selection.clear()
        return True
    if op == "pencil":
        n[PENCIL] = True
        return False
    if op == "points":
        if not cm.dense(c):
            n[PENCIL] = False
            return False
        if next(cm.curves(t, index), None):
            raise ValueError("铅笔动画使用 256 级映射，请先关闭本通道的秒表再拟合为控制点")
        cm.assign(t, index, fit(cm.response(t, index)), "AUTO")
        n[PENCIL] = False
    if op == "reset":
        if next(cm.curves(t, index), None):
            points = [(p.location.x, p.location.x) for p in c.points]
            cm.replace(t, index, points, "VECTOR" if cm.dense(c) else "AUTO", frame)
        else:
            cm.assign(t, index, curve_files.LINE, "AUTO")
    if op == "auto":
        cm.replace(t, index, auto(r, n, index), "AUTO", frame)
    if op == "smooth":
        values = np.array(cm.response(t, index))
        for _ in range(4):
            values[1:-1] = (values[:-2] + 2 * values[1:-1] + values[2:]) * 0.25
        if n.get(PENCIL) or cm.dense(c):
            cm.replace(t, index, [(j / 255, v) for j, v in enumerate(values)], "VECTOR", frame)
        else:
            points = [p.location[:] for p in c.points]
            for j in range(1, len(points) - 1):
                x, y = points[j]
                ax, ay = points[j - 1]
                bx, by = points[j + 1]
                points[j] = (x, 0.68 * y + 0.32 * (ay + (by - ay) * (x - ax) / max(cm.EPS, bx - ax)))
            cm.replace(t, index, points, "AUTO", frame)
    if op != "smooth":
        n[cm.ACTIVE + str(index)] = 0
    n[PENCIL] = cm.dense(c)
    return True


def unit(v):
    return min(1, max(0, v))


class Edit:
    def __init__(self, ctx, cmd, x, y):
        _, self.uid, fx, i, j, left, top, self.size = cmd
        self.frame = ctx.scene.frame_current_final
        self.n = n = curve_files.effect(ctx, self.uid, fx)
        self.t = t = n.node_tree
        self.original_channel = i
        u, v = unit((x - left) / self.size), unit(1 - (y - top) / self.size)
        if j < 0 and not n.get(PENCIL):
            gap = 6
            for k in reversed(visible(t, i)):
                m, c = tonality.curve(t, k)
                diff = abs(v - m.evaluate(c, u)) * self.size
                if diff < gap:
                    i, gap = k, diff
            n.inputs["通道"].default_value = i + 1
        self.index = i
        self.original_active = cm.active(n, i)
        self.snapshot = cm.snapshot(t, i)
        self.pencil = bool(n.get(PENCIL) or cm.dense(tonality.curve(t, i)[1]))
        self.x, self.y = u, v
        self.new = False
        self.changed = False
        if self.pencil:
            self.values = cm.response(t, i)
            self.prev = None
            self.draw()
            return
        if j < 0:
            xs = [p[0] for p in self.snapshot]
            near = min(range(len(xs)), key=lambda pt: abs(xs[pt] - u))
            if abs(xs[near] - u) < 0.5 / self.size or not xs[0] < u < xs[-1]:
                j = near
                cm.move(t, i, j, u, v)
            else:
                j = bisect_left(xs, u)
                self.new = True
                m, c = tonality.curve(t, i)
                c.points.new(u, v)
                m.update()
                cm.version(t)
            self.changed = True
        else:
            self.x, self.y = self.snapshot[j][:2]
        self.j = j
        n[cm.ACTIVE + str(i)] = j

    def draw(self):
        a, b = round(255 * self.x), self.y
        if self.prev is not None:
            start, level = self.prev
            if a != start:
                for j in range(min(start, a), max(start, a) + 1):
                    self.values[j] = level + (b - level) * (j - start) / (a - start)
        self.values[a] = b
        self.prev = a, b
        cm.assign(self.t, self.index, [(j / 255, v) for j, v in enumerate(self.values)], "VECTOR")
        self.changed = True

    def move(self, ctx, event, dx, dy):
        from . import layer_stack

        factor = (0.1 if event.shift else 1) / self.size
        self.x = unit(self.x + dx * factor)
        self.y = unit(self.y - dy * factor)
        if self.pencil:
            self.draw()
        else:
            cm.move(self.t, self.index, self.j, self.x, self.y)
            self.changed = True
        layer_stack.interactive(ctx, ctx.scene.bae.layers[self.uid])

    def cancel(self):
        if self.changed:
            cm.restore(self.t, self.index, self.snapshot)
        self.n[cm.ACTIVE + str(self.index)] = self.original_active
        self.n.inputs["通道"].default_value = self.original_channel + 1

    def finish(self):
        if not self.changed:
            return False
        t, i = self.t, self.index
        if self.pencil:
            cm.restore(t, i, self.snapshot)
            cm.replace(t, i, [(j / 255, v) for j, v in enumerate(self.values)], "VECTOR", self.frame)
            self.n[PENCIL] = True
            ui.key_selection.clear()
        elif self.new:
            x, y = tonality.curve(t, i)[1].points[self.j].location[:]
            x = max(
                self.snapshot[self.j - 1][0] + 2.1 * cm.EPS, min(x, self.snapshot[self.j][0] - 2.1 * cm.EPS)
            )
            cm.restore(t, i, self.snapshot)
            j = cm.insert(t, i, x, y, self.frame)
            self.n[cm.ACTIVE + str(i)] = j
            ui.key_selection.clear()
        else:
            ch = cm.Point(t, i, self.j)
            armed = {fc.array_index for fc in ch.fcurves()}
            if len(armed) == 2:
                ch.insert(self.frame)
            elif armed:
                ch.insert(self.frame, armed.pop())
        return True
