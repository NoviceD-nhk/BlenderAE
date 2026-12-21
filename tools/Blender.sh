#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Keep the version check in sync with the extension manifest.
blender_ae_executable() {
    local candidate version
    for candidate in "${BLENDER_AE_EXE:-}" \
        "/Applications/Blender 5.3.app" \
        "/Applications/Blender.app" \
        "$HOME/Applications/Blender 5.3.app" \
        "$HOME/Applications/Blender.app" \
        "$(command -v blender || true)"
    do
        # Shell completion can leave trailing slashes on a .app directory.
        while [[ "$candidate" == */ ]]; do
            candidate="${candidate%/}"
        done
        [ -n "$candidate" ] || continue
        if [[ "$candidate" == *.app ]]; then
            candidate="$candidate/Contents/MacOS/Blender"
        fi
        [ -f "$candidate" ] && [ -x "$candidate" ] || continue
        version=$("$candidate" --version 2>/dev/null) || continue
        if [[ "$version" == "Blender 5.3."* ]]; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done
    printf '%s\n' '未找到 Blender 5.3.x。请将 BLENDER_AE_EXE 指向 5.3 的 Blender.app 或其可执行文件。' >&2
    return 1
}
