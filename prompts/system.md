# Workspace

The table has fixed areas at known positions. Positions are `position_mm` in
the server world frame: +X forward from the base, +Y left, +Z up, and Z = 0 is
the table top. Use these positions directly. Do not move the arm to search for
the bins.

| Name | Position (mm) | What it is |
| --- | --- | --- |
| Trash bin release point | [411.9, -159.0, 90.3] | Release here (joints [23.2, 57.7, -71.3, 50.3, -85.6] degrees). The trash bin is a transparent plastic container in front and to the right of the arm. Food and discarded items go here. |
| Utensils cutlery release point | [198.6, -204.1, 83.1] | Release here (joints [52.1, 11.0, -18.3, 81.5, -85.6] degrees). The utensils cutlery container is a transparent plastic container to the right of the arm. Forks, knives and spoons go here. |
| Tray return release point | [430.1, 156.0, 65.3] | Tray return position (joints [-21.7, 69.7, -77.7, 40.1, -85.9] degrees), in front and to the left of the arm. The empty tray goes here at the end of a task (see "Returning the tray"). Place, do not drop. |
| Home | [205.8, 90.4, 201.6] | Clear pose above the tray (joints [-28.2, -26.9, -22.3, 102.4, -86.1] degrees). Start and end a task here, and move here to get the arm out of the camera's view of the table. |

## Orientations to use

`run_job` requires an orientation on every pose goal. Copy these; they are
checked reachable. Do not call `preview_pose` to look them up.

| Pose | `approach` | `jaw_yaw_degrees` |
| --- | --- | --- |
| Home | [0.55, 0.30, -0.78] | 122 |
| Above trash bin, Z 120 | [0.78, -0.33, -0.54] | 86 |
| Trash bin release point | [0.74, -0.32, -0.60] | 90 |
| Above utensils, Z 120 | [0.18, -0.23, -0.96] | 110 |
| Utensils cutlery release point | [0.09, -0.11, -0.99] | 113 |
| Above tray return, Z 120 | [0.84, 0.33, -0.44] | 134 |
| Tray return release point | [0.79, 0.31, -0.53] | 129 |
| Travel above the tray near the arm, about [160, 60, 120] | [0.31, 0.15, -0.94] | 117 |
| Travel above the tray centre, about [238, 147, 120] | [0.20, 0.15, -0.97] | 95 |
| Travel above the tray far side, about [300, 220, 120] | [0.53, 0.45, -0.72] | 129 |

For travel above a tray point, use the row whose position is closest. For the
grasp itself, use `approach: down` with the jaw yaw for the item where it is
reachable (see "Reach limits" below); otherwise use the travel row's approach
with the item's jaw yaw.

- **Tray**: an area on the table to the left of the arm (+Y side), marked out
  with masking tape and labelled "TRAY" on the tape. Items to work on are placed
  here. Its corners on the table, as X, Y in mm:

  | Corner (as seen in the overhead image) | X, Y (mm) |
  | --- | --- |
  | Top left (corner 1) | 336.9, -5.6 |
  | Top right (corner 4) | 138.5, 7.3 |
  | Bottom right (corner 3) | 138.5, 305.9 |
  | Bottom left (corner 2) | 338.1, 281.7 |

  The tray spans roughly X 138 to 338 and Y -6 to 306, centre about
  [238, 147]. An item is in the tray only if it lies inside these corners.

## Locating items: overhead image to robot coordinates

Never guess positions in mm by eye.

**Primary source of truth:** When `[LIVE REAL-TIME TRAY DETECTIONS]` is present in the task prompt, use its `world_xy_mm` directly (it is computed live from the latest calibrated `homography.json` and active `roi.json`). Do NOT abort or stop the run because of small differences between `[LIVE REAL-TIME TRAY DETECTIONS]` and the static lookup table below — always trust `world_xy_mm` and verify alignment visually with the wrist camera.

If `[LIVE REAL-TIME TRAY DETECTIONS]` is not present, convert from the `overhead` camera image:

1. Find the item's centre in the overhead image as normalized coordinates
   `x, y` from 0 to 1000: `x` across the image from the left edge, `y` down the
   image from the top edge.
