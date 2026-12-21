# SPDX-License-Identifier: GPL-3.0-or-later
"""Run in Blender 5.3: --factory-startup --background --python-exit-code 1
--python test_postprocess_blender.py -- <checkout> <test output directory>
"""
import sys
from pathlib import Path
import bpy

import os
root = Path(__file__).resolve().parents[1]
work = Path(os.environ.get("BAE_TEST_DIR", str(root/".work"/"post-render"))).resolve()
work.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(root))
import blender_ae
from blender_ae import engine, layer_stack, postprocess
blender_ae.register()
scene = engine.new_scene("Postprocess regression")
bpy.context.window.scene = scene
scene.render.resolution_x = 64
scene.render.resolution_y = 36
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "OPEN_EXR"
scene.render.image_settings.color_mode = "RGBA"
engine.create(scene, "SOLID", "Legacy base", color=(.05,.2,.6,1))
before_objects = {ob.name for ob in scene.objects}
before_rows = len(scene.bae.layers)

def render(name):
    target = work/(name+".exr")
    scene.render.filepath = str(target)
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(str(target),check_existing=False)
    w,h=img.size
    ix=4*((h//2)*w+w//2)
    result=tuple(img.pixels[ix:ix+4])
    bpy.data.images.remove(img)
    print(name,result,flush=True)
    return result

base = render("base")
solid = postprocess.create(scene,"SOLID","Red overlay",(1,0,0,1),1)
assert {ob.name for ob in scene.objects} == before_objects
assert len(scene.bae.layers) == before_rows
red = render("red")
assert red[0] > red[1]+.4 and red[0] > red[2]+.4, red
assert abs(red[0]-base[0])>.1 or abs(red[2]-base[2])>.1
solid.enable_for_render=False
off=render("off")
assert max(abs(a-b) for a,b in zip(base,off))<.03,(base,off)
solid.enable_for_render=True
adjust=postprocess.create(scene,"ADJUST","Adjustment")
assert len(scene.bae.layers)==before_rows
assert {ob.name for ob in scene.objects}==before_objects
assert [e.name for e in postprocess.effects(scene)]==["Red overlay","Adjustment"]
assert adjust.node_group.bl_idname=="CompositorNodeTree"
assert adjust.node_group.nodes.get("Bright/Contrast") or any(n.bl_idname=="CompositorNodeBrightContrast" for n in adjust.node_group.nodes)
neutral=render("neutral")
assert max(abs(a-b) for a,b in zip(red,neutral))<.03,(red,neutral)
alpha=next(n for n in solid.node_group.nodes if n.bl_idname=="CompositorNodeAlphaOver").inputs["Factor"]
alpha.default_value=0
alpha.keyframe_insert("default_value",frame=0)
alpha.default_value=1
alpha.keyframe_insert("default_value",frame=10)
scene.frame_set(0)
animated_off=render("animated_off")
assert max(abs(a-b) for a,b in zip(base,animated_off))<.03
scene.frame_set(10)
animated_on=render("animated_on")
assert max(abs(a-b) for a,b in zip(red,animated_on))<.03
blue=postprocess.create(scene,"SOLID","Blue",(0,0,1,1),1)
assert render("blue")[2]>.9
bpy.ops.scene.move_compositor_effect_to_index(name=blue.name,index=list(scene.compositor_effects).index(solid))
assert render("reordered")[0]>.9
scene.compositor_effects.remove(blue)
# Test ordering when an existing compatible adjustment creates a complex
# legacy stack after post layers. It still remains a legacy 3D row.
legacy=engine.create(scene,"ADJUST","Legacy adjustment")
legacy.obj.location.x += .1
layer_stack.sync(scene)
force=engine.create(scene,"SOLID","Legacy blend",color=(.1,.2,.4,1))
force.blend="ADD"
layer_stack.sync(scene)
generated=layer_stack.current(scene)
assert generated
records=list(scene.compositor_effects)
assert records.index(generated)<records.index(solid)<records.index(adjust)
after_stack=render("after_stack")
assert after_stack[0]>.9 and after_stack[1]<.05 and after_stack[2]<.05,after_stack
saved=work/"native-post.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(saved))
bpy.ops.wm.open_mainfile(filepath=str(saved))
scene=bpy.context.scene
assert [e.name for e in postprocess.effects(scene)]==["Red overlay","Adjustment"]
assert any(r.title=="Legacy adjustment" for r in scene.bae.layers)
print("NATIVE_POST_RENDER PASS",flush=True)
