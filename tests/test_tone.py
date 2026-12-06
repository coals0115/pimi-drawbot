"""「사진 그대로」(명암 지그재그) 시험: 어두운 곳만 그리고, 덮는 양이 사진 어둠을 따라가나"""
import cv2
import numpy as np
import pytest

import drawbot as db
import machine


def cfg(pen=0.3):
    c = machine.load()
    c["pen"]["width_mm"] = pen
    c["paper"].update(width=210, height=297, margin=15)
    return c


def coverage(paths, c, box, px=20):
    """종이 위 box(x0,y0,x1,y1 mm) 안에서 펜이 덮은 비율 (펜 굵기대로 그려서 잰다).
    OpenCV 굵기 t 선은 실제로 약 t+1 픽셀이라 1을 뺀다"""
    pw, ph = c["paper"]["width"], c["paper"]["height"]
    img = np.zeros((ph * px, pw * px), np.uint8)
    th = max(1, round(c["pen"]["width_mm"] * px) - 1)
    for p in paths:
        cv2.polylines(img, [np.round(p * px * 16).astype(np.int32)], False, 255, th, shift=4)
    x0, y0, x1, y1 = (int(v * px) for v in box)
    return float((img[y0:y1, x0:x1] > 0).mean())


def test_white_half_is_not_drawn():
    img = np.full((400, 400, 3), 255, np.uint8)
    img[:, :200] = 0                                   # 왼쪽 반 검정
    c = cfg()
    paths = db.tone_paths(img, c)
    pts = np.vstack(paths)
    mid = 15 + 180 / 2                                 # 그림이 종이 여백 안 가운데: x 15-195
    assert pts[:, 0].max() < mid + 2.0                 # 흰 오른쪽 반에는 선이 없다 (경계는 펜 굵기만큼 흐리게 해서 1-2mm 번짐)
    assert coverage(paths, c, (20, 70, mid - 5, 220)) > 0.8      # 검정 쪽은 거의 다 덮는다


@pytest.mark.parametrize("gray,lo,hi", [(200, 0.12, 0.35), (128, 0.38, 0.65), (40, 0.70, 1.0)])
def test_coverage_follows_darkness(gray, lo, hi):
    # 가운데 정사각형만 회색, 둘레는 흰색·검정 띠 (대비 늘리기가 회색을 끝으로 밀지 않게)
    img = np.full((300, 300, 3), 255, np.uint8)
    img[:, :10] = 0
    img[60:240, 60:240] = gray
    c = cfg()
    paths = db.tone_paths(img, c)
    # 300px → 180mm (1px = 0.6mm), 가운데 정사각형 안쪽
    cov = coverage(paths, c, (15 + 60 * 0.6 + 8, 58.5 + 60 * 0.6 + 8, 15 + 240 * 0.6 - 8, 58.5 + 240 * 0.6 - 8))
    assert lo <= cov <= hi, cov


def test_build_photo_mode_and_pen_width():
    img = cv2.GaussianBlur(np.random.default_rng(0).integers(0, 255, (200, 300, 3), dtype=np.uint8), (0, 0), 8)
    obj = {"mask": np.full(img.shape[:2], 255, np.uint8), "kind": "photo"}
    paths, gcode, info = db.build(img, obj, "photo", cfg(0.3))
    assert info["lines"] == len(paths) > 0 and info["seconds"] > 0
    r = db.result_json(img, obj, "photo", cfg(0.3))
    assert r["pen_mm"] == 0.3
    thin = db.tone_paths(img, cfg(0.2))
    thick = db.tone_paths(img, cfg(0.5))
    # 가는 펜은 줄을 더 촘촘히 긋는다
    assert db.path_length(thin) > db.path_length(thick)


def test_photo_nobg_skips_background():
    """배경 빼고: 대상 밖(회색 배경)은 그리지 않고, 대상 상자를 종이에 크게 놓는다"""
    img = np.full((400, 400, 3), 128, np.uint8)            # 회색 배경
    img[:100, :100] = 255                                   # 흰 귀퉁이(6%): 배경 회색이 「가장 밝은 1%」가 아니게
    cv2.circle(img, (200, 200), 80, (40, 40, 40), -1)       # 어두운 대상
    mask = np.zeros((400, 400), np.uint8)
    cv2.circle(mask, (200, 200), 80, 255, -1)
    c = cfg()
    full = db.tone_paths(img, c)
    nobg = db.tone_paths(img, c, mask)
    pts = np.vstack(nobg)
    cx, cy = pts[:, 0].mean(), pts[:, 1].mean()
    r = np.linalg.norm(pts - [cx, cy], axis=1)
    assert r.max() < 95                                     # 원(지름 약 180mm 로 커짐) 밖에 선 없음
    assert np.ptp(pts[:, 0]) > 150                          # 대상 상자를 잘라 종이에 크게 놓는다
    far = np.vstack(full)
    assert (np.linalg.norm(far - [105, 148.5], axis=1) > 60).any()   # 배경 포함이면 원 밖(배경)에도 선이 있다
