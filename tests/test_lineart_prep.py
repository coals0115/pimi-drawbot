"""선화 모델 앞단 손질(lineart.prepare)"""
import numpy as np

import lineart


def test_head_shoulders_square_inside_image():
    x0, y0, x1, y1 = lineart.head_shoulders((1000, 800, 3), (300, 200, 100, 100))
    assert 0 <= x0 < x1 <= 800 and 0 <= y0 < y1 <= 1000
    assert x1 - x0 == y1 - y0 == 260                       # 얼굴 100px × 2.6
    assert x0 < 300 and x1 > 400 and y0 < 200 and y1 > 300  # 얼굴이 범위 안


def test_prepare_crops_to_face_and_whitens(monkeypatch):
    img = np.full((600, 400, 3), 60, np.uint8)             # 어두운 배경
    mask = np.zeros((600, 400), np.uint8)
    mask[100:500, 100:300] = 255
    monkeypatch.setattr(lineart, "face_box", lambda im: (150, 120, 100, 100))
    out, m = lineart.prepare(img, mask)
    assert out.shape[:2] == m.shape == (260, 260)
    assert out[2, 2].min() > 240                            # 대상 밖은 흰색
    assert out[130, 130].max() < 120                        # 대상 안은 그대로 어두움


def test_prepare_without_face_keeps_size(monkeypatch):
    img = np.full((300, 200, 3), 128, np.uint8)
    monkeypatch.setattr(lineart, "face_box", lambda im: None)
    out, m = lineart.prepare(img, None)
    assert out.shape == img.shape and m is None


def test_prepare_off(monkeypatch):
    img = np.zeros((50, 50, 3), np.uint8)
    monkeypatch.setenv("DRAWBOT_PREP", "0")
    out, _ = lineart.prepare(img, None)
    assert out is img
