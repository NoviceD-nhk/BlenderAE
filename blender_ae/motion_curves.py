# SPDX-License-Identifier: GPL-3.0-or-later
"""Animation dock. Keep source keys intact under native F-curve modifiers and drivers."""

import math
from dataclasses import replace

from . import animation, canvas, expressions, keys, model, motion_layers
from .timing import rate

PREFIX = "动画控制 · "
TITLES = {"excite": "弹性", "jump": "回弹", "dynamics": "摇摆", "spin": "旋转"}
BASE = " · 起点"
EPS = 1e-4


def selection(scene, tag="", *, require_keys=False):
    items = motion_layers.rows(scene)
    picked = keys.grouped(canvas.key_selection)
    if canvas.key_selection.target:
        picked.setdefault(canvas.key_selection.target, set())
    for r in items:
        chosen = [key for uid, key in picked if uid == r.name]
        if tag and tag != "AUTO":
            chosen = [tag]
        elif not chosen:
            if picked:
                continue
            active = r.expanded
            chosen = (
                [active]
                if active in ("P", "R", "S", "T", "A", "L", "M")
                else (
                    [k for k, c in animation.channels(r).items() if c.fcurves()] if require_keys else ["P"]
                )
            )
        for k in chosen:
            ch = animation.resolve(r, k)
            if not ch or not ch.keyable or ch.choices or ch.boolean or ch.integer or k.startswith("ctrl:"):
                continue
            if require_keys and not ch.fcurves():
                continue
            yield r, k, ch, picked.get((r.name, k), set())


def channels(scene, tag="", **kwargs):
    groups = list(selection(scene, tag, **kwargs))
    if not groups:
        raise ValueError(
            "请先选中有关键帧的属性" if kwargs.get("require_keys") else "请选中可以动画的数值属性"
        )
    if any(ch.drivers() for _, _, ch, _ in groups):
        raise ValueError("选中的属性已经绑定，已保留原来的驱动")
    return groups


def strip(fc, tool=None):
    prefix = PREFIX + (TITLES[tool] if tool else "")
    born = False
    for mod in list(fc.modifiers):
        if mod.name.startswith(prefix):
            born |= BASE in mod.name
            fc.modifiers.remove(mod)
    return born


def modifier(ch, idx, tool, kind, frame):
    animation.isolate(ch.owner)
    born = not ch.fcurves(idx)
    if born:
        ch.insert(frame, idx)
    fc = ch.fcurves(idx)[0]
    born |= strip(fc, tool)
    m = fc.modifiers.new(kind)
    m.name = PREFIX + TITLES[tool] + (BASE if born else "")
    m.show_expanded = False
    return m, fc


def spin(scene, speed=90, axis=2, items=None):
    groups = [(r, animation.channels(r).get("R")) for r in (items or motion_layers.rows(scene))]
    if not all(c and not c.drivers(axis) for r, c in groups):
        raise ValueError("该图层没有可用的欧拉旋转属性")
    for r, ch in groups:
        m, fc = modifier(ch, axis, "spin", "GENERATOR", r.origin)
        m.use_additive = True
        slope = math.radians(speed) * 100 / (rate(scene) * r.stretch)
        m.coefficients = (-r.origin * slope, slope)
        fc.update()
        ch.owner.update_tag()


def dynamics(scene, tag="", strength=0.1, freq=3, seed=1, hold=False, weights=(1.0, 1.0, 0.0)):
    for j, (r, _, ch, _) in enumerate(channels(scene, tag)):
        for pos, i in enumerate(ch.indices):
            weight = (
                weights[pos] if len(ch.indices) > 1 and pos < len(weights) else (1.0 if pos == 0 else 0.0)
            )
            if not weight:
                if ch.fcurves(i):
                    strip(ch.fcurves(i)[0], "dynamics")
                continue
            m, fc = modifier(ch, i, "dynamics", "NOISE", r.origin)
            dt = rate(scene) * abs(r.stretch) / 100 / max(0.001, freq)
            m.scale = dt
            m.strength = 2 * strength * weight / ch.factor
            m.blend_type = "ADD"
            m.phase = 37.37 * (seed + 53 * i + 19 * j)
            m.offset = r.origin
            if hold:
                step = fc.modifiers.new("STEPPED")
                step.name = PREFIX + TITLES["dynamics"] + " · 保持"
                step.frame_step = max(1.0, dt)
                step.frame_offset = r.origin
            fc.update()
            ch.owner.update_tag()


