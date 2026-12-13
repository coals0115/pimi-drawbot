"""GRBL 올리기(flash_grbl): 지금 무엇이 올라가 있는지 알아보기, 필요할 때만 올리기, 올리기 실패 안내"""
import builtins
import socket
import subprocess
import threading

import pytest

import drawbot as db
import flash_grbl
import grbl
import setup_grbl


@pytest.fixture
def silent_port():
    """GRBL 이 지워진 아두이노 흉내: 포트는 열리지만 아무 말도 안 한다 (서보 각도 스케치 등)"""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    conns = []

    def accept():
        try:
            c, _ = srv.accept()
            conns.append(c)
        except OSError:
            pass
    threading.Thread(target=accept, daemon=True).start()
    yield f"socket://127.0.0.1:{srv.getsockname()[1]}"
    for c in conns:
        c.close()
    srv.close()


def test_probe_sees_servo_grbl(fake):
    p = flash_grbl.probe(fake.url())
    assert p["grbl"] and p["servo"] and p["version"].startswith("1.1")


def test_probe_sees_no_grbl(silent_port):
    p = flash_grbl.probe(silent_port, timeout=0.5)
    assert p == {"grbl": False, "version": None, "servo": False, "info": []}


class Runner:
    """subprocess.run 대신: 받은 명령을 적어 두고 정해 둔 결과를 돌려준다"""
    def __init__(self, upload_rc=0, upload_out="", has_core=True):
        self.calls, self.upload_rc, self.upload_out, self.has_core = [], upload_rc, upload_out, has_core

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        if cmd[1:3] == ["core", "list"]:
            return subprocess.CompletedProcess(cmd, 0, "arduino:avr 1.8.8" if self.has_core else "", "")
        if cmd[1] == "upload":
            return subprocess.CompletedProcess(cmd, self.upload_rc, "", self.upload_out)
        return subprocess.CompletedProcess(cmd, 0, "", "")


def probes(*results):
    it = iter(results)
    return lambda port: next(it)


SERVO = {"grbl": True, "version": "1.1h.20190825:", "servo": True, "info": []}
NONE = {"grbl": False, "version": None, "servo": False, "info": []}
PLAIN = {"grbl": True, "version": "1.1h.20190825:", "servo": False, "info": []}


def test_already_servo_grbl_does_not_upload():
    run = Runner()
    flash_grbl.ensure_grbl("/dev/x", cli="cli", run=run, probe=probes(SERVO), wait=0)
    assert run.calls == []


def test_missing_grbl_uploads_hex_then_checks():
    run = Runner()
    got = flash_grbl.ensure_grbl("/dev/cu.usbmodem1", cli="cli", run=run, probe=probes(NONE, SERVO), wait=0)
    up = [c for c in run.calls if c[1] == "upload"][0]
    assert up[up.index("-p") + 1] == "/dev/cu.usbmodem1"
    assert up[up.index("-b") + 1] == "arduino:avr:uno"
    assert up[up.index("-i") + 1] == flash_grbl.HEX
    assert got["servo"]


def test_plain_grbl_is_replaced_with_servo_build():
    run = Runner()
    flash_grbl.ensure_grbl("/dev/x", cli="cli", run=run, probe=probes(PLAIN, SERVO), wait=0)
    assert any(c[1] == "upload" for c in run.calls)


def test_installs_avr_core_when_missing():
    run = Runner(has_core=False)
    flash_grbl.ensure_grbl("/dev/x", cli="cli", run=run, probe=probes(NONE, SERVO), wait=0)
    assert ["cli", "core", "install", "arduino:avr"] in run.calls


def test_busy_port_explains_what_to_close():
    run = Runner(upload_rc=1, upload_out="avrdude: ser_open(): can't open device \"/dev/x\": Resource busy")
    with pytest.raises(flash_grbl.FlashError, match="시리얼 모니터"):
        flash_grbl.ensure_grbl("/dev/x", cli="cli", run=run, probe=probes(NONE), wait=0)


def test_upload_ok_but_still_silent_is_an_error():
    with pytest.raises(flash_grbl.FlashError, match="대답하지 않아요"):
        flash_grbl.ensure_grbl("/dev/x", cli="cli", run=Runner(), probe=probes(NONE, NONE), wait=0)


def test_hex_is_bundled_and_looks_like_intel_hex():
    with open(flash_grbl.HEX) as f:
        lines = f.read().split()
    assert lines[0].startswith(":") and lines[-1] == ":00000001FF"


