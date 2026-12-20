# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent speaker switches and automatable gain in the occurrence clock."""

from . import engine

LEVEL = "bae_db"


def present(row):
    if row.sound and engine.sound_strip(row.id_data, row):
        return True
    seq = row.source and row.source.sequence_editor
    return bool(seq and any(strip.type == "SOUND" and strip.sound for strip in seq.strips))


def enabled(row):
    # -1 preserves the joint visibility switch of files made before separate
    # audio controls. Touching either switch in the UI separates them.
    return row.enabled if row.audio_switch < 0 or row.kind == "SOUND" else bool(row.audio_switch)


def audible(scene, row):
    return enabled(row) and (row.solo or not any(r.solo and r.kind != "CAMERA" for r in scene.bae.layers))


def toggle(row, key):
    if key == "audio_switch":
        row.audio_switch = int(not enabled(row))
        return
    if key == "enabled" and row.kind != "SOUND" and row.audio_switch < 0 and present(row):
        row.audio_switch = int(row.enabled)
    setattr(row, key, not getattr(row, key))


def ensure(obj):
    if LEVEL not in obj:
        obj[LEVEL] = 0.0


def owners(path):
    from . import compositions

    if not path:
        return
    scene, root = path[0]
    yield root.obj
    if len(path) == 1:
        return
    proxies = {o.get("bae_route"): o for o in compositions.proxy_objects(scene, root.name)}
    route = []
    for _, row in path[1:]:
        route.append(row.name)
        yield proxies.get("/".join(route), row.obj)


def bind(strip, row, obj, path=()):
    """Sum decibels before converting to linear strip volume. Retain legacy
    T/opacity keys on sound-only layers as a final linear multiplier."""
    driver = strip.driver_add("volume").driver
    engine.clear_variables(driver)

    def variable(name, target, data_path):
        v = driver.variables.new()
        v.name = name
        v.type = "SINGLE_PROP"
        v.targets[0].id = target
        v.targets[0].data_path = data_path
        return name

    db = []
    for i, target in enumerate((*owners(path), obj)):
        ensure(target)
        db.append(variable("d" + str(i), target, '["' + LEVEL + '"]'))
    legacy = variable("gain", obj, "color[3]") + "*" if row.kind == "SOUND" else ""
    # 0 dB = unity. The left stop represents silence. Bound the VSE output
    # and keep the expression in Blender's simple-evaluation subset.
    total = "+".join(db)
    driver.expression = legacy + f"(0 if min({','.join(db)},0)<=-96 else 10**(min({total},40)*.05))"


def strips(row):
    scene = row.id_data
    strip = engine.sound_strip(scene, row)
    if strip:
        yield strip
    if row.source and scene.sequence_editor:
        from . import compositions

        for obj in compositions.proxy_objects(scene, row.name):
            key = obj.get("bae_strip")
            track = key and scene.sequence_editor.strips.get(key)
            if track and track.sound:
                yield track
