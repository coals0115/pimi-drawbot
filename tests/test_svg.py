"""SVG 올리기 (Mural Path Tracing 방식: SVG 의 선을 그대로 그린다)"""
import numpy as np
import pytest

import drawbot as db

SVG = b'''<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100">
  <circle cx="30" cy="30" r="20" fill="none" stroke="black"/>
  <rect x="60" y="60" width="30" height="20" fill="black"/>
  <path d="M 10 80 L 40 95" stroke="black" transform="translate(10,0)"/>
  <rect x="0" y="0" width="5" height="5" fill="none" stroke="none"/>
</svg>'''


def test_is_svg_variants():
    assert db.is_svg(SVG)
    assert db.is_svg(b'<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg"/>')
    assert db.is_svg(b"\xef\xbb\xbf<svg xmlns='http://www.w3.org/2000/svg'/>")
    assert not db.is_svg(b"\x89PNG\r\n\x1a\n....")


def test_svg_paths_shapes_and_transform():
    paths = db.svg_paths(SVG)
    assert len(paths) == 3                                   # 원, 사각형, 선 (보이지 않는 사각형은 뺌)
    circle = max(paths, key=lambda p: len(p[0]))[0]
    r = np.linalg.norm(circle - [30, 30], axis=1)
    assert np.allclose(r, 20, rtol=0.01)
    line = [p for p, _ in paths if len(p) and abs(p[0][1] - 80) < 1][0]
    assert line[0][0] == pytest.approx(20, abs=0.5)          # translate(10,0) 이 적용됨


def test_svg_result_json():
    r = db.result_json_svg(SVG)
    assert r["info"]["kind"] == "vector" and r["timeline"] and r["detected"].startswith("data:image/")


def test_empty_svg_raises():
    with pytest.raises(RuntimeError, match="그릴 선"):
        db.result_json_svg(b'<svg xmlns="http://www.w3.org/2000/svg"></svg>')
