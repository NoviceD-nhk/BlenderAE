# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the advertised MCP command as an independent client, without bpy."""

import base64
import json
import subprocess
import sys
from pathlib import Path

config = json.loads(sys.argv[1])["mcpServers"]["blender_ae"]
server = subprocess.Popen([config["command"], *config["args"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
seq = 0


def rpc(method, params=None, notify=False):
    global seq
    seq += 1
    request = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if not notify:
        request["id"] = seq
    server.stdin.write((json.dumps(request) + "\n").encode())
    server.stdin.flush()
    if not notify:
        response = json.loads(server.stdout.readline())
        assert response["id"] == seq and "error" not in response, response
        return response["result"]


def tool(method, fail=False, **args):
    result = rpc("tools/call", {"name": "bae_" + method, "arguments": args})
    assert bool(result.get("isError")) == fail, result
    return None if fail else json.loads(result["content"][0]["text"])


try:
    init = rpc(
        "initialize",
        {"protocolVersion": "2025-11-25", "clientInfo": {"name": "test", "version": "1"}, "capabilities": {}},
    )
    assert "自制效果" in init["instructions"] and init["capabilities"] == {"tools": {}}
    rpc("notifications/initialized", notify=True)
    assert "bae_custom_effect" in {t["name"] for t in rpc("tools/list")["tools"]}
    assert rpc("ping") == {}
    tool("python", fail=True)
    scope = tool("project")["composition"]
    shot = tool("create_composition", composition=scope, name="产品展示", duration=72)
    assert shot["composition"] != scope and tool("project")["composition"] == shot["composition"]
    scope = shot["composition"]
    tool("create_layer", composition=scope + "-wrong", name="错误目标", form="SOLID", fail=True)
    layer = tool("create_layer", composition=scope, form="SPHERE", name="产品主球")["id"]
    target = {"composition": scope, "layer": layer}
    spec = json.loads(
        (Path(__file__).resolve().parents[1] / "examples/双色印刷.json").read_text(encoding="utf8")
    )
    tool("nodes", type="ShaderNodeScript", fail=True, **target)
    assert tool("custom_effect", validate_only=True, **target, **spec)["valid"]
    assert tool("layer", **target)["effects"] == []
    item = tool("custom_effect", **target, **spec)
    control = item["controls"][-1]
    assert control["name"] == "着色强度"
    assert not tool("audit", composition=scope)["issues"]
    tool("set_property", **target, tag=control["tag"], value=0.32)
    assert abs(tool("effect", **target, effect=item["id"])["controls"][-1]["value"] - 0.32) < 1e-5
    photo = rpc("tools/call", {"name": "bae_preview", "arguments": {"composition": scope}})["content"][0]
    assert photo["type"] == "image" and base64.b64decode(photo["data"]).startswith(b"\x89PNG"), photo.get(
        "text"
    )
    print("CLIENT PASS", flush=True)
finally:
    server.stdin.close()
    server.wait(timeout=5)
