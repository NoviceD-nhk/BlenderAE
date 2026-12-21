# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-layer property disclosure in the timeline. Never alter the animation
when changing the set of visible properties.
"""

from dataclasses import dataclass

from . import animation, materials, model
from . import canvas as ui

FILTERS = "UQXz"
ROOT = "@effects"
ALL = "@all"


def item_id(tag):
    if tag.startswith(("mod:", "warp:")):
        return "m:" + tag.split(":", 1)[1].rsplit(":", 1)[0]
    if tag.startswith("fx:"):
        return tag.split(":", 2)[1]
    if tag.startswith(("ctrl:", "au:")):
        return ":".join(tag.split(":", 2)[:2])
    if tag.startswith("rig:"):
        return "rig"
    return ""


@dataclass
class Group:
    uid: str
    label: str
    opened: bool
    children: list
    enabled: bool = True
    selectable: bool = True


def filtered(row):
    return any(k in row.expanded for k in FILTERS)


def match(tag, key, row):
    if tag.startswith("text:"):
        return key == "L"
    if tag.startswith("pin:"):
        return key == "I"
    if tag.startswith("mask:"):
        if key == "V":
            from . import deform, paths

            return paths.visible(deform.mask_node(row.obj), tag)
        tail = tag.rsplit(":", 1)[-1]
        return (
            (key == "H" and tail.isdecimal())
            or (key == "F" and tail == "soft")
            or (key == "O" and tail == "opacity")
        )
    return tag == key or (len(tag) > 1 and key == "E")


def changed(row, tag, ch, nodes):
    if ch.fcurves() or ch.drivers() or ch.added:
        return True
    values = ch.values()
    if tag.startswith("text:"):
        return abs(values[0] - (0 if tag == "text:width" else ch.factor)) > 1e-5
    if len(tag) == 1:
        base = {"S": 100, "L": 1, "T": {"LIGHT": 700, "CAMERA": 36, "FIELD": 1}.get(row.kind, 100)}.get(
            tag, 0.0
        )
        return any(abs(v - base) > 1e-5 for v in values) or tag == "M"
    if tag.startswith("mask:"):
        key = tag.rsplit(":", 1)[-1]
        if key.isdecimal():
            return ":handle:" not in tag or any(abs(v) > 1e-5 for v in values)
        return key != "select" and abs(values[0] - {"mode": 1, "opacity": 100}.get(key, 0.0)) > 1e-5
    if tag.startswith("pin:"):
        return True
    if tag.startswith("au:"):
        from . import audiofx

        if "au" not in nodes:
            nodes["au"] = {
                f"au:{item['id']}:{key}": info[1]
                for item in audiofx.stack(row.obj)
                for key, info in audiofx.PARAMETERS[item["code"]].items()
            }
        base = nodes["au"].get(tag, 0)
    elif tag.startswith("ctrl:"):
        from . import expressions

        if "ctrl" not in nodes:
            defaults = {}
            for item in expressions.stack(row.obj):
                key = "ctrl:" + item["id"]
                defaults[key] = expressions.TYPES[item["code"]][1]
                defaults.update({key + ":" + name: val for name, _, val, _ in expressions.extras(item)})
            nodes["ctrl"] = defaults
        if tag not in nodes["ctrl"]:
            return True
        base = nodes["ctrl"][tag]
    elif tag.startswith("rig:"):
        base = ch.holder.bl_rna.properties[ch.attr].default
    elif tag.startswith("warp:"):
        from . import warp

        m = row.obj.modifiers.get(item_id(tag)[2:])
        if not m:
            return False
        t = m.node_group
        key = ("mesh", m.name)
        if key not in nodes:
            nodes[key] = warp.regular(*t["bae_grid"], *t["bae_extent"])
        base = nodes[key][int(tag.rsplit(":", 1)[-1])]
    elif tag.startswith(("mod:", "fx:")):
        uid = item_id(tag)
        if uid not in nodes:
            if uid.startswith("m:"):
                m = row.obj.modifiers.get(uid[2:])
                t = getattr(m, "node_group", None)
            else:
                n = next((fx for fx in materials.effects(row.obj) if fx["bae_fx"] == uid), None)
                t = n.node_tree if n else None
            nodes[uid] = (
                {
                    p.identifier: p.default_value
                    for p in t.interface.items_tree
                    if p.item_type == "SOCKET" and p.in_out == "INPUT" and hasattr(p, "default_value")
                }
                if t
                else {}
            )
        if ":curve:" in tag:
            return abs((50 if ch.index >= 5 else values[0]) - values[1]) > 1e-4
        base = nodes[uid].get(tag.rsplit(":", 1)[-1])
        if base is None:
            if tag.startswith("mod:") and not ch.custom and ch.attr in ch.holder.bl_rna.properties:
                prop = ch.holder.bl_rna.properties[ch.attr]
                base = prop.default_array if ch.indexed else prop.default
            else:
                return tag.endswith(":weight") and abs(values[0] - 100) > 1e-5
    else:
        return False
    return any(
        abs(value - (base[i] if ch.indexed else base) * ch.factor) > 1e-5
        for i, value in zip(ch.indices, values)
    )


def shown(row, tag, ch, cache, chosen):
    modes = row.expanded
    if "U" in modes and ch.fcurves():
        return True
    if "X" in modes and ch.drivers():
        return True
    if "Q" in modes and changed(row, tag, ch, cache):
        return True
    if "z" in modes and (tag in chosen or item_id(tag) in chosen):
        return True
    return any(match(tag, k, row) for k in modes if k not in FILTERS)


def details(row):
    from . import audiofx, expressions, layerfx
    from . import fx_geometry as geo

    obj = row.obj
    for item in expressions.stack(obj):
        yield "ctrl:" + item["id"], item["name"], True, False
    if obj.get("bae_audio_stack"):
        from . import catalog

        for item in audiofx.stack(obj):
            yield (
                "au:" + item["id"],
                catalog.RECORDS[item.get("preset", item["code"])].label,
                item["on"],
                False,
            )
    if obj.rigid_body:
        yield "rig", "刚体", obj.rigid_body.enabled, False
    for m in sorted(materials.modifiers(obj), key=lambda n: bool(layerfx.kind_of(n))):
        managed = geo.managed(m)
        yield (
            geo.key(m) if managed else "m:" + m.name,
            geo.name(m) if managed else m.name,
            m.show_viewport,
            managed,
        )
    for n in materials.effects(obj):
        yield n["bae_fx"], n.label or n.name, not n.mute, True


def display(row):
    if not row.expanded or not row.obj:
        return
    hidden = set(row.hidden_props.split("|")) if row.hidden_props else set()
    chosen = set(row.solo_props.split("|")) if row.solo_props else set()
    cache = {}
    for tag, ch in animation.channels(row).items():
        if tag not in hidden and shown(row, tag, ch, cache, chosen):
            yield tag, ch
    advanced = filtered(row)
    if not advanced and "E" not in row.expanded:
        return
    groups = {}
    entries = list(details(row))
    mods = sorted((key for key, *_ in entries if key.startswith("m:")), key=len, reverse=True)
    for tag, ch in materials.controls(row.obj, shown=not advanced):
        if tag not in hidden and shown(row, tag, ch, cache, chosen):
            key = item_id(tag)
            if ch.added and tag.startswith("mod:"):
                key = next((m for m in mods if tag.startswith("mod:" + m[2:] + ":")), key)
            groups.setdefault(key, []).append((tag, ch))
    forced = set(row.open_groups.split("|"))
    collapsed = set(row.closed_groups.split("|"))
    children = []
    for uid, label, on, selectable in entries:
        if uid in hidden:
            continue
        props = groups.get(uid, [])
        if not props and "E" not in row.expanded:
            continue
        opened = uid not in collapsed and (advanced or ALL in forced or uid in forced)
        children.append(Group(uid, label, opened, props, on, selectable))
    if not children or ROOT in hidden:
        return
    yield Group(
        ROOT,
        "效果",
        ROOT not in collapsed,
        [pair for group in children for pair in group.children],
        True,
        False,
    )
    if ROOT not in collapsed:
        for group in children:
            yield group
            if group.opened:
                yield from group.children


def toggle(row, uid, opened, deep=False):
    forced = set(filter(None, row.open_groups.split("|")))
    collapsed = set(filter(None, row.closed_groups.split("|")))
    if uid == ROOT and deep:
        row.open_groups = ALL if not opened else ""
        row.closed_groups = ROOT if opened else ""
        return
    if opened:
        collapsed.add(uid)
        forced.discard(uid)
    else:
        forced.add(uid)
        collapsed.discard(uid)
    row.open_groups = "|".join(sorted(forced))
    row.closed_groups = "|".join(sorted(collapsed))


def reveal(row, uid):
    if not uid:
        return
    toggle(row, ROOT, False)
    toggle(row, uid, False)


def expand(row, deep=True):
    row.expanded = "APRSTIVLDE" + ("M" if row.remap else "")
    row.closed_groups = ""
    row.open_groups = ALL if deep else ""
    row.hidden_props = ""


def hide(row, uid):
    row.hidden_props = "|".join(sorted(set(filter(None, row.hidden_props.split("|"))) | {uid}))


def choices(scene):
    from . import fx_stack

    tags = {}
    for uid, tag, stamp in ui.key_selection:
        tags.setdefault(uid, set()).add(tag)
    if ui.key_selection.target:
        uid, tag = ui.key_selection.target
        tags.setdefault(uid, set()).add(tag)
    if not tags and (row := model.active(scene)):
        selected = fx_stack.selected(scene.bae, row)
        if selected:
            tags[row.name] = selected
    return tags


def solo(scene, tags, previous):
    for row in scene.bae.layers:
        if row.name in previous:
            row.expanded = previous[row.name]
    for uid, selected in tags.items():
        if row := scene.bae.layers.get(uid):
            row.solo_props = "|".join(sorted(selected))
            row.hidden_props = row.closed_groups = ""
            row.expanded = "z"
    return bool(tags)


def key_toggle(scene, key):
    if not model.selection(scene, unlocked=True):
        return False
    frame = scene.frame_current + scene.frame_subframe
    did = False
    for row in model.selection(scene, unlocked=True):
        data = [
            (tag, ch)
            for tag, ch in animation.channels(row).items()
            if match(tag, key, row) and ch.keyable and not ch.drivers()
        ]
        remove = all(ch.keys_at(frame) for _, ch in data)
        for tag, ch in data:
            if remove:
                ch.delete(frame)
            else:
                ch.insert(frame)
            did = True
    ui.key_selection.clear()
    return did


def draw(c, row, g, y, left, tr, graphing):
    from . import fx_stack
    from .input import previous
    from .timeline import ROW

    top = g.uid == ROOT
    cy = y + ROW / 2
    x = 76 if top else 91
    hovered = c.hover[:3] == ("time_fx", row.name, g.uid)
    focus = previous.get("time_fx") == (row.id_data.session_uid, row.name)
    active = not top and focus and g.uid in fx_stack.selected(row.id_data.bae, row)
    text = ui.SELECT_TEXT if active else ui.TEXT if g.enabled else ui.QUIET
    if active or hovered:
        c.rounded(x + 25, y+1, left - x - 27, ROW - 2, ui.FOCUS if active else ui.HOVER, 2)
    c.arrow(x, cy, g.opened, ui.DIM)
    c.hit(x - 8, y, 17 if not top else left - x, ROW, "branch", row.name, g.uid, g.opened)
    if not top:
        if not g.uid.startswith("ctrl:"):
            c.label(x + 16, cy, "fx", ui.TEXT if g.enabled else "626262", 9.8, align="CENTER")
            c.hit(x + 8, y, 17, ROW, "time_toggle", row.name, g.uid)
        if g.selectable:
            c.hit(x + 25, y, left - x - 27, ROW, "time_fx", row.name, g.uid)
        else:
            c.hit(x + 25, y, left - x - 27, ROW, "branch", row.name, g.uid, g.opened)
    c.label(x + (11 if top else 29), cy, g.label, text, 10.25, left - x - 36)
    if g.opened or graphing:
        return
    # Compact reference marks for the union of hidden key times.
    for stamp in {t for _, ch in g.children for t in ch.times()}:
        pos = tr.x(stamp)
        if tr.left <= pos <= tr.right:
            c.diamond(pos, cy, 2.7, "888888")
