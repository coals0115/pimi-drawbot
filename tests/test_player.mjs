// 체험판 재생기 시험 (node tests/test_player.mjs). 실패하면 종료 코드 1
import { Player } from "../web/public/player.js";
import assert from "node:assert/strict";

// 원점 → (20,20) 펜 든 이동 → 내림 → 네모 → 올림 → (60,60) 이동 → 내림 → 선 → 올림 → 원점
const tl = [
  [0, 0, 0, 0], [1, 20, 20, 0], [1.2, 20, 20, 1], [2, 60, 20, 1], [3, 60, 60, 1], [4, 20, 60, 1],
  [5, 20, 20, 1], [5.2, 20, 20, 0], [6, 60, 60, 0], [6.2, 60, 60, 1], [7, 90, 90, 1], [7.2, 90, 90, 0],
  [8, 0, 0, 0],
];
const result = { timeline: tl, travel_mm_s: 100, paths: [], paper: [210, 297], info: { seconds: 8 } };
let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log("ok", name); };

t("진행률은 0→100 으로 단조 증가하고 끝나면 done", () => {
  const p = new Player(result);
  p.start(0);
  let last = -1;
  for (let ms = 0; ms <= 9000; ms += 100) {
    const s = p.state(ms);
    assert.ok(s.progress >= last);
    last = s.progress;
  }
  assert.equal(p.state(9000).status, "done");
  assert.equal(p.state(9000).progress, 100);
});

t("보간 위치와 펜 상태", () => {
  const p = new Player(result);
  p.start(0);
  const s = p.state(2500);                 // 2-3초: (60,20)→(60,60) 가운데
  assert.deepEqual([s.x, s.y, s.pen], [60, 40, 1]);
  assert.equal(p.state(5600).pen, 0);      // 펜 든 이동 중
});

t("바로 멈춤: 위치가 고정되고 펜을 든 것으로 보인다, 재개하면 이어서", () => {
  const p = new Player(result);
  p.start(0);
  p.pause(2500);
  const a = p.state(2500), b = p.state(6000);
  assert.equal(b.status, "paused");
  assert.deepEqual([a.x, a.y], [b.x, b.y]);
  assert.equal(b.pen, 0);
  p.resume(6000);
  assert.ok(Math.abs(p.state(6100).t - 2.6) < 1e-9);
});

t("이 선 끝나고 멈춤: 다음 펜 올림 지점에서 선다", () => {
  const p = new Player(result);
  p.start(0);
  p.pauseAtStrokeEnd(2500);
  assert.equal(p.state(3000).status, "pausing");
  const s = p.state(20000);
  assert.equal(s.status, "paused");
  assert.equal(s.t, 5.2);
  assert.equal(s.pen, 0);
  p.resume(20000);
  assert.equal(p.state(29000).status, "done");
});

t("취소: 펜을 들고 원점으로 간 뒤 cancelled", () => {
  const p = new Player(result);
  p.start(0);
  p.cancel(3000);                          // (60,60) 에서 취소 → 원점까지 84.85mm ÷ 100mm/s = 0.85초
  const mid = p.state(3400);
  assert.equal(mid.status, "returning");
  assert.equal(mid.pen, 0);
  const end = p.state(4000);
  assert.equal(end.status, "cancelled");
  assert.deepEqual([end.x, end.y], [0, 0]);
});

t("속도 4배면 같은 시간에 4배 진행", () => {
  const p = new Player(result, { speed: 4 });
  p.start(0);
  assert.ok(Math.abs(p.state(500).t - 2) < 1e-9);
});

t("그린 선분: 지금 시각까지 펜 내린 구간만", () => {
  const p = new Player(result);
  p.start(0);
  const segs = p.drawnSegments(p.state(2500).t);
  assert.deepEqual(segs.at(-1), [[60, 20], [60, 40]]);
  assert.ok(segs.every(s => s.length === 2));
});

t("새 그림으로 바꾸면 이전 재생과 섞이지 않는다", () => {
  const a = new Player(result);
  a.start(0);
  const b = new Player({ ...result, timeline: [[0, 0, 0, 0], [1, 10, 0, 1]] });
  b.start(5000);
  assert.equal(b.state(5500).x, 5);
  assert.equal(a.state(5500).status, "drawing");
});

console.log(`${pass} passed`);
