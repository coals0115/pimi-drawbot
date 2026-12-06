"""
체험판 서버 함수 (Vercel Python): 사진 → 선·시간표 JSON

POST /api/process?mode=auto|photo|detail|outline|color   (auto = 사진이면 photo, 그림이면 detail. photo = 사진 그대로, 명암 지그재그)   본문 = 사진 파일 바이트 (브라우저가 1024px JPEG 로 줄여 보낸다)
GET  /api/process                             살아 있는지 확인

서버에는 상태가 없다. 그리기 재생(멈춤·재개·취소)은 브라우저가 시간표로 한다.
처리 코드는 맥 시연판과 같은 drawbot.py 를 그대로 쓴다.
"""
import json
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
# 배포 폴더(.web-build/)에서는 모듈이 한 단계 위, 레포에서는 두 단계 위(web/api → 루트)에 있다
for p in (os.path.dirname(HERE), os.path.dirname(os.path.dirname(HERE))):
    if os.path.isfile(os.path.join(p, "drawbot.py")) and p not in sys.path:
        sys.path.insert(0, p)

import drawbot as db  # noqa: E402

MAX_BODY = 4_400_000          # Vercel 요청 본문 한도 4.5MB 보다 조금 작게
MODES = ("auto", "photo", "photo_nobg", "detail", "outline", "color")


def process_bytes(data, mode="auto"):
    """사진 바이트 → (HTTP 코드, JSON 으로 보낼 dict)"""
    if len(data) > MAX_BODY:
        return 413, {"error": "사진이 너무 커요. 4MB 이하로 올려 주세요"}
    if mode not in MODES:
        return 400, {"error": f"그리는 방식이 이상해요: {mode}"}
    if db.is_svg(data):                       # SVG: 선을 그대로 그린다 (방식 선택은 쓰지 않음)
        try:
            return 200, db.result_json_svg(data)
        except RuntimeError as e:
            if "그릴 선" in str(e):
                return 400, {"error": "SVG 안에 그릴 선이 없어요"}
            raise
        except Exception:
            return 400, {"error": "SVG 파일을 읽지 못했어요"}
    img = db.decode_image(data)
    if img is None:
        return 400, {"error": "사진 파일을 읽지 못했어요 (jpg, png 등)"}
    img = db.fit_size(img)
    try:
        obj = db.detect_objects(img)[0]
        return 200, db.result_json(img, obj, mode)
    except RuntimeError as e:
        if "그릴 선" in str(e):
            return 400, {"error": "그릴 선이 없어요. 대상이 뚜렷한 다른 그림을 올려 주세요"}
        raise


class handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
        gz = "gzip" in (self.headers.get("Accept-Encoding") or "")
        if gz:                                    # 「사진 그대로」 결과는 2-8MB 라 Vercel 응답 한도(4.5MB)를 넘을 수 있다. 숫자 JSON 은 1/4 쯤으로 준다
            import gzip
            body = gzip.compress(body, 6)
        self.send_response(code)
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send(200, {"ok": True})

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            if n > MAX_BODY:
                return self._send(413, {"error": "사진이 너무 커요. 4MB 이하로 올려 주세요"})
            mode = parse_qs(urlparse(self.path).query).get("mode", ["auto"])[0]
            code, obj = process_bytes(self.rfile.read(n), mode)
            self._send(code, obj)
        except Exception as e:                    # 서버 오류도 JSON 으로 (화면이 멈추지 않게)
            traceback.print_exc()
            self._send(500, {"error": f"서버에서 처리하다 실패했어요: {e}"})
