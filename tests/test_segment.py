"""대상 분리 백엔드 시험"""
import platform

import cv2
import numpy as np
import pytest

import segment


def outlined_blob():
    img = np.full((800, 800, 3), 255, np.uint8)
    cv2.ellipse(img, (400, 420), (230, 200), 0, 0, 360, (90, 170, 240), -1)
    cv2.ellipse(img, (400, 420), (230, 200), 0, 0, 360, (0, 0, 0), 14)
    cv2.circle(img, (330, 380), 18, (0, 0, 0), -1)
    cv2.circle(img, (470, 380), 18, (0, 0, 0), -1)
    return img


def test_onnx_mask_on_drawn_character(monkeypatch):
    monkeypatch.setattr(segment, "_backend", None)
    monkeypatch.setenv("DRAWBOT_SEG", "onnx")
    m = segment.foreground_mask(outlined_blob())
    assert segment.backend_name() == "onnx"
    ratio = (m > 0).mean()
    assert 0.1 < ratio < 0.6
    assert m[420, 400] > 0 and m[20, 20] == 0          # 가운데는 대상, 모서리는 배경


@pytest.mark.skipif(platform.system() != "Darwin", reason="맥 전용")
def test_backend_order_mac(monkeypatch):
    monkeypatch.setattr(segment, "_backend", None)
    monkeypatch.delenv("DRAWBOT_SEG", raising=False)
    assert segment.backend_name() == "apple-vision"
