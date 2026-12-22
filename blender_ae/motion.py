# SPDX-License-Identifier: GPL-3.0-or-later
"""Layer alignment, anchor snapping and F-curve controls."""

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector

from . import animation, layer_space, model, workspace
from . import canvas as ui
from .timeline import num
from .timing import rate


def is_expanded(ctx):
    """True for our dock when Blender shows a temporary maximized screen."""
    return bool(ctx.screen and ctx.screen.show_fullscreen and ctx.area and (
        workspace.role(ctx.area) == "MOTION"
        or (workspace.role(ctx.area) == "RIGHT" and ctx.scene.bae.dock_motion)
    ))


def toggle(ctx):
    # Match the fullscreen mode so Blender also restores the header and status bar.
    if is_expanded(ctx):
        bpy.ops.screen.screen_full_area(use_hide_panels=not ctx.area.spaces.active.show_gizmo_navigate)
        return
    area = next((a for a in ctx.screen.areas if workspace.role(a) == "MOTION"), None)
    if area:
        # Old files saved in focus mode can retain this flag after restoring.
        # Normal maximize must not be mistaken for focus mode on the way back.
        area.spaces.active.show_gizmo_navigate = True
        with ctx.temp_override(area=area, region=workspace.region(area)):
            bpy.ops.screen.screen_full_area(use_hide_panels=False)
    else:
        p = ctx.scene.bae
        p.dock_motion = not p.dock_motion


def change_vector(ch, offset, frame):
    was = ch.values()
    for index, value in zip(ch.indices, was):
        if abs(offset[index]) > 1e-7:
            ch.set(index, value + offset[index])
    armed = {fc.array_index for fc in ch.fcurves()}
    if armed and len(armed) == len(ch.indices):
        ch.insert(frame)
    else:
        for index in armed:
            if abs(offset[index]) > 1e-7:
                ch.insert(frame, index)


def camera_anchor(scene, entries, mode, u, v):
    camera = scene.camera
    if not camera or camera.data.type not in {"PERSP", "ORTHO"}:
        raise ValueError("请先设置合成摄像机")
    if mode == "GROUP":
        corners = [
            world_to_camera_view(scene, camera, world @ Vector(pt))
            for _, _, world, box in entries
            for pt in box
        ]
        if any(p.z <= 0 for p in corners):
            raise ValueError("选中图层位于摄像机后方")
        xs, ys, _ = zip(*corners)
        u = min(xs) + (max(xs) - min(xs)) * u
        v = min(ys) + (max(ys) - min(ys)) * v
    xs, ys, zs = zip(*camera.data.view_frame(scene=scene))
    point = Vector((min(xs) + (max(xs) - min(xs)) * u, min(ys) + (max(ys) - min(ys)) * v, zs[0]))
    matrix = camera.matrix_world.normalized()
    start = matrix.translation if camera.data.type == "PERSP" else matrix @ Vector((point.x, point.y, 0))
    return start, matrix @ point


