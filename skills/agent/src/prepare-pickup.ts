import type { RobotState, RobotToolCall, RuaClient } from "hebbian-rua";
import { z } from "zod";
import type { RevisedObservation } from "./observation.js";
import type { ToolSpec } from "./providers/types.js";
import {
  checkedPoseJob,
  millimetres,
  type TaughtRoute,
} from "./taught-poses.js";

export const PREPARE = "prepare_for_pickup";
const input = z.strictObject({
  action: z.enum(["ready", "home"]),
  fingertips_visible: z.boolean(),
  jaws_empty: z.boolean(),
  path_clear: z.boolean(),
  target_visible_in_tray: z.boolean(),
});
export function prepareTool(route: TaughtRoute): ToolSpec {
  return {
    name: PREPARE,
    description: `Call alone before pickup. Use current camera images to locate both fingertips of the selected arm, confirm empty jaws and verify the entire intended path. Choose ready (no movement) when the exact target is visible fully inside TRAY and the approach is clear. Only if a better observation pose is necessary, choose home for one empty move to ${route.home ? millimetres(route.home) : "unavailable"} mm with the entire sweep visibly clear. Recheck ready on the new images. Never infer clearance or visibility from coordinates. If unsure, finish failed with the obstruction.`,
    parametersSchema: z.toJSONSchema(input),
  };
}

export async function preparePickup(
  route: TaughtRoute,
  call: RobotToolCall,
  state: RobotState,
  observation: RevisedObservation,
  afterHome: boolean,
  connection: RuaClient,
  signal?: AbortSignal,
): Promise<string | RobotToolCall> {
  const parsed = input.safeParse(call.arguments);
  if (!parsed.success || !route.home)
    return "Check the preparation inputs and saved Home pose.";
  const check = parsed.data;
  if (
    !Object.values(observation.observation.cameras).some(
      (frame) => frame.length > 0,
    ) ||
    !check.fingertips_visible
  )
    return "Cannot see both fingertips. Check the wrist camera and overhead framing before retrying.";
  if (!check.jaws_empty || !check.path_clear)
    return "Cannot verify empty jaws and a clear path. Leave the arm stationary.";
  const arm = state.arms.find((a) => a.arm === route.arm);
  const revision = observation.revisions[route.arm];
  if (
    state.robot !== route.robot ||
    !arm?.tool ||
    arm.mode !== "holding" ||
    arm.active_command ||
    arm.fault ||
    arm.interlocks.length ||
    arm.revision !== revision ||
    !arm.sampled_unix_nano ||
    !(Math.abs(Date.now() - Number(arm.sampled_unix_nano) / 1e6) <= 1500)
  )
    return "Preparation requires fresh matching arm feedback, an idle arm and a measured tool pose.";
  const surface = state.surface_guard?.surface_height_meters;
  if (surface === undefined || !(Number(arm.tool.position[2]) > surface))
    return "Tool clearance above the table is unconfirmed. Check the starting pose in Manual mode.";
  // A completed job may still have stopped short of the requested pose.
  if (afterHome) {
    const actual = arm.tool.position;
    const error = Math.hypot(
      ...route.home.position.map((value, i) => value - Number(actual[i])),
    );
    if (!(error <= 0.01))
      return "Measured position is more than 10 mm from Home. Check the pose before pickup.";
  }
  if (check.action === "ready") {
    if (!check.target_visible_in_tray)
      return "Confirm the selected item inside TRAY before pickup.";
    return "ready";
  }
  if (afterHome || !(Number(route.home.position[2]) > surface))
    return "Cannot repeat Home or move to an uncleared Home pose.";
  return checkedPoseJob(
    route,
    "Home",
    route.home,
    call,
    connection,
    revision,
    signal,
  );
}