def contrast(fc, chosen):
    pts = fc.keyframe_points
    for j in range(1, len(pts)):
        t, y = pts[j].co
        if chosen and round(t, 4) not in chosen:
            continue
        v = y - pts[j - 1].co.y
        if abs(v) > 1e-7:
            yield j, t, v


def decay(scene, tool, tag="", amount=20, freq=3, duration=1.0):
    plan = []
    changed = 0
    for r, _, ch, times in channels(scene, tag, require_keys=True):
        animation.isolate(ch.owner)
        for fc in ch.fcurves():
            accents = list(contrast(fc, times))
            if accents:
                plan.append((r, ch, fc, accents))
    if not plan:
        raise ValueError("请先选中有数值变化的后一个关键帧")
    for r, ch, fc, accents in plan:
        strip(fc, tool)
        for j, t, delta in accents:
            frames = rate(scene) * abs(r.stretch) / 100
            length = max(1.0, frames * duration)
            if j + 1 < len(fc.keyframe_points):
                length = min(length, fc.keyframe_points[j + 1].co.x - t)
            # A generator fades to zero at the next key, never shifting it.
            m = fc.modifiers.new("FNGENERATOR")
            m.name = PREFIX + TITLES[tool]
            m.use_additive = True
            m.use_restricted_range = True
            m.frame_end = t + length
            m.frame_start = t
            m.blend_out = length
            m.phase_multiplier = math.tau * freq / frames
            m.phase_offset = -m.phase_multiplier * t
            m.amplitude = delta * amount / 100
            if tool == "jump":
                m.function_type = "COS"
                m.amplitude *= 0.5
                m.value_offset = -m.amplitude
            changed += 1
        fc.update()
        ch.owner.update_tag()
    return changed


def smooth(scene, tag="", influence=33):
    count = 0
    for _, _, ch, times in channels(scene, tag, require_keys=True):
        animation.isolate(ch.owner)
        for fc in ch.fcurves():
            pts = fc.keyframe_points
            for j, pt in enumerate(pts):
                x, y = pt.co
                if times and round(x, 4) not in times:
                    continue
                dl = x - pts[j - 1].co.x if j else 0
                dr = pts[j + 1].co.x - x if j + 1 < len(pts) else 0
                slope = 0
                if dl and dr:
                    a, b = (y - pts[j - 1].co.y) / dl, (pts[j + 1].co.y - y) / dr
                    if a * b > 0:
                        slope = 2 * a * b / (a + b)
                if dl:
                    pts[j - 1].interpolation = "BEZIER"
                pt.interpolation = "BEZIER"
                pt.handle_left_type = pt.handle_right_type = "FREE"
                for dx, h in ((-dl, pt.handle_left), (dr, pt.handle_right)):
                    delta = dx * influence / 100
                    h.xy = (x + delta, y + delta * slope)
                count += 1
            fc.update()
            ch.owner.update_tag()
    if not count:
        raise ValueError("请先选中关键帧")


def retime(fc, pivot, scale, delta):
    """Follow trims, time stretch and shifting without touching native modifiers."""
    offset = pivot * (1 - scale) + delta
    for m in fc.modifiers:
        if not m.name.startswith(PREFIX):
            continue
        if m.type == "GENERATOR":
            origin, slope = m.coefficients
            m.coefficients = (origin - slope * offset / scale, slope / scale)
        elif m.type == "FNGENERATOR":
            m.phase_multiplier /= scale
            m.phase_offset -= m.phase_multiplier * offset
            t, e = sorted((m.frame_start * scale + offset, m.frame_end * scale + offset))
            left, right = m.blend_in * abs(scale), m.blend_out * abs(scale)
            m.frame_end = max(e, m.frame_end)
            m.frame_start = t
            m.frame_end = e
            m.blend_in, m.blend_out = (right, left) if scale < 0 else (left, right)
        elif m.type == "NOISE":
            m.offset = m.offset * scale + offset
            m.scale *= abs(scale)
        elif m.type == "STEPPED":
            m.frame_offset = m.frame_offset * scale + offset
            m.frame_step *= abs(scale)


