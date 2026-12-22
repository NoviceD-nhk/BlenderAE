# SPDX-License-Identifier: GPL-3.0-or-later
"""One Blender undo boundary per click/drag, no persistent modal event capture."""

import sys
import time

import bpy
from bpy.props import BoolProperty, EnumProperty

from . import animation, commands, engine, inline, markers, model, workspace
from . import canvas as ui
from .commands import OK, UI
from .dialogs import finish
from .timing import Span, nearest, timeline_bounds

maps = []
previous = {}
NAMED_DIGITS = dict(zip("ZERO ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE".split(), "0123456789"))
NAMED_DIGITS.update({f"NUMPAD_{i}": str(i) for i in range(10)})
NAMED_DIGITS.update({"PERIOD": ".", "COMMA": ".", "MINUS": "-", "NUMPAD_PERIOD": ".", "NUMPAD_MINUS": "-"})


def point(ctx, event, c):
    return c.coords(event.mouse_x - ctx.region.x, event.mouse_y - ctx.region.y)


def target_at(ctx, event):
    for a in ctx.screen.areas:
        reg = workspace.region(a)
        if (
            reg
            and reg.x <= event.mouse_x < reg.x + reg.width
            and reg.y <= event.mouse_y < reg.y + reg.height
        ):
            if a.type == "NODE_EDITOR":
                return "node", None
            if a.type == "VIEW_3D":
                return "preview", None
            c = ui.views.get(a.as_pointer())
            if c:
                x, y = c.coords(event.mouse_x - reg.x, event.mouse_y - reg.y)
                if c.role == "TIME":
                    return "time", next((uid for low, high, uid in c.row_hits if low <= y < high), None)
                if c.role == "LEFT":
                    return "inspector", None
    return None, None


def do_scroll(p, c, value):
    scroll = max(0, min(round(value), c.max_scroll))
    if c.role == "TIME":
        p.scroll = int(scroll)
    elif c.role == "LEFT":
        p.inspector_scroll = int(scroll)
    elif c.role == "RIGHT":
        if getattr(c, "fonts", False):
            p.font_scroll = int(scroll)
        else:
            p.library_scroll = int(scroll)


def get_scroll(p, c):
    if getattr(c, "fonts", False):
        return min(c.max_scroll, p.font_scroll)
    return min(
        c.max_scroll,
        {"TIME": p.scroll, "LEFT": p.inspector_scroll, "RIGHT": p.library_scroll}.get(c.role, 0),
    )


def keyboard(ctx, event):
    k = event.type
    from . import toolbar

    last = previous.pop("property", None)
    if k == "T" and inline.primary(event) and event.alt and event.shift:
        return ("type_text",)
    if k == "T" and inline.primary(event) and not event.alt and not event.shift:
        return ("viewer", "TEXT")
    if k == "F" and inline.primary(event) and not event.shift and not event.alt:
        return ("layer_search" if workspace.role(ctx.area) == "TIME" else "search",)
    if event.oskey and not event.ctrl:
        # Let Blender handle native Command shortcuts such as undo and save.
        return None
    if k in {"A", "P", "S", "R", "T", "M", "L", "F"} and event.alt and event.shift and not event.ctrl:
        return ("prop_key", {"M": "H", "L": "D"}.get(k, k))
    if k in {"SLASH", "NUMPAD_SLASH"} and event.ctrl:
        return ("source_place",)
    if k == "H" and event.ctrl and event.shift:
        return ("viewer", "BOUNDS")
    if k in toolbar.CONTROL and event.ctrl and not event.shift and not event.alt:
        return ("viewer", toolbar.CONTROL[k])
    if k in toolbar.KEYS and not event.ctrl and not event.alt and not event.shift:
        return ("viewer", toolbar.KEYS[k])
    if k == "ESC" and (ctx.scene.bae.pointer != "SELECT" or ctx.scene.bae.tool):
        return ("viewer", "SELECT")
    if k == "F4" and not event.ctrl and not event.alt:
        return ("parent_column" if event.shift else "columns",)
    if k == "F2" and not event.ctrl and not event.alt:
        return ("clear_parts" if event.shift else "select_none",)
    if k == "NUMPAD_ASTERIX":
        return ("edit_mark" if event.alt else "new_mark",)
    if event.alt and k in {"LEFT_ARROW", "RIGHT_ARROW"} and ui.key_selection:
        return ("key_nudge", (-1 if k == "LEFT_ARROW" else 1) * (10 if event.shift else 1))
    if k in {"J", "K"} and not event.ctrl and not event.alt:
        return ("key_jump", 1 if k == "K" else -1)
    if k == "F3" and not event.ctrl and not event.alt:
        return ("graph",) if event.shift else ("tab", "PROJECT" if ctx.scene.bae.tab == "FX" else "FX")
    if k == "F9" and event.shift:
        return ("ease_out" if event.ctrl else "ease_in",)
    if k == "ACCENT_GRAVE":
        return ("expand_all" if event.ctrl else "full",)
    if event.ctrl:
        if k == "R" and event.alt and not event.shift:
            return ("reverse_layer",)
        if k == "COMMA" and event.shift != event.alt:
            return ("stretch_edge", "in" if event.shift else "out")
        if event.shift and event.alt and k in {"E", "F"}:
            return ("repeat", "E" if k == "E" else "P")
        if event.shift and k == "E":
            return ("remove_effects",)
        if k in {"UP_ARROW", "DOWN_ARROW"}:
            return (
                "layer_reorder" if event.alt else "layer_select",
                -1 if k == "UP_ARROW" else 1,
                event.shift,
            )
        if k == "L" and not event.alt:
            return ("unlock_all" if event.shift else "lock_layers",)
        if k == "V" and event.shift and event.alt:
            return ("layer_eyes",)
        if k == "T" and event.shift and not event.alt:
            return ("tab", "FX")
        if k in {"C", "X"} and not event.shift and not event.alt:
            if ui.key_selection:
                return ("key_cut" if k == "X" else "key_copy",)
            return ("layer_cut" if k == "X" else "layer_copy",)
        if k == "V":
            from . import fx_clip, keys, layer_clip

            if not event.shift and layer_clip.clipboard:
                return ("layer_here" if event.alt else "layer_paste",)
            if event.alt:
                return None

            if not event.shift and fx_clip.clipboard:
                return ("fx_stack", "paste")
            if keys.clipboard:
                return ("key_reverse" if event.shift else "key_paste",)
        if k == "D":
            return ("split" if event.shift else "duplicate",)
        if k == "C" and event.shift:
            return ("nest",)
        if k == "Y":
            if event.shift:
                return ("null" if event.alt else "layer_settings",)
            return ("adjust" if event.alt else "solid",)
        if k == "I":
            return ("load",)
        if k == "A":
            return ("select_none" if event.shift else "all",)
        if k == "K":
            return ("settings",)
        if k in {"M", "T"} and event.alt:
            return ("remap",)
        if k == "LEFT_ARROW":
            return ("step", -1)
        if k == "RIGHT_ARROW":
            return ("step", 1)
        return None
    if k == "X" and not event.alt and not event.shift:
        return ("layer_reveal",)
    if event.alt and k in {"HOME", "END"}:
        return ("align_start" if k == "HOME" else "align_end",)
    if k in {"A", "P", "S", "R", "T", "U", "E", "M", "L", "F"} and not event.alt:
        now = time.monotonic()
        scene = ctx.scene
        doubles = {"U": "Q", "E": "X", "L": "W", "T": "O", "R": "M", "P": "I", "M": "V", "S": "z"}
        if k in doubles:
            from . import property_groups

            if last and last[:2] == (scene.session_uid, k) and now - last[2] < 0.5:
                if k == "S":
                    return ("prop_solo", last[4], last[3])
                return ("props", doubles[k], event.shift, last[3])
            rows = model.selection(scene) or scene.bae.layers
            previous["property"] = (
                scene.session_uid,
                k,
                now,
                {r.name: r.expanded for r in rows},
                property_groups.choices(scene) if k == "S" else {},
            )
        return ("props", {"L": "D", "M": "H"}.get(k, k), event.shift)
    if k in {"LEFT_BRACKET", "RIGHT_BRACKET"}:
        side = "in" if k == "LEFT_BRACKET" else "out"
        return (side if event.alt else "align_" + side,)
    if event.alt:
        return None
    return {
        "SPACE": ("play",),
        "LEFT_ARROW": ("step", -1),
        "RIGHT_ARROW": ("step", 1),
        "PAGE_UP": ("step", -1),
        "PAGE_DOWN": ("step", 1),
        "DEL": ("delete",),
        "BACK_SPACE": ("delete",),
        "B": ("work", "in"),
        "N": ("work", "out"),
        "F9": ("ease",),
        "RET": ("layer_settings",),
        "NUMPAD_ENTER": ("layer_settings",),
        "ESC": ("select_none",),
        "NUMPAD_0": ("camera_view",),
        "HOME": ("fit",),
        "EQUAL": ("zoom", 1),
        "MINUS": ("zoom", -1),
    }.get(k)


