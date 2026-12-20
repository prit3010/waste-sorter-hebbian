// Image coordinates identify a target only. Rua plans motion in the arm frame.
const handle =
  "Grip across the exposed handle near its balance point. Keep the jaws away from the working end.";
const grips = {
  cup: "Confirm the cup is empty and fits the bin. Pinch a sturdy exposed rim gently, keeping the cup upright.",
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
    "Combine clear approach waypoints only when no intermediate check is needed. Test lift slightly when clear. Verify the item moves with the jaws and clears its support before transport. Stop on slipping or uncertain contact.",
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
