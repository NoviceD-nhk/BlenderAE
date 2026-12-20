# SPDX-License-Identifier: GPL-3.0-or-later
"""Expression controls backed by saved ID properties and simple native drivers.

The variable prefix and its target together identify our connections. User
drivers, animation slots and paths with the same names on other IDs are left alone.
"""

import json
import uuid

from . import animation, catalog
from .timing import rate

STACK = "bae_controllers"
PREFIX = "bae_ctrl_"
LINK = "bae_link_"
GENERATORS = {"P04.24", "P04.25"}
WAVEFORMS = ("正弦波", "三角波", "上升锯齿波", "下降锯齿波", "方波")
SEPARATE = {"P04.26": "S", "P08.54": "P"}
TYPES = {
    "E08.00": ("3D 点", [0.0, 0.0, 0.0], "m", 0.01),
    "E08.01": ("角度", 0.0, "°", 0.5),
    "E08.02": ("复选框", False, "", 1.0),
    "E08.03": ("颜色", [1.0, 0.0, 0.0, 1.0], "", 0.01),
    "E08.04": ("菜单", 1, "", 1.0),
    "E08.05": ("图层", 1, "", 1.0),
    "E08.06": ("点", [0.0, 0.0], "m", 0.01),
    "E08.07": ("滑块", 0.0, "", 0.1),
}


def stack(obj):
    return json.loads(obj.get(STACK, "[]")) if obj else []


def save(obj, items):
    if items:
        obj[STACK] = json.dumps(items, ensure_ascii=False, separators=(",", ":"))
    elif STACK in obj:
        del obj[STACK]


def find(obj, key):
    return next((item for item in stack(obj) if item["id"] == key), None)


def owner_scene(obj):
    return next((s for s in obj.users_scene if any(r.obj == obj for r in s.bae.layers)), None)


def sources(scene):
    return [r for r in scene.bae.layers if r.obj] if scene else []


class LayerChoice(animation.Channel):
    """Store a layer UID instead of a row number. Reordering preserves links."""

    def values(self):
        return [next((i for i, r in enumerate(self.rows, 2) if r.name == self.uid), 1)]

    def set(self, index, value):
        ref = self.rows[round(value) - 2] if 2 <= round(value) <= 1 + len(self.rows) else None
        select_layer(owner_scene(self.owner), self.owner, self.attr[len(PREFIX) :], ref)
        self.uid = ref.name if ref else ""


def field(obj, item):
    code, key = item["code"], PREFIX + item["id"]
    title, default, unit, step = TYPES[code]
    if item.get("preset") == "P04.08":
        title = "锚点位置"
    indexed = isinstance(default, list)
    color = code == "E08.03"
    flag = code == "E08.02"
    if code == "E08.05":
        rows = sources(owner_scene(obj))
        ch = LayerChoice(
            obj,
            key,
            title,
            custom=True,
            integer=True,
            keyable=False,
            choices=("无", *(r.title for r in rows)),
        )
        ch.rows, ch.uid = rows, item.get("layer")
        return ch
    opts = tuple(item.get("options", ()))
    return animation.Channel(
        obj,
        key,
        item["name"] if item.get("rename") else title,
        indices=tuple(range(len(default))) if indexed else (0,),
        custom=True,
        indexed=indexed,
        integer=bool(opts),
        boolean=flag,
        is_color=color,
        unit=unit,
        step=step,
        choices=opts,
        lower=1 if opts else (0 if flag or color else -1e6),
        upper=len(opts) if opts else (1 if flag else 1e6),
        keyable=not item.get("preset") or item.get("preset") == "P04.08",
    )


def extras(item):
    if item.get("motion"):
        yield from item.get("fields", ())
    if item.get("preset") == "P04.08":
        yield "sample", "取样时间", 12.0, "s"
    if item.get("preset") in GENERATORS:
        yield "lo", "最小值", 0.0, ""
        yield "hi", "最大值", 100.0, ""
        yield "freq", "频率", 1.0, "Hz"
        if item["preset"] == "P04.24":
            yield "seed", "随机种子", 1.0, ""
        else:
            if item.get("clock"):
                yield "wave", "波形", 1, ""
            yield "phase", "相位", 0.0, "°"


