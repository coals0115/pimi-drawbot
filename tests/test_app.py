"""맥 시연판(app.py) 프리셋"""
import app


def test_preset_list_and_bytes():
    ids = [p["id"] for p in app.preset_list()]
    assert ids == ["bear", "cat-line", "emoji", "astronaut", "coffee", "friends"]
    assert app.preset_bytes("bear")[:8] == b"\x89PNG\r\n\x1a\n"
    assert app.preset_bytes("../machine") is None and app.preset_bytes("nope") is None
