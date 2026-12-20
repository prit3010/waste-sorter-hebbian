"""RUA CLI arm interface with safety guards, batched jobs, and mock mode."""

from __future__ import annotations

import json
import math
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .scene_map import DEFAULT_MAX_REACH_MM, DEFAULT_MIN_Z_MM


@dataclass
class SkillResult:
    success: bool
    code: str
    message: str
    holding: str | None = None
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "code": self.code,
            "message": self.message,
            "holding": self.holding,
            "data": self.data,
        }


def top_down_orientation(x: float, y: float, yaw_offset_deg: float = 0.0) -> dict[str, Any]:
    bearing = math.degrees(math.atan2(y, x))
    return {
        "approach": "down",
        "jaw_yaw_degrees": round((90.0 + bearing + yaw_offset_deg) % 360.0, 1),
    }


def validate_pose_safety(
    pos_mm: list[float],
    max_reach_mm: float = DEFAULT_MAX_REACH_MM,
    min_z_mm: float = DEFAULT_MIN_Z_MM,
) -> tuple[bool, str]:
    x, y, z = float(pos_mm[0]), float(pos_mm[1]), float(pos_mm[2])
    if z < min_z_mm:
        return False, f"Z={z:.1f} mm is below safety floor ({min_z_mm:.1f} mm)"
    reach = math.hypot(x, y)
    if reach > max_reach_mm:
        return False, f"Horizontal reach {reach:.1f} mm exceeds limit ({max_reach_mm:.1f} mm)"
    return True, "ok"


class ArmClient:
    """Real RUA CLI controller wrapper."""

    def __init__(self, arm_name: str = "host10-robot2-arm1") -> None:
        self.arm_name = arm_name
        self.holding: str | None = None
        self._rua_bin = "/home/quan/.local/bin/rua"
        if not Path(self._rua_bin).exists():
            self._rua_bin = "rua"

    def _run(self, *args: str, stdin: str | None = None) -> Any:
        res = subprocess.run(
            [self._rua_bin, *args], input=stdin, capture_output=True, text=True
        )
        if res.returncode != 0:
            raise RuntimeError(f"rua {' '.join(args)} failed: {res.stderr.strip()}")
        return json.loads(res.stdout) if res.stdout.strip() else {}

    def connect(self) -> None:
        self._run("connect")

    def disconnect(self) -> None:
        self._run("disconnect")

    def enable(self) -> None:
        self._run("enable", self.arm_name)

    def disable(self) -> None:
        self._run("disable", self.arm_name)

    def stop(self) -> None:
        self._run("stop", self.arm_name)

    def state(self) -> dict[str, Any]:
        data = self._run("state")
        for arm in data.get("arms", []):
            if arm.get("arm") == self.arm_name:
                return arm
        return data["arms"][0]

    def preview_poses(self, poses: list[dict[str, Any]]) -> list[bool]:
        req = json.dumps({"arm": self.arm_name, "poses": [{"pose": p} for p in poses]})
        results = self._run("preview-pose", "-", stdin=req).get("results", [])
        ok_flags = []
        for r in results:
            outcome = r.get("answer", {}).get("projection", {}).get("outcome", {})
            ok_flags.append(bool(outcome.get("within_tolerance")))
        return ok_flags

    def run_job(self, steps: list[dict[str, Any]], purpose: str) -> dict[str, Any]:
        req = json.dumps({"steps": steps})
        return self._run("job", "run", "-", "--purpose", purpose, stdin=req)

    def rehome(self, home_file: Path | None = None) -> dict[str, Any]:
        path = home_file or (Path(__file__).resolve().parent.parent / "home.json")
        if path.exists():
            data = json.loads(path.read_text())
            joints = data.get("joints_degrees")
            if isinstance(joints, list) and len(joints) >= 5:
                return self.run_job(
                    [
                        {
                            "arms": {
                                self.arm_name: {
                                    "goal": {"joints_degrees": joints},
                                    "gripper_opening": float(data.get("gripper_opening", 0.0)),
                                }
                            }
                        }
                    ],
                    purpose="Move to custom home position",
                )
        return self.run_job(
            [{"arms": {self.arm_name: {"kind": "rehome"}}}],
            purpose="Rehome arm",
        )


class MockArm(ArmClient):
    """Offline mock arm for fast unit tests and dry runs without hardware."""

    def __init__(self, arm_name: str = "mock-arm") -> None:
        super().__init__(arm_name=arm_name)
        self.position_mm: list[float] = [150.0, 0.0, 75.0]
        self.gripper_opening: float = 1.0
        self.jobs_run: list[dict[str, Any]] = []
        self.stopped = False

    def connect(self) -> None:
        pass

    def disconnect(self) -> None:
        pass

    def enable(self) -> None:
        pass

    def disable(self) -> None:
        pass

    def stop(self) -> None:
        self.stopped = True

    def state(self) -> dict[str, Any]:
        return {
            "arm": self.arm_name,
            "mode": "holding",
            "gripper_opening": self.gripper_opening,
            "tool": {"position_mm": list(self.position_mm)},
        }

    def preview_poses(self, poses: list[dict[str, Any]]) -> list[bool]:
        flags = []
        for pose in poses:
            ok, _ = validate_pose_safety(pose["position_mm"])
            flags.append(ok)
        return flags

    def run_job(self, steps: list[dict[str, Any]], purpose: str) -> dict[str, Any]:
        self.jobs_run.append({"purpose": purpose, "steps": steps})
        for step in steps:
            action = step.get("arms", {}).get(self.arm_name, {})
            if "goal" in action and "position_mm" in action["goal"]:
                self.position_mm = list(action["goal"]["position_mm"])
            if "gripper_opening" in action:
                # Simulate holding an object (partial closure ~0.25) when closing
                val = float(action["gripper_opening"])
                self.gripper_opening = 0.25 if val == 0.0 else val
            if action.get("kind") == "rehome":
                self.position_mm = [150.0, 0.0, 75.0]
        return {"status": "completed", "purpose": purpose}
