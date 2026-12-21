# SPDX-License-Identifier: GPL-3.0-or-later
"""A generated multipart scene, two shots, and a character with animated bones."""

import os
import sys
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
WORK = Path(os.environ.get("BAE_TEST_DIR", ROOT / ".work"))
sys.path.insert(0, str(ROOT))
import blender_ae
from blender_ae import engine, layer_space, layer_stack, model, native_groups

blender_ae.register()
C = bpy.context


def create(name, data, collection):
    obj = bpy.data.objects.new(name, data)
    collection.objects.link(obj)
    return obj


def branch(name, parent):
    coll = bpy.data.collections.new(name)
    parent.children.link(coll)
    return coll


s = bpy.data.scenes.new("城市")
C.window.scene = s
bridge = branch("天桥", s.collection)
mesh = engine.solid_mesh("原始几何", "CUBE")
parts = []
for n in range(10):
    sub = branch("部件", bridge)
    for i in range(100):
        part = create("零件", mesh, sub)
        part.location = (n, i, 0)
        parts.append(part)
sub.objects.link(parts[0])
parts[0].hide_render = True
parts[1].hide_viewport = True
parts[2].parent = parts[3]
parts[4].keyframe_insert(data_path="location", frame=1)
parts[4].location.z = 3
parts[4].keyframe_insert(data_path="location", frame=11)
bpy.ops.object.armature_add()
rig = C.object
rig.name = "人物骨架"
root = create("导入根节点", None, s.collection)
rig.parent = root
bone = rig.pose.bones[0]
bone.keyframe_insert(data_path="location", frame=1)
bone.location.x = 1.25
bone.keyframe_insert(data_path="location", frame=11)
costume = []
for i in range(80):
    item = create("服饰", mesh, s.collection)
    if i % 2:
        item.parent = rig
        item.parent_type = "BONE"
        item.parent_bone = bone.name
    else:
        item.parent = root
        item.modifiers.new("蒙皮", "ARMATURE").object = rig
    costume.append(item)
spare = create("备用", bpy.data.cameras.new("备用"), s.collection)
main = create("主视角", bpy.data.cameras.new("主视角"), sub)
s.camera = main
s.frame_set(11)
original = costume[1].matrix_world.copy()
old_count = len(s.objects)
engine.adopt(s)
rows = s.bae.layers
assert len(rows) == 4 and s.camera == main, [r.title for r in rows]
assert len(s.objects) == old_count + 2 and not any(o.get("bae_proxy") for o in s.objects)
character = native_groups.find(rows, rig)
group = native_groups.find(rows, parts[0])
assert character.title == rig.name and len(character.native_parts) == 82
assert group.title == bridge.name and len(group.native_parts) == 1000
assert group.source and not group.source.bae.layers and set(group.source.objects) == set(parts)
assert not engine.can_remap(group) and not engine.can_delete_layout_object(group)
assert native_groups.find(rows, costume[0]) == native_groups.find(rows, costume[1]) == character
assert not engine.sync_layout(C)
assert parts[0].name in sub.objects and parts[2].parent == parts[3]
assert parts[1].hide_viewport and parts[0].hide_render and parts[4].animation_data.action
assert rig.parent == root and costume[0].modifiers[0].object == rig
assert not costume[0].animation_data and not parts[5].animation_data
s.frame_set(11)
assert costume[1].matrix_world == original
character.obj.location.x = 3
group.obj.location.y = 6
s.frame_set(1)
assert abs(bone.location.x) < 1e-5
s.frame_set(11)
assert abs(bone.location.x - 1.25) < 1e-5
assert abs(costume[1].matrix_world.translation.x - original.translation.x - 3) < 1e-5
assert abs(parts[4].matrix_world.translation.y - 10) < 1e-5
assert abs(parts[4].matrix_world.translation.z - 3) < 1e-5
# A full rig and the whole scene share a single orthographic camera. The
# working preview can read those two passes without expanding 1,082 members.
model.select_ids(s, [character.name, group.name])
assert layer_space.toggle(s, character)
engine.refresh(s)
assert len(s[layer_space.STAGE].view_layers) == 2 and len(rows) == 4
parts_2d = layer_stack.layout(s, preview=True)
assert len(parts_2d) == 2 and all(p.canvas and len(p.objects) == 1 for p in parts_2d)
assert costume[0].active_material and costume[0].active_material.get(layer_space.HELPER)
s.frame_set(1)
moved = costume[1].matrix_world.copy()
s.frame_set(11)
assert costume[1].matrix_world != moved
assert not layer_space.toggle(s, character)
engine.refresh(s)
assert not s.get(layer_space.STAGE) and not mesh.materials and not costume[0].material_slots
assert rig.parent == root and parts[0].name in sub.objects
character.solo = True
engine.refresh(s)
assert all(o.hide_render for o in parts) and not costume[1].hide_render
character.solo = False
group.first = 5
engine.refresh(s)
assert parts[0].hide_render and parts[1].hide_viewport and not parts[2].hide_render
s.frame_set(4)
assert parts[2].hide_render and parts[2].hide_viewport
s.frame_set(11)
assert not parts[2].hide_render and not parts[2].hide_viewport
group.first = 1
engine.refresh(s)
assert s.camera == main
added_accessory = create("后加的配饰", mesh, s.collection)
added_accessory.modifiers.new("骨架", "ARMATURE").object = rig
assert engine.sync_layout(C)
assert len(rows) == 4 and native_groups.find(rows, added_accessory) == character
bpy.data.objects.remove(added_accessory, do_unlink=True)
assert engine.sync_layout(C) and len(character.native_parts) == 82
file = str(WORK / "分组合成.blend")
bpy.ops.wm.save_as_mainfile(filepath=file)
bpy.ops.wm.open_mainfile(filepath=file)
s = C.scene
rows = s.bae.layers
assert not engine.sync_layout(C) and len(rows) == 4
assert s.camera.name == "主视角"
group = next(r for r in rows if r.kind == "COMP")
assert len(group.native_parts) == len(group.source.objects) == 1000
bpy.data.objects.remove(group.native_parts[-1].obj, do_unlink=True)
assert engine.sync_layout(C) and len(group.native_parts) == 999
engine.delete(s, group)
assert len(rows) == 3 and not engine.sync_layout(C)
assert sum(o.type == "MESH" for o in s.objects) == 1079

