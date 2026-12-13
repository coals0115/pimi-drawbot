"""가짜 GRBL 로 연결·그리기·멈춤·재개·취소를 시험한다"""
import math
import time

import pytest

import fakegrbl
import grbl
import machine
import motion


def square(cfg, x=20, y=20, size=40, times=1):
    lines = ["G21", "G90"] + machine.pen_up_lines(cfg)
    for k in range(times):
        o = k * 2
        lines.append(f"G0 X{x + o} Y{y + o}")
        lines += machine.pen_down_lines(cfg)
        for px, py in [(x + size, y), (x + size, y + size), (x, y + size), (x, y)]:
            lines.append(f"G1 X{px + o} Y{py + o} F{cfg['speed']['draw']}")
        lines += machine.pen_up_lines(cfg)
    lines.append("G0 X0 Y0")
    return lines


def test_banner_and_settings(conn):
    s = conn.read_settings()
    assert s[100] == 5 and s[110] == 5000
    assert conn.status["state"] == "Idle"


def test_draws_square_and_traces(conn, fake, cfg):
    job = grbl.Job(conn, square(cfg), cfg).start()
    assert job.wait(30) == "done"
    assert job.progress == 100
    assert len(fake.strokes) == 1
    xs = [p[0] for p in fake.strokes[0]]
    ys = [p[1] for p in fake.strokes[0]]
    assert min(xs) == pytest.approx(20, abs=0.1) and max(xs) == pytest.approx(60, abs=0.1)
    assert min(ys) == pytest.approx(20, abs=0.1) and max(ys) == pytest.approx(60, abs=0.1)
    assert fake.max_planner > 1          # 대기열이 실제로 찼다 (ok 가 실행 완료를 뜻하지 않음)


def test_s90_does_not_lower_pen_with_default_s30(conn, fake, cfg):
    """원래 코드의 M3 S90 은 $30=1000 에서 펜이 안 내려간다 (vankesteren/grbl-servo 식)"""
    cfg["pen"]["down_s"] = 90
    job = grbl.Job(conn, square(cfg), cfg).start()
    assert job.wait(30) == "done"
    assert fake.strokes == []


def test_z_pen_firmware(cfg):
    f = fakegrbl.FakeGrbl({**{int(k[1:]): float(v) for k, v in machine.DEFAULTS["grbl"].items()}},
                          speed=20, pen="z")
    f.start(port=0)
    try:
        g = grbl.Grbl(f.url(), log=lambda *a: None).connect()
        cfg["pen"]["mode"] = "z"
        job = grbl.Job(g, square(cfg), cfg).start()
        assert job.wait(30) == "done"
        # Z 펜은 켤 때 Z=0(내려간 자리)이라 처음 한 점이 찍힌다. 실제 선은 하나
        assert len([s for s in f.strokes if len(s) > 1]) == 1
        g.close()
    finally:
        f.close()


def test_progress_follows_pen_not_acks(conn, fake, cfg):
    lines = square(cfg, size=150, times=3)
    job = grbl.Job(conn, lines, cfg).start()
    seen = []
    t0 = time.time()
    while job.state == "running" and time.time() - t0 < 30:
        seen.append((job.progress, job.acked / len(lines) * 100))
        time.sleep(0.05)
    assert job.wait(30) == "done"
    mid = [p for p in seen if 5 < p[0] < 95]
    assert mid, "진행률이 중간값을 거쳐야 함"
    # ok 기준 비율은 실제 펜 위치보다 앞서 간다
    assert any(a > p + 5 for p, a in mid)
    assert all(b[0] >= a[0] - 0.01 for a, b in zip(seen, seen[1:])), "진행률은 뒤로 가지 않음"