def start_drag(op, ctx, event, c, cmd, x, y):
    p = ctx.scene.bae
    op.widget = None
    if cmd[0] in {"dial", "range_stop", "level_stop"}:
        op.widget = (cmd[0], *cmd[4:])
        cmd = ("value", *cmd[1:4])
    op.cmd = cmd
    op.start_x, op.start_y = x, y
    op.last_x, op.last_y = x, y
    op.origin_x, op.origin_y = ctx.region.x, ctx.region.y
    op.c = c
    op.press = event.type
    op.moved = False
    op.entry = False
    op.start_frame = ctx.scene.frame_current
    op.start_scroll = get_scroll(p, c)
    op.start_view = c.track.first if c.track else 0
    op.start_zoom = p.zoom
    op.start_split = p.split
    op.work = (ctx.scene.use_preview_range, ctx.scene.frame_preview_start, ctx.scene.frame_preview_end)
    op.origins = {}
    op.target = None
    k = cmd[0]
    if k == "pan" and getattr(c, "graph", None) and x >= c.track.left:
        op.graph_range = (p.graph_center, p.graph_span)
    if k == "mark":
        if cmd[1] and p.layers[cmd[1]].locked:
            return UI
        op.original_mark = markers.lookup(ctx.scene, *cmd[1:])
        if not op.original_mark:
            return UI
    elif k == "shot_cut":
        from . import sequences
        op.origins = sequences.cut_snapshot(p, cmd[1], cmd[2])
    elif k in {"bar", "trim", "stretch"}:
        row = p.layers[cmd[1]]
        if row.locked:
            return UI
        if k == "stretch":
            ui.key_selection.clear()
            if not row.selected:
                model.select(ctx.scene, row)
        rows = model.selection(ctx.scene, unlocked=True) if k in {"bar", "stretch"} else [row]
        op.origins = {r.name: Span.read(r) for r in rows}
        op.span_snapshot = None
        if k == "stretch":
            from . import sequences
            groups = [r.name for r in rows if r.collection]
            if groups:
                op.span_snapshot = sequences.cut_snapshot(p, *groups)
    elif k == "value":
        op.start_frame += ctx.scene.frame_subframe
        if cmd[1]:
            row = p.layers[cmd[1]]
            if row.locked:
                return UI
            ch = animation.resolve(row, cmd[2])
        else:
            from . import toolbar

            ch = toolbar.setting(p, cmd[2])
        values = ch.values()
        op.val = values[ch.indices.index(cmd[3])]
        op.scale_start = None
        if cmd[1] and cmd[2] == "S" and row.scale_linked:
            driven = {f.array_index for f in ch.drivers()}
            editable = {i: v for i, v in zip(ch.indices, values) if i not in driven}
            # A zero axis can recover without disturbing the remaining nonzero axes.
            op.scale_start = {cmd[3]: 0.0} if not op.val and any(editable.values()) else editable
        op.step = ch.step
        if op.widget:
            if ch.drivers(cmd[3]):
                return UI
            op.origin_angle = ch.lower
            ui.drag["band"] = cmd[2]
        op.temp = op.val
        op.oldkeys = {
            f.array_index: (pt.co.y, pt.interpolation, pt.handle_left.copy(), pt.handle_right.copy())
            for f, pt in ch.keys_at(op.start_frame)
        }
        op.axes = [f.array_index for f in ch.fcurves()]
    elif k == "marquee":
        op.prior_keys = set(ui.key_selection)
        op.prior_target = ui.key_selection.target
        op.initial_keys = op.prior_keys if event.shift else set()
    elif k == "grade_range":
        from . import grade_hsl

        if p.layers[cmd[1]].locked:
            return UI
        op.tone_edit = grade_hsl.Edit(ctx, cmd)
    elif k in {"grade_wheel", "grade_light"}:
        from . import grade_widgets

        if p.layers[cmd[1]].locked:
            return UI
        op.tone_edit = grade_widgets.Edit(ctx, cmd, x, y, op.double)
    elif k == "select_plot":
        from . import lumetri_curves

        if p.layers[cmd[1]].locked:
            return UI
        if event.ctrl or event.alt:
            return commands.run(ctx, ("tone_action", cmd[2], "select_remove", cmd[3], cmd[4]), op.report)
        if op.double and cmd[4] >= 0:
            return commands.run(ctx, ("tone_action", cmd[2], "select_reset", cmd[3], cmd[4]), op.report)
        op.tone_edit = lumetri_curves.Edit(ctx, cmd, x, y)
    elif k == "tone_plot":
        from . import curve_editor

        if p.layers[cmd[1]].locked:
            return UI
        if event.ctrl:
            return commands.run(ctx, ("tone_action", cmd[2], "remove", cmd[3], cmd[4]), op.report)
        op.tone_edit = curve_editor.Edit(ctx, cmd, x, y)
    elif k in {"graph_key", "graph_handle"}:
        from . import curve_edit, keys

        row = p.layers.get(cmd[1])
        if not row or row.locked or not getattr(c, "graph", None):
            return UI
        hit = tuple(cmd[1:4])
        selected = set(ui.key_selection)
        if k == "graph_key" and event.shift and hit in selected:
            keys.highlight(ctx.scene, selected - {hit})
            workspace.redraw(ctx)
            return UI
        if hit not in selected and not event.shift:
            selected.clear()
        selected.add(hit)
        keys.highlight(ctx.scene, selected)
        op.curve_edit = curve_edit.Edit(ctx.scene, c, cmd, event.alt)
    elif k == "key":
        from . import keys

        row = p.layers[cmd[1]]
        if row.locked:
            return UI
        hit = tuple(cmd[1:])
        ui.key_selection.target = None
        if not event.shift and hit not in ui.key_selection:
            ui.key_selection.clear()
        if event.shift and hit in ui.key_selection:
            ui.key_selection.discard(hit)
            return UI
        ui.key_selection.add(hit)
        keys.highlight(ctx.scene, set(ui.key_selection))
        op.retime = keys.Retime(ctx.scene, ui.key_selection)
        op.alt_scale = event.alt
        op.shift_select = event.shift
    elif k == "source_seek":
        from . import footage

        op.old_source = p.source_frame
        footage.stop()
        footage.seek(ctx, source_frame(cmd, x))
    elif k == "effect":
        ui.drag["item"] = cmd[1]
    elif k in {"scrub", "motion_seek"}:
        from . import native_stack

        native_stack.begin(ctx)
        ui.drag["seek"] = {"scene": ctx.scene.session_uid}
        seek(ctx, op, x)
    elif k == "zoom_slider":
        set_zoom_slider(ctx, c, x)
    elif k == "motion_color_drag":
        from . import motion_color

        try:
            op.motion_drag = motion_color.Drag(ctx.scene, cmd)
            op.motion_drag.move(ctx.scene, x, y)
        except ValueError as exc:
            op.report({"WARNING"}, str(exc))
            return UI
    elif k == "motion_value":
        op.initial = getattr(p, cmd[1])
        if len(cmd) == 5:
            set_motion(p, cmd, x)
    ctx.window_manager.modal_handler_add(op)
    workspace.redraw(ctx)
    return {"RUNNING_MODAL"}


