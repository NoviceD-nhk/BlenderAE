#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

tools_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
root="$(dirname -- "$tools_dir")"
source "$tools_dir/Blender.sh"
blender="$(blender_ae_executable)"
source_dir="$root/blender_ae"
version="$(sed -nE 's/^version = "([0-9]+\.[0-9]+\.[0-9]+(\+[0-9]+)?)"$/\1/p' "$source_dir/blender_manifest.toml")"
if ! [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+(\+[0-9]+)?$ ]]; then
    printf '%s\n' '扩展清单需要一个三段版本号，可附加数字构建号。' >&2
    exit 1
fi
mkdir -p "$root/dist"
zip="$root/dist/blender_ae-${version/+/.}.zip"
"$blender" -b --factory-startup --command extension build --source-dir "$source_dir" --output-filepath "$zip"
"$blender" -b --factory-startup --command extension validate "$zip"
printf '已生成 %s\n' "$zip"
