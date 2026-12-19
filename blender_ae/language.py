# SPDX-License-Identifier: GPL-3.0-or-later
"""Chinese labels in our panels without changing the host's saved preferences."""

import gettext
from functools import lru_cache
from pathlib import Path

import bpy


@lru_cache(maxsize=1)
def _catalog():
    # Load Blender's own translations if this extension runs in a non-Chinese UI.
    for kind in ("LOCAL", "SYSTEM"):
        root = Path(bpy.utils.resource_path(kind))
        path = root / "datafiles" / "locale" / "zh_HANS" / "LC_MESSAGES" / "blender.mo"
        try:
            with path.open("rb") as fp:
                return gettext.GNUTranslations(fp)
        except OSError:
            continue
    return gettext.NullTranslations()


_NAMES = {"Cryptomatte": "加密遮罩", "ID": "标识符", "UV": "纹理坐标", "Alpha": "透明度"}


@lru_cache(maxsize=4096)
def label(name):
    if name in _NAMES:
        return _NAMES[name]
    if not name or any("\u4e00" <= c <= "\u9fff" for c in name):
        return name
    if bpy.context.preferences.view.language == "zh_HANS":
        translated = bpy.app.translations.pgettext_iface(name)
        if translated != name:
            return translated
    return _catalog().gettext(name)
