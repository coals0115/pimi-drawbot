"""설정 도우미를 공장 기본값 가짜 GRBL 에 대고 입력을 흉내 내 끝까지 돌려 본다"""
import builtins

import pytest

import fakegrbl
import grbl
import machine
import setup_grbl


@pytest.fixture
def factory(tmp_path, monkeypatch):
    monkeypatch.setattr(machine, "PATH", str(tmp_path / "machine.json"))
    f = fakegrbl.FakeGrbl(speed=50, spindle_restore_delay=0.1)
    f.start(port=0)
    g = grbl.Grbl(f.url(), log=lambda *a: None).connect()
    yield f, g, machine.load()
    g.close()
    f.close()


def feed(monkeypatch, answers):
    it = iter(answers)
    monkeypatch.setattr(builtins, "input", lambda prompt="": next(it))


def test_recommended_settings_written(factory, monkeypatch):
    f, g, cfg = factory
    feed(monkeypatch, ["y"])
    setup_grbl.Setup(g, cfg).recommended()
    assert f.settings[100] == 80 and f.settings[110] == 5000 and f.settings[120] == 500


def test_pen_servo_finds_value_and_saves(factory, monkeypatch):
    f, g, cfg = factory
    # 방식 servo → 90 시험(안 닿음, 실제로 펜이 안 내려감) → 400 시험(닿음) → M5 충분 → 기다림 0.2
    feed(monkeypatch, ["servo", "90", "n", "400", "y", "y", "0.2"])
    setup_grbl.Setup(g, cfg).pen()
    saved = machine.load()
    assert saved["pen"]["down_s"] == 400 and saved["pen"]["down_delay"] == 0.2


def test_direction_flip_writes_mask(factory, monkeypatch):
    f, g, cfg = factory
    feed(monkeypatch, ["y", "n"])            # X 는 맞고 Y 가 반대
    setup_grbl.Setup(g, cfg).direction()
    assert f.settings[3] == 2


def test_distance_calibration(factory, monkeypatch):
    f, g, cfg = factory
    f.settings[110] = f.settings[111] = 5000
    f.settings[120] = f.settings[121] = 500
    feed(monkeypatch, ["y", "98", "y", "n"])  # X 를 재니 98mm → 고침, Y 는 건너뜀
    setup_grbl.Setup(g, cfg).distance()
    assert f.settings[100] == pytest.approx(250 * 100 / 98, rel=1e-3)


def test_test_draw_box(factory, monkeypatch):
    f, g, cfg = factory
    for k, v in ((100, 80), (110, 5000), (111, 5000), (120, 500), (121, 500)):
        f.settings[k] = v
    feed(monkeypatch, ["y"])
    setup_grbl.Setup(g, cfg).test_draw()
    drawn = [s for s in f.strokes if len(s) > 1]
    assert len(drawn) == 2                       # 네모, 대각선
    xs = [p[0] for p in drawn[0] + drawn[1]]
    assert min(xs) == pytest.approx(15, abs=0.2) and max(xs) == pytest.approx(195, abs=0.2)


def test_origin_jog_and_set(factory, monkeypatch):
    f, g, cfg = factory
    f.settings[110] = f.settings[111] = 5000
    f.settings[120] = f.settings[121] = 500
    feed(monkeypatch, ["dd", "1", "w", ""])   # 오른쪽 10mm 두 번, 1mm 걸음, 위로 1mm, 여기를 원점
    setup_grbl.Setup(g, cfg).origin()
    assert f.mpos[0] == pytest.approx(20) and f.mpos[1] == pytest.approx(1)
    assert f.wco[:2] == pytest.approx([20, 1])
    g.wait_status(1.0)
    g.wait_status(1.0)
    assert g.status["wpos"][:2] == pytest.approx([0, 0], abs=1e-3)


def press_feed(monkeypatch, f, answers):
    """「누른 채 엔터」에는 스위치를 누르고, 「손을 떼고」에는 뗀다 (가짜 GRBL 의 Pn 표시)"""
    it = iter(answers)

    def fake_input(prompt=""):
        for ax in ("X", "Y"):
            if f"{ax} 스위치를 손으로 누른 채" in prompt:
                f.pins.add(ax)
                return ""
            if f"{ax} 스위치에서 손을 떼고" in prompt:
                f.pins.discard(ax)
                return ""
        return next(it)
    monkeypatch.setattr(builtins, "input", fake_input)


def test_limits_turns_on_homing_and_homes(factory, monkeypatch):
    f, g, cfg = factory
    # 단 쪽: 기본값(왼쪽·몸 쪽) 그대로 → 지금 원점 찾기 y
    press_feed(monkeypatch, f, ["", "", "y"])
    setup_grbl.Setup(g, cfg).limits()
    assert f.settings[22] == 1 and f.settings[23] == 3      # 왼쪽(X 뒤집기 1) + 몸 쪽(Y 뒤집기 2)
    saved = machine.load()
    assert saved["homing"]["enabled"] and saved["grbl"]["$22"] == 1
    # − 쪽에서 찾았으니 기계 위치는 -(최대 거리) + 떨어지는 거리 (grbl limits.c)
    assert f.mpos[0] == pytest.approx(-400 + 2) and f.mpos[1] == pytest.approx(-450 + 2)
    assert f.state == "Idle" and g.alarm is None


def test_limits_reports_unwired_switch(factory, monkeypatch, capsys):
    f, g, cfg = factory
    # Y 스위치 선이 빠진 흉내: 눌러도 Pn 에 Y 가 안 뜬다 → 「그래도 켤까요?」 n
    it = iter(["n"])

    def fake_input(prompt=""):
        if "X 스위치를 손으로 누른 채" in prompt:
            f.pins.add("X")
            return ""
        if "X 스위치에서 손을 떼고" in prompt:
            f.pins.discard("X")
            return ""
        if "Y 스위치" in prompt:
            return ""
        return next(it)
    monkeypatch.setattr(builtins, "input", fake_input)
    setup_grbl.Setup(g, cfg).limits()
    out = capsys.readouterr().out
    assert "X: 눌림이 잘 보여요" in out and "Y: 눌러도 안 보여요" in out
    assert f.settings[22] == 0                                # 켜지 않았다


def test_power_on_lock_then_home(tmp_path, monkeypatch):
    """원점 찾기를 켠 기계는 켤 때 잠기고, home_machine 이 펜을 들고 $H 로 푼다. 스위치 선이 빠지면 ALARM:9"""
    import drawbot as db
    monkeypatch.setattr(machine, "PATH", str(tmp_path / "machine.json"))
    cfg = machine.load()
    cfg["homing"]["enabled"] = True
    f = fakegrbl.FakeGrbl({22: 1, 23: 3, 27: 2, 130: 400, 131: 450}, speed=50, spindle_restore_delay=0.1)
    f.start(port=0)
    g = grbl.Grbl(f.url(), log=lambda *a: None).connect()
    try:
        g.wait_status(1.0)
        assert g.status["state"] == "Alarm"
        db.home_machine(g, cfg)
        assert f.state == "Idle" and f.mpos[0] == pytest.approx(-398)
        assert "M5" in f.lines_received                       # 펜부터 들었다
        f.wired = {"X"}
        with pytest.raises(grbl.GrblError, match="ALARM:9"):
            g.home()
    finally:
        g.close()
        f.close()
