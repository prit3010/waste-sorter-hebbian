"""Scene camera -> robot table coordinates (homography + bins + zones)."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np

DEFAULT_MAX_REACH_MM = 270.0
DEFAULT_MIN_Z_MM = 5.0
DEFAULT_HOVER_Z_MM = 75.0


class SceneMap:
    def __init__(
        self,
        H: np.ndarray | None = None,
        frame_size: tuple[int, int] | None = None,
        bins: dict[str, list[float]] | None = None,
        zones: dict[str, list[float]] | None = None,
        arm_name: str = "host10-robot2-arm1",
        max_reach_mm: float = DEFAULT_MAX_REACH_MM,
    ) -> None:
        self.H = H
        self.frame_size = frame_size
        self.bins: dict[str, list[float]] = bins or {}
        self.zones: dict[str, list[float]] = zones or {}
        self.arm_name = arm_name
        self.max_reach_mm = max_reach_mm

    @classmethod
    def load(cls, base_dir: Path) -> "SceneMap":
        H: np.ndarray | None = None
        frame_size: tuple[int, int] | None = None
        arm_name = "host10-robot2-arm1"
        bins: dict[str, list[float]] = {}
        zones: dict[str, list[float]] = {}

        h_path = base_dir / "homography.json"
        if h_path.exists():
            hdata = json.loads(h_path.read_text())
            H = np.array(hdata["H"], dtype=np.float64)
            fs = hdata.get("frame_size")
            if isinstance(fs, list) and len(fs) == 2:
                frame_size = (int(fs[0]), int(fs[1]))
            arm_name = str(hdata.get("arm", arm_name))

        b_path = base_dir / "bins.json"
        if b_path.exists():
            bdata = json.loads(b_path.read_text())
            arm_name = str(bdata.get("arm", arm_name))
            for bname, binfo in (bdata.get("bins") or {}).items():
                pos = binfo.get("position_mm") if isinstance(binfo, dict) else binfo
                if isinstance(pos, list) and len(pos) == 3:
                    bins[str(bname)] = [float(v) for v in pos]

        # Fallback: also read spots.json from sorter.py if bins.json is missing entries
        s_path = base_dir / "spots.json"
        if s_path.exists():
            sdata = json.loads(s_path.read_text())
            for bname in ("trash", "cutlery", "dishes", "cups", "bowls", "plates"):
                if bname not in bins and isinstance(sdata.get(bname), list) and len(sdata[bname]) == 3:
                    bins[bname] = [float(v) for v in sdata[bname]]

        r_path = base_dir / "roi.json"
        if r_path.exists():
            rdata = json.loads(r_path.read_text())
            for zname, zb in (rdata.get("zones") or {}).items():
                if isinstance(zb, list) and len(zb) == 4:
                    if all(isinstance(v, (int, float)) for v in zb):
                        zones[str(zname)] = [float(v) for v in zb]
                    elif all(isinstance(pt, list) and len(pt) == 2 for pt in zb):
                        xs = [float(pt[0]) for pt in zb]
                        ys = [float(pt[1]) for pt in zb]
                        zones[str(zname)] = [min(ys), min(xs), max(ys), max(xs)]

        return cls(H=H, frame_size=frame_size, bins=bins, zones=zones, arm_name=arm_name)

    def pixel_to_world_mm(
        self, u: float, v: float, source_frame_size: tuple[int, int] | None = None
    ) -> list[float]:
        if self.H is None:
            raise ValueError("No homography.json loaded; run `calibrate_tray.py record-tray` first.")
        pu, pv = float(u), float(v)
        if (
            source_frame_size is not None
            and self.frame_size is not None
            and source_frame_size[0] > 0
            and source_frame_size[1] > 0
        ):
            pu = pu * (self.frame_size[0] / source_frame_size[0])
            pv = pv * (self.frame_size[1] / source_frame_size[1])
        pt = np.array([[[pu, pv]]], dtype=np.float64)
        world = cv2.perspectiveTransform(pt, self.H)[0][0]
        return [round(float(world[0]), 1), round(float(world[1]), 1)]

    def box_to_world_mm(
        self, box_2d: list[float], frame_size: tuple[int, int] | None = None
    ) -> list[float]:
        # Always project normalized 0..1000 coords using the calibration frame_size!
        fs = self.frame_size or frame_size
        if fs is None:
            raise ValueError("Unknown frame_size for box_2d projection.")
        ymin, xmin, ymax, xmax = [float(v) for v in box_2d]
        u = ((xmin + xmax) / 2000.0) * fs[0]
        v = ((ymin + ymax) / 2000.0) * fs[1]
        return self.pixel_to_world_mm(u, v)

    def resolve_target_xy(
        self, target: dict[str, Any], frame_size: tuple[int, int] | None = None
    ) -> list[float]:
        if "table_mm" in target:
            xy = target["table_mm"]
            return [round(float(xy[0]), 1), round(float(xy[1]), 1)]
        if "world_xy_mm" in target:
            xy = target["world_xy_mm"]
            return [round(float(xy[0]), 1), round(float(xy[1]), 1)]
        if "pixel" in target:
            u, v = target["pixel"]
            return self.pixel_to_world_mm(float(u), float(v))
        if "box_2d" in target:
            return self.box_to_world_mm(target["box_2d"], frame_size=frame_size)
        raise ValueError(f"Unsupported target format: {target!r}")

    def bin_position_mm(self, bin_name: str, default_release_z: float = 55.0) -> list[float] | None:
        if bin_name in self.bins:
            return list(self.bins[bin_name])
        # Fallback: project center of drawn zone if homography exists
        if bin_name in self.zones and self.H is not None and self.frame_size is not None:
            xy = self.box_to_world_mm(self.zones[bin_name], self.frame_size)
            return [xy[0], xy[1], default_release_z]
        return None

    def is_within_reach(self, x: float, y: float) -> bool:
        return math.hypot(x, y) <= self.max_reach_mm
