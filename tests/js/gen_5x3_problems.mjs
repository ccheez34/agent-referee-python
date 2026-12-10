// Produces tests/review-5x3-js-problems.json: the JS client's own answers (verifyReviewOutcome's problems and
// verifySignature) for every case in tests/review-5x3-vectors.json, with no tier asked and with each 5x3 tier asked.
// The Python tests must match them word for word. Run again whenever either file changes:
//
//   node tests/js/gen_5x3_problems.mjs ..\agent-referee-client\src\index.mjs tests\review-5x3-vectors.json tests\review-5x3-js-problems.json
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [clientPath, vectorsPath, outPath] = process.argv.slice(2);
const { verifyReviewOutcome, verifySignature } = await import(pathToFileURL(resolve(clientPath)).href);
const vx = JSON.parse(readFileSync(vectorsPath, "utf8"));
const out = { generated_by: "tests/js/gen_5x3_problems.mjs", client: "agent-referee-client 0.13.0", cases: {} };
for (const c of vx.cases) {
  const opts = { task: c.given.task, pieces: c.given.pieces };
  out.cases[c.id] = {
    signed: await verifySignature(c.receipt, [vx.public_key]),
    problems: (await verifyReviewOutcome(c.receipt, opts)).problems,
    "problems_as_review-5x3": (await verifyReviewOutcome(c.receipt, { ...opts, tier: "review-5x3" })).problems,
    "problems_as_review-5x3-max": (await verifyReviewOutcome(c.receipt, { ...opts, tier: "review-5x3-max" })).problems,
  };
}
writeFileSync(outPath, JSON.stringify(out, null, 2) + "\n");
