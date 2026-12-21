"""Screen-aligned 2D creation under standard, perspective, and orthographic cameras."""
import math
import sys
from pathlib import Path
import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_ae
from blender_ae import adjustment, engine

blender_ae.register()


def points(scene, obj):
    scene.view_layers[0].update()
    return [world_to_camera_view(scene, scene.camera, obj.matrix_world @ Vector(v))
            for v in obj.bound_box]


def extent(scene, row):
    corners = points(scene, row.obj)
    return min(v.x for v in corners), max(v.x for v in corners), min(v.y for v in corners), max(v.y for v in corners)


def check(actual, expected, tolerance=0.004):
    assert all(abs(x-y)<tolerance for x,y in zip(actual,expected)), (actual,expected)


def full(scene, row):
    check(extent(scene,row), (0,1,0,1))
    normal = row.obj.matrix_world.to_quaternion() @ Vector((0,0,1))
    cam_normal = scene.camera.matrix_world.to_quaternion() @ Vector((0,0,1))
    assert normal.dot(cam_normal)>0.999999
    check(row.obj.scale,(1,1,1),1e-6)


def shot(camera_type):
    s=bpy.data.scenes.new(camera_type)
    bpy.context.window.scene=s
    engine.configure(s,width=1280,height=720)
    camera_data=bpy.data.cameras.new(camera_type)
    camera_data.type=camera_type
    camera_data.lens=72
    camera_data.ortho_scale=7.2
    camera_data.clip_start=0.2
    camera_data.clip_end=40
    camera_data.shift_x=.14
    camera_data.shift_y=-.09
    camera=bpy.data.objects.new(camera_type,camera_data)
    s.collection.objects.link(camera)
    parent=bpy.data.objects.new("camera parent",None)
    s.collection.objects.link(parent)
    parent.location=(11,-5,8)
    parent.rotation_euler=(.3,.6,-.45)
    camera.parent=parent
    camera.location=(2,-1,4)
    camera.rotation_euler=(-.8,.2,.5)
    s.camera=camera
    s.bae.auto_camera=False
    s.view_layers[0].update()
    return s


def verify(scene):
    solid=engine.create(scene,"SOLID")
    full(scene,solid)
    solid_id=solid.name
    rect=engine.create(scene,"RECT",size=(scene.bae.width*.3,scene.bae.width*engine.aspect(scene)*.2))
    check(extent(scene,rect),(.35,.65,.4,.6))
    text=engine.create(scene,"TEXT",text="Camera plane")
    scene.view_layers[0].update()
    check(world_to_camera_view(scene,scene.camera,text.obj.matrix_world.translation),(.5,.5),.004)
    camera_normal=scene.camera.matrix_world.to_quaternion()@Vector((0,0,1))
    normal=text.obj.matrix_world.to_quaternion()@Vector((0,0,1))
    assert normal.dot(camera_normal)>0.99999
    adjust=engine.create(scene,"ADJUST")
    full(scene,adjust)
    assert not adjustment.region(adjust),"new full frame adjustment should stay on direct compositor"
    adjust.obj.location.x += 0.2
    assert adjustment.region(adjust),"moving adjustment should trigger region pass"
    adjust.obj.location.x -= 0.2
    assert not adjustment.region(adjust),"restoring baseline should restore full-frame adjustment"
    mesh=engine.create(scene,"CUBE")
    assert mesh.obj.location.length <1e-6 and mesh.obj.rotation_euler.to_quaternion().angle<1e-6
    assert "bae_plane_normal" not in mesh.obj
    scene.view_layers[0].update()
    solid=scene.bae.layers[solid_id]
    full(scene,solid)
    matrix=solid.obj.matrix_world
    for v in matrix:
        assert all(math.isfinite(x) for x in v)
    print(scene.name, "PASS", "solid", tuple(round(x,5) for x in extent(scene,solid)), "unit", round(solid.obj.get("bae_plane_scale"),6), flush=True)


default=engine.new_scene("Default camera")
bpy.context.window.scene=default
verify(default)
verify(shot("PERSP"))
verify(shot("ORTHO"))
moving=shot("PERSP")
cam=moving.camera
parent=cam.parent
moving.frame_set(1)
parent.keyframe_insert("location", frame=1)
parent.keyframe_insert("rotation_euler", frame=1)
parent.location += Vector((8, -2, 5))
parent.rotation_euler.z += .75
parent.keyframe_insert("location", frame=30)
parent.keyframe_insert("rotation_euler", frame=30)
moving.frame_set(1)
first=engine.create(moving,"SOLID","At old camera")
first_id=first.name
full(moving, first)
old_center=first.obj.location.copy()
moving.frame_set(30)
new=engine.create(moving,"SOLID","At new camera")
full(moving,new)
assert (moving.bae.layers[first_id].obj.location-old_center).length < 1e-6
old_origin=world_to_camera_view(moving,cam,Vector((0,0,0)))
assert abs(old_origin.x-.5) > .1 or abs(old_origin.y-.5) > .1
new_center=world_to_camera_view(moving,cam,new.obj.matrix_world.translation)
check(new_center,(.5,.5))
new.obj.location=engine.layer_offset(new.obj,(moving.bae.width*.1,0,0))
moving.view_layers[0].update()
check(world_to_camera_view(moving,cam,new.obj.matrix_world.translation),(.6,.5))
print("MOVING CAMERA PASS", "old world origin projection",tuple(round(v,4) for v in old_origin),
      "new layer",tuple(round(v,4) for v in new_center),flush=True)
assert bpy.ops.bae.create("EXEC_DEFAULT",form="ADJUST")=={"FINISHED"}
direct=next(r for r in moving.bae.layers if r.kind=="ADJUST")
full(moving,direct)
assert not adjustment.region(direct)
print("OPERATOR ADJUST PASS",flush=True)
print("CAMERAPLANE PASS",flush=True)
