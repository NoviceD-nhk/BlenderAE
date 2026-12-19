# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender AE extension entry point (Blender 5.3.x)."""
import bpy
from bpy.app.handlers import persistent
from . import model, engine, workspace, paint, input, dialogs, commands, canvas, point_tools

_CLASSES = model.classes()+dialogs.CLASSES+commands.CLASSES+input.CLASSES+[point_tools.BAE_OT_points]
_previous=None


def menu(self,ctx):
    self.layout.operator('bae.start',text='Blender AE')


@persistent
def frame_start(scene,*args):
    if hasattr(scene,'bae') and scene.bae.version:
        engine.switch_camera(scene)


@persistent
def invalidate(*_):
    global _previous
    _previous=None
    canvas.key_selection.clear()
    canvas.typing.clear()
    canvas.drag.clear()
    canvas.views.clear()
    workspace.redraw()


def follow_selection():
    global _previous
    ctx=bpy.context
    if not workspace.here(ctx) or ctx.mode!='OBJECT' or not ctx.view_layer:
        _previous=None
        return .28
    s=ctx.scene
    ob=ctx.view_layer.objects.active
    sig=(s.as_pointer(),ob.as_pointer() if ob else 0)
    if ob and sig!=_previous and ob.select_get() and not canvas.typing:
        r=next((r for r in s.bae.layers if r.obj==ob or r.name==ob.get('bae_proxy')),None)
        if r and not r.locked and r.name!=s.bae.focus:
            model.select(s,r,sync=False)
            canvas.key_selection.clear()
            workspace.redraw(ctx)
    _previous=sig
    return .12


_HANDLERS=[(bpy.app.handlers.frame_change_pre,frame_start),(bpy.app.handlers.undo_post,invalidate),
           (bpy.app.handlers.redo_post,invalidate),(bpy.app.handlers.load_post,invalidate)]


def register():
    if bpy.app.version[:2]!=(5,3):
        raise RuntimeError('Blender AE 仅支持 Blender 5.3.x')
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    model.register()
    bpy.types.TOPBAR_MT_editor_menus.append(menu)
    for slot,fn in _HANDLERS:
        slot.append(fn)
    paint.register()
    input.register()
    point_tools.register()
    if not bpy.app.background:
        bpy.app.timers.register(follow_selection,persistent=True)


def unregister():
    if bpy.app.timers.is_registered(follow_selection):
        bpy.app.timers.unregister(follow_selection)
    workspace.stop()
    point_tools.unregister()
    input.unregister()
    paint.unregister()
    for slot,fn in _HANDLERS:
        if fn in slot:
            slot.remove(fn)
    bpy.types.TOPBAR_MT_editor_menus.remove(menu)
    model.unregister()
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
