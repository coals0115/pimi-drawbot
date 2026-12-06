"""
체험판 배포 한 번에: 프리셋 다시 계산 → 배포 폴더 만들기 → Vercel 운영 배포 → 배포본 확인

  python tools/deploy.py                 # 전부 (프리셋 계산 포함, 약 3-5분)
  python tools/deploy.py --no-presets    # 프리셋은 그대로 두고 코드만 다시 배포
  python tools/deploy.py --no-check      # 배포본 확인(사진 3장 올리기) 건너뛰기

배포본 /api/process 에는 Vercel 방화벽 규칙 「같은 IP 10분에 5장」(429)이 걸려 있다.
확인 단계가 3장을 올리므로 10분 안에 두 번 돌리면 두 번째 확인이 429 로 실패한다 → --no-check

확인 단계는 배포본 /api/process 에 프리셋 사진(실사)·캐릭터·SVG 를 올려
「자동」이 고른 방식과 처리 시간을 출력한다. 하나라도 실패하면 종료 코드 1.
Vercel 은 GitHub 자동 연결을 끊어 두었으니(CLI 로만 배포) 이 스크립트가 유일한 배포 경로다.
"""
import argparse
import gzip
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "https://pimi-drawbot-demo.vercel.app"
SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
       b'<circle cx="30" cy="30" r="15" fill="brown"/><circle cx="50" cy="55" r="35" fill="tan"/></svg>')


def step(name, fn):
    t = time.time()
    print(f"▶ {name}", flush=True)
    out = fn()
    print(f"  {time.time() - t:.0f}초", flush=True)
    return out


def run(cmd):
    r = subprocess.run(cmd, cwd=ROOT)
    if r.returncode:
        sys.exit(f"실패: {' '.join(cmd)}")


def post(data, ctype, want_mode):
    req = urllib.request.Request(f"{URL}/api/process?mode=auto", data=data, method="POST",
                                 headers={"Content-Type": ctype, "Accept-Encoding": "gzip"})
    t = time.time()
    try:
        r = urllib.request.urlopen(req, timeout=300)
    except urllib.error.HTTPError as e:
        print(f"  틀림 HTTP {e.code}" + (" — 10분 5장 호출 제한. 10분 뒤 다시 하거나 --no-check" if e.code == 429 else ""))
        return False
    with r:
        body = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
    j = json.loads(body)
    ok = j.get("mode") == want_mode and j.get("paths")
    print(f"  {'OK ' if ok else '틀림'} 방식 {j.get('mode')} (기대 {want_mode}), 선 {j['info']['lines']}개, "
          f"그리기 약 {j['info']['seconds'] / 60:.0f}분, 서버 처리 {time.time() - t:.0f}초")
    return bool(ok)


def check():
    preset = lambda n: open(os.path.join(ROOT, "presets", n), "rb").read()
    results = [post(preset("astronaut.png"), "image/png", "photo"),
               post(preset("chiikawa.png"), "image/png", "detail"),
               post(SVG, "image/svg+xml", "svg")]
    if not all(results):
        sys.exit("배포본 확인 실패")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-presets", action="store_true", help="프리셋 다시 계산을 건너뛴다")
    ap.add_argument("--no-check", action="store_true", help="배포본 확인을 건너뛴다 (10분 5장 제한에 걸릴 때)")
    a = ap.parse_args()
    t0 = time.time()
    py = sys.executable
    if not a.no_presets:
        step("프리셋 다시 계산", lambda: run([py, "tools/make_presets.py"]))
    step("배포 폴더 만들기", lambda: run([py, "tools/build_web.py"]))
    step("Vercel 운영 배포", lambda: run(["vercel", "deploy", "--prod", "--yes", "--cwd", ".web-build"]))
    if not a.no_check:
        step("배포본 확인", check)
    print(f"끝: {URL}  (전체 {time.time() - t0:.0f}초)")


if __name__ == "__main__":
    main()
