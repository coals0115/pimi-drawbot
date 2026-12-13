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

import numpy as np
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
    "ai_entry": None,      # 지금 쓰는 AI 선화의 히스토리 항목 {digest, file}
    "source": None,        # 올린 원본 사진 주소 (화면의 「사진」 칸)
    "layout": {"scale": 100, "sign": False, "sign_text": "Drawbot " + time.strftime("%Y-%m-%d")},   # 종이에 놓기
    "hist_ver": 0,         # 히스토리가 바뀌면 올라간다 (화면이 목록을 다시 받는다)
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
# AI 선화 전용 경로(drawbot.ai_line_paths)는 마스크 없이 그림의 선을 빠짐없이 그대로 따라간다. 이름이 파일 이름이 된다: 영문만
AI_OBJ = {"name": "ai_lineart", "conf": 1.0, "kind": "ai", "mask": None}
AI_SAMPLE_DIR =os.path.join(os.path.dirname(os.path.abspath(__file__)), "presets", "ai_samples")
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
    p = preset_get(pid)
    if p is None:
        return None
    with open(preset_file(p["file"]), "rb") as f:
        return f.read()


def preset_get(pid):
    return next((p for p in preset_list() if p["id"] == pid), None)


# ---------------- 1. 사진 받기 + 대상 찾기 ----------------
def handle_upload(data, style=None):
    """style: 프리셋에 정해 둔 선 굵기 버전 (시연 그림마다 맞는 버전이 다르다, 12-13)"""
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
        update(state="detected", msg="SVG 의 선을 그대로 그려요", source=None, ai_entry=None, items=[{"name": "SVG", "conf": 1.0, "kind": "vector"}],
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
    db.cv2.imwrite(os.path.join(OUT, "source.png"), img)
    S["ai_entry"], S["source"] = None, f"/out/source.png?v={time.time():.3f}"
    update(state="detected", msg="그릴 대상과 방식을 고르세요",
           items=[{"name": o["name"], "conf": round(o["conf"], 2), "kind": o.get("kind")} for o in items],
           detected=f"/out/detected.png?v={time.time():.0f}")
    if len(items) == 1:                       # 하나뿐이면 바로 미리보기까지
        select(0, S["mode"], style)
    return 200, {"ok": True}


def use_history(digest, file):
    """히스토리 항목 → 그 사진과 선화를 지금 그림으로 올리고 펜 길까지 만든다"""
    import genline
    with lock:
        if S["state"] in BUSY:
            return 409, {"error": "지금 처리 중이에요. 끝나고 다시 골라 주세요."}
    meta = {e["file"]: e for p in genline.history() if p["digest"] == digest for e in p["entries"]}
    if file not in meta:
        return 404, {"error": "그런 히스토리 항목이 없어요"}
    src, gen = genline.load(digest, file)
    if gen is None:
        return 404, {"error": "선화 파일을 못 읽었어요"}
    entry = {**meta[file], "digest": digest, "cached": True}
    m = entry["model"] if entry["model"] in AI_MODELS else "klein"
    photo = src if src is not None else gen
    db.cv2.imwrite(os.path.join(OUT, "detected.png"), photo)
    db.cv2.imwrite(os.path.join(OUT, "source.png"), photo)
    S["source"] = f"/out/source.png?v={time.time():.3f}" if src is not None else None
    work["img"], work["items"] = photo, [{"name": "photo", "conf": 1.0, "kind": "photo", "mask": None}]
    work["ai"] = {m: (db.fit_size(gen), AI_OBJ, entry)}
    update(state="detected", items=[{"name": "photo", "conf": 1.0, "kind": "photo"}], selected=None,
           paths=None, gcode=None, colors=None, info=None, job=None)
    select(0, "ai", None, m)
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


def apply_layout(paths, gcode, info):
    """종이에 놓기: 그림 크기(가운데 기준 %), 아래쪽 추가 여백(paper.bottom_extra), 아래 여백 오른쪽 서명.
    기본값(100%, 추가 여백 0, 서명 없음)이면 그대로"""
    lay = S["layout"]
    scale, sign = lay["scale"] / 100.0, lay["sign"] and lay["sign_text"].strip()
    cfg = db.CFG
    extra = float(cfg["paper"].get("bottom_extra", 0) or 0)
    if scale == 1.0 and not sign and extra <= 0:
        return paths, gcode, info
    pw, ph, mg = cfg["paper"]["width"], cfg["paper"]["height"], cfg["paper"]["margin"]
    out = []
    if paths:
        pts = np.vstack(paths)
        cx, cy = (pts[:, 0].min() + pts[:, 0].max()) / 2, (pts[:, 1].min() + pts[:, 1].max()) / 2
        out = [np.column_stack([cx + (p[:, 0] - cx) * scale, cy + (p[:, 1] - cy) * scale]) for p in paths]
    if out and extra > 0:
        # 12-13 종이 아래를 클립·못으로 고정 → 그림 맨 아래를 (여백 + extra) 위로 올린다.
        # 올려서 위 여백을 넘으면 위쪽 가운데를 기준으로 줄여 넣는다(비율 그대로)
        pts = np.vstack(out)
        lo, top = mg + extra, ph - mg
        y0, y1 = pts[:, 1].min(), pts[:, 1].max()
        if y0 < lo:                               # 아래 끝을 lo 에 맞추고, 위 끝이 top 을 넘으면 그만큼만 줄인다
            k = min(1.0, (top - lo) / max(y1 - y0, 1e-6))
            cx = (pts[:, 0].min() + pts[:, 0].max()) / 2
            out = [np.column_stack([cx + (p[:, 0] - cx) * k, lo + (p[:, 1] - y0) * k]) for p in out]
    if sign:
        out += db.text_paths(sign, height_mm=5.0, right_mm=pw - mg, base_mm=extra + mg * 0.45)
    gcode = db.make_gcode(out, cfg)
    info = {**info, "lines": len(out), "length_m": db.path_length(out) / 1000,
            "seconds": db.estimate_seconds(gcode, cfg)}
    return out, gcode, info


def frame_check():
    """펜을 든 채 그림 테두리를 한 바퀴 돌아 종이 안에 들어오는지 본다"""
    g, paths = G["grbl"], work.get("paths_mm")
    if not g or not paths:
        return False
    pts = np.vstack(paths)
    x0, y0 = pts.min(0); x1, y1 = pts.max(0)
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    def run():
        update(msg="종이 위치 확인: 펜을 든 채 그림 테두리를 한 바퀴 돌아요")
        try:
            for ln in machine.pen_up_lines(db.CFG) + ["G90"] + [f"G0 X{x:.1f} Y{y:.1f}" for x, y in corners] + ["G0 X0 Y0"]:
                g.command(ln)
            update(msg="테두리를 돌았어요. 종이 안에 들어왔으면 그리기 시작")
        except Exception as e:
            update(msg=f"위치 확인 실패: {e}")
    threading.Thread(target=run, daemon=True).start()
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
                gen, entry = genline.generate(src, m, fresh=fresh)
                work["ai"][m] = (db.fit_size(gen), AI_OBJ, entry)
                if not entry["cached"]:
                    S["hist_ver"] += 1
            gen, obj, entry = work["ai"][m]
            S["ai_entry"] = {"digest": entry["digest"], "file": entry["file"]}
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
        paths, gcode, info = apply_layout(paths, gcode, info)        # 크기·서명
        work["paths_mm"] = paths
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
    m = S["machine"]
    if m.get("alarm") or m.get("state") == "Alarm":   # 경보 중엔 GRBL 이 움직이지 않는다 (12-13 화면 검토)
        return False, "플로터가 경보 상태예요. 위의 「경보 풀기」를 먼저 눌러 주세요"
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
        elif action == "frame":                       # 종이 위치 확인: 펜 든 채 그림 테두리 한 바퀴
            return frame_check()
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
        elif path == "/api/history":
            import genline
            self.send_json(200, genline.history())
        elif path.startswith("/ai_hist/"):                  # /ai_hist/<사진 지문>/<파일>
            import genline
            parts = path.split("/")
            fp = os.path.join(genline.HIST, os.path.basename(parts[-2]), os.path.basename(parts[-1])) if len(parts) >= 4 else ""
            if not os.path.isfile(fp):
                return self.send_error(404)
            with open(fp, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "max-age=86400")   # 히스토리 파일은 바뀌지 않는다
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
            code, obj = handle_upload(data, preset_get(str(req.get("id", ""))).get("style"))
            return self.send_json(code, obj)
        if path == "/api/history/use":            # 히스토리의 선화 하나를 다시 그릴 그림으로 (돈 안 씀)
            code, obj = use_history(str(req.get("digest", "")), str(req.get("file", "")))
            return self.send_json(code, obj)
        if path == "/api/settings":               # 사진을 올리기 전에 방식·AI 모델만 바꿔 둔다
            with lock:
                if req.get("mode") in MODES:
                    S["mode"] = req["mode"]
                if req.get("ai_model") in AI_MODELS:
                    S["ai_model"] = req["ai_model"]
                lay = req.get("layout") or {}             # 종이에 놓기: 크기 %, 서명
                relayout = False
                if lay.get("scale") in (100, 80, 60):
                    S["layout"]["scale"] = lay["scale"]; relayout = True
                if "sign" in lay:
                    S["layout"]["sign"] = bool(lay["sign"]); relayout = True
                if isinstance(lay.get("sign_text"), str):
                    S["layout"]["sign_text"] = lay["sign_text"][:40]; relayout = True
                S["ver"] += 1
                k = S["selected"]
                again = relayout and k is not None and S["state"] in ("ready", "done", "cancelled")
            if again:                                     # 이미 그림이 있으면 펜 길을 다시 만든다 (AI 는 다시 안 부름)
                select(k)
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


# 화면은 ui.html 한 파일 (HTML·CSS·JS). 켤 때 한 번 읽는다
PAGE = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui.html"), encoding="utf-8").read()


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
