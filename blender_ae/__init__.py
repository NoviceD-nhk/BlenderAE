# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender AE extension entry point (Blender 5.3.x)."""

import bpy
from bpy.app.handlers import persistent

from . import (
    agent_bridge,
    canvas,
    clip_store,
    commands,
    dialogs,
    engine,
    eyedropper,
    fonts,
    input,
    live_cards,
    live_mix,
    markers,
    model,
    native_groups,
    native_stack,
    node_controls,
    paint,
    picking,
    point_tools,
    postprocess,
    sequences,
    text_edit,
    tracking,
    viewer,
    workspace,
)

_CLASSES = (
    model.classes()
    + agent_bridge.CLASSES
    + sequences.CLASSES
    + dialogs.CLASSES
    + commands.CLASSES
    + postprocess.CLASSES
    + input.CLASSES
    + [
        text_edit.BAE_OT_type,
        fonts.BAE_OT_load_font,
        eyedropper.BAE_OT_sample_color,
        point_tools.BAE_OT_points,
        markers.BAE_OT_marker,
        tracking.BAE_OT_analyze,
    ]
)
_previous = None


def menu(self, ctx):
    if not workspace.here(ctx):
        self.layout.operator("bae.start", text="Blender AE")


@persistent
def render_setup(scene, *_):
    # Native Output Properties can change without a timeline edit.
    if aux := scene.get("bae_2d_canvas"):
        from . import layer_space

        layer_space.setup(scene, aux)


@persistent
def frame_start(scene, *args):
    if not live_mix.first_evaluation(scene):
        return
    if scene.get("bae_shot") or hasattr(scene, "bae") and scene.bae.version:
        from . import curve_motion, frame_mix

        frame_mix.refresh(scene)
        curve_motion.refresh(scene)
    if scene.get("bae_shot"):
        from . import projected

        row = projected.owner(scene)
        if row:
            projected.camera(scene, row)
            projected.match_time(scene)
        if scene.get("bae_stack_id") and not bpy.app.background:
            from . import live_adjust

            live_adjust.update(scene)
    elif hasattr(scene, "bae") and scene.bae.version:
        from . import projected

        engine.switch_camera(scene)
        # The viewport compositor evaluates the overlay and adjustment itself.
        direct = native_stack.in_use(scene)
        projected.match_time(scene, canvas=not direct)
        if scene.get("bae_stack_id") and not bpy.app.background and not direct:
            from . import live_adjust

            live_adjust.update(scene)
        solo = any(r.solo and r.kind != "CAMERA" for r in scene.bae.layers)
        for row in scene.bae.layers:
            if row.native_parts:
                native_groups.visibility(
                    row, row.enabled and row.first <= scene.frame_current < row.end
                    and (row.solo or not solo)
                )
            if row.obj and row.obj.get("bae_tracker"):
                tracking.refresh(scene, row)
            if row.obj and row.obj.get("bae_sim"):
                from . import simgeo

                try:
                    simgeo.refresh(scene, row)
                except (OSError, ValueError, RuntimeError) as exc:
                    detail = str(exc)
                    if row.obj.get("bae_sim_error") != detail:
                        print(f"Blender AE · {row.title} · {detail}")
                        row.obj["bae_sim_error"] = detail
                else:
                    if "bae_sim_error" in row.obj:
                        del row.obj["bae_sim_error"]
            if row.obj and row.obj.get("bae_local_data"):
                from . import paintdata

                try:
                    paintdata.refresh(scene, row)
                except (OSError, ValueError, RuntimeError) as exc:
                    # An offline source must not interrupt other layers' clocks.
                    detail = str(exc)
                    if row.obj.get("bae_media_error") != detail:
                        print(f"Blender AE · {row.title} · {detail}")
                        row.obj["bae_media_error"] = detail
                else:
                    if "bae_media_error" in row.obj:
                        del row.obj["bae_media_error"]
            if row.obj and row.obj.get("bae_has_sampling"):
                from . import point_sample

                point_sample.refresh(row.obj, scene.frame_current_final, row)


@persistent
def invalidate(*_):
    from . import dynamics, film, footage, motion_map, preview, tone_scope, waveworld

    tracking.cancel_all()
    viewer.state.clear()
    picking.pixels.clear()
    node_controls.reset()
    point_tools.recover(bpy.context.scene)
    dynamics.clear()
    waveworld.clear()
    film.clear()
    motion_map.clear()
    preview.reset()
    footage.reset()
    tone_scope.clear()
    if not bpy.app.background:
        from . import live_mix

        # Undo/redo also replaces render view layers and their depsgraphs.
        live_mix.reload_layers()
    global _previous
    _previous = None
    canvas.key_selection.clear()
    canvas.typing.clear()
    canvas.drag.clear()
    canvas.views.clear()
    canvas.panel_batches.clear()
    canvas.icons.clear_batches()
    canvas.active_panel = None
    workspace.redraw()


