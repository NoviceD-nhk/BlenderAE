# SPDX-License-Identifier: GPL-3.0-or-later
"""Bake real previews in an isolated Blender factory process. Arguments after --
are a scratch archive name and optional catalog code prefixes, e.g. looks P03 P14.
"""

import os
import sys
import time
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
from film_fixture import write_video
from frame_probe import WORK, FrameProbe
from swatch_scene import lake

from blender_ae import catalog, engine, looks, materials

assert bpy.app.background and tuple(bpy.app.version[:2]) == (5, 3)
assert Path(os.environ["BLENDER_USER_RESOURCES"]).resolve().is_relative_to(ROOT / ".work")
assert WORK.resolve().is_relative_to(ROOT / ".work")
name, *prefixes = sys.argv[sys.argv.index("--") + 1 :]
assert name.isidentifier()
w, h = 192, 108
p = FrameProbe(name, w, h, 4)
s = p.scene
s.render.resolution_x, s.render.resolution_y = 960, 540
s.render.resolution_percentage = 20
s.view_settings.view_transform = "Standard"
s.frame_end = 119

WHITE = (1, 1, 1, 1)
images = {}


def photo(source):
    if source not in images:
        data = lake(variant=source)
        pic = bpy.data.images.new(source, width=960, height=540, alpha=True, float_buffer=True)
        pic.colorspace_settings.name = "Linear Rec.709"
        pic.alpha_mode = "PREMUL"
        pic.pixels.foreach_set(data.ravel())
        pic.update()
        pic.use_fake_user = True
        images[source] = pic
    return engine.create(s, "IMAGE", source, image=images[source], color=WHITE)


def film():
    path = WORK / (name + ".avi")
    if not path.exists():
        src = lake()[..., :3]
        base = (
            (np.where(src <= 0.0031308, 12.92 * src, 1.055 * src ** (1 / 2.4) - 0.055) * 255)
            .round()
            .astype(np.uint8)
        )
        write_video(path, [np.roll(base, t * 14 - 156, axis=1) for t in range(32)], fps=30)
    return engine.load(s, path)


def title(code):
    spec = catalog.TEXT_PRESETS.get(code, {})
    lines = code.startswith("P24.") or spec.get("unit") == "line"
    words = spec.get("unit") == "word"
    text = "夏日 海风\nEcho 夕阳\n海岸 Sky" if lines else "夏日 海风 Echo" if words else "夏日 Echo"
    if code == "P20.02":
        text = "Blue and Gold"
    r = engine.create(s, "TEXT", text=text, color=(0.72, 0.89, 0.98, 1))
    r.obj.data.size = 1.03 if lines or words else 1.6
    seconds = spec.get("seconds", 1.2)
    if spec.get("pattern") in {"jitter", "hop", "swing", "wave", "pulse", "orbit", "rotate"}:
        seconds = 1.8
    if spec.get("pattern") == "track":
        seconds = 2.4
    if code in catalog.ANIM:
        seconds = 0.72
    if code in {"P20.00", "P20.04", "P32.00", "P32.01", "P32.02", "P32.03", "P20.07"}:
        scale = 2.85 if code in {"P20.00", "P20.04", "P32.00"} else 1.53
        r.obj.scale = (scale,) * 3
    if code in catalog.LETTER_PRESETS:
        seconds = 3.6 if code in {"P32.00", "P32.03"} else 2.0
    return r, tuple(min(119, round(30 * seconds * f)) for f in (0.07, 0.32, 0.58, 0.87))


