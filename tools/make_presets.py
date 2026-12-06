"""
프리셋 6장을 미리 처리해 체험판에 넣는다 → web/public/presets/

  <id>.<mode>.json   처리 결과(선·시간표). mode = photo(사진 그대로) / detail / outline / color
  <id>.jpg           카드용 작은 그림
  index.json         카드 목록 (이름, 갈래, 방식별 예상 시간)

맥에서 돌리면 대상 분리가 Apple Vision 이라 서버(U²-Net)보다 깔끔하다.
실행: python tools/make_presets.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import cv2  # noqa: E402

import drawbot as db  # noqa: E402

SRC = os.path.join(ROOT, "presets")
OUT = os.path.join(ROOT, "web", "public", "presets")
MODES = ("photo", "photo_nobg", "detail", "outline", "color")


def main():
    os.makedirs(OUT, exist_ok=True)
    items = json.load(open(os.path.join(SRC, "presets.json"), encoding="utf-8"))
    index = []
    for it in items:
        img = db.load_image(os.path.join(SRC, it["file"]))
        obj = db.detect_objects(img)[0]
        secs = {}
        for m in MODES:
            r = db.result_json(img, obj, m)
            secs[m] = r["info"]["seconds"]
            with open(os.path.join(OUT, f"{it['id']}.{m}.json"), "w", encoding="utf-8") as f:
                json.dump(r, f, ensure_ascii=False, separators=(",", ":"))
        thumb = img
        s = 240 / max(thumb.shape[:2])
        thumb = cv2.resize(thumb, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        cv2.imwrite(os.path.join(OUT, f"{it['id']}.jpg"), thumb, [cv2.IMWRITE_JPEG_QUALITY, 85])
        index.append({"id": it["id"], "name": it["name"], "kind": obj.get("kind"), "credit": it["credit"],
                      "thumb": f"presets/{it['id']}.jpg", "seconds": secs})
        print(f"{it['id']}: {obj.get('kind')} {secs}")
    with open(os.path.join(OUT, "index.json"), "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