def source_frame(cmd, x):
    _, left, width, n = cmd
    return min(n - 1, max(0, nearest((x - left) / max(1, width) * n)))


def set_motion(p, cmd, x):
    _, key, start, end, limit = cmd[:5]
    # The right tangent is measured towards the left.
    if start != end:
        fraction = max(0, min(1, (x - start) / (end - start)))
        value = round(fraction * limit) if key == "stagger" else round(fraction * limit, 1)
        setattr(p, key, value)


def set_zoom_slider(ctx, c, x):
    s = ctx.scene
    fraction = max(0, min(1, (x - c.track.left - 18) / 54))
    first, stop = timeline_bounds(s)
    z = max(1, (stop - first) / 3) ** fraction
    commands.zoom(ctx, z / s.bae.zoom)


def seek(ctx, op, x, *, defer=False):
    s = ctx.scene
    c = op.c
    if op.cmd[0] == "motion_seek":
        t = op.cmd[1] + round(max(0, min(1, (x - 6) / max(1, c.width - 12))) * op.cmd[2])
    else:
        first, stop = timeline_bounds(s)
        t = max(first, min(stop - 1, c.track.frame(x)))
    if defer:
        # Consume only the newest pointer position in an event-loop turn.
        # A release/cancel replaces the token and discards any outstanding seek.
        request = ui.drag["seek"]
        queued = "frame" in request
        request["frame"] = t
        if not queued:
            def flush():
                ctx = bpy.context
                if ui.drag.get("seek") is request and ctx.scene.session_uid == request["scene"]:
                    set_time(ctx, request.pop("frame"))

            workspace.later(flush, 0)
        return
    set_time(ctx, t)


def set_time(ctx, t):
    from . import live_mix

    s = ctx.scene
    if t != s.frame_current or s.frame_subframe:
        live_mix.seek(s, t)


def write_linked_scale(op, ch, shown):
    # Always use the press-time proportions, even when the drag crosses zero.
    start = op.scale_start
    ratio = None
    if op.val:
        limit = ch.upper / max(abs(v) for v in start.values())
        ratio = max(-limit, min(limit, shown / op.val))
    for axis, value in start.items():
        ch.set(axis, shown if ratio is None else value * ratio)
    # Key only armed axes, after all the new values have been applied.
    if len(op.axes) == len(start) == len(ch.indices):
        ch.insert(op.start_frame)
    else:
        for axis in op.axes:
            if axis in start:
                ch.insert(op.start_frame, axis)


def write_value(op, ctx, shown):
    _, uid, tag, i = op.cmd
    if not uid:
        from . import toolbar

        toolbar.setting(ctx.scene.bae, tag).set(i, shown)
        workspace.redraw(ctx)
        return
    r = ctx.scene.bae.layers[uid]
    ch = animation.resolve(r, tag)
    if op.scale_start:
        write_linked_scale(op, ch, shown)
    else:
        ch.set(i, shown)
        ch.auto(op.start_frame, i)
    # Avoid a scene frame_set and media re-decode on every mouse move.
    ch.owner.update_tag()
    if r.obj and r.obj.get("bae_tracker") and tag.startswith("mod:"):
        from . import feature_edits, tracking

        if ch.label == "定位点":
            feature_edits.manual(r, tag)
        tracking.refresh(ctx.scene, r)
    if r.obj and r.obj.get("bae_sim") and tag.startswith("mod:"):
        from . import simgeo

        simgeo.refresh(ctx.scene, r)
    from . import layer_stack

    layer_stack.interactive(ctx, r)
    workspace.redraw(ctx)


def move(op, ctx, event, x, y):
    kind = op.cmd[0]
    s = ctx.scene
    p = s.bae
    c = op.c
    dx, dy = x - op.start_x, y - op.start_y
    if max(abs(dx), abs(dy)) > 2 or kind == "scrub":
        op.moved = True
    if not op.moved or op.entry:
        return
    if kind in {"parent_wire", "pick_parent"}:
        from . import timeline

        uid = op.cmd[1]
        target = timeline.parent_target(c, p.layers, uid, x, y)
        ui.drag["parent_wire"] = (uid, op.start_x, op.start_y, x, y, target)
    elif kind == "source_seek":
        from . import footage

        footage.seek(ctx, source_frame(op.cmd, x))
    elif kind == "effect":
        from . import fx_stack

        fx_stack.insertion(ctx, event)
    elif kind == "fx_header":
        from . import fx_stack

        fx_stack.hover(op, ctx, x, y)
    elif kind == "source":
        from . import project_ops

        project_ops.move(op, ctx, event)
    elif kind == "value":
        if op.widget:
            from . import tone_widgets

            write_value(op, ctx, tone_widgets.drag(op, event, x, y))
        else:
            scale = 0.1 if event.shift else (10 if event.ctrl else 1)
            op.temp += (x - op.last_x) * op.step * scale
            write_value(op, ctx, op.temp)
    elif kind == "mark":
        m = op.original_mark
        frame = nearest(m["time"] + dx / c.track.px)
        markers.write(s, op.cmd[1], frame, m["comment"], m["duration"], m["color"], m["id"], replace=False)
        s.frame_set(s.frame_current)
    elif kind in {"scrub", "motion_seek"}:
        seek(ctx, op, x, defer=True)
        return
    elif kind == "divider":
        p.split = op.start_split + dx / c.width
    elif kind == "zoom_slider":
        set_zoom_slider(ctx, c, x)
    elif kind == "motion_color_drag":
        op.motion_drag.move(s, x, y)
    elif kind == "motion_value":
        set_motion(p, op.cmd, x)
    elif kind == "navigator":
        first, stop = timeline_bounds(s)
        n = stop - first
        delta = dx * n / max(1, c.track.right - c.track.left)
        a, b = op.start_view, op.start_view + n / op.start_zoom
        if op.cmd[1] == "in":
            a = max(first, min(b - min(n, 3), a + delta))
        elif op.cmd[1] == "out":
            b = min(stop, max(a + min(n, 3), b + delta))
        else:
            delta = max(first - a, min(stop - b, delta))
            a, b = a + delta, b + delta
        p.zoom = n / max(0.01, b - a)
        p.view_start = a
    elif kind == "scroll":
        do_scroll(p, c, op.start_scroll + dy * op.cmd[2] / max(1, op.cmd[1]))
    elif kind == "pan":
        if hasattr(op, "graph_range"):
            p.graph_span = c.graph.span
            p.graph_center = c.graph.center + dy / c.graph.pixels
        else:
            do_scroll(p, c, op.start_scroll - dy)
        if c.track:
            first, stop = timeline_bounds(s)
            last = stop - (stop - first) / p.zoom
            p.view_start = max(first, min(last, op.start_view - dx / c.track.px))
    elif kind == "work":
        commands.set_work(s, op.cmd[1], c.track.frame(x) - (op.cmd[1] == "out"))
    elif kind == "select":
        from . import timeline

        op.target = timeline.insert_index(c, p.layers, y)
        ui.drag["insert_row"] = op.target
        if y < timeline.HEAD or y > c.height - timeline.FOOT:
            do_scroll(p, c, get_scroll(p, c) + (-1 if y < timeline.HEAD else 1) * timeline.ROW)
    elif kind == "shot_cut":
        from . import sequences
        ui.drag["timing"] = True
        sequences.roll(s, op.cmd[1], op.cmd[2], op.origins, nearest(dx / c.track.px))
        s.frame_set(s.frame_current)
    elif kind in {"bar", "trim", "stretch"}:
        ui.drag["timing"] = True
        delta = nearest(dx / c.track.px)
        for uid, span in op.origins.items():
            row = p.layers[uid]
            if kind == "bar":
                new = span.shift(delta)
            elif kind == "stretch":
                value = span.stretch + dx * (0.1 if event.shift else 1.0)
                sign = 1 if value >= 0 else -1
                if row.collection:
                    value, sign = max(1, value), 1
                new = span.retime(sign * max(1, min(10000, round(abs(value), 2))))
            else:
                side = op.cmd[2]
                target = (span.first if side == "in" else span.end) + delta
                bounds = span.bounds(row.media_length) if not row.remap else None
                new = span.trim(side, target, bounds)
            engine.change_span(s, row, new, snapshot=op.span_snapshot)
        s.frame_set(s.frame_current)
    elif kind == "marquee":
        from . import keys

        keys.marquee(s, c, (op.start_x, op.start_y), (x, y), op.initial_keys)
    elif kind in {"graph_key", "graph_handle"}:
        op.curve_edit.move(s, event, dx, dy)
    elif kind in {"tone_plot", "select_plot", "grade_range", "grade_wheel", "grade_light"}:
        op.tone_edit.move(ctx, event, x - op.last_x, y - op.last_y)
    elif kind == "key":
        if op.retime.drag(
            s,
            op.cmd[3],
            nearest(dx / c.track.px),
            scale=op.alt_scale or event.alt,
            snap=event.shift and not op.shift_select,
        ):
            s.frame_set(s.frame_current, subframe=s.frame_subframe)
    op.last_x, op.last_y = x, y
    workspace.redraw(ctx)


