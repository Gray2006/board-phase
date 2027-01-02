"""Opt-in BoardPhase 2.2 software viewport. No registration on import."""

import logging
import struct
import subprocess
import sys
from math import cos, isfinite, radians, sin
from pathlib import Path

import numpy as np

BINARY = Path(sys.prefix) / (
    "Scripts/bp-raster.exe" if sys.platform == "win32" else "bin/bp-raster"
)
RECORD = np.dtype([("pts", "<f8", (3, 3)), ("rgba", "u1", 4)])


def packet(faces, colors, width, height, yaw, pitch, zoom):
    if any(type(i) is not int or not 1 <= i <= 896 for i in (width, height)):
        raise ValueError("viewport dimensions")
    if (
        not isinstance(faces, np.ndarray)
        or faces.dtype != np.float64
        or faces.ndim != 3
        or faces.shape[1:] != (3, 3)
        or len(faces) > 40000
        or not isinstance(colors, np.ndarray)
        or colors.dtype != np.uint8
        or colors.shape != (len(faces), 4)
    ):
        raise ValueError("mesh layout")
    if (
        not np.isfinite(faces).all()
        or np.any(np.abs(faces) > 2)
        or not all(isfinite(v) for v in (yaw, pitch, zoom))
        or not 0.3 <= zoom <= 8
    ):
        raise ValueError("mesh or camera range")

    # Keep the reference projection, lighting and depth-sort tie order in NumPy.
    cy, sy = cos(radians(yaw)), sin(radians(yaw))
    cp, sp = cos(radians(pitch)), sin(radians(pitch))
    rotation = np.array(
        [[cy, 0, -sy], [-sy * sp, cp, -cy * sp], [sy * cp, sp, cy * cp]]
    )
    pts = faces @ rotation.T
    normals = np.cross(pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 0])
    lengths = np.linalg.norm(normals, axis=1)
    shade = 0.55 + 0.45 * np.abs(normals @ np.array([0.25, 0.35, 0.90])) / np.maximum(
        lengths, 1e-12
    )
    rgb = np.clip(np.rint(colors[:, :3] * shade[:, None]), 0, 255).astype(np.uint8)
    pts[:, :, :2] *= min(width, height) * 0.42 * zoom
    pts[:, :, 0] += width / 2
    pts[:, :, 1] = height / 2 - pts[:, :, 1]
    alpha = colors[:, 3]
    opaque = np.flatnonzero(alpha == 255)
    blended = np.flatnonzero(alpha < 255)
    blended = blended[np.argsort(pts[blended, :, 2].mean(axis=1))]
    order = np.concatenate((opaque, blended))
    order = order[lengths[order] >= 1e-12]
    records = np.empty(len(order), dtype=RECORD)
    records["pts"] = pts[order]
    records["rgba"][:, :3] = rgb[order]
    records["rgba"][:, 3] = alpha[order]
    return (
        struct.pack("<4sIII", b"BPR1", width, height, len(records)) + records.tobytes()
    )


def native(faces, colors, width, height, yaw, pitch, zoom):
    data = packet(faces, colors, width, height, yaw, pitch, zoom)
    p = subprocess.run([BINARY], input=data, capture_output=True, timeout=3, check=True)
    if len(p.stdout) != 4 + 4 * width * height or p.stdout[:4] != b"RGBA":
        raise RuntimeError("bad frame")
    return np.frombuffer(p.stdout, np.uint8, offset=4).reshape(height, width, 4).copy()


def optional(reference, *, min_faces=1706):
    """Disable a broken worker for the lifetime of this panel."""
    disabled = False

    def render(*args, **kwargs):
        nonlocal disabled
        if disabled:
            return reference(*args, **kwargs)
        faces = args[0] if args else kwargs.get("faces")
        if isinstance(faces, np.ndarray) and faces.ndim and len(faces) < min_faces:
            return reference(*args, **kwargs)
        try:
            return native(*args, **kwargs)
        except (
            OSError,
            subprocess.SubprocessError,
            RuntimeError,
            TypeError,
            ValueError,
            OverflowError,
        ) as exc:
            if isinstance(exc, (OSError, subprocess.SubprocessError, RuntimeError)):
                disabled = True
            logging.getLogger(__name__).warning(
                "Python fallback: %s", type(exc).__name__
            )
            return reference(*args, **kwargs)

    return render
