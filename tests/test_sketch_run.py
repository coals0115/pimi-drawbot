"""스케치 올리고 읽기(sketch_run): 스케치 찾기, 올리기 명령과 실패 안내, 시리얼 읽기(끝 패턴·BAD 감지)"""
import subprocess

import pytest

import flash_grbl
import sketch_run


def test_resolve_bundled_sketches():
    for name in ("pin_test", "motor_test"):
        path = sketch_run.resolve_sketch(name)
        assert path.endswith(name)


def test_resolve_unknown_lists_choices():
    with pytest.raises(SystemExit) as e:
        sketch_run.resolve_sketch("nope")
    assert "pin_test" in str(e.value)


class Run:
    def __init__(self, rc=0, out=""):
        self.calls, self.rc, self.out = [], rc, out

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        if cmd[1:3] == ["core", "list"]:
            return subprocess.CompletedProcess(cmd, 0, "arduino:avr 1.8.6", "")
        return subprocess.CompletedProcess(cmd, self.rc, "", self.out)


def test_compile_upload_is_one_command():
    run = Run()
    sketch_run.compile_upload("/s/pin_test", "/dev/cu.usbmodem1", cli="cli", run=run)
    assert run.calls[-1] == ["cli", "compile", "--upload", "-p", "/dev/cu.usbmodem1", "-b", "arduino:avr:uno", "/s/pin_test"]


@pytest.mark.parametrize("out,word", [
    ("avrdude: stk500_recv(): programmer is not responding\nnot in sync: resp=0x00", "쉴드를 떼고"),
    ("cannot open port /dev/cu.usbmodem1: No such file or directory", "시리얼 모니터"),
])
def test_compile_upload_failure_hints(out, word):
    with pytest.raises(flash_grbl.FlashError) as e:
        sketch_run.compile_upload("/s/x", "/dev/x", cli="cli", run=Run(rc=1, out=out))
    assert word in str(e.value)


class FakePort:
    def __init__(self, lines):
        self.lines = [l.encode() + b"\r\n" for l in lines]
        self.closed = False

    def readline(self):
        return self.lines.pop(0) if self.lines else b""

    def close(self):
        self.closed = True


def test_read_stops_at_until_and_flags_bad():
    port = FakePort(["PIN SELF-TEST", "Y_DIR D6: HIGH->0 LOW->0  BAD", "RESULT: SOME BAD", "STEP HIGH (5V)"])
    got = []
    lines, failed = sketch_run.read_serial("x", 5, until=r"^RESULT:", out=got.append,
                                           open_port=lambda *a, **k: port)
    assert lines[-1] == "RESULT: SOME BAD" and len(lines) == 3
    assert failed and port.closed


def test_read_all_ok():
    port = FakePort(["X_STEP D2: HIGH->1 LOW->0  OK", "RESULT: ALL OK"])
    lines, failed = sketch_run.read_serial("x", 5, until=r"^RESULT:", out=lambda s: None,
                                           open_port=lambda *a, **k: port)
    assert not failed and lines[-1] == "RESULT: ALL OK"
