// Export a T4 case from app/ui/gpu/cases.js as JSON for the NumPy reference (tools/t4/euler_ref.py).
// Usage: node tools/t4/export_case.mjs <case> <out.json> [preset | ni nj]
import { writeFileSync } from 'node:fs';
import { buildCase, exportCase } from '../../app/ui/gpu/cases.js';

const [name, out, a, b] = process.argv.slice(2);
const opt = a && b ? { ni: +a, nj: +b } : a ? { preset: a } : {};
const cs = buildCase(name, opt);
writeFileSync(out, JSON.stringify(exportCase(cs)));
console.log(`${cs.name}: ${cs.grid.ni} x ${cs.grid.nj} -> ${out}`);
