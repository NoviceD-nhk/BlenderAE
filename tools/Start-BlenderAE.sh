#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

tools_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
root="$(dirname -- "$tools_dir")"
if [ "$#" -gt 1 ]; then
    printf '%s\n' '用法：Start-BlenderAE.sh [--blank | --demo | 工程.blend]' >&2
    exit 2
fi
case "${1:-}" in
    ""|--blank|--demo) ;;
    *.[bB][lL][eE][nN][dD])
        if [ ! -f "$1" ]; then
            printf '找不到工程：%s\n' "$1" >&2
            exit 2
        fi
        ;;
    *)
        printf '%s\n' '用法：Start-BlenderAE.sh [--blank | --demo | 工程.blend]' >&2
        exit 2
        ;;
esac

source "$tools_dir/Blender.sh"
blender="$(blender_ae_executable)"
export BLENDER_USER_CONFIG="$root/.local/config"
export PYTHONDONTWRITEBYTECODE=1
exec "$blender" --factory-startup --disable-autoexec --python-exit-code 1 --python "$tools_dir/launch.py" -- "$@"