def cancel_drag(op, ctx):
    kind = op.cmd[0]
    s = ctx.scene
    p = s.bae
    if kind == "source_seek":
        from . import footage

        footage.seek(ctx, op.old_source)
    elif kind in {"tone_plot", "select_plot", "grade_range", "grade_wheel", "grade_light"}:
        op.tone_edit.cancel()
    elif kind == "value" and op.moved:
        _, uid, tag, i = op.cmd
        if uid:
            ch = animation.resolve(p.layers[uid], tag)
        else:
            from . import toolbar

            ch = toolbar.setting(p, tag)
        if op.axes:
            for fc, pt in ch.keys_at(op.start_frame):
                if fc.array_index not in op.oldkeys:
                    fc.keyframe_points.remove(pt)
                else:
                    old = op.oldkeys[fc.array_index]
                    pt.co.y, pt.interpolation, pt.handle_left, pt.handle_right = old
                fc.update()
        if op.scale_start:
            for axis, value in op.scale_start.items():
                ch.set(axis, value)
        else:
            ch.set(i, op.val)
    elif kind == "mark" and op.moved:
        m = op.original_mark
        markers.write(s, op.cmd[1], m["time"], m["comment"], m["duration"], m["color"], m["id"])
    elif kind == "marquee":
        from . import keys

        keys.highlight(s, op.prior_keys, op.prior_target, sync=False)
    elif kind in {"graph_key", "graph_handle"}:
        op.curve_edit.restore(s)
    elif kind == "key" and op.retime.moved:
        op.retime.apply(s)
    elif kind == "shot_cut":
        from . import sequences
        sequences.roll(s, op.cmd[1], op.cmd[2], op.origins, 0)
        s.frame_set(s.frame_current)
    elif kind in {"bar", "trim", "stretch"}:
        for uid, span in op.origins.items():
            engine.change_span(s, p.layers[uid], span, snapshot=op.span_snapshot)
    elif kind in {"scrub", "motion_seek"}:
        from . import live_mix, native_stack

        native_stack.end()
        ui.drag.clear()
        set_time(ctx, op.start_frame)
        live_mix.sync_passes(s)
    elif kind == "divider":
        p.split = op.start_split
    elif kind in {"navigator", "zoom_slider"}:
        p.zoom, p.view_start = op.start_zoom, op.start_view
    elif kind == "motion_color_drag":
        op.motion_drag.restore(s)
    elif kind == "motion_value":
        setattr(p, op.cmd[1], op.initial)
    elif kind == "work":
        s.use_preview_range, s.frame_preview_start, s.frame_preview_end = op.work
    elif kind in {"pan", "scroll"}:
        p.view_start = op.start_view
        do_scroll(p, op.c, op.start_scroll)
        if hasattr(op, "graph_range"):
            p.graph_center, p.graph_span = op.graph_range
    ui.typing.clear()
    ui.drag.clear()
    finish(ctx, sync=False)
    return UI


def type_number(op, ctx, event):
    if event.value != "PRESS":
        return {"RUNNING_MODAL"}
    if event.type in {"RET", "NUMPAD_ENTER", "LEFTMOUSE", "TAB"}:
        try:
            write_value(op, ctx, float(ui.typing["text"].replace(",", ".")))
        except ValueError:
            op.report({"WARNING"}, "请输入有效数字")
            return cancel_drag(op, ctx)
        ui.typing.clear()
        finish(ctx, sync=False)
        return OK
    text = ui.typing["text"]
    if inline.primary(event) and event.type == "A":
        ui.typing["replace"] = True
    else:
        if event.type in {"BACK_SPACE", "DEL"}:
            ui.typing["text"] = "" if ui.typing["replace"] else text[:-1]
            ui.typing["replace"] = False
        else:
            token = NAMED_DIGITS.get(event.type, event.unicode or "")
            if inline.primary(event) and event.type == "V":
                token = ctx.window_manager.clipboard.strip().replace(",", ".")
            if token and all(c in "0123456789.-+" for c in token):
                ui.typing["text"] = (("" if ui.typing["replace"] else text) + token)[:22]
                ui.typing["replace"] = False
    workspace.redraw(ctx)
    return {"RUNNING_MODAL"}


def release(op, ctx, event):
    kind, *args = op.cmd
    s = ctx.scene
    p = s.bae
    if kind in {"scrub", "motion_seek"}:
        from . import live_mix, native_stack

        native_stack.end()
        ui.drag.clear()
        seek(ctx, op, (event.mouse_x - op.origin_x) / op.c.scale)

        live_mix.sync_passes(s)
        workspace.redraw(ctx)
        return UI
    if kind == "motion_color_drag":
        op.motion_drag.finish(s)
        finish(ctx, sync=False)
        return OK
    if kind in {"parent_wire", "pick_parent"}:
        from . import timeline

        uid = args[0]
        x, y = op.c.coords(event.mouse_x - op.origin_x, event.mouse_y - op.origin_y)
        ui.drag.clear()
        workspace.redraw(ctx)
        if not op.moved and op.c.find(x, y) == op.cmd:
            return commands.run(ctx, ("pick_parent", uid), op.report)
        target = timeline.parent_target(op.c, p.layers, uid, x, y)
        if target:
            return commands.run(ctx, ("parent_drop", uid, target), op.report)
        return UI
    if kind == "menu":
        # Opening on press lets Blender consume the same release as a click
        # on the first entry. A normal click must leave the menu open.
        x, y = op.c.coords(event.mouse_x - op.origin_x, event.mouse_y - op.origin_y)
        if op.c.find(x, y) != args[0]:
            return UI
        return commands.run(ctx, args[1] if len(args) > 1 else args[0], op.report)
    if kind == "fx_header":
        from . import fx_stack

        where = ui.drag.get("fx_before")
        ui.drag.clear()
        if op.moved and where is not None:
            return commands.run(ctx, ("fx_stack", "move", where), op.report)
        row = model.active(s)
        if row and not op.moved:
            fx_stack.focus(p, row, [args[0]])
        workspace.redraw(ctx)
        return UI
    if kind == "source":
        from . import project_ops

        return project_ops.release(op, ctx, event)
    ui.drag.clear()
    if kind == "marquee":
        from . import keys

        if op.moved:
            keys.highlight(s, set(ui.key_selection))
            workspace.redraw(ctx)
            return UI
        if p.graph_open:
            shown = {(g[0], g[1]) for g in getattr(op.c, "graph_curves", ())}
            keys.highlight(s, set(), next(iter(shown)) if len(shown) == 1 else None, sync=False)
            workspace.redraw(ctx)
            return UI
        return commands.run(ctx, ("select_none",), op.report)
    if kind in {"tone_plot", "select_plot", "grade_range", "grade_wheel", "grade_light"}:
        if op.tone_edit.finish():
            finish(ctx, sync=False)
            return OK
        workspace.redraw(ctx)
        return UI
    if kind == "stretch" and not op.moved:
        return commands.run(ctx, op.cmd, op.report)
    if kind == "value" and not op.moved:
        if op.widget:
            workspace.redraw(ctx)
            return UI
        op.entry = True
        ui.typing.update(cmd=op.cmd, text=f"{op.val:.6g}", replace=True)
        workspace.redraw(ctx)
        return {"RUNNING_MODAL"}
    if kind in {"node", "effect"}:
        target, uid = target_at(ctx, event)
        if kind == "node":
            if op.moved and target != "node":
                return UI
            return commands.run(
                ctx, ("node", args[0], (event.mouse_x, event.mouse_y) if op.moved else None), op.report
            )
        if op.moved:
            if uid:
                if p.layers[uid].locked:
                    return UI
                model.select(s, p.layers[uid])
            elif target not in {"inspector", "preview"}:
                workspace.redraw(ctx)
                return UI
        elif not op.double:
            workspace.redraw(ctx)
            return UI
        where = ""
        if op.moved and target == "inspector":
            from . import fx_stack

            where = fx_stack.insertion(ctx, event)
            ui.drag.clear()
        return commands.run(ctx, ("add", op.library_items, where, op.moved), op.report)
    if kind == "select" and op.target is not None and model.reorder(s, before=op.target):
        engine.refresh(s)
        finish(ctx)
        return OK
    if kind in {"bar", "select"} and not op.moved and len(model.selection(s)) > 1:
        model.select(s, p.layers[args[0]])
    if kind == "mark" and not op.moved:
        s.frame_set(nearest(op.original_mark["time"]))
    if op.moved and kind in {
        "value",
        "key",
        "graph_key",
        "graph_handle",
        "bar",
        "shot_cut",
        "trim",
        "stretch",
        "work",
        "mark",
    }:
        finish(ctx, sync=False)
        return OK
    workspace.redraw(ctx)
    return UI


