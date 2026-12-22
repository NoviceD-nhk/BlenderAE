# SPDX-License-Identifier: GPL-3.0-or-later
"""A single travelling camera, ordinary editable meshes, no parenting or constraints."""
from math import cos, sin, tau
from random import Random

import bpy
from mathutils import Matrix, Vector

from . import engine, model, sequences
from .example import rgb


def xyz(x, depth, height):
    # Use the same front elevation and push-in axis as a blank AE scene.
    return Vector((x, height, -depth))


class Mesh:
    def __init__(self):
        self.verts, self.faces, self.colors = [], [], []

    def face(self, color, *points):
        base = len(self.verts)
        self.verts.extend(xyz(*q) for q in points)
        self.faces.append(tuple(range(base, base + len(points))))
        self.colors.extend([color] * len(points) if isinstance(color, str) else color)

    def cone(self, color, x, y, z, h, radius, top, n=12, phase=0, aspect=1):
        def ring(r, level):
            return [(x+r*cos(phase+i*tau/n), y+r*aspect*sin(phase+i*tau/n), level) for i in range(n)]
        a, b = ring(radius, z), ring(top, z+h)
        for i in range(n):
            self.face(color, a[i-1], a[i], b[i], b[i-1])
        self.face(color, *b)
        self.face(color, *reversed(a))

    def box(self, color, x, y, z, w, d, h):
        self.cone(color, x, y, z, h, w*.707107, w*.707107, 4, tau/8, d/w)

    def build(self, scene, title, mat, pivot=(0,0,0)):
        center = xyz(*pivot)
        data = bpy.data.meshes.new(title)
        data.from_pydata([v-center for v in self.verts], [], self.faces)
        colors = data.color_attributes.new(name="Palette", type="FLOAT_COLOR", domain="POINT")
        lut = {c: rgb(c) for c in set(self.colors)}
        colors.data.foreach_set("color", [f for c in self.colors for f in lut[c]])
        data.materials.append(mat)
        data.update()
        obj = bpy.data.objects.new(title, data)
        engine.container(scene).objects.link(obj)
        obj.location = center
        return engine.add_row(scene, obj, "MESH", select=False).name


def material(name, flat=False):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    tree = m.node_tree
    color = tree.nodes.new("ShaderNodeVertexColor")
    color.layer_name = "Palette"
    color.location = -380, 220
    node = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    tree.links.new(color.outputs[0], node.inputs["Emission Color"])
    node.inputs["Emission Strength"].default_value = 1 if flat else .44
    node.inputs["Specular IOR Level"].default_value = 0
    node.inputs["Base Color"].default_value = (0,0,0,1)
    if not flat:
        tree.links.new(color.outputs[0], node.inputs["Base Color"])
    return m


