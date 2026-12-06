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


