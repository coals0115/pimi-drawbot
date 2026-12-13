"""
시연용 웹 화면 — 사진 올리기 → 그릴 대상·방식 고르기 → 미리보기·예상 시간 → 그리기(멈춤·재개·취소)

파이썬 기본 웹서버만 쓴다 (추가 설치 없음).

실행
  python app.py                         # 웹 화면만 (G-code 파일까지 만들기)
  python app.py --grbl auto             # 플로터 연결 (포트 자동으로 찾기, 맥·윈도 공통)
  python app.py --grbl COM3             # 포트 직접 지정 (맥은 /dev/cu.usbmodem…)
  python app.py --grbl fake             # 가짜 GRBL 로 시연 연습 (기계 없이)
  python app.py --grbl fake --fake-speed 10   # 가짜를 10배 빠르게

그다음 브라우저에서 http://localhost:8000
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

import drawbot as db
import grbl as grbl_mod
import machine

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")   # 어디서 실행해도 같은 곳
MAX_UPLOAD = 25 * 1024 * 1024
BUSY = ("detecting", "working", "drawing", "paused", "cancelling")

lock = threading.Lock()
S = {                      # 지금 상태 (웹페이지가 0.3초마다 물어봄)
    "state": "idle",       # idle / detecting / detected / working / ready / drawing / paused / cancelling / done / cancelled / error
    "msg": "사진을 올려 주세요",
    "items": [],
    "selected": None,
    "detected": None,      # 인식 결과 그림 주소
    "paths": None,         # 그릴 선 (mm) 주소 — 화면에서 직접 그림
    "gcode": None,
    "mode": "ai",
    "ai_model": "klein",   # AI 선화 모델 (genline.MODELS 키)
    "style": db.line_style(),   # 진한 선 긋는 방식 (fill / edge2 / edge / single)
    "colors": None,
    "info": None,          # 선 개수, 길이, 예상 시간
    "paper": None,
    "machine": {"port": None, "connected": False, "state": "", "pos": None, "pen_down": False, "fake": False},
    "job": None,           # 그리는 중 정보
    "ver": 0,
}
work = {"img": None, "items": [], "gcode": None, "path_of_line": None, "ai": {}}   # ai: 모델 → (선화 그림, 대상)
MODES = ("ai", "auto", "photo", "photo_nobg", "outline", "detail", "color")
AI_MODELS = ("klein", "pro", "nano2")          # genline.MODELS 키 (genline 은 AI 선화를 고를 때만 불러온다)
AI_SAMPLE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "presets", "ai_samples")
G = {"grbl": None, "job": None, "port_arg": None, "fake_speed": 1.0}


def update(**kw):
    with lock:
        S.update(kw)
        S["ver"] += 1


# ---------------- 0. 시험 그림 프리셋 ----------------
PRESET_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "presets")


def preset_list():
    """presets/presets.json 목록 [{id, name, file, kind, credit}].
    presets/local/presets.json 이 있으면 뒤에 붙인다 — 저작권 그림처럼 이 컴퓨터에서만 쓰고
    레포·체험판에는 올리지 않는 프리셋용 (presets/local/ 은 git 에서 뺐다)"""
    out = []
    for name in ("presets.json", os.path.join("local", "presets.json")):
        try:
            with open(os.path.join(PRESET_DIR, name), encoding="utf-8") as f:
                out += json.load(f)
        except OSError:
            pass
    return out


def preset_file(rel):
    """목록에 있는 프리셋 파일이면 실제 경로, 아니면 None (경로를 바깥으로 못 나가게 목록으로만 찾는다)"""
    if rel in {p["file"] for p in preset_list()}:
        return os.path.join(PRESET_DIR, rel)
    return None


def preset_bytes(pid):
    """프리셋 그림 파일 바이트. 목록에 없는 id 면 None"""
    for p in preset_list():
        if p["id"] == pid:
            with open(preset_file(p["file"]), "rb") as f:
                return f.read()
    return None


# ---------------- 1. 사진 받기 + 대상 찾기 ----------------
def handle_upload(data):
    with lock:
        if S["state"] in BUSY:
            return 409, {"error": "지금 처리 중이에요. 끝나고 다시 올려 주세요."}
    if db.is_svg(data):                       # SVG: 대상 찾기 없이 선을 그대로
        try:
            raw = db.svg_paths(data)
        except Exception as e:
            return 400, {"error": f"SVG 파일을 읽지 못했어요: {e}"}
        if not raw:
            return 400, {"error": "SVG 안에 그릴 선이 없어요"}
        db.cv2.imwrite(os.path.join(OUT, "detected.png"), db.svg_preview(raw))
        work["img"], work["items"] = None, [{"name": "SVG", "conf": 1.0, "kind": "vector", "svg": data}]
        update(state="detected", msg="SVG 의 선을 그대로 그려요", items=[{"name": "SVG", "conf": 1.0, "kind": "vector"}],
               selected=None, detected=f"/out/detected.png?v={time.time():.0f}", paths=None, gcode=None, colors=None,
               info=None, job=None)
        select(0, S["mode"])
        return 200, {"ok": True}
    img = db.decode_image(data)
    if img is None:
        return 400, {"error": "사진 파일을 읽지 못했어요 (jpg, png 등)"}
    img = db.fit_size(img)
    update(state="detecting", msg="그릴 대상 찾는 중...", items=[], selected=None, detected=None,
           paths=None, gcode=None, colors=None, info=None, job=None)
    try:
        items = db.detect_objects(img)
    except Exception as e:
        traceback.print_exc()
        update(state="error", msg=f"대상 찾기 실패: {e}")
        return 500, {"error": str(e)}
    db.save_detections(img, items, os.path.join(OUT, "detected.png"))
    work["img"], work["items"], work["ai"] = img, items, {}
    update(state="detected", msg="그릴 대상과 방식을 고르세요",
           items=[{"name": o["name"], "conf": round(o["conf"], 2), "kind": o.get("kind")} for o in items],
           detected=f"/out/detected.png?v={time.time():.0f}")
    if len(items) == 1:                       # 하나뿐이면 바로 미리보기까지
        select(0, S["mode"])
    return 200, {"ok": True}


# ---------------- 2. 고르기 → 선 → 미리보기 ----------------
def select(k, mode=None, style=None, ai_model=None, regen=False):
    with lock:
        if S["state"] in BUSY or not (0 <= k < len(work["items"])):
            return False
        if mode in MODES:
            S["mode"] = mode
        if ai_model in AI_MODELS:
            S["ai_model"] = ai_model
        if regen and S["mode"] == "ai":           # 다시 뽑기: 이 모델의 지난 결과를 버리고 새로 받는다
            work["ai"].pop(S["ai_model"], None)
            work["regen"] = True
        if style in db.LINE_STYLES:               # 화면의 버전 버튼. 다 그리면 machine.json 에도 남는다
            S["style"] = style
            db.CFG["pen"]["line_style"] = style
        S.update(state="working", selected=k, msg="선 만드는 중...", job=None)
        S["ver"] += 1
    threading.Thread(target=build_job, args=(k,), daemon=True).start()
    return True


def build_job(k):
    obj = work["items"][k]
    try:
        if obj.get("svg") is not None:            # SVG: 방식과 상관없이 선을 그대로
            mode = "svg"
            paths, gcode, info, _ = db.build_svg(obj["svg"])
        elif S["mode"] == "ai" and obj.get("kind") == "photo":   # 실사만 AI 로. 캐릭터·선 그림은 이미 선이 있어 돈을 안 쓴다
            import genline
            m = S["ai_model"]
            if m not in work["ai"]:
                fresh = work.pop("regen", False)
                update(msg=f"AI({genline.MODELS[m][1]})가 사진을 선화로 그리는 중... (약 10초)")
                src = work["img"]
                import lineart                    # 얼굴이 있으면 머리·어깨만 잘라 보낸다: 종이에 얼굴이 커야
                box = lineart.face_box(src)       # 0.9mm 펜으로 코·눈썹·눈동자가 살아난다 (12-13 비교)
                if box is not None:
                    x0, y0, x1, y1 = lineart.head_shoulders(src.shape, box, scale=2.8)
                    src = src[y0:y1, x0:x1]
                gen = db.fit_size(genline.generate(src, m, fresh=fresh))
                # AI 선화 전용 경로(drawbot.ai_line_paths)는 마스크 없이 그림의 선을 빠짐없이 그대로 따라간다
                gobj = {"name": "ai_lineart", "conf": 1.0, "kind": "ai", "mask": None}   # 이름이 파일 이름이 된다: 영문만
                work["ai"][m] = (gen, gobj)
            gen, obj = work["ai"][m]
            db.cv2.imwrite(os.path.join(OUT, "detected.png"), gen)     # 왼쪽엔 AI가 그린 그림을 표시 없이
            update(detected=f"/out/detected.png?v={time.time():.3f}")
            mode = "detail"
            paths, gcode, info = db.build(gen, obj, mode)
        else:
            # 자동이면 사진/그림에 맞춰. AI 선화를 골랐는데 캐릭터·선 그림이면 그 선을 그대로(안쪽 선까지)
            mode = db.resolve_mode("auto" if S["mode"] == "ai" else S["mode"], obj)
            db.save_detections(work["img"], work["items"], os.path.join(OUT, "detected.png"))   # AI 그림을 보던 뒤라도 원본으로
            update(detected=f"/out/detected.png?v={time.time():.3f}")
            paths, gcode, info = db.build(work["img"], obj, mode)
        tag = obj["name"].replace(" ", "_")
        with open(os.path.join(OUT, f"{tag}.gcode"), "w") as f:
            f.write("\n".join(gcode) + "\n")
        with open(os.path.join(OUT, f"{tag}_paths.json"), "w") as f:
            json.dump([[[round(x, 2), round(y, 2)] for x, y in p] for p in paths], f)
        db.save_preview(paths, os.path.join(OUT, f"{tag}_preview.png"))
        v = f"{time.time():.0f}"
        colors = None
        if mode == "color":
            n = db.save_color_preview(work["img"], obj["mask"], os.path.join(OUT, f"{tag}_colors.png"))
            colors = f"/out/{tag}_colors.png?v={v}"
            info["colors"] = n
        work["gcode"] = gcode
        work["path_of_line"] = path_index_of_lines(gcode)
        cfg = db.CFG
        update(state="ready", paths=f"/out/{tag}_paths.json?v={v}", gcode=f"/out/{tag}.gcode", colors=colors,
               info={"lines": info["lines"], "length_m": round(info["length_m"], 2),
                     "seconds": round(info["seconds"]), "seconds_before": round(info["seconds_before"]),
                     "kind": obj.get("kind"),
                     "pen_mm": float(cfg["pen"].get("width_mm", 0.3) or 0.3)},   # 미리보기 선 굵기 = 실제 펜 굵기
               paper=[cfg["paper"]["width"], cfg["paper"]["height"]],
               msg=f"준비됐어요. 예상 {db.fmt_time(info['seconds'])}"
                   + ("" if G["grbl"] else " (플로터 연결 안 됨: G-code 파일만 받을 수 있어요)"))
    except Exception as e:
        traceback.print_exc()
        update(state="error", msg=f"선 만들기 실패: {e}")


def path_index_of_lines(gcode):
    """G-code 줄 번호 → 몇 번째 선을 그리는 중인지 (각 선은 G0 으로 시작). 화면에서 그린 부분을 칠하는 데 씀"""
    idx, out = -1, []
    n_paths = sum(1 for ln in gcode if ln.startswith("G0 X")) - 1      # 마지막 G0 X0 Y0 은 원점 복귀
    for ln in gcode:
        if ln.startswith("G0 X") and idx + 1 < n_paths:
            idx += 1
        out.append(idx)
    return out


# ---------------- 3. 그리기 ----------------
def job_active():
    """작업 스레드(그리기·취소·오류 복구)가 아직 기계를 쓰고 있나"""
    job = G["job"]
    return bool(job and (job.state in ("running", "paused", "cancelling", "recovering")
                         or (job.thread and job.thread.is_alive())))


def start_drawing():
    g = G["grbl"]
    if not g or not g.connected:
        return False, "플로터가 연결돼 있지 않아요"
    with lock:            # 「그리기 시작」을 두 번 눌러도 작업은 하나만 (검사와 상태 바꾸기를 한 번에)
        if S["state"] not in ("ready", "done", "cancelled") or not work["gcode"] or job_active():
            return False, "그릴 준비가 안 됐어요"
        S["state"] = "drawing"
        S["msg"] = "그리기 준비 중..."
        S["ver"] += 1
    try:
        job = grbl_mod.Job(g, work["gcode"], db.CFG, on_update=lambda j: None)
    except Exception as e:
        update(state="error", msg=f"그리기 준비 실패: {e}")
        return False, str(e)
    G["job"] = job
    update(state="drawing", msg="그리는 중", job=job_info(job))
    job.start()
    return True, None


def job_info(job):
    i = job.cursor
    pol = work["path_of_line"] or []
    st = G["grbl"].status if G["grbl"] else {}
    return {
        "state": job.state,
        "progress": round(job.progress, 1),
        "elapsed": round(job.elapsed()),
        "remaining": round(job.remaining),
        "total": round(job.total * job.time_factor),
        "pause_kind": job.pause_kind,
        "pen_lifted": job.pen_lifted,
        "path": pol[i] if 0 <= i < len(pol) else -1,
        "pos": [round(v, 2) for v in st.get("wpos")[:2]] if st.get("wpos") else None,
        "error": job.error,
    }


def monitor():
    """0.25초마다 기계·작업 상태를 화면용 상태에 옮긴다. 한 번 실패해도 멈추지 않는다"""
    while True:
        time.sleep(0.25)
        try:
            monitor_once()
        except Exception:
            traceback.print_exc()
            time.sleep(1)


def pen_is_down(st):
    """상태 보고로 펜이 내려갔는지. servo 는 스핀들 S 값, z 는 Z 높이로 본다"""
    pen = db.CFG["pen"]
    if pen["mode"] == "z":
        return bool(st.get("wpos")) and st["wpos"][2] < (pen["z_up"] + pen["z_down"]) / 2
    s = st.get("spindle") or 0
    if pen.get("up_s") is not None:        # M3 S<up_s> 로 올리는 기계: 올림·내림 값의 가운데로 가른다
        return s > (pen["up_s"] + pen["down_s"]) / 2
    return s > 0


def monitor_once():
    """기계 상태와 작업 상태를 한 번 읽어 화면용 상태(S)에 옮긴다"""
    g = G["grbl"]
    m = dict(S["machine"])
    if g:
        st = g.status
        down = pen_is_down(st)
        m.update(connected=g.connected, state=st.get("state", ""),
                 pos=[round(v, 1) for v in st["wpos"][:2]] if st.get("wpos") else None,
                 pen_down=down, alarm=g.alarm)
    kw = {"machine": m}
    job = G["job"]
    if job and S["state"] in ("drawing", "paused", "cancelling"):
        kw["job"] = job_info(job)
        if job.state == "done":
            kw.update(state="done", msg=f"다 그렸어요! ({db.fmt_time(job.elapsed())})")
            if G.get("learned") is not job:
                G["learned"] = job
                db.learn_time(job, g)
        elif job.state == "cancelled":
            kw.update(state="cancelled", msg="취소했어요. 펜을 들고 원점으로 돌아왔어요")
        elif job.state == "recovering":
            kw.update(state="cancelling", msg=f"오류로 멈추는 중: {job.error}. 펜을 들고 원점으로 가요")
        elif job.state == "error":
            kw.update(state="error", msg=f"그리기 중단: {job.error} (펜을 들고 원점으로 보냈어요)")
        elif job.state == "paused":
            if job.pause_kind == "stroke":
                msg = "멈춤 (펜을 든 채 기다리는 중)" if job.pen_lifted else "지금 선을 다 그리고 멈춰요..."
            elif job.pen_lifted is None:
                msg = "멈추는 중..."
            elif job.pen_lifted:
                msg = "멈춤 (펜을 들고 기다리는 중)"
            else:
                msg = "멈춤. 펜이 종이에 닿아 있어요. 오래 멈출 거면 재개 뒤 「이 선 끝나고 멈춤」을 쓰세요"
            kw.update(state="paused", msg=msg)
        elif job.state == "cancelling":
            kw.update(state="cancelling", msg="취소 중... 펜을 들고 원점으로 가요")
        elif job.state == "running":
            kw.update(state="drawing", msg="그리는 중")
    with lock:
        changed = any(S.get(k) != v for k, v in kw.items())
    if changed:
        update(**kw)


def control(action):
    job = G["job"]
    if action in ("pause", "pause_stroke", "resume", "cancel"):
        if not job:
            return False
        if action == "pause_stroke":
            return job.pause(at_stroke_end=True)
        return {"pause": job.pause, "resume": job.resume, "cancel": job.cancel}[action]()
    g = G["grbl"]
    if not g or S["state"] in BUSY or job_active():
        return False
    try:
        if action == "pen_up":
            for ln in machine.pen_up_lines(db.CFG):
                g.command(ln)
        elif action == "pen_down":
            for ln in machine.pen_down_lines(db.CFG):
                g.command(ln)
        elif action == "home":
            for ln in machine.pen_up_lines(db.CFG) + ["G90", "G0 X0 Y0"]:
                g.command(ln)
        elif action == "unlock":
            if db.CFG["homing"]["enabled"]:           # 리밋 스위치가 있으면 잠금 풀기 = 원점 찾기 ($H)
                if G.get("homing"):
                    return False
                G["homing"] = True
                threading.Thread(target=_home, args=(g,), daemon=True).start()
            else:
                g.unlock()
        else:
            return False
    except Exception as e:
        update(msg=f"명령 실패: {e}")
        return False
    return True


def _home(g):
    update(msg="원점 찾는 중... 펜을 들고 스위치까지 갑니다")
    try:
        db.home_machine(g, db.CFG)
        update(msg="원점을 찾았어요. 그릴 수 있어요")
    except Exception as e:
        update(msg=f"원점 찾기 실패: {e}")
    finally:
        G["homing"] = False


def connect_machine():
    arg = G["port_arg"]
    if not arg:
        return
    try:
        g = db.open_grbl(arg, G["fake_speed"])
        G["grbl"] = g
        m = dict(S["machine"], port=g.port, connected=True, fake=bool(g.fake), homing=db.CFG["homing"]["enabled"])
        update(machine=m)
        print(f"플로터 연결됨: {g.port}")
    except (Exception, SystemExit) as e:
        print(f"플로터 연결 실패: {e}")
        update(machine=dict(S["machine"], connected=False, error=str(e)))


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
        elif path == "/api/presets":
            self.send_json(200, [{**p, "thumb": f"/presets/{p['file']}"} for p in preset_list()])
        elif path.startswith("/presets/"):
            fp = preset_file(path[len("/presets/"):])
            if fp is None:
                return self.send_error(404)
            with open(fp, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif path.startswith("/ai_sample/"):
            name = os.path.basename(path)
            fp = os.path.join(AI_SAMPLE_DIR, name)
            if not os.path.isfile(fp):
                return self.send_error(404)
            with open(fp, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif path == "/api/status":
            with lock:
                self.send_json(200, dict(S))
        elif path.startswith("/out/"):
            name = os.path.basename(path)
            fp = os.path.join(OUT, name)
            if not os.path.isfile(fp):
                return self.send_error(404)
            ctype = {"png": "image/png", "json": "application/json"}.get(name.rsplit(".", 1)[-1],
                                                                          "text/plain; charset=utf-8")
            with open(fp, "rb") as f:
                data = f.read()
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
            return self.send_json(code, obj)
        try:
            req = json.loads(data) if data else {}
        except ValueError:
            return self.send_json(400, {"error": "요청이 이상해요"})
        if path == "/api/preset":
            data = preset_bytes(str(req.get("id", "")))
            if data is None:
                return self.send_json(404, {"error": "그런 프리셋이 없어요"})
            code, obj = handle_upload(data)
            return self.send_json(code, obj)
        if path == "/api/settings":               # 사진을 올리기 전에 방식·AI 모델만 바꿔 둔다
            with lock:
                if req.get("mode") in MODES:
                    S["mode"] = req["mode"]
                if req.get("ai_model") in AI_MODELS:
                    S["ai_model"] = req["ai_model"]
                S["ver"] += 1
            return self.send_json(200, {"ok": True})
        if path == "/api/select":
            try:
                ok = select(int(req["index"]), req.get("mode"), req.get("style"), req.get("ai_model"), bool(req.get("regen")))
            except (KeyError, ValueError):
                return self.send_json(400, {"error": "번호가 이상해요"})
            self.send_json(200 if ok else 409, {"ok": ok})
        elif path == "/api/start":
            ok, err = start_drawing()
            self.send_json(200 if ok else 409, {"ok": ok, "error": err})
        elif path == "/api/control":
            ok = control(req.get("action"))
            self.send_json(200 if ok else 409, {"ok": ok})
        elif path == "/api/connect":
            g = G["grbl"]
            if g and not g.connected and not job_active():
                g.close()                          # 끊긴 연결은 닫고 새로 연다 (윈도 COM 포트는 한 곳만 열린다)
                G["grbl"] = None
            if not G["grbl"]:
                connect_machine()
            ok = bool(G["grbl"]) and G["grbl"].connected
            self.send_json(200 if ok else 503, {"ok": ok})
        elif path == "/api/reset":
            with lock:
                busy = S["state"] in BUSY
            if not busy:
                work.update(img=None, items=[], gcode=None, path_of_line=None)
                update(state="idle", msg="사진을 올려 주세요", items=[], selected=None, detected=None,
                       paths=None, gcode=None, colors=None, info=None, job=None)
            self.send_json(200, {"ok": not busy})
        else:
            self.send_error(404)


PAGE = r"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Drawbot</title>
<style>
  :root { --ink:#1d1d1f; --mute:#6e6e73; --line:#e2e2e6; --accent:#2f6fde; --bg:#f4f4f6; --done:#111; --todo:#cfd3da; --pen:#e5484d; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:system-ui,-apple-system,"Apple SD Gothic Neo","Malgun Gothic",sans-serif; color:var(--ink); background:var(--bg); }
  main { max-width:1200px; margin:0 auto; padding:20px 16px 40px; display:grid; grid-template-columns:minmax(300px,380px) 1fr; gap:16px; align-items:start; }
  @media (max-width:860px) { main { grid-template-columns:1fr; } }
  header { grid-column:1/-1; display:flex; align-items:baseline; gap:12px; flex-wrap:wrap; }
  h1 { font-size:24px; margin:0; }
  .sub { color:var(--mute); font-size:14px; margin:0; }
  .card { background:#fff; border:1px solid var(--line); border-radius:12px; padding:16px; margin-bottom:16px; }
  h2 { font-size:14px; margin:0 0 10px; color:var(--mute); font-weight:600; }
  .drop { display:block; border:2px dashed #c7c7cf; border-radius:10px; padding:22px 12px; text-align:center; cursor:pointer; color:var(--mute); }
  .presets { display:grid; grid-template-columns:repeat(3,1fr); gap:8px; margin-bottom:12px; }
  .presets button { border:1px solid var(--line); border-radius:10px; background:#fff; padding:6px; cursor:pointer; font:inherit; font-size:13px; color:inherit; }
  .presets img { width:100%; aspect-ratio:1; object-fit:contain; background:#fafafa; border-radius:6px; display:block; margin-bottom:4px; }
  .presets button:disabled { opacity:.5; cursor:default; }
  .drop.over { border-color:var(--accent); background:#eef3fd; color:var(--accent); }
  .drop b { color:var(--ink); }
  #det { width:100%; border-radius:8px; border:1px solid var(--line); margin-top:12px; background:#fafafa; }
  .items { display:flex; flex-wrap:wrap; gap:8px; margin-bottom:10px; }
  .items button { border:1px solid var(--line); background:#fff; border-radius:8px; padding:8px 12px; font-size:14px; cursor:pointer; }
  .items button.sel { background:var(--accent); color:#fff; border-color:var(--accent); }
  .mode { display:flex; flex-direction:column; gap:6px; font-size:14px; }
  .mode label { cursor:pointer; } .mode input { margin-right:6px; }
  .main-mode { display:flex; gap:8px; align-items:flex-start; padding:10px; border:2px solid var(--line); border-radius:10px; }
  .main-mode:has(input:checked) { border-color:var(--accent); background:#f3f7fe; }
  .main-mode em { font-style:normal; font-size:11px; background:var(--accent); color:#fff; padding:1px 6px; border-radius:99px; }
  .main-mode small { color:var(--mute); line-height:1.4; }
  .aibox { margin:2px 0 4px; }
  .aibox.off { opacity:.45; pointer-events:none; }
  .aimodels { display:grid; grid-template-columns:1fr 1fr; gap:8px; }
  .aimodels button { display:flex; align-items:center; gap:8px; padding:6px; font-size:12px; line-height:1.35; text-align:left; background:#fff; border:2px solid var(--line); border-radius:10px; cursor:pointer; color:var(--ink); }
  .aimodels button.sel { border-color:var(--accent); background:#f3f7fe; }
  .aimodels img { width:52px; height:52px; object-fit:contain; background:#fff; border-radius:6px; flex:none; }
  .aimodels span { color:var(--mute); } .aimodels b { color:var(--ink); }
  .regen { width:100%; margin-top:8px; font-size:14px; padding:9px; }
  .regen small { color:var(--mute); font-weight:400; }
  .hint { font-size:12px; color:var(--mute); margin-top:6px; }
  details#adv { margin-top:6px; border-top:1px solid var(--line); padding-top:8px; }
  details#adv summary { cursor:pointer; font-size:13px; color:var(--mute); margin-bottom:6px; }
  details#adv label { display:block; margin:4px 0; }
  .viewlabel { font-size:12px; color:var(--mute); margin:12px 0 4px; }
  .stage { position:relative; }
  #status { display:flex; align-items:center; gap:10px; font-size:17px; font-weight:600; min-height:26px; }
  .dot { width:12px; height:12px; border-radius:50%; background:#bbb; flex:none; }
  .dot.busy { background:#f0a020; animation:p 1s infinite; } .dot.ok { background:#2aa44f; } .dot.err { background:#d33; } .dot.pause { background:#8a8f98; }
  @keyframes p { 50% { opacity:.35 } }
  .bar { height:10px; background:#eceef2; border-radius:5px; overflow:hidden; margin:12px 0 6px; }
  .bar i { display:block; height:100%; width:0; background:var(--accent); transition:width .3s; }
  .nums { display:flex; gap:18px; flex-wrap:wrap; font-size:14px; color:var(--mute); font-variant-numeric:tabular-nums; }
  .nums b { color:var(--ink); font-size:16px; }
  .controls { display:flex; gap:10px; flex-wrap:wrap; margin-top:14px; }
  .btn { font-size:16px; padding:11px 18px; border-radius:10px; border:1px solid var(--line); background:#fff; color:var(--ink); cursor:pointer; text-decoration:none; }
  .btn.primary { background:var(--accent); border-color:var(--accent); color:#fff; font-weight:600; }
  .btn.danger { color:#c62828; border-color:#f1c4c4; }
  .btn:disabled { opacity:.4; cursor:default; }
  .small .btn { font-size:13px; padding:7px 10px; }
  .paper-wrap { display:flex; justify-content:center; margin-top:14px; }
  canvas { background:#fff; border:1px solid var(--line); border-radius:6px; box-shadow:0 2px 10px rgba(0,0,0,.06); max-width:100%; }
  .hw { font-size:13px; color:var(--mute); display:flex; gap:12px; flex-wrap:wrap; align-items:center; }
  .hw .pill { padding:2px 8px; border-radius:99px; background:#eceef2; }
  .hw .pill.on { background:#e3f4e8; color:#1d7a3a; } .hw .pill.off { background:#fde8e8; color:#b42318; }
  .hide { display:none !important; }
</style></head>
<body><main>
  <header><h1>Drawbot</h1><p class="sub">사진이나 캐릭터 그림을 올리면 로봇이 펜으로 그려요</p></header>

  <section>
    <div class="card">
      <h2>1. 그림 올리기</h2>
      <div class="presets" id="presets"></div>
      <label class="drop" id="drop">
        <input type="file" id="file" accept="image/*,.svg" hidden>
        <b>파일 선택</b> 또는 여기로 끌어다 놓기
      </label>
      <div class="viewlabel hide" id="detlabel"></div>
      <img id="det" class="hide" alt="찾은 대상">
    </div>
    <div class="card" id="pick">
      <h2>2. 그리는 방식</h2>
      <div class="items" id="items"></div>
      <div class="mode">
        <label class="main-mode"><input type="radio" name="mode" value="ai">
          <span><b>AI 선화</b> <em>추천</em><br><small>AI가 사진을 선화로 그리고, 그 선을 그대로 따라 그려요. 얼굴이 있으면 머리·어깨만 크게.
          캐릭터·선 그림은 AI 없이 선을 그대로 써요.</small></span></label>
        <div id="aibox" class="aibox">
          <div id="aimodels" class="aimodels">
            <button data-m="klein"><img src="/ai_sample/klein.jpg" alt=""><span><b>기본</b> FLUX.2 klein<br>약 15원 · 7초</span></button>
            <button data-m="pro"><img src="/ai_sample/pro.jpg" alt=""><span><b>더 닮게</b> Nano Banana Pro<br>약 210원 · 20초</span></button>
          </div>
          <button class="btn regen" id="regen" disabled>↻ 다시 뽑기 <small id="regen_cost">약 15원</small></button>
          <div class="hint">같은 사진도 뽑을 때마다 조금씩 달라요. 마음에 안 들면 다시 뽑기.</div>
        </div>
        <details id="adv">
          <summary>다른 방식 (AI 없이, 무료)</summary>
          <label><input type="radio" name="mode" value="auto"> 자동 (사진은 사진 그대로, 그림은 선으로)</label>
          <label><input type="radio" name="mode" value="photo"> 사진 그대로 (명암을 선 밀도로)</label>
          <label><input type="radio" name="mode" value="photo_nobg"> 사진 그대로, 배경 빼고</label>
          <label><input type="radio" name="mode" value="detail"> 안쪽 선까지 (선화 모델로 선 따기)</label>
          <label><input type="radio" name="mode" value="outline"> 바깥 테두리만 (가장 빠름)</label>
          <label><input type="radio" name="mode" value="color"> 색 영역 경계</label>
          <h2 style="margin-top:12px">선 굵기 (검은 테두리 캐릭터에만)</h2>
          <div class="items" id="styles">
            <button data-style="fine">v1 촘촘히</button>
            <button data-style="fill">v2 꽉 채우기</button>
            <button data-style="edge2">v3 두 겹</button>
            <button data-style="edge">v4 한 겹</button>
            <button data-style="single">v5 한 줄</button>
          </div>
        </details>
      </div>
    </div>
    <div class="card small">
      <h2>기계</h2>
      <div class="hw" id="hw"></div>
      <div class="controls" id="mctl">
        <button class="btn" data-a="pen_up">펜 올리기</button>
        <button class="btn" data-a="pen_down">펜 내리기</button>
        <button class="btn" data-a="home">원점으로</button>
        <button class="btn hide" id="unlock" data-a="unlock">경보 풀기</button>
        <button class="btn hide" id="connect">다시 연결</button>
      </div>
    </div>
  </section>

  <section class="card stage">
    <div id="status"><span class="dot" id="dot"></span><span id="msg">연결 중...</span></div>
    <div class="bar" id="bar"><i id="fill"></i></div>
    <div class="nums" id="nums"></div>
    <div class="controls">
      <button class="btn primary" id="start" disabled>그리기 시작</button>
      <button class="btn" id="pause" disabled title="바로 멈춥니다 (펜이 종이 밖으로 나갈 때)">멈춤</button>
      <button class="btn" id="pause_stroke" disabled title="지금 그리는 선을 끝내고 펜을 든 채 멈춥니다">이 선 끝나고 멈춤</button>
      <button class="btn" id="resume" disabled>재개</button>
      <button class="btn danger" id="cancel" disabled>취소</button>
      <a class="btn hide" id="gdl" href="#">G-code 받기</a>
      <button class="btn" id="again">새 그림</button>
    </div>
    <div class="viewlabel" style="text-align:center">펜으로 그려질 모습 (실제 펜 굵기)</div>
    <div class="paper-wrap" style="margin-top:4px"><canvas id="cv" width="420" height="594"></canvas></div>
  </section>
</main>
<script>
const $ = id => document.getElementById(id);
let ver = -1, S = null, paths = null, pathsUrl = null, paper = [210, 297], lens = null;

async function post(url, body) {
  const r = await fetch(url, { method:'POST', body: body instanceof Blob ? body : JSON.stringify(body || {}) });
  let j = {}; try { j = await r.json(); } catch (e) {}
  return { ok: r.ok, j };
}
async function upload(f) {
  if (!f) return;
  $('msg').textContent = '올리는 중...';
  const { ok, j } = await post('/api/upload', f);
  if (!ok) $('msg').textContent = j.error || '실패';
  poll();
}
$('file').onchange = e => upload(e.target.files[0]);
fetch('/api/presets').then(r => r.json()).then(list => list.forEach(p => {
  const b = document.createElement('button');
  b.innerHTML = `<img src="${p.thumb}" alt="">${p.name}`;
  b.onclick = async () => {
    $('msg').textContent = `${p.name} 불러오는 중...`;
    const r = await fetch('/api/preset', { method:'POST', body: JSON.stringify({ id: p.id }) });
    if (!r.ok) { const j = await r.json().catch(() => ({})); $('msg').textContent = j.error || '실패'; }
    poll();
  };
  $('presets').appendChild(b);
}));
const drop = $('drop');
['dragenter','dragover'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.add('over'); }));
['dragleave','drop'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', e => upload(e.dataTransfer.files[0]));
document.querySelectorAll('#styles button').forEach(b => b.onclick = () => {
  if (S && S.selected !== null) post('/api/select', { index: S.selected, style: b.dataset.style }).then(poll);
});
document.querySelectorAll('input[name=mode]').forEach(r => r.onchange = () => {
  if (S && S.selected !== null) post('/api/select', { index: S.selected, mode: r.value }).then(poll);
  else post('/api/settings', { mode: r.value }).then(poll);
});
$('regen').onclick = () => {
  if (S && S.selected !== null) post('/api/select', { index: S.selected, mode: 'ai', regen: true }).then(poll);
};
document.querySelectorAll('#aimodels button').forEach(b => b.onclick = () => {
  const req = { mode: 'ai', ai_model: b.dataset.m };   // 모델을 누르면 AI 선화 방식으로 바꾸고 그 모델로 다시 그림
  if (S && S.selected !== null) post('/api/select', { index: S.selected, ...req }).then(poll);
  else post('/api/settings', req).then(poll);
});
$('start').onclick = () => post('/api/start').then(({ok, j}) => { if (!ok) $('msg').textContent = j.error; poll(); });
['pause','pause_stroke','resume','cancel'].forEach(a => $(a).onclick = () => post('/api/control', { action: a }).then(poll));
document.querySelectorAll('#mctl [data-a]').forEach(b => b.onclick = () => post('/api/control', { action: b.dataset.a }).then(poll));
$('connect').onclick = () => post('/api/connect').then(poll);
$('again').onclick = async () => { await post('/api/reset'); $('file').value = ''; poll(); };

function fmt(s) { s = Math.max(0, Math.round(s)); return s >= 60 ? `${Math.floor(s/60)}분 ${String(s%60).padStart(2,'0')}초` : `${s}초`; }
const KIND = { ai:'AI 선화 그대로', vector:"SVG 그대로", character:"테두리 있는 캐릭터", lineart:'선 그림', illustration:'그림', photo:'실사 사진' };

// ---------- 종이 그림 ----------
const cv = $('cv'), ctx = cv.getContext('2d');
function sizeCanvas() {
  const W = Math.min(560, cv.parentElement.clientWidth - 4), H = W * paper[1] / paper[0];
  const dpr = window.devicePixelRatio || 1;
  cv.style.width = W + 'px'; cv.style.height = H + 'px';
  cv.width = W * dpr; cv.height = H * dpr;
  ctx.setTransform(dpr * W / paper[0], 0, 0, -dpr * H / paper[1], 0, dpr * H);   // mm 좌표, y 위로
}
function stroke(p, upto) {
  ctx.beginPath(); ctx.moveTo(p[0][0], p[0][1]);
  const n = upto === undefined ? p.length : upto;
  for (let i = 1; i < n; i++) ctx.lineTo(p[i][0], p[i][1]);
  ctx.stroke();
}
function nearestVertex(p, pos) {
  let best = 0, bd = 1e9;
  for (let i = 0; i < p.length; i++) { const d = (p[i][0]-pos[0])**2 + (p[i][1]-pos[1])**2; if (d < bd) { bd = d; best = i; } }
  return best;
}
function drawPaper() {
  sizeCanvas();
  const k = paper[0] / cv.clientWidth;          // 화면 1px 의 mm
  ctx.clearRect(0, 0, paper[0], paper[1]);
  if (!paths) return;
  ctx.lineJoin = ctx.lineCap = 'round';
  const job = S && S.job, active = job && ['drawing','paused','cancelling','done','cancelled','error'].includes(S.state);
  const cur = active ? (S.state === 'done' ? paths.length : job.path) : -1;
  const pw = S.info && S.info.pen_mm ? Math.max(S.info.pen_mm, 0.5 * k) : 1.6 * k;   // 사진 그대로: 펜 굵기대로
  ctx.lineWidth = pw; ctx.strokeStyle = active ? '#cfd3da' : '#222';
  paths.forEach((p, i) => { if (!active || i >= cur) stroke(p); });
  if (active) {
    ctx.strokeStyle = '#111'; ctx.lineWidth = pw * 1.1;
    paths.forEach((p, i) => { if (i < cur) stroke(p); });
    if (cur >= 0 && cur < paths.length && job.pos && S.machine.pen_down) stroke(paths[cur], nearestVertex(paths[cur], job.pos) + 1);
  }
  const pos = (S && S.machine && S.machine.pos) || null;
  if (pos && S.machine.connected) {
    ctx.beginPath(); ctx.arc(pos[0], pos[1], 6 * k, 0, 7);
    if (S.machine.pen_down) { ctx.fillStyle = '#e5484d'; ctx.fill(); }
    else { ctx.lineWidth = 2 * k; ctx.strokeStyle = '#e5484d'; ctx.stroke(); }
  }
}
window.addEventListener('resize', drawPaper);

async function loadPaths(url) {
  if (url === pathsUrl) return;
  pathsUrl = url; paths = null;
  if (url) paths = await (await fetch(url)).json();
  drawPaper();
}

function render(s) {
  S = s;
  if (s.paper) paper = s.paper;
  const st = s.state;
  $('msg').textContent = s.msg;
  $('dot').className = 'dot ' + ({detecting:'busy', working:'busy', drawing:'busy', cancelling:'busy', paused:'pause', error:'err', done:'ok', ready:'ok'}[st] || '');
  const drawingish = ['drawing','paused','cancelling'].includes(st);
  const busy = drawingish || ['detecting','working'].includes(st);
  const job = s.job;
  $('fill').style.width = (job ? job.progress : 0) + '%';
  let nums = '';
  if (s.info && !job) nums = `<span>예상 <b>${fmt(s.info.seconds)}</b></span><span>선 <b>${s.info.lines}</b>개</span><span>길이 <b>${s.info.length_m}</b> m</span>` + (s.info.kind ? `<span>${KIND[s.info.kind] || ''}</span>` : '');
  if (job) nums = `<span>진행 <b>${Math.floor(job.progress)}%</b></span><span>지난 시간 <b>${fmt(job.elapsed)}</b></span>` + (st === 'done' ? '' : `<span>남은 시간 약 <b>${fmt(job.remaining)}</b></span>`);
  $('nums').innerHTML = nums;

  const m = s.machine, conn = m.connected;
  $('hw').innerHTML = `<span class="pill ${conn ? 'on' : 'off'}">${conn ? '플로터 연결됨' : '플로터 없음'}</span>`
    + (m.port ? `<span>${m.fake ? '가짜 GRBL' : m.port}</span>` : '')
    + (conn ? `<span>상태 ${m.state}</span><span>펜 ${m.pen_down ? '내림' : '올림'}</span>` : '')
    + (m.pos ? `<span>X ${m.pos[0]} · Y ${m.pos[1]}</span>` : '');
  document.querySelectorAll('#mctl [data-a]').forEach(b => b.disabled = !conn || busy);
  $('unlock').classList.toggle('hide', !(conn && (m.alarm || m.state === 'Alarm')));
  $('unlock').textContent = m.homing ? '원점 찾기' : '경보 풀기';
  $('connect').classList.toggle('hide', conn || !m.port && !m.error);

  $('start').disabled = !(conn && ['ready','done','cancelled'].includes(st));
  $('start').textContent = ['done','cancelled'].includes(st) ? '다시 그리기' : '그리기 시작';
  $('pause').disabled = st !== 'drawing';
  $('pause_stroke').disabled = st !== 'drawing';
  $('resume').disabled = st !== 'paused';
  $('cancel').disabled = !['drawing','paused'].includes(st);
  $('again').disabled = busy;
  drop.style.pointerEvents = busy ? 'none' : ''; drop.style.opacity = busy ? .5 : 1;
  document.querySelectorAll('#presets button').forEach(b => b.disabled = busy);
  $('gdl').classList.toggle('hide', !s.gcode); if (s.gcode) $('gdl').href = s.gcode;

  $('det').classList.toggle('hide', !s.detected);
  if (s.detected && !$('det').src.endsWith(s.detected)) $('det').src = s.detected;
  // AI 선화일 때 왼쪽 그림은 AI가 그린 선화, 아니면 찾은 대상
  const aiShown = s.info && s.info.kind === 'ai';
  $('detlabel').classList.toggle('hide', !s.detected);
  $('detlabel').textContent = aiShown ? 'AI가 그린 선화 — 이 선을 그대로 따라 그려요' : '찾은 대상';
  $('aibox').classList.toggle('off', s.mode !== 'ai');
  $('regen').disabled = busy || s.mode !== 'ai' || s.selected === null || !aiShown;
  $('regen_cost').textContent = s.ai_model === 'pro' ? '약 210원' : '약 15원';
  if (s.mode !== 'ai') $('adv').open = true;
  document.querySelector(`input[name=mode][value="${s.mode}"]`).checked = true;
  document.querySelectorAll('input[name=mode]').forEach(r => r.disabled = busy);
  document.querySelectorAll('#aimodels button').forEach(b => { b.className = (s.mode === 'ai' && b.dataset.m === s.ai_model) ? 'sel' : ''; b.disabled = busy; });
  document.querySelectorAll('#styles button').forEach(b => { b.className = b.dataset.style === s.style ? 'sel' : ''; b.disabled = busy; });
  $('items').innerHTML = '';
  if (s.items.length > 1) s.items.forEach((it, i) => {
    const b = document.createElement('button');
    b.textContent = `${i + 1}. ${it.name}`;
    if (s.selected === i) b.className = 'sel';
    b.disabled = busy;
    b.onclick = () => post('/api/select', { index: i, mode: document.querySelector('input[name=mode]:checked').value }).then(poll);
    $('items').appendChild(b);
  });
  loadPaths(s.paths).then(drawPaper);
}

async function poll() {
  try {
    const s = await (await fetch('/api/status')).json();
    if (s.ver !== ver) { ver = s.ver; render(s); }
  } catch (e) { $('msg').textContent = '서버 연결 끊김 (app.py 를 확인하세요)'; $('dot').className = 'dot err'; }
}
setInterval(poll, 300); poll();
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
    ap = argparse.ArgumentParser(description="Drawbot 시연용 웹 화면")
    ap.add_argument("--grbl", help="플로터 포트 (COM3, /dev/cu.usbmodem1101, auto, fake=가짜 GRBL)")
    ap.add_argument("--fake-speed", type=float, default=1.0, help="가짜 GRBL 흉내 속도 배수")
    ap.add_argument("--mode", choices=list(MODES), default="ai", help="처음 고를 그리기 방식 (ai = AI 선화)")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--phone", action="store_true", help="같은 와이파이의 다른 기기에서도 접속 허용")
    a = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    G["port_arg"], G["fake_speed"] = a.grbl, a.fake_speed
    S["mode"] = a.mode
    S["paper"] = [db.CFG["paper"]["width"], db.CFG["paper"]["height"]]
    if a.grbl:
        S["machine"]["port"] = a.grbl
        connect_machine()
    if db.DETECT == "foreground":
        import segment
        print(f"대상 분리: {segment.backend_name()}")
    threading.Thread(target=monitor, daemon=True).start()
    update()

    host = "0.0.0.0" if a.phone else "127.0.0.1"
    srv = ThreadingHTTPServer((host, a.port), Handler)
    print(f"브라우저에서 열기 → http://localhost:{a.port}")
    if a.phone and lan_ip():
        print(f"다른 기기(같은 와이파이) → http://{lan_ip()}:{a.port}")
    print("끄려면 Ctrl+C")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n종료")
        job = G["job"]
        if job and job.state in ("running", "paused"):
            print("그리던 것을 취소합니다 (펜 들고 원점으로)")
            job.cancel()
            job.wait(60)
        if G["grbl"]:
            G["grbl"].close()


if __name__ == "__main__":
    main()
