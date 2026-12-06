"""
로컬 웹페이지로 사진 올리기 → 물체 인식 → (웹 또는 LCD 에서) 선택 → 외곽선 그리기

설치는 drawbot.py 와 같음 (추가 패키지 없음, 파이썬 기본 웹서버 사용)

실행
  python app.py                              # 웹페이지만 (G-code 만 만들기)
  python app.py --grbl auto                  # 플로터 연결 (포트 자동으로 찾기, 맥·윈도 공통)
  python app.py --grbl COM3                  # 포트 직접 지정 (맥은 /dev/cu.usbmodem…)
  python app.py --lcd COM4 --grbl COM3       # LCD 메뉴 아두이노도 쓸 때 (선택)
  python app.py --phone                      # 같은 와이파이의 핸드폰에서도 접속 가능

그다음 브라우저에서 http://localhost:8000 열기
"""
import argparse
import json
import os
import socket
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import cv2
import numpy as np

import drawbot as db

OUT = "out"
MAX_UPLOAD = 25 * 1024 * 1024

lock = threading.Lock()
S = {                      # 지금 상태 (웹페이지가 0.7초마다 물어봄)
    "state": "idle",       # idle / detecting / detected / working / drawing / done / error
    "msg": "사진을 올려주세요",
    "progress": 0,
    "items": [],           # [{"name", "conf"}]
    "selected": None,
    "detected": None,      # 인식 결과 그림 주소
    "preview": None,       # 그릴 모양 미리보기 주소
    "gcode": None,
    "mode": "detail",      # outline(바깥만) / detail(안쪽 선까지) / color(색 영역별)
    "colors": None,        # 색 영역 모드에서 나눈 모양 그림 주소
    "lcd": False,
    "grbl": False,
    "ver": 0,
}
work = {"img": None, "items": []}   # 그림·마스크 (웹으로는 안 보냄)
lcd = None
grbl_port = None


def update(**kw):
    with lock:
        S.update(kw)
        S["ver"] += 1


def lcd_msg(top, bottom=""):
    if lcd:
        try:
            lcd.message(top, bottom)
        except Exception as e:
            print("LCD 전송 실패:", e)


# ---------------- 1. 사진 받기 + 인식 ----------------
def handle_upload(data):
    with lock:
        if S["state"] in ("detecting", "working", "drawing"):
            return 409, {"error": "지금 처리 중이에요. 끝나고 다시 올려주세요."}
    img = db.decode_image(data)
    if img is None:
        return 400, {"error": "사진 파일을 읽지 못했어요 (jpg, png 등)"}
    return process(db.fit_size(img))


def process(img):
    """올린 사진 처리: 물체 인식 → 목록 띄우기"""
    update(state="detecting", msg="물체 인식 중...", items=[],
           selected=None, detected=None, preview=None, gcode=None, colors=None, progress=0)
    lcd_msg("Detecting...")
    try:
        items = db.detect_objects(img)
    except Exception as e:
        traceback.print_exc()
        update(state="error", msg=f"인식 실패: {e}")
        return 500, {"error": str(e)}

    db.save_detections(img, items, os.path.join(OUT, "detected.png"))
    work["img"], work["items"] = img, items
    names = [o["name"] for o in items]
    print(f"인식: {', '.join(names)}")
    update(state="detected",
           msg="그릴 물체를 고르세요" + (" (웹 또는 LCD 버튼)" if lcd else ""),
           items=[{"name": o["name"], "conf": round(o["conf"], 2)} for o in items],
           detected=f"/out/detected.png?v={time.time():.0f}")
    if lcd:
        lcd.send_list(names)
    return 200, {"ok": True}


# ---------------- 2. 선택 → 외곽선 → 그리기 ----------------
def select(k, source, mode=None):
    with lock:
        # 다 그린 뒤에도 같은 사진의 다른 물체를 고를 수 있음
        if S["state"] not in ("detected", "done", "error") or not (0 <= k < len(work["items"])):
            return False
        if mode in ("outline", "detail", "color"):
            S["mode"] = mode
        S["state"] = "working"
        S["selected"] = k
        S["msg"] = f"{work['items'][k]['name']} 외곽선 만드는 중..."
        S["ver"] += 1
    print(f"선택 ({source}): {k + 1}. {work['items'][k]['name']}")
    threading.Thread(target=draw_job, args=(k,), daemon=True).start()
    return True