SOURCE_TRANSPORT = {
    "ESC": "back",
    "SPACE": "play",
    "LEFT_ARROW": "prev",
    "RIGHT_ARROW": "next",
    "PAGE_DOWN": "next",
    "PAGE_UP": "prev",
    "HOME": "first",
    "END": "last",
    "LEFT_BRACKET": "in",
    "RIGHT_BRACKET": "out",
}


def _effect_items(self, ctx):
    from . import fx_apply

    return fx_apply.quick_items(self.adjusting)


class BAE_OT_quick_effect(bpy.types.Operator):
    bl_idname = "bae.quick_effect"
    bl_label = "快速添加效果"
    bl_description = "输入中英文效果名，按回车应用到选中的图层"
    bl_options = {"UNDO"}
    bl_property = "effect"

    adjusting: BoolProperty(options={"HIDDEN", "SKIP_SAVE"})
    effect: EnumProperty(name="搜索效果", items=_effect_items, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, ctx):
        if not workspace.here(ctx) or not ctx.area or ctx.mode != "OBJECT" or ui.typing or ui.drag:
            return False
        return ctx.area.type == "VIEW_3D" or workspace.role(ctx.area) in {"TIME", "LEFT", "RIGHT", "MOTION", "TOOLS"}

    def invoke(self, ctx, event):
        row = model.active(ctx.scene)
        self.adjusting = bool(row and row.kind == "ADJUST")
        ctx.window_manager.invoke_search_popup(self)
        # The UI owns the popup and executes a separate operator on confirmation.
        return {"INTERFACE"}

    def execute(self, ctx):
        return commands.run(ctx, ("add", self.effect), self.report)


class BAE_OT_source_transport(bpy.types.Operator):
    bl_idname = "bae.source_transport"
    bl_label = "查看素材帧"

    @classmethod
    def poll(cls, ctx):
        return workspace.here(ctx) and ctx.area and workspace.role(ctx.area) == "FOOTAGE" and not ui.typing

    def invoke(self, ctx, event):
        return commands.run(ctx, ("footage", SOURCE_TRANSPORT[event.type]), self.report)


# Native popups must be opened on mouse-up; keep immediate transport,
# selection and transform chrome on the original low-latency path.
POPUP_ACTIONS = {
    "camera_zoom_menu", "create_menu", "context", "settings", "new_comp",
    "layer_settings", "source_menu", "source_remove", "source_rename",
    "source_folder", "project_search", "layer_search", "search", "goto",
    "stretch", "nest", "new_shot", "ripple", "help", "load", "solid", "adjust", "post_open",
    "fx_popup", "fx_color", "fx_stack", "parameter", "bind", "catalog_info",
    "catalog_filter", "compose", "mask_ref", "color", "color_table",
    "mesh_options", "lettering", "edit_mark", "new_mark", "remap", "repeat",
    "pick_value", "pick_matte", "pick_parent", "fxop", "strip_label", "table", "icc", "track", "track_menu",
}


def click_action(op, ctx, event, cmd, report):
    """Native-style click: consume press only on actual AE controls, run on release.
    The same mouse-up must not be delivered to a newly opened native popup.
    Drag/modal paths still handle their own press/release separately.
    """
    popup = cmd[0] in POPUP_ACTIONS or cmd[:2] in {("shading", "OPTIONS"), ("viewer", "FORMS")}
    if not popup or event.type not in {"LEFTMOUSE", "RIGHTMOUSE"} or event.value != "PRESS":
        return commands.run(ctx, cmd, report)
    c = ui.current(ctx)
    hit = c.find(*point(ctx, event, c)) if c else None
    op._ae_click = (cmd, event.type, event.mouse_x, event.mouse_y, ctx.area.as_pointer(), hit)
    ctx.window_manager.modal_handler_add(op)
    return {"RUNNING_MODAL"}


def finish_click(op, ctx, event):
    pending = getattr(op, "_ae_click", None)
    if not pending:
        return None
    cmd, button, sx, sy, area_id, hit = pending
    if event.type in {"ESC", "WINDOW_DEACTIVATE"}:
        op._ae_click = None
        return UI
    if event.type == button and event.value == "RELEASE":
        op._ae_click = None
        if not ctx.area or ctx.area.as_pointer() != area_id:
            return UI
        c = ui.current(ctx)
        if hit is not None:
            if not c or c.find(*point(ctx, event, c)) != hit:
                return UI
        elif abs(event.mouse_x - sx) > 10 or abs(event.mouse_y - sy) > 10:
            return UI
        return commands.run(ctx, cmd, op.report)
    # Don't allow the release to reach the native popup before it is opened.
    return {"RUNNING_MODAL"}


