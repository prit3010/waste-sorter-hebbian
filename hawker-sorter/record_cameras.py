#!/usr/bin/env python3
"""Record MP4 video simultaneously from all live RUA LiveKit cameras.

Saves one .mp4 per camera into `recordings/<YYYYMMDD_HHMMSS>/<camera>.mp4`.
Press Ctrl+C to stop cleanly (or pass `--duration SECONDS`).

Examples:
  # Record all live cameras until Ctrl+C:
  uv run python record_cameras.py

  # Record all live cameras for 30 seconds:
  uv run python record_cameras.py --duration 30

  # Record specific cameras only:
  uv run python record_cameras.py --cameras overhead,overhead_detected
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import signal
import time
from pathlib import Path

import aiohttp
import cv2
import numpy as np
from livekit import rtc

HERE = Path(__file__).resolve().parent


async def record_track(
    camera_name: str,
    track: rtc.Track,
    out_dir: Path,
    fps: float,
    stop_event: asyncio.Event,
) -> tuple[str, Path, int]:
    out_path = out_dir / f"{camera_name}.mp4"
    stream = rtc.VideoStream(track, format=rtc.VideoBufferType.RGB24)
    aiter = stream.__aiter__()
    writer: cv2.VideoWriter | None = None
    dims: tuple[int, int] | None = None
    frames = 0

    try:
        while not stop_event.is_set():
            try:
                event = await asyncio.wait_for(aiter.__anext__(), timeout=1.0)
            except asyncio.TimeoutError:
                continue
            except StopAsyncIteration:
                break

            vf = event.frame
            w, h = vf.width, vf.height
            rgb = np.frombuffer(vf.data, dtype=np.uint8).reshape((h, w, 3))
            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

            if writer is None:
                dims = (w, h)
                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                writer = cv2.VideoWriter(str(out_path), fourcc, fps, (w, h))
                print(f"[rec] Recording '{camera_name}' ({w}x{h}) -> {out_path}", flush=True)
            elif (w, h) != dims:
                bgr = cv2.resize(bgr, dims, interpolation=cv2.INTER_AREA)

            writer.write(bgr)
            frames += 1
    finally:
        await stream.aclose()
        if writer is not None:
            writer.release()

    return camera_name, out_path, frames


async def run_recorder(args: argparse.Namespace) -> None:
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.out_dir) / stamp
    out_dir.mkdir(parents=True, exist_ok=True)

    wanted = (
        {c.strip() for c in args.cameras.split(",") if c.strip()}
        if args.cameras
        else None
    )

    async with aiohttp.ClientSession() as http:
        async with http.get(
            f"{args.viewer_url.rstrip('/')}/api/media/access-token",
            timeout=aiohttp.ClientTimeout(total=10),
        ) as resp:
            resp.raise_for_status()
            access = await resp.json()

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    rooms: list[rtc.Room] = []
    tasks: dict[str, asyncio.Task[tuple[str, Path, int]]] = {}

    def maybe_start_track(camera_name: str, track: rtc.Track) -> None:
        if track.kind != rtc.TrackKind.KIND_VIDEO:
            return
        if wanted is not None and camera_name not in wanted:
            return
        if camera_name in tasks:
            return
        tasks[camera_name] = asyncio.create_task(
            record_track(camera_name, track, out_dir, args.fps, stop_event)
        )

    async def connect_room(server_url: str, token: str, forced_name: str | None = None) -> None:
        room = rtc.Room()
        rooms.append(room)

        @room.on("track_subscribed")
        def on_track_subscribed(
            track: rtc.Track,
            publication: rtc.RemoteTrackPublication,
            participant: rtc.RemoteParticipant,
        ) -> None:
            cam = forced_name or participant.identity
            maybe_start_track(cam, track)

        await room.connect(server_url, token)
        for participant in room.remote_participants.values():
            for pub in participant.track_publications.values():
                if pub.track is not None:
                    cam = forced_name or participant.identity
                    maybe_start_track(cam, pub.track)

    await connect_room(access["server_url"], access["token"])
    for shared in access.get("shared_cameras") or []:
        if wanted is None or shared.get("name") in wanted:
            try:
                await connect_room(shared["server_url"], shared["token"], forced_name=shared.get("name"))
            except Exception as err:
                print(f"[rec] warning: could not connect shared camera {shared.get('name')}: {err}", flush=True)

    print(
        f"[rec] Connected to LiveKit ({len(rooms)} room(s)). Saving to {out_dir}\n"
        + (
            f"[rec] Recording for {args.duration}s (or Ctrl+C to stop early)..."
            if args.duration
            else "[rec] Press Ctrl+C to stop recording..."
        ),
        flush=True,
    )

    started = time.perf_counter()
    if args.duration and args.duration > 0:
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=args.duration)
        except asyncio.TimeoutError:
            stop_event.set()
    else:
        await stop_event.wait()

    print("\n[rec] Stopping and finalizing MP4 files...", flush=True)
    results = await asyncio.gather(*tasks.values(), return_exceptions=True) if tasks else []
    for room in rooms:
        await room.disconnect()

    elapsed = time.perf_counter() - started
    print(f"\n[rec] Done ({elapsed:.1f}s):")
    for res in results:
        if isinstance(res, Exception):
            print(f"  error: {res}")
        else:
            name, path, frames = res
            size_kb = path.stat().st_size / 1024.0 if path.exists() else 0.0
            print(f"  - {name}: {frames} frames ({size_kb:.0f} KB) -> {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Record MP4s from all live RUA LiveKit cameras")
    parser.add_argument("--cameras", default="", help="Comma-separated camera names (default: all live cameras)")
    parser.add_argument("--duration", type=float, default=0.0, help="Auto-stop after N seconds (0 = until Ctrl+C)")
    parser.add_argument("--fps", type=float, default=15.0, help="Output MP4 framerate (default: 15)")
    parser.add_argument("--out-dir", default=str(HERE / "recordings"), help="Base directory for saved recordings")
    parser.add_argument("--viewer-url", default="http://127.0.0.1:8794", help="Local RUA Viewer URL for LiveKit token")
    args = parser.parse_args()
    asyncio.run(run_recorder(args))


if __name__ == "__main__":
    main()