# Later Layout imports can be deleted, but a group shared with another scene is protected.
mesh = bpy.data.meshes["原始几何"]
added = [create("布局新增", mesh, s.collection) for _ in range(25)]
names = [o.name for o in added]
C.view_layer.objects.active = added[7]
added[7].select_set(True)
assert engine.sync_layout(C)
layer = native_groups.find(rows, added[7])
assert layer == model.active(s) and engine.can_delete_layout_object(layer)
engine.delete(s, layer)
assert not any(name in bpy.data.objects for name in names)
assert not engine.sync_layout(C) and len(rows) == 3
arm = create("新骨架", bpy.data.armatures.new("骨架"), s.collection)
arm.hide_viewport = True
accessory = create("头饰", mesh, s.collection)
accessory.parent = arm
assert engine.sync_layout(C)
layer = native_groups.find(rows, arm)
assert layer.enabled and not accessory.hide_viewport and engine.can_delete_layout_object(layer)
remote = bpy.data.scenes.new("其他场景")
remote.collection.objects.link(accessory)
assert not engine.can_delete_layout_object(layer)
engine.delete(s, layer)
assert accessory.name in remote.objects and not engine.sync_layout(C)

# Previous versions adopted objects individually. Customized rows must survive.
old = bpy.data.scenes.new("旧时间轴")
C.window.scene = old
parts = [create("场景部件", mesh, old.collection) for _ in range(40)]
engine.adopt(old, parts)
rows = old.bae.layers
rows[1].first = 5
rows[2].label = "保留名称"
rows[3].locked = True
parts[4]["bae_markers"] = "[]"
assert engine.sync_layout(C)
assert len(rows) == 5 and len(rows[0].native_parts) == 36, [(r.title, r.kind) for r in rows]
assert rows[1].first == 5 and rows[2].title == "保留名称" and rows[3].locked
assert not engine.sync_layout(C)
single = bpy.data.scenes.new("单机位")
C.window.scene = single
cam = create("镜头", bpy.data.cameras.new("镜头"), single.collection)
for i in range(4):
    create("小场景", mesh, single.collection)
engine.adopt(single)
assert single.camera == cam and len(single.bae.layers) == 5 and len(single.objects) == 5

# Compare the rendered silhouette before and after conversion. A second top
# collection stays independent, and each source remains lazy until opened.
scene = bpy.data.scenes.new("像素对照")
C.window.scene = scene
scene.render.engine = "BLENDER_EEVEE"
scene.render.resolution_x = scene.render.resolution_y = 64
scene.render.resolution_percentage = 100
scene.render.film_transparent = True
scene.render.image_settings.color_mode = "RGBA"
scene.render.dither_intensity = 0
scene.eevee.taa_render_samples = 2
scene.render.filepath = str(WORK / "原生画面.png")
scene.camera = create("单机位", bpy.data.cameras.new("测试"), scene.collection)
scene.camera.location.z = 20
scene.camera.data.type = "ORTHO"
scene.camera.data.ortho_scale = 16
for side in (-1, 1):
    coll = branch("两岸", scene.collection)
    for n in range(20):
        piece = create("台阶", mesh, coll)
        piece.location = (side * (1 + n % 4), n // 4, 0)
        piece.scale = (0.45, 0.45, 0.45)


def render():
    scene.frame_set(1)
    bpy.ops.render.render(write_still=True)
    pic = bpy.data.images.load(scene.render.filepath, check_existing=False)
    alpha = tuple(pic.pixels[3::4])
    bpy.data.images.remove(pic)
    return alpha


before = render()
assert 0 < sum(before) < len(before)
engine.adopt(scene)
assert len(scene.bae.layers) == 3 and render() == before
groups = [r for r in scene.bae.layers if r.source]
assert all(len(r.native_parts) == 20 and not r.source.bae.layers for r in groups)
groups[0].enabled = False
engine.refresh(scene)
assert 0 < sum(render()) < sum(before)
print("NATIVEGROUPS PASS", flush=True)
