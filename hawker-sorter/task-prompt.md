# Hawker tray sorter: viewer task prompt

Template used by `python3 sorter.py prompt`. Everything below the scissors line
is filled in with your recorded coordinates. Edit the wording freely; keep the
`{placeholders}`.

---8<---
You are clearing a hawker-centre food tray. Work slowly and carefully; a person is supervising.

WORKSPACE (world frame, millimetres, from the arm base: +X forward, +Y left, +Z up; table is Z=0)
- Input tray centre: {tray_center}. Items start inside this tray.
- Expected starting positions (grasp height), confirm each in the images before using it:
  tissue in mini bowl {slot_tissue}, small cup {slot_cup}, mini bowl {slot_bowl}, mini plate {slot_plate}.
- Release points: trash bin {trash}, cups zone {cups}, bowls zone {bowls}, plates zone {plates}.
- Travel height is Z={hover}. Pointing straight down, the arm cannot go much higher than this.
- Never target a point more than {max_reach} mm from the base horizontally, and never below Z=5.

SORTING RULES
- Tissue, napkins, wrappers and loose food go in the TRASH.
- Cups go to the CUPS zone, bowls to the BOWLS zone, plates to the PLATES zone.
- Order: trash items first, then cups, then bowls, then plates. Remove anything sitting inside
  a dish before moving that dish.

PROCEDURE
1. Observe with every camera. Use task_progress to list each item you see, its class, its
   estimated position and its destination. If the scene does not match the layout above, say so.
2. For each item:
   a. Preview a top-down pick pose at travel height above the item, then at grasp height.
      Pick cups, bowls and plates by their RIM, with the jaws closing across the rim.
   b. Open the gripper, move to travel height above the item, descend, close the gripper,
      lift back to travel height.
   c. Observe and confirm the item actually lifted with the gripper. A gripper that stopped
      closing is NOT proof of a grasp. If it did not lift, retry once with an adjusted position;
      after a second failure mark the item failed in task_progress and move on.
   d. Move to travel height above the destination release point, descend to the release point,
      open the gripper, lift back to travel height. Observe and confirm the item is in its zone.
3. When no items remain, observe the tray one last time, then rehome and call finish with
   succeeded only if the tray is empty and every item is in its zone; otherwise failed with
   the list of items left.

If anything unexpected happens (a collision, an item falling, a person's hand in view), stop
moving and finish with outcome unknown and a description.
