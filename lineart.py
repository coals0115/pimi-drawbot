"""
실사 사진 → 사람이 그린 듯한 선 그림 (Informative Drawings, CVPR 2022, MIT)

색 경계(Canny)는 사진에서 머리카락·옷감 결까지 잡아 잔선투성이가 된다.
학습된 선화 모델은 윤곽·눈·입처럼 그림에 필요한 선만 남긴다.
(사람 사진 1장 실측: 선 294개 → 206개, 눈·입이 보임)

모델: Kazuhito00/Informative-Drawings-ONNX-Sample 의 ONNX 변환본 (MIT, 512×512, 각 약 18MB)
  contour(기본) : 윤곽 위주. 선이 적고 이어져서 펜으로 빨리 그린다
  opensketch    : 연필 스케치풍. 머리·옷에 빗금이 많아 선이 10배쯤 많다
                  (12-13 실측, 얼굴 사진 2장: 선 491-829개, 한 줄로 그려도 9-14분. contour 는 31-248개, 2-6분)
  anime         : 거의 실루엣 (얼굴 정보 적음)
처음 쓸 때 models/ 에 내려받는다. onnxruntime 만 있으면 맥·윈도 CPU 로 장당 1초 안쪽.

모델에 넣기 전에 사진을 손본다(prepare): 대상 밖을 흰색으로 칠하고, 얼굴이 있으면 머리·어깨만 잘라
모델 입력(512×512)을 얼굴에 쓰게 하고, 피부결은 뭉개고 밝기는 고르게 맞춘다.
12-13 실측: 우주인 사진(얼굴이 작음)은 자르기 전에 눈이 거의 안 보이다가 자른 뒤 눈·입이 또렷해졌다.
DRAWBOT_PREP=0 이면 손질 없이 예전처럼 원본을 통째로 넣는다.
"""
import os
import urllib.request

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(HERE, "models")
URL = "https://github.com/Kazuhito00/Informative-Drawings-ONNX-Sample/raw/main/model/{style}_style_512x512.onnx"
SIZE = 512
STYLE = os.environ.get("DRAWBOT_LINEART", "contour")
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


def face_box(img):
    """가장 큰 사람 얼굴 (x, y, w, h) 픽셀. 맥 Apple Vision 으로 찾고, 못 쓰거나 없으면 None"""
    try:
        import tempfile
        import Vision
        from Foundation import NSURL
    except ImportError:
        return None
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        tmp = f.name
    try:
        cv2.imwrite(tmp, img)
        h = Vision.VNImageRequestHandler.alloc().initWithURL_options_(NSURL.fileURLWithPath_(tmp), None)
        req = Vision.VNDetectFaceRectanglesRequest.alloc().init()
        ok, _ = h.performRequests_error_([req], None)
        res = (req.results() or []) if ok else []
    except Exception:
        return None
    finally:
        os.remove(tmp)
    H, W = img.shape[:2]
    boxes = []
    for o in res:
        b = o.boundingBox()                                  # 0-1 비율, 원점이 왼쪽 아래
        boxes.append((b.origin.x * W, (1 - b.origin.y - b.size.height) * H, b.size.width * W, b.size.height * H))
    return max(boxes, key=lambda b: b[2] * b[3]) if boxes else None


def head_shoulders(shape, box, scale=2.6):
    """얼굴 상자 → 머리카락·어깨까지 들어오는 정사각형 범위 (x0, y0, x1, y1)"""
    x, y, w, h = box
    side = max(w, h) * scale
    cx, cy = x + w / 2, y + h * 0.55                         # 얼굴 가운데보다 살짝 아래: 머리 위보다 어깨를 더
    H, W = shape[:2]
    x0, y0 = max(0, int(cx - side / 2)), max(0, int(cy - side * 0.45))
    return x0, y0, min(W, int(x0 + side)), min(H, int(y0 + side))


def whiten(img, mask):
    """대상 밖을 흰색으로. 경계를 살짝 섞어 잘린 자국이 선으로 잡히지 않게"""
    a = cv2.GaussianBlur((mask > 0).astype(np.float32), (7, 7), 0)[..., None]
    return (img * a + 255 * (1 - a)).astype(np.uint8)


def smooth_light(img):
    """피부결·잡티는 뭉개고 경계는 살린다(bilateral 2번). 밝기 채널만 고르게(CLAHE) 해 한쪽 그림자가 선이 되는 것을 줄인다"""
    s = cv2.bilateralFilter(cv2.bilateralFilter(img, 9, 40, 9), 9, 40, 9)
    l, a, b = cv2.split(cv2.cvtColor(s, cv2.COLOR_BGR2LAB))
    l = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(l)
    return cv2.cvtColor(cv2.merge([l, a, b]), cv2.COLOR_LAB2BGR)


def prepare(img, mask=None):
    """모델에 넣기 전 손질 → (손본 사진, 같은 범위의 마스크). 얼굴이 있으면 머리·어깨만 자른다"""
    if os.environ.get("DRAWBOT_PREP", "1") == "0":
        return img, mask
    box = face_box(img)
    if box is not None:
        x0, y0, x1, y1 = head_shoulders(img.shape, box)
        img = img[y0:y1, x0:x1]
        mask = mask[y0:y1, x0:x1] if mask is not None else None
        print(f"[lineart] 얼굴 찾음 → 머리·어깨만 잘라 선화 모델에 넣음 ({x1 - x0}×{y1 - y0})")
    img = smooth_light(img)
    if mask is not None and mask.any():
        img = whiten(img, mask)
    return img, mask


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
