# SPDX-License-Identifier: GPL-3.0-or-later
"""Batched Blender UI symbols. Source artwork © Blender Authors, see tools/bake_icons.py."""

import zlib
from collections import OrderedDict, defaultdict
from pathlib import Path

import gpu
from gpu_extras.batch import batch_for_shader

texture = None
shader = None
cells = {}
scale_key = None
_icon_batches = OrderedDict()


def clear_batches():
    _icon_batches.clear()

LAYER = {
    "CAMERA": "UI_CAMERA",
    "LIGHT": "UI_LIGHT",
    "NULL": "UI_NULL",
    "MESH": "UI_CUBE",
    "TEXT": "UI_TYPE",
    "IMAGE": "UI_STILL",
    "MOVIE": "UI_FILM",
    "PSD": "UI_STILL",
    "SOLID": "UI_SOLID",
    "SOUND": "UI_SPEAKER",
    "FIELD": "OUTLINER_OB_FORCE_FIELD",
    "SHAPE": "UI_SHAPE",
    "OBJECT": "OBJECT_DATA",
    "COMP": "UI_COMP",
    "FLAT": "UI_COMP",
    "GEOMETRY": "UI_NODES",
    "ADJUST": "UI_CONTROLS",
}
EFFECT = {
    "NOISE": "MOD_NOISE",
    "CLOUD": "FORCE_TURBULENCE",
    "FINE": "TEXTURE",
    "CHECK": "GRID",
    "BRIGHT": "MOD_BRIGHTNESS_CONTRAST",
    "HUE": "MOD_HUE_SATURATION",
    "GAMMA": "MOD_CURVES",
    "MONO": "IMAGE_ALPHA",
    "INVERT": "MOD_TINT",
    "CUSTOM": "NODETREE",
    "BEVEL": "MOD_BEVEL",
    "SOLIDIFY": "MOD_SOLIDIFY",
    "ARRAY": "MOD_ARRAY",
    "SUBSURF": "MOD_SUBSURF",
    "WIREFRAME": "MOD_WIREFRAME",
    "NODES": "GEOMETRY_NODES",
    "RIGID": "RIGID_BODY",
    "STATIC": "MESH_CUBE",
    "CLOTH": "MOD_CLOTH",
    "EXPOSURE": "MOD_TONEMAP",
    "BLUR": "MOD_SMOOTH",
    "GLOW": "LIGHT",
    "BLOOM": "LIGHT_SUN",
}
NODE = {
    "AmbientOcclusion": "SHADING_RENDERED",
    "Attribute": "CON_GEOMETRYATTRIBUTE",
    "Bevel": "MOD_BEVEL",
    "CameraData": "CAMERA_DATA",
    "VertexColor": "COLOR",
    "Fresnel": "SHADING_SOLID",
    "NewGeometry": "MESH_DATA",
    "Geometry": "MESH_DATA",
    "HairInfo": "PARTICLES",
    "LayerWeight": "SEQ_STRIP",
    "LightPath": "LIGHT",
    "LightFalloff": "LIGHT_SUN",
    "ObjectInfo": "OBJECT_DATA",
    "ParticleInfo": "PARTICLES",
    "PointInfo": "PIVOT_CURSOR",
    "RGB": "IMAGE_RGB",
    "Tangent": "ORIENTATION_NORMAL",
    "TexCoord": "UV",
    "UVMap": "UV",
    "Value": "DRIVER_DISTANCE",
    "VolumeInfo": "SHADING_TEXTURE",
    "Wireframe": "MOD_WIREFRAME",
    "Normal": "NORMALS_FACE",
    "NormalMap": "ORIENTATION_NORMAL",
    "Material": "MATERIAL_DATA",
    "TexImage": "IMAGE_DATA",
    "TexEnvironment": "WORLD",
    "TexChecker": "GRID",
    "TexNoise": "MOD_NOISE",
    "HueSaturation": "MOD_HUE_SATURATION",
    "Math": "DRIVER_TRANSFORM",
    "VectorMath": "ORIENTATION_LOCAL",
    "InputPosition": "OBJECT_ORIGIN",
    "InputNormal": "NORMALS_VERTEX",
    "InputID": "OBJECT_DATA",
    "InputSceneTime": "TIME",
    "InputActiveCamera": "CAMERA_DATA",
    "GroupInput": "FORWARD",
    "GroupOutput": "BACK",
    "Frame": "GROUP",
    "Reroute": "CURSOR",
    "InputIndex": "KEYFRAME",
    "Blur": "MOD_SMOOTH",
    "BrightContrast": "MOD_BRIGHTNESS_CONTRAST",
    "Glare": "LIGHT_SUN",
    "Gamma": "MOD_CURVES",
    "RGBToBW": "IMAGE_ALPHA",
    "OutputMaterial": "MATERIAL",
    "Bump": "MOD_DISPLACE",
    "Mapping": "MOD_UVPROJECT",
    "TexGradient": "COLOR",
    "GeometryToInstance": "DUPLICATE",
}
FAMILIES = [
    ("Image", "FILE_IMAGE"),
    ("Texture", "TEXTURE_DATA"),
    ("Tex", "TEXTURE"),
    ("Color", "COLOR"),
    ("Curve", "CURVE_DATA"),
    ("Mesh", "MESH_DATA"),
    ("Vector", "ORIENTATION_GLOBAL"),
    ("Normal", "NORMALS_FACE"),
    ("Light", "LIGHT"),
    ("Material", "MATERIAL_DATA"),
    ("RGB", "IMAGE_RGB"),
    ("Bsdf", "MATERIAL"),
    ("Object", "OBJECT_DATA"),
    ("Geometry", "GEOMETRY_NODES"),
    ("Camera", "CAMERA_DATA"),
    ("Scene", "SCENE_DATA"),
    ("UV", "UV"),
    ("Volume", "SHADING_TEXTURE"),
    ("Transform", "DRIVER_TRANSFORM"),
    ("Time", "TIME"),
    ("Point", "PIVOT_CURSOR"),
    ("Mask", "MOD_MASK"),
    ("Image", "IMAGE_DATA"),
    ("Group", "GROUP"),
    ("Mix", "COLOR"),
    ("Position", "OBJECT_ORIGIN"),
]


