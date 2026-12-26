import assert from "node:assert/strict";
import { structureTools } from "../build/tools/structure-tools.js";
import { withAnnotations } from "../build/tools/annotations.js";

const align = structureTools.find(({ name }) => name === "align_structural_framing");
assert.ok(align, "align_structural_framing must be registered in structure-tools");

// No framingIds means the whole view, so writing must be an explicit second call
// (user choice 2026-12-26).
const p = align.inputSchema.properties;
assert.equal(p.dryRun?.type, "boolean");
assert.equal(p.dryRun?.default, true, "preview is the default");
assert.match(align.description, /dryRun=false/, "must say how to write");
assert.match(align.description, /歸零/, "must say skipped ends lose their current extension");

// The call can still write, so it must not be advertised as read-only.
assert.equal(withAnnotations(align).annotations?.readOnlyHint, false);

console.log("framing align MCP contract: PASS");