class BAE_OT_input(bpy.types.Operator):
    bl_idname = "bae.input"
    bl_label = "图层时间轴操作"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, ctx):
        return (
            workspace.here(ctx)
            and ctx.area
            and ctx.region
            and ctx.region.type == "WINDOW"
            and bool(workspace.role(ctx.area))
        )

    def invoke(self, ctx, event):
        c = ui.current(ctx)
        if not c:
            return {"PASS_THROUGH"}
        if event.type == "ESC" and c.role in {"MOTION", "RIGHT"}:
            from . import motion

            if motion.is_expanded(ctx):
                return click_action(self, ctx, event, ("motion_panel",), self.report)
        x, y = point(ctx, event, c)
        p = ctx.scene.bae
        cmd = c.find(x, y)
        ty = event.type
        if ty == "LEFTMOUSE":
            ui.active_panel = c.id
        if ty == "MOUSEMOVE":
            if c.role == "RIGHT" and ui.previews.move(c, cmd, x):
                ctx.area.tag_redraw()
            if ui.hover.get(c.id) != cmd:
                ui.hover.clear()
                ui.hover[c.id] = cmd
                for area in ctx.screen.areas:
                    if workspace.role(area):
                        area.tag_redraw()
            return {"PASS_THROUGH"}
        if c.role == "FOOTAGE":
            if ty in {"WHEELUPMOUSE", "WHEELDOWNMOUSE", "MIDDLEMOUSE"}:
                return {"PASS_THROUGH"}
            shortcut = SOURCE_TRANSPORT.get(ty)
            if shortcut and not event.ctrl:
                return click_action(self, ctx, event, ("footage", shortcut), self.report)
            if ty == "LEFTMOUSE" and cmd and cmd[0] == "source_seek":
                return start_drag(self, ctx, event, c, cmd, x, y)
        if getattr(c, "fonts", False) and ty == "ESC":
            return commands.run(ctx, ("font_close",), self.report)
        if ty in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
            direction = 1 if ty == "WHEELUPMOUSE" else -1
            if c.role == "TIME" and (event.ctrl or event.alt or (x >= c.track.left and y < 73)):
                commands.zoom(ctx, 1.35**direction, x)
            elif c.role == "TIME" and getattr(c, "graph", None) and x >= c.track.left and not event.shift:
                from . import graph

                graph.zoom_height(p, c.graph, y, direction)
            elif event.shift and c.track:
                first, stop = timeline_bounds(ctx.scene)
                last = stop - (stop - first) / p.zoom
                p.view_start = max(first, min(last, c.track.first - direction * 64 / c.track.px))
            else:
                do_scroll(p, c, get_scroll(p, c) - direction * 44)
            workspace.redraw(ctx)
            return UI
        if ty == "MIDDLEMOUSE":
            return start_drag(self, ctx, event, c, ("pan",), x, y)
        if ty in {"LEFTMOUSE", "RIGHTMOUSE"}:
            previous.pop("property", None)
            previous.pop("time_fx", None)
        if (
            ty in {"DEL", "BACK_SPACE"}
            and p.tool == "PIN"
            and (
                not ui.key_selection
                or ui.key_selection.target
                and ui.key_selection.target[1].startswith("pin:")
            )
        ):
            from . import point_tools

            return point_tools.delete_pins(ctx, event)
        if c.role == "TIME":
            from . import fx_stack

            if ty in {"LEFTMOUSE", "RIGHTMOUSE"} and cmd:
                if (
                    ty == "LEFTMOUSE"
                    and event.alt
                    and event.shift
                    and cmd[0] in {"property", "time_fx", "branch"}
                ):
                    return click_action(self, ctx, event, ("hide_prop", *cmd[1:3]), self.report)
                if ty == "LEFTMOUSE" and cmd[0] in {"branch", "expand"}:
                    return click_action(self, ctx, event, (*cmd, event.ctrl), self.report)
                if cmd[0] in {"time_fx", "time_toggle"}:
                    row = p.layers.get(cmd[1])
                    if not row or not row.obj or row.locked:
                        return UI
                    if p.focus != row.name or not row.selected:
                        model.select(ctx.scene, row)
                    uid = cmd[2]
                    if cmd[0] == "time_toggle":
                        return (
                            click_action(self, ctx, event, ("fxop", uid, "toggle"), self.report)
                            if ty == "LEFTMOUSE"
                            else UI
                        )
                    if ty == "RIGHTMOUSE":
                        previous["time_fx"] = (ctx.scene.session_uid, p.focus)
                        return click_action(self, ctx, event, ("fx_popup", uid), self.report)
                    fx_stack.select(ctx.scene, row, uid, event.shift, event.ctrl)
                    if not event.shift and not event.ctrl:
                        fx_stack.focus(p, row, [uid])
                    if fx_stack.selected(p, row):
                        previous["time_fx"] = (ctx.scene.session_uid, p.focus)
                    now = time.monotonic()
                    if previous.get("hit") == (c.id, cmd) and now - previous.get("time", 0) < 0.4:
                        p.tab = "FX"
                        fx_stack.reveal(ctx, uid, remeasure=True)
                        previous.pop("hit", None)
                    else:
                        previous.update(hit=(c.id, cmd), time=now)
                    workspace.redraw(ctx)
                    return UI
            elif previous.get("time_fx") == (ctx.scene.session_uid, p.focus) and not ui.key_selection:
                row = model.active(ctx.scene)
                if row and fx_stack.selected(p, row):
                    if action := fx_stack.key(event, p, row):
                        return click_action(self, ctx, event, action, self.report)
                if ty in {"DEL", "BACK_SPACE"}:
                    return UI
                if ty not in {"SPACE", "PAGE_UP", "PAGE_DOWN", "LEFT_ARROW", "RIGHT_ARROW"}:
                    previous.pop("time_fx", None)
        if c.role == "LEFT" and p.tab == "FX":
            from . import fx_stack

            row = model.active(ctx.scene)
            if ty == "RIGHTMOUSE" and cmd and cmd[0] in {"fx_header", "fx_color", "fx_reset"}:
                return click_action(self, ctx, event, ("fx_popup", cmd[1]), self.report)
            if ty == "LEFTMOUSE" and row and not row.locked:
                if cmd and cmd[0] == "fx_header":
                    if not fx_stack.select(ctx.scene, row, cmd[1], event.shift, event.ctrl):
                        workspace.redraw(ctx)
                        return UI
                    return start_drag(self, ctx, event, c, cmd, x, y)
                if not cmd:
                    fx_stack.focus(p, row, [])
                    workspace.redraw(ctx)
                    return UI
            if action := fx_stack.key(event, p, row):
                return click_action(self, ctx, event, action, self.report)
        if c.role == "LEFT" and p.tab == "PROJECT":
            from . import project

            if ty == "RIGHTMOUSE":
                return click_action(self, ctx, event, ("source_menu", cmd[1] if cmd and cmd[0] == "source" else ""), self.report
                )
            if ty in {"DEL", "BACK_SPACE", "RET", "NUMPAD_ENTER", "F2"}:
                return click_action(self, ctx, event, ("source_remove" if ty in {"DEL", "BACK_SPACE"} else "source_rename",), self.report
                )
            if ty == "F" and inline.primary(event):
                return commands.run(ctx, ("project_search",), self.report)
            if ty == "A" and event.ctrl:
                p.project_selection = "|".join(c.project_order)
                workspace.redraw(ctx)
                return UI
            if ty == "LEFTMOUSE" and not cmd:
                project.select(ctx.scene, "")
                workspace.redraw(ctx)
                return UI
        if ty == "RIGHTMOUSE" and c.role == "TOOLS":
            return UI
        if ty == "RIGHTMOUSE":
            if c.role == "RIGHT" and cmd and cmd[0] in {"effect", "catalog_info"}:
                from . import catalog

                key = "E13.02" if cmd[1] == "NOISE" else cmd[1]
                if key in catalog.RECORDS:
                    return click_action(self, ctx, event, ("catalog_info", key), self.report)
                return UI
            if cmd and cmd[0] == "select_plot":
                return click_action(self, ctx, event, ("tone_action", cmd[2], "select_remove", cmd[3], cmd[4]), self.report
                )
            if cmd and cmd[0] == "tone_plot":
                return click_action(self, ctx, event, ("tone_action", cmd[2], "remove", cmd[3], cmd[4]), self.report)
            if cmd and cmd[0] == "mark":
                return click_action(self, ctx, event, ("edit_mark", *cmd[1:]), self.report)
            if cmd and cmd[0] in {
                "value",
                "color",
                "pick_value",
                "check_value",
                "axis",
                "clock",
                "parameter",
            }:
                return click_action(self, ctx, event, ("parameter", *cmd[1:]), self.report)
            if cmd and cmd[0] in {"graph_key", "graph_handle"}:
                cmd = ("key", *cmd[1:4])
            if cmd and cmd[0] in {"select", "bar", "key", "value", "stretch", "trim"}:
                if not p.layers[cmd[1]].selected:
                    model.select(ctx.scene, p.layers[cmd[1]])
                if cmd[0] == "key":
                    if tuple(cmd[1:]) not in ui.key_selection:
                        ui.key_selection.clear()
                    ui.key_selection.add(tuple(cmd[1:]))
                else:
                    ui.key_selection.clear()
            return click_action(self, ctx, event, ("context",), self.report)
        if ty == "ESC" and ui.previews.audition.playing:
            ui.previews.audition.stop()
            workspace.redraw(ctx)
            return UI
        if c.role == "RIGHT" and p.library_chosen and (ty == "ESC" or ty == "LEFTMOUSE" and not cmd):
            from . import fx_apply

            fx_apply.clear(p)
            workspace.redraw(ctx)
            return UI
        if ty != "LEFTMOUSE":
            key = keyboard(ctx, event)
            if key:
                return click_action(self, ctx, event, key, self.report)
            return {"PASS_THROUGH"}
        if not cmd:
            if c.role == "TIME":
                from . import timeline

                if c.track.left <= x < c.track.right and timeline.HEAD < y < c.height - timeline.FOOT:
                    return start_drag(self, ctx, event, c, ("marquee",), x, y)
                return click_action(self, ctx, event, ("select_none",), self.report)
            return UI
        now = time.monotonic()
        self.double = previous.get("hit") == (c.id, cmd) and now - previous.get("time", 0) < 0.4
        previous.update(hit=(c.id, cmd), time=0 if self.double else now)
        kind = cmd[0]
        if kind == "visit_shot" and self.double:
            return click_action(self, ctx, event, ("enter", cmd[1]), self.report)
        if kind in {"parent_wire", "pick_parent"}:
            if p.layers[cmd[1]].locked:
                return UI
            if event.alt:
                return click_action(self, ctx, event, ("parent_drop", cmd[1], ""), self.report)
            return start_drag(self, ctx, event, c, cmd, x, y)
        if (
            kind
            in {
                "pick_value",
                "pick_matte",
                "strip_label",
                "fx_color",
                "sample_color",
                "catalog_filter",
                "create_menu",
                "context",
            }
            or kind == "icc"
            and cmd[2] in {"src", "dst", "intent"}
            or kind == "mask_ref"
            and (len(cmd) < 3 or not cmd[2])
            or cmd == ("viewer", "FORMS")
            or kind in {"motion_color", "focus_motion", "motion_ease"}
            and cmd[1] in {"new", "rename", "hex", "import"}
        ):
            return start_drag(self, ctx, event, c, ("menu", cmd), x, y)
        if kind == "sample_seek":
            ui.previews.move(c, cmd, x)
            ctx.area.tag_redraw()
            return UI
        if kind == "effect":
            from . import fx_apply

            self.library_items = fx_apply.select(p, c, cmd[1], event.ctrl, event.shift)
            if event.shift or event.ctrl:
                previous.pop("hit", None)
                workspace.redraw(ctx)
                return UI
        if kind == "motion_color" and cmd[1] == "swatch" and event.alt:
            return click_action(self, ctx, event, ("motion_color", "remove", cmd[2]), self.report)
        if kind == "puppet" and cmd[1] in {"ARM", "BODY", "LEG"} and event.shift:
            return click_action(self, ctx, event, (*cmd, "", True), self.report)
        if kind == "motion_tool":
            from . import motion_tools

            operation = (*cmd, event.alt, event.ctrl)
            if cmd[1] in motion_tools.DIALOGS and not event.ctrl:
                return start_drag(self, ctx, event, c, ("menu", cmd, operation), x, y)
            return click_action(self, ctx, event, operation, self.report)
        if cmd == ("curve", "user") and event.alt:
            return click_action(self, ctx, event, ("motion_page", "EASE"), self.report)
        if kind == "stagger" and (event.alt or event.shift):
            return start_drag(
                self, ctx, event, c, ("menu", cmd, ("motion_tool", "stagger", event.alt)), x, y
            )
        if kind == "flag" and cmd[2] == "solo" and event.alt:
            return click_action(self, ctx, event, ("solo_only", cmd[1]), self.report)
        if kind == "property":
            return click_action(self, ctx, event, ("property_click", *cmd[1:], event.shift), self.report)
        if kind == "source":
            from . import project_ops

            return project_ops.press(self, ctx, event, c, cmd)
        if kind == "mark":
            if event.ctrl:
                return click_action(self, ctx, event, ("remove_mark", *cmd[1:]), self.report)
            if self.double:
                return click_action(self, ctx, event, ("edit_mark", *cmd[1:]), self.report)
        if kind in {"select", "bar", "trim"}:
            row = p.layers[cmd[1]]
            if row.locked:
                return UI
            if p.tool and (p.focus != row.name or p.tool in {"PIN", "PUPPET"}):
                from . import point_tools

                point_tools.stop(ctx.scene)
            ui.key_selection.clear()
            if kind == "trim" or not row.selected or event.ctrl or event.shift or self.double:
                model.select(ctx.scene, row, toggle=event.ctrl, extend=event.shift)
            if self.double and not event.ctrl and not event.shift:
                if row.collection or row.instance_group or row.source:
                    return click_action(self, ctx, event, ("enter", row.name), self.report)
                if kind != "trim" and row.obj and row.obj.type == "FONT":
                    return commands.run(ctx, ("type_text", row.name), self.report)
                if kind == "select":
                    return click_action(self, ctx, event, ("layer_settings", row.name), self.report)
            if event.ctrl or event.shift:
                workspace.redraw(ctx)
                return UI
        if kind in {
            "mark",
            "bar",
            "shot_cut",
            "trim",
            "stretch",
            "select",
            "scrub",
            "zoom_slider",
            "motion_value",
            "motion_color_drag",
            "motion_seek",
            "navigator",
            "key",
            "graph_key",
            "graph_handle",
            "dial",
            "range_stop",
            "level_stop",
            "tone_plot",
            "select_plot",
            "grade_range",
            "grade_wheel",
            "grade_light",
            "value",
            "scroll",
            "divider",
            "work",
            "effect",
            "node",
        }:
            return start_drag(self, ctx, event, c, cmd, x, y)
        return click_action(self, ctx, event, cmd, self.report)

    def modal(self, ctx, event):
        if getattr(self, "_ae_click", None):
            return finish_click(self, ctx, event)
        if event.type in {"ESC", "RIGHTMOUSE", "WINDOW_DEACTIVATE"}:
            return cancel_drag(self, ctx)
        if self.entry:
            return type_number(self, ctx, event)
        if event.type == "MOUSEMOVE":
            x, y = self.c.coords(event.mouse_x - self.origin_x, event.mouse_y - self.origin_y)
            try:
                move(self, ctx, event, x, y)
            except ValueError as exc:
                self.report({"WARNING"}, str(exc))
                return cancel_drag(self, ctx)
        if event.type == self.press and event.value == "RELEASE":
            return release(self, ctx, event)
        return {"RUNNING_MODAL"}