def control(scene, r, tool, title, initial=0.0, extras=()):
    item = expressions.create(scene, r, "E08.07", title, [initial])
    item["motion"] = tool
    if extras:
        item["fields"] = [[name, label, value, unit] for name, label, value, unit in extras]
        for name, label, value, unit in extras:
            r.obj[expressions.PREFIX + item["id"] + "_" + name] = float(value)
    expressions.save(r.obj, [*expressions.stack(r.obj)[:-1], item])
    r.expanded = "E"
    r.hidden_props = ""
    return item


def link(ch, i, obj, item):
    initial = ch.values()[ch.indices.index(i)] / ch.factor
    f = ch.owner.driver_add(ch.path, i if ch.indexed else -1)
    d = f.driver
    d.type = "SCRIPTED"
    for m in list(f.modifiers):
        f.modifiers.remove(m)
    name = expressions.LINK + item["id"]
    path = expressions.field(obj, item).path
    expressions.var(d, name, obj, path)
    for key, *_ in item.get("fields", []):
        expressions.var(d, "b_" + key, obj, path[:-2] + "_" + key + '"]')
    # The target can have no keyframes to restore when detached. Keep the
    # neutral value with that connection, even after saving or duplicating.
    v = d.variables.new()
    v.name = "bae_neutral"
    v.type = "SINGLE_PROP"
    v.targets[0].id = obj
    v.targets[0].data_path = path
    v.targets[0].use_fallback_value = True
    v.targets[0].fallback_value = initial
    d.expression = name
    ch.owner.update_tag()
    return f, name


def map_points(dest, records, start, scale, base=0, weight=1):
    dest.keyframe_points.clear()
    dest.keyframe_points.add(len(records))
    for pt, conf in zip(dest.keyframe_points, records):
        rec = replace(
            conf,
            value=base + (conf.value - records[0].value) * weight,
            left=(conf.left[0], conf.left[1] * weight, conf.left[2]),
            right=(conf.right[0], conf.right[1] * weight, conf.right[2]),
        )
        rec.write(pt, start + (conf.t - records[0].t) * scale, scale, 1, rec)
    dest.update()


def animo(scene, tag="", label="动画进度", loop=False):
    groups = channels(scene, tag, require_keys=True)
    plan = []
    for r, k, ch, times in groups:
        for fc in ch.fcurves():
            records = [
                keys.Point.read(fc.array_index, p)
                for p in fc.keyframe_points
                if len(times) < 2 or round(p.co.x, 4) in times
            ]
            if len(records) > 1:
                plan.append((ch, records))
    if not plan:
        raise ValueError("请先选中至少两个关键帧")
    t0 = min(pts[0].t for ch, pts in plan)
    t1 = max(pts[-1].t for ch, pts in plan)
    scale = 100 / (t1 - t0)
    r = groups[0][0]
    value = max(0, min(100, (scene.frame_current_final - t0) * scale))
    item = control(scene, r, "animo", label or "动画进度", value, [("power", "倍率", 100, "%")])
    try:
        for ch, pts in plan:
            f, name = link(ch, pts[0].axis, r.obj, item)
            f.driver.expression = f"({name}*b_power*0.01)" + ("% 100" if loop else "")
            map_points(f, pts, (pts[0].t - t0) * scale, scale, pts[0].value)
    except Exception:
        expressions.change(scene, r, "ctrl:" + item["id"], "delete")
        raise
    model.select(scene, r)
    return item


