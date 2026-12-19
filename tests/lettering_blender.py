"""Compare generated glyph meshes with the expected typeset strings, then render."""

import os
import sys
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import catalog, engine, lettering, materials, warp
from blender_ae.timing import Span

WORK = Path(os.environ.get("BAE_TEST_DIR", ROOT / ".work"))
ba.register()
s = engine.new_scene(width=360, height=180, duration=360)
c = bpy.context
c.window.scene = s
s.eevee.taa_render_samples = 4
s.render.filepath = str(WORK / "letters.png")
s.render.dither_intensity = 0


def mesh(frame):
    s.frame_set(frame)
    ev = r.obj.evaluated_get(c.evaluated_depsgraph_get())
    data = ev.to_mesh()
    assert data and len(data.vertices)
    verts = np.array([v.co[:] for v in data.vertices])
    ev.to_mesh_clear()
    return verts


def expect(frame, text):
    node = m.node_group.nodes["BA.Letters"]
    inp = node.inputs["String"]
    live = inp.links[0]
    origin = live.from_socket
    actual = mesh(frame)
    m.node_group.links.remove(live)
    inp.default_value = text
    expected = mesh(frame)
    m.node_group.links.new(origin, inp)
    # Rewiring the modifier rebuilds its property storage in Blender 5.3.
    fields.update({ch.label: ch for _, ch in materials.mod_controls(m)})
    assert actual.shape == expected.shape and np.allclose(actual, expected, atol=0.0001), (
        code,
        frame,
        text,
        actual.shape,
        expected.shape,
    )


def render(frame):
    s.frame_set(frame)
    bpy.ops.render.render(write_still=True)
    pic = bpy.data.images.load(s.render.filepath, check_existing=False)
    data = np.array(pic.pixels[:]).reshape(180, 360, 4)
    bpy.data.images.remove(pic)
    return data


for code in [*catalog.LETTER_FX, *sorted(catalog.LETTER_PRESETS)]:
    print("TEST", code, flush=True)
    r = engine.create(
        s, "TEXT" if code.startswith("P") else "SOLID", "字幕", text="A and B", color=(0.25, 0.7, 0.83, 1)
    )
    s.frame_set(0)
    m = catalog.apply(s, r, code)
    t = m.node_group
    assert all(ln.is_valid for ln in t.links), code
    fields = {ch.label: ch for _, ch in materials.mod_controls(m)}
    assert lettering.CLOCK not in fields
    if code == "E18.01":
        fields["在原始图像上合成"].set(0, 0)
        expect(0, "00:00:00:00")
        expect(45, "00:00:01:15")
        engine.change_span(s, r, Span.read(r).shift(10))
        expect(45, "00:00:01:05")
        fields["时间源"].set(0, 2)
        expect(45, "00:00:01:15")
        fields["时间源"].set(0, 3)
        fields["开始帧"].set(0, 1800)
        fields["丢帧"].set(0, 1)
        expect(10, "00:01:00;02")
        fields["显示格式"].set(0, 3)
        expect(10, "112+08")
        fields["显示格式"].set(0, 4)
        expect(10, "45+00")
        fields["显示格式"].set(0, 2)
        expect(10, "1800")
        a = render(10)
        assert a[:, :, 3].sum() > 200
        assert np.max(a[:, :, :3]) > 0.85
    elif code == "E18.00":

        def set_number(value):
            fields["数值 / 位移 / 随机最大"].set(0, value)

        set_number(23)
        expect(20, "23")
        fields["类型"].set(0, 2)
        expect(20, "0023")
        fields["类型"].set(0, 7)
        set_number(0)
        expect(0, "1995-01-01")
        set_number(1885)
        expect(0, "2000-02-29")
        fields["类型"].set(0, 10)
        set_number(1)
        expect(0, "00010000")
        for i in range(1, 11):
            fields["类型"].set(0, i)
            assert len(mesh(14))
    elif code == "E14.01":
        font = t.nodes["BA.Letters"].inputs["Font"].default_value.name
        assert bpy.ops.bae.lettering(uid=r.name, modifier=m.name, font=font, body="文字动画") == {
            "FINISHED"
        }
        a = render(0)
        fields["显示选项"].set(0, 2)
        b = render(0)
        assert a[:, :, 3].sum() > 100 and b[:, :, 3].sum() > 15
        assert not np.array_equal(a, b)
    elif code == "E14.06":
        assert len(list(warp.points(m))) == 4
        a = mesh(0)
        fields["切点 1"].set(1, 2.65)
        assert np.max(abs(mesh(0) - a)) > 0.25
        fields["路径形状"].set(0, 2)
        assert len(list(warp.points(m))) == 2
        fields["路径形状"].set(0, 3)
        assert len(list(warp.curves(m))) == 4
        assert render(0)[:, :, 3].sum() > 40
    elif code in {"P20.01", "P20.03"}:
        expect(169, "00:00:05:19")
    elif code == "P20.04":
        expect(46, "46")
    elif code == "P20.00":
        expect(0, "一")
        expect(14, "三")
        expect(60, "一")
    elif code == "P20.02":
        a = render(0)
        assert np.count_nonzero(a[:, :, 0] > a[:, :, 2] + 0.1) > 10
        t["bae_dictionary"] = "not、matching"
        lettering.populate(t)
        assert not np.array_equal(a, render(0))
    elif code == "P20.07":
        a = render(0)
        fields["显示方框"].set(0, 0)
        assert a[:, :, 3].sum() > render(0)[:, :, 3].sum()
    elif code.startswith("P32."):
        assert fields["数值"].times()[0] == 0
        sample = {"P32.00": "5", "P32.01": "$500.00", "P32.02": "50%", "P32.03": "00:00:05"}
        expect(150 if code in {"P32.00", "P32.03"} else 30, sample[code])
    engine.delete(s, r)
print("LETTERING PASS", flush=True)
ba.unregister()