class BAE_OT_view_key(bpy.types.Operator):
    bl_idname = "bae.view_key"
    bl_label = "合成预览快捷键"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, ctx):
        return workspace.here(ctx) and ctx.area and ctx.area.type == "VIEW_3D" and ctx.mode == "OBJECT"

    def invoke(self, ctx, event):
        if event.type in {"LEFTMOUSE", "MOUSEMOVE"}:
            c = ui.current(ctx)
            if not c or c.role != "PREVIEW":
                return {"PASS_THROUGH"}
            if event.type == "LEFTMOUSE":
                previous.pop("time_fx", None)
                previous.pop("property", None)
                ui.active_panel = c.id
            cmd = c.find(*point(ctx, event, c))
            if event.type == "MOUSEMOVE":
                if not cmd and ctx.scene.bae.pointer in {"SELECT", "MOVE", "SPIN"}:
                    from . import gizmo, viewer
                    cmd = gizmo.pick(c, viewer.pixels(event))
                if ctx.scene.bae.tool in {"CORNER", "PEN"}:
                    from . import point_tools

                    point_tools.brush_hover(ctx, event)
                if ui.hover.get(c.id) != cmd:
                    ui.hover.clear()
                    ui.hover[c.id] = cmd
                    ctx.area.tag_redraw()
                return {"PASS_THROUGH"}
            if cmd:
                return click_action(self, ctx, event, cmd, self.report)
            from . import track_points, viewer

            outcome = track_points.event(self, ctx, event)
            if outcome:
                return outcome
            if ctx.scene.bae.pointer == "SELECT" and not (inline.primary(event) or event.shift):
                now, xy = time.monotonic(), viewer.pixels(event)
                last = previous.pop("preview", None)
                if last and last[0] == c.id and now - last[1] < 0.4 and (xy - last[2]).length < 5 * c.scale:
                    row = model.active(ctx.scene)
                    if row and row.obj and row.obj.type == "FONT" and not row.locked and viewer.visible(ctx, row):
                        box = viewer.bounds(ctx, row)
                        if box and viewer.intersect_point_quad_2d(xy, *box[::2]):
                            return commands.run(ctx, ("type_text", row.name), self.report)
                previous["preview"] = (c.id, now, xy)
            return viewer.begin(self, ctx, event)
        if (event.type not in {"LEFTMOUSE", "RIGHTMOUSE", "MOUSEMOVE", "NUMPAD_0"}
                and ctx.space_data.region_3d.view_perspective != "CAMERA"
                and not ctx.scene.bae.tool):
            return {"PASS_THROUGH"}
        if event.type == "DEL" and ctx.scene.bae.tool == "PUPPET":
            return UI
        if event.type == "DEL" and ctx.scene.bae.tool == "PIN":
            from . import point_tools

            return point_tools.delete_pins(ctx, event)
        if event.type in {"RIGHTMOUSE", "DEL", "ESC"}:
            from . import track_points

            outcome = track_points.event(self, ctx, event)
            if outcome:
                return outcome
            if event.type == "RIGHTMOUSE":
                return {"PASS_THROUGH"}
        key = keyboard(ctx, event)
        if key:
            return click_action(self, ctx, event, key, self.report)
        return {"PASS_THROUGH"}

    def modal(self, ctx, event):
        if getattr(self, "_ae_click", None):
            return finish_click(self, ctx, event)
        from . import viewer

        if getattr(self, "track_pick", None):
            from . import track_points

            return track_points.modal(self, ctx, event)
        return viewer.modal(self, ctx, event)


