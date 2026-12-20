# Task: clear the tray

Empty the tray area. Every container in the tray is cleaned of food and then
thrown into the trash bin. Cutlery goes into the utensils cutlery container.
Only items inside the tray's tape border are part of this task. The trash bin
and the utensils cutlery container are never moved.

## Procedure

1. **Survey.** From the overhead image, list every item inside the tray and
   record it in the task plan with `task_progress`, one step per item. Ignore
   anything outside the tape border. Write each item as its kind and what it
   holds, for example "burger box: banana peel pieces inside" or "paper cup:
   empty".
2. **Order the work.** Do cutlery first, then containers with food in them,
   then empty containers. Moving cutlery first clears the way, and an empty
   container is one pick.
3. **For each container, one at a time:**
   1. **Check for food residue.** Look inside it in the overhead image. Residue
      means any food left on or in it: scraps, peel, crusts, sauce-covered
      wrappers. A cup counts as having residue if anything is visible inside.
   2. **Remove the residue.** Pick each piece and drop it into the trash bin,
      one piece per `run_job` (see below).
   3. **Check again.** Look at the container again. Repeat step 2 until no
      residue you can pick up is left.
   4. **Check the bin fit before lifting the container.** Compare its widest
      dimension with the clear inside opening of the trash bin. If it is wider
      than the opening, spans the opening, or you cannot see enough of the
      opening to judge, leave the container in the tray, note why with
      `task_progress`, mark it failed, and continue. Do not lift it over the
      bin, test-drop it, fold it, or push it through.
   5. If it fits, throw the container away into the trash bin, using its grasp
      below. Mark it done only when the release succeeds; if a later image shows
      it outside the bin, resolve it safely or mark it failed.
4. **Return the tray.** When nothing is left on the tray, return the empty
   tray to the tray return area (see "Returning the tray" in the system prompt).
   Do not move it while anything is still on it.
5. **Finish.** Move to Home and inspect the whole work area. Call `finish` with
   `succeeded` only when the tray is clear, the empty tray has been returned
   (when present), and every discarded object is inside its correct bin. If an
   item from the tray remains on the tray, beside a bin, or on the floor, call
   `finish` with `failed` and list what remains and why. A clear tray alone is
   not a successful finish.

## How to grasp each item

The gripper cannot close around a whole box, cup or plate. Grip a thin wall,
rim or edge instead, with one finger on each side of it.

| Item | Grasp | Notes |
| --- | --- | --- |
| Food pieces (peel, scraps) | Pinch across the narrowest thick fold or stem from above. | Soft/flat pieces (peels, wrappers) compress easily: descend low enough to pinch underneath them, close fully, and if a grasp misses, inspect the wrist view to reason whether to go lower or rotate the jaws before retrying. Inside a box, descend in the middle, away from the walls. |
| Burger box (open clamshell) | Pinch the top edge of its right side wall (smallest Y); use the upright lid's edge only if the right wall is blocked. | Empty it first. If the open box will not fit through the trash bin opening, report it rather than forcing it. |
| Paper cup | Pinch the rim at its right edge (smallest Y): one finger inside the cup, one outside, jaws closing across the rim wall. | Light and tips over easily. Approach from directly above the rim, not from the side. |
| Plate | Pinch the raised edge on its right side (smallest Y). | A flat plate may need the edge lifted first; report it if the edge is too low to grip. |
| Bowl | Pinch the rim at its right edge, like a cup. | |
| Wooden or metal fork, knife, spoon | Pinch the handle across its narrow width, near the middle. | Goes to the utensils cutlery release point, not the trash bin. |

Grasp height is the height of the part you pinch: the wall's top edge for a rim
grasp, or just above the table for a flat item. The server's surface guard
stops moves that come too close to the table; if a grasp is limited by it, pick
a higher grasp point.

## One item, two jobs

Pick up and drop each item in exactly two `run_job` calls, with the grip check
between them. Do not split them further into separate turns for aligning,
checking gaps or narrowing the grip. Fill in the grasp point.

**Job 1: grab and test lift**

1. Goal: directly above the grasp point at travel height Z 120 mm, travel
   orientation from "Orientations to use", `gripper_opening` for the target's width plus 10% (from the
   gripper opening table in the system prompt).
2. Goal: straight down to the grasp height, same X and Y, `approach: down` (or
   the smallest tilt that reaches) and jaw yaw so the jaws close across the
   wall, rim or handle.
3. Goal: same pose, `gripper_opening` 0 (close).
4. Goal: straight up 50 mm from the grasp height, same X, Y and orientation.
   The job ends here.

**Check the grip** as described in the system prompt: wrist camera, overhead
image and measured `gripper_opening`. Only continue when the item is clearly
held and lifted. Otherwise retry job 1 with an adjusted grasp.

**Job 2: carry, release, go Home** (one `run_job`)

5. Lift straight up to Z 120 mm or higher, then carry to directly above the
   release point and lower to it, with the orientations from "Orientations
   to use", one goal per step: trash bin
   [411.9, -159.0, 90.3], or for cutlery the utensils cutlery container
   [198.6, -204.1, 83.1].
6. Same pose, open the gripper at least 0.3 wider than the grasp opening.
7. Immediately return straight to Home using a joint-space goal ONLY:
   `{"goal": {"joints_degrees": [-28.2, -26.9, -22.3, 102.4, -86.1]}, "max_joint_speed_degrees_per_second": 143}`
   (same job, no extra pause or intermediate waypoint; do NOT use Cartesian
   `position_mm` for Home because IK yaw limits can trigger `pose_limited`).

Do not spend a turn checking the drop. Go on to the next item; act only if the
next turn's images show the item outside the bin.

Do not survey the workspace with arm moves. The bins are at the release points in
the Workspace section. Find the items from the camera images; the overhead
camera already shows the whole table.

## Rules

- Clean a container fully before moving it. Never throw a container into the
  trash bin with food still in it, unless the residue cannot be picked up (see below).
- Work on one item at a time, in the order you planned.
- If the grip check after job 1 fails, the grasp missed or slipped: adjust the
  grasp point, height or yaw and retry job 1. Never start job 2 without a
  passed grip check.
- If a piece of residue is too small, flat or sticky to grasp after two
  attempts, leave it, note it with `task_progress` and throw the container away
  with it.
- If a container is too large or heavy to grasp, or would not fit through the
  trash bin opening, do not force it. Leave it in the tray, note why, and
  continue with the others. Report it in `finish`.
- If an item tips over or slides, look again before the next grasp: its
  position has changed.
- If a grasp slips or an item drops outside a bin, look at where it landed.
  Recover it only when it is clearly on the table and a direct overhead grasp
  and retreat stay clear of bin walls, cables, electronics and other items. Do
  not reach down beside or into a bin to chase a dropped item. If an oversized
  container lands on the table beside the bin, leave it there and report it;
  repeated attempts do not make it fit. If it fell on the floor, note it and
  continue.
- If you cannot tell whether a container still has residue, look from
  another camera with `observe_robot` before deciding.
