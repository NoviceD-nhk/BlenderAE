# SPDX-License-Identifier: GPL-3.0-or-later
"""Compact native timelines. Keep the evaluated geometry in its original scene."""

from collections import defaultdict

import bpy
from mathutils import Vector

from . import engine

MIN_PARTS = 16
SOURCE = "bae_native_source"
CONTROL = "bae_native_control"


def cameras(scene):
    return [o for o in scene.objects if o.type == "CAMERA" and not o.get("bae_helper") and not o.get("bae_proxy")]


def members(rows):
    objects = {r.obj for r in rows if r.obj}
    objects.update(part.obj for r in rows for part in r.native_parts if part.obj)
    return objects


def find(rows, obj):
    if not obj:
        return None
    direct = next((r for r in rows if r.obj == obj), None)
    return direct or next((r for r in rows if any(p.obj == obj for p in r.native_parts)), None)


def exclusive(scene, objects):
    # Object.users_scene scans the scene database. Do that once per batch.
    candidates = set(objects)
    if candidates:
        for other in bpy.data.scenes:
            if other != scene:
                candidates.difference_update(other.objects)
    return candidates


def groups(scene, objects):
    """Partition once, using actual parenting and armature modifiers, never object names."""
    if len(objects) < MIN_PARTS and not any(o.type == "ARMATURE" for o in objects):
        return
    # Adding a parent to a shared root would affect its other scenes as well.
    candidates = exclusive(scene, objects)
    objects = [obj for obj in objects if obj in candidates]
    children = defaultdict(list)
    bindings = {}
    for obj in objects:
        if obj.parent in candidates:
            children[obj.parent].append(obj)
        if obj.type == "ARMATURE":
            bindings[obj] = obj
        elif obj.type != "CAMERA":
            for mod in obj.modifiers:
                if mod.type == "ARMATURE" and mod.object in candidates:
                    bindings[obj] = mod.object
                    break

    # Include bone-parented accessories and descendants of meshes with a modifier.
    todo = list(bindings)
    while todo:
        obj = todo.pop()
        for child in children[obj]:
            if child not in bindings and child.type != "CAMERA":
                bindings[child] = bindings[obj]
                todo.append(child)
    # Importers commonly create an Empty above the armature and its skinned siblings.
    # Only absorb that hierarchy when all its geometry belongs to the same rig.
    trees = {}
    for root in objects:
        if root.parent:
            continue
        tree = [root]
        for obj in tree:
            tree.extend(children[obj])
        if any(o.type == "CAMERA" for o in tree):
            continue
        owners = {bindings[o] for o in tree if o in bindings}
        if not owners:
            trees[root] = tree
        elif len(owners) == 1 and all(o in bindings or o.type == "EMPTY" for o in tree):
            rig = owners.pop()
            for obj in tree:
                bindings[obj] = rig

    rigs = defaultdict(list)
    for obj in objects:
        if obj in bindings:
            rigs[bindings[obj]].append(obj)
    for rig, parts in rigs.items():
        if len(parts) > 1:
            yield rig, parts

    # Keep complete parent trees together, even when a mesh is in several collections.
    if sum(map(len, trees.values())) < MIN_PARTS:
        return
    loose = []
    for collection in scene.collection.children:
        parts = []
        for obj in collection.all_objects:
            if obj in trees:
                parts.extend(trees.pop(obj))
        if len(parts) >= MIN_PARTS:
            yield collection, parts
        else:
            loose.extend(parts)
    for tree in trees.values():
        loose.extend(tree)
    if len(loose) >= MIN_PARTS:
        yield scene, loose


def bounds(row):
    """Cache local corners, so painting a selected layer never visits every mesh."""
    inverse = row.obj.matrix_world.inverted_safe()
    low = [float("inf")] * 3
    high = [-float("inf")] * 3
    curves = False
    for part in row.native_parts:
        o = part.obj
        if o and o.get("bae_tone_curves"):
            curves = True
        if not o or o.type not in {"MESH", "CURVE", "SURFACE", "FONT"}:
            continue
        m = inverse @ o.matrix_world
        for corner in o.bound_box:
            for i, value in enumerate(m @ Vector(corner)):
                low[i] = min(low[i], value)
                high[i] = max(high[i], value)
    row.native_bounds = (*low, *high) if low[0] <= high[0] else (0,) * 6
    row.native_curves = curves


