# SPDX-License-Identifier: GPL-3.0-or-later
"""A real stdio client edits the open Blender AE window. Undo must restore its last edit."""

import json
import os
import runpy
import subprocess
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, press, wait_hit

from blender_ae import agent_bridge, agent_mcp, materials, model, paint, workspace

C = bpy.context


def run():
    for _ in range(200):
        if workspace._ready:
            break
        yield 0.1
    assert workspace._ready and not paint.errors
    yield 0.6
    assert not agent_bridge.active()
    agent_mcp.ROOT = WORK / "sessions"
    assert bpy.ops.bae.agent_toggle() == {"FINISHED"}
    session = agent_bridge._folder
    config = agent_bridge.config(False)
    command = json.loads(config)["mcpServers"]["blender_ae"]["command"]
    bpy.ops.ed.undo_push(message="接入 AI 前")
    with (WORK / "client.log").open("wb") as log:
        client = subprocess.Popen(
            [command, "-B", str(root / "tests/agent_client.py"), config],
            env={**os.environ, "BAE_AGENT_HOME": str(agent_mcp.ROOT), "PYTHONUTF8": "1"},
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        for _ in range(550):
            if client.poll() is not None:
                break
            yield 0.10
        if client.poll() is None:
            client.kill()
            client.wait()
    details = (WORK / "client.log").read_text(encoding="utf8")
    assert client.returncode == 0 and "CLIENT PASS" in details, details
    yield 0.55
    uid = model.active(C.scene).name

    def amount():
        (n,) = materials.effects(C.scene.bae.layers[uid].obj)
        return n.inputs["着色强度"].default_value

    assert abs(amount() - 0.32) < 0.0001
    bpy.ops.screen.screenshot(filepath=str(WORK / "agent.png"))
    point = yield from wait_hit(("bar", uid))
    yield from press("Z", point, ctrl=True)
    yield 0.55
    assert abs(amount() - 0.85) < 0.0001, amount()
    assert agent_bridge.active()
    assert bpy.ops.bae.dialog("INVOKE_DEFAULT", kind="help") == {"RUNNING_MODAL"}
    yield 0.35
    bpy.ops.screen.screenshot(filepath=str(WORK / "agent-help.png"))
    yield from press("ESC", point)
    assert bpy.ops.bae.agent_toggle() == {"FINISHED"} and not session.exists()
    assert not agent_bridge.active() and not paint.errors, paint.errors
    assert not bpy.app.timers.is_registered(agent_bridge.poll_requests)
    print("AGENTUI PASS", flush=True)


steps = run()


def step():
    try:
        return next(steps)
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
    agent_bridge.stop()
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(step, first_interval=0.3)
