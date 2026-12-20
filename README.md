# waste-sorter-hebbian

Hawker tray waste-sorting robot toolkit built on [Hebbian RUA](https://github.com/Hebbian-Robotics/rua) with real-time hybrid object detection & tracking.

## Contents

- `hawker-sorter/realtime_tracker.py` — Real-time hybrid tracker (local 15–30 FPS OpenCV template-correlation tracker + background Gemini 3.5 Flash Lite label refreshes). Subscribes to LiveKit `overhead`, publishes annotated `overhead_detected` back to RUA Cloud LiveKit, and serves downstream JSON (`GET :8795/detections/latest`, `WS :8795/detections/stream`).
- `hawker-sorter/detect.py` — One-shot detector supporting both `--backend gemini` (Gemini 3.5 Flash Lite) and `--backend yoloe` (local `YOLOE-11s-seg`), with optional `homography.json` pixel-to-mm projection.
- `hawker-sorter/sorter.py` & `hawker-sorter/task-prompt.md` — Coordinate recording, reachability checking (`preview-pose`), and viewer task prompt template for hawker tray sorting.
- `patches/rua-viewer-detection.patch` — Patch for `Hebbian-Robotics/rua` Viewer adding `POST /api/detect`, live SVG bounding-box overlays (`Detect` / `Auto` / `Clear`), Gemini key sync to `:8795/config`, and automatic injection of live detections into agent runs (`POST /api/runs`).

## Quickstart

### 1. Python Vision & Tracker Environment
```bash
cd hawker-sorter
uv sync
export GEMINI_API_KEY="your-gemini-key"
uv run python realtime_tracker.py
```

### 2. RUA Viewer with Live Detection Overlay
```bash
git clone https://github.com/Hebbian-Robotics/rua.git
cd rua
git apply ../waste-sorter-hebbian/patches/rua-viewer-detection.patch
pnpm install --frozen-lockfile
pnpm build
AGENT_PORT=8794 pnpm start:viewer --api-url "https://api.hebbianrobotics.com/"
```
Open `http://localhost:8794/viewer/`, save your Gemini API key in **Settings**, and click **Detect** on any camera card.