def controls(obj, item=None):
    for entry in [item] if item else stack(obj):
        ident = entry["id"]
        if PREFIX + ident not in obj:
            continue
        if entry.get("preset") == "P07.13":
            from . import point_sample

            yield from point_sample.fields(obj, ident)
        for suffix, label, default, unit in extras(entry):
            yield (
                f"ctrl:{ident}:{suffix}",
                animation.Channel(
                    obj,
                    f"{PREFIX}{ident}_{suffix}",
                    label,
                    step=0.1,
                    custom=True,
                    unit=unit,
                    lower=1 if suffix == "wave" else 0 if suffix == "freq" else -1e6,
                    upper=len(WAVEFORMS) if suffix == "wave" else 1.0e6,
                    integer=suffix == "wave",
                    choices=WAVEFORMS if suffix == "wave" else (),
                    keyable=suffix != "sample",
                ),
            )
        yield "ctrl:" + ident, field(obj, entry)


def panels(obj):
    for item in stack(obj):
        yield (
            "表达式控制",
            "ctrl:" + item["id"],
            item["name"],
            True,
            "DRIVER_TRANSFORM",
            False,
            False,
            list(controls(obj, item)),
        )


def configure(obj, ident, name, options=()):
    items = stack(obj)
    item = next((e for e in items if e["id"] == ident), None)
    if not item:
        raise ValueError("控件已移除")
    if not name.strip():
        raise ValueError("请输入控件名称")
    if item["code"] == "E08.04" and item.get("preset") != "P04.08":
        labels = [o.strip() for o in options]
        if not all(labels) or not 1 <= len(labels) <= 128 or len(set(labels)) != len(labels):
            raise ValueError("菜单需要 1 到 128 个名称不同的选项")
        if any(k.co.y > len(labels) for fc in field(obj, item).fcurves() for k in fc.keyframe_points):
            raise ValueError("菜单的关键帧仍在使用即将移除的选项")
        item["options"] = labels
        attr = PREFIX + ident
        obj[attr] = min(obj[attr], len(labels))
    if name.strip() != item["name"]:
        item.update(name=name.strip(), rename=item.get("preset") != "P04.08")
    save(obj, items)
    obj.update_tag()


def var(driver, name, obj, path):
    v = driver.variables.new()
    v.type = "SINGLE_PROP"
    v.name = name
    v.targets[0].id = obj
    v.targets[0].data_path = path
    return v


def generator(scene, obj, item, first, stretch):
    item["clock"] = True
    key = PREFIX + item["id"]
    seconds = key + "_seconds"
    obj[seconds] = 0.0
    clock = animation.Channel(obj, seconds, "控制时间", custom=True)
    for t, value in [(first, 0.0), (first + rate(scene) * stretch / 100, 1.0)]:
        clock.set(0, value)
        clock.insert(t)
    fc = clock.fcurves()[0]
    fc.extrapolation = "LINEAR"
    fc.update()
    clock.set(0, fc.evaluate(scene.frame_current_final))
    d = obj.driver_add(f'["{key}"]').driver
    d.type = "SCRIPTED"
    for suffix, label, default, unit in extras(item):
        prop = key + "_" + suffix
        obj[prop] = default
        var(d, suffix, obj, f'["{prop}"]')
    var(d, "sec", obj, f'["{seconds}"]')
    t = "(sec*freq+.000001)"
    if item["preset"] == "P04.25":
        step = key + "_step"
        obj[step] = 0.0
        phase = obj.driver_add(f'["{step}"]').driver
        phase.type = "SCRIPTED"
        for name, prop in (("sec", seconds), ("freq", key + "_freq"), ("phase", key + "_phase")):
            var(phase, name, obj, f'["{prop}"]')
        phase.expression = "sec*freq+phase/360+.000001-floor(sec*freq+phase/360+.000001)"
        var(d, "u", obj, f'["{step}"]')
        d.expression = (
            "lo+(hi-lo)*(0.5+0.5*sin(2*pi*u) if wave==1 else (1-abs(2*u-1) if wave==2 "
            "else (u if wave==3 else (1-u if wave==4 else (1 if u<.5 else 0)))))"
        )
    else:
        n = f"(sin(floor({t})*74.375+seed*31.31)*739.23)"
        d.expression = f"floor(min(lo,hi)+({n}-floor({n}))*(abs(hi-lo)+1))"


