# SPDX-License-Identifier: GPL-3.0-or-later
"""Choose solved features in the composition and edit them like timeline points."""

import numpy as np

from . import canvas, film, layerfx, model, shot, tracking, workspace
from . import feature_edits as edits

lasso = {}


def active(ctx, row):
    if not row or not row.obj or not row.obj.get("bae_tracker") or not ctx.region_data:
        return
    p = ctx.scene.bae
    if p.tab != "FX" or p.tool:
        return
    focus = p.fx_focus
    for m in sorted(row.obj.modifiers, key=lambda m: "m:" + m.name != focus):
        if layerfx.kind_of(m) not in tracking.KINDS or not m.show_viewport:
            continue
        result = shot.get(m.node_group)
        if not result:
            continue
        opts = tracking.values(m, ctx.scene.frame_current_final)
        if opts.get("显示跟踪点"):
            return m, result, opts


class Points:
    def __init__(self, ctx, row, m, result, opts):
        from . import camera_solve, point_tools

        self.m, self.result = m, result
        self.kind = layerfx.kind_of(m)
        self.c = canvas.Canvas(ctx, "POINTS")
        self.radius = opts.get("跟踪点大小", 2.0)
        self.selection = edits.selection(m.node_group)
        self.default = None
        self.size = np.asarray(row.obj["bae_size"])
        self.origin = np.asarray(point_tools.anchor(row.obj))
        self.matrix = np.asarray(ctx.region_data.perspective_matrix @ row.obj.matrix_world)
        i = self.i = result.index(film.frame_at(ctx.scene, row, ctx.scene.frame_current_final))
        samples = result.samples(i)
        ids, coords = samples[:, 0].astype(int), samples[:, 1:]
        self.solved = (
            self.kind == tracking.CAMERA and opts.get("跟踪点类型", 1) == 1 and "xyz" in result.data
        )
        if self.solved:
            ids = result.data["solved_ids"]
            coords = camera_solve.projected(result, i)
            if not self.selection:
                try:
                    j = camera_solve.choose(result, i, (opts["定位点"][:2] / self.size + 0.5) * result.size)
                    self.default = int(ids[j])
                except ValueError:
                    pass
            valid = edits.visible(result, i)
            ids, coords = ids[valid], coords[valid]
        if self.kind == tracking.STABILIZE and opts.get("目标", 1) <= 2:
            data = tracking.solved(ctx.scene, row, m)
            if data:
                view = result.view(*data[6])
                scale = 1.0
                if opts.get("目标", 1) == 1:
                    scale = opts["附加缩放"] * 0.01
                    if opts["取景"] == 3:
                        scale *= view.scale(opts["最大缩放"] * 0.01, opts.get("动作安全边距", 0) * 0.01)
                coords = view.plane(coords, i, 1, 1, scale)[0]
        screen = self.screen(coords)
        shown = (
            np.isfinite(screen).all(axis=1)
            & (coords >= 0).all(axis=1)
            & (coords < result.size).all(axis=1)
            & (screen >= 0).all(axis=1)
            & (screen < (self.c.width, self.c.height)).all(axis=1)
        )
        self.ids, self.points = ids[shown], screen[shown]

    def screen(self, coords):
        local = (coords / self.result.size - 0.5) * self.size
        world = np.c_[local, np.zeros(len(local))] - self.origin
        clip = np.c_[world, np.ones(len(local))] @ self.matrix.T
        norm = clip[:, :2] / np.where(clip[:, 3:] > 1.0e-7, clip[:, 3:], np.nan)
        return (norm * [0.5, -0.5] + 0.5) * [self.c.width, self.c.height]

    def bullseye(self):
        from . import structure

        if not self.solved or len(self.selection) < 3:
            return
        result = self.result
        d = result.data
        try:
            xyz = d["xyz"][edits.indices(result, self.selection)]
            center, axes = edits.frame(xyz)
        except (ValueError, np.linalg.LinAlgError):
            return
        radius = np.clip(np.mean(np.linalg.norm(xyz - center, axis=1)) * 0.44, 0.035, 0.17) * max(
            0.1, center[2]
        )
        phase = np.linspace(0.0, np.pi * 2, 49)
        circle = np.c_[np.cos(phase), np.sin(phase)] @ axes[:, :2].T
        for ratio, color in ((1.0, "fc674f"), (0.8, "ececec"), (0.58, "fc674f"), (0.18, "fc674f")):
            pos = center + circle * radius * ratio
            i = self.i
            picture = structure.reprojection(
                pos, d["rotation"][i], d["translation"][i], d["solve"][1] * d["zoom"][i], result.size
            )
            pts = self.screen(picture)
            if np.isfinite(pts).all() and np.max(abs(pts)) < max(self.c.width, self.c.height) * 3:
                for a, b in zip(pts, pts[1:]):
                    self.c.line(*a, *b, color, 1.5)

    def draw(self):
        c = self.c
        self.bullseye()
        selected = set(self.selection)
        # Selected markers always render last even when points overlap.
        indices = sorted(
            range(len(self.ids)), key=lambda j: self.ids[j] in selected or self.ids[j] == self.default
        )
        for j in indices:
            uid, (u, v) = self.ids[j], self.points[j]
            active = uid in selected or uid == self.default
            r = self.radius + (2 if active else 0)
            c.dot(u, v, r + 1, "142331")
            c.dot(u, v, r, "ff942f" if active else "67d3ff")
        if c.id in lasso:
            path = lasso[c.id]
            for a, b in zip(path, path[1:]):
                c.line(*a, *b, "ececec", 1.1)
            if len(path) > 2:
                c.line(*path[-1], *path[0], "77bdff", 1.0)
        c.finish()

    def candidates(self, xy):
        if not len(self.points):
            return ()
        dist = np.linalg.norm(self.points - xy, axis=1)
        first = dist.min()
        if first > max(7.0, self.radius + 3):
            return ()
        radius = max(first, self.radius + 1)
        return tuple(int(self.ids[k]) for k in np.argsort(dist, kind="stable") if dist[k] <= radius)

    def nearest(self, xy, cycle=False):
        candidates = self.candidates(xy)
        if not candidates:
            return None
        if cycle and len(self.selection) == 1 and self.selection[0] in candidates:
            return candidates[(candidates.index(self.selection[0]) + 1) % len(candidates)]
        return candidates[0]

    def menu(self, ctx):
        name = self.m.name
        camera = self.kind == tracking.CAMERA
        can_set = self.solved and len(self.selection) >= 3
        grounded = "ground" in self.result.data

        def popup(menu, context):
            def item(title, task):
                op = menu.layout.operator("bae.action", text=title)
                op.action, op.uid, op.option = "track", name, task

            if camera:
                item("创建空对象", "landmark")
                item("创建纯色", "solid")
                item("创建文字", "text")
                if can_set:
                    item("设定地面和原点", "ground")
                if grounded:
                    item("重置地面和原点", "clear_ground")
                menu.layout.separator()
            item("删除所选跟踪点", "drop")

        ctx.window_manager.popup_menu(popup, title=f"已选 {len(self.selection)} 个跟踪点")


