# SPDX-License-Identifier: GPL-3.0-or-later
"""Select an input layer by UID and sample it in source space.

A reference never hides, reparents or moves either layer. Blender's dependency
graph supplies animated controls, masks, and movie time to the receiving shader.
"""

from . import animation, distortions, materials, sampling

MODES = ("源", "蒙版", "效果和蒙版")
SLOTS = "bae_inputs"
LOCAL = "@"
NONE = "~"
FLAT = {"SOLID", "SHAPE", "IMAGE", "MOVIE", "PSD", "FLAT"}


def slots(fx):
    labels = fx.node_tree.get(SLOTS)
    return labels.split("|") if labels else []


def scene_of(obj):
    return next((s for s in obj.users_scene if s.bae.layers.get(obj.get("bae_id", ""))), None)


def candidates(scene, obj):
    return (
        [
            r
            for r in scene.bae.layers
            if r.obj
            and r.obj != obj
            and r.kind in FLAT
            and r.obj.get("bae_size")
            and materials.tree_for(r.obj)
            and not materials.tree_for(r.obj).nodes.get("BA.ArtSource")
        ]
        if scene
        else []
    )


def fallback(fx, i):
    return NONE if fx.node_tree.get(f"bae_optional_{i}") else LOCAL


def uid(fx, i):
    return fx.get(f"bae_source_{i}", fallback(fx, i))


def mode(fx, i):
    return fx.get(f"bae_mode_{i}", 1)


def contains(scene, root, goal, visited):
    if root == goal:
        return True
    if root in visited:
        return False
    visited.add(root)
    for fx in materials.effects(root):
        for i, _ in enumerate(slots(fx)):
            if mode(fx, i) != 3:
                continue
            r = scene.bae.layers.get(uid(fx, i))
            if r and r.obj and contains(scene, r.obj, goal, visited):
                return True
    return False


class Selection(animation.Channel):
    def values(self):
        if self.switch:
            return [mode(self.holder, self.slot)]
        target = uid(self.holder, self.slot)
        return [self.targets.index(target) + 1 if target in self.targets else 1]

    def set(self, i, shown):
        index = round(shown)
        if not 1 <= index <= len(self.choices):
            raise ValueError("找不到此图层")
        target = uid(self.holder, self.slot)
        kind = mode(self.holder, self.slot)
        if self.switch:
            kind = index
        else:
            target = self.targets[index - 1]
            if target in {LOCAL, NONE}:
                kind = 1
        choose(self.scene, self.obj, self.holder, self.slot, target, kind)


def controls(obj, fx):
    scene = scene_of(obj)
    rows = candidates(scene, obj)
    if fx.get("kind") == "WAVE_WORLD":
        rows = [r for r in rows if r.kind != "FLAT"]
    for slot, label in enumerate(slots(fx)):
        if label == "-":
            continue
        noise_source = fx.get("kind") == "MATCH_GRAIN" and slot == 0
        options = rows
        if noise_source:
            from . import flat_pixels

            options = [
                r
                for r in rows
                if materials.tree_for(r.obj).nodes.get("BA.Image") or flat_pixels.identity(r)
            ]
        if fx.get("kind") == "TIMEWARP":
            options = [
                r
                for r in options
                if r.kind == "MOVIE"
                or (r.kind == "FLAT" and not r.stage)
                or slot == 0
                and r.kind in {"IMAGE", "PSD", "SOLID"}
            ]
        base = ("本图层", *(r.title for r in options))
        targets = (LOCAL, *(r.name for r in options))
        optional = fallback(fx, slot) == NONE
        names = ("无", *base) if optional else base
        for switch in (False, True):
            if switch and (
                uid(fx, slot) in {LOCAL, NONE} or noise_source or fx.node_tree.get(f"bae_pixels_{slot}")
            ):
                continue
            prop = "bae_mode_" if switch else "bae_source_"
            key = prop + str(slot)
            ch = Selection(
                fx,
                key,
                (label + " · 输入") if switch else label,
                custom=True,
                integer=True,
                choices=MODES if switch else names,
                keyable=False,
            )
            ch.rows, ch.obj, ch.scene = options, obj, scene
            ch.targets = (NONE, *targets) if optional else targets
            ch.slot, ch.switch = slot, switch
            yield f"fx:{fx['bae_fx']}:{key}", ch


