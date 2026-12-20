# SPDX-License-Identifier: GPL-3.0-or-later
"""Agent tools must return an ordinary, editable Blender AE project after reload."""

import json
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import ROOT, WORK, FrameProbe

from blender_ae import agent, animation, engine, materials

probe = FrameProbe("agent", 96, 64, 3)
ctx = bpy.context
session = "test"
scope = agent.run(ctx, "bae_project", {}, session)["composition"]


def call(tool, **args):
    result = agent.run(ctx, "bae_" + tool, {"composition": scope, **args}, session)
    json.dumps(result, allow_nan=False)
    return result


def reject(tool, **args):
    try:
        call(tool, **args)
    except ValueError as exc:
        print("REJECT", exc, flush=True)
        return
    raise AssertionError((tool, args))


spec = json.loads((ROOT / "examples" / "双色印刷.json").read_text(encoding="utf8"))
reject("create_layer", form="SOLID", name="图层 1")
reject("create_layer", form="TEXT", name="片头标题")
reject("create_layer", form="SOLID", name="背景底色", python="unexpected")
rgb = (0.3, 0.6, 0.1)
uid = call("create_layer", form="SOLID", name="背景底色", color=[*rgb, 1])["id"]
assert "ShaderNodeScript" not in call("nodes", layer=uid)["nodes"]
for kind in call("nodes", layer=uid)["nodes"]:
    assert call("nodes", layer=uid, type=kind)["outputs"], kind
assert len(call("nodes", layer=uid, type="ShaderNodeMix", settings={"data_type": "RGBA"})["inputs"]) >= 3
before = len(bpy.data.node_groups)
assert call("custom_effect", layer=uid, validate_only=True, **spec)["valid"]
reject("custom_effect", layer=uid, **{**spec, "output": "ink.2"})
reject(
    "custom_effect",
    layer=uid,
    **{**spec, "controls": spec["controls"] + [{"name": "未接线", "default": [1, 0, 0]}]},
)
for bad in (
    {"type": "ShaderNodeScript"},
    {"inputs": {"0": "luma.0"}},
    {"settings": {"name": "bad"}},
    {"label": "Node"},
    {"inputs": {"999": "$source"}},
):
    nodes = [{**spec["nodes"][0], **bad}, *spec["nodes"][1:]]
    reject("custom_effect", layer=uid, **{**spec, "nodes": nodes})
assert len(bpy.data.node_groups) == before and not call("layer", layer=uid)["effects"]
fx = call("custom_effect", layer=uid, **spec)
assert len(fx["graph"]["nodes"]) == 5
assert [p["name"] for p in fx["controls"]] == [p["name"] for p in spec["controls"]]
tag = fx["controls"][2]["tag"]
params = {"layer": uid, "tag": tag}
keys = [{"frame": 0, "value": 0, "interpolation": "BEZIER"}, {"frame": 24, "value": 1}]
reject("set_property", **params, keys=[keys[0], {"frame": 24, "value": 2}])
assert not call("effect", layer=uid, effect=fx["id"])["controls"][2]["frames"]
call("set_property", **params, keys=keys)
reject("set_property", **params, keys=keys)
reject("set_property", **params, value=0.4)
reject("set_property", **params, keys=[{"frame": i + 1, "value": 0} for i in range(9)])
a = probe.render(0)[32, 48, :3]
b = probe.render(24)[32, 48, :3]
print("CHECK DUOTONE", a, b, flush=True)
assert np.allclose(a, rgb, atol=0.01) and np.abs(a - b).max() > 0.1
call("toggle_effect", layer=uid, effect=fx["id"], enabled=False)
assert np.allclose(probe.render(24)[32, 48, :3], a, atol=0.01)
call("toggle_effect", layer=uid, effect=fx["id"], enabled=True)
adj = call("create_layer", form="ADJUST", name="全局反相")["id"]
for kind in call("nodes", layer=adj)["nodes"]:
    assert call("nodes", layer=adj, type=kind)["outputs"], kind
adjfx = call(
    "custom_effect",
    name="底片反相",
    layer=adj,
    output="inverse.0",
    controls=[{"name": "反相程度", "default": 1, "min": 0, "max": 1}],
    nodes=[
        {
            "id": "inverse",
            "label": "反转明暗",
            "type": "CompositorNodeInvert",
            "inputs": {"0": "$source", "Factor": "$反相程度"},
        }
    ],
)
assert np.allclose(probe.render(0)[32, 48, :3], 1 - a, atol=0.015)
assert call("add_effect", layer=uid, kind="GAMMA")["controls"][0]["name"] == "伽马"
reject("add_effect", layer=uid, kind="CUSTOM")
assert call("add_effect", layer=adj, kind="BRIGHT")["controls"]
text = call("create_layer", form="TEXT", text="春", name="主标题")["id"]
null = call("create_layer", form="NULL", name="标题总控")["id"]
call("edit_layer", layer=text, text="春日", parent=null)
call(
    "set_property",
    layer=null,
    tag="P",
    keys=[{"frame": 5, "value": [1, 2, 0]}, {"frame": 30, "value": [3, 2, 0]}],
)
reject("edit_layer", layer=null, parent=text)
ctx.scene.bae.layers[text].locked = True
reject("edit_layer", layer=text, text="改写")
assert not call("audit")["issues"], call("audit")
file = str(WORK / "可编辑工程.blend")
bpy.ops.wm.save_as_mainfile(filepath=file)
bpy.ops.wm.open_mainfile(filepath=file)
scope = agent.run(ctx, "bae_project", {}, session)["composition"]
assert call("layer", layer=text)["text"] == "春日"
assert call("layer", layer=text)["parent"] == null
assert call("effect", layer=uid, effect=fx["id"])["controls"][2]["frames"] == [0, 24]
row = ctx.scene.bae.layers[uid]
node = materials.effects(row.obj)[0]
assert node["kind"] == "CUSTOM" and not materials.edited(node)
assert animation.resolve(row, tag).fcurves()[0].keyframe_points[0].interpolation == "BEZIER"
node.inputs["亮部纸色"].default_value = (0.1, 0.25, 0.7, 1)
assert np.isclose(call("effect", layer=uid, effect=fx["id"])["controls"][1]["value"][2], 0.7)
copy = engine.duplicate(ctx.scene, row)
assert materials.effects(copy.obj)[0].node_tree != node.node_tree
assert not call("audit")["issues"]
new = call("create_composition", name="第二镜头", duration=90, width=480, height=270, fps=25)
reject("create_layer", form="SOLID", name="错误的合成")
scope = new["composition"]
assert new["end"] == 90 and new["fps"] == 25
assert call("frame", frame=45)["frame"] == 45
ball = call("create_layer", form="SPHERE", name="产品模型")["id"]
assert call("edit_layer", layer=ball, accept_lights=False)["accept_lights"] is False
tree = materials.tree_for(ctx.scene.bae.layers[ball].obj)
user = tree.nodes.new("ShaderNodeRGB")
dst = tree.nodes["BA.Surface"].inputs[0]
tree.links.new(user.outputs[0], dst)
reject("custom_effect", layer=ball, **spec)
assert dst.links[0].from_node == user
probe.finish("agent")