def create(scene, row, code, name=None, values=None):
    if not row or not row.obj or row.locked:
        raise ValueError("请选择一个未锁定的图层")
    obj = row.obj
    preset = code if code in GENERATORS else None
    title = name or catalog.RECORDS[code].label
    if preset:
        code = "E08.07"
    items = stack(obj)
    names = {e["name"] for e in items}
    original = title
    suffix = 2
    while title in names:
        title = f"{original} {suffix}"
        suffix += 1
    item = {"name": title, "code": code, "id": uuid.uuid4().hex[:16]}
    if name:
        item["rename"] = True
    if code == "E08.04":
        item["options"] = ["项目 1", "项目 2", "项目 3"]
    obj[PREFIX + item["id"]] = TYPES[code][1]
    if values is not None:
        ch = field(obj, item)
        for i, v in zip(ch.indices, values):
            ch.set(i, v)
    if preset:
        item["preset"] = preset
        generator(scene, obj, item, row.origin, row.stretch)
    save(obj, [*items, item])
    obj.update_tag()
    return item


def apply(scene, row, code):
    if code == "P04.08":
        from . import force_anchor

        return force_anchor.create(scene, row)
    if code == "P07.13":
        from . import point_sample

        return point_sample.create(scene, row)
    if code not in SEPARATE:
        return create(scene, row, code)
    tag = SEPARATE[code]
    target = animation.channels(row).get(tag)
    if not target or len(target.indices) != 3 or row.locked:
        raise ValueError("需要有三维变换的图层")
    if target.drivers():
        raise ValueError("已有驱动，请先解除关联")
    values = target.values()
    items = []
    try:
        for i in range(3):
            item = create(scene, row, "E08.07", "XYZ"[i] + " " + target.label, [values[i]])
            items.append(item)
            source = field(row.obj, item)
            for curve in target.fcurves(i):
                for k in curve.keyframe_points:
                    source.set(0, k.co.y * target.factor)
                    source.insert(k.co.x)
                for k, clone in zip(curve.keyframe_points, source.fcurves()[0].keyframe_points):
                    clone.interpolation = k.interpolation
                    clone.handle_left_type, clone.handle_right_type = (
                        k.handle_left_type,
                        k.handle_right_type,
                    )
                    clone.handle_left = k.handle_left.x, k.handle_left.y * target.factor
                    clone.handle_right = k.handle_right.x, k.handle_right.y * target.factor
                source.fcurves()[0].update()
            connect(scene, row, tag, i, row, item["id"])
    except Exception:
        for item in items:
            change(scene, row, "ctrl:" + item["id"], "delete")
        raise
    return items


def binding(fc):
    variables = fc.driver.variables
    if variables and variables[0].name.startswith(LINK):
        return variables[0].targets[0].id, variables[0].name[len(LINK) :]
    return None


def compatible(tag, ch, index, item, ref):
    if tag.startswith(("ctrl:", "au:")) or not ch.keyable or tag == "M":
        return False
    code = item["code"]
    if code == "E08.05":
        return bool(
            ref
            and tag in {"P", "S", "R", "T"}
            and tag in animation.channels(ref)
            and animation.channels(ref)[tag].indices == ch.indices
        )
    if ch.is_color:
        return code == "E08.03"
    if code == "E08.03":
        return False
    if ch.boolean:
        return code == "E08.02"
    if ch.choices:
        return code == "E08.04"
    if code in {"E08.00", "E08.06"}:
        return len(ch.indices) > 1 and (code == "E08.00" or index in {0, 1} or len(ch.indices) == 2)
    return True


def needed(ch, index):
    return ch.indices if index is None or ch.is_color else (index,)


def safe_source(ref, ch, i):
    """Layer selectors only follow native transforms. Reject back-edges."""
    owner = ref.obj
    seen = set()
    while owner:
        if owner == ch.owner or owner in seen:
            raise ValueError("图层控制不能形成循环")
        seen.add(owner)
        data = owner.animation_data
        fc = data.drivers.find(ch.path, index=i) if data else None
        if not fc or not binding(fc):
            break
        v = fc.driver.variables.get("bae_layer")
        owner = v.targets[0].id if v else None