def follow_selection():
    global _previous
    ctx = bpy.context
    from . import gizmo

    if not workspace.here(ctx) or ctx.mode != "OBJECT" or not ctx.view_layer:
        gizmo.release(ctx.scene)
        _previous = None
        return 0.28
    if ctx.screen and ctx.screen.is_animation_playing:
        return 0.12
    s = ctx.scene
    point_tools.reconcile(s)
    if canvas.drag or canvas.typing:
        return 0.12
    object_count = len(s.objects)
    if _previous is None or _previous[0] != s.as_pointer() or _previous[2] != object_count:
        try:
            if engine.sync_layout(ctx):
                workspace.redraw(ctx)
        except (RuntimeError, ValueError, ReferenceError) as exc:
            canvas.status["text"] = "同步布局物体失败，" + str(exc)
            print("Blender AE", canvas.status["text"])
    ob = ctx.view_layer.objects.active
    if ob and ob.type == "FONT":
        fonts.warm()
        if any(m.type == "NODES" for m in ob.modifiers):
            from . import text_motion

            text_motion.sync(ob)
    sig = (s.as_pointer(), ob.as_pointer() if ob else 0, object_count)
    if ob and (_previous is None or sig[:2] != _previous[:2]) and ob.select_get():
        r = s.bae.layers.get(ob.get("bae_proxy", "")) or native_groups.find(s.bae.layers, ob)
        if r:
            r = sequences.visible_row(s.bae, r)
        if r and not r.locked:
            if r.name != s.bae.focus:
                model.select(s, r, sync=gizmo.native_pointer(ctx) and ob != r.obj)
                canvas.key_selection.clear()
                workspace.redraw(ctx)
            elif gizmo.native_pointer(ctx) and ob != r.obj:
                model.sync_view(s)
                workspace.redraw(ctx)
    _previous = sig
    return 0.12


@persistent
def after_load(*args):
    from . import project

    project.migrate()
    invalidate(*args)
    if not bpy.app.background:
        # Loading a file cancels the window's old layout timers. Drop their
        # references too, including a partial launch interrupted by Ctrl+O.
        workspace.stop()
        canvas.init_font(reload=True)
        workspace.later(workspace.restore_view, 0.12)


@persistent
def free_viewports(*_):
    from . import fx_clip, keys, layer_clip

    native_stack.end()
    agent_bridge.stop()
    layer_clip.clear()
    fx_clip.clear()
    keys.clipboard = None
    clip_store.retired.clear()
    # EEVEE offscreens reference image caches that Blender frees on shutdown.
    from . import footage, preview, tone_scope

    tone_scope.clear()
    footage.reset()
    preview.reset()
    canvas.views.clear()


_HANDLERS = [
    (bpy.app.handlers.save_pre, native_stack.end),
    (bpy.app.handlers.undo_pre, native_stack.end),
    (bpy.app.handlers.redo_pre, native_stack.end),
    (bpy.app.handlers.undo_pre, clip_store.preserve),
    (bpy.app.handlers.redo_pre, clip_store.preserve),
    (bpy.app.handlers.save_pre, clip_store.before_save),
    (bpy.app.handlers.undo_post, clip_store.restored),
    (bpy.app.handlers.redo_post, clip_store.restored),
    (bpy.app.handlers.exit_pre, free_viewports),
    (bpy.app.handlers.load_pre, free_viewports),
    (bpy.app.handlers.render_init, render_setup),
    (bpy.app.handlers.frame_change_pre, frame_start),
    (bpy.app.handlers.frame_change_post, live_cards.frame_changed),
    (bpy.app.handlers.frame_change_post, live_mix.frame_ready),
    (bpy.app.handlers.animation_playback_pre, live_mix.playback_start),
    (bpy.app.handlers.animation_playback_post, live_mix.playback_end),
    (bpy.app.handlers.depsgraph_update_post, live_cards.invalidate),
    (bpy.app.handlers.undo_post, invalidate),
    (bpy.app.handlers.redo_post, invalidate),
    (bpy.app.handlers.load_post, after_load),
]


def register():
    if bpy.app.version[:2] != (5, 3):
        raise RuntimeError("Blender AE 仅支持 Blender 5.3.x")
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    model.register()
    bpy.types.TOPBAR_MT_editor_menus.append(menu)
    for slot, fn in _HANDLERS:
        slot.append(fn)
    paint.register()
    input.register()
    point_tools.register()
    if not bpy.app.background:
        bpy.app.timers.register(follow_selection, persistent=True)


def unregister():
    from . import dynamics, film, fx_apply, fx_clip, motion_map, waveworld

    fx_apply.recent.clear()
    fonts.reset()
    fx_clip.clear()

    tracking.cancel_all()
    viewer.state.clear()
    picking.pixels.clear()
    node_controls.reset()
    point_tools.state.clear()
    dynamics.clear()
    waveworld.clear()
    film.clear()
    motion_map.clear()
    if bpy.app.timers.is_registered(follow_selection):
        bpy.app.timers.unregister(follow_selection)
    free_viewports()
    workspace.stop()
    point_tools.unregister()
    input.unregister()
    paint.unregister()
    for slot, fn in _HANDLERS:
        if fn in slot:
            slot.remove(fn)
    bpy.types.TOPBAR_MT_editor_menus.remove(menu)
    model.unregister()
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