def draw_job(k):
    obj = work["items"][k]
    name = obj["name"]
    try:
        mode = S["mode"]
        paths = db.order_paths(db.to_mm(db.extract_paths(work["img"], obj["mask"], ink=obj.get("ink"), mode=mode)))
        if not paths:
            raise RuntimeError("그릴 선이 없어요 (물체가 너무 작음)")
        gcode = db.make_gcode(paths)
        tag = name.replace(" ", "_")
        with open(os.path.join(OUT, f"{tag}.gcode"), "w") as f:
            f.write("\n".join(gcode) + "\n")
        db.save_preview(paths, os.path.join(OUT, f"{tag}_preview.png"))
        L = db.path_length(paths)
        info = f"선 {len(paths)}개, {L / 1000:.2f} m"
        v = f"{time.time():.0f}"
        colors = None
        if mode == "color":
            n = db.save_color_preview(work["img"], obj["mask"], os.path.join(OUT, f"{tag}_colors.png"))
            colors = f"/out/{tag}_colors.png?v={v}"
            info += f", 색 {n}가지"
        update(preview=f"/out/{tag}_preview.png?v={v}", gcode=f"/out/{tag}.gcode", colors=colors)

        if not grbl_port:
            update(state="done", msg=f"G-code 저장 완료 ({info}). 플로터는 연결 안 됨")
            lcd_msg(name, "G-code saved")
            if lcd:
                time.sleep(1.5)
                lcd.send_list([o["name"] for o in work["items"]])
            return

        update(state="drawing", msg=f"{name} 그리는 중 ({info})", progress=0)
        lcd_msg(name, "Drawing 0%")

        def prog(p):
            update(progress=p)
            lcd_msg(name, f"Drawing {p}%")

        db.send_to_grbl(gcode, grbl_port, on_progress=prog)
        update(state="done", msg=f"{name} 그리기 완료! 다른 물체를 고르거나 새 사진을 올리세요", progress=100)
        lcd_msg(name, "Done!")
        if lcd:
            time.sleep(1.5)
            lcd.send_list([o["name"] for o in work["items"]])   # LCD 에서도 다시 고를 수 있게
    except Exception as e:
        traceback.print_exc()
        update(state="error", msg=f"오류: {e}")
        lcd_msg("Error", str(e)[:16])


def lcd_listener():
    while True:
        try:
            k = lcd.read_selection()
        except Exception as e:
            print("LCD 읽기 실패:", e)
            time.sleep(1)
            continue
        if k is not None:
            select(k, "LCD")


