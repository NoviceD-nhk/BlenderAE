# SPDX-License-Identifier: GPL-3.0-or-later
"""A three-shot, asset-free motion study with editable collection layers."""
from math import cos, sin, tau
from random import Random

from . import engine, model, sequences
from .example import rgb


def create():
    s = engine.new_scene("日轨 · ORBIT", duration=180, fps=24, camera=False)
    p = s.bae
    p.folded = "dock:library"
    p.auto_camera = False
    rng = Random(26)
    paper, ink, coral = "fff1cc", "10283b", "f66444"

    def shape(name, color, x, y, w, h, form="ELLIPSE", text=""):
        nonlocal depth
        row = engine.create(s, form, name, color=rgb(color), size=(w, h), text=text,
                            align_camera=False, defer_refresh=True)
        obj = row.obj
        # Every plane subtends its original angular size in the reference
        # pose. A real camera move reveals the separation between planes.
        scale = (10 - depth) / 10
        obj.location = offset + x*scale, y*scale, depth
        obj.scale = (scale, scale, scale)
        depth += .002
        if text:
            obj.data.size = h
            obj.data.space_character = 1.28
        # Keep optional titles off the moving camera's foreground by default.
        if name in {"章节名", "序号", "进度底线", "进度圆点"}:
            row.enabled = False
        return obj

    def keys(obj, axis, pairs):
        for frame, value in pairs:
            obj.location[axis] = value * obj.scale.x + (offset if axis == 0 else 0)
            obj.keyframe_insert(data_path="location", index=axis, frame=start+frame)

    def bundle(name, obs):
        model.select_ids(s, [o["bae_id"] for o in obs], sync=False)
        return sequences.nest(s, name).obj

    for i, (title, sky, disk, caption) in enumerate((
            ("01  破晓", "f9b65b", paper, "DAWN"),
            ("02  正午", "64ccc1", "ffe790", "ZENITH"),
            ("03  入夜", "10283b", "f9d68a", "DUSK"))):
        start, depth = i*60, -15.0
        shot = sequences.new_shot(s, title, start, 60, spacing=24)
        offset = shot.obj.location.x
        camera = shot.shot_camera
        camera_id = camera["bae_id"]
        shape("天幕", sky, 0, 0, 18, 11, "RECT")
        depth = -12.
        if i == 2:
            stars = []
            for j in range(22):
                x = rng.uniform(-4.8, 4.8)
                size = rng.uniform(.018, .065)
                stars.append(shape("星点", paper, x, rng.uniform(-.4, 2.65), size, size))
            cloud = bundle("星野", stars)
            keys(cloud, 1, [(0, -.4), (59, .12)])
        depth = -8.
        x = (-1.25, 0, 1.4)[i]
        sun = [shape("日轮", disk, x, 0, 3.1, 3.1)]
        if i == 2:
            sun.append(shape("月影", sky, x+.57, .4, 2.8, 2.8))
        else:
            for j in range(24):
                angle = j*tau/24
                ray = shape("日芒", disk, x+1.84*cos(angle), 1.84*sin(angle), .21, .028, "RECT")
                ray.rotation_euler.z = angle
                sun.append(ray)
        orb = bundle("天体", sun)
        y = [(-1.9, .57), (.57, .84), (.84, -.35)][i]
        keys(orb, 1, [(0, 1.8*y[0]), (59, 1.8*y[1])])
        depth = -4.
        if i < 2:
            for j in range(4):
                w = 1.32 - j*.18
                cx = (-3.6 if j%2 else 3.3)
                band = shape("云带", paper, cx, 1.4-.32*j, w, .039, "RECT")
                keys(band, 0, [(0, cx-.8), (59, cx+.44)])
        hills = []
        palette = (("ed8048", "d24b36", "8e3339", "452e42"),
                   ("28939a", "146777", "174159", ink),
                   ("326388", "214568", "162e4d", "091928"))[i]
        for j, color in enumerate(palette):
            cx = (-1 if j%2 else 1) * (2.4+j*.4)
            cy = -2.69-j*.31
            depth = -2. + 1.6*j
            hill = shape("山脊", color, cx, cy, 16, 4.72, "ELLIPSE")
            keys(hill, 0, [(0, cx+.64), (59, cx-.64)])
            hills.append(hill)
        bundle("远近山峦", hills)
        # Ordinary scene typography. No hidden follow-camera rig.
        depth = 3.5
        shape("章节名", paper, 0, -1.94, 1, .46, "TEXT", caption)
        shape("序号", paper, 0, -2.36, 1, .155, "TEXT", f"0{i+1}   /   03")
        shape("进度底线", paper, 0, -2.68, 9.36, .025, "RECT")
        pointer = shape("进度圆点", coral, -4.68, -2.68, .13, .13)
        keys(pointer, 0, [(0, -4.68+i*3.12), (59, -4.68+(i+1)*3.12)])
        p.layers.move(p.layers.find(camera_id), 0)
        sequences.navigate(s)
    engine.refresh(s)
    s.frame_set(48)
    model.select(s, sequences.shots(s)[0], sync=False)
    return s