def test_estimate_close_to_fake_time(conn, cfg):
    lines = square(cfg, size=150, times=2)
    sp = cfg["speed"]
    est = motion.estimate(lines, accel=sp["accel"], jd=sp["junction_deviation"], max_rate=sp["travel"])[-1]
    job = grbl.Job(conn, lines, cfg)
    job.g.fake_speed = 20
    t0 = time.time()
    job.start()
    assert job.wait(30) == "done"
    real = (time.time() - t0) * 20
    assert real == pytest.approx(est, rel=0.25)


def test_pause_resume_lifts_pen(conn, fake, cfg):
    job = grbl.Job(conn, square(cfg, size=150, times=2), cfg).start()
    time.sleep(0.4)
    assert job.pause()
    assert conn.wait_state(lambda s: s == "Hold:0", 5)
    time.sleep(0.3)
    pos1 = list(conn.status["wpos"])
    assert not fake.pen_down(), "멈춤 동안 펜을 든다 (0x9E)"
    time.sleep(0.5)
    assert conn.status["wpos"] == pos1, "멈춘 동안 움직이지 않음"
    assert job.resume()
    assert job.wait(60) == "done"
    assert any("Restoring spindle" in m for m in conn.messages)


def test_cancel_lifts_pen_returns_home_without_alarm(conn, fake, cfg):
    job = grbl.Job(conn, square(cfg, size=150, times=3), cfg).start()
    time.sleep(0.5)
    assert job.cancel()
    assert job.wait(60) == "cancelled"
    assert fake.alarm_history == [], "다 선 뒤 리셋하면 경보가 안 난다"
    assert not fake.pen_down()
    assert math.dist(conn.status["wpos"][:2], (0, 0)) < 0.01
    # 취소 뒤 다시 그릴 수 있다
    job2 = grbl.Job(conn, square(cfg), cfg).start()
    assert job2.wait(30) == "done"


def test_pause_at_stroke_end_lifts_pen_any_firmware(conn, fake, cfg):
    job = grbl.Job(conn, square(cfg, size=150, times=3), cfg).start()
    time.sleep(0.3)
    assert job.pause(at_stroke_end=True)
    t0 = time.time()
    while job.pen_lifted is not True and time.time() - t0 < 20:
        time.sleep(0.05)
    assert job.pen_lifted is True
    assert not fake.pen_down() and fake.state == "Idle"
    pos = list(conn.status["wpos"])
    time.sleep(0.5)
    assert conn.status["wpos"] == pos
    n_strokes = len(fake.strokes)
    assert job.resume()
    assert job.wait(60) == "done"
    assert len(fake.strokes) == 3 and n_strokes < 3     # 멈춘 뒤 남은 네모를 이어서 다 그림


def test_pause_detects_firmware_without_pen_lift(cfg):
    f = fakegrbl.FakeGrbl({int(k[1:]): float(v) for k, v in machine.DEFAULTS["grbl"].items()},
                          speed=20, spindle_stop_override=False)
    f.start(port=0)
    try:
        g = grbl.Grbl(f.url(), log=lambda *a: None).connect()
        job = grbl.Job(g, square(cfg, size=150, times=2), cfg).start()
        time.sleep(0.4)
        job.pause()
        t0 = time.time()
        while job.pen_lifted is None and time.time() - t0 < 10:
            time.sleep(0.05)
        assert job.pen_lifted is False and f.pen_down()
        job.resume()
        assert job.wait(60) == "done"
        g.close()
    finally:
        f.close()


def test_error_mid_job_stops_lifts_pen_and_goes_home(conn, fake, cfg):
    lines = square(cfg, size=150)
    lines.insert(len(lines) - 4, "G1 X50 Y50 Q9")      # 펌웨어가 모르는 줄 → error:20
    job = grbl.Job(conn, lines, cfg).start()
    assert job.wait(60) == "error"
    assert "error:20" in job.error
    assert not fake.pen_down() and fake.alarm is None
    assert math.dist(conn.status["wpos"][:2], (0, 0)) < 0.01


