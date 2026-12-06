"""
그릴 대상 떼어 내기 (전경 분리) — 맥·윈도 공통

사진·그림에서 「눈에 띄는 대상」을 종류와 상관없이 통째로 마스크로 만든다.
YOLO처럼 이름(80종)을 붙이지 않으므로 캐릭터 그림도 잡는다.

어떤 방법을 쓸지는 처음 부를 때 한 번 정한다 (backend_name() 으로 확인)
  1. apple-vision : 맥(macOS 14+)이면 OS 내장 Vision. 설치할 모델 없음, 장당 약 0.1초
  2. birefnet     : 그 밖(윈도·리눅스, 또는 Vision 실패). BiRefNet_lite(MIT).
                    GPU 가 있으면 cuda / 맥 mps, 없으면 cpu (cpu 는 느릴 수 있음)
  3. none         : 둘 다 못 쓰면 None 을 돌려주고, drawbot 이 예전 방식(배경색 기준)으로 간다

강제로 고르기: 환경변수 DRAWBOT_SEG=apple-vision | birefnet | none

설치
  공통: pip install torch torchvision transformers timm kornia einops pillow
  맥 추가: pip install pyobjc-framework-Vision pyobjc-framework-Quartz
"""
import os
import platform
import tempfile

import cv2
import numpy as np

_backend = None      # 정해진 방법 이름
_state = {}          # 불러 둔 모델 (한 번만 불러옴)


def backend_name():
    _pick()
    return _backend


def foreground_mask(img):
    """BGR 이미지 → uint8 마스크(0/255) 또는 None(쓸 수 있는 방법 없음·대상 못 찾음)"""
    _pick()
    try:
        if _backend == "apple-vision":
            m = _vision(img)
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
    order = [want] if want else (["apple-vision", "birefnet"] if platform.system() == "Darwin" else ["birefnet"])
    for name in order + ["none"]:
        if name == "none" or _available(name):
            _backend = name
            break
    print(f"[segment] 대상 분리 방법: {_backend}" + (f" ({_state.get('dev')})" if _backend == "birefnet" else ""))


def _fallback():
    global _backend
    _backend = "birefnet" if _backend == "apple-vision" and _available("birefnet") else "none"
    print(f"[segment] 바꾼 방법: {_backend}")


def _available(name):
    try:
        if name == "apple-vision":
            import Vision  # noqa: F401  (pyobjc)
            return hasattr(Vision, "VNGenerateForegroundInstanceMaskRequest")   # macOS 14+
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


# ---------------- 2. BiRefNet_lite (공통) ----------------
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
