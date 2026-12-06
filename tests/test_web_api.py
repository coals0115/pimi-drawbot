"""체험판 서버 함수 시험 (Vercel 없이 함수만 부른다)"""
import importlib.util
import os

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("web_process", os.path.join(ROOT, "web", "api", "process.py"))
web = importlib.util.module_from_spec(spec)
spec.loader.exec_module(web)


def png(img):
    return cv2.imencode(".png", img)[1].tobytes()


def test_process_ok():
    data = open(os.path.join(ROOT, "presets", "bear.png"), "rb").read()
    code, r = web.process_bytes(data, "detail")
    assert code == 200
    assert r["timeline"] and r["paths"] and r["info"]["kind"] == "character"


def test_process_not_image():
    code, r = web.process_bytes(b"hello", "detail")
    assert code == 400 and "사진" in r["error"]


def test_process_blank():
    code, r = web.process_bytes(png(np.full((600, 600, 3), 255, np.uint8)), "detail")
    assert code == 400 and "선" in r["error"]


def test_process_bad_mode():
    code, r = web.process_bytes(png(np.full((60, 60, 3), 255, np.uint8)), "rainbow")
    assert code == 400


def test_process_too_big():
    code, r = web.process_bytes(b"x" * (web.MAX_BODY + 1), "detail")
    assert code == 413


def test_player_js():
    """브라우저 재생기 시험(node). node 가 없으면 건너뛴다"""
    import shutil
    import subprocess
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    r = subprocess.run([node, os.path.join(ROOT, "tests", "test_player.mjs")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_preset_files_complete():
    import json
    idx = json.load(open(os.path.join(ROOT, "web", "public", "presets", "index.json"), encoding="utf-8"))
    assert len(idx) == 6
    for p in idx:
        for m in ("detail", "outline", "color"):
            f = os.path.join(ROOT, "web", "public", "presets", f"{p['id']}.{m}.json")
            r = json.load(open(f, encoding="utf-8"))
            assert r["timeline"] and r["info"]["seconds"] == p["seconds"][m]


def test_build_web_layout(tmp_path):
    import importlib.util as iu
    sp = iu.spec_from_file_location("build_web", os.path.join(ROOT, "tools", "build_web.py"))
    bw = iu.module_from_spec(sp)
    sp.loader.exec_module(bw)
    out = bw.build(str(tmp_path / "b"))
    have = {os.path.relpath(os.path.join(d, f), out) for d, _, fs in os.walk(out) for f in fs}
    for need in ["api/process.py", "public/index.html", "public/player.js", "public/presets/index.json",
                 "requirements.txt", "vercel.json", ".python-version", "drawbot.py", "motion.py", "machine.py",
                 "lineart.py", "segment.py", "models/u2net.onnx",
                 "models/opensketch_style_512x512.onnx"]:
        assert need in have, need
    for banned in ["app.py", "fakegrbl.py", "grbl.py", "setup_grbl.py"]:
        assert banned not in have
    assert not any(p.startswith("tests/") for p in have)
    total = sum(os.path.getsize(os.path.join(out, p)) for p in have)
    assert total < 300 * 1024 * 1024


def test_process_photo_mode_default():
    data = open(os.path.join(ROOT, "presets", "astronaut.png"), "rb").read()
    code, r = web.process_bytes(data)                 # 방식을 안 주면 자동 → 실사는 「사진 그대로」
    assert code == 200
    assert r["pen_mm"] > 0 and r["timeline"] and len(r["paths"]) > 10


def test_process_photo_blank_is_not_black():
    code, r = web.process_bytes(png(np.full((600, 600, 3), 255, np.uint8)), "photo")
    assert code == 400 and "그릴 선" in r["error"]


def test_auto_mode_picks_by_kind():
    photo = open(os.path.join(ROOT, "presets", "astronaut.png"), "rb").read()
    char = open(os.path.join(ROOT, "presets", "bear.png"), "rb").read()
    assert web.process_bytes(photo, "auto")[1]["mode"] == "photo"      # 실사 → 사진 그대로
    assert web.process_bytes(char, "auto")[1]["mode"] == "detail"      # 캐릭터 → 선 따기


def test_process_svg():
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect x="10" y="10" width="80" height="50" fill="none" stroke="black"/></svg>'
    code, r = web.process_bytes(svg, "auto")
    assert code == 200 and r["info"]["kind"] == "vector" and r["mode"] == "svg" and r["paths"]
    code, r = web.process_bytes(b'<svg xmlns="http://www.w3.org/2000/svg"></svg>', "auto")
    assert code == 400
