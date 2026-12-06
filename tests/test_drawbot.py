"""선 정리·시간 계산 시험 (기계 없이)"""
import numpy as np
import pytest

import drawbot as db
import motion


def rand_paths(n=80, seed=0):
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        start = rng.uniform(20, 180, 2)
        steps = rng.normal(0, 2, (rng.integers(3, 30), 2)).cumsum(0)
        out.append(start + steps)
    return out


def test_optimize_keeps_drawing_and_reduces_travel():
    paths = rand_paths()
    greedy = db.order_paths(paths)
    opt = db.optimize(paths)
    # 그리는 길이는 그대로 (잇기는 0.3mm 안쪽 끝점만)
    assert db.path_length(opt) == pytest.approx(db.path_length(paths), rel=0.01)
    assert db.pen_up_length(opt) <= db.pen_up_length(greedy) + 1e-6


def test_merge_lines_joins_touching_ends():
    p = [np.array([[0.0, 0], [10, 0]]), np.array([[10.1, 0], [20, 0]]), np.array([[30.0, 0], [40, 0]])]
    m = db.merge_lines(p, 0.3)
    assert len(m) == 2
    assert db.path_length([max(m, key=len)]) == pytest.approx(20.0, abs=1e-6)   # 10 + 틈 0.1 + 9.9


def test_merge_lines_flips():
    p = [np.array([[0.0, 0], [10, 0]]), np.array([[20.0, 0], [10.1, 0]])]
    m = db.merge_lines(p, 0.3)
    assert len(m) == 1 and len(m[0]) == 4


def test_two_opt_not_worse_than_greedy():
    g = db.order_paths(rand_paths(150, seed=3))
    assert db.pen_up_length(db.two_opt(g)) <= db.pen_up_length(g) + 1e-6
    assert sorted(len(p) for p in db.two_opt(g)) == sorted(len(p) for p in g)


def test_optimize_without_vpype(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "vpype", None)
    monkeypatch.setitem(sys.modules, "vpype_cli", None)
    paths = rand_paths()
    opt = db.optimize(paths)
    assert db.pen_up_length(opt) < db.pen_up_length(paths)


def test_smooth_keeps_endpoints_and_shape():
    t = np.linspace(0, np.pi, 200)
    stair = np.round(np.column_stack([100 * np.cos(t), 100 * np.sin(t)]))     # 픽셀 계단
    sm = db.smooth(stair.astype(np.float32), closed=False)
    assert np.allclose(sm[0], stair[0]) and np.allclose(sm[-1], stair[-1])
    assert np.abs(sm - stair).max() < 1.5                                       # 1.5px 안에서만 움직임


def test_gcode_uses_machine_pen_commands():
    cfg = db.machine.load("does-not-exist.json")
    cfg["pen"]["mode"] = "z"
    g = db.make_gcode([np.array([[10.0, 10.0], [20.0, 10.0]])], cfg)
    assert any(ln.startswith("G1 Z") for ln in g) and not any(ln.startswith("M3") for ln in g)
    cfg["pen"]["mode"] = "servo"
    g = db.make_gcode([np.array([[10.0, 10.0], [20.0, 10.0]])], cfg)
    assert "M3 S1000" in g and "M5" in g


def test_estimate_straight_line_matches_trapezoid():
    # 100mm 를 3000mm/min(50mm/s), 가속 500 으로: 가속 0.1s(2.5mm) + 등속 95mm(1.9s) + 감속 0.1s = 2.1s
    ends = motion.estimate(["G1 X100 F3000"], accel=500, max_rate=5000)
    assert ends[-1] == pytest.approx(2.1, abs=0.01)


def test_estimate_corner_slows_down():
    straight = motion.estimate(["G1 X50 F3000", "G1 X100 F3000"], accel=500)[-1]
    corner = motion.estimate(["G1 X50 F3000", "G1 X50 Y50 F3000"], accel=500)[-1]
    assert corner > straight          # 직각에서는 속도를 줄인다


def square_paths():
    return [np.array([[20.0, 20], [60, 20], [60, 60], [20, 60], [20, 20]])]


