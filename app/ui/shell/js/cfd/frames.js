// The pictures of a sudden start in time (T31; CFD-09, UX-CF5; ADR-034 decision 20). Recorder: while the graphics card works, the state goes to the engine whenever the solver's clock has passed one of the wanted times;
// the solver's steps are the same with and without it. Frames: the stored pictures of the shown result, one quantity at a time, worked out by the engine from the stored states (api/t31_frames.py).
import { unpack } from "./solver.js";

export class Recorder {
  /** times: the wanted times in the solver's units; send(U, time, iteration) -> promise. */
  constructor(times, send) { Object.assign(this, { times, send, next: 0, due: 1, count: 0, failed: "", busy: null, seen: null }); }

  /** After n iterations. due: iterations until the next look at the clock. */
  async after(solver, n) {
    this.due -= n;
    if (this.due > 0) return;
    if (this.next >= this.times.length || this.failed) { this.due = Infinity; return; }
    const [t, step] = await solver.clock();
    if (t >= this.times[this.next]) {
      while (this.next < this.times.length && this.times[this.next] <= t) this.next++;
      await this.busy;                                                          // one on its way at a time
      if (!this.failed) {
        const U = await solver.state();
        this.busy = this.send(U, t, solver.iterations).then(() => { this.count++; }, (e) => { this.failed = (e.info && e.info.message) || String(e.message || e); });
      }
    }
    const left = this.next < this.times.length ? this.times[this.next] - t : 0, it = solver.iterations, was = this.seen;
    this.seen = [it, step];
    const grows = was && it > was[0] ? Math.max(0, (step - was[1]) / (it - was[0])) : 0;                       // steps that become longer would carry the run past the wanted time; at first no further than the run already is
    const more = grows * left > 1e-6 * step * step ? (Math.sqrt(step * step + 2 * grows * left) - step) / grows : left / Math.max(step, 1e-30);
    this.due = this.next < this.times.length ? Math.max(1, Math.min(it, Math.ceil(more - 1e-3))) : Infinity;
  }

  async end() { await this.busy; }
}

/** One quantity of every stored picture. low, high: the range of the colours for all of them. In each picture 99 % of the cells lie in its own range; of those the ends that 19 of 20 pictures keep are taken: a shock that
 *  runs together on the axis for a moment would otherwise leave the rest in one colour. */
export class Frames {
  /** about: GET /v1/cfd/frames; get(path) -> promise of bytes. */
  constructor(about, get) { Object.assign(this, { about, get, id: about.id, count: about.count, times: about.times_s, iterations: about.iterations, sets: new Map(), asked: 0 }); }

  has(name) { const s = this.sets.get(name); return !!s && s.got === this.count; }
  set(name) { return this.sets.get(name); }

  /** Fetches a quantity, block by block; onPart(share) after each. Resolves to its set, or to null when another one was asked for meanwhile. */
  async load(name, onPart = () => {}) {
    const mine = ++this.asked;
    let s = this.sets.get(name);
    if (!s) { s = { name, q: new Array(this.count), lows: [], highs: [], low: 0, high: 1, got: 0 }; this.sets.set(name, s); }
    while (s.got < this.count) {
      const { head, arrays } = unpack(await this.get(`/v1/cfd/frames/field?id=${this.id}&name=${name}&first=${s.got}&count=${this.count - s.got}`)), n = head.rows * head.columns;
      if (head.first === s.got) {                                              // not fetched twice when two loads run side by side
        for (let k = 0; k < head.count; k++) {
          s.q[head.first + k] = arrays.q.subarray(k * n, (k + 1) * n);
          s.lows.push(head.ranges[k][2]); s.highs.push(head.ranges[k][3]);
        }
        s.got += head.count;
        const sorted = (a) => [...a].sort((x, y) => x - y), n5 = Math.floor(0.05 * s.got);
        s.low = sorted(s.lows)[n5]; s.high = sorted(s.highs)[s.got - 1 - n5];
      }
      onPart(s.got / this.count);
      if (mine !== this.asked) return null;
    }
    for (const k of [...this.sets.keys()]) if (k !== name && this.sets.size > 2) { this.sets.delete(k); break; }      // two at most: one takes up to 50 MB
    return s;
  }

  /** The picture at or before a time, seconds. */
  before(t) { let k = 0; while (k + 1 < this.count && this.times[k + 1] <= t * (1 + 1e-12)) k++; return k; }
}