def connect(scene, row, tag, index, source, key):
    target = animation.resolve(row, tag)
    item = find(source.obj, key)
    if row.locked or not target or not item:
        raise ValueError("目标或控件已不可用")
    ref = scene.bae.layers.get(item.get("layer", ""))
    if not compatible(tag, target, index, item, ref):
        raise ValueError("请选择类型匹配的控件")
    if ref and (
        target.owner != row.obj
        or animation.channels(ref)[tag].owner != ref.obj
        or animation.channels(ref)[tag].path != target.path
    ):
        raise ValueError("请选择具有相同变换属性的图层")
    ch = field(source.obj, item)
    indices = needed(target, index)
    for i in indices:
        if i not in target.indices:
            raise ValueError("无此分量")
        if any(not binding(fc) for fc in target.drivers(i)):
            raise ValueError("参数已有原生驱动，已保留")
        if ref:
            safe_source(ref, target, i)
    for i in indices:
        fc = target.owner.driver_add(target.path, i if target.indexed else -1)
        fc.mute = False
        driver = fc.driver
        driver.type = "SCRIPTED"
        for v in list(driver.variables):
            driver.variables.remove(v)
        prop = ch.path + (f"[{i}]" if ch.indexed else "")
        name = LINK + key
        var(driver, name, source.obj, prop)
        if ref:
            var(driver, "bae_layer", ref.obj, target.path + (f"[{i}]" if target.indexed else ""))
            driver.expression = "bae_layer"
        else:
            factor = ch.factor / target.factor
            if ch.boolean and target.unit == "%":
                factor *= 100
            low, high = target.lower / target.factor, target.upper / target.factor
            expr = f"max({low:.10g},min({high:.10g},{name}*({factor:.12g})))"
            driver.expression = f"floor({expr}+0.5)" if target.integer else expr
    target.owner.update_tag()


def disconnect(owner, fc):
    """Remove only a managed connection. An existing action takes over again."""
    if not binding(fc):
        return
    prop = owner.path_resolve(fc.data_path)
    path, index = fc.data_path, fc.array_index
    neutral = fc.driver.variables.get("bae_neutral")
    value = neutral.targets[0].fallback_value if neutral else None
    owner.driver_remove(path, index if hasattr(prop, "__len__") else -1)
    if value is not None:
        if hasattr(prop, "__len__"):
            owner.path_resolve(path)[index] = value
        elif path.startswith('["') and path.endswith('"]'):
            owner[path[2:-2]] = value
        elif "." in path:
            parent, attr = path.rsplit(".", 1)
            setattr(owner.path_resolve(parent), attr, value)
        elif hasattr(owner, path):
            setattr(owner, path, value)
    owner.update_tag()


def targets(scene, source, ident=None):
    for row in scene.bae.layers:
        for owner in animation.owners(row.obj):
            if not owner.animation_data:
                continue
            for fc in list(owner.animation_data.drivers):
                bind = binding(fc)
                if bind and bind[0] == source and (ident is None or bind[1] == ident):
                    yield owner, fc


def select_layer(scene, obj, ident, ref):
    items = stack(obj)
    item = next(e for e in items if e["id"] == ident)
    links = list(targets(scene, obj, ident))
    if ref:
        for owner, fc in links:
            tag = next(
                (
                    k
                    for k, ch in animation.channels(ref).items()
                    if ch.owner == ref.obj and ch.path == fc.data_path and fc.array_index in ch.indices
                ),
                None,
            )
            if not tag:
                raise ValueError("图层缺少已关联的属性")
            if owner == ref.obj:
                raise ValueError("不能让图层跟随自身")
            target = animation.channels(ref)[tag]
            target.holder = owner
            safe_source(ref, target, fc.array_index)
    for owner, fc in links:
        if ref:
            fc.driver.variables["bae_layer"].targets[0].id = ref.obj
            owner.update_tag()
        else:
            disconnect(owner, fc)
    item["layer"] = ref.name if ref else ""
    save(obj, items)


def removing(scene, row):
    if not row.obj:
        return
    if row.obj.get(STACK):
        for owner, fc in targets(scene, row.obj):
            disconnect(owner, fc)
    for other in scene.bae.layers:
        for e in stack(other.obj):
            if e.get("layer") == row.name:
                select_layer(scene, other.obj, e["id"], None)


