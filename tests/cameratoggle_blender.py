# SPDX-License-Identifier: GPL-3.0-or-later
"""User regression: camera toggle, native navigation, and true Z-axis gizmo."""
import runpy, sys, traceback
from pathlib import Path
import bpy
from mathutils import Vector, Quaternion

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"tests"))
runpy.run_path(str(root/"tools/launch.py"))
from ui_events import WORK,event,gesture,hit,press
from blender_ae import engine,model,paint,toolbar,viewer,workspace,gizmo,canvas

C=bpy.context

def run():
    for _ in range(150):
        if workspace._ready: break
        yield .12
    assert workspace._ready and not paint.errors, paint.errors
    yield .5
    s=C.scene
    # Start with a genuinely aligned solid so its local Z faces the camera.
    r=engine.create(s,"SOLID","Depth plane")
    model.select(s,r)
    C.view_layer.update()
    workspace.redraw(C)
    yield .3
    area=next(a for a in C.screen.areas if a.type=="VIEW_3D")
    region=workspace.region(area)
    space=area.spaces.active
    rv=space.region_3d
    assert rv.view_perspective=="CAMERA"
    camera_matrix=s.camera.matrix_world.copy()
    camera_zoom, camera_offset=rv.view_camera_zoom,tuple(rv.view_camera_offset)
    toolbar.choose(C,"MOVE")
    yield .5
    assert gizmo.native_pointer(C) and space.shading.type=="SOLID"
    def pixel(pt):
        return region.x+round(pt.x),region.y+round(pt.y)
    # Toggle using the visible composition footer while MOVE is active.
    yield from gesture(hit(("camera_view",),"PREVIEW"))
    yield .4
    print("EXIT",rv.view_perspective,space.show_gizmo_navigate,flush=True)
    assert rv.view_perspective!="CAMERA","Footer button did not exit camera with MOVE active"
    assert space.show_gizmo_navigate and space.show_gizmo_object_translate
    # Native Blender view-selected and orbit provide a sensible working view.
    # Orbit via real MMB events; no camera manipulation.
    with C.temp_override(area=area,region=region):
        bpy.ops.view3d.view_selected(use_all_regions=False)
    yield .45
    rot=rv.view_rotation.copy()
    pt=(region.x+region.width//2,region.y+region.height//2)
    event("MOUSEMOVE",pt,"NOTHING");yield .1
    event("MIDDLEMOUSE",pt);yield .12
    for i in range(1,6):
        event("MOUSEMOVE",(pt[0]+i*22,pt[1]+i*10),"NOTHING");yield .10
    event("MIDDLEMOUSE",(pt[0]+110,pt[1]+50),"RELEASE");yield .35
    assert abs(rv.view_rotation.dot(rot))<.9999,"Native orbit did not change view"
    assert rv.view_perspective!="CAMERA"
    # Test projected Z arrow on a deliberately oblique free view, and keep
    # the actual movement from native event delivery.
    angle=rv.view_rotation.copy()
    def projected():
        mw=r.obj.matrix_world.copy()
        z=mw.to_3x3().normalized().col[2]
        with C.temp_override(area=area,region=region):
            a=viewer.screen(C,mw.translation)
            b=viewer.screen(C,mw.translation+z*.2)
        if a is None or b is None or (b-a).length<.1:
            return None
        return a,(b-a).normalized(),z,(b-a).length
    q=projected()
    if q is None or q[3]<3:
        rv.view_rotation=Quaternion((0,1,0),.65)@angle
        workspace.redraw(C);yield .25
        q=projected()
    assert q is not None
    center,direction,axis,_=q
    print("FREE_Z",tuple(center),tuple(direction),tuple(axis),flush=True)
    bpy.ops.screen.screenshot(filepath=str(WORK/"freeview-z.png"))
    before=r.obj.matrix_world.translation.copy()
    def drag(start,end):
        event("MOUSEMOVE",start,"NOTHING");yield .15
        event("LEFTMOUSE",start);yield .1
        for t in (.25,.55,.8,1):
            pos=tuple(round(start[i]+t*(end[i]-start[i])) for i in (0,1))
            event("MOUSEMOVE",pos,"NOTHING");yield .12
        event("LEFTMOUSE",end,"RELEASE");yield .25
    result=None
    for fraction in (1.05,.75,.60,.90,.45,1.20,1.35):
        d=C.preferences.view.gizmo_size*C.preferences.system.ui_scale*fraction
        p=center+direction*d
        yield from drag(pixel(p),pixel(p+direction*43))
        C.view_layer.update()
        delta=r.obj.matrix_world.translation-before
        print("Z_PROBE",fraction,tuple(delta),flush=True)
        if delta.length>.001:
            result=delta
            break
    assert result is not None,"Native depth gizmo did not move the solid"
    assert abs(result.normalized().dot(axis))>.99, result
    assert max(abs(a-b) for c,d in zip(s.camera.matrix_world,camera_matrix) for a,b in zip(c,d))<1e-6
    saved=(rv.view_rotation.copy(), rv.view_location.copy(),rv.view_distance,rv.view_perspective)
    # Return using the same footer, then exit again via top toolbar.
    yield from gesture(hit(("camera_view",),"PREVIEW"))
    yield .4
    assert rv.view_perspective=="CAMERA"
    assert abs(rv.view_camera_zoom-camera_zoom)<.05 and (Vector(rv.view_camera_offset)-Vector(camera_offset)).length<.01
    yield from gesture(hit(("camera_view",),"TOOLS"))
    yield .45
    assert rv.view_perspective==saved[3]
    assert abs(rv.view_rotation.dot(saved[0]))>.9999
    assert (rv.view_location-saved[1]).length<.001
    assert abs(rv.view_distance-saved[2])<.001
    # Numpad 0 should perform the same operation even with a native tool active.
    yield from press("NUMPAD_0",pt)
    yield .4
    assert rv.view_perspective=="CAMERA"
    toolbar.choose(C,"SELECT")
    yield .35
    assert space.shading.type=="RENDERED" and not paint.errors,paint.errors
    bpy.ops.screen.screenshot(filepath=str(WORK/"returned-camera.png"))
    print("CAMERA_TOGGLE PASS",flush=True)

g=run()
def step():
    try:return next(g)
    except StopIteration:pass
    except Exception:traceback.print_exc()
    bpy.ops.wm.quit_blender()
bpy.app.timers.register(step,first_interval=.25)