def event(op, ctx, e):
    from . import commands

    row = model.active(ctx.scene)
    if not row or row.locked or ctx.scene.bae.pointer != "SELECT" or ctx.screen.is_animation_playing:
        return
    data = active(ctx, row)
    if not data or layerfx.kind_of(data[0]) not in {tracking.CAMERA, tracking.STABILIZE}:
        return
    m = data[0]
    chosen = edits.selection(m.node_group)
    if e.type in {"ESC", "DEL"}:
        if not chosen:
            return
        if e.type == "DEL":
            return commands.run(ctx, ("track", m.name, "drop"), op.report)
        edits.select(m.node_group, ())
        workspace.redraw(ctx)
        return {"FINISHED"}
    view = Points(ctx, row, *data)
    xy = view.c.coords(e.mouse_region_x, e.mouse_region_y)
    if not 45 < xy[1] < view.c.height - 21:
        return
    nearest = view.nearest(xy, cycle=e.type == "LEFTMOUSE" and not e.shift)
    if e.type == "RIGHTMOUSE":
        if nearest is None and not chosen:
            return
        if nearest is not None and nearest not in chosen and len(chosen) < 3:
            edits.select(m.node_group, (nearest,))
            view.selection = (nearest,)
        from . import input
        workspace.redraw(ctx)
        return input.click_action(op, ctx, e, ("track_menu",), op.report)
    if e.alt:
        return
    if e.shift:
        op.track_pick = (row.name, m.name, m.node_group.get("bae_shot_id"), view.c.id, nearest)
        lasso[view.c.id] = [xy]
        ctx.window_manager.modal_handler_add(op)
        return {"RUNNING_MODAL"}
    if nearest is not None:
        edits.select(m.node_group, (nearest,))
    elif chosen:
        edits.select(m.node_group, ())
    else:
        return
    workspace.redraw(ctx)
    return {"FINISHED"}


def show_menu(ctx):
    row = model.active(ctx.scene)
    data = active(ctx, row) if row and not row.locked else None
    if data and layerfx.kind_of(data[0]) in {tracking.CAMERA, tracking.STABILIZE}:
        Points(ctx, row, *data).menu(ctx)


def modal(op, ctx, e):
    from . import feature_track as ft

    uid, name, shot_id, area, nearest = op.track_pick
    row = model.active(ctx.scene)
    data = active(ctx, row)
    path = lasso.get(area)
    if (
        not path
        or not data
        or uid != row.name
        or data[0].name != name
        or data[0].node_group.get("bae_shot_id") != shot_id
        or e.type in {"ESC", "RIGHTMOUSE", "WINDOW_DEACTIVATE"}
    ):
        lasso.pop(area, None)
        workspace.redraw(ctx)
        return {"CANCELLED"}
    if e.type == "MOUSEMOVE":
        c = canvas.current(ctx)
        if c:
            xy = c.coords(e.mouse_region_x, e.mouse_region_y)
            if (xy[0] - path[-1][0]) ** 2 + (xy[1] - path[-1][1]) ** 2 > 4:
                path.append(xy)
            ctx.area.tag_redraw()
    if e.type == "LEFTMOUSE" and e.value == "RELEASE":
        lasso.pop(area, None)
        view = Points(ctx, row, *data)
        chosen = list(view.selection)
        if len(path) >= 3:
            chosen.extend(view.ids[ft.contained(view.points, path)])
        elif nearest is not None:
            if nearest in chosen:
                chosen.remove(nearest)
            else:
                chosen.append(nearest)
        edits.select(view.m.node_group, chosen)
        workspace.redraw(ctx)
        return {"FINISHED"}
    return {"RUNNING_MODAL"}
