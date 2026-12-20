# Workspace

The table has fixed areas at known positions. Positions are `position_mm` in
the server world frame: +X forward from the base, +Y left, +Z up, and Z = 0 is
the table top. Use these positions directly. Do not move the arm to search for
the bins.

| Name | Position (mm) | What it is |
| --- | --- | --- |
| Trash bin drop point | [472.4, -18.7, 228.3] | Above the opening of the trash bin, a transparent plastic container in front of the arm. Food and discarded items go here. |
| Utensils cutlery drop point | [209.7, -209.0, 249.3] | Above the opening of the utensils cutlery container, a transparent plastic container to the right of the arm. Forks, knives and spoons go here. |
| Home | [110.0, -15.2, 533.2] | High, clear pose above the base. Start and end a task here, and move here to get the arm out of the camera's view of the table. |

- **Tray**: an area on the table to the left of the arm (+Y side), marked out
  with masking tape and labelled "TRAY" on the tape. Items to work on are placed
  here. Find its tape border and the items in it from the camera images.

Layout, seen from above with the arm's base nearest the viewer: the trash bin
is straight ahead, the utensils cutlery container is to the right, and the tray
is to the left. The tape lines on the table mark these areas. Labels on the tape
and paper signs, such as a sheet marked "A", are markers, not items.

Everything outside the tray is out of scope unless a task says otherwise: cups,
boxes, cutlery, chopsticks or food on other parts of the table belong to someone
else. Never pick them up. Cables run along the back left of the table and a
laptop sits at the back right: keep the arm and any held item clear of them.

The trash bin and the utensils cutlery container are part of the setup. Never
pick them up, move them or treat them as items to clear. Both are transparent,
so they are hard to see in the images: trust the positions above.

To drop something into a bin, carry it at or above the drop point's height and
go to the drop point, then open the gripper there. Do not descend below the
drop point's height near a bin, so the arm and the held item clear the rim.

## Grasp from the top, straight down

Pick up every item, in every task, from directly above:

1. **Hover.** Move to 60 mm above the grasp point with `approach: down`, the jaw
   yaw set so the jaws close across the part you will grip, and the gripper
   open (`gripper_opening` 0.8).
2. **Descend vertically.** Move straight down to the grasp height, keeping
   `approach: down` and the same jaw yaw. Only Z changes; X and Y stay the same.
3. **Grip.** Close the gripper (`gripper_opening` 0) at that pose.
4. **Lift vertically.** Move straight back up before moving sideways.

Never approach an item from the side or sweep sideways near the table: it
pushes items over. Put all four steps in the same `run_job` as the carry and
release.

Straight down reaches grasp points near the table up to about 270 mm from the
shoulder axis at [38.8, 0] (horizontal distance). Farther out, or if a preview or
move reports that `approach: down` cannot reach the grasp point, keep the hover-descend-lift
pattern but let the solver tilt the approach as little as possible. Note it with
`task_progress`.

## Dropping into a bin

At a drop point, do not request `approach: down`. Leave the orientation out, or
use `approach: forward`, and let the solver choose. The trash bin drop point is
out of reach with the gripper pointing down: the arm reaches it with the
gripper pointing forward.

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

- Put a complete motion into one `run_job` call: several steps, each with
  waypoints, instead of one move per turn.
- Use waypoints for every point the arm only passes through. Make a point the
  `goal` of its own step only where the arm must stop, such as before a grasp or
  a release. Every stop adds settling time.
- Attach `gripper_opening` to a waypoint or step so the gripper moves during the
  arm motion, instead of in a separate step.
- Do not set `at_seconds` unless the task needs a minimum duration. It can only
  make a move slower.

## Skip turns you do not need

- Do not call `observe_robot` after a batch of actions. The loop already returns
  the arm state and camera images. Observe only for an extra view or to wait for
  a scene change.
- Call `preview_pose` only when you genuinely cannot tell whether a pose is
  reachable. Do not preview poses you have already reached or previewed.
- Make independent tool calls in the same turn. `task_progress` can go in the
  same turn as motion tools.
- Keep the plan short. Update `task_progress` when a step changes, not on every turn.

## Stay careful where it matters

- Slow down your planning, not the arm, near contact: approach a grasp from a
  short distance above the object with a separate goal step, then descend.
- After a `stopped_short`, limited or interrupted move, look at the outcome
  before planning the next batch. Do not replay the same batch blindly.
- If a step fails, continue from the failed step, not from the start of the job.
