#!/usr/bin/env python3
"""Verify homography.json by moving the closed gripper to calibrated tray points.

Projects each point from image coordinates -> world_xy_mm through `homography.json`
(using the exact same SceneMap math as pick/tracker), checks reachability with
`preview-pose`, and steps through each reachable point after you press Enter.

Usage:
  # Preview which corners & inset test points are reachable (no motion):
  uv run python verify_calibration.py --dry-run

  # Move to the 4 tray corners (skips any corner beyond top-down reach):
  uv run python verify_calibration.py

  # Also include 4 inset points inside the tray + tray center (guaranteed reachable):
  uv run python verify_calibration.py --with-inner
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from skills.arm import ArmClient, top_down_orientation, validate_pose_safety
from skills.scene_map import SceneMap

HERE = Path(__file__).resolve().parent
HOMOGRAPHY_FILE = HERE / "homography.json"


def build_test_points(hdata: dict, with_inner: bool) -> list[tuple[str, list[float]]]:
    """Return [(name, [u_px, v_px])] in homography calibration pixel space."""
    corners = hdata.get("corners", {})
    pts: list[tuple[str, list[float]]] = []
    px_list: list[list[float]] = []

    for name, info in corners.items():
        px = [float(info["image_px"][0]), float(info["image_px"][1])]
        pts.append((name, px))
        px_list.append(px)

    if len(px_list) == 4:
        cx = sum(p[0] for p in px_list) / 4.0
        cy = sum(p[1] for p in px_list) / 4.0
        pts.append(("tray_center", [round(cx, 1), round(cy, 1)]))
        if with_inner:
            for (name, px) in zip(corners.keys(), px_list):
                # 35% closer to center so points inside a large tray stay reachable
                ix = round(px[0] * 0.65 + cx * 0.35, 1)
                iy = round(px[1] * 0.65 + cy * 0.35, 1)
                pts.append((f"inner_{name}", [ix, iy]))
    return pts


def main() -> None:
    parser = argparse.ArgumentParser(description="Visit calibrated tray points to verify homography.json")
    parser.add_argument("--dry-run", action="store_true", help="Only preview reachability without moving")
    parser.add_argument("--with-inner", action="store_true", help="Also visit 4 inset points inside the tray")
    parser.add_argument("--touch-z", type=float, default=15.0, help="Touch height above table in mm (default: 15)")
    parser.add_argument("--hover-z", type=float, default=75.0, help="Travel hover height in mm (default: 75)")
    parser.add_argument("--max-reach", type=float, default=300.0, help="Safety horizontal reach cap in mm")
    args = parser.parse_args()

    if not HOMOGRAPHY_FILE.exists():
        raise SystemExit(f"No {HOMOGRAPHY_FILE} found. Run `calibrate_tray.py record-tray` first.")

    hdata = json.loads(HOMOGRAPHY_FILE.read_text())
    scene_map = SceneMap.load(HERE)
    arm = ArmClient(arm_name=scene_map.arm_name)

    test_points = build_test_points(hdata, with_inner=args.with_inner)
    planned: list[tuple[str, list[float], dict, dict, bool, str]] = []

    print(f"Checking {len(test_points)} calibrated points (hover Z={args.hover_z:.0f} mm, touch Z={args.touch_z:.0f} mm):\n")
    for name, px in test_points:
        x, y = scene_map.pixel_to_world_mm(px[0], px[1])
        reach = math.hypot(x, y)
        orient = top_down_orientation(x, y)
        hover_pose = {"position_mm": [x, y, args.hover_z], "orientation": orient}
        touch_pose = {"position_mm": [x, y, args.touch_z], "orientation": orient}

        ok_safe, reason = validate_pose_safety([x, y, args.touch_z], max_reach_mm=args.max_reach)
        if not ok_safe:
            planned.append((name, [x, y], hover_pose, touch_pose, False, reason))
            print(f"  {name:<16} world=[{x:6.1f}, {y:6.1f}] mm  reach={reach:5.0f} mm  -> SKIP ({reason})")
            continue

        flags = arm.preview_poses([hover_pose, touch_pose])
        ok = all(flags)
        status = "OK" if ok else f"UNREACHABLE (preview={flags})"
        planned.append((name, [x, y], hover_pose, touch_pose, ok, status))
        print(f"  {name:<16} world=[{x:6.1f}, {y:6.1f}] mm  reach={reach:5.0f} mm  -> {status}")

    if args.dry_run:
        return

    reachable = [p for p in planned if p[4]]
    if not reachable:
        raise SystemExit(
            "\nNo points are reachable top-down. Try `--with-inner` or slide the tray closer to the arm base."
        )

    print(f"\nConnecting to {arm.arm_name}. Keep hands clear of the arm!")
    arm.connect()
    arm.enable()
    try:
        for name, xy, hover_pose, touch_pose, _, _ in reachable:
            ans = (
                input(
                    f"\n[{name}] Move closed gripper to [{xy[0]:.1f}, {xy[1]:.1f}, {args.touch_z:.0f}] mm? "
                    "(Enter = go, s = skip, q = quit): "
                )
                .strip()
                .lower()
            )
            if ans == "q":
                break
            if ans == "s":
                continue

            steps = [
                {"arms": {arm.arm_name: {"goal": hover_pose, "gripper_opening": 0.0}}},
                {"arms": {arm.arm_name: {"goal": touch_pose, "gripper_opening": 0.0}}},
            ]
            arm.run_job(steps, purpose=f"Verify calibration point {name}")
            input(f"  At {name} ({xy} mm). Check alignment on overhead_detected, then Enter to lift: ")
            arm.run_job(
                [{"arms": {arm.arm_name: {"goal": hover_pose, "gripper_opening": 0.0}}}],
                purpose=f"Lift from {name}",
            )

        print("\nReturning to home position...")
        arm.rehome()
    finally:
        arm.disconnect()


if __name__ == "__main__":
    main()
