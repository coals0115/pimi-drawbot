// 가짜 기계 재생기 — 서버가 준 시간표(timeline)를 따라 펜을 움직인다. 브라우저와 node 시험이 같이 쓴다.
//
// timeline 원소: [t 초, x mm, y mm, pen(1=내림)]. 이웃한 두 원소 사이는 직선으로 보간한다.
// 시각 t 는 서버가 GRBL planner 식(가속·꺾임 감속·펜 기다림)으로 계산한 「실제 기계 기준」 시각이다.
// 모든 메서드는 now(밀리초)를 받는다. 화면에서는 performance.now(), 시험에서는 정해진 숫자를 넣는다.

export class Player {
  constructor(result, { speed = 1 } = {}) {
    this.tl = result.timeline;
    this.total = this.tl.length ? this.tl[this.tl.length - 1][0] : 0;
    this.travel = result.travel_mm_s || 80;     // 취소 뒤 원점으로 갈 때 속도 mm/s
    this.speed = speed;
    this.status = "ready";                       // ready·drawing·pausing·paused·returning·cancelled·done
    this.t = 0;                                  // 지금 시각 (기계 기준 초)
    this.last = null;                            // 마지막으로 시계를 맞춘 now
    this.stopAt = null;                          // 「이 선 끝나고 멈춤」으로 설 시각
    this.ret = null;                             // 원점으로 돌아가기 {from:[x,y], start, dur}
  }

  setSpeed(speed, now) { this._advance(now); this.speed = speed; }

  start(now) { this.status = "drawing"; this.t = 0; this.last = now; this.stopAt = null; this.ret = null; }

  pause(now) {
    if (this.status !== "drawing" && this.status !== "pausing") return false;
    this._advance(now);
    this.status = "paused";
    this.stopAt = null;
    return true;
  }

  pauseAtStrokeEnd(now) {
    if (this.status !== "drawing") return false;
    this._advance(now);
    const end = this._nextPenUp(this.t);
    if (end === null || end <= this.t) { this.status = "paused"; return true; }
    this.stopAt = end;
    this.status = "pausing";
    return true;
  }

  resume(now) {
    if (this.status !== "paused" && this.status !== "pausing") return false;
    this.last = now;
    this.stopAt = null;
    this.status = "drawing";
    return true;
  }

  cancel(now) {
    if (!["drawing", "pausing", "paused"].includes(this.status)) return false;
    this._advance(now);
    const p = this._at(this.t);
    const dist = Math.hypot(p.x, p.y);
    this.ret = { from: [p.x, p.y], start: now, dur: (dist / this.travel) * 1000 / this.speed };
    this.status = "returning";
    return true;
  }

  // 지금 상태 {t, x, y, pen, progress(0-100), remaining(기계 기준 초), status}
  state(now) {
    this._advance(now);
    if (this.status === "returning") {
      const k = this.ret.dur > 0 ? Math.min(1, (now - this.ret.start) / this.ret.dur) : 1;
      const [fx, fy] = this.ret.from;
      if (k >= 1) this.status = "cancelled";
      return this._pack({ x: fx * (1 - k), y: fy * (1 - k), pen: 0 });
    }
    if (this.status === "cancelled") return this._pack({ x: 0, y: 0, pen: 0 });
    const p = this._at(this.t);
    if (this.status === "paused") p.pen = 0;     // 멈춘 동안은 펜을 든 것으로 보여 준다
    return this._pack(p);
  }

  // 시각 t 까지 펜을 내리고 지나간 선분들 [[x0,y0],[x1,y1]] (지금 그리는 선분은 지금 위치까지)
  drawnSegments(t) {
    const out = [];
    for (let i = 1; i < this.tl.length; i++) {
      const a = this.tl[i - 1], b = this.tl[i];
      if (a[0] >= t) break;
      if (!(a[3] && b[3]) || (a[1] === b[1] && a[2] === b[2])) continue;
      if (b[0] <= t) { out.push([[a[1], a[2]], [b[1], b[2]]]); continue; }
      const k = (t - a[0]) / (b[0] - a[0]);
      out.push([[a[1], a[2]], [a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k]]);
    }
    return out;
  }

  // ---------- 안쪽 ----------
  _advance(now) {
    if (this.last === null || now === undefined) return;
    if (this.status === "drawing" || this.status === "pausing") {
      this.t += ((now - this.last) / 1000) * this.speed;
      if (this.status === "pausing" && this.t >= this.stopAt) { this.t = this.stopAt; this.status = "paused"; }
      if (this.t >= this.total) { this.t = this.total; this.status = "done"; }
    }
    this.last = now;
  }

  _nextPenUp(t) {
    for (let i = 1; i < this.tl.length; i++) {
      const a = this.tl[i - 1], b = this.tl[i];
      if (b[0] >= t && a[3] === 1 && b[3] === 0) return b[0];
    }
    return null;
  }

  _at(t) {
    const tl = this.tl;
    if (!tl.length) return { x: 0, y: 0, pen: 0 };
    let lo = 0, hi = tl.length - 1;              // t 보다 크거나 같은 첫 원소
    while (lo < hi) { const m = (lo + hi) >> 1; if (tl[m][0] < t) lo = m + 1; else hi = m; }
    const b = tl[lo];
    if (lo === 0 || b[0] === t) return { x: b[1], y: b[2], pen: b[3] };
    const a = tl[lo - 1];
    const k = (t - a[0]) / (b[0] - a[0]);
    const moving = a[1] !== b[1] || a[2] !== b[2];
    return { x: a[1] + (b[1] - a[1]) * k, y: a[2] + (b[2] - a[2]) * k, pen: moving ? (a[3] && b[3]) : b[3] };
  }

  _pack(p) {
    const progress = this.status === "done" ? 100 : (this.total ? (100 * this.t) / this.total : 0);
    return { t: this.t, x: p.x, y: p.y, pen: p.pen, progress, remaining: Math.max(0, this.total - this.t),
             status: this.status };
  }
}