def reference(g, label, uv=None, stretch=1, tile=0, optional=False):
    """Put a replaceable source socket group at the requested sampling point."""
    names = g.t.get(SLOTS, "").split("|") if g.t.get(SLOTS) else []
    if label not in names:
        names.append(label)
        g.t[SLOTS] = "|".join(names)
    i = names.index(label)
    if optional:
        g.t[f"bae_optional_{i}"] = True
    if uv is None:
        uv = g.uv
    if label != "-":
        ratio = g.make("VectorMath")
        ratio.operation = "MULTIPLY"
        ratio["bae_ratio"] = i
        ratio.inputs[1].default_value = (1, 1, 1)
        g.wire(g.vec("SUBTRACT", uv, (0.5, 0.5, 0)), ratio.inputs[0])
        center = g.vec("ADD", ratio.outputs[0], (0.5, 0.5, 0))
        uv = g.vec("ADD", center, g.scale(g.vec("SUBTRACT", uv, center), stretch))
        if tile != 0:
            wrapped = g.vec("FRACTION", uv)
            uv = g.vec("ADD", uv, g.scale(g.vec("SUBTRACT", wrapped, uv), tile))
    if g.t.bl_idname == "CompositorNodeTree":
        from . import adjust_source

        node = adjust_source.tap(g, i)
    else:
        node = g.make("Group")
        node.node_tree = sampling.new_input()
    node["bae_remote"] = i
    node.label = "原始图层" if label == "-" else label
    g.wire(uv, node.inputs[0])
    return node.outputs[0], node.outputs[1]


def presence(g, slot):
    node = g.make("Value")
    node.name = f"BA.InputPresent.{slot}"
    node.label = "已指定图层"
    node.outputs[0].default_value = 0
    return node.outputs[0]


def wire_property(dest, owner, path, raw):
    """Use the material ID for nested sockets. An embedded node tree has no
    independently selectable ID in a driver variable."""
    dest.default_value = raw
    for i in range(len(raw)) if hasattr(raw, "__len__") else (None,):
        d = dest.driver_add("default_value", i if i is not None else -1).driver
        v = d.variables.new()
        v.name = "source"
        v.type = "SINGLE_PROP"
        target = v.targets[0]
        target.id_type = "MATERIAL" if owner.id_type == "MATERIAL" else "OBJECT"
        target.id = owner
        target.data_path = path + (f"[{i}]" if i is not None else "")
        d.type = "SCRIPTED"
        d.expression = "source"


class Remote(sampling.Source):
    def __init__(self, t, obj, same, mode):
        super().__init__(t, materials.tree_for(obj))
        self.obj, self.same, self.mode = obj, same, mode

    def base(self):
        if self.same:
            return self.make("ObjectInfo").outputs["Color"]
        color = self.make("RGB").outputs[0]
        wire_property(color, self.obj, "color", self.obj.color[:])
        return color

    def instance(self, node, uv):
        if node in self.nodes:
            return self.nodes[node]
        n = self.make("Group")
        self.nodes[node] = n
        nt = node.node_tree
        if not nt.get("bae_uv") and any(
            k.bl_idname == "ShaderNodeTexCoord" and k.outputs["UV"].is_linked for k in nt.nodes
        ):
            nt = nt.copy()
            nt["bae_view_copy"] = True
            n.node_tree = nt
            distortions.expose(n)
        else:
            n.node_tree = nt
        if nt.get("bae_mapping"):
            self.wire(uv, n.inputs[0])
        elif nt.get("bae_uv") and n.inputs.get("效果坐标"):
            self.wire(uv, n.inputs["效果坐标"])
        for i, s in enumerate(node.inputs):
            if s.name.startswith(sampling.INPUT) and s.links:
                old = s.links[0].from_socket
                remote = self.nodes.get(old.node)
                if remote and remote.outputs.get(old.name):
                    self.wire(remote.outputs[old.name], n.inputs[i])
                continue
            if s.is_linked or not hasattr(s, "default_value") or s.hide_value:
                continue
            if s.type in {"VALUE", "INT", "BOOLEAN", "VECTOR", "RGBA"}:
                wire_property(
                    n.inputs[i],
                    self.obj.active_material,
                    "node_tree." + s.path_from_id("default_value"),
                    s.default_value,
                )
            else:
                n.inputs[i].default_value = s.default_value
        return n


def source_signature(obj, src, level):
    mat = materials.tree_for(src)
    pic = mat.nodes.get("BA.Image")
    flat = mat.nodes.get("BA.Flat")
    mask = mat.nodes.get("BA.Mask") if level >= 2 else None
    media = ()
    if pic and pic.image:
        u = pic.image_user
        media = (pic.image.name, pic.image.filepath, u.frame_start, u.frame_duration)
    data = (
        src.name,
        tuple(src.get("bae_size", ())),
        tuple(obj.get("bae_size", ())),
        level,
        media,
        flat.node_tree.name if flat else None,
        mask.node_tree.name if mask else None,
    )
    if level == 3:
        data += tuple(
            (n["bae_fx"], n.node_tree.name, n.mute, n.get("order")) for n in materials.effects(src)
        )
    return repr(data)


