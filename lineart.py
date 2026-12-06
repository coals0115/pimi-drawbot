"""
실사 사진 → 사람이 그린 듯한 선 그림 (Informative Drawings, CVPR 2022, MIT)

색 경계(Canny)는 사진에서 머리카락·옷감 결까지 잡아 잔선투성이가 된다.
학습된 선화 모델은 윤곽·눈·입처럼 그림에 필요한 선만 남긴다.
(사람 사진 1장 실측: 선 294개 → 206개, 눈·입이 보임)

모델: Kazuhito00/Informative-Drawings-ONNX-Sample 의 ONNX 변환본 (MIT, 512×512, 각 약 18MB)
  opensketch(기본) : 연필 스케치풍, 눈·입·윤곽이 가장 깔끔
  contour          : 윤곽 위주, 옷 주름도 선으로
  anime            : 거의 실루엣 (얼굴 정보 적음)
처음 쓸 때 models/ 에 내려받는다. onnxruntime 만 있으면 맥·윈도 CPU 로 장당 1초 안쪽.
"""
import os
import urllib.request

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(HERE, "models")
URL = "https://github.com/Kazuhito00/Informative-Drawings-ONNX-Sample/raw/main/model/{style}_style_512x512.onnx"
SIZE = 512
STYLE = os.environ.get("DRAWBOT_LINEART", "opensketch")
_sessions = {}


def available():
    try:
        import onnxruntime  # noqa: F401
        return True
    except ImportError:
        return False


def model_path(style):
    path = os.path.join(MODEL_DIR, f"{style}_style_512x512.onnx")
    if not os.path.isfile(path):
        os.makedirs(MODEL_DIR, exist_ok=True)
        url = URL.format(style=style)
        print(f"[lineart] 선화 모델 내려받는 중 (약 18MB, 처음 한 번): {url}")
        tmp = path + ".part"
        urllib.request.urlretrieve(url, tmp)
        os.replace(tmp, path)
    return path


def _session(style):
    if style not in _sessions:
        import onnxruntime as ort
        so = ort.SessionOptions()                      # 메모리를 아끼는 설정 (웹 서버 2GB 안에서 돌게)
        so.enable_cpu_mem_arena = False
        so.enable_mem_pattern = False
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
        _sessions[style] = ort.InferenceSession(model_path(style), so, providers=["CPUExecutionProvider"])
    return _sessions[style]


def sketch(img, style=None):
    """BGR 이미지 → 선 그림 (uint8, 0=검은 선, 255=흰 바탕). 원본 크기 그대로.
    모델은 512×512 정사각형을 받으므로, 비율이 찌그러지지 않게 흰 여백을 붙여 넣고 다시 잘라 낸다"""
    style = style or STYLE
    h, w = img.shape[:2]
    side = max(h, w)
    canvas = np.full((side, side, 3), 255, np.uint8)
    y0, x0 = (side - h) // 2, (side - w) // 2
    canvas[y0:y0 + h, x0:x0 + w] = img
    x = cv2.resize(canvas, (SIZE, SIZE), interpolation=cv2.INTER_AREA)
    x = cv2.cvtColor(x, cv2.COLOR_BGR2RGB).astype(np.float32).transpose(2, 0, 1)[None]   # 0-255 그대로 (원본 예제와 같음)
    s = _session(style)
    out = s.run([s.get_outputs()[0].name], {s.get_inputs()[0].name: x})[0]
    out = np.clip(np.squeeze(out) * 255, 0, 255).astype(np.uint8)
    out = cv2.resize(out, (side, side), interpolation=cv2.INTER_CUBIC)
    return out[y0:y0 + h, x0:x0 + w]


def ink(img, mask=None, style=None, strong=140, weak=205):
    """선 그림에서 그릴 선(흰 255 = 선)만. mask 가 있으면 대상 둘레 조금 바깥까지만 남긴다.

    모델 출력은 연필처럼 진하기가 제각각이라, 기준 하나로 자르면 얼굴처럼 옅게 그린 곳이 빠지거나(낮은 기준)
    털·옷감 잔선이 쏟아진다(높은 기준). 그래서 Canny 처럼 두 기준을 쓴다:
    옅은 선(weak 보다 어두움)은 진한 선(strong 보다 어두움)에 이어져 있을 때만 남긴다"""
    sk = sketch(img, style)
    weak_m = (sk < weak).astype(np.uint8)
    strong_m = sk < strong
    if mask is not None:
        region = cv2.dilate(mask, np.ones((9, 9), np.uint8)) > 0
        weak_m &= region
        strong_m &= region
    n, lab = cv2.connectedComponents(weak_m, connectivity=8)
    keep = np.zeros(n, bool)
    keep[np.unique(lab[strong_m])] = True
    keep[0] = False
    return keep[lab].astype(np.uint8) * 255
