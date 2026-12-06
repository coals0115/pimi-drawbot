"""
시험 그림 프리셋 6장을 만든다 (presets/*.png + presets/presets.json).

선 뽑는 갈래마다 하나씩, 공개 레포에 넣어도 되는 그림만 쓴다.
  bear      직접 그린 검은 테두리 곰 캐릭터      → 테두리 캐릭터
  cat-line  직접 그린 고양이 선화                → 선 그림
  emoji     Microsoft Fluent Emoji 3D 곰 (MIT)   → 테두리 없는 그림
  astronaut NASA 우주비행사 사진 (공개 도메인, scikit-image 샘플) → 실사 사람
  coffee    커피잔 사진 (CC0, Rachel Michetti, scikit-image 샘플)  → 실사 사물
  friends   직접 그린 캐릭터 셋                  → 긴 그림

실행: python tools/make_preset_images.py
"""
import json
import os
import urllib.request

import cv2
import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "presets")
EMOJI_URL = "https://raw.githubusercontent.com/microsoft/fluentui-emoji/main/assets/Bear/3D/bear_3d.png"
INK = (30, 30, 30)
T = 12            # 테두리 두께 (1024px 기준)


def canvas(w=1024, h=1024):
    return np.full((h, w, 3), 255, np.uint8)


def blob(img, center, axes, fill, thick=T):
    cv2.ellipse(img, center, axes, 0, 0, 360, fill, -1, cv2.LINE_AA)
    cv2.ellipse(img, center, axes, 0, 0, 360, INK, thick, cv2.LINE_AA)


def face(img, cx, cy, s, blush=(170, 170, 250)):
    """눈 두 개, 입, 볼터치 (s = 크기 배율)"""
    for dx in (-1, 1):
        cv2.circle(img, (int(cx + dx * 55 * s), int(cy - 10 * s)), int(14 * s), INK, -1, cv2.LINE_AA)
        cv2.ellipse(img, (int(cx + dx * 95 * s), int(cy + 30 * s)), (int(24 * s), int(14 * s)), 0, 0, 360,
                    blush, -1, cv2.LINE_AA)
    cv2.ellipse(img, (int(cx - 14 * s), int(cy + 22 * s)), (int(14 * s), int(12 * s)), 0, 0, 180, INK,
                max(4, int(8 * s)), cv2.LINE_AA)
    cv2.ellipse(img, (int(cx + 14 * s), int(cy + 22 * s)), (int(14 * s), int(12 * s)), 0, 0, 180, INK,
                max(4, int(8 * s)), cv2.LINE_AA)


def bear(img, cx, cy, s=1.0, body=(120, 170, 230)):
    """테두리 있는 곰. body = BGR 몸 색"""
    t = max(6, int(T * s))
    blob(img, (int(cx), int(cy + 250 * s)), (int(170 * s), int(150 * s)), body, t)          # 몸
    blob(img, (int(cx), int(cy + 290 * s)), (int(90 * s), int(80 * s)), (220, 235, 250), t)  # 배
    for dx in (-1, 1):
        blob(img, (int(cx + dx * 150 * s), int(cy - 140 * s)), (int(60 * s), int(60 * s)), body, t)   # 귀
        blob(img, (int(cx + dx * 150 * s), int(cy - 140 * s)), (int(28 * s), int(28 * s)), (180, 200, 245), t)
    blob(img, (int(cx), int(cy)), (int(200 * s), int(175 * s)), body, t)                    # 머리
    blob(img, (int(cx), int(cy + 40 * s)), (int(70 * s), int(50 * s)), (220, 235, 250), t)   # 주둥이
    cv2.ellipse(img, (int(cx), int(cy + 20 * s)), (int(20 * s), int(14 * s)), 0, 0, 360, INK, -1, cv2.LINE_AA)
    face(img, cx, cy - 30 * s, s)


def bunny(img, cx, cy, s=1.0):
    t = max(6, int(T * s))
    body = (235, 225, 250)
    blob(img, (int(cx), int(cy + 240 * s)), (int(150 * s), int(140 * s)), body, t)
    for dx in (-1, 1):
        blob(img, (int(cx + dx * 70 * s), int(cy - 220 * s)), (int(45 * s), int(130 * s)), body, t)
        blob(img, (int(cx + dx * 70 * s), int(cy - 220 * s)), (int(20 * s), int(90 * s)), (190, 180, 250), t)
    blob(img, (int(cx), int(cy)), (int(180 * s), int(160 * s)), body, t)
    face(img, cx, cy, s)


