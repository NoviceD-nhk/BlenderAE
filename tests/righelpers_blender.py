# SPDX-License-Identifier: GPL-3.0-or-later
"""MMD-style physics siblings and detached helper trees must not become timeline layers."""

import os
import sys
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
WORK = Path(os.environ.get("BAE_TEST_DIR", ROOT / ".work"))
sys.path.insert(0, str(ROOT))
import blender_ae
from blender_ae import engine, native_groups, physics

blender_ae.register()
C = bpy.context
mesh = engine.solid_mesh("测试几何", "CUBE")


def add(coll, name, data=None, parent=None):
    obj = bpy.data.objects.new(name, data)
    coll.objects.link(obj)
    obj.parent = parent
    return obj


def fixture(n, m):
    scene = bpy.data.scenes.new("角色测试")
    C.window.scene = scene
    coll = bpy.data.collections.new("模型")
    scene.collection.children.link(coll)
    root = add(coll, "角色总控")
    root["mmd_tools_version"] = "test"
    arm = add(coll, "骨架", bpy.data.armatures.new("骨架"), root)
    skin = add(coll, "人物", mesh, arm)
    skin.modifiers.new("变形", "ARMATURE").object = arm
    groups = []
    for parent in (root, None):
        bodies = add(coll, "刚体辅助", parent=parent)
        joints = add(coll, "约束辅助", parent=parent)
        bodies.hide_select = joints.hide_select = True
        body = add(coll, "刚体", mesh, bodies)
        physics.rigid(body, "RIGID")
        body.hide_render = True
        body.constraints.new("CHILD_OF").target = arm if parent else None
        joint = add(coll, "关节", parent=joints)
        with C.temp_override(object=joint, active_object=joint, selected_objects=[joint]):
            assert bpy.ops.rigidbody.constraint_add.poll()
            bpy.ops.rigidbody.constraint_add()
        joint.hide_render = True
        joint.rigid_body_constraint.object1 = body
        parts = [bodies, joints, body, joint]
        for template, count in ((body, n), (joint, m)):
            for _ in range(count - 1):
                obj = template.copy()
                coll.objects.link(obj)
                parts.append(obj)
        groups.append(parts)
    C.view_layer.update()
    return scene, root, arm, skin, groups


# One armature, one skinned mesh and thousands of non-renderable objects.
scene, root, arm, skin, groups = fixture(490, 854)
helpers = set(groups[0] + groups[1])
assert len(scene.objects) == 2695
assert native_groups.physics_helpers(scene.objects) == helpers
engine.adopt(scene)
rows = scene.bae.layers
assert len(rows) == 1 and rows[0].obj == root and len(rows[0].native_parts) == 3
assert len(scene.objects) == 2695 and not rows[0].source
assert arm.parent == root and skin.parent == arm and not root.parent
assert not engine.sync_layout(C)
rows[0].enabled = False
engine.refresh(scene)
assert skin.hide_render and all(not o.hide_viewport for o in helpers)
rows[0].enabled = True
engine.refresh(scene)
assert not skin.hide_render and all(o.hide_render for o in groups[0][2:])
assert groups[0][2].constraints[0].target == arm
assert groups[0][3].rigid_body_constraint.object1 == groups[0][2]
assert list(scene.rigidbody_world.collection.objects)
# A visible rigid body outside a hidden branch is a normal layer.
prop = add(scene.collection, "可见道具", mesh)
physics.rigid(prop, "RIGID")
assert engine.sync_layout(C) and len(rows) == 2 and native_groups.find(rows, prop)
assert not engine.sync_layout(C)

# Reproduce the preceding source version: a two-part character layer, many
# loose physics rows, plus a generated precomposition of detached helpers.
scene, root, arm, skin, groups = fixture(490, 854)
scene.bae.native_indexed = True
native_groups.add_group(scene, arm, [arm, skin], 0, False)
native_groups.add_group(scene, root.users_collection[0], groups[1], 1, False)
for obj in [root, *groups[0]]:
    engine.add_row(scene, obj, engine.native_kind(obj), managed=False, index=len(scene.bae.layers), select=False)
engine.refresh(scene)
assert len(scene.bae.layers) == 1349
path = str(WORK / "旧版角色.blend")
bpy.ops.wm.save_as_mainfile(filepath=path)
bpy.ops.wm.open_mainfile(filepath=path)
scene = C.scene
assert engine.sync_layout(C)
rows = scene.bae.layers
assert len(rows) == 1 and len(rows[0].native_parts) == 3, len(rows)
assert not engine.sync_layout(C)
bpy.ops.wm.save_as_mainfile(filepath=path)
bpy.ops.wm.open_mainfile(filepath=path)
assert not engine.sync_layout(C) and len(C.scene.bae.layers) == 1

# Layout owns the attached branches but must never delete the detached copies.
mesh = next(o.data for o in C.scene.objects if o.type == "MESH")
scene, root, arm, skin, groups = fixture(4, 8)
scene.bae.version = 1
assert engine.sync_layout(C) and len(scene.bae.layers) == 1
row = scene.bae.layers[0]
assert row.layout_added and engine.can_delete_layout_object(row)
other = bpy.data.scenes.new("共用场景")
other.collection.objects.link(groups[0][2])
assert not engine.can_delete_layout_object(row)
other.collection.objects.unlink(groups[0][2])
engine.delete(scene, row)
assert set(scene.objects) == set(groups[1])
assert not engine.sync_layout(C) and not scene.bae.layers
print("RIGHELPERS PASS", flush=True)
