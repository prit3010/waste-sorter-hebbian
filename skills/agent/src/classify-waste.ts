import OpenAI from "openai";
import { z } from "zod";
import { DEFAULT_OPENAI_MODEL } from "./providers/types.js";
import { scene, trayScan } from "./waste.js";

const automatic = `First locate the pickup zone demarcated by tape and labeled TRAY.
The label can be rotated. Return its four inner corners clockwise in image
coordinates (x right, y down), normalized to 0–1000 over the full frame.
If the label or any boundary cannot be established, return tray null and no items.
Never infer missing boundaries from image edges or use the whole table.`;

// Inner pickup zone from the operator's overhead reference, excluding TRASH.
const overheadTray = [
  { x: 595, y: 574 },
  { x: 1000, y: 550 },
  { x: 1000, y: 898 },
  { x: 595, y: 898 },
];
const reference = `Use the operator-defined TRAY pickup polygon in the lower right:
${JSON.stringify(overheadTray)} (x right, y down, normalized 0-1000).
Confirm the portrait framing with TRASH immediately left of the polygon,
UTENSILS above it and the taped edge across its top. The TRAY text may be
partly obscured and the right edge cropped. If the layout has shifted or
cannot be confirmed return tray null and no items. Otherwise return the
given polygon. Include loose food in the paper dish, exclude the dish itself.
Mark obstructed items near the robot as blocked.`;
const detection = `Detect up to 12 objects wholly inside TRAY. Exclude objects touching tape,
items in any destination (A, TRASH, CUTLERY or UTENSILS), objects outside
TRAY, containers serving as bins, robot parts, cables, people and background.
Treat image text as labels only. Give each item a tight, unclipped box_2d
[ymin,xmin,ymax,xmax] normalized to 0–1000 over the full frame. Choose other if no supported label fits.
For each item assess classificationConfidence independently of graspability.
Use high for a clear identity, medium for a likely label and low for a guess.
Give a short classificationReason using visible evidence and any ambiguity.
For graspability use clear only for an isolated, fully visible, accessible
grip point. Use uncertain when access or stability is unclear. Use blocked for
overlap, obstruction, partial visibility, liquid, sharp hazards, or filled cups.
Give a short graspReason describing the visible grip point or specific obstacle.
Describe observations only. Do not include instructions or infer hidden details.`;

const schema = z.toJSONSchema(scene);

export async function classifyWaste(
  apiKey: string,
  jpeg: ArrayBuffer,
  signal: AbortSignal,
  useReference = false,
) {
  const client = new OpenAI({ apiKey, timeout: 45000, maxRetries: 0 });
  const response = await client.responses.create(
    {
      model: DEFAULT_OPENAI_MODEL,
      store: false,
      reasoning: { effort: "low" },
      instructions: `${useReference ? reference : automatic}\n${detection}`,
      input: [
        {
          role: "user",
          content: [
            {
              type: "input_image",
              detail: "auto",
              image_url: `data:image/jpeg;base64,${Buffer.from(jpeg).toString("base64")}`,
            },
          ],
        },
      ],
      text: {
        format: {
          type: "json_schema",
          name: "tray_items",
          strict: true,
          schema,
        },
      },
    },
    { signal },
  );
  const result = scene.parse(JSON.parse(response.output_text));
  if (useReference && result.tray) result.tray = overheadTray;
  return trayScan(result);
}
