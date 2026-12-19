"""UI smoke test with the real Blender GPU context and optional event simulation."""
import bpy
import os
import sys
import traceback
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'tests'))
from blender_ae import workspace,engine,model,animation,materials
import blender_ae as ba

ctx=bpy.context
if hasattr(ba,'register'):
    ba.register()
else:
    for c in model.classes():
        bpy.utils.register_class(c)
    model.register()
    from blender_ae import paint
    paint.register()
ctx.preferences.view.language='zh_HANS'
ctx.preferences.view.use_translate_interface=True
ctx.preferences.view.use_translate_tooltips=True
ctx.preferences.view.use_translate_reports=True
ctx.preferences.view.use_translate_new_dataname=True
s=engine.new_scene()
ctx.window.scene=s
engine.create(s,'SOLID','底色',color=(.035,.045,.10,1)).obj.location.z=-2
engine.create(s,'LIGHT')
r=engine.create(s,'CUBE','产品')
materials.add(r.obj,'BEVEL')
s.frame_set(0)
uid=r.name
r.expanded="PR"
ch=animation.channels(r)['P']
ch.insert(0)
ch.set(0,2)
ch.insert(90)
s.frame_set(30)
def process():
    workspace.start(ctx)
    for i in range(85):
        if workspace._ready:
            break
        yield .16
    assert workspace._ready
    yield 1
    print("VIEW",[(a.type,workspace.role(a),a.width,a.height) for a in ctx.screen.areas],flush=True)
    print("REGIONS", [[(r.type,r.width,r.height) for r in a.regions if r.width*r.height>30] for a in ctx.screen.areas],flush=True)
    bpy.ops.screen.screenshot(filepath=str(ROOT/'.work/workspace.png'))
    yield .15
    if hasattr(ba,'register'):
        from ui_events import exercise
        yield from exercise(uid)
    print('WORKSPACE PASS',flush=True)
data=process()
def step():
    try:
        return next(data)
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()
bpy.app.timers.register(step,first_interval=.25)
