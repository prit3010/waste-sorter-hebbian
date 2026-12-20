# Task: sort the tray automatically

Sort every item inside the tray into its destination, one item at a time, until
nothing sortable is left. Work on your own: do not stop to ask between items.
Only items inside the tray corners are part of this task. The trash bin and the
utensils cutlery container are never moved.

## Sorting rules

| Kind | Examples | Destination |
| --- | --- | --- |
| Food waste | Peel, scraps, bones, crusts, used tissue, food wrappers | Trash bin release point |
| Cutlery | Fork, spoon, knife, chopsticks | Utensils cutlery release point |
| Cup | Paper or plastic cup, emptied first | Trash bin release point |
| Food container | Plate, bowl, burger box, takeaway box, emptied first | Trash bin release point |
| Anything else | Phone, keys, bag, anything not from a meal, liquid spills | Leave it in place; report it in `finish` |

## 1. Know exactly what you are picking

**Survey.** From the overhead image, list every item inside the tray. Give each
one an ID made of its kind and a number, for example `fork-1`, `fork-2`,
`food-1`, `cup-1`, `box-1`. For each, note its estimated position as [X, Y] in
mm, what it is lying on or in, and its destination. Record the list in the plan
with `task_progress`, grouped by kind (see step 2).

**Name the target before every pick.** Each grab job's `purpose` names exactly
one target by ID, position and destination, for example:
`Pick fork-2 at [210, 150] for the utensils container`. Pick only that item.
Never pick something you have not identified.

**Confirm it at the grip check.** The wrist camera must show the item you named.
If the jaws hold a different item, or an extra item of another kind, put it
back down where it was, open the gripper and re-plan. If you cannot tell what
an item is, call `observe_robot` once for a fresh view. If it is still unclear,
leave it, mark it `unknown` in the notes and continue.

## 2. Keep the same things together

- **Work kind by kind.** Finish every item of one kind before starting the next.
  Order: cutlery, then food waste (loose pieces first, then pieces inside
  containers), then cups, then food containers. Cutlery first clears the way;
  containers last because they must be empty.
- **Same kind, same place.** Drop every item of one kind at the same release point,
  so they end up together in the bin.
- **Same kind side by side may go together.** Two items of the same kind lying
  touching and parallel, such as a pair of chopsticks or two forks, may be picked
  in one grasp if their combined width plus 10% fits between the jaws. Name both in the
  `purpose`, for example `Pick chopsticks-1 and chopsticks-2 together`.
- **Never mix kinds in one grasp.** Food stuck to a fork counts as part of the
  fork.
- **Keep counts.** After each drop, mark the item done in the plan. At the end of
  each kind, note how many went where, for example `3 cutlery to utensils`.

## 3. Pick and drop each item

Use the grasp rule and heights from the system prompt: travel at Z 120 mm,
descend vertically, grip, test lift 50 mm, check, then carry and release.

**Job 1: grab and test lift**

1. Goal: above the grasp point at Z 120 mm, travel orientation from
   "Orientations to use",
   `gripper_opening` for the target's width plus 10% (from the gripper opening
   table in the system prompt).
2. Goal: straight down to the grasp height, same X and Y, `approach: down` (or
   the smallest tilt that reaches), jaw yaw across the part you grip.
3. Goal: same pose, `gripper_opening` 0.
4. Goal: straight up 50 mm. The job ends here.

**Grip check**, as in the system prompt, plus: the item held is the one named
in the `purpose`.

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

## How to grasp each kind

The gripper cannot close around a whole box, cup or plate. Grip a thin wall, rim
or edge instead, one finger on each side of it.

| Kind | Grasp | Grasp height |
| --- | --- | --- |
| Fork, spoon, knife | Across the handle's narrow width, near the middle | Just above the table |
| Chopsticks | Across both sticks together, near the middle, if they lie side by side; otherwise one at a time | Just above the table |
| Food piece | From above across its narrowest thick fold or stem | Low enough to pinch underneath soft/flat pieces; if a grasp misses, inspect the wrist view to reason whether to lower Z or rotate the jaws; inside a box, descend in the middle, away from the walls |
| Cup | The rim at its right edge (smallest Y): one finger inside, one outside | The rim top, up to 70 mm, slight tilt allowed |
| Plate, bowl | The raised edge or rim on its right side (smallest Y) | The edge top |
| Burger box | The top of its right side wall (smallest Y); the upright lid's edge only if that wall is blocked | The edge top, up to 70 mm |

## 4. Loop until the tray is empty

After each kind is done, look at the tray again in the overhead image. Items
can move when a neighbour is picked. Add any newly visible item to the plan
with a new ID and sort it with its kind. When nothing sortable is left inside
the tray:

1. Return the empty tray to the tray return area (see "Returning the tray" in
   the system prompt). Skip this if anything sortable is still on the tray.
2. Move to Home.
3. Look at the tray area once more.
4. Call `finish` with `succeeded` if the tray is empty, or `failed` if anything
   sortable is left. Give the counts per kind and destination, and list
   anything left with the reason.

## Rules

- Empty a container fully, as part of the food waste group, before throwing it
  away.
- After two failed grasps on the same item, leave it, note why and continue with
  the next item. Do not end the whole task because of one item.
- If an item tips over or slides, update its position before the next grasp.
- If an item falls outside a bin onto the table, pick it up again. If it fell
  on the floor, note it and continue.
- Stop the run and call `finish` with `failed` if the arm reports a fault, a
  stop, or an uncertain motion outcome.
