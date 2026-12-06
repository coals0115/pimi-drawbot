"""
그릴 대상 떼어 내기 (전경 분리) — 맥·윈도 공통

사진·그림에서 「눈에 띄는 대상」을 종류와 상관없이 통째로 마스크로 만든다.
YOLO처럼 이름(80종)을 붙이지 않으므로 캐릭터 그림도 잡는다.

어떤 방법을 쓸지는 처음 부를 때 한 번 정한다 (backend_name() 으로 확인)
  1. apple-vision : 맥(macOS 14+)이면 OS 내장 Vision. 설치할 모델 없음, 장당 약 0.1초
  2. onnx         : 그 밖(윈도·리눅스·웹 서버). U²-Net(Apache-2.0, 320×320) ONNX 를 onnxruntime 으로.
                    torch 가 필요 없어 설치가 가볍고, 메모리 약 0.6GB·장당 1초 안쪽이다.
                    모델(약 176MB)은 처음 쓸 때 models/ 에 내려받는다.
                    (BiRefNet_lite ONNX 는 1024×1024 입력이라 메모리를 약 7GB 써서 2GB 웹 서버·보통 노트북에 맞지 않았다.
                     시험 그림 20장 비교에서 U²-Net 은 Apple Vision 과 거의 같고, 캐릭터 여럿·털 사진 경계에서만 조금 못했다)
  3. birefnet     : 같은 모델의 torch 판 (requirements-torch.txt 를 깔았을 때만). GPU 가 있으면 빠르다
  4. none         : 다 못 쓰면 None 을 돌려주고, drawbot 이 예전 방식(배경색 기준)으로 간다

강제로 고르기: 환경변수 DRAWBOT_SEG=apple-vision | onnx | birefnet | none
모델 폴더 바꾸기: 환경변수 DRAWBOT_MODELS (기본: 이 파일 옆 models/)

설치
  공통: pip install -r requirements.txt   (onnxruntime 포함)
  맥 추가: pip install -r requirements-mac.txt
  torch 판을 쓰려면: pip install -r requirements-torch.txt
"""
import os
import platform
import tempfile
import urllib.request

import cv2
import numpy as np

_backend = None      # 정해진 방법 이름
_state = {}          # 불러 둔 모델 (한 번만 불러옴)
MODEL_DIR = os.environ.get("DRAWBOT_MODELS", os.path.join(os.path.dirname(os.path.abspath(__file__)), "models"))
ONNX_FILE = "u2net.onnx"
ONNX_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net.onnx"   # rembg 배포본 (U²-Net 원본 가중치)
ONNX_SIZE = 320
ONNX_MEAN, ONNX_STD = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)


def backend_name():
    _pick()
    return _backend


def foreground_mask(img):
    """BGR 이미지 → uint8 마스크(0/255) 또는 None(쓸 수 있는 방법 없음·대상 못 찾음)"""
    _pick()
    try:
        if _backend == "apple-vision":
            m = _vision(img)
        elif _backend == "onnx":
            m = _onnx(img)
        elif _backend == "birefnet":
            m = _birefnet(img)
        else:
            return None
    except Exception as e:                   # 한 번 실패하면 다음 방법으로 내려감
        print(f"[segment] {_backend} 실패 → 다음 방법으로: {e}")
        _fallback()
        return foreground_mask(img)
    if m is None or not m.any():
        return None
    return m


# ---------------- 방법 고르기 ----------------
def _pick():
    global _backend
    if _backend is not None:
        return
    want = os.environ.get("DRAWBOT_SEG")
    order = [want] if want else (["apple-vision", "onnx", "birefnet"] if platform.system() == "Darwin"
                                 else ["onnx", "birefnet"])
    for name in order + ["none"]:
        if name == "none" or _available(name):
            _backend = name
            break
    print(f"[segment] 대상 분리 방법: {_backend}" + (f" ({_state.get('dev')})" if _backend == "birefnet" else ""))


def _fallback():
    global _backend
    order = ["apple-vision", "onnx", "birefnet", "none"]
    nxt = order[order.index(_backend) + 1:] if _backend in order else ["none"]
    _backend = next(n for n in nxt if n == "none" or _available(n))
    print(f"[segment] 바꾼 방법: {_backend}")


def _available(name):
    try:
        if name == "apple-vision":
            import Vision  # noqa: F401  (pyobjc)
            return hasattr(Vision, "VNGenerateForegroundInstanceMaskRequest")   # macOS 14+
        if name == "onnx":
            import onnxruntime  # noqa: F401
            return True
        if name == "birefnet":
            import torch
            from transformers import AutoModelForImageSegmentation  # noqa: F401
            _state["dev"] = "cuda" if torch.cuda.is_available() else (
                "mps" if torch.backends.mps.is_available() else "cpu")
            return True
    except ImportError:
        return False
    return False


