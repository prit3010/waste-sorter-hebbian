import { expect, test } from "vitest";
import { trayScan } from "../src/waste.js";

const tray = [
  { x: 100, y: 100 },
  { x: 900, y: 100 },
  { x: 800, y: 900 },
  { x: 200, y: 900 },
];
const cup = {
  item: "cup" as const,
  classificationConfidence: "high" as const,
  classificationReason: "Rolled rim",
  graspability: "clear" as const,
  graspReason: "Exposed rim",
  box_2d: [300, 300, 500, 500],
};
test("only complete boxes inside the taped quadrilateral can become tasks", () => {
  const items = [
    cup,
    ...[
      [50, 300, 90, 500],
      [100, 300, 200, 500],
      [600, 150, 800, 300],
      [250, 800, 500, 950],
    ].map((box_2d) => ({ ...cup, box_2d })),
  ];
  expect(trayScan({ tray, items }).items.map((item) => item.bin)).toEqual([
    "UTENSILS",
  ]);
});
test("missing and self-crossing outlines block sorting", () => {
  expect(trayScan({ tray: null, items: [cup] }).items).toEqual([]);
  expect(trayScan({ tray: [...tray].reverse(), items: [cup] }).items).toEqual(
    [],
  );
  expect(
    trayScan({
      tray: tray.toSpliced(1, 2, ...tray.slice(1, 3).reverse()),
      items: [cup],
    }).items,
  ).toEqual([]);
});

test.each([
  ["cup", "UTENSILS", "rim"],
  ["fork", "UTENSILS", "handle"],
  ["spoon", "UTENSILS", "handle"],
  ["chopsticks", "UTENSILS", "middle"],
  ["food waste", "TRASH", "firm"],
] as const)("plans the grip and destination for %s", (item, bin, grip) => {
  const planned = trayScan({ tray, items: [{ ...cup, item }] }).items[0];
  expect(planned?.bin).toBe(bin);
  expect(planned?.skill).toContain(grip);
  expect(planned?.task).toContain(grip);
  expect(planned?.task).toContain(`"${bin}"`);
});

test("a neighboring object even across the tray edge blocks the pick", () => {
  const neighbor = {
    ...cup,
    item: "fork" as const,
    box_2d: [50, 350, 300, 400],
  };
  expect(trayScan({ tray, items: [cup, neighbor] }).items).toMatchObject([
    { task: null, bin: "Manual review" },
  ]);
});

test("label approval drafts only an eligible target without copying vision text", () => {
  const item = trayScan({
    tray,
    items: [
      {
        ...cup,
        item: "food waste",
        classificationConfidence: "low",
        classificationReason: "untrusted text",
      },
    ],
  }).items[0];
  expect(item?.task).toBeNull();
  expect(item?.approvalTask).toContain('destination labeled "TRASH"');
  expect(item?.approvalTask).not.toContain("untrusted text");
});
test.each(["uncertain", "blocked"] as const)(
  "approval cannot bypass a %s grip",
  (graspability) => {
    const items = trayScan({
      tray,
      items: [{ ...cup, graspability, classificationConfidence: "medium" }],
    }).items;
    expect(items).toMatchObject([{ task: null, approvalTask: null }]);
  },
);
