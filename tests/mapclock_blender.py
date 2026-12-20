# SPDX-License-Identifier: GPL-3.0-or-later
"""Reversed source clocks inside slow and duplicated parents."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import WORK, FrameProbe

from blender_ae import animation, engine, flat, model, projected
from blender_ae import compositions as co
from blender_ae.dialogs import finish
from blender_ae.timing import Span

p = FrameProbe("mapclock", 96, 64, 3)
s = p.scene
s.frame_end = 259


def remap(r, pairs):
    if not r.remap:
        engine.remap(s, r)
    ch = animation.channels(r)["M"]
    ch.disable()
    for f, v in pairs:
        ch.set(0, v)
        ch.insert(f)
    finish(bpy.context)


s.frame_set(0)
r = engine.create(s, "CUBE", "盒子", first=0, duration=120)
r.obj.scale.xyz = (0.1, 0.1, 0.1)
ch = animation.channels(r)["P"]
for f, v in ((0, -2), (120, 2)):
    ch.set(0, v)
    ch.insert(f, 0)
uid = r.name
ball = engine.create(s, "ELLIPSE", "间歇", first=20, duration=20)
key = ball.name
model.select(s, s.bae.layers[uid], toggle=True, sync=False)
a = co.nest(s, "A")
aid = a.name
remap(a, [(0, 4), (120, 0)])
print("source", a.kind, a.obj["bae_seconds"])
b = co.nest(s, "B")
bid = b.name
engine.change_span(s, b, Span.read(b).retime(200))
print("outer", b.kind, b.obj.get("bae_seconds"))


def measure(sc, parent):
    for t in (0, 1, 30, 90, 130, 159, 160, 161, 179, 193, 199, 200, 201, 209):
        sc.frame_set(t)
        arow = parent.source.bae.layers[aid]
        inner = co.sample(s, parent, t)
        frame = co.sample(arow.id_data, arow, inner)
        assert abs(frame - (120 - t * 0.5)) < 1.0e-5
        proxy = co.proxy_objects(sc, parent.name)
        ball = next(o for o in proxy if o["bae_route"].endswith(key))
        cube = next(o for o in proxy if o["bae_route"].endswith(uid))
        d = engine.driver_for(ball, "hide_render").driver
        assert d.is_valid and ball.hide_render == (not (160 < t <= 200)), (
            t,
            frame,
            ball.hide_render,
            d.expression,
        )
        assert abs(cube.location.x - (-2 + frame / 30)) < 0.001, (t, cube.location.x)


measure(s, b)
flat.toggle(s, b)
measure(b.stage, b)
# Remap a second time, and explicitly keep the nested scene's camera.
flat.toggle(s, b)
co.enter(bpy.context, b)
arow = bpy.context.scene.bae.layers[aid]
flat.toggle(bpy.context.scene, arow)
co.back(bpy.context)
b = s.bae.layers[bid]
remap(b, [(0, 0), (30, 3), (90, 0), (165, 4), (240, 0)])


def nested(b):
    stage = b.stage or s
    surface = next(o for o in co.proxy_objects(stage, b.name) if o.get("bae_route") == aid)
    sub = surface[projected.LINK]
    for t in (5, 25, 30, 34, 59, 85, 96, 127, 150, 160, 193, 220):
        s.frame_set(t)
        if stage != s:
            stage.frame_set(t)
        sub.frame_set(t)
        inner = co.sample(s, b, t)
        ar = b.source.bae.layers[aid]
        source = co.sample(ar.id_data, ar, inner)
        ball = next(o for o in co.proxy_objects(sub, bid) if o.get("bae_route", "").endswith(key))
        print("nested", t, "->", inner, source, ball.hide_render, flush=True)
        assert ball.hide_render == (not 20 <= source < 40)


nested(b)
flat.toggle(s, b)
nested(b)
engine.delete(s, b)
print("geometry ok", flush=True)

s.render.fps = 12
path = next(WORK.glob("testmovie*.mp4"))
mov = engine.load(s, str(path), 0)
assert not mov.sound


def color(t):
    return p.render(t)[32, 48, :3]


base = np.array([color(i) for i in range(6)])
print("BASE", base, flush=True)
a = co.nest(s, "倒放")
flat.toggle(s, a)
assert a.kind == "COMP"
remap(a, [(0, 5 / 12), (5, 0), (6, 0)])
aid = a.name
b = co.nest(s, "拉长")
engine.change_span(s, b, Span.read(b).retime(200))


def check():
    for t in (0, 2, 4, 6, 8, 10):
        actual = color(t)
        print("reverse", t, actual, base[5 - t // 2], flush=True)
        assert np.allclose(actual, base[5 - t // 2], atol=0.025)


check()
flat.toggle(s, b)
check()
# Each copy should see a different point along the reverse curve.
uid = b.name
second = engine.duplicate(s, b)
engine.change_span(s, second, Span.read(second).retime(100))
first = s.bae.layers[uid]
first.obj.location.x = -s.bae.width / 4
second.obj.location.x = s.bae.width / 4
first.obj.scale[:2] = second.obj.scale[:2] = (0.5, 0.5)
pic = p.render(4)
print("copies", pic[32, 24], pic[32, 72], flush=True)
assert np.allclose(pic[32, 24, :3], base[3], atol=0.025)
assert np.allclose(pic[32, 72, :3], base[1], atol=0.025)
saved = str(WORK / "mapclock.blend")
bpy.ops.wm.save_as_mainfile(filepath=saved)
bpy.ops.wm.open_mainfile(filepath=saved)
p.scene = s = bpy.context.scene
assert np.mean(abs(p.render(4) - pic)) < 0.002
p.finish("mapclock")
