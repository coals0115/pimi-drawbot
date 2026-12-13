"""
사진·그림 → 그릴 대상 떼어 내기 → 선 뽑기 → 종이 좌표·그리는 순서 → G-code → 펜 플로터(GRBL)

흐름
  1. 사진 불러오기 (파일 또는 웹캠)
  2. 그릴 대상 떼어 내기 (segment.py, 종류 무관 전경 분리. DRAWBOT_DETECT=yolo 면 YOLO 80종)
  3. 선 뽑기: 테두리 있는 캐릭터는 테두리 가운데 한 줄, 실사 사진은 선화 모델(lineart.py), 그 밖은 색 경계
  4. 종이(mm) 좌표로 바꾸고, 선을 합치고 그리는 순서를 다듬는다 (merge_lines, two_opt)
  5. G-code 저장 + 미리보기 + 예상 시간
  6. --grbl 을 주면 플로터로 보내 그린다 (grbl.py: 진행률, Ctrl+C 로 취소)

펜 명령·속도·종이 크기는 machine.json (machine.py) 에서 바꾼다.

사용 예
  python drawbot.py photo.jpg --pick 1            # G-code 와 미리보기만 (out/)
  python drawbot.py photo.jpg --grbl auto         # 바로 그리기 (포트 자동)
  python drawbot.py photo.jpg --grbl fake         # 가짜 GRBL 로 그려 보기 (기계 없이)
  python drawbot.py --camera 0 --grbl auto        # 웹캠으로 찍어서
  python drawbot.py photo.jpg --outline-only      # 바깥 외곽선만
  python drawbot.py photo.jpg --color             # 색 영역별 경계선
"""
import argparse
import os
import sys
import time

import cv2
import numpy as np

import machine

CFG = machine.load()

# ---------------- 설정값 (선 뽑기) ----------------
MIN_LEN_MM = 3                # 이보다 짧은 선은 버림
SIMPLIFY_MM = 0.1             # 선 단순화 (클수록 점이 줄고 각짐). 0.3 이면 지름 5mm 눈이 팔각형이 됐다. 펜 굵기(약 0.5mm)보다 훨씬 작게
MERGE_MM = 0.3                # 끝점이 이만큼 가까운 선은 하나로 이어 그림 (펜을 덜 든다)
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
    # 빈 종이·단색(모든 픽셀 색 차이가 12 미만): 그릴 게 없다. 배경 제거 모델이 헛것을 잡지 않게 미리 거른다
    if int(np.ptp(img.reshape(-1, 3), axis=0).max()) < 12:
        h, w = img.shape[:2]
        return [{"name": "object", "conf": 0.0, "mask": np.zeros((h, w), np.uint8), "ink": None,
                 "kind": "empty", "box": (0, 0, 0, 0)}]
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
        return {"name": "object", "conf": 1.0, "mask": sil, "ink": ink, "kind": "lineart",
                "box": (x, y, x + w, y + h)}

    import segment
    m = segment.foreground_mask(img)
    if m is None:
        print("대상 분리 결과 없음 → 배경색 기준으로 대체")
        return fallback_object(img)
    mask = keep_main_parts(clean_mask(m))
    ink = outline_ink(img, mask)            # 검은 테두리 캐릭터면 그 선을 그대로 따라 그림
    if ink is not None:
        print("테두리 있는 캐릭터로 판단 → 검은 선 가운데를 한 줄로 따라 그림")
        kind = "character"
    elif flat_background(img):
        kind = "illustration"               # 테두리 없는 그림 (3D 이모지 등): 색 경계로
    else:
        kind = "photo"                      # 실사: 선화 모델로
    x, y, w, h = cv2.boundingRect(mask)
    return {"name": "object", "conf": 1.0, "mask": mask, "ink": ink, "kind": kind, "box": (x, y, x + w, y + h)}


