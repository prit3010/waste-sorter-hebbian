"""Fast single-job place-in-bin skill with safety & reachability checks."""

from __future__ import annotations

from .arm import ArmClient, SkillResult, top_down_orientation, validate_pose_safety
from .scene_map import DEFAULT_HOVER_Z_MM, SceneMap


def place(
    arm: ArmClient,
    scene_map: SceneMap,
    bin_name: str,
    hover_z_mm: float = DEFAULT_HOVER_Z_MM,
    dry_run: bool = False,
) -> SkillResult:
    bin_pos = scene_map.bin_position_mm(bin_name)
    if bin_pos is None:
        return SkillResult(
            False,
            "unknown_bin",
            f"Bin {bin_name!r} is not calibrated in bins.json or roi.json. "
            f"Known bins: {sorted(scene_map.bins.keys())}",
            holding=arm.holding,
        )

    bx, by, bz = bin_pos
    hover_pos = [bx, by, max(hover_z_mm, bz)]
    release_pos = [bx, by, bz]

    for pos in (hover_pos, release_pos):
        ok, reason = validate_pose_safety(pos, max_reach_mm=scene_map.max_reach_mm)
        if not ok:
            return SkillResult(
                False,
                "unreachable",
                f"Safety check failed for bin {bin_name!r}: {reason}",
                holding=arm.holding,
            )

    orient = top_down_orientation(bx, by)
    hover_pose = {"position_mm": hover_pos, "orientation": orient}
    release_pose = {"position_mm": release_pos, "orientation": orient}

    ok_flags = arm.preview_poses([hover_pose, release_pose])
    if not all(ok_flags):
        return SkillResult(
            False,
            "unreachable",
            f"Pose preview rejected for bin {bin_name!r} at {release_pos} mm.",
            holding=arm.holding,
        )

    steps = [
        {"arms": {arm.arm_name: {"goal": hover_pose}}},
        {"arms": {arm.arm_name: {"goal": release_pose}}},
        {"arms": {arm.arm_name: {"gripper_opening": 1.0}}},
        {"arms": {arm.arm_name: {"goal": hover_pose}}},
    ]

    item_label = arm.holding or "item"
    if dry_run:
        return SkillResult(
            True,
            "dry_run",
            f"[dry-run] Would place {item_label} into {bin_name!r} at {release_pos} mm.",
            holding=None,
            data={"bin": bin_name, "release_mm": release_pos, "steps": steps},
        )

    try:
        arm.run_job(steps, purpose=f"Place {item_label} in {bin_name}")
    except Exception as err:
        return SkillResult(False, "error", f"Place job failed for {bin_name!r}: {err}", holding=arm.holding)

    arm.holding = None
    return SkillResult(
        True,
        "ok",
        f"Placed {item_label} into {bin_name!r} at {release_pos} mm.",
        holding=None,
        data={"bin": bin_name, "release_mm": release_pos},
    )