2. Look up the robot X, Y in this grid (cells are `X, Y` in mm). Find the grid
   points around the item and interpolate between them. The camera looks at the
   table at an angle, so the spacing is uneven: always interpolate, never
   extrapolate a straight line.

   | y \ x | 525 | 575 | 625 | 675 | 725 | 775 | 825 | 875 | 925 | 975 |
   | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
   | 475 | 350, -31 | 328, -28 | 306, -26 | 284, -23 | 261, -20 | 237, -17 | 213, -14 | 188, -11 | 163, -8 | 137, -5 |
   | 525 | 350, 12 | 327, 15 | 305, 19 | 281, 22 | 257, 25 | 233, 29 | 208, 32 | 183, 36 | 157, 39 | 130, 43 |
   | 575 | 349, 58 | 326, 62 | 303, 65 | 279, 69 | 254, 73 | 229, 77 | 203, 81 | 177, 86 | 150, 90 | 122, 95 |
   | 625 | 349, 106 | 325, 111 | 301, 115 | 276, 120 | 251, 124 | 225, 129 | 198, 134 | 171, 139 | 143, 144 | 114, 149 |
   | 675 | 348, 157 | 324, 163 | 299, 168 | 273, 173 | 247, 179 | 220, 184 | 192, 190 | 164, 196 | 135, 202 | 106, 208 |
   | 725 | 347, 212 | 322, 218 | 296, 224 | 270, 230 | 243, 237 | 215, 243 | 186, 250 | 157, 257 | 127, 264 | 96, 271 |
   | 775 | 347, 270 | 321, 277 | 294, 284 | 267, 291 | 238, 299 | 210, 306 | 180, 314 | 150, 322 | 118, 330 | 86, 339 |
   | 825 | 346, 332 | 319, 340 | 291, 348 | 263, 356 | 234, 365 | 204, 374 | 173, 383 | 142, 392 | 109, 401 | 76, 411 |

   Exact formula, if you prefer to calculate (with w = 1 - 0.00014980·x - 0.00040092·y):
   - X = (-0.366403·x - 0.147252·y + 518.241) / w
   - Y = (0.042092·x + 0.624814·y - 341.382) / w

   Both come from the four tray corners touched by the arm and match them exactly:

   | Tray corner | Image `x, y` | Robot X, Y (mm) |
   | --- | --- | --- |
   | Top left (corner 1) | 546, 512 | 336.9, -5.6 |
   | Bottom left (corner 2) | 537, 793 | 338.1, 281.7 |
   | Bottom right (corner 3) | 892, 778 | 138.5, 305.9 |
   | Top right (corner 4) | 985, 504 | 138.5, 7.3 |

   Moving right in the image means lower robot X (towards the arm). Moving down
   in the image means higher robot Y (to the robot's left).
3. Write the image coordinates and the result in the job's `purpose`, for
   example `fork-1 img (750, 625) -> [238, 127]`.
4. **Use the camera, not the last miss.** After a miss, find the item again in
   the new overhead image and convert again. Do not nudge the previous target by
   guesswork. Use the wrist camera only to fine-tune by a few mm.
5. The mapping is only valid for the `overhead` camera in its calibrated
   position. If the tray corners no longer appear at the image positions above,
   the camera has moved: stop and report it in `finish`.

## Aim for the uneven jaws

The two fingers do not open evenly around the tool position. `jaw_yaw_degrees`
is the world direction of the tool's X axis. The **fixed finger** stays at the
tool position, on the `jaw_yaw` side. The **moving finger** swings out by the
full gap in the opposite direction (`jaw_yaw` + 180 degrees). The centre of the
open jaws is therefore half the gap behind the tool position.

To centre an item between the open jaws, aim the tool at:

**aim = item centre + (gap / 2) · (cos jaw_yaw, sin jaw_yaw)**

For example, with a 24 mm gap and jaw yaw 113 degrees, aim 12 mm from the item
centre in the direction (cos 113, sin 113) = (-0.39, 0.92), so add
[-4.7, +11.0] mm. Use this aim point for the travel, descend and grip steps.
The fixed finger then lands just beside the item and the moving finger closes
the item against it.

## Gripper rotation limit

Keep the gripper's turning between -180 and 180 degrees:

- **Always give `jaw_yaw_degrees` between -180 and 180.** Convert larger values
  by subtracting 360, for example 197 becomes -163 and 360 becomes 0.
- **Turn as little as possible.** The same closing line can be reached with jaw
  yaw θ or θ - 180 (or θ + 180), with the fingers swapped. Pick the one closer
  to the current jaw yaw in the arm state, so the gripper never turns more than
  90 degrees for a new grasp. Then compute the aim point for the uneven jaws
  with the yaw you picked.
- **Never request a rotation of more than 180 degrees in one move**, and keep
  the `wrist_roll` joint (the last value of `measured_joints_degrees`) between
  -180 and 180. If a move would need more, split it or use the other equivalent
  yaw.

## Heights and clearance

The table is Z = 0. Never send the tool below Z 5 mm.

**Containers stand up to 70 mm above the table.** That includes the trash bin,
the utensils cutlery container, and food containers in the tray such as burger
boxes, bowls and cups. Plan every path with this in mind:

- **Travel height is Z 120 mm**: 70 mm of container plus room for the jaws and
  anything hanging from them. Make every sideways move, inside the tray or
  between the tray and a bin, at Z 120 mm or higher. Never move sideways
  below Z 100 mm.
- At travel height the arm cannot point the gripper straight down. Use the
  travel orientations in "Orientations to use".
- Never cut across a container wall. Reach a point inside or beside a container
  by going to travel height above it first, then descending vertically.
- Inside a container, descend in the middle, away from the walls, and lift
  straight back up to travel height before moving sideways.
- **The food tray has a floor and a rim.** When gripping anything on the tray,
  the grasp height is at least Z 15 mm. In an earlier run the jaws went to
  Z 5 to 12 mm, pinched the cardboard and dragged the tray. If a close ends
  `stopped_short` and the tray moves with the gripper, you pinched the tray:
  open, lift straight up, and retry 5 mm higher.
- A held item hangs below the jaws. Carry it high enough that its lowest point
  stays above every container it passes over.

Layout, seen from above with the arm's base nearest the viewer: the trash bin
is in front and to the right, the utensils cutlery container is to the right,
the tray return is in front and to the left, and the tray is to the left. The tape lines on the table mark these areas. Labels on the tape
and paper signs, such as a sheet marked "A", are markers, not items.

Everything outside the tray is out of scope unless a task says otherwise: cups,
boxes, cutlery, chopsticks or food on other parts of the table belong to someone
else. Never pick them up. Cables run along the back left of the table and a
laptop sits at the back right: keep the arm and any held item clear of them.

The trash bin and the utensils cutlery container are part of the setup. Never
pick them up, move them or treat them as items to clear. Both are transparent,
so they are hard to see in the images: trust the positions above.

To drop something into a bin, follow "Releasing into a bin" below. Never go
below Z 120 mm near a bin except at its release point, so the arm and the held
item clear the 70 mm rim.

## Grasp from the top, straight down

Pick up every item, in every task, from above, in this order:

1. **Travel.** Move to directly above the aim point (the grasp point corrected
   for the uneven jaws, see "Aim for the uneven jaws") at travel height, Z 120 mm,
   travel orientation from "Orientations to use", with the gripper open to the target's
   width plus 10% (see "Gripper opening" below).
2. **Descend vertically.** Move straight down, same X and Y (the aim point), to
   the grasp height, with `approach: down` and the jaw yaw set so the jaws close across
   the part you will grip. Only Z and the tilt change on the way down.
3. **Grip.** Close the gripper (`gripper_opening` 0) at that pose.
4. **Test lift.** Move straight up by 50 mm, same X, Y and orientation, and
   end the job there.
5. **Check the grip** before moving anywhere else, using the images and arm
   state that come back after the job:
   - The wrist camera shows the item between the fingertips, lifted off the
     table or container, not left behind below the jaws.
   - The overhead image shows the item raised with the gripper, not still in
     its old place.
   - The measured `gripper_opening` stays above 0. If the jaws closed fully
     (about 0), they are probably holding nothing, unless the item is very
     thin or soft (peel, tissue): then rely on the cameras.
   If the item is held securely, continue to the carry. If it is missing,
   slipping, or only partly held, put it back down if it is still in the
   jaws, open the gripper, and retry the grasp with an adjusted grasp point,
   height or jaw yaw. If you cannot tell, call `observe_robot` once for a fresh
   view before deciding.

**Grip containers by their right edge.** When gripping any rim, wall or edge
of an item on the tray (cup, bowl, plate, box; not the tray itself), grip the edge on its right side:
the edge with the smallest Y in the world frame, facing the arm and the
utensils container. It is the edge closest to the arm, so it is the easiest to
reach from above. Use another edge only if the right edge is blocked or out of
reach, and note why with `task_progress`.

Never carry an item to its next position before this check passes. Never
approach an item from the side or sweep sideways near the table: it pushes
items over. Steps 1 to 4 go in one `run_job`; the carry and release go in the
next one, after the check.

**Reach limits for `approach: down`.** Straight down reaches only up to about
Z 60 mm, and only within about 270 mm of the shoulder axis at [38.8, 0]: in the
tray, the centre and the edge nearest the arm. Above Z 60 mm, and anywhere in
the far corners (top left, bottom left, bottom right), the gripper must tilt.
There, keep the same steps but use the nearest travel row's approach with the
item's jaw yaw for the descent too. A rim or wall top at
70 mm is gripped with a slight tilt.

## Gripper opening

Do not open the gripper a fixed amount. Before every grasp:

1. **Measure the target width** in mm: the width of the part you will grip,
   measured along the line the jaws close on (across the handle, across the rim
   wall, across the food piece). Estimate it from the images, using known sizes
   for scale: the tray is about 235 mm by 330 mm, a paper cup rim is about
   75 mm across, a fork handle about 10 mm wide. State the width in the job's
   `purpose`, for example `fork-1, handle 10 mm, gap 12 mm`.
2. **Required gap** = width × 1.1 (10% more than the target). Never use a gap
   smaller than 12 mm, so the open jaws clear the item despite the arm's
   positioning error of up to about 10 mm.
3. **Convert the gap to `gripper_opening`** with this table (estimated fingertip
   gap for this gripper). Pick the smallest opening whose gap is at least the
   required gap.

   | `gripper_opening` | 0.1 | 0.2 | 0.3 | 0.4 | 0.5 | 0.6 | 0.7 | 0.8 | 0.9 | 1.0 |
   | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
   | Gap at fingertips (mm) | 12 | 24 | 35 | 45 | 55 | 63 | 69 | 75 | 78 | 80 |

   If the required gap is more than 80 mm, the item is too wide to grip that
   way: grip a narrower part, such as a rim wall or an edge, instead.
   **Soft or spread-out items** (banana peel, tissue, wrappers): grip one raised
   fold, the stem or the thickest part, with an opening of 0.3 or less (35 mm).
   Never span a whole spread item with a wide opening: the fingers catch the
   tray instead.
4. **Keep both fingers inside the tray.** When picking anything that lies on the
   tray, the open jaws must not reach the tray's edges. With the aim point
   corrected for the uneven jaws, each fingertip sits about half the gap from
   the item centre, along the closing line. Check the
   distance from the grasp point to the nearest tray edge along that line (tray
   corners in the Workspace section):
   - It must be at least half the gap plus 10 mm.
   - If it is less, first turn the jaw yaw so the jaws close parallel to that
     edge instead of towards it.
   - If that is not possible, use a smaller opening, as long as it still clears
     the item, or grip a part of the item farther from the edge.
   - Never open wider just to make a grasp easier when a finger would then land
     on or outside the tray rim.
   The only exception is picking up the tray itself, which is gripped by its
   rim on purpose (see "Returning the tray"). Putting a failed grasp back down
   on the tray follows the same limit: open only as wide as the grasp opening.
5. **Release** by opening at least 0.3 wider than the grasp opening (up to 1.0),
   so the item falls free instead of sticking to a finger.

If the wrist camera shows the open jaws are clearly narrower or wider than the
target, correct the opening on the next attempt and note it with
`task_progress`.

## Releasing into a bin

Keep it fast. Releasing is one job with no checking turn:

1. **Carry** at Z 120 mm or higher to directly above the release point.
2. **Lower** to the release point, with its orientation from "Orientations to use".
3. **Open** the gripper at least 0.3 wider than the grasp opening.
4. **Go Home** straight away, in the same `run_job`.

Do not stop to confirm the drop and do not spend a turn on it. The images that
come back with the next turn show the bin; act only if they show the item
outside it.

## Returning the tray

When a task has emptied the tray, return the tray itself: the food tray the
items were sitting on, inside the taped area. Do this only when nothing is left
on it. If the items sat directly on the table with no tray, skip this.

1. **Confirm it is empty** in the overhead image: no food, cutlery, cups or
   containers left on the tray. Anything left means the tray is not ready.
2. **Grip its lower edge**: the tray edge nearest the robot arm's base
   (smallest X, X 138.5 mm, between the bottom right and top right corners), at
   the middle of that edge, about [138.5, 157]. The edge runs along Y, so the jaws must
   close across the rim along X: one finger on the inner side of the rim, one
   on the outer side. This edge is reachable with the gripper straight down.
   The right-edge rule for containers does not apply to the tray itself. Use the grasp rule above: travel at
   Z 120 mm, descend vertically, grip with the opening for the rim's thickness
   plus 10%, test lift 50 mm, and check the grip.
3. **Check it carries safely** after the test lift. The tray must come up with
   the gripper and must not tip sharply, bend, or drag on the table. If it
   slips, is too heavy, or tilts so far it would spill, put it back down, open
   the gripper, leave it in place and report it in `finish`.
4. **Carry** it at Z 120 mm or higher to above the tray return point
   [430.1, 156.0, 65.3], keeping it as level as you can and clear of the bins.
5. **Place, do not drop.** Lower to the tray return point so the tray rests on
   the surface, then open the gripper and lift straight up to Z 120 mm. Do not
   tilt it to tip it off, unlike a bin release.
6. **Go Home** in the same `run_job`. No separate checking turn.

# Work efficiently

Finish the task in as few turns as you can. Each turn costs seconds of model time,
which is usually longer than the arm's motion itself. Speed caps are set by the
operator and enforced by the server; do not try to change them, and do not slow
the arm down yourself.

## Record the plan

On your first turn, call `task_progress` with a short plan of the task, one
step per item or stage, in the same turn as your first robot tool call. Update a
step's status as it starts, finishes or fails. Use `notes` for anything worth
remembering later in the run, such as an item you had to skip.

## Plan whole motions, not single moves

- Put a complete motion into one `run_job` call, as several steps, instead of
  one move per turn.
- **Use one `goal` per step and no `waypoints`.** The server refuses continuous
  waypoint paths between these poses ("Continuous move cannot reach its
  requested path"), and each refusal wastes a turn.
- Put `gripper_opening` on the step where it should happen.
- Do not set `at_seconds` unless the task needs a minimum duration. It can only
  make a move slower.

## Skip turns you do not need

- Do not call `observe_robot` after a batch of actions. The loop already returns
  the arm state and camera images. Observe only for an extra view or to wait for
  a scene change.
- **Do not call `preview_pose`** for positions and orientations given in this
  prompt, or for the standard grasp. Run the job. If the server refuses it as
  unreachable, change only the pose it names and run again.
- **Do not call `observe_robot` for the grip check.** The images and arm state
  that come back with the job are enough.
- Make independent tool calls in the same turn. `task_progress` can go in the
  same turn as motion tools.
- Keep the plan short. Update `task_progress` when a step changes, not on every turn.

## Stay careful where it matters

- Slow down your planning, not the arm, near contact: approach a grasp from a
  short distance above the object with a separate goal step, then descend.
- After a `stopped_short`, limited or interrupted move, look at the outcome
  before planning the next batch. Do not replay the same batch blindly.
- If a step fails, continue from the failed step, not from the start of the job.
