import { z } from "zod";

import { planPick, sortInstructions } from "./sorting-skills.js";

export const observation = z.strictObject({
  item: z.enum(["food waste", "cup", "fork", "spoon", "chopsticks", "other"]),
  box_2d: z.array(z.number().int().min(0).max(1000)).length(4),
  classificationConfidence: z.enum(["high", "medium", "low"]),
  classificationReason: z.string().trim().min(1).max(240),
  graspability: z.enum(["clear", "uncertain", "blocked"]),
  graspReason: z.string().trim().min(1).max(240),
});

const point = z.strictObject({
  x: z.number().int().min(0).max(1000),
  y: z.number().int().min(0).max(1000),
});
export const scene = z.strictObject({
  tray: z.array(point).length(4).nullable(),
  items: z.array(observation),
});
type Point = z.infer<typeof point>;

function side(a: Point, b: Point, p: Point) {
  return (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x);
}

// Screen coordinates increase downwards. Clockwise edges have positive
// cross products for every point strictly inside a convex tray.
function inside(tray: Point[], corners: Point[]) {
  return tray.every((a, i) => {
    const b = tray[(i + 1) % tray.length];
    return b && corners.every((p) => side(a, b, p) > 0);
  });
}

export function trayScan({ tray, items }: z.infer<typeof scene>) {
  if (
    !tray?.every((a, i) => {
      const b = tray[(i + 1) % 4];
      const c = tray[(i + 2) % 4];
      return b && c && side(a, b, c) > 0;
    })
  )
    return { tray: null, items: [] };
  const contained = items.filter(({ box_2d }) => {
    const [top = 0, left = 0, bottom = 0, right = 0] = box_2d;
    return (
      top < bottom &&
      left < right &&
      inside(tray, [
        { x: left, y: top },
        { x: right, y: top },
        { x: right, y: bottom },
        { x: left, y: bottom },
      ])
    );
  });
  return { tray, items: routeItems(contained, items) };
}

function gridLocation({ box_2d }: z.infer<typeof observation>) {
  const [top = 0, left = 0, bottom = 0, right = 0] = box_2d;
  if (top >= bottom || left >= right) throw new Error("Invalid detection box");
  const row = Math.floor(((top + bottom) * 3) / 2000);
  const column = Math.floor(((left + right) * 3) / 2000);
  if (row === 1 && column === 1) return "center";
  return `${["top", "middle", "bottom"][row]} ${["left", "center", "right"][column]}`;
}

function routeItems(
  items: z.infer<typeof observation>[],
  detections: z.infer<typeof observation>[],
) {
  const locations = items.map(gridLocation);
  return items.map((item, index) => {
    const [top = 0, left = 0, bottom = 0, right = 0] = item.box_2d;
    const location = locations[index];
    const ambiguous = items.some(
      (other, i) =>
        i !== index && other.item === item.item && locations[i] === location,
    );
    const pick = planPick(
      item.item,
      item.box_2d,
      detections
        .filter((candidate) => candidate !== item)
        .map((candidate) => candidate.box_2d),
    );
    const block = !pick.ok
      ? pick.reason
      : ambiguous
        ? "Multiple similar items in this area"
        : item.graspability !== "clear"
          ? "A clear grip is required"
          : null;
    const bin = pick.ok && !block ? pick.bin : ("Manual review" as const);
    const task =
      !pick.ok || block
        ? null
        : `Sort one ${item.item} at the ${location} of the selected camera image (initial box [top,left,bottom,right] = [${item.box_2d.join(", ")}] on a 0–1000 image scale) to the destination labeled "${bin}". ${sortInstructions(pick.grip, pick.bin)}`;
    return {
      skill: block ?? (pick.ok ? pick.grip : pick.reason),
      ...item,
      location,
      id: index + 1,
      top,
      left,
      bottom,
      right,
      bin,
      task: item.classificationConfidence === "high" ? task : null,
      approvalTask:
        item.classificationConfidence !== "high" && task
          ? `Operator confirmed the item label only. ${task}`
          : null,
    };
  });
}

export type WasteItem = ReturnType<typeof routeItems>[number];
