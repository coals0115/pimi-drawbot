"""프리셋 6장: 갈래 판정과 라이선스 표기"""
import json
import os

import pytest

import drawbot as db

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRESETS = json.load(open(os.path.join(ROOT, "presets", "presets.json"), encoding="utf-8"))
EXPECT = {"bear": "character", "cat-line": "lineart", "emoji": "illustration",
          "astronaut": "photo", "coffee": "photo", "chiikawa": "character"}


def test_six_presets_with_ids():
    assert [p["id"] for p in PRESETS] == list(EXPECT)


@pytest.mark.parametrize("p", PRESETS, ids=[p["id"] for p in PRESETS])
def test_presets_kinds(p):
    img = db.load_image(os.path.join(ROOT, "presets", p["file"]))
    obj = db.detect_objects(img)[0]
    assert obj.get("kind") == EXPECT[p["id"]] == p["kind"]


def test_presets_licensed():
    lic = open(os.path.join(ROOT, "presets", "LICENSES.md"), encoding="utf-8").read()
    for p in PRESETS:
        assert p["credit"]
        assert p["file"] in lic
