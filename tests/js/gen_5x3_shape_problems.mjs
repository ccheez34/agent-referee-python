// Produces tests/review-5x3-shape-js-problems.json: receipts made from tests/review-5x3-vectors.json with one shape
// changed (efforts empty, null, a list or text; a model that isn't text), each with the JS client's own answer
// (verifyReviewOutcome's problems). The Python tests must match them word for word. Run again whenever either changes:
//
//   node tests/js/gen_5x3_shape_problems.mjs ..\agent-referee-client\src\index.mjs tests\review-5x3-vectors.json tests\review-5x3-shape-js-problems.json
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [clientPath, vectorsPath, outPath] = process.argv.slice(2);
const { verifyReviewOutcome } = await import(pathToFileURL(resolve(clientPath)).href);
const vx = JSON.parse(readFileSync(vectorsPath, "utf8"));
const base = (id) => structuredClone(vx.cases.find((c) => c.id === id));
const shapes = [
  ["5x3-efforts-empty", "valid-5x3", (p) => { p.reviewers.efforts = {}; }],
  ["5x3-efforts-null", "valid-5x3", (p) => { p.reviewers.efforts = null; }],
  ["max-efforts-list", "valid-5x3-max", (p) => { p.reviewers.efforts = Object.values(p.reviewers.efforts); }],
  ["max-efforts-text", "valid-5x3-max", (p) => { p.reviewers.efforts = "high"; }],
  ["max-model-not-text", "valid-5x3-max", (p) => { p.reviewers.models[2] = 5; }],
];
const out = { generated_by: "tests/js/gen_5x3_shape_problems.mjs", client: "agent-referee-client 0.13.0", cases: [] };
for (const [id, from, change] of shapes) {
  const c = base(from);
  const payload = c.receipt.payload;
  change(payload);
  const opts = { task: c.given.task, pieces: c.given.pieces };
  out.cases.push({ id, from, payload, given: c.given, problems: (await verifyReviewOutcome(payload, opts)).problems });
}
writeFileSync(outPath, JSON.stringify(out, null, 2) + "\n");
console.log(out.cases.map((c) => `${c.id}: ${JSON.stringify(c.problems)}`).join("\n"));