# ---------------- 웹서버 ----------------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/status":
            with lock:
                self.send_json(200, dict(S))
        elif path.startswith("/out/"):
            name = os.path.basename(path)
            fp = os.path.join(OUT, name)
            if not os.path.isfile(fp):
                return self.send_error(404)
            ctype = "image/png" if name.endswith(".png") else "text/plain; charset=utf-8"
            data = open(fp, "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            if name.endswith(".gcode"):
                self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_error(404)

    def do_POST(self):
        path = urlparse(self.path).path
        n = int(self.headers.get("Content-Length", 0))
        if n > MAX_UPLOAD:
            return self.send_json(413, {"error": "사진이 너무 커요 (25MB 이하)"})
        data = self.rfile.read(n)
        if path == "/api/upload":
            code, obj = handle_upload(data)
            self.send_json(code, obj)
        elif path == "/api/select":
            try:
                req = json.loads(data)
                k = int(req["index"])
            except Exception:
                return self.send_json(400, {"error": "번호가 이상해요"})
            ok = select(k, "웹", req.get("mode"))
            self.send_json(200 if ok else 409, {"ok": ok})
        elif path == "/api/reset":
            with lock:
                busy = S["state"] in ("detecting", "working", "drawing")
            if not busy:
                work["img"], work["items"] = None, []
                update(state="idle", msg="사진을 올려주세요", items=[], selected=None,
                       detected=None, preview=None, gcode=None, colors=None, progress=0)
                lcd_msg("Drawbot", "Upload a photo")
            self.send_json(200, {"ok": not busy})
        else:
            self.send_error(404)


PAGE = r"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Drawbot</title>
<style>
  :root { --ink:#1d1d1f; --mute:#6e6e73; --line:#e2e2e6; --accent:#2f6fde; --bg:#f6f6f8; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:system-ui,-apple-system,"Malgun Gothic",sans-serif; color:var(--ink); background:var(--bg); }
  main { max-width:900px; margin:0 auto; padding:24px 16px 48px; }
  h1 { font-size:22px; margin:0 0 4px; }
  .sub { color:var(--mute); font-size:14px; margin:0 0 20px; }
  .card { background:#fff; border:1px solid var(--line); border-radius:12px; padding:16px; margin-bottom:16px; }
  .drop { display:block; border:2px dashed #c7c7cf; border-radius:10px; padding:28px 12px; text-align:center; cursor:pointer; color:var(--mute); }
  .drop.over { border-color:var(--accent); background:#eef3fd; color:var(--accent); }
  .drop b { color:var(--ink); }
  #status { display:flex; align-items:center; gap:10px; font-size:15px; }
  .dot { width:10px; height:10px; border-radius:50%; background:#bbb; flex:none; }
  .dot.busy { background:#f0a020; animation:p 1s infinite; } .dot.ok { background:#2aa44f; } .dot.err { background:#d33; }
  @keyframes p { 50% { opacity:.35 } }
  .bar { height:8px; background:#eee; border-radius:4px; overflow:hidden; margin-top:10px; display:none; }
  .bar i { display:block; height:100%; width:0; background:var(--accent); transition:width .4s; }
  .hw { font-size:12px; color:var(--mute); margin-top:8px; }
  .grid { display:grid; grid-template-columns:1fr 1fr; gap:16px; }
  @media (max-width:640px) { .grid { grid-template-columns:1fr; } }
  .grid img { width:100%; border-radius:8px; border:1px solid var(--line); background:#fafafa; }
  h2 { font-size:15px; margin:0 0 10px; }
  .items { display:flex; flex-wrap:wrap; gap:8px; }
  .items button { border:1px solid var(--line); background:#fff; border-radius:8px; padding:10px 14px; font-size:15px; cursor:pointer; }
  .items button:hover:not(:disabled) { border-color:var(--accent); color:var(--accent); }
  .items button.sel, .items button.sel:hover:not(:disabled) { background:var(--accent); color:#fff; border-color:var(--accent); }
  .items button:disabled { cursor:default; opacity:.55; }
  .items small { color:inherit; opacity:.7; margin-left:4px; }
  .row { display:flex; gap:10px; margin-top:12px; flex-wrap:wrap; }
  a.btn, button.btn { font-size:14px; padding:8px 12px; border-radius:8px; border:1px solid var(--line); background:#fff; color:var(--ink); text-decoration:none; cursor:pointer; }
  .mode { display:flex; gap:18px; flex-wrap:wrap; margin-top:14px; font-size:14px; color:var(--mute); }
  .mode label { cursor:pointer; } .mode input { margin-right:4px; }
  .hide { display:none !important; }
</style></head>
<body><main>
  <h1>Drawbot</h1>
  <p class="sub">사진을 올리면 물체를 찾아주고, 고른 물체의 외곽선을 로봇이 그려요.</p>

  <div class="card">
    <label class="drop" id="drop">
      <input type="file" id="file" accept="image/*" hidden>
      <b>사진 선택</b> 또는 여기로 끌어다 놓기<br><small>핸드폰에서는 바로 촬영도 돼요</small>
    </label>
  </div>

  <div class="card">
    <div id="status"><span class="dot" id="dot"></span><span id="msg">연결 중...</span></div>
    <div class="bar" id="bar"><i id="fill"></i></div>
    <div class="hw" id="hw"></div>
  </div>

  <div class="card hide" id="pick">
    <h2>찾은 물체</h2>
    <div class="items" id="items"></div>
    <div class="mode">
      <label><input type="radio" name="mode" value="detail" checked> 안쪽 선까지 (눈, 입, 무늬)</label>
      <label><input type="radio" name="mode" value="color"> 색 영역별</label>
      <label><input type="radio" name="mode" value="outline"> 바깥 외곽선만</label>
    </div>
  </div>

  <div class="grid">
    <div class="card hide" id="detCard"><h2>인식 결과</h2><img id="det" alt="인식 결과">
      <div class="hide" id="colWrap"><h2 style="margin-top:16px">색 나누기</h2><img id="col" alt="색 영역"></div></div>
    <div class="card hide" id="prevCard"><h2>그릴 모양 (A4)</h2><img id="prev" alt="미리보기">
      <div class="row"><a class="btn" id="gdl" href="#">G-code 받기</a>
      <button class="btn" id="again">새 사진</button></div></div>
  </div>
</main>
<script>
const $ = id => document.getElementById(id);
let ver = -1, busy = false;

async function upload(f) {
  if (!f) return;
  $('msg').textContent = '사진 올리는 중...';
  $('dot').className = 'dot busy';
  try {
    const r = await fetch('/api/upload', { method:'POST', body:f });
    const j = await r.json();
    if (!r.ok) alert(j.error || '실패');
  } catch (e) { alert('서버에 연결이 안 돼요. app.py 가 켜져 있는지 확인하세요.'); }
  poll();
}
$('file').onchange = e => upload(e.target.files[0]);
const drop = $('drop');
['dragenter','dragover'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.add('over'); }));
['dragleave','drop'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', e => upload(e.dataTransfer.files[0]));

async function pick(i) {
  const mode = document.querySelector('input[name=mode]:checked').value;
  const r = await fetch('/api/select', { method:'POST', body:JSON.stringify({index:i, mode}) });
  if (!r.ok) alert('지금은 고를 수 없어요');
  poll();
}
$('again').onclick = async () => { await fetch('/api/reset', {method:'POST'}); $('file').value=''; poll(); };

let modeSynced = false;
function render(s) {
  if (!modeSynced) { document.querySelector(`input[name=mode][value="${s.mode}"]`).checked = true; modeSynced = true; }
  $('msg').textContent = s.msg;
  const working = ['detecting','working','drawing'].includes(s.state);
  $('dot').className = 'dot ' + (working ? 'busy' : s.state === 'error' ? 'err' : s.state === 'done' ? 'ok' : '');
  $('bar').style.display = s.state === 'drawing' || (s.state === 'done' && s.progress) ? 'block' : 'none';
  $('fill').style.width = s.progress + '%';
  $('hw').textContent = 'LCD ' + (s.lcd ? '연결됨' : '없음') + ' · 플로터 ' + (s.grbl ? '연결됨' : '없음 (G-code 만 만들어요)');
  drop.style.pointerEvents = working ? 'none' : '';
  drop.style.opacity = working ? .5 : 1;

  $('pick').classList.toggle('hide', !s.items.length);
  $('items').innerHTML = '';
  s.items.forEach((it, i) => {
    const b = document.createElement('button');
    b.innerHTML = `${i + 1}. ${it.name}<small>${Math.round(it.conf * 100)}%</small>`;
    if (s.selected === i) b.className = 'sel';
    b.disabled = working;
    b.title = '같은 물체를 다시 누르면 선택한 방식으로 다시 만들어요';
    b.onclick = () => pick(i);
    $('items').appendChild(b);
  });
  $('detCard').classList.toggle('hide', !s.detected);
  if (s.detected && !$('det').src.endsWith(s.detected)) $('det').src = s.detected;
  $('colWrap').classList.toggle('hide', !s.colors);
  if (s.colors && !$('col').src.endsWith(s.colors)) $('col').src = s.colors;
  $('prevCard').classList.toggle('hide', !s.preview);
  if (s.preview && !$('prev').src.endsWith(s.preview)) $('prev').src = s.preview;
  if (s.gcode) $('gdl').href = s.gcode;
  $('again').disabled = working;
}

async function poll() {
  try {
    const s = await (await fetch('/api/status')).json();
    if (s.ver !== ver) { ver = s.ver; render(s); }
  } catch (e) { $('msg').textContent = '서버 연결 끊김 (app.py 확인)'; $('dot').className = 'dot err'; }
}
setInterval(poll, 700); poll();
</script></body></html>"""


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return None


def main():
    global lcd, grbl_port
    ap = argparse.ArgumentParser(description="Drawbot 로컬 웹페이지")
    ap.add_argument("--lcd", help="LCD 아두이노 포트 (예: COM4)")
    ap.add_argument("--grbl", help="플로터 아두이노 포트 (예: COM3, /dev/cu.usbmodem1101, auto)")
    ap.add_argument("--mode", choices=["detail", "color", "outline"], default="detail",
                    help="처음 선택돼 있을 그리기 방식")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--phone", action="store_true", help="같은 와이파이 핸드폰에서도 접속 허용")
    a = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    grbl_port = db.find_port(a.grbl) if a.grbl else None
    if db.DETECT == "foreground":
        import segment
        print(f"대상 분리: {segment.backend_name()}")
    if a.lcd:
        lcd = db.LcdPanel(a.lcd)
        lcd_msg("Drawbot", "Upload a photo")
        threading.Thread(target=lcd_listener, daemon=True).start()
    update(lcd=bool(lcd), grbl=bool(grbl_port), mode=a.mode)

    host = "0.0.0.0" if a.phone else "127.0.0.1"
    srv = ThreadingHTTPServer((host, a.port), Handler)
    print(f"브라우저에서 열기 → http://localhost:{a.port}")
    if a.phone and lan_ip():
        print(f"핸드폰(같은 와이파이)  → http://{lan_ip()}:{a.port}")
    print("끄려면 Ctrl+C")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n종료")


if __name__ == "__main__":
    main()