def material(code):
    from blender_ae import markers

    if code in catalog.TRIM:
        r = engine.create(s, "STAR", color=(0.98, 0.40, 0.025, 1), size=(4.5, 4.5), duration=72)
        return r, (2, 11, 20, 29) if code == "P04.14" else (43, 52, 61, 70)
    if code in catalog.MOTION_PRESETS:
        row = photo("image")
        row.obj.scale[:2] = (0.64, 0.64)
        if code == "P04.13":
            return row, (0, 5, 15, 25)
        return row, (0, 17, 34, 53)
    if code in catalog.BEHAVIOR:
        if code in {"P04.05", "P04.06"}:
            return photo("image"), (3, 9, 21, 114)
        if code == "P04.10":
            return photo("image"), (0, 4, 11, 19)
        if code == "P04.23":
            return photo("image"), (0, 8, 17, 33)
        if code in {"P04.04", "P04.07"}:
            engine.create(s, "SOLID", color=(0.012, 0.073, 0.21, 1), duration=42)
            row = photo("image")
            row.end = 42
            return row, (1, 14, 27, 40)
        row = photo("image")
        if code in {"P04.12", "P04.20"}:
            row.obj.scale[:2] = (0.65, 0.65)
        if code in {"P04.09", "P04.12", "P06.05"}:
            markers.write(s, row.name, 12)
            return row, (4, 11, 12, 15)
        return row, (2, 17, 42, 63)
    if 15 <= int(code[1:3]) <= 32 or code in catalog.TEXT_PRESETS:
        return title(code)
    source = "image"
    if code in {"P05.16", "P05.31", "P07.06", "P07.14"}:
        source = "alpha"
    if code in {"P07.09", "P07.08"}:
        source = "key"
    if code == "P07.07":
        source = "blue"
    if code in {"P06.04", "P06.07", "P08.19"}:
        return film(), (5, 11, 17, 23)
    if code.startswith(("P03", "P14")) or code in {"P08.17", "P08.21", "P08.34", "P08.35"}:
        row = engine.create(s, "SOLID", color=(0.16, 0.16, 0.16, 1))
    else:
        row = photo(source)
    if code in catalog.ANIM and catalog.ANIM[code][1] != "static":
        if not code.startswith("P34.") and code not in {"P08.23"}:
            row.obj.scale[:2] = (0.65, 0.65)
        return row, (2, 8, 14, 19) if catalog.ANIM[code][1] in {"in", "out"} else (3, 14, 25, 36)
    times = (0,)
    if code in catalog.MASK_PRESETS:
        times = (0, 29, 59, 91)
    elif code in catalog.TRANSITIONS or code.startswith(("P33", "P35")):
        times = (4, 9, 14, 19)
    elif code in catalog.SHADER_PRESETS and any(len(step) == 3 for step in looks.steps(code)):
        times = (
            (0, 30, 60, 90)
            if code.startswith(("P03", "P14"))
            else (6, 17, 30, 42)
            if code.startswith(("P05", "P34"))
            else (0, 8, 17, 23)
        )
    return row, times


def render(code, row, times):
    p.row = row
    frames = []
    for t in times:
        frame = p.render(t)
        frames.append(np.rint(frame * 255).astype(np.uint8))
    with ZipFile(WORK / (name + ".zip"), "a", compression=ZIP_DEFLATED, compresslevel=3) as archive:
        archive.writestr(code, bytes(times) + np.stack(frames).tobytes())
    seq = np.stack(frames).astype(float) / 255
    alpha = seq[..., 3:4]
    rgb = seq[..., :3] * alpha + 0.12 * (1 - alpha)
    print(
        "SAMPLE",
        code,
        "α %.4f σ %.4f Δ %.4f" % (alpha.mean(), rgb.std(), np.mean(abs(rgb[0] - rgb[-1]))),
        flush=True,
    )
    engine.delete(s, p.row)
    for extra in list(x.name for x in s.bae.layers if x.kind != "CAMERA"):
        engine.delete(s, s.bae.layers[extra])


def run():
    dst = WORK / (name + ".zip")
    with ZipFile(dst, "a") as archive:
        saved = set(archive.namelist())
    for src in ("image", "alpha", "key", "blue"):
        if src not in saved:
            render(src, photo(src), (0,))
    codes = (
        set(catalog.SHADER_PRESETS)
        | set(catalog.MASK_PRESETS)
        | set(catalog.TRANSITIONS)
        | set(catalog.ANIM)
        | set(catalog.TEXT_PRESETS)
        | set(catalog.LETTER_PRESETS)
        | set(catalog.TRIM)
        | set(catalog.BEHAVIOR)
        | set(catalog.MOTION_PRESETS)
    )
    if any(x.startswith("E") for x in prefixes):
        codes.update(catalog.FX)
        codes.add("E05.00")
    if "multiline" in prefixes:
        prefixes.remove("multiline")
        prefixes.append("P24.")
        prefixes.extend(key for key, spec in catalog.TEXT_PRESETS.items() if spec.get("unit") == "line")
    subset = sorted(c for c in codes if not prefixes or c.startswith(tuple(prefixes)))
    for i, code in enumerate(subset):
        if code in saved:
            continue
        print(
            "START",
            code,
            catalog.RECORDS[code].label,
            i + 1,
            len(subset),
            int(time.monotonic() - start),
            flush=True,
        )
        s.frame_set(0)
        if code.startswith("E"):
            from sample_effects import example

            row, times = example(s, code, photo, film, WORK)
        else:
            row, times = material(code)
            catalog.apply(s, row, code)
        if code == "P07.09":
            # The preset requires a screen pick, so demonstrate it with the
            # exact green used by the fixture. Do not alter catalog defaults.
            n = next(n for n in materials.effects(row.obj) if n.get("kind") == "KEYLIGHT")
            n.inputs["屏幕颜色"].default_value = looks.linear("02dd16")
        render(code, row, times)
        if (i + 1) % 12 == 0:
            bpy.data.orphans_purge(do_recursive=True)
    p.finish("samples")


start = time.monotonic()
run()