class BAE_OT_view_mouse(bpy.types.Operator):
    """Handle AE chrome while passing native transform and navigation events through."""
    bl_idname = "bae.view_mouse"
    bl_label = "Blender AE Viewport Mouse"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, ctx):
        return BAE_OT_view_key.poll(ctx)

    def invoke(self, ctx, event):
        from . import gizmo
        c = ui.current(ctx)
        if c and c.role == "PREVIEW":
            x, y = point(ctx, event, c)
            cmd = c.find(x, y)
            # Chrome remains clickable in native transform mode. Everything
            # else must pass through to Blender's own transform gizmos/tools.
            if gizmo.native_pointer(ctx):
                if event.type == "LEFTMOUSE" and cmd:
                    return click_action(self, ctx, event, cmd, self.report)
                if event.type == "MOUSEMOVE" and ui.hover.get(c.id) != cmd:
                    ui.hover.clear()
                    ui.hover[c.id] = cmd
                    ctx.area.tag_redraw()
                return {"PASS_THROUGH"}
            # The upper-right Blender navigation widget in free view should
            # be left to its own native hit testing, not AE's selection modal.
            if (event.type == "LEFTMOUSE" and not cmd
                    and ctx.space_data.region_3d.view_perspective != "CAMERA"
                    and ctx.space_data.show_gizmo_navigate
                    and x >= c.width-110 and y < 205):
                return {"PASS_THROUGH"}
        if (c and c.role == "PREVIEW" and not cmd
                and ctx.space_data.region_3d.view_perspective != "CAMERA"
                and not ctx.scene.bae.tool and event.type in {"LEFTMOUSE", "RIGHTMOUSE"}):
            return {"PASS_THROUGH"}
        return BAE_OT_view_key.invoke(self, ctx, event)

    def modal(self, ctx, event):
        return BAE_OT_view_key.modal(self, ctx, event)


def register():
    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm else None
    if not kc or bpy.app.background:
        return
    # Screen handles Ctrl+Space before the editor keymaps. A failed poll
    # leaves Blender's maximize shortcut available in other workspaces.
    screen = kc.keymaps.new(name="Screen", space_type="EMPTY", region_type="WINDOW")
    # Use AE's Quick Apply key if the OS reserves Ctrl+Space for an input source.
    alternate = "oskey" if sys.platform == "darwin" else "ctrl"
    for key, modifier in (("SPACE", "ctrl"), ("RET", alternate)):
        item = screen.keymap_items.new("bae.quick_effect", key, "PRESS", head=True, **{modifier: True})
        maps.append((screen, item))
    # Blender evaluates Frames before Image Generic. While the pointer is over
    # a source, transport keys belong to it, including the very first Space.
    frame_map = kc.keymaps.new(name="Frames", space_type="EMPTY", region_type="WINDOW")
    for code in ("SPACE", "RIGHT_ARROW", "LEFT_ARROW", "PAGE_UP", "PAGE_DOWN", "ESC", "HOME", "END"):
        maps.append(
            (frame_map, frame_map.keymap_items.new("bae.source_transport", code, "PRESS", head=True))
        )
    for code in ("UP_ARROW", "DOWN_ARROW"):
        maps.append(
            (frame_map, frame_map.keymap_items.new("bae.input", code, "PRESS", any=True, head=True))
        )
    # Keep Blender's view navigation and editing keys outside these two areas intact.
    for name, space, op in [
        ("Image Generic", "IMAGE_EDITOR", "bae.input"),
        ("3D View", "VIEW_3D", "bae.view_key"),
        # Object Mode is evaluated before 3D View for H, G, S, R and parenting.
        # The operator poll scopes these bindings to this workspace and viewport.
        ("Object Mode", "EMPTY", "bae.view_key"),
    ]:
        km = kc.keymaps.new(name=name, space_type=space, region_type="WINDOW")
        maps.append((km, km.keymap_items.new(op, "F3", "PRESS", any=True, head=True)))
        common = [
            "A",
            "P",
            "R",
            "S",
            "T",
            "U",
            "E",
            "L",
            "M",
            "COMMA",
            "F",
            "SPACE",
            "PAGE_UP",
            "PAGE_DOWN",
            "LEFT_ARROW",
            "RIGHT_ARROW",
            "ACCENT_GRAVE",
            "LEFT_BRACKET",
            "RIGHT_BRACKET",
            "J",
            "K",
            "F9",
            "F2",
            "F4",
            "UP_ARROW",
            "DOWN_ARROW",
            "B",
            "N",
            "DEL",
            "NUMPAD_0",
            "NUMPAD_ASTERIX",
            "V",
            "H",
            "Z",
            "W",
            "C",
            "Y",
            "Q",
            "G",
        ]
        if space == "EMPTY":
            common.append("ESC")
        if space == "VIEW_3D":
            common.append("ESC")
            for code, value in (("LEFTMOUSE", "PRESS"), ("RIGHTMOUSE", "PRESS"), ("MOUSEMOVE", "ANY")):
                maps.append((km, km.keymap_items.new("bae.view_mouse", code, value, any=True, head=True)))
        if space == "IMAGE_EDITOR":
            maps.append((km, km.keymap_items.new(op, "MOUSEMOVE", "ANY", any=True, head=True)))
            common += [
                "LEFTMOUSE",
                "RIGHTMOUSE",
                "MIDDLEMOUSE",
                "WHEELUPMOUSE",
                "WHEELDOWNMOUSE",
                "HOME",
                "END",
                "X",
                "BACK_SPACE",
                "RET",
                "NUMPAD_ENTER",
                "ESC",
                "EQUAL",
                "MINUS",
            ]
        for code in common:
            item = km.keymap_items.new(op, code, "PRESS", any=True, head=True)
            maps.append((km, item))
        if space == "IMAGE_EDITOR":
            # The active tool consumes left press before Image Generic in Blender 5.3.
            tool = kc.keymaps.new(name="Image Editor Tool: Sample", space_type=space, region_type="WINDOW")
            maps.append((tool, tool.keymap_items.new(op, "LEFTMOUSE", "PRESS", any=True, head=True)))
        for code in ("D", "I", "X", "SLASH", "NUMPAD_SLASH"):
            item = km.keymap_items.new(op, code, "PRESS", ctrl=True, head=True)
            maps.append((km, item))
            if code == "D":
                item = km.keymap_items.new(op, code, "PRESS", ctrl=True, shift=True, head=True)
                maps.append((km, item))


def unregister():
    for km, item in maps:
        km.keymap_items.remove(item)
    maps.clear()
    previous.clear()


CLASSES = [inline.BAE_OT_search, BAE_OT_quick_effect, BAE_OT_source_transport, BAE_OT_input, BAE_OT_view_key, BAE_OT_view_mouse]