def chick(img, cx, cy, s=1.0):
    t = max(6, int(T * s))
    body = (110, 220, 250)
    blob(img, (int(cx), int(cy + 60 * s)), (int(190 * s), int(200 * s)), body, t)
    for dx in (-1, 1):
        blob(img, (int(cx + dx * 185 * s), int(cy + 90 * s)), (int(45 * s), int(70 * s)), body, t)
    pts = np.array([[cx - 30 * s, cy + 20 * s], [cx + 30 * s, cy + 20 * s], [cx, cy + 55 * s]], np.int32)
    cv2.fillPoly(img, [pts], (60, 150, 250), cv2.LINE_AA)
    cv2.polylines(img, [pts], True, INK, max(5, int(8 * s)), cv2.LINE_AA)
    face(img, cx, cy - 40 * s, s)


def cat_line():
    """속이 빈 선화 고양이 (색 없음)"""
    img = canvas()
    w = 10
    cv2.ellipse(img, (512, 660), (250, 230), 0, 200, 340 + 360, INK, w, cv2.LINE_AA)       # 몸
    cv2.ellipse(img, (512, 430), (230, 190), 0, 0, 360, INK, w, cv2.LINE_AA)                # 머리
    for dx in (-1, 1):
        ear = np.array([[512 + dx * 200, 340], [512 + dx * 170, 180], [512 + dx * 90, 270]], np.int32)
        cv2.polylines(img, [ear], False, INK, w, cv2.LINE_AA)
        cv2.circle(img, (512 + dx * 80, 420), 16, INK, -1, cv2.LINE_AA)                     # 눈
        for k in (-1, 0, 1):                                                                 # 수염
            cv2.line(img, (512 + dx * 120, 480 + k * 22), (512 + dx * 260, 470 + k * 40), INK, 6, cv2.LINE_AA)
    cv2.ellipse(img, (497, 485), (15, 13), 0, 0, 180, INK, 7, cv2.LINE_AA)
    cv2.ellipse(img, (527, 485), (15, 13), 0, 0, 180, INK, 7, cv2.LINE_AA)
    cv2.ellipse(img, (790, 760), (60, 160), 20, 180, 360, INK, w, cv2.LINE_AA)               # 꼬리
    return img


def main():
    os.makedirs(OUT, exist_ok=True)
    items = []

    img = canvas()
    bear(img, 512, 380, 1.15)
    cv2.imwrite(os.path.join(OUT, "bear.png"), img)
    items.append({"id": "bear", "name": "곰 캐릭터", "file": "bear.png", "kind": "character",
                  "credit": "직접 그림 (이 레포, MIT)"})

    cv2.imwrite(os.path.join(OUT, "cat-line.png"), cat_line())
    items.append({"id": "cat-line", "name": "고양이 선화", "file": "cat-line.png", "kind": "lineart",
                  "credit": "직접 그림 (이 레포, MIT)"})

    req = urllib.request.Request(EMOJI_URL, headers={"User-Agent": "pimi-drawbot"})
    data = urllib.request.urlopen(req, timeout=30).read()
    rgba = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    cv2.imwrite(os.path.join(OUT, "emoji.png"), rgba)
    items.append({"id": "emoji", "name": "3D 곰 이모지", "file": "emoji.png", "kind": "illustration",
                  "credit": "Microsoft Fluent Emoji (MIT) — Bear 3D"})

    from skimage import data as sk
    cv2.imwrite(os.path.join(OUT, "astronaut.png"), cv2.cvtColor(sk.astronaut(), cv2.COLOR_RGB2BGR))
    items.append({"id": "astronaut", "name": "우주비행사 사진", "file": "astronaut.png", "kind": "photo",
                  "credit": "NASA (공개 도메인), scikit-image 샘플 astronaut"})
    cv2.imwrite(os.path.join(OUT, "coffee.png"), cv2.cvtColor(sk.coffee(), cv2.COLOR_RGB2BGR))
    items.append({"id": "coffee", "name": "커피잔 사진", "file": "coffee.png", "kind": "photo",
                  "credit": "Rachel Michetti (CC0), scikit-image 샘플 coffee"})

    img = canvas(1100, 1450)                     # A4 세로에 맞게 위 둘, 아래 하나
    bunny(img, 290, 400, 0.85)
    chick(img, 810, 470, 0.85)
    bear(img, 550, 960, 0.95, body=(150, 190, 235))
    cv2.imwrite(os.path.join(OUT, "friends.png"), img)
    items.append({"id": "friends", "name": "친구들 셋", "file": "friends.png", "kind": "character",
                  "credit": "직접 그림 (이 레포, MIT)"})

    with open(os.path.join(OUT, "presets.json"), "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"프리셋 {len(items)}장 → {OUT}")


if __name__ == "__main__":
    main()
