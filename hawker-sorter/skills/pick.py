"""Fast single-job top-down pick skill with safety & reachability checks."""

from __future__ import annotations

from typing import Any

from .arm import ArmClient, SkillResult, top_down_orientation, validate_pose_safety
from .scene_map import DEFAULT_HOVER_Z_MM, SceneMap

# Default grasp height above the table (mm) by item category
GRASP_Z_BY_LABEL: dict[str, float] = {
    "tissue": 10.0,
    "food rubbish": 12.0,
    "spoon": 10.0,
    "fork": 10.0,
    "chopsticks": 10.0,
    "plate": 16.0,
    "bowl": 28.0,
    "cup": 45.0,
    "food container": 25.0,
}


def pick(
    arm: ArmClient,
    scene_map: SceneMap,
    target: dict[str, Any],
    label: str = "item",
    grasp_z_mm: float | None = None,
    hover_z_mm: float = DEFAULT_HOVER_Z_MM,
    frame_size: tuple[int, int] | None = None,
    dry_run: bool = False,
) -> SkillResult:
    try:
        x, y = scene_map.resolve_target_xy(target, frame_size=frame_size)
    except Exception as err:
        return SkillResult(False, "bad_target", f"Invalid pick target: {err}")

    z_grasp = grasp_z_mm if grasp_z_mm is not None else GRASP_Z_BY_LABEL.get(label.lower(), 15.0)
    hover_pos = [x, y, hover_z_mm]
    grasp_pos = [x, y, z_grasp]

    for pos in (hover_pos, grasp_pos):
        ok, reason = validate_pose_safety(pos, max_reach_mm=scene_map.max_reach_mm)
        if not ok:
            return SkillResult(False, "unreachable", f"Safety check failed for {label}: {reason}")

    orient = top_down_orientation(x, y)
    hover_pose = {"position_mm": hover_pos, "orientation": orient}
    grasp_pose = {"position_mm": grasp_pos, "orientation": orient}

    ok_flags = arm.preview_poses([hover_pose, grasp_pose])
    if not all(ok_flags):
        return SkillResult(
            False,
            "unreachable",
            f"Pose preview rejected for {label} at {[x, y, z_grasp]} mm (flags={ok_flags}).",
            data={"target_mm": grasp_pos},
        )

    steps = [
        {"arms": {arm.arm_name: {"goal": hover_pose, "gripper_opening": 1.0}}},
        {"arms": {arm.arm_name: {"goal": grasp_pose}}},
        {"arms": {arm.arm_name: {"gripper_opening": 0.0}}},
        {"arms": {arm.arm_name: {"goal": hover_pose}}},
    ]

    if dry_run:
        return SkillResult(
            True,
            "dry_run",
            f"[dry-run] Would pick {label} at {[x, y, z_grasp]} mm.",
            holding=label,
            data={"target_mm": grasp_pos, "steps": steps},
        )

    try:
        arm.run_job(steps, purpose=f"Pick {label} at [{x:.0f},{y:.0f},{z_grasp:.0f}]mm")
    except Exception as err:
        return SkillResult(False, "error", f"Pick job failed for {label}: {err}")

    st = arm.state()
    opening = float(st.get("gripper_opening", 0.0))
    if opening < 0.01:
        arm.holding = None
        return SkillResult(
            False,
            "grasp_failed",
            f"Gripper closed completely ({opening:.3f}) on {label} at {[x, y, z_grasp]} mm — likely missed.",
            holding=None,
            data={"target_mm": grasp_pos, "gripper_opening": opening},
        )

    arm.holding = label
    return SkillResult(
        True,
        "ok",
        f"Picked {label} at {[x, y, z_grasp]} mm (gripper={opening:.2f}).",
        holding=label,
        data={"target_mm": grasp_pos, "gripper_opening": opening},
    )
