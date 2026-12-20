import { useState } from "react";
import { Button } from "@/components/ui/button.js";
import type { WasteItem } from "../../../../agent/src/waste.js";

interface Scan {
  tray: { x: number; y: number }[] | null;
  preview: string;
  cameraMs: number;
  detectionMs: number;
  items: WasteItem[];
}

export function WasteSorter({
  cameras,
  browserKey,
  onScanStart,
  onDraft,
}: {
  cameras: string[];
  browserKey: (provider: "openai") => string | undefined;
  onScanStart: () => void;
  onDraft: (task: string, bin: WasteItem["bin"]) => void;
}) {
  const [choice, setChoice] = useState("");
  const camera = cameras.includes(choice)
    ? choice
    : (cameras.find((name) => name.includes("overhead")) ?? cameras[0]);
  return (
    <details className="rounded-xl border border-border p-3 text-sm">
      <summary className="cursor-pointer font-medium">Waste sorting</summary>
      {camera ? (
        <div className="mt-3 grid gap-3">
          <select
            aria-label="Sorting camera"
            className="rounded-md border bg-background p-2"
            value={camera}
            onChange={(event) => {
              onScanStart();
              setChoice(event.target.value);
            }}
          >
            {cameras.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
          <p>GPT-6.3 Astra detects tray items and runs sorting tasks.</p>
          <ScanPanel
            apiKey={browserKey("openai")}
            key={camera}
            camera={camera}
            onScanStart={onScanStart}
            onDraft={onDraft}
          />
        </div>
      ) : (
        <p>Enable a camera in run settings to scan.</p>
      )}
    </details>
  );
}

function ScanPanel({
  apiKey,
  camera,
  onScanStart,
  onDraft,
}: {
  camera: string;

  apiKey: string | undefined;
  onScanStart: () => void;
  onDraft: (task: string, bin: WasteItem["bin"]) => void;
}) {
  const [scan, setScan] = useState<Scan>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function classify() {
    onScanStart();
    setBusy(true);
    setError("");
    setScan(undefined);
    try {
      const response = await fetch(
        `/api/waste/classify/${encodeURIComponent(camera)}?provider=openai`,
        {
          method: "POST",
          headers: apiKey ? { "X-Model-Api-Key": apiKey } : {},
        },
      );
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail);
      setScan(data);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Scan failed.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Button type="button" disabled={busy} onClick={classify}>
        {busy ? "Scanning…" : "Scan waste"}
      </Button>
      {error && <p role="alert">{error}</p>}
      {scan && (
        <>
          <div className="relative">
            <img
              className="w-full rounded-lg"
              src={scan.preview}
              alt={`Scanned frame from ${camera}`}
            />
            {scan.tray && (
              <svg
                className="absolute inset-0 size-full pointer-events-none"
                viewBox="0 0 1000 1000"
                preserveAspectRatio="none"
              >
                <title>TRAY pickup boundary</title>
                <polygon
                  points={scan.tray.map((p) => `${p.x},${p.y}`).join(" ")}
                  fill="none"
                  stroke="#ffd23f"
                  strokeWidth="3"
                  vectorEffect="non-scaling-stroke"
                />
              </svg>
            )}
            {scan.items.map((item) => (
              <div
                key={item.id}
                className="absolute border-2 border-teal-400"
                style={{
                  top: `${item.top / 10}%`,
                  left: `${item.left / 10}%`,
                  width: `${(item.right - item.left) / 10}%`,
                  height: `${(item.bottom - item.top) / 10}%`,
                }}
              >
                <span className="bg-teal-400 px-1 text-black">{item.id}</span>
              </div>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">
            Camera {scan.cameraMs} ms · Detection {scan.detectionMs} ms
          </p>
          <p role="status">
            {!scan.tray
              ? "TRAY boundary unclear. Show the label and all four corners, then scan again."
              : scan.items.length
                ? "Check the yellow TRAY outline and suggested bin. Approving a label creates a draft. Review it below and press Send to move the robot."
                : "No items fully inside TRAY."}
          </p>
          {scan.items.map((item) => {
            const task = item.task ?? item.approvalTask;
            return (
              <div key={item.id} className="grid gap-1 border-t pt-2">
                <strong>
                  {item.id}. {item.item} · {item.location}
                </strong>
                <p className="font-medium">{item.bin}</p>
                <div className="grid gap-1 text-sm">
                  <p>
                    Classification confidence ·{" "}
                    <strong>{item.classificationConfidence}</strong>
                  </p>
                  <p className="text-muted-foreground">
                    {item.classificationReason}
                  </p>
                  <p>
                    Graspability · <strong>{item.graspability}</strong>
                  </p>
                  <p className="text-muted-foreground">{item.graspReason}</p>
                </div>
                <p className="text-xs text-muted-foreground">{item.skill}</p>
                {!task && (
                  <p className="text-sm">
                    Pickup blocked. Check the item and scan again.
                  </p>
                )}
                {task && (
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() =>
                      onDraft(
                        `Waste sorting — Camera: ${camera}. ${task}`,
                        item.bin,
                      )
                    }
                  >
                    {item.approvalTask
                      ? `Approve ${item.item} → ${item.bin}`
                      : "Draft sorting task"}
                  </Button>
                )}
              </div>
            );
          })}
        </>
      )}
    </>
  );
}
