# Single-item sorting for Rua

The viewer uses an OpenAI vision request to find items inside the taped TRAY.
A person reviews one item and sends a task to the Rua agent. No motion starts
when you install the skills, scan a frame, or approve a label.

## Install

Tested with [Rua 23c71da5](https://github.com/Hebbian-Robotics/rua/commit/23c71da5e946dfe5b6e7db82c2907993cdd2837d).
Use a clean development checkout with the Rua dependencies installed. Complete
[steps 1–3 of the prompt setup](../README.md#install) first. If you already
installed the prompt loader, leave it in place. With both repos side by side,
run these commands from the root of Rua.

```sh
node ../waste-sorter-hebbian/skills/install.mjs --check
node ../waste-sorter-hebbian/skills/install.mjs
pnpm run build
pnpm exec vitest run examples/typescript/agent/tests examples/typescript/viewer/tests
```

The installer combines the TypeScript files here with the
[viewer and agent integration patch](../patches/sorting-skills.patch).
Git checks the combined change before applying it. If your checkout already
has sorting changes, use a clean checkout instead of forcing the patch.
Once the arm is safely disabled and disconnected, restart the viewer using
your usual Rua connection options and refresh the page.

## Run one supervised sort

1. Configure OpenAI through viewer settings or the local environment. Scanning
   sends the selected camera frame to OpenAI. Keep credentials out of Git.
2. In Teach Mode, capture TRASH, UTENSILS and Home for the selected arm, validate
   and save. Positions are specific to this browser origin, robot and arm.
   Preview validates endpoint reachability. Check the actual bin layout, path
   and camera coverage before each run.
3. In Agent mode, open **Waste sorting**, choose the overhead feed and select
   **Scan waste**. Check the yellow boundary, item box, grip and destination.
   A clear grip with an uncertain label allows **Approve**. That creates a
   draft. Blocked grasps, ambiguous targets and overlapping detections need a
   fresh scan. Confidence and grip assessments are model estimates.
4. Check that the draft shows the expected taught destination and preparation
   notice. Editing the draft removes the taught route. Press **Send** only
   when the workspace is clear and you can supervise the arm. Rescan after
   the scene changes.

| Item | Destination |
| --- | --- |
| Food waste | TRASH |
| Empty cup, fork, spoon or chopsticks | UTENSILS |
| Unsupported item | Manual review |

## Skills and limits

- [Detection](agent/src/classify-waste.ts) uses the fixed reference polygon
  only for the configured robot ID and the exact camera name `overhead`.
  The ID is hardcoded in the viewer server patch. Other cameras, including
  `overhead1`, use the visible label and four corners. Recheck the polygon
  if the camera moves.
- [Tray checks](agent/src/waste.ts) and [grip planning](agent/src/sorting-skills.ts)
  filter detections and build a single-item prompt. These generated tasks omit
  the general workspace prompt so its multi-item directions and coordinates
  cannot override this route. The existing `/clear-tray` workflow remains separate.
- [Prepare for Pickup](agent/src/prepare-pickup.ts) runs for a taught route
  with Home saved. It checks telemetry and asks the agent to confirm visible
  fingertips, empty jaws and clearance. It can request one empty move to Home,
  then requires fresh observations and a measured position within 10 mm.
  An unseen gripper or a tool at tabletop height stops preparation.
- [Taught moves](agent/src/taught-poses.ts) check the selected arm, revision,
  feedback age and pose preview. Visual confirmations come from the model.
  They do not provide independent collision detection or grasp sensing.

## Remove the sorting extension

From the same Rua checkout, with the same package version, run the following
before uninstalling the prompt loader. Save local changes first.

```sh
node ../waste-sorter-hebbian/skills/install.mjs --reverse --check
node ../waste-sorter-hebbian/skills/install.mjs --reverse
pnpm run build
```
