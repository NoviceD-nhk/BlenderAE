#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec "$root/tools/Start-BlenderAE.sh" "$@"
