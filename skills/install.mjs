// Run from the target Rua checkout. Apply all changes together or none.
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmdirSync, unlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const flags = process.argv.slice(2);
if (flags.some(flag => !["--check", "--reverse"].includes(flag))) {
  throw new Error("Usage: node path/to/skills/install.mjs [--check] [--reverse]");
}
const files = [
  "agent/src/classify-waste.ts",
  "agent/src/prepare-pickup.ts",
  "agent/src/sorting-skills.ts",
  "agent/src/taught-poses.ts",
  "agent/src/waste.ts",
  "agent/tests/waste.test.ts",
  "viewer/src/features/agent/waste-sorter.tsx",
  "viewer/src/features/control/teach-mode.tsx",
];
const read = path => readFileSync(new URL(path, import.meta.url), "utf8").replaceAll("\r\n", "\n");
if (execFileSync("git", ["rev-parse", "--show-prefix"], {encoding:"utf8"}).trim() ||
    !readFileSync("examples/typescript/agent/src/tools.ts","utf8").includes("PROMPTS_DIRECTORY")) {
  throw new Error("Run at the Rua repository root after applying load-prompt-files.patch.");
}
let patch = read("../patches/sorting-skills.patch");
for (const file of files) {
  const path = "examples/typescript/" + file;
  const lines = read(file).trimEnd().split("\n");
  patch += [
    `diff --git a/${path} b/${path}`,
    "new file mode 100644",
    "--- /dev/null",
    `+++ b/${path}`,
    `@@ -0,0 +1,${lines.length} @@`,
    ...lines.map(line => "+" + line),
    "",
  ].join("\n");
}
const temp = mkdtempSync(join(tmpdir(), "rua-skills-"));
const filename = join(temp, "install.patch");
try {
  writeFileSync(filename, patch);
  execFileSync("git", ["apply", ...flags, filename], { stdio: "inherit" });
} finally {
  unlinkSync(filename);
  rmdirSync(temp);
}
console.log(flags.includes("--check") ? "Patch check passed." :
  flags.includes("--reverse") ? "Sorting skills removed." : "Sorting skills installed. Rebuild the viewer.");