def outline_ink(img, mask, near_px=5, min_ratio=0.6):
    """대상 둘레 대부분이 진한 선으로 둘러싸였으면(캐릭터·만화) 그 진한 선만 골라 돌려준다. 아니면 None.

    Canny 는 굵은 검은 테두리의 안쪽·바깥쪽 가장자리를 따로 잡아 선이 두 줄로 나온다.
    캐릭터는 이미 그려진 선이 있으니 그 선(진한 픽셀)을 직접 가져와 lineart_paths 가 가운데 한 줄로 따라가게 한다.
    실사는 둘레가 진한 선이 아니라서 대개 None 이 된다 (min_ratio 기준)."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    region = cv2.dilate(mask, np.ones((2 * near_px + 1, 2 * near_px + 1), np.uint8))
    vals = gray[region > 0]
    if vals.size == 0:
        return None
    otsu, _ = cv2.threshold(vals.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    thr = min(100.0, float(otsu))                      # 진한 선: 아주 어두운 것만
    dark = ((gray < thr) & (region > 0)).astype(np.uint8) * 255

    # 대상 둘레 픽셀 중 near_px 안에 진한 선이 있는 비율
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return None
    edge = np.vstack([c[:, 0, :] for c in cnts])
    near = cv2.dilate(dark, np.ones((2 * near_px + 1, 2 * near_px + 1), np.uint8))
    ratio = float((near[edge[:, 1], edge[:, 0]] > 0).mean())
    if ratio < min_ratio:
        return None
    # 실사의 어두운 곳(그림자·검은 배경)은 뭉친 덩어리, 캐릭터 테두리는 가는 선.
    # 아주 어두운 픽셀 중 선 두께 6px 이하인 비율: 시험 14장에서 캐릭터 0.45-0.89(작은 그림을 키운 푸신이 0.45),
    # 실사 컵·사람 0.26-0.28. 둘 사이 중간값 0.37 을 기준으로 둔다
    core = ((gray < 60) & (region > 0)).astype(np.uint8)
    if core.any():
        dt = cv2.distanceTransform(core, cv2.DIST_L2, 3)
        if float((dt[core > 0] <= 3).mean()) < 0.37:
            return None
    dark = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))   # 선의 작은 틈 메우기
    return remove_specks(dark)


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


# ======================= 3. 물체 고르기 =======================
def choose_in_terminal(names):
    for i, n in enumerate(names, 1):
        print(f"  {i}. {n}")
    while True:
        s = input("그릴 물체 번호: ").strip()
        if s.isdigit() and 1 <= int(s) <= len(names):
            return int(s) - 1


# ======================= 4. 외곽선 뽑기 =======================
def extract_paths(img, mask, detail=False, ink=None, mode=None, kind=None):
    """픽셀 좌표 선 목록. 각 원소는 (Nx2 배열, 닫힌선 여부)
    mode: "outline"(바깥만) / "detail"(안쪽 선까지) / "color"(색 영역 경계). 없으면 detail 값으로 정함
    kind: "photo" 면 detail 에서 선화 모델(lineart.py)로 선을 뽑는다 (없으면 색 경계로)"""
    mode = mode or ("detail" if detail else "outline")
    detail = mode != "outline"
    if mode == "color":
        labels, _ = color_regions(img, mask)
        return region_borders(labels)
    if ink is not None:                          # 선 그림: 원본 선 굵기 그대로 채워 그린다 (가는 선은 가운데 한 줄)
        if not detail:
            cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            return [(c[:, 0, :], True) for c in cnts if cv2.contourArea(c) > 0.002 * mask.size]
        if line_style() not in ("fine", "fill"):
            # 채우지 않을 때는 연한 색칠(분홍 볼터치 등)을 선으로 보지 않는다. 한 줄로 깎으면 엉킨 낙서가 된다.
            # 「검은가」로 가르면 갈색·파란 선으로 그린 캐릭터는 선이 다 사라진다. 그래서 그 그림에서 가장 진한 선과
            # 견주어 절반도 안 진한 곳만 뺀다 (검은 선 그림의 분홍 볼터치는 빠지고, 갈색 선 그림의 갈색 선은 남는다)
            border = np.vstack([img[:4].reshape(-1, 3), img[-4:].reshape(-1, 3),
                                img[:, :4].reshape(-1, 3), img[:, -4:].reshape(-1, 3)])
            bg = np.median(border, axis=0).astype(np.int16)
            diff = np.abs(cv2.GaussianBlur(img, (3, 3), 0).astype(np.int16) - bg).max(axis=2)
            inside = diff[ink > 0]
            if inside.size:
                top = float(np.percentile(inside, 90))             # 가장 진한 선의 세기
                kept = remove_specks(ink & ((diff >= top * 0.5).astype(np.uint8) * 255))
                if kept.any():
                    ink = kept
        return ink_paths(ink)
    if detail and kind == "photo" and os.environ.get("DRAWBOT_PHOTO", "lineart") == "lineart":
        import lineart
        if lineart.available():
            try:
                print("실사 사진 → 선화 모델로 선 뽑기 (선 굵기 그대로 채움)")
                # 예전에는 선화를 가운데 한 줄로 깎아(thin) 그려 얼굴이 가늘고 흐릿했다. 캐릭터처럼 굵기 그대로 채운다
                im, m = lineart.prepare(img, mask)   # 배경 흰색·얼굴 자르기·피부결 뭉개기
                return ink_paths(lineart.ink(im, m))
            except Exception as e:              # 모델을 못 받는 등: 예전 방식으로
                print(f"선화 모델 실패 → 색 경계로: {e}")

    # 바깥 외곽선 + 물체 안의 구멍 (컵 손잡이 안쪽 같은 곳) 까지
    cnts, hier = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    min_area = 0.002 * mask.size                                         # 부스러기 제거
    paths = []
    for c, h in zip(cnts, hier[0] if hier is not None else []):
        if cv2.contourArea(c) < min_area:
            continue
        paths.append((c[:, 0, :], True))

    if detail:                                   # 물체 안쪽 선 (무늬, 손잡이 구멍 등)
        # 밝기만 보면 갈색 입 ↔ 빨간 혀처럼 밝기가 비슷한 색 경계를 놓치므로 색(Lab) 채널마다 경계 검출
        lab = cv2.cvtColor(cv2.bilateralFilter(img, 9, 50, 50), cv2.COLOR_BGR2LAB)
        edges = np.zeros(mask.shape, np.uint8)
        for ch in cv2.split(lab):
            edges |= cv2.Canny(ch, 30, 90)
        # 굵은 선은 양쪽 가장자리가 따로 잡혀 두 줄이 되므로, 살짝 두껍게 합친 뒤 가운데 한 줄만 남김
        edges = prune(thin(cv2.dilate(edges, np.ones((5, 5), np.uint8))))
        # 마스크 경계(이미 그린 외곽선·구멍)와 겹치지 않게 안쪽만
        edges = cv2.bitwise_and(edges, cv2.erode(mask, np.ones((15, 15), np.uint8)))
        paths += trace_lines(edges)
    return paths


def color_regions(img, mask, k=None):
    """물체 안을 비슷한 색끼리 묶어 영역 번호 지도로. 0 = 배경, 1.. = 색 영역
    반환: (번호 지도, 영역별 대표색 BGR 목록)"""
    k = k or COLOR_K
    sm = cv2.bilateralFilter(img, 9, 60, 60)
    sm = cv2.bilateralFilter(sm, 9, 60, 60)                      # 털·질감 같은 잔무늬 뭉개기
    lab = cv2.cvtColor(sm, cv2.COLOR_BGR2LAB).astype(np.float32)
    lab[:, :, 0] *= 0.35                                         # 밝기(그림자)보다 색 차이를 더 중요하게
    inside = mask > 0
    pts = lab[inside]
    if len(pts) < k:
        return inside.astype(np.int32), [(0, 0, 0)]
    rng = np.random.default_rng(0)
    sample = pts[rng.choice(len(pts), min(len(pts), 40000), replace=False)]
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5)
    cv2.setRNGSeed(0)
    _, _, centers = cv2.kmeans(sample, k, None, crit, 3, cv2.KMEANS_PP_CENTERS)

    # 비슷한 색 묶음은 합침
    parent = list(range(k))
    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i
    for i in range(k):
        for j in range(i + 1, k):
            if np.linalg.norm(centers[i] - centers[j]) < COLOR_MERGE:
                parent[root(j)] = root(i)
    groups = sorted({root(i) for i in range(k)})
    gid = {g: n + 1 for n, g in enumerate(groups)}

    d = ((pts[:, None, :] - centers[None, :, :]) ** 2).sum(2)
    lbl = np.array([gid[root(i)] for i in range(k)])[d.argmin(1)]
    labels = np.zeros(mask.shape, np.int32)
    labels[inside] = lbl
    n = len(groups)

    # 다수결로 자잘한 점 정리 (주변에서 가장 많은 색으로)
    for _ in range(2):
        votes = np.stack([cv2.blur((labels == i).astype(np.float32), (9, 9)) for i in range(n + 1)])
        labels = np.where(inside, votes[1:].argmax(0) + 1, 0).astype(np.int32)

    # 너무 작은 조각, 얇은 띠(그림자·하이라이트 줄무늬)는 둘러싼 색에 흡수
    min_area = 0.002 * inside.sum()
    unit = max(mask.shape) / 800                                 # 800px 기준 두께로 환산
    to_edge = cv2.distanceTransform(inside.astype(np.uint8), cv2.DIST_L2, 5)
    for _ in range(3):
        changed = False
        for i in range(1, n + 1):
            cnt, comp, stats, _ = cv2.connectedComponentsWithStats((labels == i).astype(np.uint8), connectivity=8)
            for c in range(1, cnt):
                area = stats[c, cv2.CC_STAT_AREA]
                part = comp == c
                if area >= min_area:
                    cs, _ = cv2.findContours(part.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
                    perim = sum(cv2.arcLength(x, True) for x in cs)
                    width = 2 * area / perim / unit if perim else 0   # 평균 두께
                    near_edge = (to_edge[part] < 25 * unit).mean()    # 바깥 테두리 근처에 있는 비율
                    thin_band = width < 8                             # 아주 얇은 띠 → 선 두 개가 붙어 보임
                    edge_band = width < 16 and near_edge > 0.6        # 테두리를 따라 생긴 하이라이트·그림자 띠
                    if not (thin_band or edge_band):
                        continue
                ring = cv2.dilate(part.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool) & ~part
                around = labels[ring & inside]
                around = around[around != i]
                if len(around):
                    labels[part] = np.bincount(around).argmax()
                    changed = True
        if not changed:
            break

    # 가장자리 띠(흐린 테두리·그림자·번짐) 정리: 가장자리 근처 픽셀은 가장 가까운 안쪽 영역 색으로
    # → 바깥 테두리 바로 안쪽에 평행한 선이 하나 더 생기는 '이중선'을 막음
    band = max(5, int(0.012 * max(mask.shape)))
    core = cv2.erode(inside.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * band + 1, 2 * band + 1)))
    if core.any():
        _, near = cv2.distanceTransformWithLabels((1 - core).astype(np.uint8), cv2.DIST_L2, 5,
                                                  labelType=cv2.DIST_LABEL_PIXEL)
        core_labels = labels[core > 0]                  # 안쪽 픽셀들의 영역 번호 (행 순서 = near 번호 순서)
        edge_px = inside & (core == 0)
        labels[edge_px] = core_labels[near[edge_px] - 1]

    colors = []
    for i in range(1, n + 1):
        sel = labels == i
        colors.append(tuple(int(v) for v in img[sel].mean(0)) if sel.any() else (0, 0, 0))
    return labels, colors


def region_borders(labels):
    """색 영역 사이 경계(바깥 테두리 포함)를 한 줄씩. 두 영역이 맞닿은 선은 한 번만 그림"""
    L = np.pad(labels, 1)
    edge = np.zeros(L.shape, bool)
    edge[:, :-1] |= L[:, :-1] != L[:, 1:]
    edge[:-1, :] |= L[:-1, :] != L[1:, :]
    edge = edge[1:-1, 1:-1].astype(np.uint8) * 255
    return trace_lines(prune(thin(edge), 3), min_px=10)


def save_color_preview(img, mask, out_png):
    """색 영역 모드에서 어떻게 나뉘었는지 보여주는 그림"""
    labels, colors = color_regions(img, mask)
    vis = np.full(img.shape, 255, np.uint8)
    for i, c in enumerate(colors, 1):
        vis[labels == i] = c
    edge = np.zeros(labels.shape, np.uint8)
    edge[:, 1:] |= (labels[:, 1:] != labels[:, :-1]).astype(np.uint8)
    edge[1:, :] |= (labels[1:, :] != labels[:-1, :]).astype(np.uint8)
    vis[cv2.dilate(edge, np.ones((2, 2), np.uint8)) > 0] = (30, 30, 30)
    cv2.imwrite(out_png, vis)
    return len(colors)


def round_blob(comp, max_aspect=2.0):
    """덩어리가 동그란가 (기운 직사각형으로 쟀을 때 긴 변 ≤ 짧은 변 × max_aspect).
    볼터치 빗금처럼 짧고 굵은 선은 길쭉해서 점이 아니라 선으로 따라가야 한다 (점으로 보면 마름모 테두리가 그려졌다)"""
    cnts, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return False
    (_, _), (w, h), _ = cv2.minAreaRect(max(cnts, key=cv2.contourArea))
    return max(w, h) <= max_aspect * max(min(w, h), 1.0)


SOLID_UPSCALE = 4             # 꽉 찬 선: 선 영역을 이만큼 키우고 흐려 픽셀 계단을 없앤 뒤 딴다


LINE_STYLES = ("fine", "fill", "edge2", "edge", "single")
FINE_PEN_MM = 0.3             # fine 방식이 줄 간격을 잡는 펜 굵기 (체험 사이트와 같은 값)


def line_style(cfg=None):
    """진한 선을 긋는 방식 (machine.json 의 pen.line_style).
      fine   가는 펜(0.3mm) 간격으로 촘촘히 꽉 채운다. 모양이 원본에 가장 가깝고 가장 오래 걸린다 (체험 사이트와 같다)
      fill   실제 펜 굵기(pen.width_mm) 간격으로 꽉 채운다. 굵은 펜이면 줄 수가 줄어 빠르지만 모양이 덜 정교하다
      edge2  선의 양쪽 가장자리에서 안쪽으로 두 겹까지만
      edge   선의 양쪽 가장자리 한 겹만 (굵은 선은 속이 빈 두 줄이 된다)
      single 굵기와 상관없이 가운데 한 줄만. 가장 빠르다
    예전 설정 pen.fill_lines=false 는 single 로 읽는다"""
    pen = (cfg or CFG)["pen"]
    st = pen.get("line_style")
    if st in LINE_STYLES:
        return st
    return "fill" if pen.get("fill_lines", True) else "single"


def ink_paths(ink, cfg=None):
    """진한 선을 그릴 길. 방식은 line_style 참고"""
    st = line_style(cfg)
    if st == "single":
        return lineart_paths(ink)
    return solid_ink_paths(ink, cfg, max_levels={"edge": 1, "edge2": 2}.get(st),
                           pen_mm=FINE_PEN_MM if st == "fine" else None)


def solid_ink_paths(ink, cfg=None, max_levels=None, pen_mm=None):
    """캐릭터의 진한 선을 원본 굵기 그대로 꽉 채워 그린다 (테두리 → 펜 굵기만큼 안쪽 테두리 → … 반복).
    가운데 한 줄만 따면 굵은 테두리가 가는 선이 되고 눈 하이라이트·볼 빗금 같은 모양이 단순해졌다.
    자동 벡터화 도구(vtracer)처럼 선의 테두리만 따면 선마다 이중선이 돼서, 속을 펜으로 채운다.
    펜 굵기보다 가는 선(채울 속이 없음)은 예전처럼 가운데 한 줄(lineart_paths)로.
    반환: 픽셀 좌표 선 목록 [(Nx2, 닫힘)]. 종이 배율은 to_mm 과 같은 식으로 미리 계산해 펜 굵기를 픽셀로 바꾼다"""
    cfg = cfg or CFG
    pen = float(pen_mm or cfg["pen"].get("width_mm", 0.3) or 0.3)
    ys, xs = np.nonzero(ink)
    if not len(xs):
        return []
    pw, ph, m = cfg["paper"]["width"], cfg["paper"]["height"], cfg["paper"]["margin"]
    s = min((pw - 2 * m) / max(xs.max() - xs.min(), 1), (ph - 2 * m) / max(ys.max() - ys.min(), 1))   # mm per px
    U = SOLID_UPSCALE
    big = cv2.GaussianBlur(cv2.resize(ink, None, fx=U, fy=U, interpolation=cv2.INTER_LINEAR), (0, 0), U * 1.0)
    mask = (big > 127).astype(np.uint8)
    pen_px = pen / s * U                          # 펜 굵기 (키운 그림 픽셀)
    dist = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    paths = []
    drawn = np.zeros(mask.shape, np.uint8)
    levels = 0
    level = pen_px * 0.5                          # 첫 줄은 테두리에서 펜 반 굵기 안쪽 (선 밖으로 안 삐져나가게)
    while True:
        band = (dist >= level).astype(np.uint8) * 255
        if not band.any():
            break
        cnts, _ = cv2.findContours(band, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
        for c in cnts:
            if len(c) < 3:
                continue
            p = c[:, 0, :].astype(np.float32)
            cv2.polylines(drawn, [c], True, 1, max(1, int(round(pen_px * 1.6))))   # 이 줄이 덮는 곳 (넉넉히)
            paths.append((p / U, True))
        level += pen_px * 0.9                     # 펜 굵기보다 조금 좁게 → 줄 사이 빈틈 없이
        levels += 1
        if max_levels and levels >= max_levels:   # 겹 수를 정했으면 거기까지만 (속은 비워 둔다)
            break
    # 통째로 펜보다 가는 덩어리(채울 속이 없어 위에서 한 줄도 안 나온 선) → 가운데 한 줄로.
    # 「채우고 남은 픽셀」로 고르면 굵은 선 가장자리의 얇은 틈까지 잡혀 원본에 없는 비스듬한 선이 그어졌다
    # 원본 해상도에서 덩어리마다 잰다 (1px 선은 키우고 흐리는 사이에 사라질 수 있어서)
    src = (ink > 0).astype(np.uint8)
    n, lab = cv2.connectedComponents(src, connectivity=8)
    d0 = cv2.distanceTransform(src, cv2.DIST_L2, 5)
    maxd = np.zeros(n)
    np.maximum.at(maxd, lab.ravel(), d0.ravel())
    small = cv2.resize(drawn, (ink.shape[1], ink.shape[0]), interpolation=cv2.INTER_NEAREST)
    hit = np.zeros(n)
    np.add.at(hit, lab.ravel(), small.ravel().astype(float))
    thin_ids = np.nonzero((maxd < pen_px / U * 0.5) | (hit == 0))[0]
    thin_ids = thin_ids[thin_ids > 0]
    if len(thin_ids):
        left = remove_specks(np.isin(lab, thin_ids).astype(np.uint8) * 255)
        if left.any():
            paths += lineart_paths(left)
    return paths


def text_paths(text, height_mm=5.0, right_mm=195.0, base_mm=7.0):
    """짧은 글씨(영문·숫자·기호) → 펜 한 줄 선(mm). 오른쪽 끝이 right_mm, 글자 아래선이 base_mm 에 오게.
    OpenCV Hershey 글꼴(선으로 된 글꼴)을 크게 그려 가운데 한 줄을 따서 쓴다. 한글은 이 글꼴에 없어 빠진다"""
    text = "".join(c for c in text if 32 <= ord(c) < 127)[:40]
    if not text.strip():
        return []
    font, scale, th = cv2.FONT_HERSHEY_SIMPLEX, 4.0, 6

    def trace(s):
        (w, h), base = cv2.getTextSize(s, font, scale, th)
        img = np.zeros((h + base + 20, w + 20), np.uint8)
        cv2.putText(img, s, (10, h + 10), font, scale, 255, th, cv2.LINE_AA)
        ink = (img > 127).astype(np.uint8) * 255
        raw = trace_lines(prune(thin(ink), 2), min_px=3)
        # 마침표처럼 작은 점은 가는 선으로 깎으면 사라진다 → 점 하나를 짧은 획으로 남긴다
        n, lab, st, cen = cv2.connectedComponentsWithStats(ink, connectivity=8)
        for i in range(1, n):
            hit = any(lab[int(round(y)), int(round(x))] == i
                      for p, _ in raw for x, y in np.asarray(p)[:: max(1, len(p) // 8)]
                      if 0 <= int(round(y)) < lab.shape[0] and 0 <= int(round(x)) < lab.shape[1])
            if not hit:
                cx, cy = cen[i]
                raw.append((np.array([[cx - 1.5, cy], [cx + 1.5, cy]]), False))
        return raw, w

    # 대문자 높이를 getTextSize 가 아니라 실제로 그려지는 H 의 선 높이로 잰다
    # (12-13: getTextSize 높이로 나눴더니 5mm 의도가 3mm 로 나왔다)
    hy = np.vstack([np.asarray(p) for p, _ in trace("H")[0]])[:, 1]
    cap_px, base_px = hy.max() - hy.min(), hy.max()
    k = height_mm / cap_px
    raw, w = trace(text)
    x_right = 10 + w
    out = []
    for p, closed in raw:
        p = np.asarray(p, np.float64)
        if closed:
            p = np.vstack([p, p[:1]])
        mm = np.empty_like(p)
        mm[:, 0] = right_mm - (x_right - p[:, 0]) * k
        mm[:, 1] = base_mm + (base_px - p[:, 1]) * k
        out.append(mm)
    return out


def ai_line_paths(img, thr=170, cfg=None):
    """AI 가 다시 그린 선화(흰 바탕 검은 선) → 선 하나를 가운데 한 줄로. 원본 그대로 그리는 게 목적이라
    캐릭터 경로의 「옅은 색칠 빼기」「짧은 선 버리기」를 하지 않는다.
    12-13: 캐릭터 경로(v5)로 그리면 가장자리가 회색인 코 선이 빠지고 눈썹·눈 디테일이 사라졌다.
    펜보다 굵게 꽉 찬 덩어리(눈동자 등)는 테두리를 한 바퀴 돌고 가운데 선도 긋는다"""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    ink = (cv2.GaussianBlur(gray, (3, 3), 0) < thr).astype(np.uint8) * 255
    ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))   # 선의 작은 틈 메우기
    ink = remove_specks(ink)
    paths = []
    # 선 굵기의 몇 배로 두꺼운 곳(꽉 찬 눈동자·단추)은 테두리도 그려 모양을 살린다
    dt = cv2.distanceTransform((ink > 0).astype(np.uint8), cv2.DIST_L2, 3)
    stroke = float(np.median(dt[dt > 0])) if (dt > 0).any() else 1.0
    core = (dt > stroke * 2.5).astype(np.uint8)                   # 선보다 확실히 두꺼운 곳 (눈동자·단추)
    # 선이 만나는 곳도 조금 두꺼워 core 가 생기지만 몇 픽셀뿐이다. 속이 넉넉한 덩어리만 남긴다
    # (12-13 얼굴 선화: 눈동자 core 80-101px, 선이 만나는 곳 1-33px)
    nc, lc, sc, _ = cv2.connectedComponentsWithStats(core, connectivity=8)
    keep = np.zeros(nc, bool)
    keep[1:] = sc[1:, cv2.CC_STAT_AREA] >= 11 * stroke * stroke
    blobs = keep[lc].astype(np.uint8) * 255
    if blobs.any():
        blobs = cv2.dilate(blobs, np.ones((3, 3), np.uint8), iterations=max(1, int(stroke * 2)))
        blobs &= ink
        # 꽉 찬 곳은 펜 굵기 간격으로 테두리 → 안쪽 테두리 … 를 반복해 속까지 채운다 (눈동자가 고리가 되지 않게)
        cfg = cfg or CFG
        ys, xs = np.nonzero(ink)
        pw, ph, mg = cfg["paper"]["width"], cfg["paper"]["height"], cfg["paper"]["margin"]
        s = min((pw - 2 * mg) / max(xs.max() - xs.min(), 1), (ph - 2 * mg) / max(ys.max() - ys.min(), 1))  # mm/px
        pen_px = max(1, int(round(float(cfg["pen"].get("width_mm", 0.3) or 0.3) / s * 0.9)))
        n, lab, st, _ = cv2.connectedComponentsWithStats(blobs, connectivity=8)
        for i in range(1, n):
            region = (lab == i).astype(np.uint8)
            # 선이 만나는 곳의 두꺼운 점은 작고 모양이 제각각이라 뺀다. 눈동자처럼 둥글게 꽉 찬 덩어리만 채운다
            if st[i, cv2.CC_STAT_AREA] <= (stroke * 3) ** 2 or not round_blob(region * 255, max_aspect=2.5):
                continue
            k = np.ones((3, 3), np.uint8)
            region = cv2.erode(region, k, iterations=max(1, pen_px // 2))   # 첫 줄은 테두리에서 펜 반 굵기 안쪽
            while region.any():
                cnts, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
                paths += [(c[:, 0, :], True) for c in cnts if len(c) >= 3]
                region = cv2.erode(region, k, iterations=pen_px)
    paths += trace_lines(prune(thin(ink), 2), min_px=3)
    return paths


def lineart_paths(ink):
    """선화의 선들을 한 줄씩. 눈처럼 꽉 찬 작은 점은 동그라미로"""
    paths = []
    strokes = ink.copy()
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    big = 0.08 * max(ink.shape)
    short = 0.035 * max(ink.shape)          # 이보다 짧은 길쭉한 덩어리 = 빗금·감은 눈 같은 짧은 획
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if max(bw, bh) >= big or area < 4:
            continue
        comp = (lab == i).astype(np.uint8) * 255
        if area > 0.45 * bw * bh and round_blob(comp):   # 작고 꽉 찬 동그란 덩어리 = 점 (눈 등)
            c, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            paths += [(cc[:, 0, :], True) for cc in c]
            strokes[lab == i] = 0
            continue
        # 짧은 획은 세선화·끝 깎기를 거치면 통째로 사라진다 → 긴 축을 따라 한 번 긋는다
        cnts, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        (cx, cy), (w, h), ang = cv2.minAreaRect(max(cnts, key=cv2.contourArea))
        if max(w, h) < short:
            if area > 0.5 * max(w * h, 1.0):        # 곧은 획: 기운 직사각형을 거의 채운다
                L = max(w, h) / 2
                a = np.deg2rad(ang if w >= h else ang + 90)
                d = np.array([np.cos(a), np.sin(a)]) * L
                paths.append((np.array([[cx, cy] - d, [cx, cy] + d]), False))
            else:                                    # 굽은 작은 획(「ㅅ」 입 등): 끝 깎기 없이 가운데 선을 따라간다
                paths += trace_lines(thin(comp), min_px=3)
            strokes[lab == i] = 0
    paths += trace_lines(prune(thin(strokes), 4), min_px=10)
    return paths


def thin(bw):
    """두꺼운 선을 1픽셀 가운데 선으로 (Zhang-Suen 세선화)"""
    img = (bw > 0).astype(np.uint8)
    while True:
        changed = False
        for step in (0, 1):
            p = np.pad(img, 1)
            P2, P3, P4 = p[:-2, 1:-1], p[:-2, 2:], p[1:-1, 2:]
            P5, P6, P7 = p[2:, 2:], p[2:, 1:-1], p[2:, :-2]
            P8, P9 = p[1:-1, :-2], p[:-2, :-2]
            nb = [P2, P3, P4, P5, P6, P7, P8, P9]
            B = sum(n.astype(np.int32) for n in nb)
            A = sum(((nb[i] == 0) & (nb[(i + 1) % 8] == 1)).astype(np.int32) for i in range(8))
            if step == 0:
                c = (P2 * P4 * P6 == 0) & (P4 * P6 * P8 == 0)
            else:
                c = (P2 * P4 * P8 == 0) & (P2 * P6 * P8 == 0)
            rm = (img == 1) & (B >= 2) & (B <= 6) & (A == 1) & c
            if rm.any():
                img[rm] = 0
                changed = True
        if not changed:
            return img * 255


def prune(skel, n=6):
    """가운데 선에 붙은 짧은 가시(잔털) 제거: 끝점을 n번 깎음"""
    sk = (skel > 0).astype(np.uint8)
    k = np.ones((3, 3), np.float32)
    for _ in range(n):
        nb = cv2.filter2D(sk, -1, k, borderType=cv2.BORDER_CONSTANT) - sk
        ends = (sk == 1) & (nb <= 1)
        if not ends.any():
            break
        sk[ends] = 0
    return sk * 255


def trace_lines(skel, min_px=12, piece_min=None):
    """1픽셀 선 그림 → 끊기지 않는 선(점 목록)들. 갈림길에서 나눔.

    짧은 것을 버리는 기준은 「선 조각」이 아니라 「따로 떨어진 덩어리」다. 갈림길이 많은 곳(발, 몸이 맞닿는 곳)은
    갈림길 사이 조각이 짧은데, 조각 길이로 버리면 진짜 선에 구멍이 났다. 외딴 잡티(min_px 픽셀 미만 덩어리)만 버린다.
    갈림길에서 새로 시작하는 조각은 이미 지나간 갈림길 점에서 시작해 이어지게 한다"""
    sk = (skel > 0).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(sk, connectivity=8)
    small = np.zeros(n, bool)
    small[1:] = stats[1:, cv2.CC_STAT_AREA] < min_px
    sk[small[lab]] = 0
    on = sk.astype(bool)
    nbr = cv2.filter2D(sk, -1, np.ones((3, 3), np.float32), borderType=cv2.BORDER_CONSTANT) - sk
    left = set(zip(*np.nonzero(sk)))
    steps = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
    # 끝점(이웃 1개)부터 시작하고, 남은 것(고리)은 아무 데서나
    starts = [pt for pt in left if nbr[pt] == 1]
    lines = []

    h, w = sk.shape

    def visited_neighbor(pt, exclude):
        """pt 옆의 이미 지나간 선 점 (갈림길로 이어 붙일 점)"""
        for dy, dx in steps:
            q = (pt[0] + dy, pt[1] + dx)
            if 0 <= q[0] < h and 0 <= q[1] < w and on[q] and q not in left and q not in exclude:
                return q
        return None

    def walk(start):
        line = [start]
        left.discard(start)
        cur = start
        while True:
            nxt = [(cur[0] + dy, cur[1] + dx) for dy, dx in steps if (cur[0] + dy, cur[1] + dx) in left]
            if not nxt:
                break
            nxt.sort(key=lambda q: abs(q[0] - cur[0]) + abs(q[1] - cur[1]))   # 가로세로 이웃 먼저
            cur = nxt[0]
            left.discard(cur)
            line.append(cur)
        mine = set(line)
        a = visited_neighbor(line[0], mine)          # 시작·끝이 이미 그린 선 옆이면 그 점까지 이어 붙임
        if a is not None:
            line.insert(0, a)
        if len(line) > 1:
            b = visited_neighbor(line[-1], mine | {a})
            if b is not None:
                line.append(b)
        return line

    for s in starts:
        if s in left:
            lines.append(walk(s))
    while left:
        lines.append(walk(next(iter(left))))
    # piece_min: 실사 사진처럼 짧은 조각이 대부분 잡선일 때만, 조각 길이로도 거른다
    keep = piece_min if piece_min else 2
    return [(np.array([[x, y] for y, x in ln]), False) for ln in lines if len(ln) >= keep]


# ======================= 5. mm 변환 + 순서 =======================
def drop_lonely_short(paths, min_len, touch=0.6):
    """min_len(mm) 보다 짧으면서 다른 선에 닿지 않는(끝점이 touch mm 안에 다른 선이 없는) 선만 버린다.
    갈림길 사이의 짧은 진짜 선은 남고, 혼자 떨어진 잡선만 지워진다"""
    if not paths:
        return []
    lens = [float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) if len(p) > 1 else 0.0 for p in paths]
    # 모든 선분(점 사이 구간)을 한 배열로: 끝점이 다른 선의 꼭짓점이 아니라 「중간」에 닿아도 알아보게
    segs, owner = [], []
    for i, p in enumerate(paths):
        q = p if len(p) > 1 else np.vstack([p, p])
        segs.append(np.hstack([q[:-1], q[1:]]))
        owner.append(np.full(len(q) - 1, i))
    segs, owner = np.vstack(segs), np.concatenate(owner)

    def dist(pt, s):
        a, b = s[:, :2], s[:, 2:]
        ab = b - a
        L2 = np.maximum((ab ** 2).sum(1), 1e-12)
        t = np.clip(((pt - a) * ab).sum(1) / L2, 0, 1)
        return np.linalg.norm(a + ab * t[:, None] - pt, axis=1)

    keep = []
    for i, p in enumerate(paths):
        if lens[i] >= min_len:
            keep.append(p)
            continue
        others = segs[owner != i]
        if len(others) and min(dist(p[0], others).min(), dist(p[-1], others).min()) <= touch:
            keep.append(p)
    return keep


SMOOTH_PX = 4.0               # 픽셀 계단을 펴는 정도 (가우시안 σ, 처리 크기 800-1024px 기준). 1.5 는 작은 원본(치이카와 270px)을
                              # 키운 계단이 남아 곡선이 꺾인 직선 토막이 됐다. 4.0 은 매끈하고 볼 빗금·눈은 남았다(프리셋 6장 비교)


def smooth(p, closed, sigma=None):
    """픽셀을 따라 걸은 선은 계단 모양이라, 단순화 뒤에도 자잘하게 꺾인다.
    GRBL 은 꺾일 때마다 속도를 줄이므로(junction deviation) 시간만 늘고 선은 삐뚤빼뚤해진다.
    점 순서를 따라 살짝 평균 내 계단을 편다. 열린 선은 양 끝점을 그대로 둔다"""
    sigma = SMOOTH_PX if sigma is None else sigma
    n = len(p)
    if sigma <= 0 or n < 5:
        return p
    r = int(3 * sigma)
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    if closed:
        # 고리를 돌아가며 이어 붙인다. p[-r:] 로 자르면 점이 r 개보다 적은 작은 고리(눈 하이라이트)에서
        # 길이가 어긋나 점 순서가 섞이고, 원본에 없는 비스듬한 선이 그어졌다
        ext = p[np.arange(-r, n + r) % n]
        return np.column_stack([np.convolve(ext[:, i], k, "valid") for i in range(2)]).astype(np.float32)
    ext = np.concatenate([np.repeat(p[:1], r, 0), p, np.repeat(p[-1:], r, 0)])
    q = np.column_stack([np.convolve(ext[:, i], k, "valid") for i in range(2)]).astype(np.float32)
    q[0], q[-1] = p[0], p[-1]
    return q


def to_mm(paths, cfg=None):
    """선택한 물체가 종이 여백 안에 꽉 차도록 (비율 유지)"""
    cfg = cfg or CFG
    if not paths:
        return []
    pw, ph, margin = cfg["paper"]["width"], cfg["paper"]["height"], cfg["paper"]["margin"]
    pts = np.vstack([p for p, _ in paths]).astype(np.float32)
    x0, y0 = pts.min(0)
    x1, y1 = pts.max(0)
    bw, bh = max(x1 - x0, 1), max(y1 - y0, 1)
    area_w, area_h = pw - 2 * margin, ph - 2 * margin
    s = min(area_w / bw, area_h / bh)
    ox = margin + (area_w - bw * s) / 2
    oy = margin + (area_h - bh * s) / 2

    out = []
    for p, closed in paths:
        p = smooth(p.astype(np.float32), closed).reshape(-1, 1, 2)
        p = cv2.approxPolyDP(p, SIMPLIFY_MM / s, closed)[:, 0, :]
        if closed:
            p = np.vstack([p, p[:1]])            # 닫힌 선은 시작점으로 돌아와서 끝냄
        mm = np.empty_like(p, dtype=np.float64)
        mm[:, 0] = ox + (p[:, 0] - x0) * s
        mm[:, 1] = oy + (y1 - p[:, 1]) * s       # 사진 y 는 아래로, 기계 y 는 위로
        out.append(mm)
    return out


def order_paths(paths):
    """펜 든 채 이동하는 거리를 줄이도록 가까운 선부터 (원점에서 출발하는 greedy, 선 방향 뒤집기 포함)"""
    remaining, ordered, pos = list(paths), [], np.zeros(2)
    while remaining:
        d0 = [np.linalg.norm(p[0] - pos) for p in remaining]
        d1 = [np.linalg.norm(p[-1] - pos) for p in remaining]
        i0, i1 = int(np.argmin(d0)), int(np.argmin(d1))
        if d1[i1] < d0[i0]:
            p = remaining.pop(i1)[::-1]
        else:
            p = remaining.pop(i0)
        ordered.append(p)
        pos = p[-1]
    return ordered


def merge_lines(paths, tol):
    """끝점이 tol(mm) 안으로 붙은 선을 하나로 잇는다. 필요하면 선 방향을 뒤집는다 (vpype linemerge 와 같은 일).
    점은 하나도 버리지 않고 이어 붙이므로 그림 모양은 그대로다"""
    rest = [np.asarray(p, float) for p in paths]
    out = []
    while rest:
        cur = rest.pop(0)
        changed = True
        while changed and rest:
            changed = False
            starts = np.array([q[0] for q in rest])
            ends = np.array([q[-1] for q in rest])
            # 지금 선의 끝에 붙는 것: 그 선의 시작이 가깝거나(그대로), 끝이 가까우면(뒤집어서)
            d_s = np.linalg.norm(starts - cur[-1], axis=1)
            d_e = np.linalg.norm(ends - cur[-1], axis=1)
            i, j = int(np.argmin(d_s)), int(np.argmin(d_e))
            if min(d_s[i], d_e[j]) <= tol:
                q = rest.pop(i) if d_s[i] <= d_e[j] else rest.pop(j)[::-1]
                cur = np.vstack([cur, q])
                changed = True
                continue
            # 지금 선의 시작 앞에 붙는 것
            d_s = np.linalg.norm(starts - cur[0], axis=1)
            d_e = np.linalg.norm(ends - cur[0], axis=1)
            i, j = int(np.argmin(d_s)), int(np.argmin(d_e))
            if min(d_s[i], d_e[j]) <= tol:
                q = rest.pop(j) if d_e[j] <= d_s[i] else rest.pop(i)[::-1]
                cur = np.vstack([q, cur])
                changed = True
        out.append(cur)
    return out


def two_opt(paths, passes=250):
    """그리는 순서를 two-opt 로 다듬어 펜 든 이동을 줄인다. 선 방향 뒤집기도 함께 본다.

    vpype vpype_cli/operations.py 의 linesort --two-opt 구현을 옮겨 왔다:
      vpype — https://github.com/abey79/vpype
      Copyright (c) 2019-2022 Antoine Beyeler & Contributors
      MIT License (전문: https://github.com/abey79/vpype/blob/master/LICENSE)"""
    n = len(paths)
    if n < 3:
        return list(paths)
    # 줄마다 [시작점, 번호, ~번호(뒤집힘 표시), 끝점] 을 복소수로
    ep = np.zeros((n, 4), dtype=complex)
    for k, p in enumerate(paths):
        ep[k] = complex(*p[0]), k, ~k, complex(*p[-1])
    i0 = np.arange(0, n - 1)
    i1 = i0 + 1
    min_value = -1e-10
    for _ in range(passes):
        improved = False
        first = ep[0][0]
        ups, downs = ep[i0, -1], ep[i1, 0]
        delta = np.abs(first - downs) - np.abs(ups - downs)
        k = int(np.argmin(delta))
        if delta[k] < min_value:
            ep[: k + 1] = np.flip(ep[: k + 1], (0, 1))
            improved = True
        for mid in range(1, n - 1):
            idx = np.arange(mid, n - 1)
            src, dst = ep[mid - 1, -1], ep[mid, 0]
            ups, downs = ep[idx, -1], ep[idx + 1, 0]
            delta = np.abs(src - ups) + np.abs(dst - downs) - np.abs(ups - downs) - np.abs(src - dst)
            k = int(np.argmin(delta))
            if delta[k] < min_value:
                ep[mid: mid + k + 1] = np.flip(ep[mid: mid + k + 1], (0, 1))
                improved = True
        last = ep[-1, -1]
        ups, downs = ep[i0, -1], ep[i1, 0]
        delta = np.abs(ups - last) - np.abs(ups - downs)
        k = int(np.argmin(delta))
        if delta[k] < min_value:
            ep[k + 1:] = np.flip(ep[k + 1:], (0, 1))
            improved = True
        if not improved:
            break
    out = []
    for k in ep[:, 1].real.astype(int):
        out.append(paths[~k][::-1] if k < 0 else paths[k])
    return out


def optimize(paths, merge_mm=None, use_two_opt=True):
    """그리는 시간 줄이기 — 그림 모양은 그대로 두고 펜 든 이동과 펜 오르내림만 줄인다.
      1. 끝점이 merge_mm 안으로 붙은 선은 하나로 잇는다 (펜을 한 번 덜 든다)
      2. 원점에서 가까운 선부터 greedy 로 순서를 정한다 (vpype linesort 기본과 같은 방식)
      3. two-opt 로 순서를 한 번 더 다듬는다
    two-opt 는 원점에서 출발·도착하는 길을 모르므로, greedy·two-opt·뒤집은 two-opt 중 펜 든 이동이 가장 짧은 것을 쓴다"""
    merge_mm = MERGE_MM if merge_mm is None else merge_mm
    if not paths:
        return []
    merged = merge_lines(paths, merge_mm) if merge_mm > 0 else list(paths)
    greedy = order_paths(merged)
    if not use_two_opt or len(greedy) < 3:
        return greedy
    out = two_opt(greedy)
    return min([greedy, out, [p[::-1] for p in out[::-1]]], key=pen_up_length)


def pen_up_length(paths):
    """펜 든 채 움직이는 거리 (원점 → 첫 선, 선 사이, 마지막 → 원점)"""
    if not paths:
        return 0.0
    d = np.linalg.norm(paths[0][0])
    for a, b in zip(paths, paths[1:]):
        d += np.linalg.norm(b[0] - a[-1])
    return float(d + np.linalg.norm(paths[-1][-1]))


# ======================= 6. G-code + 미리보기 =======================
def make_gcode(paths, cfg=None):
    cfg = cfg or CFG
    up, down = machine.pen_up_lines(cfg), machine.pen_down_lines(cfg)
    f = cfg["speed"]["draw"]
    g = ["G21", "G90"] + up
    for p in paths:
        g.append(f"G0 X{p[0][0]:.2f} Y{p[0][1]:.2f}")
        g += down
        g += [f"G1 X{x:.2f} Y{y:.2f} F{f:.0f}" for x, y in p[1:]]
        g += up
    g += ["G0 X0 Y0"]
    return g


def estimate_seconds(gcode, cfg=None):
    """가속·감속까지 넣은 예상 시간 (초). 실제 기계에서 재 보면 machine.json 의 speed 를 맞춘다"""
    import motion
    cfg = cfg or CFG
    sp = cfg["speed"]
    ends = motion.estimate(gcode, accel=sp["accel"], jd=sp["junction_deviation"], max_rate=sp["travel"])
    return (ends[-1] if ends else 0.0) * float(sp.get("time_factor", 1.0) or 1.0)


def learn_time(job, g, cfg=None):
    """진짜 기계로 다 그렸으면 「실제 ÷ 계산」 비율을 machine.json 에 저장해 다음 예상 시간에 쓴다.
    가짜 GRBL 이나 30초 안쪽 짧은 그림은 건너뛴다. 지난 값과 반반 섞어 한 번 튄 값에 휘둘리지 않게 한다"""
    cfg = cfg or CFG
    if getattr(g, "fake", None) or not job.measured_factor or job.total < 30:
        return None
    old = float(cfg["speed"].get("time_factor", 1.0) or 1.0)
    new = round(job.measured_factor if old == 1.0 else (old + job.measured_factor) / 2, 3)
    cfg["speed"]["time_factor"] = new
    saved = machine.load()
    saved["speed"]["time_factor"] = new
    machine.save(saved)
    print(f"예상 시간 보정: 실제가 계산의 {job.measured_factor:.2f}배 → 다음부터 {new:.2f}배로 계산")
    return new


def timeline(gcode, cfg=None):
    """G-code → 재생용 시간표. 원소는 [t 초, x mm, y mm, pen(1=내림)] 이고, 위치·펜·시각이 바뀌는 줄만 남긴다.
    브라우저는 이웃한 두 원소 사이를 직선으로 보간해 펜을 움직인다.
    시각은 estimate_seconds 와 같은 계산(GRBL planner 식 × time_factor)이다"""
    import motion
    cfg = cfg or CFG
    sp = cfg["speed"]
    k = float(sp.get("time_factor", 1.0) or 1.0)
    ends = motion.estimate(gcode, accel=sp["accel"], jd=sp["junction_deviation"], max_rate=sp["travel"])
    down_cmd = machine.pen_down_lines(cfg)[0].upper()
    up_cmd = machine.pen_up_lines(cfg)[0].upper()
    interp = motion.Interpreter()
    pen = 0
    rows = [[0.0, 0.0, 0.0, 0]]
    for i, line in enumerate(gcode):
        interp.parse(line, i)
        u = line.strip().upper()
        if u == down_cmd:
            pen = 1
        elif u == up_cmd:
            pen = 0
        row = [round(ends[i] * k, 3), round(interp.pos[0], 2), round(interp.pos[1], 2), pen]
        if row != rows[-1]:
            rows.append(row)
    return rows


def detected_preview(img, mask, side=480):
    """찾은 대상 테두리를 그린 작은 JPEG (data URL)"""
    import base64
    vis = img.copy()
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(vis, cnts, -1, (0, 160, 255), max(2, int(max(img.shape[:2]) / 300)))
    s = side / max(vis.shape[:2])
    if s < 1:
        vis = cv2.resize(vis, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", vis, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode()


def result_json(img, obj, mode="detail", cfg=None):
    """대상 하나 → 웹 체험판·프리셋이 쓰는 결과(JSON 으로 바꿀 수 있는 dict)"""
    cfg = cfg or CFG
    mode = resolve_mode(mode, obj)
    paths, gcode, info = build(img, obj, mode, cfg)
    return {
        "mode": mode,
        "info": {"lines": info["lines"], "length_m": round(info["length_m"], 2),
                 "seconds": round(info["seconds"]), "kind": obj.get("kind")},
        "paper": [cfg["paper"]["width"], cfg["paper"]["height"]],
        "paths": [[[round(float(x), 2), round(float(y), 2)] for x, y in p] for p in paths],
        "timeline": timeline(gcode, cfg),
        "travel_mm_s": cfg["speed"]["travel"] / 60.0,
        "detected": detected_preview(img, obj["mask"]),
        **({"pen_mm": float(cfg["pen"].get("width_mm", 0.3) or 0.3)} if mode in ("photo", "photo_nobg") else {}),
    }


def fmt_time(sec):
    sec = int(round(sec))
    return f"{sec // 60}분 {sec % 60:02d}초" if sec >= 60 else f"{sec}초"


def save_preview(paths, out_png, cfg=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    cfg = cfg or CFG
    pw, ph = cfg["paper"]["width"], cfg["paper"]["height"]
    fig, ax = plt.subplots(figsize=(4.2, 4.2 * ph / pw), dpi=150)
    ax.add_patch(plt.Rectangle((0, 0), pw, ph, fill=False, color="0.6"))
    for p in paths:
        ax.plot(p[:, 0], p[:, 1], "k-", lw=0.7)
    ax.set_xlim(-2, pw + 2); ax.set_ylim(-2, ph + 2)
    ax.set_aspect("equal"); ax.axis("off")
    fig.savefig(out_png, bbox_inches="tight"); plt.close(fig)


def path_length(paths):
    return sum(float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) for p in paths)


# ======================= SVG (Mural 「Path Tracing」 방식) =======================
def is_svg(data):
    """파일 바이트가 SVG 인가 (BOM·<?xml 머리·주석이 앞에 있어도)"""
    head = data[:2048].lstrip(b"\xef\xbb\xbf").lstrip().lower()
    return head.startswith(b"<svg") or (head.startswith(b"<?xml") or head.startswith(b"<!--")) and b"<svg" in head


def svg_paths(data, samples=1500):
    """SVG 안의 선을 그대로 점 목록으로 (svgelements, MIT). 픽셀에서 선을 찾지 않으니 그린 그대로 깔끔하다.
    변환(transform)·viewBox 를 적용하고, 선도 칠도 없는(보이지 않는) 도형은 뺀다.
    SVG 는 도형을 차례로 겹쳐 쌓으므로, 뒤에 오는 칠한 도형에 가려진 선 구간은 그리지 않는다
    (곰 이모지에서 얼굴 뒤 귀 동그라미가 얼굴 위로 다 그려졌다).
    반환: [(Nx2 배열 SVG 좌표(y 아래로), 닫힌선 여부)]"""
    from io import BytesIO
    from svgelements import SVG, Close, Path, Shape
    root = SVG.parse(BytesIO(data), reify=True)
    visible = lambda c: c is not None and str(c).lower() not in ("none", "transparent") and getattr(c, "alpha", 255) != 0
    shapes = []                                   # (Path, 칠했나)
    for el in root.elements():
        if not isinstance(el, Shape):
            continue
        if not (visible(el.stroke) or visible(el.fill)):
            continue
        path = Path(el)
        path.reify()
        if len(path):
            shapes.append((path, visible(el.fill)))
    if not shapes:
        return []
    boxes = np.array([b for b in (sh.bbox() for sh, _ in shapes) if b is not None])
    bx0, by0 = float(boxes[:, 0].min()), float(boxes[:, 1].min())
    size = max(float(boxes[:, 2].max()) - bx0, float(boxes[:, 3].max()) - by0, 1e-6)
    step = size / samples                         # 그림 크기의 1/1500 간격으로 점을 찍는다
    # 도형마다 서브패스 점들
    per = []
    for sh, filled in shapes:
        subs = []
        for sub in sh.as_subpaths():
            sp = Path(sub)
            L = sp.length()
            if not L or L < step:
                continue
            n = max(2, int(np.ceil(L / step)) + 1)
            pts = sp.npoint(np.linspace(0, 1, n))
            arr = np.array([[float(q[0]), float(q[1])] for q in pts])
            closed = isinstance(list(sub)[-1], Close) or np.linalg.norm(arr[0] - arr[-1]) < step
            subs.append((arr, closed))
        per.append((subs, filled))
    # 가림 판정: 앞(뒤에 오는) 칠한 도형들을 래스터 한 장에 쌓아 가며, 그 안에 든 점은 끊는다
    G = 2000.0 / size                             # 래스터 배율 (긴 변 2000px)
    W, H = int((float(boxes[:, 2].max()) - bx0) * G) + 4, int((float(boxes[:, 3].max()) - by0) * G) + 4
    cover = np.zeros((H, W), np.uint8)
    out = []
    for subs, filled in reversed(per):
        inner = cv2.erode(cover, np.ones((5, 5), np.uint8))   # 경계에 딱 붙은 선은 남긴다
        for arr, closed in subs:
            ij = np.clip(np.round((arr - [bx0, by0]) * G).astype(int) + 2, 0, [W - 1, H - 1])
            hidden = inner[ij[:, 1], ij[:, 0]] > 0
            if not hidden.any():
                out.append((arr, closed))
                continue
            if closed and not hidden[0] and not hidden[-1]:     # 닫힌 선이 가운데서 끊기면 처음·끝 조각을 잇는다
                k = int(np.argmax(hidden))
                arr, hidden = np.roll(arr[:-1], -k, 0), np.roll(hidden[:-1], -k)
            run = []
            for pt, hd in zip(arr, hidden):
                if hd:
                    if len(run) > 1:
                        out.append((np.array(run), False))
                    run = []
                else:
                    run.append(pt)
            if len(run) > 1:
                out.append((np.array(run), False))
        if filled:
            polys = [np.round((a - [bx0, by0]) * G).astype(np.int32) + 2 for a, _ in subs if len(a) > 2]
            if polys:
                layer = np.zeros_like(cover)
                cv2.fillPoly(layer, polys, 255)               # 구멍(도넛)은 짝홀 규칙으로 빈다
                cover |= layer
    out.reverse()                                 # 원래 그리는 순서로
    return out


def svg_preview(raw, side=480):
    """SVG 선을 흰 바탕에 그린 작은 그림 (BGR)"""
    pts = np.vstack([p for p, _ in raw])
    x0, y0 = pts.min(0)
    sc = (side - 20) / max(float((pts.max(0) - pts.min(0)).max()), 1e-6)
    canvas = np.full((side, side, 3), 255, np.uint8)
    for p, closed in raw:
        q = ((p - [x0, y0]) * sc + 10).astype(np.int32)
        cv2.polylines(canvas, [q], closed, (30, 30, 30), 2, cv2.LINE_AA)
    return canvas


def build_svg(data, cfg=None):
    """SVG → (mm 선 목록, G-code, 정보, SVG 좌표 선). 대상 분리·선 찾기를 건너뛰고 SVG 의 선을 그대로 쓴다"""
    cfg = cfg or CFG
    raw = svg_paths(data)
    mm = to_mm(raw, cfg)
    if not mm:
        raise RuntimeError("그릴 선이 없음 (SVG 안에 보이는 선이나 도형이 없음)")
    paths = optimize(mm)
    gcode = make_gcode(paths, cfg)
    sec = estimate_seconds(gcode, cfg)
    info = {"lines": len(paths), "length_m": path_length(paths) / 1000, "pen_up_m": pen_up_length(paths) / 1000,
            "seconds": sec, "lines_before": len(paths), "pen_up_before_m": pen_up_length(paths) / 1000, "seconds_before": sec}
    return paths, gcode, info, raw


def result_json_svg(data, cfg=None):
    """SVG → 웹 체험판이 쓰는 결과 (result_json 과 같은 모양, kind vector)"""
    cfg = cfg or CFG
    paths, gcode, info, raw = build_svg(data, cfg)
    import base64
    ok, buf = cv2.imencode(".jpg", svg_preview(raw), [cv2.IMWRITE_JPEG_QUALITY, 85])
    return {
        "mode": "svg",
        "info": {"lines": len(paths), "length_m": round(path_length(paths) / 1000, 2),
                 "seconds": round(info["seconds"]), "kind": "vector"},
        "paper": [cfg["paper"]["width"], cfg["paper"]["height"]],
        "paths": [[[round(float(x), 2), round(float(y), 2)] for x, y in p] for p in paths],
        "timeline": timeline(gcode, cfg),
        "travel_mm_s": cfg["speed"]["travel"] / 60.0,
        "detected": "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode(),
    }


# ======================= 사진 그대로 (명암 지그재그) =======================
# 테두리를 따는 대신, 사진의 밝고 어두운 정도를 펜이 종이를 덮는 양으로 바꿔 그린다 (하프톤).
# 가로줄을 긋되 어두운 곳일수록 크게·촘촘하게 지그재그로 흔들어 많이 덮고, 밝은 곳은 곧게,
# 곧은 줄 하나보다 밝은 곳은 몇 줄에 한 줄만 긋는다. 흰 곳은 펜을 든다.
# Mural(nikivanov/mural, CC BY-NC) 의 Raster Zig-Zag 와 같은 원리를 직접 구현했다(코드 복사 아님).
# Mural 은 진폭만 바꿔서 직선 한 줄보다 밝은 회색을 못 그린다(하늘이 줄무늬로 갈림). 그래서
# 꺾는 간격과 줄 건너뛰기를 더했다. 실측 비교: vault 「펜 플로터 사진 그리기 방식 비교」.
TONE_SPACING_X = 3.0          # 줄 간격 = 펜 굵기 × 이 값 (0.3mm 펜이면 0.9mm). 실측에서 가장 사진에 가까웠다
TONE_SKIP_MAX = 6             # 밝은 곳: 최대 몇 줄에 한 줄까지 건너뛰나. 이보다 밝으면 흰색(펜 듦)
TONE_SAMPLE_MM = 0.1          # 줄을 따라 어둠을 재는 간격


def tone_darkness(img, mask=None):
    """사진 → 어둠(0 흰색 … 1 검정). 가장 밝은 1% 와 가장 어두운 1% 를 양 끝으로 늘려 대비를 맞춘다.
    mask 를 주면 대상 픽셀만으로 1%·99% 를 잰다"""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    sel = g[mask > 0] if mask is not None and (mask > 0).any() else g
    lo, hi = np.percentile(sel, [1, 99])
    if hi - lo < 32:                              # 거의 한 색(빈 종이 등): 늘리면 잡티가 검정이 되니 그대로 쓴다
        lo, hi = 0.0, 255.0
    d = 1.0 - np.clip((g.astype(np.float64) - lo) / max(float(hi - lo), 1.0), 0.0, 1.0)
    # 실측(0.3mm 펜, 덮는 비율을 그려서 잼): 어둠 0.5 까지는 덮는 비율이 어둠과 거의 같고, 그 위는 지그재그끼리
    # 겹쳐 덜 늘어 0.85 쯤에서 다 찬다. 그래서 0.5 위를 0.85 에서 1 이 되게 늘린다
    return np.where(d < 0.5, d, np.minimum(1.0, 0.5 + (d - 0.5) * (0.5 / 0.35)))


def tone_paths(img, cfg=None, mask=None):
    """사진 전체를 종이 여백 안에 꽉 차게 (비율 유지) 명암 지그재그로. 반환: mm 선 목록 (기계 좌표, y 위로)
    mask 를 주면 배경을 지운다: 대상 상자만 잘라 종이에 크게 놓고, 대상 밖은 흰색(펜 듦)으로.
    대상 안의 대비도 대상 픽셀만으로 맞춘다 (얼굴 실측에서 배경을 지웠을 때 원본과 톤이 가장 닮았다)"""
    cfg = cfg or CFG
    if mask is not None and (mask > 0).any():
        ys, xs = np.nonzero(mask)
        pad = int(0.02 * max(img.shape[:2]))
        y0, y1 = max(ys.min() - pad, 0), min(ys.max() + pad + 1, img.shape[0])
        x0, x1 = max(xs.min() - pad, 0), min(xs.max() + pad + 1, img.shape[1])
        img, mask = img[y0:y1, x0:x1], mask[y0:y1, x0:x1]
    pen = float(cfg["pen"].get("width_mm", 0.3) or 0.3)
    spacing = pen * TONE_SPACING_X
    # 꺾는 간격 상한을 줄 간격으로 묶어 무늬를 고르게 한다 (2mm 까지 벌리면 중간 밝기가 들쭉날쭉한 선이 됐다)
    # 진폭 상한 = 줄 간격의 절반 → 가장 어두운 곳에서 이웃 줄과 맞닿아 검정이 된다 (Mural 과 같은 기준)
    a_max, s_min, s_max = spacing * 0.5, pen, spacing
    base = pen / spacing                          # 곧은 줄 하나가 덮는 비율
    pw, ph, margin = cfg["paper"]["width"], cfg["paper"]["height"], cfg["paper"]["margin"]
    dark = tone_darkness(img, mask)
    if mask is not None:                          # 대상 밖은 흰색, 경계는 살짝 부드럽게
        soft = cv2.GaussianBlur((mask > 0).astype(np.float64), (0, 0), max(1.0, 0.004 * max(mask.shape)))
        dark = dark * soft
    h, w = dark.shape
    area_w, area_h = pw - 2 * margin, ph - 2 * margin
    s = min(area_w / w, area_h / h)               # mm per px
    W, H = w * s, h * s
    ox, oy = margin + (area_w - W) / 2, margin + (area_h - H) / 2
    dark = cv2.GaussianBlur(dark, (0, 0), max(pen / s, 0.5))      # 펜 굵기보다 작은 무늬는 못 그린다
    sat = np.pad(dark, ((1, 0), (1, 0))).cumsum(0).cumsum(1)       # 사각형 평균을 빠르게
    xs = np.arange(0, W + 1e-9, TONE_SAMPLE_MM)
    r = spacing / 2                               # 펜이 덮는 띠(줄 간격) 안의 평균 어둠

    def row_dark(y):
        x0 = np.clip(((xs - r) / s).astype(int), 0, w - 1); x1 = np.clip(((xs + r) / s).astype(int) + 1, 1, w)
        y0 = min(max(int((y - r) / s), 0), h - 1); y1 = min(max(int((y + r) / s) + 1, y0 + 1), h)
        x1 = np.maximum(x1, x0 + 1)
        tot = sat[y1, x1] - sat[y0, x1] - sat[y1, x0] + sat[y0, x0]
        return tot / ((x1 - x0) * (y1 - y0))

    paths, cur = [], []

    def cut():
        nonlocal cur
        if len(cur) > 1:
            p = np.array(cur)
            # 곧은 구간의 가운데 점은 빼서 G-code 줄 수를 줄인다 (앞뒤 점과 y 가 같은 점)
            keep = np.ones(len(p), bool)
            keep[1:-1] = ~((p[1:-1, 1] == p[:-2, 1]) & (p[1:-1, 1] == p[2:, 1]))
            paths.append(p[keep])
        cur = []

    for i, y in enumerate(np.arange(spacing / 2, H, spacing)):
        d_row = cv2.GaussianBlur(row_dark(y).reshape(1, -1), (0, 0), sigmaX=spacing / TONE_SAMPLE_MM / 2).ravel()
        fwd = i % 2 == 0                          # 줄마다 방향을 바꿔 펜 든 이동을 줄인다
        x, sgn = (0.0, 1) if fwd else (W, 1)
        while 0.0 <= x <= W:
            d = float(np.interp(x, xs, d_row))
            if d < base:                          # 곧은 줄보다 밝음: q = d/base 만큼의 줄만 긋는다
                q = d / base                      # 줄 번호 i 에서 floor 가 바뀌는 줄만 → 평균 q 비율 (반올림 계단 없음)
                draw = d >= base / TONE_SKIP_MAX * 0.6 and np.floor((i + 1) * q) != np.floor(i * q)
                if draw:
                    cur.append((x, y))
                else:
                    cut()
                step = 0.5
            else:
                slope = np.sqrt(max((d / base) ** 2 - 1.0, 0.0))     # 덮는 양 = 곧은 줄 × √(1+기울기²)
                if slope < 1e-3:
                    step, amp = s_max, 0.0
                else:
                    step = min(max(2 * a_max / slope, s_min), s_max)
                    amp = min(slope * step / 2, a_max)
                cur.append((x, y + sgn * amp))
                sgn = -sgn
            x += step if fwd else -step
        cut()
    out = []
    for p in paths:
        mm = np.empty_like(p)
        mm[:, 0] = ox + p[:, 0]
        mm[:, 1] = oy + (H - p[:, 1])             # 사진 y 는 아래로, 기계 y 는 위로
        out.append(mm)
    return join_rows(out, 2 * spacing)


def join_rows(paths, gap):
    """끝점과 다음 줄 시작점이 gap 안이면 펜을 들지 않고 잇는다 (줄을 번갈아 그리니 대개 바로 옆이다)"""
    if not paths:
        return []
    out = [paths[0]]
    for p in paths[1:]:
        if np.linalg.norm(p[0] - out[-1][-1]) <= gap:
            out[-1] = np.vstack([out[-1], p])
        else:
            out.append(p)
    return out


def resolve_mode(mode, obj):
    """「자동」이면 실사 사진은 사진 그대로(명암), 그림(캐릭터·선화·일러스트)은 안쪽 선까지(선 따기)"""
    if mode == "auto":
        return "photo" if obj.get("kind") == "photo" else "detail"
    return mode


def build(img, obj, mode="detail", cfg=None):
    """대상 하나 → (mm 선 목록, G-code, 정보). 웹·명령줄이 같이 쓴다
    mode "photo" 는 대상을 떼지 않고 사진 전체를 명암으로 그린다 (사진 그대로)"""
    cfg = cfg or CFG
    mode = resolve_mode(mode, obj)
    if mode in ("photo", "photo_nobg"):
        paths = tone_paths(img, cfg, obj["mask"] if mode == "photo_nobg" else None)
        if not paths:
            raise RuntimeError("그릴 선이 없음 (사진이 거의 흰색)")
        gcode = make_gcode(paths, cfg)
        sec = estimate_seconds(gcode, cfg)
        info = {"lines": len(paths), "length_m": path_length(paths) / 1000,
                "pen_up_m": pen_up_length(paths) / 1000, "seconds": sec,
                "lines_before": len(paths), "pen_up_before_m": pen_up_length(paths) / 1000, "seconds_before": sec}
        return paths, gcode, info
    if obj.get("kind") == "ai":              # AI 선화: 그림의 선을 빠짐없이 그대로 (genline.py)
        mm = to_mm(ai_line_paths(img, cfg=cfg), cfg)
        mm = [p for p in mm if path_length([p]) >= 0.4]
        if not mm:
            raise RuntimeError("그릴 선이 없음 (AI 선화가 비었음)")
        before = order_paths(mm)
        paths = optimize(mm)
        gcode = make_gcode(paths, cfg)
        info = {"lines": len(paths), "length_m": path_length(paths) / 1000,
                "pen_up_m": pen_up_length(paths) / 1000, "seconds": estimate_seconds(gcode, cfg),
                "lines_before": len(before), "pen_up_before_m": pen_up_length(before) / 1000,
                "seconds_before": estimate_seconds(make_gcode(before, cfg), cfg)}
        return paths, gcode, info
    raw = extract_paths(img, obj["mask"], ink=obj.get("ink"), mode=mode, kind=obj.get("kind"))
    mm = to_mm(raw, cfg)
    if obj.get("kind") == "photo":           # 실사: 짧은 열린 선은 대부분 털·옷감 잡선이라 길이로 버린다
        # 닫힌 고리(선을 채우는 테두리)는 짧아도 남긴다. 버리면 눈 같은 작은 선 속에 구멍이 났다
        mm = [p for p in mm if np.allclose(p[0], p[-1]) or path_length([p]) >= MIN_LEN_MM]
        mm = drop_lonely_short(mm, MIN_LEN_MM)
    else:                                    # 그림: 갈림길 사이 짧은 진짜 선은 남기고 외딴 잡선만 버린다
        mm = drop_lonely_short(mm, MIN_LEN_MM)
    if not mm:
        raise RuntimeError("그릴 선이 없음 (물체가 너무 작거나 마스크가 비었음)")
    before = order_paths(mm)
    paths = optimize(mm)
    gcode = make_gcode(paths, cfg)
    info = {
        "lines": len(paths),
        "length_m": path_length(paths) / 1000,
        "pen_up_m": pen_up_length(paths) / 1000,
        "seconds": estimate_seconds(gcode, cfg),
        "lines_before": len(before),
        "pen_up_before_m": pen_up_length(before) / 1000,
        "seconds_before": estimate_seconds(make_gcode(before, cfg), cfg),
    }
    return paths, gcode, info


# ======================= 7. 플로터로 전송 =======================
_BOARD_WORDS = ("arduino", "usbmodem", "ch340", "ch34", "wchusbserial", "usb-serial", "usbserial", "cp210")


def find_port(port):
    """'auto' 면 아두이노로 보이는 시리얼 포트를 찾아 이름을 돌려준다 (윈도 COM3 / 맥 /dev/cu.usbmodem…).
    그 밖의 값(포트 이름, socket://…)은 그대로 돌려준다."""
    if port != "auto":
        return port
    from serial.tools import list_ports
    ports = list(list_ports.comports())
    cand = [p for p in ports if any(w in f"{p.device} {p.description} {p.hwid}".lower() for w in _BOARD_WORDS)]
    if len(cand) == 1:
        print(f"아두이노 포트 자동 선택: {cand[0].device} ({cand[0].description})")
        return cand[0].device
    listing = "\n".join(f"  {p.device}  {p.description}" for p in ports) or "  (연결된 시리얼 포트 없음)"
    hint = "" if cand else " USB 선이 아두이노에 꽂혔는지, 충전 전용 선이 아닌지 보세요."
    raise SystemExit(("아두이노로 보이는 포트가 여러 개예요" if cand else "아두이노 포트를 못 찾았어요")
                     + f".{hint} 포트를 알면 --grbl 에 직접 적어 주세요.\n" + listing)


def open_grbl(port, fake_speed=1.0, fake_pen=None):
    """포트 이름 → 연결된 grbl.Grbl. port 가 'fake' 면 가짜 GRBL 을 이 프로그램 안에 띄워 붙는다"""
    import grbl
    fake = None
    if port == "fake":
        import fakegrbl
        settings = {int(k[1:]): float(v) for k, v in CFG["grbl"].items()}
        fake = fakegrbl.FakeGrbl(settings, speed=fake_speed, pen=fake_pen or CFG["pen"]["mode"])
        fake.start(port=0)
        port = fake.url()
        print(f"가짜 GRBL 사용 ({fake_speed:g}배속, 펜 {fake.pen_kind}) → {port}")
    g = grbl.Grbl(find_port(port)).connect()
    g.fake = fake
    return g


def home_machine(g, cfg=None):
    """리밋 스위치로 원점 찾기. 켤 때 GRBL 이 잠겨 있으면($22=1) 잠깐 풀어 펜부터 들고 $H.
    종이 원점(G54)은 스위치 기준으로 저장돼 있어서, 찾고 나면 지난번과 같은 자리에 그린다"""
    cfg = cfg or CFG
    if g.alarm or g.status["state"] == "Alarm":
        g.unlock()
    for ln in machine.pen_up_lines(cfg):        # 펜을 든 채로 움직여야 종이에 줄이 안 생긴다
        g.command(ln)
    g.finish_motion()
    g.home()
    g.wait_status(1.0)


def draw(gcode, g, cfg=None):
    """명령줄에서 그리기. Ctrl+C 를 누르면 펜을 들고 멈춘 뒤 원점으로 (취소)"""
    import grbl
    job = grbl.Job(g, gcode, cfg or CFG).start()
    last = -1
    try:
        while job.state in ("ready", "running", "paused"):
            p = int(job.progress)
            if p != last:
                last = p
                print(f"\r  그리는 중 {p:3d}%  남은 시간 약 {fmt_time(job.remaining)}   ", end="", flush=True)
            time.sleep(0.2)
    except KeyboardInterrupt:
        print("\n취소 중 (펜 들고 원점으로)...")
        job.cancel()
    job.wait(120)
    print()
    if job.state == "error":
        raise RuntimeError(job.error)
    if job.state == "done":
        learn_time(job, g, cfg)
    return job.state


# ======================= 실행 =======================
def main():
    ap = argparse.ArgumentParser(description="사진 → 선 → 펜 플로터")
    ap.add_argument("photo", nargs="?", help="사진 파일")
    ap.add_argument("--camera", type=int, help="웹캠 번호 (보통 0)")
    ap.add_argument("--grbl", help="플로터 포트 (COM3, /dev/cu.usbmodem1101, auto, fake=가짜 GRBL)")
    ap.add_argument("--fake-speed", type=float, default=1.0, help="가짜 GRBL 흉내 속도 배수")
    ap.add_argument("--pick", type=int, help="물체 번호 바로 지정 (1부터)")
    ap.add_argument("--outline-only", action="store_true", help="바깥 외곽선만 (눈·입 같은 안쪽 선 빼기)")
    ap.add_argument("--color", action="store_true", help="색 영역별 경계선으로 그리기")
    ap.add_argument("--detail", action="store_true", help=argparse.SUPPRESS)  # 예전 옵션 (이제 기본)
    ap.add_argument("--out", default="out", help="결과 저장 폴더")
    a = ap.parse_args()
    if a.photo is None and a.camera is None:
        ap.error("사진 파일이나 --camera 중 하나는 필요함")

    os.makedirs(a.out, exist_ok=True)
    img = load_image(a.photo, a.camera)
    items = detect_objects(img)
    save_detections(img, items, os.path.join(a.out, "detected.png"))
    names = [o["name"] for o in items]
    print(f"인식된 물체 {len(items)}개: {', '.join(names)}  (확인: {a.out}/detected.png)")

    if a.pick:
        k = min(max(a.pick, 1), len(items)) - 1
    elif len(items) == 1:
        k = 0
    else:
        k = choose_in_terminal(names)
    obj = items[k]
    print(f"선택: {k + 1}. {obj['name']}")

    mode = "color" if a.color else ("outline" if a.outline_only else "detail")
    paths, gcode, info = build(img, obj, mode)

    tag = obj["name"].replace(" ", "_")
    gpath = os.path.join(a.out, f"{tag}.gcode")
    with open(gpath, "w") as f:
        f.write("\n".join(gcode) + "\n")
    cv2.imwrite(os.path.join(a.out, f"{tag}_mask.png"), obj["mask"])
    if mode == "color":
        n = save_color_preview(img, obj["mask"], os.path.join(a.out, f"{tag}_colors.png"))
        print(f"색 {n}가지로 나눔 → {tag}_colors.png")
    save_preview(paths, os.path.join(a.out, f"{tag}_preview.png"))
    print(f"선 {info['lines']}개, 그리는 길이 {info['length_m']:.2f} m, 펜 든 이동 {info['pen_up_m']:.2f} m, "
          f"예상 {fmt_time(info['seconds'])} → {gpath}")
    print(f"  (순서 다듬기 전: 선 {info['lines_before']}개, 펜 든 이동 {info['pen_up_before_m']:.2f} m, "
          f"예상 {fmt_time(info['seconds_before'])})")

    if a.grbl:
        g = open_grbl(a.grbl, a.fake_speed)
        try:
            state = draw(gcode, g)
            print("그리기 완료" if state == "done" else f"그리기 {state}")
        finally:
            if g.fake and g.fake.strokes:
                g.fake.save_trace(os.path.join(a.out, f"{tag}_fake_trace.png"),
                                  (CFG["paper"]["width"], CFG["paper"]["height"]))
                print(f"가짜 GRBL 이 그린 선 → {a.out}/{tag}_fake_trace.png")
            g.close()


if __name__ == "__main__":
    main()