def choose(scene, obj, fx, slot, source=LOCAL, level=1, force=False):
    if fx.node_tree.bl_idname == "CompositorNodeTree":
        from . import adjust_source

        return adjust_source.choose(scene, obj, fx, slot, source, level, force)
    if fx.node_tree.get(f"bae_pixels_{slot}"):
        if source not in {NONE, LOCAL} and (not scene or not scene.bae.layers.get(source)):
            source = fallback(fx, slot)
        fx[f"bae_source_{slot}"] = source
        fx[f"bae_mode_{slot}"] = 1
        fx.id_data.update_tag()
        return
    present = fx.node_tree.nodes.get(f"BA.InputPresent.{slot}")
    if source == NONE and fallback(fx, slot) == NONE:
        if present and present.outputs[0].default_value != 0:
            present.outputs[0].default_value = 0
        key = f"bae_ref_sig_{slot}"
        if not force and fx.get(key) == NONE:
            return
        taps = [n for n in fx.node_tree.nodes if n.get("bae_remote") == slot]
        if not taps:
            return
        empty = sampling.new_input()
        empty.name = "透明背景"
        empty["bae_external"] = True
        out = empty.nodes.new("NodeGroupOutput")
        out.inputs[0].default_value = (0, 0, 0, 0)
        out.inputs[1].default_value = 0
        old = [n.node_tree for n in taps]
        for n in taps:
            n.node_tree = empty
        fx[key] = NONE
        fx[f"bae_source_{slot}"] = NONE
        fx[f"bae_mode_{slot}"] = 1
        sampling.cleanup(old)
        fx.id_data.update_tag()
        return
    # Color Link on the current layer sees its mask and preceding effects.
    # Use the same prefix as neighborhood filters to avoid a self-reference.
    link = fx.get("kind") == "COLOR_LINK"
    if link and source == LOCAL:
        key = f"bae_ref_sig_{slot}"
        if not force and fx.get(key) == "prefix":
            return
        for n in fx.node_tree.nodes:
            if n.get("bae_remote") == slot:
                n["bae_tap"] = True
            if n.get("bae_ratio") == slot:
                n.inputs[1].default_value = (1, 1, 1)
        if "order" in fx:
            stack = materials.effects(obj)
            sampling.bind(materials.tree_for(obj), fx, stack[: stack.index(fx)])
        fx[key] = "prefix"
        fx[f"bae_source_{slot}"] = LOCAL
        fx[f"bae_mode_{slot}"] = 1
        fx.id_data.update_tag()
        return
    if source == LOCAL:
        src = obj
        level = 1
    else:
        r = scene.bae.layers.get(source) if scene else None
        if not r or not r.obj or not materials.tree_for(r.obj):
            return choose(scene, obj, fx, slot, fallback(fx, slot), 1)
        if level == 3 and contains(scene, r.obj, obj, set()):
            raise ValueError("图层之间的效果引用不能形成循环")
        src = r.obj
    signature = source_signature(obj, src, level)
    if present and present.outputs[0].default_value != 1:
        present.outputs[0].default_value = 1
    key = f"bae_ref_sig_{slot}"
    if not force and fx.get(key) == signature and uid(fx, slot) == source:
        return
    w, h = obj.get("bae_size", (1, 1))
    sw, sh = src.get("bae_size", (w, h))
    taps = [n for n in fx.node_tree.nodes if n.get("bae_remote") == slot]
    if not taps:
        return
    sample = Remote(sampling.new_input(), src, src == obj, level)
    try:
        sample.t.name = "图层来源 · " + src.name
        sample.t["bae_external"] = True
        sample.build(materials.effects(src) if level == 3 else [], mask_enabled=level >= 2, clip=True)
    except Exception:
        sampling.cleanup([sample.t])
        raise
    old = [n.node_tree for n in taps]
    edited = link and materials.edited(fx)
    for n in fx.node_tree.nodes:
        if n.get("bae_ratio") == slot:
            n.inputs[1].default_value = (w / max(sw, 1e-7), h / max(sh, 1e-7), 1)
    for n in taps:
        if link and "bae_tap" in n:
            del n["bae_tap"]
        n.node_tree = sample.t
    if link:
        tree = fx.node_tree
        for port in list(tree.interface.items_tree):
            if (
                port.item_type == "SOCKET"
                and port.in_out == "INPUT"
                and port.name.startswith(sampling.INPUT)
            ):
                tree.interface.remove(port)
        if not edited:
            materials.seal(tree)
    fx[key] = signature
    fx[f"bae_source_{slot}"] = source
    fx[f"bae_mode_{slot}"] = level
    sampling.cleanup(old)
    fx.id_data.update_tag()


def refresh(scene, obj, fx):
    for slot, _ in enumerate(slots(fx)):
        choose(scene, obj, fx, slot, uid(fx, slot), mode(fx, slot))


def removing(scene, row):
    for owner in scene.bae.layers:
        if owner.name == row.name:
            continue
        if owner.obj and owner.obj.get("bae_tracker"):
            from . import stabilize_edges, stabilize_motion

            for m in owner.obj.modifiers:
                if (
                    m.type == "NODES"
                    and m.node_group
                    and m.node_group.get(stabilize_motion.TARGET_ID) == row.name
                ):
                    m.node_group[stabilize_motion.TARGET_ID] = ""
            tree = materials.tree_for(owner.obj)
            node = tree.nodes.get(stabilize_edges.NAME) if tree else None
            if node and uid(node, 0) == row.name:
                choose(scene, owner.obj, node, 0, NONE)
        for fx in materials.effects(owner.obj):
            for i, _ in enumerate(slots(fx)):
                if uid(fx, i) == row.name:
                    choose(scene, owner.obj, fx, i, fallback(fx, i))
