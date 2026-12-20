#!/usr/bin/env python3
"""Open-vocabulary object detection & segmentation for Hawker Sorter + RUA.

Backends:
  yoloe   Local YOLOE-11s-seg (open-vocabulary boxes + segmentation masks on CPU)
  gemini  Gemini 2.5 Flash API 2D bounding-box detection (requires GEMINI_API_KEY)

Examples:
  # Run on a live snapshot from the RUA `overhead` camera with local YOLOE-11s-seg:
  uv run python detect.py --camera overhead --backend yoloe

  # Run on an existing image:
  uv run python detect.py --image snapshots/overhead.jpg --backend yoloe

  # Run with Gemini Flash API (needs GEMINI_API_KEY):
  uv run python detect.py --camera overhead --backend gemini
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
DEFAULT_CLASSES = [
    "spoon",
    "fork",
    "chopsticks",
    "plate",
    "bowl",
    "cup",
    "food container",
    "tissue",
    "food rubbish",
    "liquid spill",
]
RIM_CLASSES = {"cup", "bowl", "plate", "food container"}


def capture_camera(camera: str, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rua_bin = "/home/quan/.local/bin/rua"
    if not Path(rua_bin).exists():
        rua_bin = "rua"
    res = subprocess.run(
        [rua_bin, "camera", "snapshot", camera, "--out", str(out_path)],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        sys.exit(f"Failed to capture snapshot from {camera!r}:\n{res.stderr.strip()}")
    return out_path


def load_homography(path: Path | None) -> np.ndarray | None:
    if path is None or not path.exists():
        return None
    data = json.loads(path.read_text())
    return np.array(data["H"], dtype=np.float64)


def project_xy(H: np.ndarray | None, px: tuple[float, float]) -> list[float] | None:
    if H is None:
        return None
    pt = np.array([[[px[0], px[1]]]], dtype=np.float64)
    world = cv2.perspectiveTransform(pt, H)[0][0]
    return [round(float(world[0]), 1), round(float(world[1]), 1)]


def compute_rim_point(mask_poly: np.ndarray, center_xy: tuple[float, float]) -> tuple[list[float], float] | None:
    """Pick a clean rim grasp point on the mask contour and estimate jaw yaw."""
    if mask_poly is None or len(mask_poly) < 6:
        return None
    cx, cy = center_xy
    # Choose the contour point closest to the bottom-most/front-most side of the object
    # (or furthest along +Y in image) as a consistent rim candidate, and compute normal.
    pts = mask_poly.astype(np.float64)
    # Pick point with maximum distance from center near the top/side rim (or median radius)
    dists = np.hypot(pts[:, 0] - cx, pts[:, 1] - cy)
    idx = int(np.argmax(dists))
    rx, ry = float(pts[idx, 0]), float(pts[idx, 1])
    # Radial angle from center to rim point (jaws close radially across the rim)
    angle_deg = math.degrees(math.atan2(ry - cy, rx - cx)) % 360.0
    return [round(rx, 1), round(ry, 1)], round(angle_deg, 1)


def detect_yoloe(
    image_path: Path,
    classes: list[str],
    conf: float,
    imgsz: int,
    model_name: str,
) -> tuple[list[dict[str, Any]], list[np.ndarray | None], float]:
    from ultralytics import YOLOE

    t0 = time.perf_counter()
    model = YOLOE(model_name)
    model.set_classes(classes, model.get_text_pe(classes))
    results = model.predict(str(image_path), conf=conf, imgsz=imgsz, device="cpu", verbose=False)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    r = results[0]
    detections: list[dict[str, Any]] = []
    polygons: list[np.ndarray | None] = []

    if r.boxes is None or len(r.boxes) == 0:
        return detections, polygons, elapsed_ms

    masks_xy = r.masks.xy if r.masks is not None else [None] * len(r.boxes)

    for i, box in enumerate(r.boxes):
        cls_id = int(box.cls[0].item())
        label = classes[cls_id] if 0 <= cls_id < len(classes) else str(cls_id)
        score = float(box.conf[0].item())
        x1, y1, x2, y2 = [round(float(v), 1) for v in box.xyxy[0].tolist()]
        cx, cy = round((x1 + x2) / 2.0, 1), round((y1 + y2) / 2.0, 1)

        poly = masks_xy[i] if i < len(masks_xy) else None
        det: dict[str, Any] = {
            "id": i + 1,
            "label": label,
            "confidence": round(score, 3),
            "bbox_px": [x1, y1, x2, y2],
            "center_px": [cx, cy],
        }
        if poly is not None and len(poly) >= 6 and label in RIM_CLASSES:
            rim = compute_rim_point(poly, (cx, cy))
            if rim is not None:
                det["rim_grasp_px"] = rim[0]
                det["rim_radial_deg"] = rim[1]
        detections.append(det)
        polygons.append(poly)

    return detections, polygons, elapsed_ms


def detect_gemini(
    image_path: Path,
    classes: list[str],
    model_name: str,
) -> tuple[list[dict[str, Any]], list[np.ndarray | None], float]:
    from google import genai
    from google.genai import types

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        sys.exit("GEMINI_API_KEY (or GOOGLE_API_KEY) is not set.")

    client = genai.Client(api_key=api_key)
    img = Image.open(image_path)
    w, h = img.size

    prompt = (
        f"Detect all visible items on the table/tray from these categories: {', '.join(classes)}. "
        "Ignore the robot arm itself. "
        "Return a JSON list of objects, each with keys: "
        '"label" (string from the categories), '
        '"confidence" (0..1 float), and '
        '"box_2d" ([ymin, xmin, ymax, xmax] normalized to 0..1000). '
        "Return ONLY valid JSON."
    )

    t0 = time.perf_counter()
    resp = client.models.generate_content(
        model=model_name,
        contents=[img, prompt],
        config=types.GenerateContentConfig(
            temperature=0.1,
            response_mime_type="application/json",
        ),
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    raw = json.loads(resp.text)
    if isinstance(raw, dict):
        raw = raw.get("detections") or raw.get("objects") or []

    detections: list[dict[str, Any]] = []
    polygons: list[np.ndarray | None] = []
    for i, item in enumerate(raw):
        box = item.get("box_2d")
        if not box or len(box) != 4:
            continue
        ymin, xmin, ymax, xmax = box
        x1 = round(xmin / 1000.0 * w, 1)
        y1 = round(ymin / 1000.0 * h, 1)
        x2 = round(xmax / 1000.0 * w, 1)
        y2 = round(ymax / 1000.0 * h, 1)
        cx, cy = round((x1 + x2) / 2.0, 1), round((y1 + y2) / 2.0, 1)
        detections.append(
            {
                "id": i + 1,
                "label": str(item.get("label", "unknown")),
                "confidence": round(float(item.get("confidence", 0.9)), 3),
                "bbox_px": [x1, y1, x2, y2],
                "center_px": [cx, cy],
            }
        )
        polygons.append(None)

    return detections, polygons, elapsed_ms


def annotate_image(
    image_path: Path,
    detections: list[dict[str, Any]],
    polygons: list[np.ndarray | None],
    out_path: Path,
) -> Path:
    img = cv2.imread(str(image_path))
    overlay = img.copy()

    palette = [
        (46, 204, 113),
        (52, 152, 219),
        (231, 76, 60),
        (241, 196, 15),
        (155, 89, 182),
        (26, 188, 156),
        (230, 126, 34),
    ]

    for idx, (det, poly) in enumerate(zip(detections, polygons)):
        color = palette[idx % len(palette)]
        x1, y1, x2, y2 = [int(round(v)) for v in det["bbox_px"]]
        if poly is not None and len(poly) >= 3:
            pts = np.round(poly).astype(np.int32)
            cv2.fillPoly(overlay, [pts], color)
            cv2.polylines(img, [pts], isClosed=True, color=color, thickness=2)

        cv2.rectangle(img, (x1, y1), (x2, y2), color, 2)
        cx, cy = [int(round(v)) for v in det["center_px"]]
        cv2.circle(img, (cx, cy), 4, color, -1)

        if "rim_grasp_px" in det:
            rx, ry = [int(round(v)) for v in det["rim_grasp_px"]]
            cv2.circle(img, (rx, ry), 6, (0, 0, 255), -1)

        tag = f"#{det['id']} {det['label']} {det['confidence']:.2f}"
        if "world_xy_mm" in det:
            wx, wy = det["world_xy_mm"]
            tag += f" [{wx:.0f},{wy:.0f}]mm"
        cv2.putText(
            img,
            tag,
            (x1, max(20, y1 - 6)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (0, 0, 0),
            3,
            cv2.LINE_AA,
        )
        cv2.putText(
            img,
            tag,
            (x1, max(20, y1 - 6)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )

    blended = cv2.addWeighted(overlay, 0.28, img, 0.72, 0)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), blended)
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Detect hawker tray items for RUA.")
    parser.add_argument("--backend", choices=["yoloe", "gemini"], default="yoloe")
    parser.add_argument("--camera", help="Capture live frame from this RUA camera (e.g. overhead)")
    parser.add_argument("--image", type=Path, help="Existing image path")
    parser.add_argument(
        "--classes",
        default=",".join(DEFAULT_CLASSES),
        help="Comma-separated object classes to detect",
    )
    parser.add_argument("--conf", type=float, default=0.20, help="Confidence threshold (yoloe)")
    parser.add_argument("--imgsz", type=int, default=640, help="Inference image size (yoloe)")
    parser.add_argument("--yoloe-model", default="yoloe-11s-seg.pt")
    parser.add_argument("--gemini-model", default="gemini-3.5-flash-lite")
    parser.add_argument("--homography", type=Path, default=HERE / "homography.json")
    parser.add_argument("--out-dir", type=Path, default=HERE / "snapshots")
    args = parser.parse_args()

    if args.camera:
        image_path = capture_camera(args.camera, args.out_dir / f"{args.camera}.jpg")
    elif args.image:
        image_path = args.image
    else:
        sys.exit("Provide either --camera NAME or --image PATH")

    classes = [c.strip() for c in args.classes.split(",") if c.strip()]
    H = load_homography(args.homography)

    if args.backend == "yoloe":
        detections, polygons, elapsed_ms = detect_yoloe(
            image_path, classes, args.conf, args.imgsz, args.yoloe_model
        )
    else:
        detections, polygons, elapsed_ms = detect_gemini(image_path, classes, args.gemini_model)

    for det in detections:
        world_xy = project_xy(H, tuple(det["center_px"]))
        if world_xy is not None:
            det["world_xy_mm"] = world_xy
        if "rim_grasp_px" in det:
            rim_xy = project_xy(H, tuple(det["rim_grasp_px"]))
            if rim_xy is not None:
                det["rim_world_xy_mm"] = rim_xy

    annotated_path = annotate_image(
        image_path,
        detections,
        polygons,
        args.out_dir / f"{image_path.stem}_{args.backend}_annotated.jpg",
    )
    payload = {
        "backend": args.backend,
        "image": str(image_path),
        "annotated_image": str(annotated_path),
        "inference_ms": round(elapsed_ms, 1),
        "has_homography": H is not None,
        "detections": detections,
    }
    json_path = args.out_dir / f"{image_path.stem}_{args.backend}_detections.json"
    json_path.write_text(json.dumps(payload, indent=2) + "\n")
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
