"""
물체 인식 → LCD 에서 선택 → 선택한 물체 외곽선 → G-code → 펜 플로터(GRBL) 로 그리기

흐름
  1. 사진 불러오기 (파일 또는 웹캠)
  2. YOLOv8-seg 로 물체 인식 → 물체마다 이름 + 영역(마스크)
     (ultralytics 가 없으면 rembg / 밝기 기준으로 '물체 1개' 로 대체)
  3. 인식된 물체 목록을 LCD 아두이노로 보내고, 버튼으로 고른 번호를 받음
     (--lcd 를 안 주면 터미널에서 번호 입력)
  4. 고른 물체의 외곽선 + 안쪽 선(눈, 입 등) 뽑기 (--outline-only 면 바깥만)
  5. 물체가 종이에 꽉 차게 mm 좌표로 변환, 그리는 순서 정리
  6. G-code 저장 + 미리보기 그림 저장
  7. --grbl 을 주면 플로터 아두이노로 전송해서 그리기

설치
  pip install opencv-python numpy matplotlib pyserial ultralytics
  pip install rembg      # 선택 (YOLO 가 못 잡을 때 배경 제거용)

사용 예
  python drawbot.py photo.jpg                          # 터미널에서 고르고 G-code 만 만들기
  python drawbot.py photo.jpg --lcd COM4 --grbl COM3   # LCD 로 고르고 바로 그리기
  python drawbot.py --camera 0 --lcd COM4 --grbl COM3  # 웹캠으로 찍어서
  python drawbot.py photo.jpg --pick 1                 # 1번 물체 자동 선택 (테스트용)
  python drawbot.py photo.jpg --outline-only           # 바깥 외곽선만
  python drawbot.py photo.jpg --color                  # 색 영역별 경계선
"""
import argparse
import math
import os
import sys
import time

import cv2
import numpy as np

# ---------------- 설정값 (기계에 맞게 조정) ----------------
PAPER_W, PAPER_H = 210, 297   # 종이 크기 mm (A4 세로)
MARGIN = 20                   # 종이 여백 mm
MIN_LEN_MM = 3                # 이보다 짧은 선은 버림
SIMPLIFY_MM = 0.3             # 선 단순화 (클수록 점이 줄고 각짐)
DRAW_SPEED = 1500             # 그리는 속도 mm/min
PEN_DOWN = "M3 S90"           # 펜 내림 (서보 각도는 기계에 맞게)
PEN_UP = "M5"                 # 펜 올림
CONF_MIN = 0.35               # 이 신뢰도보다 낮은 인식 결과는 버림
YOLO_MODEL = "yolov8n-seg.pt" # 처음 실행 때 자동 다운로드 (DETECT="yolo" 일 때만 씀)
DETECT = os.environ.get("DRAWBOT_DETECT", "foreground")  # "foreground"(종류 무관 통째로) / "yolo"(80종 이름)
COLOR_K = 8                   # 색 영역 모드: 최대 몇 가지 색으로 나눌지
COLOR_MERGE = 18              # 이 정도로 비슷한 색은 같은 색으로 합침 (Lab 거리)
MAX_SIDE = 1024               # 처리할 사진 최대 크기 px
MIN_SIDE = 800                # 이보다 작은 그림은 키워서 처리 (가는 선이 뭉개지지 않게)


# ======================= 1. 사진 불러오기 =======================
def load_image(path=None, camera=None):
    if camera is not None:
        cap = cv2.VideoCapture(camera)
        if not cap.isOpened():
            sys.exit(f"웹캠 {camera} 를 못 엶")
        for _ in range(10):                       # 노출이 자리 잡도록 몇 장 버림
            cap.read()
        ok, img = cap.read()
        cap.release()
        if not ok:
            sys.exit("웹캠에서 사진을 못 찍음")
        cv2.imwrite("capture.jpg", img)
        print("웹캠 촬영 → capture.jpg")
    else:
        img = to_bgr_on_white(cv2.imread(path, cv2.IMREAD_UNCHANGED))
        if img is None:
            sys.exit(f"사진을 못 읽음: {path}")

    return fit_size(img)


def decode_image(data):
    """업로드된 파일 바이트 → BGR 이미지 (투명 PNG는 흰 바탕에 얹음). 못 읽으면 None"""
    return to_bgr_on_white(cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED))


def to_bgr_on_white(img):
    """투명 배경(알파 채널)을 흰색으로 채운다. 그냥 BGR 로 읽으면 투명한 곳이 검은색이 돼서
    캐릭터 테두리와 검은 배경이 붙어 버린다."""
    if img is None:
        return None
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if img.shape[2] == 4:
        a = img[:, :, 3:4].astype(np.float32) / 255.0
        return (img[:, :, :3].astype(np.float32) * a + 255 * (1 - a)).astype(np.uint8)
    return img


def fit_size(img):
    """너무 크면 줄이고, 너무 작으면 키움"""
    h, w = img.shape[:2]
    if max(h, w) > MAX_SIDE:
        s = MAX_SIDE / max(h, w)
        img = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    elif max(h, w) < MIN_SIDE:
        s = MIN_SIDE / max(h, w)
        img = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_CUBIC)
    return img


