from pathlib import Path
import bpy,sys,numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import blender_ae as ba
from blender_ae import engine,blending,materials,model
ba.register()
s=engine.new_scene(width=128,height=128)
c=bpy.context
c.window.scene=s
s.eevee.taa_render_samples=4
s.render.dither_intensity=0
def take():
    s.render.filepath=str(ROOT/'.work/blend.png')
    bpy.ops.render.render(write_still=True,scene=s.name)
    im=bpy.data.images.load(s.render.filepath,check_existing=False)
    pix=np.array(im.pixels[:]).reshape(128,128,4)
    bpy.data.images.remove(im)
    return np.power((pix[:,:,:3]+.055)/1.055,2.4)

bg=engine.create(s,'SOLID',color=(.2,.4,.6,1))
bg.obj.location.z=-1.3
fg=engine.create(s,'SOLID',color=(.5,.25,.1,1))
for mode,expected in [('NORMAL',[.5,.25,.1]),('MULTIPLY',[.1,.1,.06]),('SCREEN',[.6,.55,.64]),('ADD',[.7,.65,.7])]:
    blending.set_blend(fg.obj,mode)
    fg.blend=mode
    pixel=take()[64,64]
    print(mode,pixel,flush=True)
    assert np.allclose(pixel,expected,atol=.016),(mode,pixel)
engine.delete(s,fg)
engine.create(s,'LIGHT')
cube=engine.create(s,'CUBE',color=(1,.04,.01,1))
cid=cube.name
src=engine.create(s,'ELLIPSE',size=(.82,.82))
src.obj.location.z=2.3
srcid=src.name
cube=s.bae.layers[cid]
base=take()[64,73]
blending.set_matte(s,cube,src,"ALPHA_INV")
s.frame_set(0)
result=take()
print("CENTER,BORDER",result[64,64],result[64,73],base,flush=True)
assert np.allclose(result[64,64],[.2,.4,.6],atol=.025)
assert np.allclose(result[64,73],base,atol=.035)
assert len(cube.obj.data.vertices)==8
src.obj.location.x=.5
result=take()
print("MOVED",result[64,64],result[64,73],flush=True)
assert np.allclose(result[64,73],[.2,.4,.6],atol=.025)
assert result[64,64,0]>.45
blending.remove_matte(cube)
blending.set_blend(cube.obj,'SCREEN')
cube.blend='SCREEN'
result=take()
print("CUBE SCREEN",result[64,64],flush=True)
assert all(result[64,64]>=[.19,.38,.58])
print("BLEND PASS")
ba.unregister()
