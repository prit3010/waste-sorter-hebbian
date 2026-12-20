# waste-sorter-hebbian

Prompt files, sorting skills, real-time vision tracking, and tray calibration that teach a [Hebbian RUA](https://github.com/Hebbian-Robotics/rua)
agent to clear a food tray with an SO-101 arm: remove food residue from each plate,
bowl or burger box, throw it into a trash bin, then throw the container away.

## Demo

[![Hawker Waste Sorter 5x Demo](demo/demo_preview.gif)](demo/demo_5x.mp4)

**[▶ Watch full HD 5x demo video (1m 08s, 720p MP4)](demo/demo_5x.mp4)** — synced Overhead Camera, Real-Time Detection (`YOLOE-11s-seg` + `GPT-5.4` with mask distance-transform centroid), and Wrist Camera (`host1_arm6_wrist`).

They plug into the RUA browser viewer. You type the task in the viewer as usual,
starting it with `/clear-tray`.

## Real-Time Vision, Multi-Zone ROI, Calibration & Fast Python Skills (`hawker-sorter/`)

In addition to the TypeScript prompt loader and sorting skills, `hawker-sorter/` adds:
- `hawker-sorter/realtime_tracker.py` & `hawker-sorter/run_tracker.sh` — Auto-restarting real-time hybrid tracker (15–30 FPS local template-correlation tracker + background Gemini 3.5 Flash Lite with `503`/`429` fallback). Subscribes to LiveKit `overhead`, publishes the shared annotated `overhead_detected` camera back to RUA Cloud LiveKit, and serves downstream JSON (`GET :8795/detections/latest`, `WS :8795/detections/stream`, `POST :8795/config`, `POST :8795/restart`).
- `hawker-sorter/calibrate_tray.py` — 4-corner Tray ROI homography (`record-tray` / `from-json` -> `homography.json`), bin release points (`record-bins` -> `bins.json`), custom park/home pose (`record-home` -> `home.json`), and top-down reachability check (`check`).
- `hawker-sorter/skills/` (`scene_map.py`, `arm.py`, `pick.py`, `place.py`, `sort.py`) — Fast batched `rua job run` pick/place/sort skills with safety guards (`Z >= 5 mm`, reach `<= 270 mm`) and offline unit tests (`hawker-sorter/tests/test_skills.py`).
- `patches/rua-viewer-detection.patch` — Viewer patch adding `POST /api/detect`, interactive overhead-only **Tray / Trash / Cutlery / Dishes** ROI drawing, browser **Reset** tracker button, and automatic injection of live detections + zones into `POST /api/runs`.

Quickstart for `hawker-sorter/`:
```sh
cd hawker-sorter
uv sync
uv run python -m unittest discover -s tests -v   # offline unit tests
./run_tracker.sh                                 # real-time overhead -> overhead_detected + :8795 API
uv run python calibrate_tray.py record-tray      # 4-corner tray homography
uv run python calibrate_tray.py record-bins      # trash / cutlery / dishes release points
uv run python calibrate_tray.py record-home      # custom home/park pose
uv run python -m skills.sort --dry-run           # preview fast calibrated sort
```

## Sort one item with the viewer

For a supervised pick, install the [sorting skills](skills/README.md) after
the prompt loader. Scan the taped tray, review the category and grip, then
send one task using saved bin positions. Empty cups and utensils go to
UTENSILS. Food waste goes to TRASH. The existing `/clear-tray` preset has its
own container-clearing procedure.

## What's in this repository

```
prompts/
├── system.md              # Loaded on every run: workspace positions, heights,
│                          # grasp and gripper-opening rules, speed rules
└── tasks/
    ├── clear-tray.md      # /clear-tray: empty each container, then bin it
    └── sort-tray.md       # /sort-tray: sort every tray item automatically,
                           # kind by kind, same kinds together
patches/
└── load-prompt-files.patch  # Makes the RUA TypeScript agent read prompts/
```

Stock RUA has its agent prompt built into the code. The patch changes two files in
`examples/typescript/agent/src/` so the agent reads these Markdown files instead.

## Requirements

- A RUA checkout where you can already run the viewer and an agent
  (`pnpm start:viewer`). See RUA's [getting started guide](https://github.com/Hebbian-Robotics/rua/blob/main/docs/getting-started.md)
  or the [cloud quickstart](https://github.com/Hebbian-Robotics/rua/blob/main/docs/cloud-quickstart.md).
- The patch was made against RUA commit `f4046d2b`. On a newer RUA, check that it
  still applies (step 2).

## Install

The commands assume both repositories are cloned in the same folder:

```
your-folder/
├── rua/
└── waste-sorter-hebbian/
```

1. Clone this repository next to `rua`:

   ```sh
   git clone https://github.com/prit3010/waste-sorter-hebbian.git
   ```

2. Apply the patch to RUA:

   ```sh
   cd rua
   git apply --check ../waste-sorter-hebbian/patches/load-prompt-files.patch  # dry run
   git apply ../waste-sorter-hebbian/patches/load-prompt-files.patch
   ```

3. Link the prompts into the RUA agent, so a `git pull` here updates what the robot
   reads:

   ```sh
   ln -s "$(realpath ../waste-sorter-hebbian/prompts)" examples/typescript/agent/prompts
   ```

   If you would rather have your own copy, use
   `cp -r ../waste-sorter-hebbian/prompts examples/typescript/agent/` instead.

4. Restart the viewer (`pnpm start:viewer ...`) so it loads the patched code. After
   that, edits to the prompt files take effect on the next run without a restart.

## Set up your workspace

`prompts/system.md` describes **our** table. Change its `# Workspace` section to
match yours before your first run. It names three areas:

| Name | What it is |
| --- | --- |
| Tray | Area marked out with tape. Items to clear go here. |
| Trash bin | Transparent plastic container at the top of the workspace. |
| Utensils cutlery | Transparent plastic container at the right of the workspace. |

Recording where each area is makes runs much faster, because the agent no longer
has to move the arm around to find them. For each area:

1. In the viewer's manual control, move the gripper over its centre, or just above
   the rim for a bin.
2. Read the position, either from **Set goal to current position**, which fills
   the X, Y and Z boxes under **Motion options**, or from a terminal:

   ```sh
   rua state --robot YOUR_ROBOT \
     | python3 -c 'import json,sys; print(json.load(sys.stdin)["arms"][0]["tool"]["position_mm"])'
   ```

3. Add it to the area's line in `system.md`, for example
   `Release point above the rim: [300, 150, 120] mm`.

Positions are in millimetres in the robot's world frame: +X forward from the base,
+Y to the left, +Z up, and Z = 0 is the table top. They are not camera directions.

## Run it from the viewer

1. Open the viewer and select the arm and cameras. Use one overhead camera and
   the wrist camera. Extra views make every turn slower.
2. Under **Settings → Advanced motion limits**, set the joint speed cap. The cap is
   applied in code to every move, and the server never exceeds the arm profile's
   maximum.
3. Choose a provider and model. Start with **low or medium** reasoning effort;
   high effort makes each turn much slower. Raise it only if picks fail.
4. Type the task, starting with the preset name:

   ```
   /clear-tray clear everything in the tray
   ```

The **Plan** panel fills in on the first turn, with one step per container.

To sort the whole tray without approving each item, type:

```
/sort-tray sort everything in the tray
```

The robot lists every item with an ID such as `fork-1`, sorts them kind by kind
(cutlery, food waste, cups, then containers), names each target before picking
it and drops items of the same kind together.

A task without a `/name` prefix still loads `system.md`, but not the tray procedure.

## Add your own task

1. Create `prompts/tasks/<name>.md`, for example `prompts/tasks/sort-cutlery.md`.
2. Start the task in the viewer with `/<name>`, for example
   `/sort-cutlery put every fork in the utensils container`.

Write the task file as steps for the robot: what to look for, the order to work in,
and what to do when a grasp fails or an item doesn't fit. Use `clear-tray.md` as a
template. Its **One item, two jobs** section keeps runs fast while staying
safe: each item is grabbed and lifted 50 mm in one job, the grip is checked, then
carried and dropped in a second job.

Put anything every task needs, such as the workspace layout, in `system.md`
instead.

A preset name may contain letters, digits, `_` and `-`. A missing file is skipped
without an error, so check the spelling if a run ignores your task file.

## Troubleshooting

**"Server offline" in the viewer, with `ETIMEDOUT` in the viewer terminal (WSL2).**
Node.js tries IPv6 first, which often doesn't work in WSL, and gives IPv4 too
little time. Start the viewer with:

```sh
export NODE_OPTIONS="--dns-result-order=ipv4first --network-family-autoselection-attempt-timeout=2000"
pnpm start:viewer ...
```

Add the `export` line to `~/.bashrc` to keep it.

**The Plan panel says "No plan yet."** Check that `system.md` is linked or copied
into `examples/typescript/agent/prompts/` and that the viewer was restarted after
you applied the patch. A plain **Return home** job from manual control is not an
agent run and never has a plan.

**Runs are slow.** Look at the turn count in the run's usage. Lower the reasoning
effort, use fewer cameras and record the area positions. If the run log shows many
small `run_job` or `preview_pose` calls per item, make the task file's rules more
explicit.

**`git apply` fails on a newer RUA.** Apply the change by hand. In
`examples/typescript/agent/src/tools.ts`, `systemPrompt()` must read
`prompts/system.md` and `prompts/tasks/<name>.md`. In `loop.ts`, pass `config.task`
to it. The patch file shows the exact code.

## Uninstall

```sh
cd rua
git apply -R ../waste-sorter-hebbian/patches/load-prompt-files.patch
rm examples/typescript/agent/prompts   # the symlink, or rm -r for a copy
```
