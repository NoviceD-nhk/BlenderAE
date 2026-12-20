"""Exercise the actual ZIP via Blender's isolated local extension repository."""

import sys
from os import environ
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
assert Path(environ["BLENDER_USER_RESOURCES"]).resolve().is_relative_to(ROOT / ".work")
import tomllib

with (ROOT / "blender_ae" / "blender_manifest.toml").open("rb") as f:
    manifest = tomllib.load(f)
version = manifest["version"].replace("+", ".")
zipfile = ROOT / "dist" / f"blender_ae-{version}.zip"
res = bpy.ops.extensions.package_install_files(
    filepath=str(zipfile), repo="user_default", enable_on_install=True, overwrite=True
)
assert "FINISHED" in res, res
module = "bl_ext.user_default.blender_ae"
assert module in sys.modules
assert hasattr(bpy.types.Scene, "bae")
addon = sys.modules[module]
with Path(addon.__file__).with_name("blender_manifest.toml").open("rb") as f:
    assert tomllib.load(f)["version"] == manifest["version"]
assert "bae_custom_effect" in addon.agent_bridge.api.TOOLS
from importlib import import_module

nodes = import_module(module + ".nodes")
for tree in ("ShaderNodeTree", "GeometryNodeTree", "CompositorNodeTree"):
    library = nodes.catalog(tree, "en_US", "BLENDER_EEVEE")
    assert len(library) > 75
    untranslated = {
        text
        for group, title, _ in library.values()
        for text in (group, title)
        if not any("\u4e00" <= c <= "\u9fff" for c in text)
    }
    assert not untranslated, untranslated
s = addon.engine.new_scene()
assert s.bae.version == 1
bpy.context.window.scene = s
assert bpy.ops.bae.create(form="LIGHT", light_type="SPOT", light_power=352, spot_blend=0.23) == {"FINISHED"}
lamp = addon.model.active(s)
assert lamp.kind == "LIGHT" and lamp.obj.data.type == "SPOT" and lamp.obj.data.energy == 352
assert abs(lamp.obj.data.spot_blend - 0.23) < 0.0001
assert import_module(module + ".gizmo").RADIUS > 0
result = bpy.ops.preferences.addon_disable(module=module)
assert "FINISHED" in result and not hasattr(bpy.types.Scene, "bae")
result = bpy.ops.preferences.addon_enable(module=module)
assert "FINISHED" in result and s.bae.version == 1
print("ZIP INSTALL PASS", flush=True)