def snap(ctx, index):
    s = ctx.scene
    mode = s.bae.anchor_range
    entries = []
    dg = ctx.evaluated_depsgraph_get()
    for row in model.selection(s, unlocked=True):
        o = row.obj
        props = animation.channels(row)
        if not o or "A" not in props or "P" not in props:
            continue
        if props["A"].drivers() or props["P"].drivers():
            raise ValueError("选中图层的锚点或位置已由控制器驱动")
        evaluated = o.evaluated_get(dg)
        world = evaluated.matrix_world.copy()
        if row.is_2d:
            world[2][3] = 0
            world = layer_space.camera_plane(s) @ world
        entries.append(
            (layer_space.transform(row), props, world, tuple(tuple(p) for p in evaluated.bound_box))
        )
    if not entries:
        raise ValueError("请先选中带有独立锚点的画面图层")
    u, v = index % 3 * 0.5, 1 - index // 3 * 0.5
    if mode != "LAYER":
        source, through = camera_anchor(s, entries, mode, u, v)
    targets = []
    for o, props, world, box in entries:
        if mode == "LAYER":
            xs, ys, _ = zip(*box)
            shift = Vector((min(xs) + (max(xs) - min(xs)) * u, min(ys) + (max(ys) - min(ys)) * v, 0))
        else:
            # Project the chosen frame point onto each layer's own XY plane.
            # Keeping local Z fixed also works for tilted or parented cards.
            try:
                inv = world.inverted()
            except ValueError:
                raise ValueError("图层缩放为零，无法定位锚点") from None
            start = inv @ source
            ray = inv @ through - start
            if abs(ray.z) < 1e-8 or -start.z / ray.z <= 0:
                raise ValueError("该点与图层平面没有可见的交点")
            shift = start - ray * (start.z / ray.z)
            shift.z = 0
        targets.append((o, props, shift))
    for o, props, shift in targets:
        if shift.length < 1e-7:
            continue
        change_vector(props["A"], shift, s.frame_current_final)
        change_vector(props["P"], o.matrix_basis.to_3x3() @ shift, s.frame_current_final)
        # Moving the origin must not move the children with it.
        for child in o.children:
            if child.parent_type == "OBJECT" and not child.library:
                child.matrix_parent_inverse = Matrix.Translation(-shift) @ child.matrix_parent_inverse
    s.bae.anchor_pick = index


def align(ctx, index):
    s = ctx.scene
    camera = s.camera
    if not camera or camera.data.type not in {"PERSP", "ORTHO"}:
        raise ValueError("请先设置合成摄像机")
    axis = (index % 6) // 3
    part = index % 3
    entries = []
    for row in model.selection(s, unlocked=True):
        o = row.obj
        if not o or o.type not in {"MESH", "CURVE", "FONT", "SURFACE"}:
            continue
        ev = o.evaluated_get(ctx.evaluated_depsgraph_get())
        view = s.get(layer_space.STAGE) if row.is_2d else s
        xy = [world_to_camera_view(view, view.camera, ev.matrix_world @ Vector(pt)) for pt in ev.bound_box]
        if min(v.z for v in xy) <= 0:
            raise ValueError("选中图层位于摄像机后方")
        values = [v[axis] for v in xy]
        entries.append((row, min(values), max(values), sum(v.z for v in xy) / len(xy)))
    if not entries:
        raise ValueError("请先选择可见的画面图层")
    if index >= 6 and len(entries) < 3:
        raise ValueError("分布需要至少三个图层")
    ids = {row.obj for row, *_ in entries}
    if any(o.parent in ids for o in ids):
        raise ValueError("请分开对齐父级和子级")
    if axis == 1:
        part = 2 - part

    def position(arg):
        return [arg[1], (arg[1] + arg[2]) / 2, arg[2]][part]

    entries.sort(key=position)
    if len(entries) > 1:
        lo, hi = min(a[1] for a in entries), max(a[2] for a in entries)
    else:
        lo, hi = 0, 1
    target = [lo, (lo + hi) / 2, hi][part]
    basis = camera.matrix_world.normalized().to_3x3()
    box = camera.data.view_frame(scene=s)
    span = max(v[axis] for v in box) - min(v[axis] for v in box)
    for i, entry in enumerate(entries):
        row, lo, hi, depth = entry
        o = row.obj
        if index >= 6:
            target = position(entries[0]) + (position(entries[-1]) - position(entries[0])) * i / (
                len(entries) - 1
            )
        if row.is_2d:
            from . import engine

            delta = Vector()
            delta[axis] = (target - position(entry)) * s.bae.width * (engine.aspect(s) if axis else 1)
            change_vector(animation.channels(row)["P"], delta, s.frame_current)
            continue
        delta = (target - position(entry)) * span
        if camera.data.type == "PERSP":
            delta *= depth / abs(box[0].z)
        world = basis.col[axis] * delta
        if o.parent:
            world = (o.parent.matrix_world @ o.matrix_parent_inverse).inverted_safe().to_3x3() @ world
        change_vector(animation.channels(row)["P"], world, s.frame_current)


