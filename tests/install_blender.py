"""Exercise the actual ZIP via Blender's isolated local extension repository."""
import bpy
from pathlib import Path
import sys
from os import environ

ROOT=Path(__file__).resolve().parents[1]
assert Path(environ['BLENDER_USER_RESOURCES']).resolve().is_relative_to(ROOT/'.work')
zipfile=next((ROOT/'dist').glob('blender_ae-*.zip'))
res=bpy.ops.extensions.package_install_files(filepath=str(zipfile),repo="user_default",enable_on_install=True,overwrite=True)
assert 'FINISHED' in res,res
module='bl_ext.user_default.blender_ae'
assert module in sys.modules
assert hasattr(bpy.types.Scene,'bae')
addon=sys.modules[module]
s=addon.engine.new_scene()
assert s.bae.version==1
result=bpy.ops.preferences.addon_disable(module=module)
assert 'FINISHED' in result and not hasattr(bpy.types.Scene,'bae')
result=bpy.ops.preferences.addon_enable(module=module)
assert 'FINISHED' in result and s.bae.version==1
print("ZIP INSTALL PASS",flush=True)