def test_setup_offers_flash_when_grbl_missing(monkeypatch, fake):
    """setup_grbl.py: 붙었는데 GRBL 이 없으면 올릴지 묻고, 올린 뒤 다시 붙는다"""
    tries, flashed = [], []

    def open_grbl(port, speed=1.0):
        tries.append(port)
        if len(tries) == 1:
            raise grbl.GrblError("GRBL 이 대답하지 않아요")
        return grbl.Grbl(fake.url(), log=lambda *a: None).connect()
    monkeypatch.setattr(db, "find_port", lambda p: "/dev/cu.usbmodem1")
    monkeypatch.setattr(db, "open_grbl", open_grbl)
    monkeypatch.setattr(builtins, "input", lambda prompt="": "y")
    g = setup_grbl.open_or_flash("auto", flash=flashed.append)
    try:
        assert flashed == ["/dev/cu.usbmodem1"] and tries == ["/dev/cu.usbmodem1"] * 2 and g.connected
    finally:
        g.close()


def test_setup_declined_flash_exits(monkeypatch):
    monkeypatch.setattr(db, "find_port", lambda p: "/dev/x")
    monkeypatch.setattr(db, "open_grbl", lambda *a, **k: (_ for _ in ()).throw(grbl.GrblError("없음")))
    monkeypatch.setattr(builtins, "input", lambda prompt="": "n")
    with pytest.raises(SystemExit):
        setup_grbl.open_or_flash("auto", flash=lambda p: pytest.fail("묻고 아니라 했는데 올림"))


# ---------------- 틀린 페이지만 다시 쓰기 (12/13 「Generic CDC」 보드 실측) ----------------
MISMATCH = ("Warning: flash verification mismatch\n"
            "  device 0x66 != input 0x8f at addr 0x3baf (error)\n"
            "  device 0xeb != input 0xcf at addr 0x45af (error)\nError: flash verification mismatch\n")


def test_bad_pages_from_avrdude_output():
    assert flash_grbl.bad_pages(MISMATCH) == [0x3b80, 0x4580]
    assert flash_grbl.bad_pages("nothing") == []


def test_page_hex_round_trip(tmp_path):
    mem = flash_grbl.read_hex()
    p = tmp_path / "p.hex"
    p.write_text(flash_grbl.page_hex(mem, [0x3b80]))
    got = flash_grbl.read_hex(str(p))
    assert sorted(got) == list(range(0x3b80, 0x3c00))
    assert all(got[a] == mem.get(a, 0xFF) for a in got)


class DudeRunner(Runner):
    """arduino-cli upload 는 대조 실패, avrdude 는 페이지 다시 쓰기 → 대조 결과를 차례로"""
    def __init__(self, verify_results):
        super().__init__(upload_rc=1, upload_out=MISMATCH)
        self.verify_results = list(verify_results)

    def __call__(self, cmd, **kw):
        if cmd[1:3] == ["config", "get"]:
            self.calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "/nowhere", "")
        if cmd[0].endswith("avrdude"):
            self.calls.append(cmd)
            if cmd[-1].startswith("-Uflash:v:"):
                rc, out = self.verify_results.pop(0)
                return subprocess.CompletedProcess(cmd, rc, "", out)
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return super().__call__(cmd, **kw)


def test_upload_repairs_mismatched_pages(monkeypatch):
    monkeypatch.setattr(flash_grbl, "find_avrdude", lambda cli, run=None: ("/x/avrdude", "/x/avrdude.conf"))
    run = DudeRunner([(1, "Error: flash verification mismatch\n  device 0x1 != input 0x2 at addr 0x062f (error)"),
                      (0, "")])
    flash_grbl.upload("/dev/x", cli="arduino-cli", run=run)
    writes = [c for c in run.calls if c[0] == "/x/avrdude" and c[-1].startswith("-Uflash:w:")]
    assert len(writes) == 2 and all("-D" in c for c in writes)


def test_upload_repair_gives_up(monkeypatch):
    monkeypatch.setattr(flash_grbl, "find_avrdude", lambda cli, run=None: ("/x/avrdude", "/x/avrdude.conf"))
    run = DudeRunner([(1, MISMATCH)] * 3)
    with pytest.raises(flash_grbl.FlashError, match="USB"):
        flash_grbl.repair("/dev/x", MISMATCH, cli="arduino-cli", run=run, rounds=3)
