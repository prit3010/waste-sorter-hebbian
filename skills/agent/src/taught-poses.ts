import type { RobotToolCall, RuaClient } from "hebbian-rua";
import { z } from "zod";
import type { ToolSpec } from "./providers/types.js";
import { evidence, verifyTransfer } from "./sorting-skills.js";

export const stations = ["A", "UTENSILS", "TRASH", "Home"] as const;
export type Station = (typeof stations)[number];
export const taughtPose = z.strictObject({
  position: z.array(z.number()).length(3),
  quaternion: z
    .array(z.number())
    .length(4)
    .refine((q) => Math.abs(Math.hypot(...q) - 1) < 0.001),
});
export type TaughtPose = z.infer<typeof taughtPose>;
export const poseMap = z.partialRecord(z.enum(stations), taughtPose);
export type PoseMap = z.infer<typeof poseMap>;
export const taughtRoute = z.strictObject({
  robot: z.string().min(1),
  arm: z.string().min(1),
  destination: z.enum(["A", "UTENSILS", "TRASH"]),
  drop: taughtPose,
  home: taughtPose.optional(),
});
export type TaughtRoute = z.infer<typeof taughtRoute>;

export function previewTarget(pose: TaughtPose) {
  return {
    position: pose.position,
    orientation: { kind: "quaternion" as const, quaternion: pose.quaternion },
  };
}
export function millimetres(pose: TaughtPose) {
  return pose.position.map((value) => Math.round(value * 10000) / 10);
}

export const MOVE_TAUGHT = "move_to_taught_pose";
export function taughtTool(route: TaughtRoute): ToolSpec {
  const targets = route.home
    ? [route.destination, "Home"]
    : [route.destination];
  return {
    name: MOVE_TAUGHT,
    description: `Use alone for the final clear approach to ${route.destination} at ${millimetres(route.drop)} mm after visually confirming the grasp, destination and entire path. Move to safe clearance first using run_job. This moves only, preserving the grip. Verify arrival over the correct bin before releasing separately. ${route.home ? `Home at ${millimetres(route.home)} mm is optional after verified release with empty jaws.` : ""} Stop if the layout changed or clearance is uncertain.`,
    parametersSchema: {
      type: "object",
      properties: {
        target: { type: "string", enum: targets },
        clearance_verified: { type: "boolean" },
        visual_evidence: {
          type: "string",
          enum: [...evidence],
          description:
            "From fresh images: lifted_with_jaws requires the same target moving with the jaws clear of its support. released_inside_bin requires empty jaws and the target visibly inside the correct bin. Otherwise uncertain.",
        },
        grasp_verified: {
          type: "boolean",
          description: "True for verified pickup, false for empty return.",
        },
      },
      required: [
        "target",
        "clearance_verified",
        "grasp_verified",
        "visual_evidence",
      ],
      additionalProperties: false,
    },
  };
}

const moveInput = z.strictObject({
  target: z.enum(stations),
  clearance_verified: z.literal(true),
  grasp_verified: z.boolean(),
  visual_evidence: z.enum(evidence),
});
export async function taughtJob(
  route: TaughtRoute,
  call: RobotToolCall,
  connection: RuaClient,
  revision: number | undefined,
  signal?: AbortSignal,
): Promise<RobotToolCall | string> {
  const parsed = moveInput.safeParse(call.arguments);
  if (!parsed.success)
    return "Taught move requires confirmed clearance and grasp status.";
  const input = parsed.data;
  const home = input.target === "Home";
  const pose = home ? route.home : route.drop;
  if (
    !pose ||
    (!home && input.target !== route.destination) ||
    !verifyTransfer(home, input.grasp_verified, input.visual_evidence)
  )
    return "Taught move does not match the destination or grasp status.";
  return checkedPoseJob(
    route,
    input.target,
    pose,
    call,
    connection,
    revision,
    signal,
  );
}

export async function checkedPoseJob(
  route: TaughtRoute,
  target: Station,
  pose: TaughtPose,
  call: RobotToolCall,
  connection: RuaClient,
  revision: number | undefined,
  signal?: AbortSignal,
): Promise<RobotToolCall | string> {
  const id = crypto.randomUUID();
  const preview = await connection.previewPoses(
    { arm: route.arm, poses: [{ id, pose: previewTarget(pose) }] },
    signal,
  );
  const answer = preview.results.find((result) => result.id === id)?.answer;
  if (
    answer?.status !== "projected" ||
    answer.projection.outcome.kind !== "projected" ||
    !answer.projection.outcome.within_tolerance
  )
    return "Taught pose is no longer reachable. Check Teach Mode.";
  const state = await connection.state();
  const arm = state.arms.find((candidate) => candidate.arm === route.arm);
  if (
    state.robot !== route.robot ||
    !arm ||
    arm.mode !== "holding" ||
    arm.active_command ||
    arm.interlocks.length ||
    arm.fault ||
    arm.revision !== revision ||
    !arm.sampled_unix_nano ||
    Math.abs(Date.now() - Number(arm.sampled_unix_nano) / 1e6) > 1500
  )
    return "Taught move requires fresh matching arm feedback and an idle arm.";
  signal?.throwIfAborted();
  return {
    id: call.id,
    name: "run_job",
    arguments: {
      purpose: `Move to taught ${target}`,
      steps: [
        {
          goal: {
            position_mm: millimetres(pose),
            orientation: { quaternion: pose.quaternion },
          },
          max_joint_speed_degrees_per_second: 20,
        },
      ],
    },
  };
}
