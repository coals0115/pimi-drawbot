import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import fakegrbl  # noqa: E402
import grbl  # noqa: E402
import machine  # noqa: E402

MACHINE = {int(k[1:]): float(v) for k, v in machine.DEFAULTS["grbl"].items()}


@pytest.fixture
def cfg():
    c = machine.load(os.path.join(ROOT, "does-not-exist.json"))     # 기본값
    c["pen"]["down_delay"] = c["pen"]["up_delay"] = 0.05
    return c


@pytest.fixture
def fake():
    f = fakegrbl.FakeGrbl(MACHINE, speed=20, spindle_restore_delay=1.0)
    f.start(port=0)
    yield f
    f.close()


@pytest.fixture
def conn(fake):
    g = grbl.Grbl(fake.url(), log=lambda *a: None).connect()
    yield g
    g.close()
