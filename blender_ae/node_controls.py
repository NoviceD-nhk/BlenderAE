# SPDX-License-Identifier: GPL-3.0-or-later
"""Project editable sockets into effect controls without leaking factory internals."""

import hashlib
import json
import math
from collections import Counter
from contextlib import contextmanager
from functools import lru_cache

from .language import label as tr

BASE = "bae_initial_ports"
EXPOSED = "bae_changed_ports"
SKIP = {"NodeGroupInput", "NodeGroupOutput", "NodeFrame", "NodeReroute"}
OUTPUTS = {"ShaderNodeRGB", "ShaderNodeValue", "CompositorNodeRGB", "CompositorNodeValue"}
TYPES = {"INT", "BOOLEAN", "RGBA", "VALUE", "VECTOR", "ROTATION"}
FIELDS = {
    "FunctionNodeInputInt": ("integer", "INT"),
    "FunctionNodeInputBool": ("boolean", "BOOLEAN"),
    "FunctionNodeInputVector": ("vector", "VECTOR"),
    "FunctionNodeInputColor": ("value", "RGBA"),
    "FunctionNodeInputRotation": ("rotation_euler", "ROTATION"),
}
_inspection = None
_origin = None


def reset():
    global _inspection, _origin
    _inspection = _origin = None
    original.cache_clear()


@contextmanager
def drawing():
    """A timeline and an inspector can query the same large tree many times in one draw."""
    global _inspection
    old = _inspection
    _inspection = {}
    try:
        yield
    finally:
        _inspection = old


def fingerprint(tree):
    # Legacy files had no port list. Keep their structural fingerprint readable.
    if BASE not in tree:
        entries = [(n.bl_idname, n.name, getattr(n, "operation", "")) for n in tree.nodes]
    else:
        entries = [
            (
                n.bl_idname,
                n.name,
                n.mute,
                getattr(n, "operation", ""),
                getattr(n, "blend_type", ""),
                getattr(n, "data_type", ""),
                getattr(n, "mode", ""),
                getattr(n, "use_clamp", False),
            )
            for n in tree.nodes
        ]
        entries.extend(
            (s.identifier, s.in_out, s.socket_type, s.name)
            for s in tree.interface.items_tree
            if s.item_type == "SOCKET"
        )
    entries.extend(
        (l.from_node.name, l.from_socket.identifier, l.to_node.name, l.to_socket.identifier)
        for l in tree.links
    )
    return hashlib.sha1(repr(entries).encode()).hexdigest()


def open_ports(n):
    """Editable defaults, including constant-value outputs and geometry constants."""
    kind = n.bl_idname
    if kind in SKIP or n.get("bae_tap"):
        return
    if kind in FIELDS:
        attr, mode = FIELDS[kind]
        if hasattr(n, attr):
            yield "@" + attr, n, attr, mode, ""
        return
    out = kind in OUTPUTS
    for socket in n.outputs if out else n.inputs:
        if not socket.enabled or socket.type not in TYPES or not hasattr(socket, "default_value"):
            continue
        if not out and (socket.is_linked or socket.hide_value or socket.hide):
            continue
        yield socket.identifier, socket, "default_value", socket.type, (socket.label or socket.name)


def seal(tree):
    """Snapshot just the initially adjustable identifiers. No live RNA references."""
    layout = {n.name: [n.bl_idname, *[name for name, *_ in open_ports(n)]] for n in tree.nodes}
    tree[BASE] = json.dumps(layout, ensure_ascii=False, separators=(",", ":"))
    tree["bae_original"] = fingerprint(tree)


@lru_cache(maxsize=96)
def original(data):
    return {name: (kind, set(ports)) for name, (kind, *ports) in json.loads(data).items()}


def changed(tree):
    if not tree or not tree.get("bae_original"):
        return False
    key = tree.as_pointer()
    if _inspection is not None and key in _inspection:
        return _inspection[key]
    state = bool(tree.get(EXPOSED)) or fingerprint(tree) != tree["bae_original"]
    if _inspection is not None:
        _inspection[key] = state
    return state


def values(tree):
    state = {}
    for n in tree.nodes:
        for ident, holder, attr, _, _ in open_ports(n):
            v = getattr(holder, attr)
            state[(n.name, ident)] = tuple(v) if hasattr(v, "__len__") else v
    return state


def entering(tree):
    global _origin
    _origin = (tree.session_uid, values(tree)) if BASE in tree else None


def leaving(tree):
    """Remember existing constants explicitly changed in the native editor."""
    global _origin
    origin = _origin
    _origin = None
    if not origin or not tree or origin[0] != tree.session_uid or tree.library:
        return
    from . import animation

    bag = animation.bag(tree)
    driven = {f.data_path for f in bag.fcurves} if bag else set()
    if tree.animation_data:
        driven.update(f.data_path for f in tree.animation_data.drivers)
    before = origin[1]
    now = values(tree)
    requested = {tuple(p) for p in json.loads(tree.get(EXPOSED, "[]"))}
    requested.intersection_update(now)
    for n in tree.nodes:
        for ident, holder, attr, _, _ in open_ports(n):
            key = (n.name, ident)
            if key in before and now[key] != before[key] and holder.path_from_id(attr) not in driven:
                requested.add(key)
    if requested:
        tree[EXPOSED] = json.dumps(sorted(requested), ensure_ascii=False)
    elif EXPOSED in tree:
        del tree[EXPOSED]


def extra(tree, prefix):
    if not changed(tree):
        return
    from .materials import make_control

    initial = original(tree.get(BASE, "{}"))
    requested = {tuple(p) for p in json.loads(tree.get(EXPOSED, "[]"))}
    names = Counter()
    for n in tree.nodes:
        kind, baseline = initial.get(n.name, (None, ()))
        ports = [
            item
            for item in open_ports(n)
            if kind != n.bl_idname or item[0] not in baseline or (n.name, item[0]) in requested
        ]
        if not ports:
            continue
        base = n.label or tr(n.bl_label)
        names[base] += 1
        title = base if names[base] == 1 else f"{base} {names[base]}"
        labels = Counter(tr(item[-1]) for item in ports)
        idx = Counter()
        for ident, holder, attr, mode, label in ports:
            detail = tr(label)
            idx[detail] += 1
            if labels[detail] > 1:
                detail += f" {idx[detail]}"
            name = title if not detail or title == detail else f"{title} · {detail}"
            ch = make_control(holder, attr, name, "VECTOR" if mode == "ROTATION" else mode)
            if ch:
                if mode == "ROTATION" or getattr(holder, "bl_idname", "") == "NodeSocketFloatAngle":
                    ch.factor, ch.step, ch.unit = 180 / math.pi, 0.5, "°"
                elif getattr(holder, "bl_idname", "") in {
                    "NodeSocketVectorTranslation",
                    "NodeSocketFloatDistance",
                }:
                    ch.unit = "m"
                ch.added = True
                yield f"{prefix}:{n.name}:{ident}", ch
