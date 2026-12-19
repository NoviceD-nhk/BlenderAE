"""Small EXR file with known auxiliary passes, depth and ranked mattes."""

import numpy as np
import OpenImageIO as oi


def fixture(folder):
    path = str(folder / "测试通道.exr")
    h, w = 80, 128
    names = [
        "R",
        "G",
        "B",
        "A",
        "Z",
        "ViewLayer.IndexOB.X",
        "ViewLayer.IndexMA.X",
        "ViewLayer.Normal.X",
        "ViewLayer.Normal.Y",
        "ViewLayer.Normal.Z",
        *["ViewLayer.CryptoObject0" + str(i) + "." + k for i in range(2) for k in "rgba"],
    ]
    spec = oi.ImageSpec(w, h, len(names), oi.FLOAT)
    spec.channelnames = names
    spec.attribute("cryptomatte/ab12345/name", "ViewLayer.CryptoObject")
    spec.attribute(
        "cryptomatte/ab12345/manifest", '{"Box":"3f800000","Sphere":"40000000","Other":"40400000"}'
    )
    spec.alpha_channel = 3
    spec.z_channel = 4
    out = oi.ImageOutput.create(path)
    assert out.open(path, spec)
    y, x = np.mgrid[:h, :w]
    rgba = np.ones((h, w, len(names)), np.float32)
    left = x < 64
    rgba[..., 0] = 0.2
    rgba[..., 1] = np.where(y < h // 2, 0.8, 0.3)
    rgba[..., 2] = x // 3 % 2
    rgba[..., 4] = np.where(left, 2, 12)
    rgba[..., 5] = np.where(left, 8, 17)
    rgba[..., 6] = 42
    rgba[..., 7:10] = [1.0, 0.3, 0.25]
    rgba[..., 10] = np.where(left, 1, 2)
    rgba[..., 11] = 1.0
    rgba[..., 12:18] = 0
    rgba[30:50, 90:110, 10:16] = [2.0, 0.5, 3.0, 0.2, 1.0, 0.3]
    assert out.write_image(rgba)
    out.close()
    return path