def create():
    s = engine.new_scene("归航 · BEACON", duration=144, fps=24, camera=False)
    p = s.bae
    p.folded = "dock:library"
    rng = Random(836)
    rand = rng.uniform
    shot = sequences.new_shot(s, "01  穿过海峡", 0, 144)
    sid, cam = shot.name, shot.shot_camera
    cam.data.lens = 32
    cam.data.clip_end = 300
    for t, x, y, z, tx, tz in ((0,-2.6,-24,1.1,-.65,3.3), (70,-.6,-15,2.6,-.2,3.65),
                               (143,3.5,-9,5.1,0,4.1)):
        cam.location = xyz(x, y, z)
        forward = (xyz(tx, 6, tz) - cam.location).normalized()
        right = forward.cross(Vector((0,1,0))).normalized()
        cam.rotation_euler = Matrix((right, right.cross(forward), -forward)).transposed().to_euler()
        for path in ("location", "rotation_euler"):
            cam.keyframe_insert(data_path=path, frame=t)
    lit = material("海峡 · 岩石与建筑")
    flat = material("海峡 · 天光与倒影", True)
    sun = engine.create(s, "LIGHT", "夕阳", light_type="SUN", defer_refresh=True).obj
    sun.rotation_euler = xyz(-1,.6,-.68).to_track_quat("-Z","Y").to_euler()
    sun.data.energy = 3.25
    sun.data.color = (1,.82,.64)
    sun.data.angle = .025
    sky = Mesh()
    levels = [(-12,"ffb86e"), (2,"ffcb81"), (13,"ff9668"), (24,"dc7481"), (45,"56558a"), (94,"1f2f56")]
    for (lo, a), (hi, b) in zip(levels, levels[1:]):
        sky.face([a,a,b,b],(-140,96,lo),(140,96,lo),(140,96,hi),(-140,96,hi))
    sky.face("fff3ba", *((18+6*cos(i*tau/80),84,12+6*sin(i*tau/80)) for i in range(80)))
    for i in range(35):
        x, z, w = rand(-58,55), rand(5,30), rand(2,19)
        r = rand(.08,.68)
        sky.face(rng.choice(["ffbe8c","ffac83","fac393"]),(x-w,80,z),(x,80,z+r),(x+w,80,z),(x+3,80,z-.07))
    sky.build(s, "暮色与落日", flat, (18,84,12))
    for i, (y, col, h) in enumerate(((66,"da8580",10),(42,"af7180",7),(25,"725779",5))):
        m = Mesh()
        x = -80
        while x < 80:
            w = rand(3,10)
            height = h * rand(.25,1.3) * (.38 if abs(x) < 18 else 1)
            m.cone(col,x,y,-.3,height,w*1.7,.25*w,7,rand(-1,1),.5)
            x += w
        m.build(s, f"远山 {i+1}", flat, (0,y,0))
    m = Mesh()
    m.face(["12304a","12304a","78b4b0","78b4b0"],(-100,-28,0),(100,-28,0),(100,70,0),(-100,70,0))
    for _ in range(1150):
        x, y = rand(-25,25), rand(-22,24)
        w = rand(.05,1.24)
        color = rng.choice(["315674","40728a","598e9b","47808a","213f5f"])
        if abs(x-(-2+(y+24)*.19)) < rand(.3,3):
            color = rng.choice(["ffb276","ffdb89","dc8b75"])
        m.box(color,x,y,.008,w,rand(.022,.124),.002)
    m.build(s, "海面与波光", flat)
    slate = ("2a2944","453659","533b59","775064","493d58")
    gold, ivory, red, dark = "ffc361","ffe7bd","ef4636","17223a"

    def rock(m, x, y, w, h, palette=slate):
        n = rng.randrange(5,9)
        m.cone(rng.choice(palette),x,y,-.15,h+.15,w,.68*w,n,rand(-1,1),.85)

    def pine(m, x, y, z, h):
        m.cone("43293a",x,y,z,.4*h,.05*h,.038*h,6)
        for i in range(3):
            m.cone(("133341","185052","297066")[i],x,y,z+h*(.18+i*.21),h*.45,h*(.24-.042*i),.008,7)

    island = Mesh()
    island.cone("8a5856",0,6,-.2,1.42,5.2,4.35,13,0,.73)
    island.cone("cc894b",0,6,1.21,.06,4.37,4.26,13,0,.73)
    for i in range(48):
        a = tau*i/48
        rock(island, 4.8*cos(a),6+3.6*sin(a),rand(.43,1.37),rand(.38,1.23))
    island.build(s, "灯塔岛 · 岩岸", lit, (0,6,0))
    trees = Mesh()
    for _ in range(40):
        x, y = rand(-4,4),rand(4,8.7)
        if x*x+(y-6)**2*1.8 < 16 and (y>7 or abs(x)>2.9):
            pine(trees,x,y,1.25,rand(.68,2.65))
    trees.build(s, "松林", lit, (0,6,1))
    for sign in (-1,1):
        m = Mesh()
        for i in range(40):
            x, y = sign*rand(4.6,11), rand(-16,-9)
            h = rand(.64,1.6)*(abs(x)-3)
            rock(m,x,y,rand(.9,1.85),h,("15213c","242340","352d4c"))
            pine(m,x,y,h,rand(1,4))
        for _ in range(32):
            rock(m,sign*rand(3.7,12),rand(-16,-6),rand(.3,1.3),rand(.2,.96))
        m.build(s, "前景 · " + ("左岸" if sign < 0 else "右岸"),lit,(sign*6,-12,0))
    m = Mesh()
    for z, height, a, b, color in ((1.26,.27,1.06,1,dark), (1.53,1.34,.92,.81,ivory),
                                   (2.87,1.1,.81,.72,red), (3.97,1.11,.72,.64,ivory),
                                   (5.08,.9,.64,.56,red), (5.98,.25,.6,.83,ivory),
                                   (6.23,.15,.92,.92,dark),(6.38,.17,.55,.55,red),
                                   (7.28,.1,.65,.65,dark),(7.38,.58,.73,.1,red),(7.91,.65,.045,.025,dark)):
        m.cone(color,0,6,z,height,a,b,20)
    for z in (2.37,3.34,4.44,5.42):
        m.box(dark,0,6-(1.01-.08*z),z,.23,.1,.33)
        m.box(gold,0,6-(1.07-.08*z),z+.04,.16,.04,.24)
    m.box(dark,0,5.1,1.52,.42,.11,.74)
    for i in range(12):
        a = tau*i/12
        m.cone(dark,.85*cos(a),6+.85*sin(a),6.36,.42,.018,.018,6)
        if i%2==0:
            m.cone(dark,.53*cos(a),6+.53*sin(a),6.52,.8,.036,.036,6)
    m.cone(dark,0,6,6.76,.035,.88,.88,24)
    m.build(s, "灯塔 · 塔身", lit, (0,6,1.26))
    m = Mesh()
    m.cone("fff29d",0,6,6.54,.75,.5,.5,16)
    m.build(s,"灯室",flat,(0,6,6.54))
    m = Mesh()
    for x, y in ((-1.84,5),(1.96,5.7)):
        m.box(ivory,x,y,1.27,1.46,1.42,.88)
        for sign in (-1,1):
            m.face(red,(x+sign*.9,y-.84,2.08),(x+sign*.9,y+.84,2.08),(x,y+.84,2.8),(x,y-.84,2.8))
            m.box(dark,x+sign*.44,y-.72,1.59,.3,.04,.34)
            m.box(gold,x+sign*.44,y-.75,1.64,.22,.02,.24)
        m.face(ivory,(x-.8,y-.71,2.1),(x+.8,y-.71,2.1),(x,y-.71,2.8))
        m.box(red,x,y-.73,1.26,.32,.06,.69)
        m.box("9a4741",x+.39,y+.2,2.32,.2,.22,.57)
    m.build(s, "守塔人小屋", lit, (0,5,1.27))
    m = Mesh()
    for i in range(27):
        y = -3+i*.25
        m.box("995346" if i%2 else "b96b48",1.65,y,.65+i*.02,1.14,.234,.09)
        if i%4==0:
            for x in (1.16,2.14):
                m.cone("543443",x,y,-.1,1.12+i*.02,.065,.065,8)
                m.cone(ivory,x,y,1+i*.02,.09,.07,.07,8)
    m.build(s, "木栈桥",lit,(1.65,0,0))
    for i, (x,y) in enumerate(((-2,-6.5),(-1.7,-1.5),(3.5,-3.5))):
        m = Mesh()
        m.cone(red,x,y,0,.32,.31,.18)
        m.cone(dark,x,y,.32,.5,.06,.06)
        m.cone(gold,x,y,.8,.14,.09,.09)
        key = m.build(s,"浮标",lit,(x,y,0))
        buoy = p.layers[key].obj
        for t in range(0,161,20):
            buoy.location.y = .059*sin(t*.14+i)
            buoy.keyframe_insert(data_path="location",index=1,frame=t)
    p.layers.move(p.layers.find(cam["bae_id"]),0)
    sequences.navigate(s)
    engine.refresh(s)
    s.frame_set(68)
    model.select(s,p.layers[sid],sync=False)
    p.layers[sid].expanded = "PRT"
    return s
