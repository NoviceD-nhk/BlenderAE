# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate an alpha atlas of the Blender 5.3 built-in icons with its own UI.
Development only. Run in a disposable factory Blender at 1510x930, UI scale 1.5.
Only the 160 icon masks are retained. Never run in a user's open session.
"""

import os
import traceback
import zlib
from pathlib import Path

import bpy
import numpy as np

root = Path(__file__).resolve().parents[1]
assert Path(os.environ["BLENDER_USER_RESOURCES"]).resolve().is_relative_to(root / ".work")
names = """HIDE_OFF HIDE_ON SOLO_OFF SOLO_ON UNLOCKED LOCKED ADD REMOVE DOWNARROW_HLT RIGHTARROW X CHECKMARK TRIA_DOWN TRIA_RIGHT TRIA_UP TRIA_LEFT PLAY PAUSE FRAME_PREV FRAME_NEXT PREV_KEYFRAME NEXT_KEYFRAME REW FF TIME KEYFRAME KEYFRAME_HLT KEYINGSET DECORATE_ANIMATE REC PREVIEW_RANGE ACTION IMPORT FILE_NEW FILE_FOLDER NEWFOLDER VIEWZOOM ZOOM_IN ZOOM_OUT ZOOM_ALL ZOOM_SELECTED SETTINGS HELP FILTER OPTIONS GRIP_V BACK FORWARD OUTLINER SCENE_DATA RENDER_RESULT IMAGE_DATA FILE_IMAGE FILE_MOVIE FILE_SOUND SOUND FONT_DATA LIGHT_DATA CAMERA_DATA EMPTY_DATA MESH_DATA CURVE_DATA OBJECT_DATA COLLECTION_NEW OUTLINER_OB_MESH OUTLINER_OB_IMAGE OUTLINER_OB_LIGHT OUTLINER_OB_CAMERA OUTLINER_OB_EMPTY OUTLINER_OB_FONT OUTLINER_OB_FORCE_FIELD OUTLINER_OB_SPEAKER GROUP SEQ_STRIP_META SEQ_STRIP SEQ_STRIP_MODIFIER NODE_COMPOSITING NODETREE NODE_MATERIAL GEOMETRY_NODES MODIFIER SHADERFX MATERIAL MATERIAL_DATA TEXTURE TEXTURE_DATA MOD_BEVEL MOD_SOLIDIFY MOD_ARRAY MOD_WIREFRAME MOD_SUBSURF MOD_CLOTH MOD_MASK MOD_HUE_SATURATION MOD_NOISE MOD_BRIGHTNESS_CONTRAST VIEW_CAMERA VIEW3D VIEW_PERSPECTIVE WORLD LIGHT LIGHT_SUN SHADING_RENDERED SHADING_SOLID SHADING_TEXTURE GRID UV IMAGE_RGB IMAGE_ALPHA IMAGE_ZDEPTH COLOR CURVE_BEZCURVE PIVOT_CURSOR CURSOR NORMALS_FACE NORMALS_VERTEX OBJECT_ORIGIN ORIENTATION_GLOBAL ORIENTATION_LOCAL ORIENTATION_VIEW ORIENTATION_NORMAL DRIVER_TRANSFORM DRIVER_DISTANCE DRIVER_ROTATIONAL_DIFFERENCE PINNED UNPINNED NODE NODE_SEL CON_GEOMETRYATTRIBUTE PARTICLES PHYSICS RIGID_BODY FORCE_FORCE FORCE_TURBULENCE MOD_CURVES MOD_COLOR_BALANCE MOD_TONEMAP MOD_TINT MOD_OPACITY MOD_TIME MOD_UVPROJECT MOD_SMOOTH MOD_DISPLACE FCURVE MESH_CUBE MESH_UVSPHERE MESH_GRID MESH_TORUS MESH_CYLINDER MESH_CIRCLE MESH_PLANE MESH_CONE GREASEPENCIL STYLUS_PRESSURE DUPLICATE SPLIT_VERTICAL EDITMODE_HLT SEQUENCE FILE_REFRESH TRASH""".split()
ids = bpy.types.UILayout.bl_rna.functions["prop"].parameters["icon"].enum_items


class BAE_OT_icon(bpy.types.Operator):
    bl_idname = "bae.icon"
    bl_label = "图标"

    def invoke(self, ctx, event):
        return ctx.window_manager.invoke_popup(self, width=640)

    def draw(self, ctx):
        col = self.layout.column(align=True)
        for i in range(10):
            row = col.row(align=True)
            row.alignment = "LEFT"
            for name in names[i * 16 : i * 16 + 16]:
                row.template_icon(icon_value=ids[name].value, scale=1.2)

    def execute(self, ctx):
        return {"FINISHED"}


def start():
    bpy.utils.register_class(BAE_OT_icon)
    bpy.context.preferences.use_preferences_save = False
    bpy.ops.bae.icon("INVOKE_DEFAULT")
    bpy.app.timers.register(bake, first_interval=0.8)


def bake():
    path = root / ".work" / "atlas-source.png"
    try:
        bpy.ops.screen.screenshot(filepath=str(path))
        img = bpy.data.images.load(str(path))
        img.colorspace_settings.name = "Non-Color"
        w, h = img.size
        pixels = np.empty(4 * w * h, dtype=np.float32)
        img.pixels.foreach_get(pixels)
        pixels = (pixels.reshape(h, w, 4)[::-1, :, :3] * 255).round().astype("int16")
        # The factory screen places the floating grid at lower left.
        atlas = np.zeros((10 * 27, 16 * 27), dtype="uint8")
        for i, name in enumerate(names):
            row, col = divmod(i, 16)
            x, y = 36 + 34 * col, h - 343 + 34 * row
            tile = pixels[y - 13 : y + 14, x - 13 : x + 14].max(axis=2)
            assert tile.shape == (27, 27) and tile.min() == 24 and tile.max() > 62, (
                name,
                tile.min(),
                tile.max(),
            )
            assert max(tile[0].max(), tile[-1].max(), tile[:, 0].max(), tile[:, -1].max()) <= 26, name
            atlas[27 * row : 27 * row + 27, 27 * col : 27 * col + 27] = (
                ((tile - 24) * 255.0 / (tile.max() - 24)).clip(0, 255).round().astype("uint8")
            )
        data = (" ".join(names) + "\n").encode("ascii") + zlib.compress(atlas.tobytes(), 9)
        (root / "blender_ae" / "icons.dat").write_bytes(data)
        print("ATLAS PASS", len(names), len(data), flush=True)
    except Exception:
        traceback.print_exc()
    finally:
        if path.exists():
            path.unlink()
        bpy.ops.wm.quit_blender()


bpy.app.timers.register(start, first_interval=0.5)
