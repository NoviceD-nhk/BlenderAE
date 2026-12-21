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
from ui_events import WORK
from blender_ae import engine,model,paint,workspace,canvas,postprocess,layer_stack,live_mix,live_adjust
C=bpy.context

def run():
    for _ in range(150):
        if workspace._ready: break
        yield .12
    assert workspace._ready and not paint.errors,paint.errors
    yield .35
    s=C.scene
    # Force the legacy split pipeline with an actual non-normal blend layer.
    row=engine.create(s,"SOLID","Legacy split",color=(.1,.2,.4,1))
    row.blend="ADD"
    layer_stack.sync(s)
    assert layer_stack.current(s), "Expected native legacy layer stack"
    r=postprocess.create(s,"SOLID","Overlay",(1,0,0,1),1)
    layer_stack.sync(s)
    assert list(s.compositor_effects).index(layer_stack.current(s))<list(s.compositor_effects).index(r)
    workspace.redraw(C)
    yield 1.2
    assert not paint.errors, paint.errors
    assert any(k.startswith("post:") for k in live_adjust.sources(s)), live_adjust.sources(s)
    def center():
        screen=live_mix._sessions.get((s.session_uid,C.window.as_pointer()))
        assert screen, "Split-preview GPU session missing"
        buf=screen.color.read()
        w,h=screen.size
        print("BUFFER",buf.dimensions,w,h,flush=True)
        buf.dimensions=w*h*4
        i=4*((h//2)*w+w//2)
        return tuple(float(buf[i+j]) for j in range(4))
    red=center()
    print("SPLIT_RED",red,flush=True)
    assert red[0]>.9 and red[1]<.05 and red[2]<.05,red
    bpy.ops.screen.screenshot(filepath=str(WORK/"split-red.png"))
    r.enable_for_preview=False
    workspace.redraw(C)
    yield .8
    off=center()
    print("SPLIT_OFF",off,flush=True)
    assert max(abs(a-b) for a,b in zip(red,off))>.2,(red,off)
    bpy.ops.screen.screenshot(filepath=str(WORK/"split-off.png"))
    r.enable_for_preview=True
    alpha=next(n for n in r.node_group.nodes if n.bl_idname=="CompositorNodeAlphaOver")
    alpha.inputs["Factor"].default_value=.5
    r.node_group.update_tag()
    workspace.redraw(C)
    yield .8
    half=center()
    print("SPLIT_HALF",half,flush=True)
    assert max(abs(half[i]-(red[i]+off[i])*.5) for i in range(3))<.05,(red,off,half)
    assert not paint.errors,paint.errors
    print("NATIVE_POST_SPLIT PASS",flush=True)
g=run()
def step():
    try:return next(g)
    except StopIteration:pass
    except Exception:traceback.print_exc()
    bpy.ops.wm.quit_blender()
bpy.app.timers.register(step,first_interval=.25)
