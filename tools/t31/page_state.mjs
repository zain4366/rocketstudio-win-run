// The launch replay's own code (app/ui/shell/js/replay/state.js) without a browser, for tools/t31/parts.py (verify_T31 L2, L4):
//   node page_state.mjs <file>     the file: {doc: the answer of /v1/flight/replay with its attitude, times: [s]}
// prints one row per time: where the rocket is, where its nose points as it is drawn, and the propellant that is drawn in every motor.
import { readFileSync } from "node:fs";
import { grainAt, prepare, segmentAt, stateAt } from "../../app/ui/shell/js/replay/state.js";

const { doc, times } = JSON.parse(readFileSync(process.argv[2], "utf-8")), R = prepare(doc);
const rows = times.map((t) => {
  const S = stateAt(R, t);
  return {
    t, at: S.at, nose: S.frame.nose, noseUp: S.noseUp, hanging: S.hanging, known: S.attitudeKnown,
    grains: S.motors.map((q) => {
      const g = doc.grains[q.m.grain], since = Math.max(0, q.since);
      return { kind: g.kind, volume: grainAt(R, q).volume, pieces: grainAt(R, q).pieces, webs: g.kind === "own" ? g.segments.map((_, k) => segmentAt(g, k, since).web) : null };
    }),
  };
});
process.stdout.write(JSON.stringify(rows));
