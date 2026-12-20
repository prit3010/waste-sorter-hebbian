#!/usr/bin/env python3
"""4-corner Tray Homography & Bin Calibration for Hawker Sorter + RUA.

Commands:
  record-tray   Hand-guide the disabled arm (torque OFF) to the 4 corners of your
                drawn `tray` ROI in `roi.json` and save `homography.json`.
  from-json     Compute `homography.json` from a JSON file produced by the RUA
                Viewer agent's 4-corner touch prompt.
  record-bins   Hand-guide the disabled arm to each bin release point (trash,
                cutlery, dishes, cups, bowls, plates) and save `bins.json`.
  check         Preview top-down reachability for all saved tray corners & bins
                without moving the arm.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
ROI_FILE = HERE / "roi.json"
HOMOGRAPHY_FILE = HERE / "homography.json"
BINS_FILE = HERE / "bins.json"
HOME_FILE = HERE / "home.json"
SNAPSHOT_FILE = HERE / "snapshots" / "calib_overhead.jpg"

HOVER_Z_MM = 75.0
MAX_REACH_MM = 270.0

BIN_PROMPTS = [
    ("trash", "release point above the TRASH BIN (tissue, food rubbish)"),
    ("cutlery", "release point above the CUTLERY / UTENSIL BIN (spoon, fork, chopsticks)"),
    ("dishes", "release point above the DISHES ZONE (cups, bowls, plates, containers)"),
    ("cups", "optional: release point for CUPS zone (press s to skip)"),
    ("bowls", "optional: release point for BOWLS zone (press s to skip)"),
    ("plates", "optional: release point for PLATES zone (press s to skip)"),
]


def rua(*args: str, stdin: str | None = None) -> Any:
    rua_bin = "/home/quan/.local/bin/rua"
    if not Path(rua_bin).exists():
        rua_bin = "rua"
    res = subprocess.run([rua_bin, *args], input=stdin, capture_output=True, text=True)
    if res.returncode != 0:
        sys.exit(f"rua {' '.join(args)} failed:\n{res.stderr.strip()}")
    return json.loads(res.stdout)


def read_arm_mm() -> tuple[str, list[float]]:
    state = rua("state")
    arm = state["arms"][0]
    if arm.get("mode") != "disabled":
        print(f"  warning: arm mode is {arm.get('mode')!r} (expected 'disabled' for hand-guiding)")
    tool = arm.get("tool")
    if not tool:
        sys.exit("Arm reports no tool pose yet.")
    pos = [round(float(v), 1) for v in tool["position_mm"]]
    return str(arm["arm"]), pos


def get_overhead_frame_size() -> tuple[int, int]:
    """Get [width, height] of the `overhead` camera from the live tracker or snapshot."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:8795/detections/latest", timeout=2) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            fs = data.get("frame_size")
            if isinstance(fs, list) and len(fs) == 2 and fs[0] > 0 and fs[1] > 0:
                return int(fs[0]), int(fs[1])
    except Exception:
        pass

    SNAPSHOT_FILE.parent.mkdir(parents=True, exist_ok=True)
    rua("camera", "snapshot", "overhead", "--out", str(SNAPSHOT_FILE))
    img = cv2.imread(str(SNAPSHOT_FILE))
    if img is None:
        sys.exit("Could not read overhead snapshot to determine frame size.")
    h, w = img.shape[:2]
    return int(w), int(h)


def load_tray_corners_norm() -> list[tuple[str, list[float]]]:
    if not ROI_FILE.exists():
        sys.exit(
            f"No {ROI_FILE.name} found. Draw your yellow Tray ROI in the Viewer first "
            "(http://localhost:8794/viewer/)."
        )
    data = json.loads(ROI_FILE.read_text())
    tray = (data.get("zones") or {}).get("tray") or data.get("roi")
    if not tray or len(tray) != 4:
        sys.exit("No 'tray' ROI found in roi.json. Draw Tray ROI in the Viewer first.")
    # Support both 4-point polygon [[x,y], ...] and legacy [ymin, xmin, ymax, xmax]
    if all(isinstance(pt, list) and len(pt) == 2 for pt in tray):
        names = ["corner_1", "corner_2", "corner_3", "corner_4"]
        return [(names[i], [float(tray[i][0]), float(tray[i][1])]) for i in range(4)]
    y1, x1, y2, x2 = [float(v) for v in tray]
    return [
        ("top_left", [x1, y1]),
        ("top_right", [x2, y1]),
        ("bottom_right", [x2, y2]),
        ("bottom_left", [x1, y2]),
    ]