# ---------------- 1. Apple Vision (맥) ----------------
def _vision(img):
    import Quartz
    import Vision
    from Foundation import NSURL
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        tmp = f.name
    try:
        cv2.imwrite(tmp, img)
        h = Vision.VNImageRequestHandler.alloc().initWithURL_options_(NSURL.fileURLWithPath_(tmp), None)
        req = Vision.VNGenerateForegroundInstanceMaskRequest.alloc().init()
        ok, err = h.performRequests_error_([req], None)
        if not ok:
            raise RuntimeError(err)
        res = req.results()
        if not res:
            return None                       # 대상 못 찾음
        obs = res[0]
        buf, err = obs.generateScaledMaskForImageForInstances_fromRequestHandler_error_(obs.allInstances(), h, None)
        if buf is None:
            raise RuntimeError(err)
        Quartz.CVPixelBufferLockBaseAddress(buf, 1)
        try:
            W, H = Quartz.CVPixelBufferGetWidth(buf), Quartz.CVPixelBufferGetHeight(buf)
            bpr = Quartz.CVPixelBufferGetBytesPerRow(buf)
            raw = Quartz.CVPixelBufferGetBaseAddress(buf).as_buffer(bpr * H)
            m = np.frombuffer(raw, np.float32).reshape(H, bpr // 4)[:, :W].copy()   # 0~1 float
        finally:
            Quartz.CVPixelBufferUnlockBaseAddress(buf, 1)
    finally:
        os.remove(tmp)
    m = cv2.resize(m, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_LINEAR)
    return (m > 0.5).astype(np.uint8) * 255


# ---------------- 2. U²-Net ONNX (공통, torch 없이) ----------------
def _onnx_session():
    if "onnx" not in _state:
        import onnxruntime as ort
        path = os.path.join(MODEL_DIR, ONNX_FILE)
        if not os.path.isfile(path):
            os.makedirs(MODEL_DIR, exist_ok=True)
            print(f"[segment] U²-Net 모델 내려받는 중 (약 176MB, 처음 한 번): {ONNX_URL}")
            tmp = path + ".part"
            urllib.request.urlretrieve(ONNX_URL, tmp)
            os.replace(tmp, path)
        so = ort.SessionOptions()                      # 메모리를 아끼는 설정 (웹 서버 2GB 안에서 돌게)
        so.enable_cpu_mem_arena = False
        so.enable_mem_pattern = False
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
        _state["onnx"] = ort.InferenceSession(path, so, providers=["CPUExecutionProvider"])
    return _state["onnx"]


def _onnx(img):
    s = _onnx_session()
    inp = s.get_inputs()[0]
    x = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2RGB), (ONNX_SIZE, ONNX_SIZE),
                   interpolation=cv2.INTER_AREA).astype(np.float32)
    x = x / max(float(x.max()), 1e-6)                  # rembg 와 같은 전처리
    x = (x - np.array(ONNX_MEAN, np.float32)) / np.array(ONNX_STD, np.float32)
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    out = s.run(None, {inp.name: x})[0][0, 0].astype(np.float32)      # 첫 출력이 최종 마스크
    p = (out - out.min()) / max(float(out.max() - out.min()), 1e-6)
    p = cv2.resize(p, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_LINEAR)
    return (p > 0.5).astype(np.uint8) * 255


# ---------------- 3. BiRefNet_lite torch 판 (선택) ----------------
def _birefnet(img):
    import torch
    from PIL import Image
    from torchvision import transforms as T
    if "model" not in _state:
        from transformers import AutoModelForImageSegmentation
        print("[segment] BiRefNet_lite 불러오는 중 (처음 한 번은 다운로드 약 170MB)")
        model = AutoModelForImageSegmentation.from_pretrained("ZhengPeng7/BiRefNet_lite", trust_remote_code=True)
        _state["model"] = model.to(_state["dev"]).eval()
        _state["tf"] = T.Compose([T.Resize((1024, 1024)), T.ToTensor(),
                                  T.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])])
    x = _state["tf"](Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))).unsqueeze(0).to(_state["dev"])
    with torch.no_grad():
        p = _state["model"](x)[-1].sigmoid().cpu()[0].squeeze().numpy()
    p = cv2.resize(p, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_LINEAR)
    return (p > 0.5).astype(np.uint8) * 255
