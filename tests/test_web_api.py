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
