"""사진 → 이미지 생성 모델이 다시 그린 선화 (fal.ai). 결과는 흰 바탕 검은 선 그림이라
drawbot 이 캐릭터 그림처럼 선을 그대로 따라 그린다 (선화 모델 lineart.py 를 거치지 않는다).

12-13 비교(사진 6장 × 모델 8개): Nano Banana Pro 가 원본에 가장 충실하고 배경을 지우고 선이 적었다(장당 $0.15, 약 20초).
화면에서 모델(klein·Nano Banana 2·Pro)을 고르고, 실패·시간 초과면 FALLBACK 모델로 넘어간다.
같은 사진·모델은 out/ai_cache 에 저장해 다시 돈을 쓰지 않는다.

키: 환경변수 FAL_KEY, 없으면 맥 키체인 항목 fal-api-key.
"""
import base64
import hashlib
import json
import os
import subprocess
import time
import urllib.request

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "out", "ai_cache")
# 화면에서 고르는 모델. 값: (fal 엔드포인트, 화면 이름, 장당 가격, 예시 그림). 12-13 fal 가격표 기준.
# 12-13 사진 3장 × 모델 8개를 펜으로 그려질 모습까지 비교: klein 이 가장 싸고 빠르고 사고(검게 칠하기·지어내기)가 없어
# 기본으로 정했다. 마음에 안 들면 같은 모델로 「다시 뽑기」(매번 결과가 다르다). Pro 는 더 닮게 뽑고 싶을 때만
MODELS = {
    "klein": ("fal-ai/flux-2/klein/4b/edit", "FLUX.2 klein", "약 15원 · 7초", "klein.jpg"),
    "pro": ("fal-ai/nano-banana-pro/edit", "Nano Banana Pro", "약 210원 · 20초", "pro.jpg"),
    "nano2": ("fal-ai/nano-banana-2/edit", "Nano Banana 2", "약 110원 · 13초", "nano2.jpg"),   # 화면에는 없음, 대체용
}
DEFAULT = "klein"
# 실패하면 넘어갈 모델. fal 요청이 가끔 네트워크 시간 초과로 실패해서(12-13 약 30번 중 5번) 같은 모델을 한 번 더 부른다
FALLBACK = {"klein": ["klein", "nano2"], "pro": ["pro", "klein"], "nano2": ["nano2", "klein"]}
TIMEOUT = 90
# 사람·안경 같은 대상 단어를 넣지 않는다: 넣으면 안경 없는 사진에도 안경을 그렸다(12-13)
PROMPT = ("Redraw this image as a clean black-and-white line drawing, like a coloring book page. "
          "Trace only what is actually in the image: do not add, remove, or change anything. "
          "Keep the main subject's shapes, proportions, and details exactly as they are, "
          "so it is clearly recognizable. Use only black outlines of even, medium thickness "
          "on a pure white background. No shading, no gray tones, no hatching, no solid black fills. "
          "Leave out the background and draw only the main subject.")


def _key():
    k = os.environ.get("FAL_KEY")
    if k:
        return k
    try:
        return subprocess.run(["security", "find-generic-password", "-s", "fal-api-key", "-w"],
                              capture_output=True, text=True, timeout=10).stdout.strip() or None
    except Exception:
        return None


def available():
    return _key() is not None


def _req(url, key, data=None):
    r = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                               headers={"Authorization": f"Key {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=60) as f:
        return json.load(f)


def _call(model, png, key):
    uri = "data:image/png;base64," + base64.b64encode(png).decode()
    sub = _req(f"https://queue.fal.run/{model}", key, {"prompt": PROMPT, "num_images": 1, "image_urls": [uri]})
    t = time.time()
    while time.time() - t < TIMEOUT:
        if _req(sub["status_url"], key).get("status") == "COMPLETED":
            res = _req(sub["response_url"], key)
            with urllib.request.urlopen(res["images"][0]["url"], timeout=60) as f:
                return f.read()
        time.sleep(1.5)
    raise TimeoutError(f"{model} {TIMEOUT}초 초과")


def generate(img, model=DEFAULT, log=print, fresh=False):
    """BGR 사진 → BGR 선화. model 은 MODELS 의 키. 실패하면 FALLBACK 모델로, 그래도 안 되면 예외.
    fresh 면 저장해 둔 결과를 쓰지 않고 새로 뽑는다(「다시 뽑기」). 새 결과가 저장된 결과를 바꾼다"""
    key = _key()
    if not key:
        raise RuntimeError("fal 키가 없어요 (FAL_KEY 또는 키체인 fal-api-key)")
    model = model if model in MODELS else DEFAULT
    ok, buf = cv2.imencode(".png", img)
    png = buf.tobytes()
    os.makedirs(CACHE, exist_ok=True)
    digest = hashlib.sha1(png).hexdigest()[:16]
    last = None
    for m in FALLBACK.get(model, [model]):
        cached = os.path.join(CACHE, f"{digest}_{m}.png")
        if os.path.exists(cached) and not fresh:
            log(f"[genline] 같은 사진·모델({m}) → 저장해 둔 선화를 씀")
            return cv2.imread(cached)
        t = time.time()
        try:
            out = _call(MODELS[m][0], png, key)
            log(f"[genline] {m} {time.time() - t:.1f}초")
            with open(cached, "wb") as f:
                f.write(out)
            return cv2.imdecode(np.frombuffer(out, np.uint8), cv2.IMREAD_COLOR)
        except Exception as e:
            last = e
            log(f"[genline] {m} 실패 → 다음 모델: {e}")
    raise RuntimeError(f"AI 선화 만들기 실패: {last}")
