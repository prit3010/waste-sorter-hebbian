import type { ArmState } from "hebbian-rua";
import { useState } from "react";
import { Button } from "@/components/ui/button.js";
import {
  millimetres,
  type PoseMap,
  poseMap,
  previewTarget,
  type Station,
  stations,
  type TaughtPose,
  taughtPose,
} from "../../../../agent/src/taught-poses.js";
import { viewerFeedback } from "../../live-feedback.js";
import { serverConnection } from "../../viewer-connection.js";

function storageKey(robot: string, arm: string) {
  return `rua.teach.v1.${JSON.stringify([robot, arm])}`;
}
export function savedPoses(robot: string, arm: string): PoseMap {
  const raw = localStorage.getItem(storageKey(robot, arm));
  return raw ? poseMap.parse(JSON.parse(raw)) : {};
}
function display(pose: TaughtPose) {
  return `${millimetres(pose).join(", ")} mm`;
}
function canCapture(arm: ArmState) {
  return (
    arm.mode === "holding" &&
    !arm.active_command &&
    !arm.fault &&
    !arm.interlocks.length &&
    arm.tool &&
    arm.sampled_unix_nano &&
    viewerFeedback.hasRecentSample(arm.arm) &&
    arm.measured_joint_velocities.every((speed) => Math.abs(speed) < 0.05)
  );
}

export function TeachMode({
  robot,
  arm,
  locked,
}: {
  robot: string;
  arm: ArmState;
  locked: boolean;
}) {
  const [draft, setDraft] = useState<PoseMap>(() => {
    try {
      return savedPoses(robot, arm.arm);
    } catch {
      return {};
    }
  });
  const [validation, setValidation] = useState<
    Partial<Record<Station, string>>
  >({});
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const names = stations.filter((name) => draft[name]);
  const validated =
    names.length > 0 && names.every((name) => validation[name] === "Reachable");
  function change(name: Station, remove = false) {
    const next = { ...draft };
    if (remove) delete next[name];
    else {
      if (!canCapture(arm))
        return setMessage("Wait for fresh, stationary arm feedback.");
      const pose = taughtPose.safeParse({
        position: arm.tool?.position,
        quaternion: arm.tool?.quaternion,
      });
      if (!pose.success) return setMessage("Pose data unavailable.");
      next[name] = pose.data;
    }
    setDirty(true);
    setDraft(next);
    setValidation({});
    setMessage("Unsaved changes");
  }
  async function validate() {
    setBusy(true);
    setValidation({});
    setMessage("");
    const results: Partial<Record<Station, string>> = {};
    try {
      for (const name of names) {
        const pose = draft[name];
        if (!pose) continue;
        const answer = await serverConnection.preview(
          arm.arm,
          previewTarget(pose),
        );
        if (answer.status === "refused") results[name] = answer.detail;
        else {
          const outcome = answer.projection.outcome;
          results[name] =
            outcome.kind === "projected" && outcome.within_tolerance
              ? "Reachable"
              : (outcome.reason ?? "Outside tolerance");
        }
      }
      setValidation(results);
    } catch {
      setMessage("Preview unavailable. Check the arm connection and retry.");
    } finally {
      setBusy(false);
    }
  }
  function save() {
    try {
      localStorage.setItem(storageKey(robot, arm.arm), JSON.stringify(draft));
      setDirty(false);
      setMessage("Configuration saved in this browser.");
    } catch {
      setMessage("Browser storage unavailable. Configuration was not saved.");
    }
  }
  return (
    <details className="my-3 rounded-xl border border-border p-3 text-sm">
      <summary className="cursor-pointer font-medium">
        Teach Mode · {names.length}/4 positions
      </summary>
      <div className="mt-3 grid gap-3">
        <p>
          In Manual mode, position the empty gripper above each bin at release
          height. Capture Home at a clear observation pose. Capture and
          validation do not move the arm.
        </p>
        <p className="text-xs text-muted-foreground">
          {robot} · {arm.arm} · TRAY uses the overhead image
        </p>
        {arm.tool && (
          <p className="font-mono text-xs">Live XYZ {display(arm.tool)}</p>
        )}
        <fieldset className="grid gap-3" disabled={locked || busy}>
          {stations.map((name) => {
            const pose = draft[name];
            return (
              <div
                className="flex flex-wrap items-center justify-between gap-2 border-t pt-2"
                key={name}
              >
                <div>
                  <strong>{name}</strong>
                  <div className="font-mono text-xs">
                    {pose ? display(pose) : "Unassigned"}
                  </div>
                  {validation[name] && <span>{validation[name]}</span>}
                </div>
                <div className="flex gap-1">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    aria-label={`Capture ${name}`}
                    disabled={!canCapture(arm)}
                    onClick={() => change(name)}
                  >
                    {pose ? "Recapture" : "Capture"}
                  </Button>
                  {pose && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      aria-label={`Clear ${name}`}
                      onClick={() => change(name, true)}
                    >
                      Clear
                    </Button>
                  )}
                </div>
              </div>
            );
          })}
          <div className="flex flex-wrap gap-2">
            <Button
              variant="outline"
              type="button"
              disabled={!names.length}
              onClick={validate}
            >
              {busy ? "Checking…" : "Validate positions"}
            </Button>
            <Button
              type="button"
              disabled={!validated && !(dirty && names.length === 0)}
              onClick={save}
            >
              Save configuration
            </Button>
          </div>
        </fieldset>
        <p className="text-xs text-muted-foreground">
          Preview checks endpoint reachability. Check bin placement and path
          clearance before each run. Saved positions apply to new sorting
          drafts.
        </p>
        <p role="status">{message}</p>
      </div>
    </details>
  );
}