def test_learn_time_saves_factor_for_real_machine_only(cfg, tmp_path, monkeypatch):
    import drawbot as db
    monkeypatch.setattr(machine, "PATH", str(tmp_path / "m.json"))

    class J:
        measured_factor, total = 1.3, 120

    class Real:
        fake = None

    class Fake:
        fake = object()

    assert db.learn_time(J, Fake, cfg) is None
    assert db.learn_time(J, Real, cfg) == 1.3
    assert machine.load()["speed"]["time_factor"] == 1.3
    J.measured_factor = 1.1
    assert db.learn_time(J, Real, cfg) == 1.2                # 지난 값과 반반


def test_grbl_reset_mid_job_becomes_error_not_hang(conn, fake, cfg):
    """검토 1: 그리는 중 GRBL 이 리셋되면 ok 가 영영 안 온다 → 멈춰 있지 말고 오류로"""
    job = grbl.Job(conn, square(cfg, size=150, times=3), cfg).start()
    time.sleep(0.5)
    with fake.lock:
        fake.soft_reset()                   # 전원 깜빡임 흉내
    assert job.wait(30) == "error"
    assert "리셋" in job.error or "경보" in job.error
    assert not fake.pen_down()


def test_disconnect_after_all_sent_ends_job(cfg):
    """검토 4: 마지막 줄까지 보낸 뒤 USB 가 빠지면 끝나지 않던 것"""
    f = fakegrbl.FakeGrbl({int(k[1:]): float(v) for k, v in machine.DEFAULTS["grbl"].items()}, speed=2)
    f.start(port=0)
    g = grbl.Grbl(f.url(), log=lambda *a: None).connect()
    job = grbl.Job(g, square(cfg, size=40), cfg).start()
    t0 = time.time()
    while job.acked < len(job.lines) - 1 and time.time() - t0 < 30:
        time.sleep(0.05)
    f.close()                               # 다 보낸 뒤 끊김
    assert job.wait(30) == "error"
    g.close()


def test_cancel_during_pen_dwell_no_alarm(conn, fake, cfg):
    """검토 2: 펜 기다림(G4) 중 Idle 이 보일 때 취소해도 움직이는 중 리셋(ALARM:3)이 나지 않아야 함"""
    cfg["pen"]["down_delay"] = cfg["pen"]["up_delay"] = 0.6        # 가짜 20배속에서도 Idle 이 보이게 길게
    for delay in (0.25, 0.45, 0.65, 0.85):
        job = grbl.Job(conn, square(cfg, size=10, times=20), cfg).start()
        time.sleep(delay)
        assert job.cancel()
        assert job.wait(60) == "cancelled", job.error
        assert fake.alarm_history == []


def test_stop_ignores_stale_idle_status(conn, fake, cfg):
    """검토 2 를 그대로 만든다: 손에 든 상태는 Idle(묵은 값)인데 기계는 이미 움직이는 중.
    예전 코드는 이 Idle 을 믿고 바로 리셋해 ALARM:3 이 났다"""
    conn.command("G1 X150 Y150 F3000")
    time.sleep(0.15)
    assert fake.state == "Run"
    st = dict(conn.status, state="Idle")
    conn.status = st                         # 0.2초 전 펜 기다림 때 받은 Idle 이 남아 있는 상황
    job = grbl.Job(conn, ["G0 X0 Y0"], cfg)
    job._stop_and_home()
    assert fake.alarm_history == []


def test_pause_resume_pause_keeps_pen_up(conn, fake, cfg):
    """검토 10: 멈춤 → 재개 → 멈춤을 빨리 누르면 0x9E 가 두 번 가서 펜이 다시 내려오던 것"""
    job = grbl.Job(conn, square(cfg, size=150, times=3), cfg).start()
    time.sleep(0.4)
    job.pause()
    time.sleep(0.02)
    job.resume()
    time.sleep(0.02)
    job.pause()
    t0 = time.time()
    while job.pen_lifted is None and time.time() - t0 < 10:
        time.sleep(0.05)
    time.sleep(0.5)
    assert job.pen_lifted is True and not fake.pen_down()
    job.resume()
    assert job.wait(60) == "done"


