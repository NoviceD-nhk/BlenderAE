import bpy,runpy,traceback
from pathlib import Path
root=Path(__file__).resolve().parents[1]
runpy.run_path(str(root/'tools/launch.py'))
from blender_ae import workspace,paint,canvas,model
ticks=0
def verify():
    global ticks
    ticks+=1
    if not workspace._ready and ticks<75:
        return .15
    try:
        assert workspace._ready
        assert not paint.errors,paint.errors
        ctx=bpy.context
        print("语言",ctx.preferences.view.language,ctx.workspace.name,"工作区",len(canvas.views),flush=True)
        assert ctx.preferences.view.language=='zh_HANS'
        assert len(canvas.views)>=3
        bpy.ops.screen.screenshot(filepath=str(root/'.work/demo.png'))
        print("DEMO PASS",flush=True)
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()
def wait_ready():
    if workspace._ready or ticks>=75:
        bpy.app.timers.register(verify,first_interval=1.25)
        return None
    return verify()
bpy.app.timers.register(wait_ready,first_interval=.4)