def source_scene(scene, title):
    source = bpy.data.scenes.new(title)
    source[SOURCE] = True
    source.bae.version = 1
    source.bae.native_indexed = True
    source.bae.is_source = True
    source.bae.auto_camera = False
    source.bae.width = scene.bae.width
    source.world = scene.world
    source.camera = scene.camera
    source.view_settings.view_transform = scene.view_settings.view_transform
    source.frame_start, source.frame_end = scene.frame_start, scene.frame_end
    for prop in ("resolution_x", "resolution_y", "resolution_percentage", "pixel_aspect_x",
                 "pixel_aspect_y", "fps", "fps_base", "engine", "film_transparent"):
        setattr(source.render, prop, getattr(scene.render, prop))
    return source


def populate(source):
    if not source.bae.layers and not source.bae.detached_objects:
        engine.adopt(source, source.objects)


def update_source(row):
    """Share new native geometry on return, without spawning a proxy for each part."""
    scene, source = row.id_data, row.source
    if source:
        known = members([row])
        added = exclusive(source, (
            o for o in source.objects if o not in known and not o.library
            and o.type not in {"CAMERA", "SPEAKER"} and not o.get("bae_helper") and not o.get("bae_proxy")
        ))
        if added:
            visibility(row, True)
            target = engine.container(scene)
            for obj in added:
                target.objects.link(obj)
                if not obj.parent:
                    obj.parent = row.obj
                    obj.matrix_parent_inverse = row.obj.matrix_world.inverted_safe()
                row.native_parts.add().obj = obj
    bounds(row)


def controller(scene, title, parts, rig):
    part_set = set(parts)
    roots = [o for o in parts if o.parent not in part_set]
    if rig and all(o.parent for o in roots):
        # External parents must stay intact. Drive the existing armature instead
        # of creating an empty controller with no children.
        return next((o for o in parts if o.type == "ARMATURE"), roots[0])
    # An identity parent leaves each original action and bone link intact.
    control = bpy.data.objects.new(title, None)
    control[CONTROL] = True
    control.empty_display_size = 0.25
    engine.container(scene).objects.link(control)
    for root in roots:
        if not root.parent:
            root.parent = control
            root.matrix_parent_inverse.identity()
    return control


def add_group(scene, owner, parts, index, layout):
    rig = isinstance(owner, bpy.types.Object)
    title = owner.name if owner != scene else scene.name + " · 场景"
    control = controller(scene, title, parts, rig)
    row = engine.add_row(scene, control, "OBJECT" if rig else "COMP", managed=False, index=index, select=False)
    row.label = title
    row.layout_added = layout
    if not rig:
        row.source = source_scene(scene, title)
        row.media_length = row.end - row.first
    for member in parts:
        row.native_parts.add().obj = member
        if row.source:
            row.source.collection.objects.link(member)
    bounds(row)
    return row


def extend_character(scene, objects):
    """A later accessory bound to an existing character still belongs to its one layer."""
    owners = {}
    for row in scene.bae.layers:
        if row.native_parts and row.kind == "OBJECT":
            owners[row.obj] = row
            owners.update((p.obj, row) for p in row.native_parts if p.obj)
    if not owners:
        return objects
    local = exclusive(scene, objects)
    attached = set()
    changed = {}
    for obj in objects:
        if obj.type in {"CAMERA", "ARMATURE"}:
            continue
        row = owners.get(obj.parent)
        if not row and not obj.parent:
            row = next((owners[m.object] for m in obj.modifiers
                        if m.type == "ARMATURE" and m.object in owners), None)
        if not row or obj not in local:
            continue
        if not obj.parent:
            obj.parent = row.obj
            obj.matrix_parent_inverse = row.obj.matrix_world.inverted_safe()
        if row.name not in changed:
            changed[row.name] = row, row.native_hidden
            visibility(row, True)
        row.native_parts.add().obj = obj
        owners[obj] = row
        attached.add(obj)
    for row, hidden in changed.values():
        bounds(row)
        visibility(row, not hidden)
    return [obj for obj in objects if obj not in attached]


def add(scene, objects, *, layout=False, group=True):
    if not objects:
        return
    rows = scene.bae.layers
    # A native precomposition's inner timeline is populated only when opened.
    inside = scene.get(SOURCE)
    if layout and not inside:
        objects = extend_character(scene, objects)
    batches = {}
    grouped = set()
    if group and not inside:
        for owner, parts in groups(scene, objects):
            batches[parts[0]] = (owner, parts)
            grouped.update(parts)
    for obj in objects:
        if obj in grouped and obj not in batches:
            continue
        index = 0 if layout and not inside and obj.type != "CAMERA" else len(rows)
        if obj not in batches:
            row = engine.add_row(scene, obj, engine.native_kind(obj), managed=False, index=index, select=False)
            row.layout_added = layout and not inside
            continue
        add_group(scene, *batches[obj], index, layout)


