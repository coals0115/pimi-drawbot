"""
체험판 배포 폴더 만들기 → .web-build/ (git 에는 안 올림)

web/ (서버 함수·화면) + 처리 모듈 5개 + 모델 2개를 한 폴더에 모은다. 그 폴더에서 배포한다.
  python tools/build_web.py
  cd .web-build && vercel deploy --prod
"""
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

MODULES = ["drawbot.py", "motion.py", "machine.py", "lineart.py", "segment.py"]
WEB_FILES = ["requirements.txt", "vercel.json", ".python-version"]


def ensure_models():
    """모델이 없으면 내려받아 경로 두 개를 돌려준다"""
    import lineart
    import segment
    seg = os.path.join(segment.MODEL_DIR, segment.ONNX_FILE)
    if not os.path.isfile(seg):
        segment._onnx_session()
    return [seg, lineart.model_path(lineart.STYLE)]


def build(out=None):
    out = out or os.path.join(ROOT, ".web-build")
    keep = {".vercel", ".env.local", ".gitignore"}          # vercel link 정보는 남긴다
    if os.path.isdir(out):
        for name in os.listdir(out):                         # 이 스크립트가 만든 것만 지운다
            if name in keep:
                continue
            p = os.path.join(out, name)
            shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
    os.makedirs(os.path.join(out, "models"), exist_ok=True)
    with open(os.path.join(out, ".vercelignore"), "w") as f:  # 토큰 파일·링크 정보는 올리지 않는다
        f.write(".env*\n.vercel\n")
    shutil.copytree(os.path.join(ROOT, "web", "api"), os.path.join(out, "api"),
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(os.path.join(ROOT, "web", "public"), os.path.join(out, "public"))
    for f in WEB_FILES:
        shutil.copy2(os.path.join(ROOT, "web", f), out)
    for f in MODULES:
        shutil.copy2(os.path.join(ROOT, f), out)
    for m in ensure_models():
        shutil.copy2(m, os.path.join(out, "models"))
    return out


if __name__ == "__main__":
    o = build()
    size = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(o) for f in fs)
    print(f"배포 폴더 → {o} ({size / 1e6:.0f} MB, 패키지 제외)")
