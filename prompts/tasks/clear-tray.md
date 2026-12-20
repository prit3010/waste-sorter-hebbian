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
   4. **Throw the container away** into the trash bin, using its grasp below.
   5. Mark the item done in the plan, then move to the next one.
4. **Finish.** When nothing is left inside the tray, move to Home, look at the
   tray once more and call `finish` with `succeeded`. If anything was left,
   call `finish` with `failed` and list what is left and why.

## How to grasp each item

The gripper cannot close around a whole box, cup or plate. Grip a thin wall,
rim or edge instead, with one finger on each side of it.

| Item | Grasp | Notes |
| --- | --- | --- |
| Food pieces (peel, scraps) | Pinch the piece from above, at its thickest part. | Soft pieces squash: close fully, then check it lifted. Inside a box, descend in the middle, away from the walls. |
| Burger box (open clamshell) | Pinch the edge of the upright lid, or the top edge of a side wall. | Empty it first. If the open box will not fit through the trash bin opening, report it rather than forcing it. |
| Paper cup | Pinch the rim: one finger inside the cup, one outside, jaws closing across the rim wall. | Light and tips over easily. Approach from directly above the rim, not from the side. |
| Plate | Pinch the raised edge. | A flat plate may need the edge lifted first; report it if the edge is too low to grip. |
| Bowl | Pinch the rim, like a cup. | |
| Wooden or metal fork, knife, spoon | Pinch the handle across its narrow width, near the middle. | Goes to the utensils cutlery drop point, not the trash bin. |

Grasp height is the height of the part you pinch: the wall's top edge for a rim
grasp, or just above the table for a flat item. The server's surface guard
stops moves that come too close to the table; if a grasp is limited by it, pick
a higher grasp point.

## One item, one turn

Pick up and drop each item in a single `run_job`. Do not split it into separate
turns for aligning, checking gaps, narrowing the grip or lifting. Steps 1 to 4
are the top-down grasp from the system prompt. Fill in the grasp point:

1. Goal: 60 mm above the grasp point, approach down, jaw yaw so the jaws close
   across the wall, rim or handle, `gripper_opening` 0.8.
2. Goal: straight down to the grasp height, same X, Y, `approach: down` and yaw.
3. Goal: same pose, `gripper_opening` 0 (close).
4. Lift straight up, then carry: a waypoint above the grasp point at Z 230 mm,
   and the goal at the trash bin drop point [472.4, -18.7, 228.3]. For cutlery,
   lift to Z 250 mm and use the utensils cutlery drop point
   [209.7, -209.0, 249.3]. Leave the orientation out on the drop-point goal.
5. Goal: same pose, `gripper_opening` 0.8 (release).

Check the camera images that come back after the job. Plan a correction only if
the grasp failed or the item fell outside the bin.

Do not survey the workspace with arm moves. The bins are at the drop points in
the Workspace section. Find the items from the camera images; the overhead
camera already shows the whole table.

## Rules

- Clean a container fully before moving it. Never throw a container into the
  trash bin with food still in it, unless the residue cannot be picked up (see below).
- Work on one item at a time, in the order you planned.
- After each job, check the images. If the item is still in the tray, the grasp
  missed: adjust the grasp point or yaw and retry.
- If a piece of residue is too small, flat or sticky to grasp after two
  attempts, leave it, note it with `task_progress` and throw the container away
  with it.
- If a container is too large or heavy to grasp, or would not fit through the
  trash bin opening, do not force it. Leave it in the tray, note why, and
  continue with the others. Report it in `finish`.
- If an item tips over or slides, look again before the next grasp: its
  position has changed.
- If a grasp slips or the item drops outside a bin, look at where it landed. If
  it is on the table, pick it up again. If it fell on the floor, note it and
  continue.
- If you cannot tell whether a container still has residue, look from
  another camera with `observe_robot` before deciding.
