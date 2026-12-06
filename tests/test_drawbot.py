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