def duet():
    """Two casts of one puppet, with different native NLA time curves."""
    from . import animation, instances

    s = engine.new_scene("同拍 · DUET", duration=120, fps=24)
    p = s.bae
    p.folded = "dock:library"
    ink, white, orange, blue, mint = "14263b", "fff3d6", "fb573f", "6674bd", "91dfc6"
    actors = []

    def part(title, x, y, w, h, color, form="ELLIPSE", parent=None, text=""):
        r = engine.create(s, form, title, color=rgb(color), size=(w, h), text=text,
                          align_camera=False, defer_refresh=True)
        obj = r.obj
        obj.parent = parent
        obj.location = (x, y, .02 if parent else -2)
        if parent:
            actors.append(r.name)
        if text:
            obj.data.size = h
            obj.data.space_character = 1.36
        return obj

    def swing(obj, angles):
        for i, angle in enumerate(angles):
            obj.rotation_euler.z = angle * tau / 360
            obj.keyframe_insert(data_path="rotation_euler", index=2, frame=i*15)

    part("底色", 0, 0, 12.5, 7.2, ink, "RECT")
    for side in (-1, 1):
        x = side * 2.38
        disk = part("舞台", x, .15, 4.24, 4.24, mint if side == -1 else "ffbd64")
        disk.location.z = -1.9
        part("标记", x, -2.32, 1, .22, white, "TEXT",
             text="01    /    PLAY" if side == -1 else "02    /    REWIND")
        for sign in (-1, 1):
            star = part("星光", x + sign*1.54, 1.77, .28, .28, white, "STAR")
            star.location.z = -1.8
            swing(star, [i * 20 for i in range(9)])
    body = engine.create(s, "NULL", "身体", defer_refresh=True).obj
    actors.append(body["bae_id"])
    body.location.y = -.18
    swing(body, [0, -11, 8, 4, -7, -10, 12, 0, 0])
    for side in (-1, 1):
        arm = part("手臂轴", .54*side, -.06, 1, 1, ink, "NULL", body)
        swing(arm, [side*a for a in ([14, 37, 132, 104, 130, 24, 32, 52, 14]
                                    if side == 1 else [18, 140, 82, 28, 40, 63, 152, 88, 18])])
        part("手臂", 0, -.41, .23, .87, ink, "RECT", arm)
        part("手套", 0, -.91, .49, .49, white, parent=arm)
        leg = part("腿", side*.31, -.87, .25, .53, ink, "RECT", body)
        part("靴子", side*.06, -.27, .58, .3, blue, parent=leg)
    part("外套", 0, -.2, 1.25, 1.26, orange, "RECT", body).location.z = .09
    part("徽章", .28, -.16, .27, .27, white, "STAR", body).location.z = .11
    head = part("头部", 0, .76, 2.05, 1.57, white, parent=body)
    head.location.z = .16
    swing(head, [0, 12, -12, -6, 7, 12, -9, 12, 0])
    part("面板", 0, -.045, 1.63, .94, ink, parent=head)
    for side in (-1, 1):
        eye = part("眼睛", .32*side, -.035, .15, .33, mint, parent=head)
        eye.location.z = .05
        for t, height in ((0,1), (22,1), (24,.1), (26,1), (92,1), (94,.1), (96,1)):
            eye.scale.y = height
            eye.keyframe_insert(data_path="scale", index=1, frame=t)
    part("天线", 0, .86, .065, .29, ink, "RECT", head)
    part("信号灯", 0, 1.05, .24, .24, orange, parent=head)
    model.select_ids(s, actors, sync=False)
    uid = sequences.nest(s, "木偶 · 动作源").name
    left = instances.duplicate(s, p.layers[uid]).name
    right = instances.duplicate(s, p.layers[uid]).name
    p.layers[uid].enabled = False
    for key, x, caption in ((left, -2.38, "左 · 原速"), (right, 2.38, "右 · 倒放与定格")):
        player = p.layers[key]
        player.label = caption
        player.obj.location.x = x
    player = p.layers[right]
    engine.remap(s, player)
    channel = animation.channels(player)["M"]
    for t, value in ((0, 105), (48, 9), (66, 9), (120, 105)):
        channel.set(0, value/24)
        channel.insert(t)
    engine.refresh(s)
    s.frame_set(20)
    model.select(s, player, sync=False)
    return s