def shape_keys(s, mode):
    n = 0
    for uid, tag, t in list(ui.key_selection):
        row = s.bae.layers.get(uid)
        if not row or row.locked:
            continue
        ch = animation.resolve(row, tag)
        if not ch:
            continue
        animation.isolate(ch.owner)
        if mode in {"linear", "hold", "auto"}:
            n += len(ch.keys_at(t))
            ch.ease(t, {"linear": "LINEAR", "hold": "CONSTANT", "auto": "BEZIER"}[mode])
            continue
        lift, drop = s.bae.ease_heights if mode == "user" else (0.0, 0.0)
        left, right = {
            "ease": (0.333, 0.333),
            "slow": (0.58, 0.58),
            "out": (0, 0.62),
            "in": (0.62, 0),
            "user": (s.bae.ease_in / 100, s.bae.ease_out / 100),
        }[mode]
        for fc, pt in ch.keys_at(t):
            x, y = pt.co
            points = fc.keyframe_points
            i = next(j for j, p in enumerate(points) if p == pt)
            before = points[i - 1] if i > 0 else None
            after = points[i + 1] if i + 1 < len(points) else None
            pt.interpolation = "BEZIER"
            pt.handle_left_type = pt.handle_right_type = "FREE"
            if before is not None:
                before.interpolation = "BEZIER"
                pt.handle_left = (x - (x - before.co.x) * left, y - (y - before.co.y) * drop)
            if after is not None:
                pt.handle_right = (x + (after.co.x - x) * right, y + (after.co.y - y) * lift)
            fc.update()
            n += 1
        ch.owner.update_tag()
    if not n:
        raise ValueError("请先在时间轴里选中关键帧")


def stagger(s):
    from . import motion_layers

    motion_layers.stagger(s, s.bae.stagger)


def align_panel(c, y):
    step = min(31, (c.width - 24) / 6)
    for i in range(12):
        a, b = divmod(i, 6)
        x = 13 + step * (b + 0.5)
        cy = y + 12 + a * 34
        cmd = ("align", i)
        tint = ui.TEXT if c.hover == cmd else ui.DIM
        if c.hover == cmd:
            c.rect(x - step * 0.45, cy - 10, step * 0.9, 20, ui.LINE)

        def draw(l, t, w, h):
            if b < 3:
                c.rect(x + l, cy + t, w, h, tint)
            else:
                c.rect(x + t, cy + l, h, w, tint)

        if a == 0:
            draw(-6.5 + 6.5 * (b % 3), -7, 0.85, 14)
            for k, d in enumerate((7, 11)):
                draw((-5, -d / 2, 5 - d)[b % 3], -5 + 6 * k, d, 4)
        else:
            for j, q in enumerate((4, 8, 6)):
                draw((-5, -q / 2, 5 - q)[b % 3], -6 + 5 * j, q, 3)
            draw(-6.5 + 6.5 * (b % 3), -7, 0.8, 14)
        c.hit(x - step / 2, cy - 10, step, 20, *cmd)
    c.label(11, y + 30, "分布图层", ui.QUIET, 9.7)