def save_homography(
    image_pts_px: list[list[float]],
    world_pts_mm: list[list[float]],
    frame_size: tuple[int, int],
    arm_name: str,
    corners: dict[str, Any],
) -> None:
    src = np.array(image_pts_px, dtype=np.float64)
    dst = np.array(world_pts_mm, dtype=np.float64)
    H, _ = cv2.findHomography(src, dst, method=0)
    if H is None:
        sys.exit("cv2.findHomography failed — check that the 4 corners are not collinear.")

    # Compute reprojection error in mm
    projected = cv2.perspectiveTransform(src.reshape(-1, 1, 2), H).reshape(-1, 2)
    errors = np.linalg.norm(projected - dst, axis=1)
    max_err = float(np.max(errors))

    payload = {
        "arm": arm_name,
        "frame_size": [frame_size[0], frame_size[1]],
        "H": H.tolist(),
        "max_reprojection_error_mm": round(max_err, 2),
        "corners": corners,
    }
    HOMOGRAPHY_FILE.write_text(json.dumps(payload, indent=2) + "\n")
    print(f"\nSaved {HOMOGRAPHY_FILE} (max reprojection error: {max_err:.2f} mm).")
    print("Restarting real-time tracker so it picks up homography.json...")
    try:
        req = urllib.request.Request("http://127.0.0.1:8795/restart", method="POST")
        with urllib.request.urlopen(req, timeout=2):
            pass
        print("Tracker restarted! Live boxes will now include world_xy_mm.")
    except Exception:
        print("Note: tracker (:8795) not reachable; restart it manually to load homography.json.")


def cmd_record_tray(_: argparse.Namespace) -> None:
    w, h = get_overhead_frame_size()
    corners_norm = load_tray_corners_norm()
    print(
        f"Overhead frame size: {w}x{h}\n"
        "Keep the arm DISABLED (torque OFF). Support it with one hand and touch the\n"
        "closed fingertips to each of the 4 yellow TRAY ROI corners in order.\n"
    )
    img_pts: list[list[float]] = []
    world_pts: list[list[float]] = []
    corners_record: dict[str, Any] = {}
    arm_name = "host10-robot2-arm1"

    for name, norm_xy in corners_norm:
        px = [round(norm_xy[0] / 1000.0 * w, 1), round(norm_xy[1] / 1000.0 * h, 1)]
        input(f"[{name}] Touch the {name} corner of the TRAY ROI (norm {norm_xy}), then Enter: ")
        arm_name, pos = read_arm_mm()
        reach = math.hypot(pos[0], pos[1])
        print(f"  recorded world_mm={pos}  reach={reach:.0f} mm  pixel={px}")
        if reach > MAX_REACH_MM:
            print(f"  warning: reach {reach:.0f} mm exceeds {MAX_REACH_MM:.0f} mm")
        img_pts.append(px)
        world_pts.append([pos[0], pos[1]])
        corners_record[name] = {
            "image_norm_xy": norm_xy,
            "image_px": px,
            "world_mm": pos,
        }

    save_homography(img_pts, world_pts, (w, h), arm_name, corners_record)


def cmd_from_json(args: argparse.Namespace) -> None:
    data = json.loads(Path(args.json_file).read_text())
    w, h = get_overhead_frame_size()
    order = ["top_left", "top_right", "bottom_right", "bottom_left"]
    img_pts: list[list[float]] = []
    world_pts: list[list[float]] = []
    corners_record: dict[str, Any] = {}

    for name in order:
        if name not in data:
            sys.exit(f"Missing corner {name!r} in {args.json_file}")
        entry = data[name]
        norm_xy = [float(v) for v in entry["image_norm_xy"]]
        pos = [float(v) for v in entry["world_mm"]]
        px = [round(norm_xy[0] / 1000.0 * w, 1), round(norm_xy[1] / 1000.0 * h, 1)]
        img_pts.append(px)
        world_pts.append([pos[0], pos[1]])
        corners_record[name] = {
            "image_norm_xy": norm_xy,
            "image_px": px,
            "world_mm": pos,
        }

    arm_name = str(data.get("arm", "host10-robot2-arm1"))
    save_homography(img_pts, world_pts, (w, h), arm_name, corners_record)


def cmd_record_bins(_: argparse.Namespace) -> None:
    print(
        "Keep the arm DISABLED (torque OFF). Guide the gripper to the release point\n"
        "above each bin. Press Enter to save, or type s to skip.\n"
    )
    saved = json.loads(BINS_FILE.read_text()) if BINS_FILE.exists() else {}
    bins: dict[str, Any] = dict(saved.get("bins", {}))
    arm_name = saved.get("arm")

    for name, prompt in BIN_PROMPTS:
        ans = input(f"[{name}] Place fingertips at {prompt}, then Enter (or s to skip): ").strip()
        if ans.lower() == "s":
            continue
        arm_name, pos = read_arm_mm()
        reach = math.hypot(pos[0], pos[1])
        print(f"  saved bin {name!r}: {pos} mm (reach {reach:.0f} mm)")
        if reach > MAX_REACH_MM:
            print(f"  warning: reach {reach:.0f} mm exceeds {MAX_REACH_MM:.0f} mm")
        bins[name] = {"position_mm": pos}

    payload = {"arm": arm_name or "host10-robot2-arm1", "bins": bins}
    BINS_FILE.write_text(json.dumps(payload, indent=2) + "\n")
    print(f"\nSaved {BINS_FILE}. Next: uv run python calibrate_tray.py check")


