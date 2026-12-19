# SPDX-License-Identifier: GPL-3.0-or-later
"""Lock an anchor to one of nine points on the sampled layer bounds."""

import math

import bpy

from . import animation, expressions
from .timing import rate

CODE = "P04.08"
POSITIONS = ["中心", "左中", "右中", "顶部中心", "左上", "右上", "底部中心", "左下", "右下"]


def sample(scene, row, when):
    obj = row.obj
    prop = animation.channels(row)["A"]
    if "bae_size" in obj and not any(
        m.type == "NODES"
        and m.node_group
        and m.node_group.get("bae_layerfx") in {"VECTOR_ART", "TRIM_PATHS"}
        for m in obj.modifiers
    ):
        w, h = obj["bae_size"]
        return 0.0, 0.0, w * 0.5, h * 0.5
    old = scene.frame_current, scene.frame_subframe
    time = max(-1048574, min(1048574, when * rate(scene)))
    try:
        scene.frame_set(math.floor(time), subframe=time - math.floor(time))
        ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        x, y, _ = zip(*ev.bound_box)
        a, b = prop.values()[:2]
        return (
            (max(x) + min(x)) * 0.5 + a,
            (max(y) + min(y)) * 0.5 + b,
            (max(x) - min(x)) * 0.5,
            (max(y) - min(y)) * 0.5,
        )
    finally:
        scene.frame_set(old[0], subframe=old[1])


def bind(scene, row, item):
    obj = row.obj
    key = expressions.PREFIX + item["id"]
    when = float(obj[key + "_sample"])
    cx, cy, hx, hy = sample(scene, row, when)
    target = animation.channels(row)["A"]
    mark = expressions.LINK + item["id"]
    for axis, center, extent in ((0, cx, hx), (1, cy, hy)):
        old = target.drivers(axis)
        if old and expressions.binding(old[0]) != (obj, item["id"]):
            continue
        fc = obj.driver_add(target.path, axis)
        driver = fc.driver
        driver.type = "SCRIPTED"
        for v in list(driver.variables):
            driver.variables.remove(v)
        expressions.var(driver, mark, obj, f'["{key}"]')
        # Dropdown order follows the preset's columns within each row.
        if axis:
            unit = f"(0 if {mark}<4 else (1 if {mark}<7 else -1))"
        else:
            column = f"({mark}-3*floor({mark}/3))"
            unit = f"(-1 if {column}==2 else (1 if {column}==0 else 0))"
        driver.expression = f"({center:.11g})+({extent:.11g})*{unit}"
    obj[key + "_taken"] = when
    obj.update_tag()


def refresh(scene, row):
    if not row.obj or not row.obj.get("bae_anchor_lock"):
        return
    obj = row.obj
    item = expressions.find(obj, obj["bae_anchor_lock"])
    if not item:
        return
    key = expressions.PREFIX + item["id"]
    if obj.get(key + "_taken") != obj.get(key + "_sample"):
        bind(scene, row, item)


def create(scene, row):
    anchor = animation.channels(row).get("A")
    if not anchor or row.locked:
        raise ValueError("请选择有独立锚点的未锁定图层")
    if anchor.drivers(0) or anchor.drivers(1):
        raise ValueError("锚点已被控制，请先解除原有关联")
    obj = row.obj
    item = expressions.create(scene, row, "E08.04", "强制锚点")
    item.update(preset=CODE, options=POSITIONS, rename=False, previous=anchor.values())
    expressions.save(obj, [*expressions.stack(obj)[:-1], item])
    obj[expressions.PREFIX + item["id"] + "_sample"] = 12.0
    obj["bae_anchor_lock"] = item["id"]
    try:
        bind(scene, row, item)
    except Exception:
        expressions.change(scene, row, "ctrl:" + item["id"], "delete")
        raise
    return item


def restore(row, item):
    obj = row.obj
    for prop in (expressions.PREFIX + item["id"] + "_taken", "bae_anchor_lock"):
        if prop in obj:
            del obj[prop]
    anchor = animation.channels(row).get("A")
    if anchor:
        for i, v in enumerate(item["previous"][:2]):
            if not anchor.fcurves(i) and not anchor.drivers(i):
                anchor.set(i, v)