def visibility(row, visible):
    if row.native_hidden == (not visible):
        return
    for part in row.native_parts:
        obj = part.obj
        if not obj or obj == row.obj:
            continue
        if not visible:
            part.restore_view = not obj.hide_viewport
            part.restore_render = not obj.hide_render
        if part.restore_view:
            obj.hide_viewport = not visible
        if part.restore_render:
            obj.hide_render = not visible
    row.native_hidden = not visible


def compact(scene, objects):
    """One pass for pre-existing timelines. Never discard individual layer edits."""
    from . import expressions, materials, references

    rows = scene.bae.layers
    if scene.bae.is_source or scene.get("bae_stack_id"):
        return False
    protected = set()
    for row in rows:
        if not row.obj:
            continue
        if row.obj.get("bae_tracker"):
            return False
        protected.update(entry.get("layer") for entry in expressions.stack(row.obj))
        for fx in materials.effects(row.obj):
            protected.add(row.name)
            protected.update(references.uid(fx, i) for i, _ in enumerate(references.slots(fx)))
    candidates = defaultdict(list)
    for row in rows:
        obj = row.obj
        if (
            row.managed or row.native_parts or row.name in protected or obj not in objects or obj.library
            or obj.type == "CAMERA" or row.kind != engine.native_kind(obj)
            or row.locked or row.label or row.strip_color or row.solo or row.expanded
            or row.vis_channels or row.source or row.asset_id or row.matte_id or row.is_matte
            or row.blend != "NORMAL" or row.clipping or row.preserve_alpha or not row.scale_linked
            or row.first != scene.frame_start or row.end != scene.frame_end + 1
            or row.origin != row.first or row.stretch != 100 or row.enabled == row.initial_hide
            or any(key.startswith("bae_") for key in obj.keys())
        ):
            continue
        candidates[row.layout_added].append(obj)
    positions = {r.obj: i for i, r in enumerate(rows)}
    pending = []
    removed = set()
    for layout, batch in candidates.items():
        for owner, parts in groups(scene, batch):
            indices = [positions[obj] for obj in parts]
            pending.append((min(indices), owner, parts, layout, any(rows[i].selected for i in indices)))
            removed.update(indices)
    if not removed:
        return False
    # Remove backwards, then insert at the first original position of each group.
    order = {i: n for n, i in enumerate(sorted(removed))}
    for i in reversed(order):
        rows.remove(i)
    for i, owner, parts, layout, selected in sorted(pending, reverse=True):
        row = add_group(scene, owner, parts, i - order[i], layout)
        row.selected = selected
    return True


def reconcile(scene, objects):
    """Refresh membership on returning from Layout, never on redraw or playback."""
    p = scene.bae
    changed = False
    if not p.native_indexed:
        changed = compact(scene, objects)
        p.native_indexed = True
        if changed:
            objects.update(scene.objects)
    for row in p.layers:
        if not row.native_parts:
            continue
        missing = [i for i, part in enumerate(row.native_parts) if part.obj not in objects]
        if row.obj not in objects:
            visibility(row, True)
            remaining = [part.obj for part in row.native_parts if part.obj in objects]
            if remaining:
                engine.detach(row)
                row.obj = controller(scene, row.title, remaining, not row.source)
                row.vis_channels = ""
                objects.add(row.obj)
                bounds(row)
                changed = True
            else:
                continue
        if not missing:
            continue
        for i in reversed(missing):
            obj = row.native_parts[i].obj
            if obj and row.source and obj.name in row.source.collection.objects:
                row.source.collection.objects.unlink(obj)
            row.native_parts.remove(i)
        bounds(row)
        changed = True
    return changed


def can_remove(row):
    """Only the current timeline and its own native source may use a Layout group."""
    scene = row.id_data
    parts = members([row])
    if not row.obj or any(o.library for o in parts) or not parts.issubset(scene.objects):
        return False
    if row.source:
        if (not row.source.get(SOURCE) or not parts.issuperset(row.source.objects)
                or any(w.scene == row.source for w in bpy.context.window_manager.windows)
                or any(r.source == row.source and r != row for s in bpy.data.scenes for r in s.bae.layers)):
            return False
    return all(parts.isdisjoint(s.objects) for s in bpy.data.scenes if s not in {scene, row.source})


def release(row, remove):
    scene, source = row.id_data, row.source
    parts = members([row])
    visibility(row, True)
    if remove:
        # Only the group's objects are owned. Meshes, materials and actions may be shared.
        if source:
            bpy.data.scenes.remove(source)
        for obj in parts - {row.obj}:
            bpy.data.objects.remove(obj, do_unlink=True)
        return
    omitted = scene.bae.detached_objects
    existing = {ref.obj for ref in omitted}
    for obj in parts - existing:
        omitted.add().obj = obj