def graph(c, x, y, w, h, mode, params=None, *, heights=(0.0, 0.0), interactive=True):
    c.rect(x, y, w, h, "252525" if params else "151515")
    col = ui.BLUE
    if mode == "hold":
        c.rect(x + 2, y + h - 3, w - 4, 1, col)
        c.rect(x + w - 3, y + 2, 1, h - 4, col)
        return
    l, r = (
        params
        if params is not None
        else {
            "linear": (0, 0),
            "ease": (0.333, 0.333),
            "slow": (0.58, 0.58),
            "in": (0, 0.62),
            "out": (0.62, 0),
        }[mode]
    )
    lift, drop = heights
    low, high = min(0, lift, 1 - drop), max(1, lift, 1 - drop)
    pad = 6 if params and interactive else 2
    steps = 64 if params and interactive else 22

    def screen_y(value):
        return y + h - pad - (h - pad * 2) * (value - low) / (high - low)

    points = []
    for i in range(steps + 1):
        t = i / steps
        u = t * t * t + 3 * t * (1 - t) * ((1 - t) * l + t * (1 - r))
        v = t * t * t + 3 * t * (1 - t) * ((1 - t) * lift + t * (1 - drop))
        pt = (x + pad + (w - pad * 2) * u, screen_y(v))
        points.append(pt)
    c.polyline(points, col, 1.25 if params else 1.05)
    if params and interactive:
        first, last = x + pad, x + w - pad
        for name, start, end, value, py, base in (
            ("ease_out", first, last, l, screen_y(lift), screen_y(0)),
            ("ease_in", last, first, r, screen_y(1 - drop), screen_y(1)),
        ):
            px = start + (end - start) * value
            cmd = ("motion_value", name, start, end, 100, "tangent")
            tint = ui.BLUE if c.hover == cmd else ui.TEXT
            c.line(start, base, px, py, tint, 0.9)
            c.dot(px, py, 2.7, tint)
            c.hit(px - 6, py - 6, 12, 12, *cmd)


