#!/usr/bin/env python3
"""Hawker tray sorter setup helper.

  record  Hand-guide the gripper (torque OFF) to each spot and save its position.
  check   Preview top-down poses at every saved spot without moving the arm.
  prompt  Print the viewer task prompt with the saved coordinates filled in.

Needs the standalone `rua` CLI, signed in, with the robot selected.
"""

import json
import math
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPOTS_FILE = HERE / "spots.json"
PROMPT_FILE = HERE / "task-prompt.md"

# Name, what the person should do with the gripper.
SPOTS = [
    ("trash", "fingertips just above the RIM of the trash bin, centred"),
    ("cups", "fingertips where a cup should be released, centre of the cups zone"),
    ("bowls", "fingertips where a bowl should be released, centre of the bowls zone"),
    ("plates", "fingertips where a plate should be released, centre of the plates zone"),
    ("tray_center", "fingertips touching the centre of the input tray floor"),
    ("slot_tissue", "fingertips at grasp height on the tissue in the mini bowl"),
    ("slot_cup", "fingertips at grasp height on the small cup rim"),
    ("slot_bowl", "fingertips at grasp height on the mini bowl rim"),
    ("slot_plate", "fingertips at grasp height on the mini plate rim"),
]

# Pointing straight down, the SO-101 tops out around 60-90 mm above the table, so
# travel at one fixed height instead of a fixed offset above each spot.
HOVER_Z_MM = 70
MAX_REACH_MM = 270


def rua(*args, stdin=None):
    result = subprocess.run(
        ["rua", *args], input=stdin, capture_output=True, text=True
    )
    if result.returncode != 0:
        sys.exit(f"rua {' '.join(args)} failed:\n{result.stderr.strip()}")
    return json.loads(result.stdout)


def read_arm():
    state = rua("state")
    arm = state["arms"][0]
    if arm["mode"] != "disabled":
        print(f"  warning: arm mode is {arm['mode']!r}, expected 'disabled'")
    if arm.get("tool") is None:
        sys.exit("The station reports no tool pose yet.")
    return arm["arm"], [round(v, 1) for v in arm["tool"]["position_mm"]]


def load_spots():
    if not SPOTS_FILE.exists():
        sys.exit(f"No {SPOTS_FILE.name} yet. Run: python3 sorter.py record")
    return json.loads(SPOTS_FILE.read_text())


def record():
    print(
        "Keep the arm DISABLED (torque off). Support it with one hand and guide\n"
        "the gripper with the other. Press Enter to save each spot, or type s to skip.\n"
    )
    saved = json.loads(SPOTS_FILE.read_text()) if SPOTS_FILE.exists() else {}
    arm_name = None
    for name, instruction in SPOTS:
        answer = input(f"[{name}] Place the {instruction}, then Enter: ").strip()
        if answer.lower() == "s":
            continue
        arm_name, position = read_arm()
        reach = math.hypot(position[0], position[1])
        print(f"  saved {position} mm  (reach {reach:.0f} mm)")
        if reach > MAX_REACH_MM:
            print(f"  warning: beyond {MAX_REACH_MM} mm; top-down grasps may fall short")
        if position[2] > HOVER_Z_MM - 20:
            print(f"  warning: Z {position[2]:.0f} mm is close to the {HOVER_Z_MM} mm travel height; keep it lower")
        saved[name] = position
    saved["_arm"] = arm_name or saved.get("_arm")
    SPOTS_FILE.write_text(json.dumps(saved, indent=2) + "\n")
    print(f"\nWrote {SPOTS_FILE}. Next: python3 sorter.py check")


def top_down(position):
    bearing = math.degrees(math.atan2(position[1], position[0]))
    return {"approach": "down", "jaw_yaw_degrees": round((90 + bearing) % 360, 1)}


def check():
    spots = load_spots()
    names = [n for n in spots if not n.startswith("_")]
    poses = []
    for name in names:
        x, y, z = spots[name]
        for height in (z, HOVER_Z_MM):
            poses.append({"pose": {"position_mm": [x, y, height], "orientation": top_down(spots[name])}})
    request = json.dumps({"arm": spots["_arm"], "poses": poses})
    results = rua("preview-pose", "-", stdin=request)["results"]
    print(f"{'spot':<12} {'at spot':<22} {'travel Z=' + str(HOVER_Z_MM):<22}")
    failures = 0
    for i, name in enumerate(names):
        cells = []
        for result in results[2 * i : 2 * i + 2]:
            outcome = result["answer"].get("projection", {}).get("outcome", {})
            if outcome.get("within_tolerance"):
                cells.append("ok")
            elif "pose" in outcome:
                failures += 1
                cells.append(f"short {outcome['pose']['position_error_mm']:.0f} mm")
            else:
                failures += 1
                cells.append("refused")
        print(f"{name:<12} {cells[0]:<22} {cells[1]:<22}")
    if failures:
        print("\nMove the failing spots closer to the arm (15-25 cm from its base) and re-record.")
    else:
        print("\nAll spots reachable top-down. Next: python3 sorter.py prompt")


def fmt(spots, name):
    return f"[{', '.join(f'{v:.0f}' for v in spots[name])}]" if name in spots else "(not recorded; locate it in the overhead image)"


def prompt():
    spots = load_spots()
    template = PROMPT_FILE.read_text()
    values = {name: fmt(spots, name) for name, _ in SPOTS}
    values["hover"] = str(HOVER_Z_MM)
    values["max_reach"] = str(MAX_REACH_MM)
    text = template.split("---8<---", 1)[1].strip()
    print(text.format(**values))


if __name__ == "__main__":
    commands = {"record": record, "check": check, "prompt": prompt}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    commands[sys.argv[1]]()
