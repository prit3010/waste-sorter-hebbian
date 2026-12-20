#!/usr/bin/env python3
"""Fast calibrated auto-sorter using live tracker detections + batched RUA skills.

Usage:
  # Preview what it would pick & place without moving the arm:
  uv run python -m skills.sort --dry-run

  # Sort one highest-priority item on the tray:
  uv run python -m skills.sort --once

  # Continuously sort all items on the tray until empty:
  uv run python -m skills.sort --loop

  # Offline mock run:
  uv run python -m skills.sort --mock --once
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.request
from pathlib import Path
from typing import Any

from .arm import ArmClient, MockArm, SkillResult
from .pick import pick
from .place import place
from .scene_map import SceneMap

HERE = Path(__file__).resolve().parent.parent

# Label -> (priority_rank, preferred_bins_in_order)
# Lower priority_rank is picked first (trash -> cutlery -> cups -> bowls -> plates)
SORT_RULES: dict[str, tuple[int, list[str]]] = {
    "tissue": (1, ["trash"]),
    "food rubbish": (1, ["trash"]),
    "spoon": (2, ["cutlery", "dishes"]),
    "fork": (2, ["cutlery", "dishes"]),
    "chopsticks": (2, ["cutlery", "dishes"]),
    "cup": (3, ["cups", "dishes"]),
    "bowl": (4, ["bowls", "dishes"]),
    "food container": (4, ["trash", "dishes"]),
    "plate": (5, ["plates", "dishes"]),
}
SKIP_LABELS = {"liquid spill"}


def route_label(label: str, available_bins: set[str]) -> tuple[int, str] | None:
    key = label.strip().lower()
    if key in SKIP_LABELS:
        return None
    rank, candidates = SORT_RULES.get(key, (6, ["trash"]))
    for b in candidates:
        if b in available_bins:
            return rank, b
    return rank, candidates[0]


def select_next_item(
    detections: list[dict[str, Any]], available_bins: set[str]
) -> tuple[dict[str, Any], str] | None:
    scored: list[tuple[int, float, dict[str, Any], str]] = []
    for det in detections:
        routed = route_label(str(det.get("label", "")), available_bins)
        if routed is None:
            continue
        rank, bin_name = routed
        conf = float(det.get("confidence", 0.0))
        scored.append((rank, -conf, det, bin_name))
    if not scored:
        return None
    scored.sort(key=lambda t: (t[0], t[1]))
    _, _, best_det, best_bin = scored[0]
    return best_det, best_bin


def fetch_latest_detections(tracker_url: str) -> dict[str, Any]:
    with urllib.request.urlopen(f"{tracker_url.rstrip('/')}/detections/latest", timeout=3) as resp:
        return json.loads(resp.read().decode("utf-8"))


def sort_one(
    arm: ArmClient,
    scene_map: SceneMap,
    detections: list[dict[str, Any]],
    frame_size: tuple[int, int] | None,
    dry_run: bool = False,
    confirm: bool = False,
) -> SkillResult:
    available_bins = set(scene_map.bins.keys()) | set(scene_map.zones.keys())
    choice = select_next_item(detections, available_bins)
    if choice is None:
        return SkillResult(True, "tray_empty", "No sortable items found on the tray.")

    det, bin_name = choice
    label = str(det.get("label", "item"))

    if confirm and not dry_run:
        try:
            x, y = scene_map.resolve_target_xy(det, frame_size=frame_size)
            pos_str = f"[{x:.1f}, {y:.1f}] mm"
        except Exception:
            pos_str = str(det.get("box_2d"))
        bin_pos = scene_map.bin_position_mm(bin_name)
        ans = (
            input(
                f"\nNext move: PICK '{label}' (conf={det.get('confidence', 0):.2f}) at {pos_str} "
                f"-> PLACE in '{bin_name}' ({bin_pos} mm).\n"
                "Press Enter to confirm, 's' to skip, or 'q' to quit: "
            )
            .strip()
            .lower()
        )
        if ans == "q":
            return SkillResult(True, "cancelled", "Cancelled by user.")
        if ans == "s":
            return SkillResult(True, "skipped", f"Skipped {label} by user.")

    pick_res = pick(
        arm,
        scene_map,
        target=det,
        label=label,
        frame_size=frame_size,
        dry_run=dry_run,
    )
    if not pick_res.success:
        return pick_res

    place_res = place(arm, scene_map, bin_name=bin_name, dry_run=dry_run)
    if not place_res.success:
        return place_res

    return SkillResult(
        True,
        "ok",
        f"Sorted {label} -> {bin_name}: {pick_res.message} | {place_res.message}",
        holding=None,
        data={"label": label, "bin": bin_name, "pick": pick_res.data, "place": place_res.data},
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Fast calibrated hawker tray sorter")
    parser.add_argument("--tracker-url", default="http://127.0.0.1:8795")
    parser.add_argument("--dry-run", action="store_true", help="Preview poses without moving")
    parser.add_argument("--mock", action="store_true", help="Use MockArm + synthetic detections")
    parser.add_argument("--once", action="store_true", help="Sort one item and exit")
    parser.add_argument("--loop", action="store_true", help="Sort until tray is empty")
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Run without asking to press Enter before each pick",
    )
    args = parser.parse_args()

    scene_map = SceneMap.load(HERE)
    if args.mock:
        import numpy as np

        arm: ArmClient = MockArm()
        if scene_map.H is None:
            scene_map.H = np.array([[0.2, 0.0, 140.0], [0.0, 0.2, -50.0], [0.0, 0.0, 1.0]])
            scene_map.frame_size = (720, 1280)
        if not scene_map.bins:
            scene_map.bins = {
                "trash": [160.0, 140.0, 55.0],
                "cutlery": [160.0, -140.0, 55.0],
                "dishes": [220.0, -100.0, 55.0],
            }
        sample_dets = [
            {"id": 1, "label": "tissue", "confidence": 0.92, "box_2d": [500, 300, 600, 400]},
            {"id": 2, "label": "fork", "confidence": 0.90, "box_2d": [550, 450, 650, 550]},
        ]
        res = sort_one(arm, scene_map, sample_dets, scene_map.frame_size, dry_run=args.dry_run)
        print(json.dumps(res.to_dict(), indent=2))
        return

    arm = ArmClient(arm_name=scene_map.arm_name)
    if not args.dry_run:
        arm.connect()
        arm.enable()

    try:
        while True:
            payload = fetch_latest_detections(args.tracker_url)
            dets = payload.get("detections", [])
            fs = payload.get("frame_size")
            frame_size = (int(fs[0]), int(fs[1])) if isinstance(fs, list) and len(fs) == 2 else None
            res = sort_one(
                arm,
                scene_map,
                dets,
                frame_size,
                dry_run=args.dry_run,
                confirm=not args.yes,
            )
            print(json.dumps(res.to_dict(), indent=2), flush=True)
            if (
                not args.loop
                or res.code in ("tray_empty", "unreachable", "unknown_bin", "cancelled")
                or args.once
            ):
                break
            time.sleep(1.5)
        if not args.dry_run:
            arm.rehome()
    finally:
        if not args.dry_run:
            arm.disconnect()


if __name__ == "__main__":
    main()