def delay(scene, tag="P", frames=3, amount=100.0):
    parent, *children = motion_layers.rows(scene, 2)
    ch = animation.resolve(parent, tag)
    if not ch or not ch.fcurves():
        raise ValueError("先选有动画的源图层，再按顺序选跟随图层")
    records = {
        fc.array_index: [keys.Point.read(fc.array_index, pt) for pt in fc.keyframe_points]
        for fc in ch.fcurves()
        if len(fc.keyframe_points) > 1
    }
    if not records:
        raise ValueError("第一个图层的属性至少需要两个关键帧")
    plan = []
    for n, r in enumerate(children, 1):
        dst = animation.resolve(r, tag)
        if not dst or not all(i in dst.indices for i in records) or dst.drivers():
            raise ValueError("请选中相同属性可用、未绑定的图层")
        for i, pts in records.items():
            value = dst.values()[dst.indices.index(i)] / dst.factor
            plan.append((n, dst, i, value, pts))
    item = control(scene, parent, "delay", "延迟（帧）", frames)
    try:
        for n, dst, i, value, pts in plan:
            f, name = link(dst, i, parent.obj, item)
            f.driver.expression = f"frame-{n}*{name}"
            map_points(f, pts, pts[0].t, 1, value, amount * 0.01)
    except Exception:
        expressions.change(scene, parent, "ctrl:" + item["id"], "delete")
        raise
    return item


def trash(scene):
    group = motion_layers.rows(scene)
    changed = 0
    controllers = set()
    for row in group:
        if not row.obj:
            continue
        for item in expressions.stack(row.obj):
            if item.get("motion"):
                controllers.add((row.name, item["id"]))
        for c in list(row.obj.constraints):
            if c.name.startswith(PREFIX):
                row.obj.constraints.remove(c)
                changed += 1
        for owner in animation.owners(row.obj):
            if not owner or not owner.animation_data:
                continue
            for f in list(owner.animation_data.drivers):
                bind = expressions.binding(f)
                if bind and bind[0]:
                    src, id_ = bind
                    item = expressions.find(src, id_)
                    if item and item.get("motion"):
                        expressions.disconnect(owner, f)
                        changed += 1
                        if not any(expressions.targets(scene, src, id_)):
                            controllers.update((r.name, id_) for r in scene.bae.layers if r.obj == src)
            bucket = animation.bag(owner)
            if not bucket or not any(
                m.name.startswith(PREFIX) for fc in bucket.fcurves for m in fc.modifiers
            ):
                continue
            animation.isolate(owner)
            bucket = animation.bag(owner)
            for fc in list(bucket.fcurves):
                old = len(fc.modifiers)
                born = strip(fc)
                changed += old - len(fc.modifiers)
                if born and len(fc.keyframe_points) == 1 and not fc.modifiers:
                    data = keys.Point.read(fc.array_index, fc.keyframe_points[0])
                    value = owner.path_resolve(fc.data_path)
                    # Evaluate the original value once before removing the synthetic key.
                    if hasattr(value, "__len__"):
                        value[fc.array_index] = data.value
                    elif fc.data_path.startswith('["') and fc.data_path.endswith('"]'):
                        owner[fc.data_path[2:-2]] = data.value
                    elif "." in fc.data_path:
                        path, attr = fc.data_path.rsplit(".", 1)
                        setattr(owner.path_resolve(path), attr, data.value)
                    elif hasattr(owner, fc.data_path):
                        setattr(owner, fc.data_path, data.value)
                    bucket.fcurves.remove(fc)
                else:
                    fc.update()
            owner.update_tag()
    for uid, ident in controllers:
        row = scene.bae.layers.get(uid)
        if row and expressions.find(row.obj, ident):
            expressions.change(scene, row, "ctrl:" + ident, "delete")
            changed += 1
    if not changed:
        raise ValueError("选中图层上没有动画控制工具添加的驱动或曲线修改器")
    canvas.status["text"] = f"已清除 {changed} 项动画控制，原关键帧已保留"
    return changed