def layer(row):
    if row.kind in {"GROUP", "SHOT"}:
        return "UI_COMP" if row.kind == "GROUP" else "CAMERA_DATA"
    if row.obj and row.obj.get("bae_shape"):
        name = row.obj["bae_shape"]
        return {
            "SPHERE": "MESH_UVSPHERE",
            "CUBE": "UI_CUBE",
            "TORUS": "MESH_TORUS",
            "CYLINDER": "MESH_CYLINDER",
            "CONE": "MESH_CONE",
            "RECT": "UI_RECT",
            "ELLIPSE": "UI_ELLIPSE",
        }.get(name, LAYER.get(row.kind, "OBJECT_DATA"))
    return LAYER.get(row.kind, "OBJECT_DATA")


def node(name):
    short = name.split("Node", 1)[-1]
    if short in NODE:
        return NODE[short]
    return next((glyph for part, glyph in FAMILIES if part in short), "NODE")


def thumbnails(np):
    """Small palette samples. Calculate once, then draw in the UI atlas batch."""
    y, x = np.mgrid[0:40, 0:60]
    u, v = x / 59, y / 39
    rng = np.random.default_rng(251)

    def noise(n):
        grid = rng.random((n + 2, n + 2))
        xx, yy = u * n, v * n * 0.68
        a, b = xx.astype(int), yy.astype(int)
        p, q = xx - a, yy - b
        p, q = p * p * (3 - 2 * p), q * q * (3 - 2 * q)
        return (1 - q) * (grid[b, a] * (1 - p) + grid[b, a + 1] * p) + q * (
            grid[b + 1, a] * (1 - p) + grid[b + 1, a + 1] * p
        )

    def gray(a):
        return np.stack([a, a, a], axis=-1)

    for key, n in [("NOISE", 6), ("FINE", 25), ("CLOUD", 2)]:
        a = noise(n) * 0.6 + noise(n * 2) * 0.27 + noise(n * 4) * 0.13
        yield key, gray((a - 0.5) * 1.48 + 0.5)
    yield "CHECK", gray((((x // 10) + (y // 10)) % 2) * 0.75 + 0.13)
    yield "MONO", gray((x // 10) * 0.16 + 0.08)
    p = ((u - 0.5) * 1.5) ** 2 + (v - 0.5) ** 2
    yield "BRIGHT", gray(np.where(p < 0.137, 0.99 - v * 0.13, 0.15 + 0.44 * u))
    yield "GAMMA", gray(np.where(np.abs(v - 1 + u**0.58) < 0.045, 0.98, 0.12 + 0.26 * u))
    yield (
        "HUE",
        np.stack([0.55 + 0.4 * np.cos(u * 6.28 + f) for f in (0, -2, 2)], axis=-1)
        * (0.98 - 0.33 * v[:, :, None]),
    )
    yield "INVERT", gray(np.where(p < 0.11, u, 1 - u))
    yield "BLUR", gray(0.1 + 0.8 * np.exp(-p * 7))
    yield "GLOW", np.stack([0.09 + np.exp(-p * i) for i in (9, 15, 24)], axis=-1)
    yield "BLOOM", np.stack([0.13 + np.exp(-p * i) for i in (23, 13, 8)], axis=-1)
    yield "EXPOSURE", gray(np.clip(1.6 * u - v * 0.5, 0, 1))


def init():
    global texture, shader, scale_key
    import bpy

    scale = min(3, max(0.8, bpy.context.preferences.system.ui_scale))
    if texture is not None and scale_key == scale:
        return
    import numpy as np

    from . import symbols

    cells.clear()
    clear_batches()
    masks_ui, symbols_uv, sizes = symbols.raster(np, scale)
    height = 540 + len(masks_ui)
    text, bits = (Path(__file__).with_name("icons.dat")).read_bytes().split(b"\n", 1)
    masks = np.frombuffer(zlib.decompress(bits), dtype=np.uint8).reshape((270, 432))
    for i, name in enumerate(text.decode("ascii").split()):
        cells[name] = (
            (i % 16) / 16,
            (i // 16) * 27 / height,
            ((i % 16) + 1) / 16,
            ((i // 16) + 1) * 27 / height,
        )
    rgba = np.ones((height, 432, 4), dtype=np.float32)
    rgba[:270, :, 3] = masks.astype(np.float32) / 255.0
    names, data = Path(__file__).with_name("vectors.dat").read_bytes().split(b"\n", 1)
    tiles = np.frombuffer(zlib.decompress(data), dtype=np.uint8).reshape((-1, 20, 20, 4))
    for i, code in enumerate(names.decode("ascii").split()):
        x, y = 4 + (i % 16) * 27, 413 + (i // 16) * 27
        rgba[y : y + 20, x : x + 20, :] = tiles[i].astype(np.float32) / 255
        cells[code] = ((x + 0.5) / 432, (y + 0.5) / height, (x + 19.5) / 432, (y + 19.5) / height)
    for i, (name, image) in enumerate(thumbnails(np)):
        x = (i % 6) * 68 + 4
        y = (i // 6) * 44 + 274
        rgba[y : y + 40, x : x + 60, :3] = np.clip(image, 0, 1)
        cells["sample_" + name] = (
            (x + 0.5) / 432,
            (y + 0.5) / height,
            (x + 59.5) / 432,
            (y + 39.5) / height,
        )
    rgba[540:, :, 3] = masks_ui
    cells.update(symbols_uv)
    aliases = {
        "ADD": "ADD",
        "REMOVE": "REMOVE",
        "X": "CLOSE",
        "ZOOM_OUT": "ZOOM_OUT",
        "ZOOM_IN": "ZOOM_IN",
        "VIEWZOOM": "SEARCH",
        "ZOOM_SELECTED": "REVEAL",
        "HIDE_OFF": "VISIBILITY",
        "SETTINGS": "CONTROLS",
        "FILTER": "FILTER",
        "VIEW_CAMERA": "CAMERA",
        "MATERIAL": "MATERIAL",
        "TRASH": "TRASH",
        "FILE_FOLDER": "FOLDER",
        "NEWFOLDER": "FOLDER",
        "FILE_IMAGE": "STILL",
        "IMPORT": "IMPORT",
        "SPLIT_VERTICAL": "SPLIT",
        "RENDER_RESULT": "STILL_CAMERA",
        "PLAY": "PLAY",
        "PAUSE": "PAUSE",
        "REW": "BEGIN",
        "FF": "END",
        "FRAME_NEXT": "PLAY_NEXT",
        "FRAME_PREV": "PLAY_PREV",
        "PIVOT_CURSOR": "CROSS",
        "FCURVE": "GRAPH",
        "ACTION": "KEYS",
        "NODETREE": "NODES",
    }
    for name, k in aliases.items():
        base = "UI_" + k
        cells[name] = cells[base]
        for size in sizes:
            cells[name, size] = cells[base, size]
    texture = gpu.types.GPUTexture(
        (432, height), format="RGBA8", data=gpu.types.Buffer("FLOAT", rgba.size, rgba.ravel())
    )
    shader = gpu.shader.from_builtin("IMAGE_COLOR")
    scale_key = scale


def draw(commands, cache_key=None):
    if not commands:
        return
    init()
    entry = _icon_batches.get(cache_key) if cache_key is not None else None
    if entry is not None and entry[0] == commands:
        _icon_batches.move_to_end(cache_key)
        batches = entry[1]
    else:
        batches = _build_batches(commands)
        if cache_key is not None:
            _icon_batches[cache_key] = (commands, batches)
            _icon_batches.move_to_end(cache_key)
            while len(_icon_batches) > 16:
                _icon_batches.popitem(last=False)
    shader.bind()
    shader.uniform_sampler("image", texture)
    for tint, batch in batches:
        shader.uniform_float("color", tint)
        batch.draw(shader)


def _build_batches(commands):
    by_color = defaultdict(lambda: ([], []))
    for name, x, y, r, b, color in commands:
        pos, uv = by_color[color]
        u, v, s, t = cells.get((name, r - x)) or cells.get(name, cells["NODE"])
        pos.extend(((x, y), (x, b), (r, b), (x, y), (r, b), (r, y)))
        uv.extend(((u, v), (u, t), (s, t), (u, v), (s, t), (s, v)))
    return [(tint, batch_for_shader(shader, "TRIS", {"pos": pos, "texCoord": uv}))
            for tint, (pos, uv) in by_color.items()]


def shutdown():
    global shader, texture
    texture = shader = None
    clear_batches()
    cells.clear()