def draw(c, ctx):
    s = ctx.scene
    p = s.bae
    w, h = c.width, c.height
    bg = ui.PANEL
    c.rect(0, 0, w, h, bg)
    from . import motion_dock, motion_ink

    if motion_dock.header(c, ctx):
        return
    c.rect(0, 27, w, 46, ui.TOP)
    from .timeline import display_hex

    fill = motion_ink.active(s, False)[2]
    c.rect(12, 39, 20, 20, display_hex(fill.values()))
    c.stroke(12, 39, 20, 20, ui.DIM, 0.8)
    c.label(43, 40, s.name, ui.TEXT, 13, w - 54)
    c.label(
        43,
        59,
        f"{num((s.frame_end - s.frame_start + 1) / rate(s))} 秒    {num(rate(s))} 帧/秒    {s.render.resolution_x}×{s.render.resolution_y}",
        ui.DIM,
        10,
        w - 48,
    )
    c.hit(0, 28, w, 44, "settings")
    c.hit(8, 34, 28, 29, "motion_page", "COLOR")
    fav_h = 28 if p.motion_shortcuts and p.motion_fast else 0
    room = h - fav_h
    side = max(54, min((w - 30) * 0.48, (room - 190) * 0.48, 150))
    x = min(12, w * 0.032)
    y = 83
    if p.motion_graph:
        graph(
            c,
            x if p.motion_anchor else (w - side) * 0.5,
            y,
            side,
            side,
            "user",
            (p.ease_out * 0.01, p.ease_in * 0.01),
            heights=p.ease_heights,
        )
    ax, ex = x + side + 14, w - x - 8
    if not p.motion_graph:
        ax, ex = (w - side) * 0.5, (w + side) * 0.5
    if p.motion_anchor and p.anchor_range != "LAYER":
        c.label(
            (ax + ex) * 0.5,
            y + side + 6,
            "合成" if p.anchor_range == "COMP" else "选区",
            ui.DIM,
            9.2,
            ex - ax,
            "CENTER",
        )
    for i in range(9 if p.motion_anchor else 0):
        xx = ax + (ex - ax) * (i % 3) * 0.5
        yy = y + 9 + (side - 18) * (i // 3) * 0.5
        cmd = ("snap", i)
        rx, ry = min(16, (ex - ax) * 0.24), min(15, side * 0.16)
        c.dot(xx, yy, min(7.2, rx * 0.6), ui.ACCENT if i == p.anchor_pick else ui.WIDGET if c.hover == cmd else ui.FIELD)
        if i == p.anchor_pick:
            c.dot(xx, yy, min(3.4, rx * 0.4), ui.SELECT_TEXT)
        c.hit(xx - rx, yy - ry, 2 * rx, 2 * ry, *cmd)
    y += (side + 22) if p.motion_graph or p.motion_anchor else 12
    for name, label, limit in [
        ("ease_in", "缓入", 100),
        ("ease_out", "缓出", 100),
        ("stagger", "间隔", 60),
    ]:
        if not p.motion_sliders:
            break
        val = getattr(p, name)
        c.label(13, y, label, ui.TEXT, 10.8)
        left = 50
        right = w - 56
        c.rounded(left, y - 6.5, right-left, 13, ui.WIDGET_EDGE, 3)
        c.rounded(left+.7, y - 5.8, right-left-1.4, 11.6, ui.FIELD, 2.5)
        px = left + min(1, val / limit) * (right - left)
        c.rounded(left+.7, y-5.8, max(0,px-left-1.4), 11.6, ui.ACCENT, 2.5)
        c.rounded(max(left,min(px-2,right-4)), y-5.3, 4, 10.6, ui.TEXT, 1.8)
        c.hit(left - 6, y - 10, right - left + 12, 20, "motion_value", name, left, right, limit)
        from . import toolbar
        from .timeline import value_field

        ch = toolbar.setting(p, name)
        value_field(c, w - 49, y, 44, toolbar.OPTIONS, name, ch, 0, val, bg)
        y += min(30, max(23, (room - y - 95) / 3))
    y += motion_dock.favorites(c, p, y - 5)
    controls = [
        ("UI_NULL", "空对象", "null"),
        ("UI_STAGGER", "错开图层", "stagger"),
        ("UI_EASE", "应用缓动", "curve"),
    ]
    for i, (glyph, name, op) in enumerate(controls):
        cx = w * (i + 0.5) / 3
        tall = y + 52 < h - 39
        cmd = (op, "user") if op == "curve" else (op,)
        if tall:
            c.rounded(w*i/3+5, y-2, w/3-10, 44, ui.HOVER if c.hover == cmd else ui.TOP, 3)
            c.icon(cx, y + 12, glyph, ui.BLUE if c.hover == cmd else ui.TEXT, 19)
        c.label(
            cx,
            y + (35 if tall else 9),
            name,
            ui.BLUE if c.hover == cmd else ui.TEXT,
            10.6,
            w / 3 - 6,
            "CENTER",
        )
        c.hit(w * i / 3, y - 2, w / 3, 45 if tall else 21, *cmd)
    if p.motion_strip and y + 111 < h:
        strip = h - 76
        start, end = s.frame_start, s.frame_end + 1
        if s.use_preview_range:
            start, end = s.frame_preview_start, s.frame_preview_end + 1
        length = max(1, end - start - 1)
        c.rect(5, strip, w - 10, 37, ui.BG)
        c.rect(5, strip, w - 10, 7, ui.RULER)
        c.rounded(5, strip + 8, w - 10, 13, ui.ACCENT, 2)
        if c.retained:
            c.motion_strip = strip, start, length
        else:
            px = 6 + (w - 12) * min(1, max(0, (s.frame_current - start) / length))
            c.rect(px, strip + 4, 1, 32, ui.BLUE)
        for i in range(41):
            size = 8 if i % 5 == 0 else 4
            c.rect(6 + (w - 12) * i / 40, strip + 37 - size, 0.9, size, "222222")
        for edge in (5, w - 6):
            c.rect(edge, strip - 3, 1, 40, ui.DIM)
        c.hit(4, strip - 4, w - 8, 41, "motion_seek", start, length)
    c.rect(0, h - 36, w, 36, ui.PANEL)
    step = min(29, (w - 12) / 6)
    for i, mode in enumerate(("linear", "in", "ease", "slow", "out", "hold")):
        x = (w - 6 * step) * 0.5 + i * step
        graph(c, x + 2.5, h - 29, step - 5, 21, mode)
        c.stroke(x + 2, h - 29, step - 4, 21, ui.BLUE if c.hover == ("curve", mode) else "777777", 0.7)
        c.hit(x, h - 34, step, 33, "curve", mode)
    if c.role == "MOTION":
        c.stroke(0, 0, w, h, ui.LINE if c.hover else ui.BORDER, 0.74)
