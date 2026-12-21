# SPDX-License-Identifier: GPL-3.0-or-later
import runpy, sys, traceback
from pathlib import Path
import bpy
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"tests"))
if "--" not in sys.argv:
    sys.argv += ["--", "--demo"]
elif "--demo" not in sys.argv[sys.argv.index("--")+1:]:
    sys.argv += ["--demo"]
runpy.run_path(str(root/"tools/launch.py"))
from ui_events import WORK,event,gesture,hit,press,panel
from blender_ae import engine,model,paint,toolbar,viewer,workspace,gizmo,canvas,postprocess,layer_stack
C=bpy.context

def run():
    for _ in range(150):
        if workspace._ready: break
        yield .12
    assert workspace._ready and not paint.errors, paint.errors
    yield .5
    area=next(a for a in C.screen.areas if a.type=="VIEW_3D")
    rv=area.spaces.active.region_3d
    assert rv.view_perspective=="CAMERA"
    cam=C.scene.camera.matrix_world.copy()
    xy=hit(("camera_zoom_menu",),"PREVIEW")
    yield from gesture(xy)
    # The dropdown must still exist after the release and a normal pause.
    yield .7
    bpy.ops.screen.screenshot(filepath=str(WORK/"zoom-menu.png"))
    initial=rv.view_camera_zoom
    for _ in range(4):
        yield from press("DOWN_ARROW",xy)
    yield from press("RET",xy)
    yield .4
    print("ZOOM_AFTER_MENU",initial,rv.view_camera_zoom,flush=True)
    assert abs(rv.view_camera_zoom-initial)>.01,"Menu did not accept a selection"
    from blender_ae import preview
    for pct in (25,50,100,200,50):
        with C.temp_override(area=area,region=workspace.region(area)):
            workspace.camera_zoom(C,pct)
        yield .35
        with C.temp_override(area=area,region=workspace.region(area)):
            c=canvas.current(C)
            box=preview.frame(C,c)
            measured=100*(box[2]-box[0])*c.scale/C.scene.render.resolution_x
        print("ZOOM_PRESET",pct,measured,flush=True)
        assert abs(measured-pct)<.5,(pct,measured)
    assert max(abs(a-b) for c,d in zip(C.scene.camera.matrix_world,cam) for a,b in zip(c,d))<1e-6
    # New layer context menu must also survive click/release.
    yield from gesture(hit(("create_menu",),"TIME"))
    yield .6
    bpy.ops.screen.screenshot(filepath=str(WORK/"new-menu.png"))
    yield from press("ESC",xy)
    yield .3
    # Add native effect and navigate into native compositor panel.
    before=len(C.scene.objects); rows=len(C.scene.bae.layers)
    with C.temp_override(area=area,region=workspace.region(area)):
        result=bpy.ops.bae.post_add("EXEC_DEFAULT",kind="SOLID",title="Native red",color=(1,0,0),opacity=.8)
    assert "FINISHED" in result
    yield .7
    assert len(C.scene.objects)==before and len(C.scene.bae.layers)==rows
    a=workspace.node_area(C)
    assert a and a.ui_type=="CompositorNodeTree",a
    assert not a.spaces.active.pin and a.spaces.active.node_tree_sub_type=="SCENE"
    assert next(r for r in a.regions if r.type=="UI").active_panel_category == "后期合成"
    assert C.scene.compositor_effects.active.node_group.get(postprocess.TAG)=="SOLID"
    bpy.ops.screen.screenshot(filepath=str(WORK/"native-compositor.png"))
    with C.temp_override(area=a,region=workspace.region(a)):
        workspace.leave_nodes(C)
    yield .65
    assert not paint.errors, paint.errors
    bpy.ops.screen.screenshot(filepath=str(WORK/"post-preview.png"))
    print("NATIVE_POST_UI PASS",flush=True)

g=run()
def step():
    try:return next(g)
    except StopIteration:pass
    except Exception:traceback.print_exc()
    bpy.ops.wm.quit_blender()
bpy.app.timers.register(step,first_interval=.25)
