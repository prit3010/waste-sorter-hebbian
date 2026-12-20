#!/usr/bin/env python3
"""Real-time Hybrid Gemini + 20-30 FPS Local Tracker for Hebbian RUA.

Pipeline:
  1. Subscribes directly to a live RUA LiveKit camera (default: `overhead`).
  2. Tracks detected objects locally at 20-30 FPS (<4 ms/frame on CPU, <200 MB RAM)
     using downscaled template-correlation tracking.
  3. Refreshes object labels & bounding boxes asynchronously in the background
     using Gemini 3.5 Flash Lite (never blocks the real-time video loop).
  4. Publishes the annotated video stream back to RUA Cloud LiveKit as
     `overhead_detected` so everyone in the workspace & any RUA agent can see it.
  5. Streams structured JSON detections downstream via:
       - GET  http://0.0.0.0:8795/detections/latest
       - WS   ws://0.0.0.0:8795/detections/stream
       - POST http://0.0.0.0:8795/config  (update api_key / classes / interval)
       - Optional --webhook-url for downstream HTTP POST push.

Usage:
  export GEMINI_API_KEY="your-key"
  uv run python realtime_tracker.py
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import web
import cv2
import numpy as np
from livekit import rtc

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
PALETTE_BGR = [
    (113, 204, 46),
    (219, 152, 52),
    (60, 76, 231),
    (15, 196, 241),
    (182, 89, 155),
    (156, 188, 26),
    (34, 126, 230),
]


@dataclass
class Track:
    id: int
    label: str
    confidence: float
    # Normalized [ymin, xmin, ymax, xmax] in 0..1000
    box_2d: list[float]
    # On-object grasp centroid [x_norm, y_norm] in 0..1000 (from mask distance transform)
    grasp_norm: list[float] | None = None
    # Simplified segmentation contour [[x_norm, y_norm], ...] in 0..1000
    mask_poly_norm: list[list[float]] | None = None
    template_gray: np.ndarray | None = None
    last_score: float = 1.0
    updated_at: float = field(default_factory=time.time)


def box_iou(a: list[float], b: list[float]) -> float:
    ay1, ax1, ay2, ax2 = a
    by1, bx1, by2, bx2 = b
    iy1, ix1 = max(ay1, by1), max(ax1, bx1)
    iy2, ix2 = min(ay2, by2), min(ax2, bx2)
    inter = max(0.0, iy2 - iy1) * max(0.0, ix2 - ix1)
    if inter <= 0.0:
        return 0.0
    area_a = max(1.0, (ay2 - ay1) * (ax2 - ax1))
    area_b = max(1.0, (by2 - by1) * (bx2 - bx1))
    return inter / (area_a + area_b - inter)


class FastBoxTracker:
    """Ultra-fast CPU multi-object tracker (~2-4 ms/frame for 10 objects)."""

    def __init__(self, track_long_edge: int = 360) -> None:
        self.track_long_edge = track_long_edge
        self.tracks: list[Track] = []
        self._next_id = 1

    def _to_small_gray(self, bgr: np.ndarray) -> tuple[np.ndarray, float]:
        h, w = bgr.shape[:2]
        scale = min(1.0, self.track_long_edge / max(h, w))
        sw, sh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
        small = cv2.resize(bgr, (sw, sh), interpolation=cv2.INTER_AREA)
        return cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), scale

    def _crop_template(self, gray: np.ndarray, box_2d: list[float]) -> np.ndarray | None:
        gh, gw = gray.shape[:2]
        y1 = max(0, min(gh - 1, int(round(box_2d[0] / 1000.0 * gh))))
        x1 = max(0, min(gw - 1, int(round(box_2d[1] / 1000.0 * gw))))
        y2 = max(y1 + 1, min(gh, int(round(box_2d[2] / 1000.0 * gh))))
        x2 = max(x1 + 1, min(gw, int(round(box_2d[3] / 1000.0 * gw))))
        if (y2 - y1) < 6 or (x2 - x1) < 6:
            return None
        return gray[y1:y2, x1:x2].copy()

    def update_from_detections(
        self, bgr: np.ndarray, detections: list[dict[str, Any]]
    ) -> list[Track]:
        gray, _ = self._to_small_gray(bgr)
        matched_old: set[int] = set()
        next_tracks: list[Track] = []

        for det in detections:
            box = [float(v) for v in det["box_2d"]]
            label = str(det["label"])
            conf = float(det.get("confidence", 0.9))

            # Preserve track ID if an existing track overlaps well
            best_id: int | None = None
            best_iou = 0.25
            for old in self.tracks:
                if old.id in matched_old:
                    continue
                iou = box_iou(old.box_2d, box)
                if old.label == label:
                    iou += 0.1
                if iou > best_iou:
                    best_iou = iou
                    best_id = old.id

            if best_id is None:
                track_id = self._next_id
                self._next_id += 1
            else:
                track_id = best_id
                matched_old.add(best_id)

            tpl = self._crop_template(gray, box)
            raw_grasp = det.get("grasp_norm")
            grasp_norm = (
                [float(raw_grasp[0]), float(raw_grasp[1])]
                if isinstance(raw_grasp, list) and len(raw_grasp) == 2
                else None
            )
            raw_poly = det.get("mask_poly_norm")
            mask_poly = raw_poly if isinstance(raw_poly, list) and len(raw_poly) >= 3 else None
            next_tracks.append(
                Track(
                    id=track_id,
                    label=label,
                    confidence=conf,
                    box_2d=box,
                    grasp_norm=grasp_norm,
                    mask_poly_norm=mask_poly,
                    template_gray=tpl,
                )
            )

        self.tracks = next_tracks
        return self.tracks

    def step(self, bgr: np.ndarray) -> list[Track]:
        if not self.tracks:
            return self.tracks
        gray, _ = self._to_small_gray(bgr)
        gh, gw = gray.shape[:2]

        for tr in self.tracks:
            if tr.template_gray is None:
                tr.template_gray = self._crop_template(gray, tr.box_2d)
                continue
            th, tw = tr.template_gray.shape[:2]
            if th < 6 or tw < 6 or th >= gh or tw >= gw:
                continue

            y1 = int(round(tr.box_2d[0] / 1000.0 * gh))
            x1 = int(round(tr.box_2d[1] / 1000.0 * gw))
            y2 = int(round(tr.box_2d[2] / 1000.0 * gh))
            x2 = int(round(tr.box_2d[3] / 1000.0 * gw))

            margin_y = max(12, int(round(th * 0.45)))
            margin_x = max(12, int(round(tw * 0.45)))
            sy1 = max(0, y1 - margin_y)
            sx1 = max(0, x1 - margin_x)
            sy2 = min(gh, y2 + margin_y)
            sx2 = min(gw, x2 + margin_x)

            roi = gray[sy1:sy2, sx1:sx2]
            if roi.shape[0] < th or roi.shape[1] < tw:
                continue

            res = cv2.matchTemplate(roi, tr.template_gray, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            tr.last_score = float(max_val)
            if max_val < 0.45:
                continue

            nx1 = sx1 + max_loc[0]
            ny1 = sy1 + max_loc[1]
            nx2 = nx1 + tw
            ny2 = ny1 + th

            new_box = [
                ny1 / gh * 1000.0,
                nx1 / gw * 1000.0,
                ny2 / gh * 1000.0,
                nx2 / gw * 1000.0,
            ]
            # Smooth update to prevent micro-jitter when objects are stationary
            alpha = 0.72
            old_box = tr.box_2d
            tr.box_2d = [
                alpha * n + (1.0 - alpha) * o for n, o in zip(new_box, old_box)
            ]
            dy = ((tr.box_2d[0] + tr.box_2d[2]) - (old_box[0] + old_box[2])) * 0.5
            dx = ((tr.box_2d[1] + tr.box_2d[3]) - (old_box[1] + old_box[3])) * 0.5
            if tr.grasp_norm is not None:
                tr.grasp_norm = [
                    max(0.0, min(1000.0, tr.grasp_norm[0] + dx)),
                    max(0.0, min(1000.0, tr.grasp_norm[1] + dy)),
                ]
            if tr.mask_poly_norm is not None:
                tr.mask_poly_norm = [
                    [max(0.0, min(1000.0, p[0] + dx)), max(0.0, min(1000.0, p[1] + dy))]
                    for p in tr.mask_poly_norm
                ]
            tr.updated_at = time.time()

        return self.tracks


def load_homography(path: Path | None) -> tuple[np.ndarray | None, tuple[int, int] | None]:
    if path is None or not path.exists():
        return None, None
    data = json.loads(path.read_text())
    H = np.array(data["H"], dtype=np.float64)
    fs = data.get("frame_size")
    calib_size = (int(fs[0]), int(fs[1])) if isinstance(fs, list) and len(fs) == 2 else None
    return H, calib_size


def project_xy(
    H: np.ndarray | None,
    cx: float,
    cy: float,
    frame_size: tuple[int, int] | None = None,
    calib_size: tuple[int, int] | None = None,
) -> list[float] | None:
    if H is None:
        return None
    u, v = float(cx), float(cy)
    if frame_size and calib_size and frame_size[0] > 0 and frame_size[1] > 0:
        u = u * (calib_size[0] / frame_size[0])
        v = v * (calib_size[1] / frame_size[1])
    pt = np.array([[[u, v]]], dtype=np.float64)
    world = cv2.perspectiveTransform(pt, H)[0][0]
    return [round(float(world[0]), 1), round(float(world[1]), 1)]


def serialize_tracks(
    tracks: list[Track],
    width: int,
    height: int,
    fps: float,
    H: np.ndarray | None,
    source_camera: str,
    publish_camera: str | None,
    last_detect_ms: float | None,
    last_error: str | None,
    calib_size: tuple[int, int] | None = None,
) -> dict[str, Any]:
    items = []
    for tr in tracks:
        ymin, xmin, ymax, xmax = tr.box_2d
        x1 = round(xmin / 1000.0 * width, 1)
        y1 = round(ymin / 1000.0 * height, 1)
        x2 = round(xmax / 1000.0 * width, 1)
        y2 = round(ymax / 1000.0 * height, 1)
        if tr.grasp_norm is not None:
            cx = round(tr.grasp_norm[0] / 1000.0 * width, 1)
            cy = round(tr.grasp_norm[1] / 1000.0 * height, 1)
        else:
            cx, cy = round((x1 + x2) / 2.0, 1), round((y1 + y2) / 2.0, 1)
        entry: dict[str, Any] = {
            "id": tr.id,
            "label": tr.label,
            "confidence": round(tr.confidence, 3),
            "box_2d": [round(v, 1) for v in tr.box_2d],
            "bbox_px": [x1, y1, x2, y2],
            "center_px": [cx, cy],
        }
        world_xy = project_xy(H, cx, cy, (width, height), calib_size)
        if world_xy is not None:
            entry["world_xy_mm"] = world_xy
        items.append(entry)

    return {
        "timestamp": round(time.time(), 3),
        "source_camera": source_camera,
        "publish_camera": publish_camera,
        "frame_size": [width, height],
        "fps": round(fps, 1),
        "last_detect_ms": round(last_detect_ms, 1) if last_detect_ms is not None else None,
        "last_error": last_error,
        "has_homography": H is not None,
        "detections": items,
    }


ZONE_STYLES: dict[str, tuple[str, tuple[int, int, int]]] = {
    "tray": ("TRAY ROI", (0, 220, 255)),       # Yellow (BGR)
    "trash": ("TRASH BIN", (60, 76, 231)),     # Red (BGR)
    "cutlery": ("CUTLERY BIN", (255, 220, 0)), # Cyan (BGR)
    "dishes": ("DISHES ZONE", (113, 204, 46)), # Green (BGR)
}


def normalize_zone_poly(raw: Any) -> list[list[float]] | None:
    """Accept either a 4-point polygon [[x,y],...] or legacy [ymin,xmin,ymax,xmax] in 0..1000."""
    if isinstance(raw, list) and len(raw) == 4:
        if all(isinstance(v, (int, float)) for v in raw):
            y1, x1, y2, x2 = [max(0.0, min(1000.0, float(v))) for v in raw]
            if y2 <= y1 + 10 or x2 <= x1 + 10:
                return None
            return [
                [round(x1, 1), round(y1, 1)],
                [round(x2, 1), round(y1, 1)],
                [round(x2, 1), round(y2, 1)],
                [round(x1, 1), round(y2, 1)],
            ]
        if all(isinstance(pt, list) and len(pt) == 2 for pt in raw):
            pts = [
                [
                    round(max(0.0, min(1000.0, float(pt[0]))), 1),
                    round(max(0.0, min(1000.0, float(pt[1]))), 1),
                ]
                for pt in raw
            ]
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            if (max(xs) - min(xs)) < 10 or (max(ys) - min(ys)) < 10:
                return None
            return pts
    return None


def poly_to_bbox_norm(poly: list[list[float]]) -> list[float]:
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return [min(ys), min(xs), max(ys), max(xs)]


def poly_to_px(poly: list[list[float]], w: int, h: int) -> np.ndarray:
    return np.array(
        [[int(round(p[0] / 1000.0 * w)), int(round(p[1] / 1000.0 * h))] for p in poly],
        dtype=np.int32,
    )


def crop_with_poly(
    bgr: np.ndarray, roi_poly: list[list[float]] | None
) -> tuple[np.ndarray, float, float, float, float]:
    h, w = bgr.shape[:2]
    if not roi_poly:
        return bgr.copy(), 0.0, 0.0, 1000.0, 1000.0
    ry1_n, rx1_n, ry2_n, rx2_n = poly_to_bbox_norm(roi_poly)
    cy1 = max(0, min(h - 2, int(round(ry1_n / 1000.0 * h))))
    cx1 = max(0, min(w - 2, int(round(rx1_n / 1000.0 * w))))
    cy2 = max(cy1 + 2, min(h, int(round(ry2_n / 1000.0 * h))))
    cx2 = max(cx1 + 2, min(w, int(round(rx2_n / 1000.0 * w))))
    crop = bgr[cy1:cy2, cx1:cx2].copy()
    # Mask pixels outside the 4-point polygon so tilted edges don't leak background/arm
    pts_full = poly_to_px(roi_poly, w, h)
    pts_crop = pts_full - np.array([[cx1, cy1]], dtype=np.int32)
    mask = np.zeros((crop.shape[0], crop.shape[1]), dtype=np.uint8)
    cv2.fillPoly(mask, [pts_crop], 255)
    crop = cv2.bitwise_and(crop, crop, mask=mask)
    return crop, ry1_n, rx1_n, ry2_n, rx2_n


def draw_overlay(
    bgr: np.ndarray,
    tracks: list[Track],
    fps: float,
    H: np.ndarray | None,
    last_error: str | None,
    roi: list[list[float]] | None = None,
    zones: dict[str, list[list[float]]] | None = None,
    calib_size: tuple[int, int] | None = None,
) -> np.ndarray:
    out = bgr.copy()
    h, w = out.shape[:2]

    all_zones: dict[str, list[list[float]]] = dict(zones or {})
    if roi is not None and "tray" not in all_zones:
        all_zones["tray"] = roi

    if all_zones:
        mask = np.zeros((h, w), dtype=np.uint8)
        for zpoly in all_zones.values():
            pts = poly_to_px(zpoly, w, h)
            cv2.fillPoly(mask, [pts], 255)
        dimmed = (out.astype(np.float32) * 0.50).astype(np.uint8)
        out = np.where(mask[:, :, None] == 255, out, dimmed)

    for zname, zpoly in all_zones.items():
        title, color = ZONE_STYLES.get(zname, (zname.upper(), (255, 220, 0)))
        pts = poly_to_px(zpoly, w, h)
        cv2.polylines(out, [pts], isClosed=True, color=color, thickness=2, lineType=cv2.LINE_AA)
        tx = int(np.min(pts[:, 0])) + 6
        ty = int(np.min(pts[:, 1]))
        ty = ty - 6 if ty > 20 else ty + 16
        cv2.putText(out, title, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(out, title, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 1, cv2.LINE_AA)

    for idx, tr in enumerate(tracks):
        color = PALETTE_BGR[idx % len(PALETTE_BGR)]
        ymin, xmin, ymax, xmax = tr.box_2d
        x1 = max(0, min(w - 1, int(round(xmin / 1000.0 * w))))
        y1 = max(0, min(h - 1, int(round(ymin / 1000.0 * h))))
        x2 = max(0, min(w - 1, int(round(xmax / 1000.0 * w))))
        y2 = max(0, min(h - 1, int(round(ymax / 1000.0 * h))))
        if tr.grasp_norm is not None:
            cx = max(0, min(w - 1, int(round(tr.grasp_norm[0] / 1000.0 * w))))
            cy = max(0, min(h - 1, int(round(tr.grasp_norm[1] / 1000.0 * h))))
        else:
            cx, cy = (x1 + x2) // 2, (y1 + y2) // 2

        if tr.mask_poly_norm is not None and len(tr.mask_poly_norm) >= 3:
            mpts = poly_to_px(tr.mask_poly_norm, w, h)
            cv2.polylines(out, [mpts], isClosed=True, color=color, thickness=1, lineType=cv2.LINE_AA)

        cv2.rectangle(out, (x1, y1), (x2, y2), color, 2)
        cv2.circle(out, (cx, cy), 6, (0, 0, 0), -1, lineType=cv2.LINE_AA)
        cv2.circle(out, (cx, cy), 4, color, -1, lineType=cv2.LINE_AA)

        tag = f"#{tr.id} {tr.label} {int(round(tr.confidence * 100))}%"
        world_xy = project_xy(H, float(cx), float(cy), (w, h), calib_size)
        if world_xy is not None:
            tag += f" [{world_xy[0]:.0f},{world_xy[1]:.0f}]mm"
        ty = y1 - 8 if y1 > 24 else y1 + 20
        cv2.putText(out, tag, (x1 + 2, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(out, tag, (x1 + 2, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)

    hud = f"RT Tracker | {len(tracks)} items | {fps:.1f} FPS"
    hud_color = (0, 255, 180)
    if last_error and len(tracks) == 0:
        hud = f"RT Tracker | {last_error[:60]}"
        hud_color = (80, 120, 255)
    elif last_error:
        hud = f"RT Tracker | {len(tracks)} items | {fps:.1f} FPS (tracking)"
    cv2.rectangle(out, (8, 8), (min(w - 8, 12 + len(hud) * 10), 36), (0, 0, 0), -1)
    cv2.putText(out, hud, (14, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.55, hud_color, 1, cv2.LINE_AA)
    return out


async def call_gemini_detect(
    session: aiohttp.ClientSession,
    bgr: np.ndarray,
    api_key: str,
    model: str,
    classes: list[str],
    roi: list[list[float]] | None = None,
) -> tuple[list[dict[str, Any]], float]:
    crop, ry1_n, rx1_n, ry2_n, rx2_n = crop_with_poly(bgr, roi)

    ch, cw = crop.shape[:2]
    scale = min(1.0, 1024.0 / max(ch, cw))
    resized = cv2.resize(crop, (int(round(cw * scale)), int(round(ch * scale)))) if scale < 1.0 else crop
    ok, buf = cv2.imencode(".jpg", resized, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
    if not ok:
        raise RuntimeError("Failed to encode JPEG frame")
    b64 = base64.b64encode(buf.tobytes()).decode("ascii")

    prompt = (
        f"Detect all visible items on the table/tray from these categories: {', '.join(classes)}. "
        "Ignore the robot arm itself. "
        'Return a JSON array of objects with keys: "label" (string), '
        '"confidence" (float 0..1), and "box_2d" ([ymin, xmin, ymax, xmax] normalized 0..1000). '
        "Return ONLY valid JSON."
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    body = {
        "contents": [
            {
                "parts": [
                    {"inline_data": {"mime_type": "image/jpeg", "data": b64}},
                    {"text": prompt},
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }
    models_to_try = [model]
    if model == "gemini-3.5-flash-lite":
        models_to_try.append("gemini-3.5-flash")
    t0 = time.perf_counter()
    payload = None
    last_err = ""
    for candidate in models_to_try:
        candidate_url = f"https://generativelanguage.googleapis.com/v1beta/models/{candidate}:generateContent?key={api_key}"
        async with session.post(candidate_url, json=body, timeout=aiohttp.ClientTimeout(total=15)) as resp:
            text = await resp.text()
            if resp.status == 200:
                payload = json.loads(text)
                break
            last_err = f"Gemini {resp.status}: {text[:200]}"
            if resp.status not in (429, 503):
                raise RuntimeError(last_err)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if payload is None:
        raise RuntimeError(last_err)
    raw_text = payload["candidates"][0]["content"]["parts"][0]["text"]
    raw = json.loads(raw_text)
    if isinstance(raw, dict):
        raw = raw.get("detections") or raw.get("objects") or []
    valid = []
    roi_h = ry2_n - ry1_n
    roi_w = rx2_n - rx1_n
    for item in raw if isinstance(raw, list) else []:
        box = item.get("box_2d")
        raw_label = str(item.get("label", "")).strip()
        if not raw_label or not any(ch.isalpha() for ch in raw_label):
            continue
        if isinstance(box, list) and len(box) == 4:
            by1, bx1, by2, bx2 = [float(v) for v in box]
            # Map box coordinates from cropped ROI back to full-frame 0..1000 coordinates
            mapped = [
                ry1_n + (by1 / 1000.0) * roi_h,
                rx1_n + (bx1 / 1000.0) * roi_w,
                ry1_n + (by2 / 1000.0) * roi_h,
                rx1_n + (bx2 / 1000.0) * roi_w,
            ]
            valid.append(
                {
                    "label": raw_label,
                    "confidence": float(item.get("confidence", 0.9)),
                    "box_2d": mapped,
                }
            )
    return valid, elapsed_ms


async def call_openai_detect(
    session: aiohttp.ClientSession,
    bgr: np.ndarray,
    api_key: str,
    model: str,
    classes: list[str],
    roi: list[list[float]] | None = None,
    candidates: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], float]:
    crop, ry1_n, rx1_n, ry2_n, rx2_n = crop_with_poly(bgr, roi)

    ch, cw = crop.shape[:2]
    roi_h = max(1.0, ry2_n - ry1_n)
    roi_w = max(1.0, rx2_n - rx1_n)

    # Set-of-Mark: draw tight local-YOLO candidate boxes (#1..#N) so gpt-5.4 labels pixel-exact boxes
    som_candidates: dict[int, dict[str, Any]] = {}
    vis = crop.copy()
    if candidates:
        for idx, cand in enumerate(candidates[:12], start=1):
            b = cand["box_2d"]
            by1, bx1, by2, bx2 = b
            px1 = max(0, min(cw - 1, int(round(((bx1 - rx1_n) / roi_w) * cw))))
            py1 = max(0, min(ch - 1, int(round(((by1 - ry1_n) / roi_h) * ch))))
            px2 = max(px1 + 2, min(cw, int(round(((bx2 - rx1_n) / roi_w) * cw))))
            py2 = max(py1 + 2, min(ch, int(round(((by2 - ry1_n) / roi_h) * ch))))
            som_candidates[idx] = cand
            cv2.rectangle(vis, (px1, py1), (px2, py2), (0, 255, 255), 2)
            cv2.putText(
                vis,
                f"#{idx}",
                (px1 + 2, max(14, py1 + 14)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (0, 0, 0),
                3,
                cv2.LINE_AA,
            )
            cv2.putText(
                vis,
                f"#{idx}",
                (px1 + 2, max(14, py1 + 14)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (0, 255, 255),
                1,
                cv2.LINE_AA,
            )

    scale = min(1.0, 1024.0 / max(ch, cw))
    resized = cv2.resize(vis, (int(round(cw * scale)), int(round(ch * scale)))) if scale < 1.0 else vis
    rw, rh = resized.shape[1], resized.shape[0]
    ok, buf = cv2.imencode(".jpg", resized, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    if not ok:
        raise RuntimeError("Failed to encode JPEG frame")
    b64 = base64.b64encode(buf.tobytes()).decode("ascii")

    if som_candidates:
        prompt = (
            f"This cropped tray image is {rw}px wide (x: 0..{rw}) by {rh}px tall (y: 0..{rh}). "
            f"Yellow numbered boxes #1..#{len(som_candidates)} mark candidate objects. "
            f"Categories: {', '.join(classes)}. "
            "Return JSON with two keys:\n"
            '1. "box_labels": object mapping each box number string (e.g. "1") to either one of the categories OR "ignore" (for robot arm, tray border, shadows, or duplicate boxes).\n'
            '2. "extra_detections": list of any clearly visible items NOT covered by a yellow box (such as a clear fork/spoon), each as '
            f'{{"label": str, "confidence": float, "x1": int (0..{rw}), "y1": int (0..{rh}), "x2": int (0..{rw}), "y2": int (0..{rh}), "gx": int, "gy": int}} '
            "where (gx, gy) is a grasp point directly ON the solid body of the item (not empty tray space)."
        )
    else:
        prompt = (
            f"This cropped tray image is {rw}px wide (x: 0..{rw}) by {rh}px tall (y: 0..{rh}). "
            f"Detect all visible items inside the tray from: {', '.join(classes)}. "
            "Ignore the robot gripper/arm and the cardboard tray border itself. "
            'Return JSON: {"extra_detections": [{"label": str, "confidence": float, '
            f'"x1": int (0..{rw}), "y1": int (0..{rh}), "x2": int (0..{rw}), "y2": int (0..{rh}), "gx": int, "gy": int}}]}} '
            "where (gx, gy) is a grasp point directly ON the solid body of the item."
        )

    body: dict[str, Any] = {
        "model": model,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "high"},
                    },
                ],
            }
        ],
    }
    t0 = time.perf_counter()
    async with session.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json=body,
        timeout=aiohttp.ClientTimeout(total=20),
    ) as resp:
        text = await resp.text()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if resp.status != 200:
            raise RuntimeError(f"OpenAI {resp.status}: {text[:200]}")
        payload = json.loads(text)

    raw_text = payload["choices"][0]["message"]["content"]
    raw = json.loads(raw_text)
    valid: list[dict[str, Any]] = []

    if isinstance(raw, dict) and isinstance(raw.get("box_labels"), dict):
        for k, v in raw["box_labels"].items():
            lbl = str(v).strip()
            if not lbl or lbl.lower() == "ignore":
                continue
            try:
                idx = int(str(k).lstrip("#"))
            except ValueError:
                continue
            if idx in som_candidates:
                cand = som_candidates[idx]
                det_entry: dict[str, Any] = {
                    "label": lbl,
                    "confidence": 0.95,
                    "box_2d": cand["box_2d"],
                }
                if cand.get("grasp_norm") is not None:
                    det_entry["grasp_norm"] = cand["grasp_norm"]
                if cand.get("mask_poly_norm") is not None:
                    det_entry["mask_poly_norm"] = cand["mask_poly_norm"]
                valid.append(det_entry)

    extras = (
        raw.get("extra_detections")
        or raw.get("detections")
        or []
        if isinstance(raw, dict)
        else []
    )
    for item in extras if isinstance(extras, list) else []:
        raw_label = str(item.get("label", "")).strip()
        if not raw_label or raw_label.lower() == "ignore" or not any(ch.isalpha() for ch in raw_label):
            continue
        if all(k in item for k in ("x1", "y1", "x2", "y2")):
            x1 = max(0.0, min(float(rw), float(item["x1"])))
            y1 = max(0.0, min(float(rh), float(item["y1"])))
            x2 = max(0.0, min(float(rw), float(item["x2"])))
            y2 = max(0.0, min(float(rh), float(item["y2"])))
            if x2 <= x1 + 4 or y2 <= y1 + 4:
                continue
            mapped = [
                ry1_n + (y1 / rh) * roi_h,
                rx1_n + (x1 / rw) * roi_w,
                ry1_n + (y2 / rh) * roi_h,
                rx1_n + (x2 / rw) * roi_w,
            ]
            extra_entry: dict[str, Any] = {
                "label": raw_label,
                "confidence": float(item.get("confidence", 0.9)),
                "box_2d": mapped,
            }
            if "gx" in item and "gy" in item:
                gx = max(x1, min(x2, float(item["gx"])))
                gy = max(y1, min(y2, float(item["gy"])))
                extra_entry["grasp_norm"] = [
                    rx1_n + (gx / rw) * roi_w,
                    ry1_n + (gy / rh) * roi_h,
                ]
            valid.append(extra_entry)
    return valid, elapsed_ms


def get_rua_camera_invite(camera_name: str) -> tuple[str, str]:
    rua_bin = "/home/quan/.local/bin/rua"
    if not Path(rua_bin).exists():
        rua_bin = "rua"
    res = subprocess.run(
        [rua_bin, "camera", "invite", camera_name, "--raw"],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(res.stdout)
    return data["server_url"], data["token"]


HAWKER_LABEL_MAP: list[tuple[tuple[str, ...], str]] = [
    (("napkin", "tissue", "paper towel", "towel", "wipe", "paper", "cloth"), "tissue"),
    (("banana", "peel", "fruit", "food", "bread", "meat", "vegetable", "scrap", "trash", "garbage", "rubbish", "wrapper"), "food rubbish"),
    (("fork", "spoon", "chopstick", "knife", "utensil", "cutlery", "spatula", "ladle", "tongs"), "cutlery"),
    (("cup", "mug", "tumbler", "glass", "bottle", "can", "thimble", "beaker"), "cup"),
    (("bowl", "pot", "basin", "soup"), "bowl"),
    (("plate", "dish", "saucer", "platter"), "plate"),
    (("box", "carton", "container", "takeout", "package", "clamshell"), "food container"),
]

# LVIS labels that are almost always background/room/arm artifacts when looking at a tabletop tray
IGNORE_RAW_LABELS = {
    "laundry room",
    "bathroom mirror",
    "mirror",
    "wall",
    "floor",
    "table",
    "desk",
    "countertop",
    "ceiling",
    "door",
    "window",
    "room",
    "person",
    "hand",
    "arm",
}


def map_raw_label_to_hawker(raw_label: str) -> str:
    low = raw_label.strip().lower()
    for keywords, mapped in HAWKER_LABEL_MAP:
        if any(k in low for k in keywords):
            return mapped
    return "food rubbish"


class LocalYoloeDetector:
    """100% offline CPU detector using yoloe-11s-seg-pf.pt (~250ms/frame after warmup)."""

    def __init__(self, model_path: str = "yoloe-11s-seg-pf.pt", conf: float = 0.14, imgsz: int = 512) -> None:
        self.model_path = model_path
        self.conf = conf
        self.imgsz = imgsz
        self._model: Any = None

    def _ensure_loaded(self) -> Any:
        if self._model is None:
            from ultralytics import YOLOE

            p = Path(self.model_path)
            if not p.exists() and (HERE / self.model_path).exists():
                p = HERE / self.model_path
            print(f"[local-yoloe] Loading offline model {p}...", flush=True)
            self._model = YOLOE(str(p))
        return self._model

    def detect_sync(
        self, bgr: np.ndarray, roi: list[list[float]] | None = None
    ) -> tuple[list[dict[str, Any]], float]:
        model = self._ensure_loaded()
        crop, ry1_n, rx1_n, ry2_n, rx2_n = crop_with_poly(bgr, roi)

        ch, cw = crop.shape[:2]
        crop_area = float(max(1, ch * cw))
        roi_h = ry2_n - ry1_n
        roi_w = rx2_n - rx1_n

        t0 = time.perf_counter()
        result = model.predict(crop, conf=self.conf, imgsz=self.imgsz, device="cpu", verbose=False)[0]
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        valid: list[dict[str, Any]] = []
        if result.boxes is None:
            return valid, elapsed_ms

        masks_data = result.masks.data if result.masks is not None else None
        for idx, box in enumerate(result.boxes):
            x1, y1, x2, y2 = [float(v) for v in box.xyxy[0].tolist()]
            area_ratio = ((x2 - x1) * (y2 - y1)) / crop_area
            # Filter out giant boxes that cover the whole tray/background or tiny noise
            if area_ratio > 0.55 or area_ratio < 0.004:
                continue
            raw_label = str(result.names[int(box.cls[0].item())]).strip().lower()
            conf = float(box.conf[0].item())
            if raw_label in IGNORE_RAW_LABELS and area_ratio > 0.20:
                continue
            label = map_raw_label_to_hawker(raw_label)
            mapped = [
                ry1_n + (y1 / ch) * roi_h,
                rx1_n + (x1 / cw) * roi_w,
                ry1_n + (y2 / ch) * roi_h,
                rx1_n + (x2 / cw) * roi_w,
            ]
            entry: dict[str, Any] = {
                "label": label,
                "confidence": round(conf, 3),
                "box_2d": mapped,
            }
            if masks_data is not None and idx < len(masks_data):
                m = masks_data[idx].cpu().numpy()
                m_resized = cv2.resize(m, (cw, ch), interpolation=cv2.INTER_LINEAR)
                mask_u8 = (m_resized > 0.5).astype(np.uint8)
                # Pole of inaccessibility: deepest interior point guaranteed ON the object
                dist = cv2.distanceTransform(mask_u8, cv2.DIST_L2, 5)
                _, max_val, _, max_loc = cv2.minMaxLoc(dist)
                if max_val > 0.0:
                    gx_crop, gy_crop = float(max_loc[0]), float(max_loc[1])
                    entry["grasp_norm"] = [
                        rx1_n + (gx_crop / cw) * roi_w,
                        ry1_n + (gy_crop / ch) * roi_h,
                    ]
                    contours, _ = cv2.findContours(
                        mask_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
                    )
                    if contours:
                        largest = max(contours, key=cv2.contourArea)
                        eps = max(1.5, 0.012 * cv2.arcLength(largest, True))
                        approx = cv2.approxPolyDP(largest, eps, True)
                        if len(approx) >= 3:
                            entry["mask_poly_norm"] = [
                                [
                                    round(rx1_n + (float(pt[0][0]) / cw) * roi_w, 1),
                                    round(ry1_n + (float(pt[0][1]) / ch) * roi_h, 1),
                                ]
                                for pt in approx
                            ]
            valid.append(entry)
        return valid, elapsed_ms


class RealtimeTrackerService:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.key_file: Path = HERE / ".gemini_key"
        self.openai_key_file: Path = HERE / ".openai_key"
        self.api_key: str = (
            args.api_key
            or os.environ.get("GEMINI_API_KEY", "")
            or os.environ.get("GOOGLE_API_KEY", "")
            or self._load_key_file(self.key_file)
        ).strip()
        self.openai_api_key: str = (
            args.openai_api_key
            or os.environ.get("OPENAI_API_KEY", "")
            or self._load_key_file(self.openai_key_file)
        ).strip()
        self.classes: list[str] = [c.strip() for c in args.classes.split(",") if c.strip()]
        self.detect_interval: float = args.detect_interval
        self.detector_mode: str = args.detector
        self.model: str = args.model
        self.openai_model: str = args.openai_model
        self.local_detector = LocalYoloeDetector(model_path=args.yoloe_model)
        self.H, self.calib_size = load_homography(args.homography)
        self.roi_file: Path = HERE / "roi.json"
        self.zones: dict[str, list[list[float]]] = self._load_zones()
        self.roi: list[list[float]] | None = self.zones.get("tray")

        self.tracker = FastBoxTracker()
        self.latest_bgr: np.ndarray | None = None
        self.latest_payload: dict[str, Any] = {
            "timestamp": round(time.time(), 3),
            "source_camera": args.source_camera,
            "publish_camera": args.publish_camera if not args.no_publish else None,
            "frame_size": [0, 0],
            "fps": 0.0,
            "last_detect_ms": None,
            "last_error": "Waiting for video stream...",
            "has_homography": self.H is not None,
            "detections": [],
        }
        self.last_detect_ms: float | None = None
        self.last_error: str | None = None
        self.fps: float = 0.0
        self.ws_clients: set[web.WebSocketResponse] = set()
        self._pub_room: rtc.Room | None = None
        self._pub_source: rtc.VideoSource | None = None
        self._pub_dims: tuple[int, int] | None = None
        self._pub_connected_at: float = 0.0
        self._pub_disconnected: bool = False
        self._sub_room: rtc.Room | None = None
        self._restart_requested = asyncio.Event()
        self._stop = asyncio.Event()

    def _load_key_file(self, path: Path) -> str:
        if not path.exists():
            return ""
        try:
            return path.read_text().strip()
        except Exception:
            return ""

    def _save_api_key(self, key: str) -> None:
        self.api_key = key.strip()
        if self.api_key:
            self.key_file.write_text(self.api_key + "\n")
            os.chmod(self.key_file, 0o600)

    def _save_openai_key(self, key: str) -> None:
        self.openai_api_key = key.strip()
        if self.openai_api_key:
            self.openai_key_file.write_text(self.openai_api_key + "\n")
            os.chmod(self.openai_key_file, 0o600)

    def _load_zones(self) -> dict[str, list[list[float]]]:
        if not self.roi_file.exists():
            return {}
        try:
            data = json.loads(self.roi_file.read_text())
            zones: dict[str, list[list[float]]] = {}
            raw_zones = data.get("zones")
            if isinstance(raw_zones, dict):
                for k, v in raw_zones.items():
                    poly = normalize_zone_poly(v)
                    if poly is not None:
                        zones[str(k)] = poly
            raw_roi = data.get("roi")
            if "tray" not in zones and raw_roi is not None:
                poly = normalize_zone_poly(raw_roi)
                if poly is not None:
                    zones["tray"] = poly
            return zones
        except Exception:
            return {}

    def _save_zones(self, zones: dict[str, list[list[float]]]) -> None:
        self.zones = zones
        self.roi = zones.get("tray")
        if not zones:
            if self.roi_file.exists():
                self.roi_file.unlink()
        else:
            self.roi_file.write_text(
                json.dumps({"roi": self.roi, "zones": zones}, indent=2) + "\n"
            )

    async def broadcast_ws(self, payload: dict[str, Any]) -> None:
        if not self.ws_clients:
            return
        msg = json.dumps(payload)
        dead = []
        for ws in list(self.ws_clients):
            try:
                await ws.send_str(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.ws_clients.discard(ws)

    async def _reset_publisher(self) -> None:
        if self._pub_room is not None:
            try:
                await self._pub_room.disconnect()
            except Exception:
                pass
        self._pub_room = None
        self._pub_source = None
        self._pub_dims = None
        self._pub_disconnected = False

    async def ensure_publisher(self, width: int, height: int) -> None:
        if self.args.no_publish:
            return
        token_expired = (time.time() - self._pub_connected_at) > 45 * 60
        if (
            self._pub_source is not None
            and self._pub_dims == (width, height)
            and not self._pub_disconnected
            and not token_expired
        ):
            return
        await self._reset_publisher()

        server_url, token = get_rua_camera_invite(self.args.publish_camera)
        room = rtc.Room()

        @room.on("disconnected")
        def _on_pub_disconnected(_reason: Any = None) -> None:
            print("[publisher] Disconnected from LiveKit; will auto-reconnect", flush=True)
            self._pub_disconnected = True

        await room.connect(server_url, token)
        source = rtc.VideoSource(width, height)
        track = rtc.LocalVideoTrack.create_video_track(self.args.publish_camera, source)
        opts = rtc.TrackPublishOptions(
            source=rtc.TrackSource.SOURCE_CAMERA,
            simulcast=False,
            video_encoding=rtc.VideoEncoding(max_bitrate=4_000_000, max_framerate=20),
        )
        await room.local_participant.publish_track(track, opts)
        self._pub_room = room
        self._pub_source = source
        self._pub_dims = (width, height)
        self._pub_connected_at = time.time()
        self._pub_disconnected = False
        print(f"[publisher] Streaming annotated LiveKit camera '{self.args.publish_camera}' ({width}x{height})", flush=True)

    async def gemini_loop(self, http: aiohttp.ClientSession) -> None:
        while not self._stop.is_set():
            try:
                if self.latest_bgr is None:
                    await asyncio.sleep(0.25)
                    continue

                frame_copy = self.latest_bgr.copy()
                detections: list[dict[str, Any]] = []
                ms = 0.0
                used_backend = self.detector_mode

                if self.detector_mode == "local":
                    detections, ms = await asyncio.to_thread(
                        self.local_detector.detect_sync, frame_copy, self.roi
                    )
                    used_backend = "local-yoloe"
                elif self.detector_mode == "openai":
                    if not self.openai_api_key:
                        self.last_error = "Set OPENAI_API_KEY or save OpenAI key in Viewer Settings"
                        await asyncio.sleep(1.0)
                        continue
                    detections, ms = await call_openai_detect(
                        http, frame_copy, self.openai_api_key, self.openai_model, self.classes, self.roi
                    )
                    used_backend = f"openai:{self.openai_model}"
                elif self.detector_mode == "gemini":
                    if not self.api_key:
                        self.last_error = "Set GEMINI_API_KEY or switch to --detector auto"
                        await asyncio.sleep(1.0)
                        continue
                    detections, ms = await call_gemini_detect(
                        http, frame_copy, self.api_key, self.model, self.classes, self.roi
                    )
                    used_backend = "gemini"
                else:
                    # auto: Set-of-Mark (pixel-exact local YOLOE boxes + gpt-5.4 semantic labels)
                    if self.openai_api_key:
                        try:
                            cand_dets, _ = await asyncio.to_thread(
                                self.local_detector.detect_sync, frame_copy, self.roi
                            )
                            detections, ms = await call_openai_detect(
                                http,
                                frame_copy,
                                self.openai_api_key,
                                self.openai_model,
                                self.classes,
                                self.roi,
                                candidates=cand_dets,
                            )
                            used_backend = f"som+openai:{self.openai_model}"
                        except Exception as err:
                            print(f"[openai] error ({err}); falling back to local-yoloe", flush=True)
                            detections, ms = await asyncio.to_thread(
                                self.local_detector.detect_sync, frame_copy, self.roi
                            )
                            used_backend = "local-yoloe"
                    else:
                        detections, ms = await asyncio.to_thread(
                            self.local_detector.detect_sync, frame_copy, self.roi
                        )
                        used_backend = "local-yoloe"

                self.tracker.update_from_detections(frame_copy, detections)
                self.last_detect_ms = ms
                self.last_error = None
                print(
                    f"[{used_backend}] {len(detections)} items in {ms:.0f}ms: "
                    + ", ".join(f"{d['label']}({d['confidence']:.2f})" for d in detections),
                    flush=True,
                )

                if self.args.webhook_url:
                    try:
                        async with http.post(
                            self.args.webhook_url,
                            json=self.latest_payload,
                            timeout=aiohttp.ClientTimeout(total=3),
                        ) as _:
                            pass
                    except Exception as err:
                        print(f"[webhook] error: {err}", flush=True)
            except Exception as err:
                msg = str(err)
                self.last_error = msg
                print(f"[detector] error: {msg}", flush=True)
                if "429" in msg or "503" in msg:
                    await asyncio.sleep(15.0)
                    continue

            interval = 1.5 if used_backend == "local-yoloe" else max(1.0, self.detect_interval)
            await asyncio.sleep(interval)

    async def consume_video_track(self, track: rtc.Track, disconnected: asyncio.Event) -> None:
        print(f"[subscriber] Consuming video track from '{self.args.source_camera}'", flush=True)
        stream = rtc.VideoStream(track, format=rtc.VideoBufferType.RGB24)
        aiter = stream.__aiter__()
        frame_count = 0
        fps_t0 = time.perf_counter()

        try:
            while not self._stop.is_set() and not disconnected.is_set() and not self._restart_requested.is_set():
                try:
                    event = await asyncio.wait_for(aiter.__anext__(), timeout=8.0)
                except asyncio.TimeoutError:
                    print(f"[subscriber] No frames from '{self.args.source_camera}' for 8s; reconnecting...", flush=True)
                    break
                except StopAsyncIteration:
                    break
                vframe = event.frame
                w, h = vframe.width, vframe.height
                rgb = np.frombuffer(vframe.data, dtype=np.uint8).reshape((h, w, 3))
                bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
                self.latest_bgr = bgr

                # Only run local template tracker when explicitly enabled (disabled by default to avoid drift on OpenAI boxes)
                if self.args.track:
                    self.tracker.step(bgr)

                frame_count += 1
                now = time.perf_counter()
                if now - fps_t0 >= 1.0:
                    self.fps = frame_count / (now - fps_t0)
                    frame_count = 0
                    fps_t0 = now

                self.latest_payload = serialize_tracks(
                    self.tracker.tracks,
                    w,
                    h,
                    self.fps,
                    self.H,
                    self.args.source_camera,
                    None if self.args.no_publish else self.args.publish_camera,
                    self.last_detect_ms,
                    self.last_error,
                    self.calib_size,
                )
                self.latest_payload["zones"] = {
                    zname: {
                        "polygon": zpoly,
                        "box_2d": poly_to_bbox_norm(zpoly),
                        **(
                            {
                                "center_world_xy_mm": project_xy(
                                    self.H,
                                    (sum(p[0] for p in zpoly) / 4000.0) * w,
                                    (sum(p[1] for p in zpoly) / 4000.0) * h,
                                    (w, h),
                                    self.calib_size,
                                )
                            }
                            if self.H is not None
                            else {}
                        ),
                    }
                    for zname, zpoly in self.zones.items()
                }
                await self.broadcast_ws(self.latest_payload)

                if not self.args.no_publish:
                    try:
                        annotated_bgr = draw_overlay(
                            bgr, self.tracker.tracks, self.fps, self.H, self.last_error, self.roi, self.zones, self.calib_size
                        )
                        pw = max(2, w & ~1)
                        ph = max(2, h & ~1)
                        if pw != w or ph != h:
                            annotated_bgr = cv2.resize(annotated_bgr, (pw, ph), interpolation=cv2.INTER_AREA)
                        await self.ensure_publisher(pw, ph)
                        annotated_rgba = cv2.cvtColor(annotated_bgr, cv2.COLOR_BGR2RGBA)
                        out_frame = rtc.VideoFrame(
                            pw, ph, rtc.VideoBufferType.RGBA, annotated_rgba.tobytes()
                        )
                        assert self._pub_source is not None
                        self._pub_source.capture_frame(out_frame)
                    except Exception as err:
                        print(f"[publisher] error: {err}", flush=True)
                        self._pub_disconnected = True
        finally:
            await stream.aclose()

    async def subscriber_loop(self, http: aiohttp.ClientSession) -> None:
        while not self._stop.is_set():
            self._restart_requested.clear()
            room: rtc.Room | None = None
            try:
                async with http.get(
                    f"{self.args.viewer_url.rstrip('/')}/api/media/access-token",
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as resp:
                    resp.raise_for_status()
                    access = await resp.json()
                room = rtc.Room()
                self._sub_room = room
                track_ready: asyncio.Queue[rtc.Track] = asyncio.Queue()
                disconnected = asyncio.Event()

                @room.on("track_subscribed")
                def on_track_subscribed(
                    track: rtc.Track,
                    publication: rtc.RemoteTrackPublication,
                    participant: rtc.RemoteParticipant,
                ) -> None:
                    if (
                        track.kind == rtc.TrackKind.KIND_VIDEO
                        and participant.identity == self.args.source_camera
                    ):
                        track_ready.put_nowait(track)

                @room.on("track_unsubscribed")
                def on_track_unsubscribed(
                    track: rtc.Track,
                    publication: rtc.RemoteTrackPublication,
                    participant: rtc.RemoteParticipant,
                ) -> None:
                    if participant.identity == self.args.source_camera:
                        print(f"[subscriber] Camera '{self.args.source_camera}' unsubscribed; reconnecting...", flush=True)
                        disconnected.set()

                @room.on("disconnected")
                def on_disconnected(_reason: Any = None) -> None:
                    print("[subscriber] Disconnected from LiveKit; reconnecting...", flush=True)
                    disconnected.set()

                await room.connect(access["server_url"], access["token"])
                print(
                    f"[subscriber] Connected to LiveKit room; waiting for camera '{self.args.source_camera}'",
                    flush=True,
                )

                # Check already-subscribed tracks
                for participant in room.remote_participants.values():
                    if participant.identity == self.args.source_camera:
                        for pub in participant.track_publications.values():
                            if pub.track is not None and pub.track.kind == rtc.TrackKind.KIND_VIDEO:
                                track_ready.put_nowait(pub.track)

                while not self._stop.is_set() and not disconnected.is_set() and not self._restart_requested.is_set():
                    try:
                        track = await asyncio.wait_for(track_ready.get(), timeout=5.0)
                        break
                    except asyncio.TimeoutError:
                        continue
                else:
                    track = None

                if track is not None:
                    await self.consume_video_track(track, disconnected)
            except Exception as err:
                print(f"[subscriber] error: {err}; retrying in 2s", flush=True)
            finally:
                self.fps = 0.0
                if room is not None:
                    try:
                        await room.disconnect()
                    except Exception:
                        pass
                await self._reset_publisher()
                if not self._stop.is_set():
                    await asyncio.sleep(1.5)

    async def run(self) -> None:
        app = web.Application()

        async def handle_health(_: web.Request) -> web.Response:
            return web.json_response(
                {
                    "ok": True,
                    "source_camera": self.args.source_camera,
                    "publish_camera": None if self.args.no_publish else self.args.publish_camera,
                    "fps": round(self.fps, 1),
                    "track_count": len(self.tracker.tracks),
                    "has_api_key": bool(self.api_key),
                    "has_openai_key": bool(self.openai_api_key),
                    "detector_mode": self.detector_mode,
                    "roi": self.roi,
                    "zones": self.zones,
                    "last_detect_ms": self.last_detect_ms,
                    "last_error": self.last_error,
                }
            )

        async def handle_latest(_: web.Request) -> web.Response:
            return web.json_response(
                self.latest_payload,
                headers={"Access-Control-Allow-Origin": "*"},
            )

        async def handle_config(request: web.Request) -> web.Response:
            body = await request.json()
            if isinstance(body.get("api_key"), str) and body["api_key"].strip():
                self._save_api_key(body["api_key"].strip())
                self.last_error = None
            if isinstance(body.get("openai_api_key"), str) and body["openai_api_key"].strip():
                self._save_openai_key(body["openai_api_key"].strip())
                self.last_error = None
            if isinstance(body.get("detector"), str) and body["detector"] in ("auto", "openai", "gemini", "local"):
                self.detector_mode = body["detector"]
            if isinstance(body.get("classes"), list) and body["classes"]:
                self.classes = [str(c).strip() for c in body["classes"] if str(c).strip()]
            if isinstance(body.get("detect_interval"), (int, float)):
                self.detect_interval = max(0.5, float(body["detect_interval"]))
            if "zones" in body and isinstance(body["zones"], dict):
                next_zones: dict[str, list[list[float]]] = {}
                for zname, raw_box in body["zones"].items():
                    poly = normalize_zone_poly(raw_box)
                    if poly is not None:
                        next_zones[str(zname)] = poly
                if next_zones.get("tray") != self.zones.get("tray"):
                    self.tracker.tracks = []
                self._save_zones(next_zones)
            elif "roi" in body:
                raw_roi = body["roi"]
                next_zones = dict(self.zones)
                if raw_roi is None:
                    next_zones.pop("tray", None)
                    self.tracker.tracks = []
                else:
                    poly = normalize_zone_poly(raw_roi)
                    if poly is not None:
                        next_zones["tray"] = poly
                        self.tracker.tracks = []
                self._save_zones(next_zones)
            return web.json_response(
                {
                    "ok": True,
                    "has_api_key": bool(self.api_key),
                    "classes": self.classes,
                    "detect_interval": self.detect_interval,
                    "roi": self.roi,
                    "zones": self.zones,
                },
                headers={"Access-Control-Allow-Origin": "*"},
            )

        async def handle_options(_: web.Request) -> web.Response:
            return web.Response(
                headers={
                    "Access-Control-Allow-Origin": "*",
                    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                    "Access-Control-Allow-Headers": "Content-Type",
                }
            )

        async def handle_ws(request: web.Request) -> web.WebSocketResponse:
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            self.ws_clients.add(ws)
            await ws.send_str(json.dumps(self.latest_payload))
            try:
                async for _ in ws:
                    pass
            finally:
                self.ws_clients.discard(ws)
            return ws

        async def handle_restart(_: web.Request) -> web.Response:
            print("[api] Manual restart requested; reloading homography & reconnecting...", flush=True)
            self.H, self.calib_size = load_homography(self.args.homography)
            self.tracker.tracks = []
            self.last_error = None
            self._restart_requested.set()
            return web.json_response(
                {"ok": True, "restarting": True, "has_api_key": bool(self.api_key), "has_homography": self.H is not None},
                headers={"Access-Control-Allow-Origin": "*"},
            )

        async def handle_detect(request: web.Request) -> web.Response:
            body = await request.json()
            b64 = str(body.get("image_base64", ""))
            if "," in b64:
                b64 = b64.split(",", 1)[1]
            arr = np.frombuffer(base64.b64decode(b64), dtype=np.uint8)
            bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if bgr is None:
                return web.json_response({"detail": "Invalid JPEG image"}, status=400)
            dets, ms = await asyncio.to_thread(self.local_detector.detect_sync, bgr, None)
            out = [
                {
                    "id": i + 1,
                    "label": d["label"],
                    "confidence": d["confidence"],
                    "box_2d": [round(v, 1) for v in d["box_2d"]],
                }
                for i, d in enumerate(dets)
            ]
            return web.json_response(
                {"model": "local-yoloe-pf", "inference_ms": round(ms, 1), "detections": out},
                headers={"Access-Control-Allow-Origin": "*"},
            )

        app.router.add_get("/health", handle_health)
        app.router.add_get("/detections/latest", handle_latest)
        app.router.add_get("/detections/stream", handle_ws)
        app.router.add_post("/config", handle_config)
        app.router.add_options("/config", handle_options)
        app.router.add_post("/detect", handle_detect)
        app.router.add_options("/detect", handle_options)
        app.router.add_post("/restart", handle_restart)
        app.router.add_options("/restart", handle_options)

        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, self.args.host, self.args.port)
        await site.start()
        print(
            f"[api] Downstream detections server on http://{self.args.host}:{self.args.port} "
            f"(GET /detections/latest, WS /detections/stream)",
            flush=True,
        )

        async with aiohttp.ClientSession() as http:
            tasks = [
                asyncio.create_task(self.subscriber_loop(http)),
                asyncio.create_task(self.gemini_loop(http)),
            ]
            try:
                await asyncio.gather(*tasks)
            finally:
                self._stop.set()
                for t in tasks:
                    t.cancel()
                if self._pub_room:
                    await self._pub_room.disconnect()
                if self._sub_room:
                    await self._sub_room.disconnect()
                await runner.cleanup()


def main() -> None:
    parser = argparse.ArgumentParser(description="Real-time Hybrid Gemini + Local Tracker for RUA")
    parser.add_argument("--source-camera", default="overhead", help="Source LiveKit camera name")
    parser.add_argument("--publish-camera", default="overhead_detected", help="Annotated LiveKit camera name to publish")
    parser.add_argument("--no-publish", action="store_true", help="Disable publishing annotated LiveKit stream")
    parser.add_argument("--viewer-url", default="http://127.0.0.1:8794", help="Local RUA Viewer URL for LiveKit access token")
    parser.add_argument("--host", default="0.0.0.0", help="Host to bind downstream HTTP/WS server")
    parser.add_argument("--port", type=int, default=8795, help="Port for downstream HTTP/WS server")
    parser.add_argument("--detect-interval", type=float, default=1.5, help="Seconds between cloud VLM label refreshes")
    parser.add_argument("--track", action="store_true", help="Enable local template-matching tracking between VLM refreshes")
    parser.add_argument("--detector", choices=["auto", "openai", "local", "gemini"], default="auto", help="Detector backend (auto prefers OpenAI -> local offline YOLOE-pf)")
    parser.add_argument("--yoloe-model", default="yoloe-11s-seg-pf.pt", help="Local offline YOLOE model file")
    parser.add_argument("--openai-model", default="gpt-5.4", help="OpenAI vision model name")
    parser.add_argument("--openai-api-key", default="", help="OpenAI API key (or set OPENAI_API_KEY)")
    parser.add_argument("--model", default="gemini-3.5-flash-lite", help="Gemini model name")
    parser.add_argument("--classes", default=",".join(DEFAULT_CLASSES), help="Comma-separated target classes")
    parser.add_argument("--api-key", default="", help="Gemini API key (or set GEMINI_API_KEY)")
    parser.add_argument("--homography", type=Path, default=HERE / "homography.json")
    parser.add_argument("--webhook-url", default="", help="Optional downstream HTTP webhook URL")
    args = parser.parse_args()

    service = RealtimeTrackerService(args)
    asyncio.run(service.run())


if __name__ == "__main__":
    main()