def test_reset_while_moving_raises_alarm(conn, fake, cfg):
    """위키: 움직이는 중 리셋하면 ALARM:3. 가짜도 그대로 흉내 내는지"""
    conn.command("G1 X150 Y150 F3000")
    time.sleep(0.1)
    conn.realtime(b"\x18")
    time.sleep(0.3)
    assert fake.alarm == 3
    assert conn.alarm == "ALARM:3"
    with pytest.raises(grbl.GrblError):
        conn.command("G0 X0 Y0")
    conn.unlock()
    conn.command("G0 X0 Y0")


def test_recovers_when_line_bytes_dropped(conn, fake, cfg):
    """12-13 호환 보드에서 그리다 멈춤: 줄 끝(\\n)이 USB 에서 빠지면 기계는 줄 끝을 기다리고 ok 가 안 온다.
    멈춤을 알아채 $G 를 보내면 반쯤 받은 줄은 오류로 버려지고, 원래 줄을 다시 보내 끝까지 그린다"""
    lines = square(cfg)
    target = next(i for i, ln in enumerate(lines) if ln.startswith("G1"))
    real_write, dropped = conn.ser.write, []

    def flaky(b):
        if not dropped and b == (lines[target] + "\n").encode():
            dropped.append(b)
            return real_write(b[:-1])            # 줄 끝만 빠뜨림
        return real_write(b)
    conn.ser.write = flaky
    job = grbl.Job(conn, lines, cfg).start()
    assert job.wait(40) == "done"
    assert dropped and len(fake.strokes) == 1
    xs = [p[0] for p in fake.strokes[0]]
    assert max(xs) == pytest.approx(60, abs=0.1)   # 버려진 줄도 다시 보내 모양이 그대로


def test_recovers_when_ok_lost(conn, fake, cfg):
    """기계는 실행했는데 ok 만 사라진 경우: $G 의 ok 를 받고 그대로 이어 간다"""
    lines = square(cfg)
    target = next(i for i, ln in enumerate(lines) if ln.startswith("G1"))
    real_handle, state = conn._handle, {"sent": False, "eaten": False}
    real_write = conn.ser.write

    def watch_write(b):
        if b == (lines[target] + "\n").encode():
            state["sent"] = True
        return real_write(b)

    def lossy(line):
        if state["sent"] and not state["eaten"] and line == "ok":
            state["eaten"] = True                   # 그 줄의 ok 하나를 먹는다
            return
        real_handle(line)
    conn.ser.write, conn._handle = watch_write, lossy
    job = grbl.Job(conn, lines, cfg).start()
    assert job.wait(40) == "done"
    assert state["eaten"] and len(fake.strokes) == 1


def test_garbled_ok_counts_as_ok():
    """12-13 실측: 서보·모터 잡음으로 ok 뒤 글자가 깨져 「oS5」「okMH<Run|…>」로 온다. o 로 시작하면 ok 로 받는다"""
    g = grbl.Grbl("loop://")
    for raw in ["oS5", "o\xab", "okMH<Run|MPos:16.800,20.000,0.000|FS:2400,0>"]:
        g._handle(raw)
    assert [g.acks.get_nowait() for _ in range(3)] == ["ok"] * 3
    assert g.status["state"] == "Run" and g.status["mpos"][:2] == [16.8, 20.0]   # 뒤에 붙은 상태 줄도 살린다
    g._handle("kMC<Idle|MPos:0.000,0.000,0.000>")     # k 로 시작하는 조각은 ok 로 세지 않는다(앞의 o 조각과 겹칠 수 있다)
    assert g.acks.empty()


def test_dwell_seconds_skips_stall_check():
    assert grbl._dwell_seconds("G4 P0.15") == 0.15
    assert grbl._dwell_seconds("G04 P2") == 2.0
    assert grbl._dwell_seconds("G1 X4 Y0 F2400") == 0.0