def change(scene, row, uid, action):
    obj = row.obj
    items = stack(obj)
    i = next((i for i, e in enumerate(items) if "ctrl:" + e["id"] == uid), -1)
    if i < 0:
        return
    if action == "delete":
        item = items.pop(i)
        for owner, fc in targets(scene, obj, item["id"]):
            disconnect(owner, fc)
        if item.get("preset") == "P04.08":
            from . import force_anchor

            force_anchor.restore(row, item)
        if item.get("clock"):
            for suffix in ("_step", "_seconds"):
                prop = PREFIX + item["id"] + suffix
                if prop in obj:
                    hidden = animation.Channel(obj, prop, "", custom=True)
                    hidden.disable()
                    if hidden.drivers():
                        obj.driver_remove(hidden.path)
                    del obj[prop]
        for tag, ch in list(controls(obj, item)):
            ch.disable()
            if ch.drivers():
                obj.driver_remove(ch.path)
            del obj[ch.attr]
    else:
        j = i + (1 if action == "down" else -1)
        if 0 <= j < len(items):
            items[i], items[j] = items[j], items[i]
    save(obj, items)
    if obj.get("bae_has_sampling") and not any(v.get("preset") == "P07.13" for v in items):
        del obj["bae_has_sampling"]
    obj.update_tag()


def retarget(src, clone):
    if not src.get(STACK):
        return
    for owner in animation.owners(clone):
        if not owner.animation_data:
            continue
        for fc in owner.animation_data.drivers:
            if not binding(fc) and not fc.data_path.startswith('["' + PREFIX):
                continue
            for v in fc.driver.variables:
                for target in v.targets:
                    if target.id == src:
                        target.id = clone


def bind(scene, row, option):
    tag, index, uid, key = json.loads(option)
    ch = animation.resolve(row, tag)
    if not ch or row.locked:
        raise ValueError("目标参数不可用")
    if uid == "remove":
        for i in needed(ch, index):
            for fc in ch.drivers(i):
                disconnect(ch.owner, fc)
        return
    if uid == "new":
        values = ch.values()
        if index is not None:
            values = [values[ch.indices.index(index)]]
        item = create(scene, row, key, ch.label, values)
        try:
            if ch.choices:
                configure(row.obj, item["id"], item["name"], ch.choices)
                field(row.obj, find(row.obj, item["id"])).set(0, values[0])
            connect(scene, row, tag, index, row, item["id"])
        except Exception:
            change(scene, row, "ctrl:" + item["id"], "delete")
            raise
        scene.bae.tab = "FX"
        scene.bae.inspector_scroll = 0
        return
    source = scene.bae.layers.get(uid)
    if not source:
        raise ValueError("控件来源已移除")
    connect(scene, row, tag, index, source, key)


def menu(ctx, row, tag, index=None):
    import bpy

    if tag.startswith("ctrl:"):
        bpy.ops.bae.controller("INVOKE_DEFAULT", uid=row.name, ident=tag.split(":")[1])
        return
    ch = animation.resolve(row, tag)
    if not ch:
        return
    if tag.startswith("au:") or tag == "M" or not ch.keyable:
        raise ValueError("此参数不支持关联")
    if ch.is_color:
        code = "E08.03"
    elif ch.boolean:
        code = "E08.02"
    elif ch.choices:
        code = "E08.04"
    elif index is None and len(ch.indices) > 1:
        code = "E08.00" if len(ch.indices) == 3 else "E08.06"
    else:
        code = "E08.01" if ch.unit == "°" else "E08.07"
    connections = [binding(fc) for i in needed(ch, index) for fc in ch.drivers(i)]
    if None in connections:
        raise ValueError("此参数已有原生驱动，请在 Blender 中编辑")
    items = []
    for source in ctx.scene.bae.layers:
        for item in stack(source.obj):
            ref = ctx.scene.bae.layers.get(item.get("layer", ""))
            if ref and ref.obj == row.obj:
                continue
            if compatible(tag, ch, index, item, ref):
                items.append(
                    (
                        source.name,
                        item["id"],
                        source.title + " · " + item["name"],
                        (source.obj, item["id"]) in connections,
                    )
                )
    title = "关联控件 · " + ch.label
    if index is not None and len(ch.indices) > 1:
        title += " " + "XYZW"[index]

    def draw(menu, context):
        def button(uid, ident, text, icon):
            op = menu.layout.operator("bae.action", text=text, icon=icon)
            op.action, op.uid = "bind", row.name
            op.option = json.dumps([tag, index, uid, ident])

        if connections:
            button("remove", "", "解除关联", "UNLINKED")
        button("new", code, "新建并关联" + catalog.RECORDS[code].label, "ADD")
        if items:
            menu.layout.separator()
        for uid, key, name, connected in items:
            button(uid, key, name, "CHECKMARK" if connected else "LINKED")

    ctx.window_manager.popup_menu(draw, title=title)
