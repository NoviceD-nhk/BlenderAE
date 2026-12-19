import bpy
from pathlib import Path
from blender_ae import canvas, workspace, model, animation, paint, materials

C=bpy.context
ROOT=Path(__file__).resolve().parents[1]


def panel(role):
    area=next(a for a in C.screen.areas if workspace.role(a)==role)
    return workspace.region(area),canvas.views[area.as_pointer()]


def hit(cmd,role='TIME'):
    reg,c=panel(role)
    rec=next(((l,t,r,b) for l,t,r,b,item in c.hits if item==cmd),None)
    if not rec:
        raise AssertionError((cmd,role,[x[-1] for x in c.hits if x[-1][0]==cmd[0]][:12]))
    l,t,r,b=rec
    return int(reg.x+(l+r)*.5*c.scale),int(reg.y+reg.height-(t+b)*.5*c.scale)


def event(key,xy,value='PRESS',**mods):
    C.window.event_simulate(type=key,value=value,x=xy[0],y=xy[1],**mods)


def press(key,xy,**mods):
    event(key,xy,**mods)
    yield .065
    event(key,xy,'RELEASE',**mods)
    yield .1


def gesture(xy,end=None,escape=False):
    event('MOUSEMOVE',xy,'NOTHING')
    yield .09
    event('LEFTMOUSE',xy)
    yield .09
    if end:
        event('MOUSEMOVE',end,'NOTHING')
        yield .12
    if escape:
        yield from press('ESC',end or xy)
    event('LEFTMOUSE',end or xy,'RELEASE')
    yield .22


def exercise(uid):
    def row():
        return C.scene.bae.layers[uid]
    def position():
        return animation.channels(row())['P']
    assert not paint.errors,paint.errors
    print("UI input start",flush=True)
    yield from gesture(hit(('clock',uid,'R')))
    assert animation.channels(row())['R'].times()==[30], animation.channels(row())['R'].times()
    print("OK stopwatch",flush=True)
    xy=hit(('value',uid,'P',0))
    start=position().values()[0]
    end=(xy[0]+65,xy[1])
    yield from gesture(xy,end)
    print("VALUE",start,position().values(),position().times(),flush=True)
    assert abs(position().values()[0]-start)>.2
    assert 30 in position().times()
    previous=position().values()[0]
    yield from gesture(xy,end,True)
    assert abs(position().values()[0]-previous)<.0001
    print('OK value drag and cancel',flush=True)
    yield from gesture(xy)
    assert canvas.typing
    for key in ['MINUS','ONE','PERIOD','TWO','FIVE','RET']:
        yield from press(key,xy)
    assert abs(position().values()[0]+1.25)<.001, position().values()
    print("OK numeric entry",flush=True)
    xy=hit(('key',uid,'P',90.0))
    _,c=panel('TIME')
    fpx=c.track.px*c.scale
    yield from gesture(xy,(int(xy[0]+round(fpx*15)),xy[1]))
    assert 105 in position().times(),position().times()
    print("OK move key",flush=True)
    yield from press('T',xy)
    assert row().expanded=='T',row().expanded
    yield from press('P',xy)
    assert row().expanded=='P'
    print("OK shortcut",flush=True)
    dest=hit(('bar',uid))
    start=hit(('effect','NOISE'),'RIGHT')
    yield from gesture(start,dest)
    assert len(materials.effects(row().obj))==1,materials.effects(row().obj)
    print("OK effect drag",flush=True)
    bpy.ops.screen.screenshot(filepath=str(ROOT/'.work/edited.png'))
    yield .25
    yield from press('D',dest,ctrl=True)
    assert len(C.scene.bae.layers)==5,len(C.scene.bae.layers)
    yield from press('Z',dest,ctrl=True)
    yield .28
    assert len(C.scene.bae.layers)==4,len(C.scene.bae.layers)
    print("OK duplicate and undo",flush=True)
    assert not paint.errors,paint.errors

    fx=materials.effects(row().obj)[0]
    yield from gesture(hit(('nodes',fx['bae_fx']),'LEFT'))
    yield .4
    area=workspace.node_area(C)
    assert area and area.spaces.active.edit_tree==fx.node_tree,(area,area.spaces.active.edit_tree if area else None)
    print("OK open node group",flush=True)
    from blender_ae import nodes
    items=nodes.library(area.spaces.active)
    print('NODE COUNT',len(items),flush=True)
    assert len(items)>35
    assert 'ShaderNodeGamma' in items
    nodes.add(C,'ShaderNodeGamma')
    assert materials.edited(fx)
    yield .2
    bpy.ops.screen.screenshot(filepath=str(ROOT/'.work/nodes.png'))
    yield from gesture(hit(('leave_nodes',)))
    assert not workspace.node_area(C)
    assert not paint.errors,paint.errors
    print("OK edit and return",flush=True)

    from blender_ae import engine,point_tools,deform
    s=C.scene
    panel_row=engine.create(s,'SOLID','图钉测试',size=(5,4))
    panel_row.obj.location.z=2
    scene_uid=panel_row.name
    s.frame_set(0)
    model.sync_view(s)
    workspace.redraw()
    yield .3
    yield from gesture(hit(('tool','PIN')))
    assert C.scene.bae.tool=='PIN',C.scene.bae.tool
    area=next(a for a in C.screen.areas if a.type=='VIEW_3D')
    reg=workspace.region(area)
    def view_pt(x,y):
        with C.temp_override(area=area,region=reg):
            xy=point_tools.project(C,panel_row.obj,(x,y))
            return (int(reg.x+xy.x),int(reg.y+xy.y))
    a,b=view_pt(-1,0),view_pt(1,0)
    yield from gesture(a)
    yield from gesture(b)
    assert len(list(deform.pin_channels(panel_row.obj)))==2,list(deform.pin_channels(panel_row.obj))
    C.scene.frame_set(20)
    yield .12
    yield from gesture(a,view_pt(-1,1))
    ch=list(deform.pin_channels(panel_row.obj))[0][1]
    assert ch.times()==[0,20], ch.times()
    assert abs(ch.values()[1]-1)<.02, ch.values()
    print('OK click and drag pins',flush=True)
    yield from press('ESC',a)
    assert s.bae.tool==''
    yield from gesture(hit(('tool','PEN')))
    for pos in ((-1,-1),(1,-1),(1,1),(-1,1)):
        yield from gesture(view_pt(*pos))
    yield from press('RET',a)
    assert deform.mask_node(panel_row.obj)
    print('OK draw mask',flush=True)
    yield from press('ESC',a)
    assert not paint.errors,paint.errors
