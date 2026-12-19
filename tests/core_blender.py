"""Run via Blender --background --factory-startup --python-exit-code 1 -P tests/core_blender.py."""

import sys
import wave
from os import environ
from pathlib import Path

import bpy

WORK = Path(environ.get("BAE_TEST_DIR", str(Path(__file__).resolve().parents[1] / ".work")))
WORK.mkdir(exist_ok=True, parents=True)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from blender_ae import animation, engine, materials
from blender_ae.timing import Span


def check(expr, msg=""):
    if not expr:
        raise AssertionError(msg)


def close(v, w):
    check(abs(v - w) < 0.001, (v, w))


def run():
    s = engine.new_scene(duration=240)
    bpy.context.window.scene = s
    p = s.bae
    ids = []
    for shape in ["SOLID", "NULL", "LIGHT", "TEXT", *engine.SHAPES, "GEOMETRY"]:
        r = engine.create(s, shape)
        ids.append(r.name)
    r = p.layers[ids[0]]
    uid = r.name
    o = r.obj
    a = animation.channels(r)
    for t in (0, 30, 60):
        for k, factor in [("P", 0.1), ("A", 0.05), ("T", 1), ("R", 0.2), ("S", 0.3)]:
            ch = a[k]
            ch.set(ch.indices[0], t * factor)
            ch.insert(t)
    check(a["P"].times() == [0, 30, 60])
    a["P"].ease(30, "BEZIER")
    s.frame_set(30)
    a["P"].auto(30, 0)
    check(all(pt.interpolation == "BEZIER" for _, pt in a["P"].keys_at(30)))
    a["P"].ease(30, "LINEAR")
    s.frame_set(10)
    close(o.location.x, 1)
    close(a["A"].values()[0], 0.5)
    close(a["T"].values()[0], 10)
    print("OK native transform, anchor and opacity")
    for kind in materials.LIBRARY:
        if kind not in materials.MODS and kind not in {"RIGID", "STATIC"}:
            materials.add(o, kind)
    n = materials.effects(o)[0]
    uid_fx = n["bae_fx"]
    ch = dict(materials.fx_controls(n))
    key = next(iter(ch))
    ch[key].set(0, 5)
    ch[key].insert(0)
    ch[key].set(0, 25)
    ch[key].insert(60)
    materials.change(o, uid_fx, "down")
    check(materials.effects(o)[1] == n)
    materials.change(o, uid_fx, "up")
    check(not materials.edited(n))
    gamma = n.node_tree.nodes.new("ShaderNodeGamma")
    check(materials.edited(n))
    controls = dict(materials.fx_controls(n))
    added = [v for v in controls.values() if v.added]
    check(len(added) == 1 and all(v.holder.node == gamma for v in added), [c.label for c in added])
    check(len(controls) == len(ch) + len(added))
    link = n.node_tree.links.new(
        next(q for q in n.node_tree.nodes if q.type == "GROUP_INPUT").outputs[0], gamma.inputs[1]
    )
    check(len(dict(materials.fx_controls(n))) == len(ch))
    n.node_tree.links.remove(link)
    n.node_tree.nodes.remove(gamma)
    check(not materials.edited(n))
    check(len(dict(materials.fx_controls(n))) == len(ch))
    rgb = n.node_tree.nodes.new("ShaderNodeRGB")
    vector = n.node_tree.nodes.new("ShaderNodeVectorMath")
    extra = dict(materials.fx_controls(n))
    value_tag, color = next((k, c) for k, c in extra.items() if c.holder.node == rgb)
    color.insert(0)
    s.frame_set(30)
    result = bpy.ops.bae.color(uid=uid, tag=value_tag, color=(0.2, 0.55, 0.35, 1))
    check("FINISHED" in result)
    check(color.times() == [0, 30])
    close(color.values()[1], 0.55)
    vec = next(c for c in extra.values() if c.holder.node == vector)
    vec.set(2, 4.5)
    vec.insert(30, 2)
    close(vec.values()[2], 4.5)
    check(len(vec.fcurves()) == 1)
    geo = materials.add(o, "NODES")
    geo.node_group.interface.new_socket(name="自定义长度", in_out="INPUT", socket_type="NodeSocketFloat")
    exposed = next(materials.mod_controls(geo))[1]
    exposed.set(0, 1.2)
    close(exposed.values()[0], 1.2)
    from blender_ae import node_controls

    normal = materials.group("MONO")
    example = next(k for k in normal.nodes if k.bl_idname == "ShaderNodeHueSaturation")
    node_controls.entering(normal)
    example.location.x += 12
    node_controls.leaving(normal)
    check(not node_controls.changed(normal))
    node_controls.entering(normal)
    example.inputs["Hue"].default_value = 0.25
    node_controls.leaving(normal)
    check(node_controls.changed(normal))
    changed = list(node_controls.extra(normal, "fx:test"))
    check(len(changed) == 1 and changed[0][1].holder == example.inputs["Hue"], changed)
    bpy.data.node_groups.remove(normal)
    integer = geo.node_group.nodes.new("FunctionNodeInputInt")
    extra = next(c for _, c in materials.mod_controls(geo) if c.added)
    extra.set(0, 7)
    extra.insert(30)
    check(integer.integer == 7 and extra.times() == [30])
    print("OK custom color, vector and geometry controls")
    engine.change_span(s, r, Span.read(r).shift(10))
    engine.change_span(s, r, Span.read(r).trim("in", 24))
    s.frame_set(15)
    check(o.hide_viewport and o.hide_render, (o.hide_viewport, o.hide_render))
    check(a["P"].times() == [10, 40, 70])
    engine.change_span(s, r, Span.read(r).retime(200))
    check(a["P"].times() == [-4, 56, 116], a["P"].times())
    check(extra.times() == [56], extra.times())
    print("OK trim, shift and 200%")
    copy = engine.duplicate(s, r, cut=100)
    cid = copy.name
    r = p.layers[uid]
    o2 = copy.obj
    check(o2.data != o.data and o2.active_material != o.active_material)
    check(o2.animation_data.action != o.animation_data.action)
    check(materials.effects(o2)[0].node_tree != n.node_tree)
    c2 = animation.channels(copy)["P"]
    check(c2.move(56, 64))
    check(a["P"].times() == [-4, 56, 116])
    check(animation.resolve(copy, key).times() == [-4, 116], animation.resolve(copy, key).times())
    for t, x, y in (
        (20, True, True),
        (24, False, True),
        (99, False, True),
        (100, True, False),
        (476, True, True),
        (56, False, True),
    ):
        s.frame_set(t)
        check(
            (o.hide_viewport, o.hide_render, o2.hide_viewport, o2.hide_render) == (x, x, y, y),
            (t, o.hide_viewport, o.hide_render, o2.hide_viewport, o2.hide_render),
        )
    close(o.location.x, 3.0)
    print("OK split, object visibility on in/out, independent mesh, material and F-curves")
    r = engine.create(s, "NULL")
    engine.set_parent(p.layers[uid], r)
    engine.set_parent(p.layers[uid], None)
    engine.delete(s, r)
    tone = WORK / "tone.wav"
    with wave.open(str(tone), "wb") as w:
        w.setparams((1, 2, 48000, 0, "NONE", ""))
        w.writeframes(bytes(48000 * 2 * 2))
    r = engine.load(s, str(tone), 0)
    check(r.end == 60, r.end)
    st = engine.sound_strip(s, r)
    engine.change_span(s, r, Span.read(r).retime(200))
    check((st.left_handle, st.right_handle) == (0, 120), (st.left_handle, st.right_handle))
    engine.change_span(s, r, Span.read(r).shift(18))
    engine.change_span(s, r, Span.read(r).trim("in", 40))
    check((st.left_handle, st.right_handle) == (40, 138), (st.left_handle, st.right_handle))
    print("OK native sound timing")
    path = str(WORK / "core.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    s = bpy.context.scene
    s.frame_set(56)
    r = s.bae.layers[uid]
    close(r.obj.location.x, 3)
    close(animation.channels(r)["A"].values()[0], 1.5)
    check(animation.channels(s.bae.layers[cid])["P"].times() == [-4, 64, 116])
    check(animation.resolve(r, key).times() == [-4, 116])
    print("OK save and reload")
    print("CORE PASS")


if __name__ == "__main__":
    import blender_ae

    blender_ae.register()
    run()
    blender_ae.unregister()