# ======================= 2. 물체 인식 =======================
_model = None


def detect_objects(img):
    """[{'name': 'cup', 'conf': 0.91, 'mask': uint8 HxW(0/255), 'box': (x1,y1,x2,y2)}, ...]

    DETECT 설정에 따라
      "foreground"(기본): 종류를 안 따지고 눈에 띄는 대상을 통째로 1개 (segment.py, 맥·윈도 공통)
      "yolo"          : 예전 방식. YOLO 80종 이름으로 여러 개 (사진 속 물체를 종류로 골라야 할 때)"""
    if DETECT == "foreground":
        return [foreground_object(img)]
    return detect_objects_yolo(img)


def foreground_object(img):
    """선 그림(속이 빈 캐릭터 선화)은 예전처럼 선을 그대로 따라 그리고,
    그 밖은 segment.foreground_mask 로 대상을 떼어 낸다. 둘 다 안 되면 fallback_object."""
    raw = cv2.morphologyEx(background_mask(img), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    sil = keep_main_parts(silhouette(raw))
    # 선화 판단: 배경이 한 가지 색(그림·클립아트)이고 속이 비어 있을 때만.
    # 배경 조건이 없으면 나무 책상 위 컵 같은 실사 사진도 선화로 오판한다.
    if flat_background(img) and sil.any() and (raw & sil).sum() / sil.sum() < 0.35:
        strong = background_mask(img, 60)
        ink = remove_specks(strong & cv2.dilate(sil, np.ones((9, 9), np.uint8)))
        print("선 그림으로 판단 → 선을 그대로 따라 그림")
        x, y, w, h = cv2.boundingRect(sil)
        return {"name": "object", "conf": 1.0, "mask": sil, "ink": ink, "box": (x, y, x + w, y + h)}

    import segment
    m = segment.foreground_mask(img)
    if m is None:
        print("대상 분리 결과 없음 → 배경색 기준으로 대체")
        return fallback_object(img)
    mask = keep_main_parts(clean_mask(m))
    ink = None
    x, y, w, h = cv2.boundingRect(mask)
    return {"name": "object", "conf": 1.0, "mask": mask, "ink": ink, "box": (x, y, x + w, y + h)}


def detect_objects_yolo(img):
    try:
        from ultralytics import YOLO
    except ImportError:
        print("ultralytics 없음 → 물체 1개로 대체 (pip install ultralytics 권장)")
        return [fallback_object(img)]

    global _model
    if _model is None:                            # 모델은 한 번만 불러옴
        _model = YOLO(YOLO_MODEL)
    model = _model
    # retina_masks: 마스크를 원본 사진 크기로 받음 (컵 손잡이 구멍 같은 것도 살아 있음)
    r = model(img, retina_masks=True, verbose=False)[0]
    h, w = img.shape[:2]
    items = []
    if r.masks is not None:
        masks = r.masks.data.cpu().numpy()
        for m, cls, conf, box in zip(masks, r.boxes.cls.tolist(),
                                     r.boxes.conf.tolist(), r.boxes.xyxy.tolist()):
            if conf < CONF_MIN:
                continue
            if m.shape != (h, w):
                m = cv2.resize(m, (w, h), interpolation=cv2.INTER_LINEAR)
            mask = (m > 0.5).astype(np.uint8) * 255
            items.append({"name": r.names[int(cls)], "conf": conf,
                          "mask": clean_mask(mask), "box": tuple(map(int, box))})

    if not items:
        print("YOLO 가 물체를 못 찾음 → 배경 제거로 물체 1개 대체")
        return [fallback_object(img)]

    # 큰 물체부터, 같은 이름은 cup 1, cup 2 처럼 번호 붙임
    items.sort(key=lambda o: -int(o["mask"].sum() // 255))
    count = {}
    for o in items:
        count[o["name"]] = count.get(o["name"], 0) + 1
    seen = {}
    for o in items:
        if count[o["name"]] > 1:
            seen[o["name"]] = seen.get(o["name"], 0) + 1
            o["name"] = f"{o['name']} {seen[o['name']]}"
    return items


_rembg = None


def fallback_object(img):
    """YOLO 가 못 잡을 때: 배경과 다른 부분을 물체 1개로.
    - 색칠된 그림/사진 → 칠해진 영역 통째로 (mask)
    - 테두리 선만 있는 그림(선화) → 선으로 둘러싸인 영역을 채워 mask 로, 선 자체는 ink 로 따로 보관"""
    ink = None
    try:
        from rembg import new_session, remove
        global _rembg
        if _rembg is None:                       # 모델은 한 번만 (매번 부르면 장당 30초 넘게 걸렸음)
            _rembg = new_session("u2net")
        rgba = np.array(remove(cv2.cvtColor(img, cv2.COLOR_BGR2RGB), session=_rembg))
        mask = keep_main_parts(clean_mask((rgba[:, :, 3] > 128).astype(np.uint8) * 255))
    except ImportError:
        raw = cv2.morphologyEx(background_mask(img), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        sil = keep_main_parts(silhouette(raw))
        if sil.any() and (raw & sil).sum() / sil.sum() < 0.35:    # 속이 비어 있음 → 선화
            mask = sil
            strong = background_mask(img, 60)                    # 선은 진한 부분만 (흐린 얼룩·번짐 제외)
            ink = remove_specks(strong & cv2.dilate(sil, np.ones((9, 9), np.uint8)))
            print("선 그림으로 판단 → 선을 그대로 따라 그림")
        else:
            mask = keep_main_parts(clean_mask(raw))
    x, y, w, h = cv2.boundingRect(mask)
    return {"name": "object", "conf": 1.0, "mask": mask, "ink": ink, "box": (x, y, x + w, y + h)}


def silhouette(ink):
    """선으로 둘러싸인 안쪽까지 채운 영역. 선이 조금 끊겨 있어도 막히도록 잠깐 두껍게 했다가 되돌림"""
    h, w = ink.shape
    k = max(7, int(0.025 * max(h, w)) | 1)
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    thick = cv2.dilate(ink, ker)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(cv2.bitwise_not(thick), connectivity=4)
    outside = np.zeros(n, bool)
    for i in range(1, n):
        x, y, bw, bh, _ = stats[i]
        outside[i] = x == 0 or y == 0 or x + bw == w or y + bh == h   # 테두리에 닿는 빈 곳 = 바깥
    filled = np.where(outside[lab], 0, 255).astype(np.uint8)
    return cv2.erode(filled, ker)


def remove_specks(bw, min_frac=0.00005):
    n, lab, stats, _ = cv2.connectedComponentsWithStats(bw, connectivity=8)
    keep = np.zeros(n, bool)
    keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= max(6, min_frac * bw.size)
    return keep[lab].astype(np.uint8) * 255


def background_mask(img, min_thr=15.0):
    """배경색(사진 테두리 색)과 다른 부분 = 물체.
    어두운 부분만 고르면 그림의 검은 테두리 '띠'만 잡혀서 선이 두 줄로 나오므로,
    테두리 + 안쪽 색칠 부분까지 통째로 물체로 잡는다."""
    border = np.vstack([img[:4].reshape(-1, 3), img[-4:].reshape(-1, 3),
                        img[:, :4].reshape(-1, 3), img[:, -4:].reshape(-1, 3)])
    bg = np.median(border, axis=0)
    noise = np.abs(border - bg).max(axis=1)
    thr = max(min_thr, float(np.percentile(noise, 99)) + 8)    # 배경 얼룩보다는 크게
    diff = np.abs(cv2.GaussianBlur(img, (5, 5), 0).astype(np.int16) - bg.astype(np.int16)).max(axis=2)
    return (diff > thr).astype(np.uint8) * 255


def flat_background(img, max_noise=20.0):
    """사진 테두리 색이 거의 한 가지면 True (그림·클립아트). 실사는 테두리 색이 흔들린다.
    시험 7장 기준: 그림 0, 실사 74-152 (테두리 픽셀이 대표색에서 벗어난 정도의 90번째 값)"""
    border = np.vstack([img[:4].reshape(-1, 3), img[-4:].reshape(-1, 3),
                        img[:, :4].reshape(-1, 3), img[:, -4:].reshape(-1, 3)]).astype(np.float32)
    noise = np.abs(border - np.median(border, axis=0)).max(axis=1)
    return float(np.percentile(noise, 90)) < max_noise


def keep_main_parts(mask, ratio=0.3):
    """가장 큰 덩어리 + 그만큼 큰 덩어리만 남기고(글씨·잡티 제거), 작은 구멍은 메움"""
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n <= 1:
        return mask
    areas = stats[1:, cv2.CC_STAT_AREA]
    keep = np.zeros(n, bool)
    keep[1:] = areas >= ratio * areas.max()
    mask = keep[lab].astype(np.uint8) * 255

    holes = cv2.bitwise_not(mask)                               # 배경 쪽 덩어리 중
    n, lab, stats, _ = cv2.connectedComponentsWithStats(holes, connectivity=4)
    h, w = mask.shape
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        touches_edge = x == 0 or y == 0 or x + bw == w or y + bh == h
        if not touches_edge and area < 0.003 * h * w:           # 물체 속 작은 구멍(눈 등)은 메움
            mask[lab == i] = 255
    return mask


def clean_mask(mask):
    k = np.ones((5, 5), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, k)
    return mask


def save_detections(img, items, out_png):
    """인식 결과 확인용: 물체마다 번호 + 이름 + 외곽선"""
    vis = img.copy()
    colors = [(0, 160, 255), (0, 200, 0), (255, 120, 0), (200, 0, 200), (0, 0, 230), (180, 180, 0)]
    for i, o in enumerate(items, 1):
        c = colors[(i - 1) % len(colors)]
        cnts, _ = cv2.findContours(o["mask"], cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(vis, cnts, -1, c, 2)
        x1, y1 = o["box"][:2]
        cv2.putText(vis, f"{i}. {o['name']} {o['conf']:.2f}", (x1 + 3, max(y1 + 20, 20)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, c, 2)
    cv2.imwrite(out_png, vis)


