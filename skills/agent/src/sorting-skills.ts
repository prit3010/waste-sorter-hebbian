// Image coordinates identify a target only. Rua plans motion in the arm frame.
const handle =
  "Grip across the exposed handle near its balance point. Keep the jaws away from the working end.";
const grips = {
  cup: "Confirm the cup is empty and fits the bin. Pinch a sturdy exposed rim gently at its right edge (smallest world Y, facing the arm), keeping the cup upright.",
  fork: handle,
  spoon: handle,
  chopsticks:
    "Grip across the exposed middle of the selected stick or aligned pair. Avoid neighboring sticks.",
  "food waste":
    "Pinch a firm, isolated piece. Leave the dish and wrapper behind. Skip loose crumbs and liquids.",
};
type Box = readonly number[];

export function planPick(
  item: keyof typeof grips | "other",
  box: Box,
  neighbors: Box[],
) {
  if (item === "other")
    return {
      ok: false,
      reason: "No sorting destination for this item",
    } as const;
  const [t = 0, l = 0, b = 0, r = 0] = box;
  if (
    neighbors.some(
      ([top = 0, left = 0, bottom = 0, right = 0]) =>
        t <= bottom && top <= b && l <= right && left <= r,
    )
  )
    return { ok: false, reason: "Target touches another detection" } as const;
  return {
    ok: true,
    grip: grips[item],
    bin: item === "food waste" ? "TRASH" : "UTENSILS",
  } as const;
}

export function sortInstructions(grip: string, bin: string) {
  return [
    "Use fresh images to confirm the same target fully inside taped TRAY, outside all bins, with clear approach and destination. Stop if uncertain. Never substitute another item.",
    grip,
    "Before grasping, estimate the width in mm of the part you grip, along the jaw closing line, and open the gripper to that width plus 10% (at least 12 mm). Convert gap to gripper_opening with this estimated table: 0.1=12 mm, 0.2=24, 0.3=35, 0.4=45, 0.5=55, 0.6=63, 0.7=69, 0.8=75, 0.9=78, 1.0=80; pick the smallest opening that is wide enough. Never open so wide that a fingertip (about half the gap from the grasp point, along the closing line) would reach the tray edge: keep half the gap plus 10 mm inside the tray, turning the jaw yaw parallel to a nearby edge or gripping a part farther from it if needed. Release by opening at least 0.3 wider than the grasp opening (up to 1.0).",
    "To release, carry at Z 120 mm or higher to directly above the destination, lower to the taught destination with an explicit orientation, using one goal per step and no waypoints, open, then move Home in the same job. Do not spend a separate turn confirming the drop.",
    "Containers, including the bins and any cup, bowl or box, stand up to 70 mm above the table. Make every sideways move at Z 120 mm or higher, never below Z 100 mm, with an explicit tilted orientation (run_job requires one on every pose goal). Reach the grasp point by moving above it at Z 120 mm and descending vertically; never cut across a container wall.",
    "Keep gripper turning between -180 and 180 degrees: give jaw_yaw_degrees in -180..180 (subtract 360 from larger values), of the equivalent yaws theta and theta-180 pick the one closer to the current jaw yaw, never rotate more than 180 degrees in one move, and keep the wrist_roll joint within -180..180.",
    "Aim for the uneven jaws: jaw_yaw_degrees is the world direction of the tool X axis; the fixed finger stays at the tool position on that side and the moving finger opens by the full gap on the opposite side. Aim the tool at item centre + (gap/2)*(cos jaw_yaw, sin jaw_yaw) so the item sits centred between the open jaws. For the camera named overhead, convert normalized image coordinates (x across, y down, 0-1000) to robot mm with w = 1 - 0.00014980*x - 0.00040092*y, X = (-0.366403*x - 0.147252*y + 518.241)/w, Y = (0.042092*x + 0.624814*y - 341.382)/w; after a miss, re-locate the item from a fresh image instead of nudging the old target.",
    "Combine clear approach waypoints only when no intermediate check is needed. After closing the jaws, lift straight up 50 mm and end the job there. Before moving to any other position, check the wrist camera, the overhead image and the measured gripper_opening: the item must be between the fingertips, lifted off its support, with the jaws not fully closed. Only then transport it in a separate job. If it is missing or slipping, set it down, open the gripper and retry the grasp. Stop on uncertain contact.",
    `Verify the jaws are above the open interior of ${bin} before releasing separately. Verify empty jaws and the item inside the bin before reporting success or returning Home.`,
  ].join(" ");
}

export const evidence = [
  "lifted_with_jaws",
  "released_inside_bin",
  "uncertain",
] as const;
export function verifyTransfer(
  home: boolean,
  held: boolean,
  observation: (typeof evidence)[number],
) {
  return home
    ? !held && observation === "released_inside_bin"
    : held && observation === "lifted_with_jaws";
}
