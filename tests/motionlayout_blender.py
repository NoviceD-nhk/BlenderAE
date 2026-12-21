# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise animation-control dock maximize/restore via real Blender events."""
import os
import runpy
import sys
import traceback
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
runpy.run_path(str(ROOT / "tools/launch.py"))
from blender_ae import motion, paint, workspace
from ui_events import gesture, press, wait_hit

C = bpy.context


def layout():
    return sorted((a.x, a.y, a.width, a.height, a.type, workspace.role(a)) for a in C.screen.areas)


def run():
    for _ in range(180):
        if workspace._ready and workspace.here(C):
            break
        yield 0.13
    assert workspace._ready and workspace.here(C), paint.errors
    initial = layout()
    assert any(a[-1] == "MOTION" for a in initial), initial
    assert not C.screen.show_fullscreen
    yield 0.5

    def click(*cmd):
        xy = yield from wait_hit(cmd, "MOTION")
        yield from gesture(xy)
        yield 0.2

    def assert_expanded():
        assert C.screen.show_fullscreen, C.screen.name
        motion_area = next(a for a in C.screen.areas if workspace.role(a) == "MOTION")
        with C.temp_override(area=motion_area, region=workspace.region(motion_area)):
            assert motion.is_expanded(C)
        assert not paint.errors, paint.errors

    for page in ("HOME", "TOOLS", "COLOR"):
        yield from click("motion_panel")
        assert_expanded()
        yield from click("motion_page", page)
        assert C.scene.bae.motion_page == page
        # A user need not find the overflow menu or a native toggle shortcut.
        yield from click("motion_panel")
        assert not C.screen.show_fullscreen and layout() == initial, (C.screen.show_fullscreen, layout(), initial)
        print("restored", page, flush=True)
    # Recover even when entering the old hide-panels mode before this change.
    original_toggle = motion.toggle
    def traced_toggle(ctx):
        print("toggle before", ctx.screen.show_fullscreen, workspace.role(ctx.area), ctx.area.spaces.active.show_gizmo_navigate, flush=True)
        original_toggle(ctx)
        print("toggle after", ctx.screen.show_fullscreen, flush=True)
    motion.toggle = traced_toggle
    area = next(a for a in C.screen.areas if workspace.role(a) == "MOTION")
    with C.temp_override(area=area, region=workspace.region(area)):
        assert bpy.ops.screen.screen_full_area(use_hide_panels=True) == {"FINISHED"}
    yield 0.4
    print("legacy fullscreen roles", [(a.type, workspace.role(a), a.spaces.active.show_repeat, a.spaces.active.use_image_pin, a.spaces.active.show_gizmo_navigate) for a in C.screen.areas if a.type == "IMAGE_EDITOR"], flush=True)
    assert_expanded()
    yield from click("motion_panel")
    assert not C.screen.show_fullscreen and layout() == initial, (C.screen.show_fullscreen, layout(), initial)
    print("restored legacy fullscreen", flush=True)
    yield from click("motion_panel")
    assert_expanded()
    xy = yield from wait_hit(("motion_panel",), "MOTION")
    yield from press("ESC", xy)
    yield 0.2
    assert not C.screen.show_fullscreen and layout() == initial, (C.screen.show_fullscreen, layout(), initial)
    print("restored Esc", flush=True)
    assert not paint.errors, paint.errors
    print("MOTIONLAYOUT PASS", flush=True)


steps = run()


def step():
    try:
        return next(steps)
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(step, first_interval=0.3, persistent=True)