def cmd_record_home(_: argparse.Namespace) -> None:
    print(
        "Keep the arm DISABLED (torque OFF). Guide the arm to your desired HOME / PARK\n"
        "position (ideally out of the overhead camera's tray view), then press Enter.\n"
    )
    input("[home] Move arm to HOME position, then press Enter: ")
    state = rua("state")
    arm = state["arms"][0]
    if arm.get("mode") != "disabled":
        print(f"  warning: arm mode is {arm.get('mode')!r} (expected 'disabled' for hand-guiding)")
    joints = [round(float(v), 2) for v in arm.get("measured_joints_degrees", [])]
    if not joints:
        sys.exit("Arm reports no measured_joints_degrees.")
    pos = [round(float(v), 1) for v in arm["tool"]["position_mm"]] if arm.get("tool") else None
    opening = round(float(arm.get("gripper_opening", 0.0)), 3)
    payload = {
        "arm": str(arm["arm"]),
        "joints_degrees": joints,
        "position_mm": pos,
        "gripper_opening": opening,
    }
    HOME_FILE.write_text(json.dumps(payload, indent=2) + "\n")
    print(f"\nSaved {HOME_FILE}:\n  joints_degrees={joints}\n  position_mm={pos}")


def top_down(pos: list[float]) -> dict[str, Any]:
    bearing = math.degrees(math.atan2(pos[1], pos[0]))
    return {"approach": "down", "jaw_yaw_degrees": round((90.0 + bearing) % 360.0, 1)}


def cmd_check(_: argparse.Namespace) -> None:
    targets: list[tuple[str, list[float]]] = []
    arm_name = "host10-robot2-arm1"

    if HOMOGRAPHY_FILE.exists():
        hdata = json.loads(HOMOGRAPHY_FILE.read_text())
        arm_name = hdata.get("arm", arm_name)
        for cname, cinfo in hdata.get("corners", {}).items():
            targets.append((f"tray:{cname}", cinfo["world_mm"]))
    if BINS_FILE.exists():
        bdata = json.loads(BINS_FILE.read_text())
        arm_name = bdata.get("arm", arm_name)
        for bname, binfo in bdata.get("bins", {}).items():
            targets.append((f"bin:{bname}", binfo["position_mm"]))

    if not targets:
        sys.exit("Nothing calibrated yet. Run `record-tray` and/or `record-bins` first.")

    poses = []
    for _, pos in targets:
        x, y, z = pos
        for height in (max(5.0, z), HOVER_Z_MM):
            poses.append({"pose": {"position_mm": [x, y, height], "orientation": top_down(pos)}})

    req = json.dumps({"arm": arm_name, "poses": poses})
    results = rua("preview-pose", "-", stdin=req)["results"]

    print(f"{'target':<20} {'at point':<20} {'hover Z=' + str(int(HOVER_Z_MM)):<20}")
    failures = 0
    for i, (label, _) in enumerate(targets):
        cells = []
        for r in results[2 * i : 2 * i + 2]:
            outcome = r["answer"].get("projection", {}).get("outcome", {})
            if outcome.get("within_tolerance"):
                cells.append("ok")
            elif "pose" in outcome:
                failures += 1
                cells.append(f"short {outcome['pose']['position_error_mm']:.0f} mm")
            else:
                failures += 1
                cells.append("refused")
        print(f"{label:<20} {cells[0]:<20} {cells[1]:<20}")

    if failures:
        print("\nSome points failed reachability. Move them closer to the arm base (150-250 mm) and re-record.")
    else:
        print("\nAll calibrated tray corners and bins are reachable top-down!")


def main() -> None:
    parser = argparse.ArgumentParser(description="Tray homography & bin calibration for Hawker Sorter")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("record-tray", help="Hand-guide arm to 4 tray ROI corners -> homography.json")
    p_json = sub.add_parser("from-json", help="Build homography.json from agent 4-corner JSON output")
    p_json.add_argument("json_file", help="Path to JSON file with top_left/top_right/bottom_right/bottom_left")
    sub.add_parser("record-bins", help="Hand-guide arm to bin release points -> bins.json")
    sub.add_parser("record-home", help="Hand-guide arm to custom home/park pose -> home.json")
    sub.add_parser("check", help="Preview top-down reachability for all calibrated points")
    args = parser.parse_args()
    handlers = {
        "record-tray": cmd_record_tray,
        "from-json": cmd_from_json,
        "record-bins": cmd_record_bins,
        "record-home": cmd_record_home,
        "check": cmd_check,
    }
    handlers[args.cmd](args)


if __name__ == "__main__":
    main()
