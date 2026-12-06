"""맥 시연판(app.py) 프리셋"""
import app


def test_preset_list_and_bytes():
    ids = [p["id"] for p in app.preset_list()]
    assert ids[:6] == ["bear", "cat-line", "emoji", "astronaut", "coffee", "chiikawa"]   # 뒤에 이 맥 전용이 붙을 수 있다
    assert app.preset_bytes("bear")[:8] == b"\x89PNG\r\n\x1a\n"
    assert app.preset_bytes("../machine") is None and app.preset_bytes("nope") is None


def test_local_presets_added_when_present(tmp_path, monkeypatch):
    import json
    import shutil
    shutil.copytree(app.PRESET_DIR, tmp_path / "presets", ignore=shutil.ignore_patterns("local"))
    (tmp_path / "presets" / "local").mkdir()
    (tmp_path / "presets" / "local" / "x.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    (tmp_path / "presets" / "local" / "presets.json").write_text(
        json.dumps([{"id": "mine", "name": "내 그림", "file": "local/x.png", "kind": "character", "credit": "로컬"}]),
        encoding="utf-8")
    monkeypatch.setattr(app, "PRESET_DIR", str(tmp_path / "presets"))
    ids = [p["id"] for p in app.preset_list()]
    assert ids[-1] == "mine" and len(ids) == 7
    assert app.preset_bytes("mine").startswith(b"\x89PNG")
    assert app.preset_file("local/x.png") and app.preset_file("x.png") is None


def test_svg_upload_draws_svg_lines(tmp_path, monkeypatch):
    """SVG 를 올리면 대상 찾기 없이 SVG 선으로 바로 준비 상태가 된다"""
    import time
    monkeypatch.setattr(app, "OUT", str(tmp_path))
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><circle cx="50" cy="50" r="40" fill="none" stroke="black"/></svg>'
    app.S["state"] = "idle"
    code, r = app.handle_upload(svg)
    assert code == 200
    t0 = time.time()
    while app.S["state"] not in ("ready", "error") and time.time() - t0 < 20:
        time.sleep(0.05)
    assert app.S["state"] == "ready" and app.S["info"]["kind"] == "vector"