def test_timeline_monotonic_and_matches_estimate():
    cfg = db.machine.load("does-not-exist.json")
    g = db.make_gcode(square_paths(), cfg)
    tl = db.timeline(g, cfg)
    ts = [r[0] for r in tl]
    assert all(b >= a for a, b in zip(ts, ts[1:]))
    assert ts[-1] == pytest.approx(db.estimate_seconds(g, cfg), abs=0.01)
    down = [(r[1], r[2]) for r in tl if r[3] == 1]
    for corner in [(60, 20), (60, 60), (20, 60)]:
        assert corner in down
    assert tl[-1][1:] == [0.0, 0.0, 0]                      # 원점, 펜 올림으로 끝


def test_result_json_small_and_complete():
    import json
    import cv2
    img = np.full((800, 800, 3), 255, np.uint8)
    rng = np.random.default_rng(1)
    for _ in range(30):
        c = tuple(int(v) for v in rng.integers(80, 720, 2))
        cv2.circle(img, c, int(rng.integers(15, 60)), (0, 0, 0), 4)
    obj = {"name": "object", "conf": 1.0, "mask": (img[:, :, 0] < 128).astype(np.uint8) * 255,
           "ink": None, "kind": "illustration"}
    r = db.result_json(img, obj, "detail")
    for k in ("info", "paper", "paths", "timeline", "detected", "travel_mm_s"):
        assert k in r
    assert r["detected"].startswith("data:image/jpeg;base64,")
    assert len(json.dumps(r)) < 4_000_000


def test_trace_keeps_short_bridge_between_junctions_and_drops_specks():
    """갈림길 사이 짧은 선(발·몸이 맞닿는 곳)은 남기고, 외딴 잡티만 버린다"""
    sk = np.zeros((60, 60), np.uint8)
    sk[5:55, 10] = 255                     # 왼쪽 세로선
    sk[5:55, 17] = 255                     # 오른쪽 세로선
    sk[30, 11:17] = 255                    # 둘을 잇는 6px 다리
    sk[50:53, 40] = 255                    # 외딴 3px 잡티
    lines = db.trace_lines(sk, min_px=10)
    pts = np.vstack([p for p, _ in lines])
    assert any((pts == [13, 30]).all(1))   # 다리가 남았다
    assert not any((pts[:, 0] == 40))      # 잡티는 버렸다
    # 갈림길에서 끊기지 않는다: 다리 선의 양 끝이 세로선에 닿는다
    bridge = [p for p, _ in lines if any((p == [13, 30]).all(1))][0]
    ends = {tuple(bridge[0]), tuple(bridge[-1])}
    assert any(e[0] == 10 for e in ends) and any(e[0] == 17 for e in ends)


def test_short_path_touching_others_survives_mm_filter():
    long_a = np.array([[20.0, 20], [20, 80]])
    short_b = np.array([[20.0, 50], [21.5, 50]])          # 1.5mm, 긴 선 가운데에 붙음
    lonely = np.array([[100.0, 100], [101, 100]])         # 1mm, 혼자
    kept = db.drop_lonely_short([long_a, short_b, lonely], 3.0)
    assert len(kept) == 2 and any(np.allclose(k, short_b) for k in kept)


def test_smooth_small_closed_loop_keeps_order():
    """점이 몇 개 안 되는 작은 고리도 점 순서가 섞이지 않는다 (예전: 비스듬한 선이 그어짐)"""
    t = np.linspace(0, 2 * np.pi, 8, endpoint=False)
    p = np.c_[np.cos(t), np.sin(t)].astype(np.float32) * 3 + 50
    q = db.smooth(p, True, 4.0)
    assert len(q) == len(p)
    assert np.linalg.norm(np.diff(q, axis=0), axis=1).max() < 3.0


def test_solid_ink_fills_thick_line_and_keeps_thin_line():
    """굵은 선은 속을 채워 여러 겹으로, 펜보다 가는 선은 가운데 한 줄로"""
    import cv2
    ink = np.zeros((800, 800), np.uint8)
    cv2.circle(ink, (300, 400), 200, 255, 20)          # 굵은 고리 (종이에서 약 4mm 굵기)
    cv2.line(ink, (600, 100), (750, 700), 255, 1)       # 가는 선
    paths = db.solid_ink_paths(ink)
    closed = [p for p, c in paths if c]
    opened = [p for p, c in paths if not c]
    assert len(closed) >= 6                             # 고리 안팎 테두리 + 속 채움 여러 겹
    assert opened and max(len(p) for p in opened) > 100  # 가는 선은 한 줄로 남는다
