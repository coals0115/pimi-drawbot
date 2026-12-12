"""
아두이노 스케치를 「컴파일+올리기 → 시리얼 읽기」 한 번에 (하드웨어 점검용, GRBL 아님).

  python sketch_run.py pin_test              # 핀 D2-D7 검사. 「RESULT:」 줄이 나오면 바로 끝
  python sketch_run.py motor_test            # X·Y·Z 모터 돌리기 시험을 올리고 몇 초 읽는다
  python sketch_run.py motor_test --read 0   # 올리기만
  python sketch_run.py --no-upload --read 10 # 올리지 않고, 지금 올라간 스케치 출력만 10초 읽는다
  python sketch_run.py path/to/my_sketch     # 다른 스케치 폴더

스케치 이름은 sketches/<이름>/<이름>.ino 를 찾는다. 포트는 자동(--grbl 로 직접 지정).
아두이노 IDE 의 시리얼 모니터가 켜져 있으면 포트를 못 여니 닫는다.
※ 이 스케치들을 올리면 GRBL 이 지워진다. 그림을 그리기 전에 `python flash_grbl.py` 로 다시 올린다.

끝 상태 코드: 0 = 정상, 1 = 올리기 실패, 2 = 출력에 --fail 패턴(기본 BAD)이 나옴, 3 = 출력이 하나도 없음
"""
import argparse
import os
import re
import subprocess
import sys
import time

import flash_grbl

HERE = os.path.dirname(os.path.abspath(__file__))
SKETCHES = os.path.join(HERE, "sketches")
FQBN = flash_grbl.FQBN
# 스케치별 기본값: (읽을 초, 끝낼 패턴)
DEFAULTS = {
    "pin_test": (5.0, r"^RESULT:"),
    "motor_test": (6.0, None),
}


def resolve_sketch(name):
    """스케치 이름이나 경로 → 스케치 폴더 경로"""
    for cand in (name, os.path.join(SKETCHES, name)):
        if os.path.isdir(cand):
            ino = os.path.join(cand, os.path.basename(os.path.normpath(cand)) + ".ino")
            if not os.path.isfile(ino):
                raise SystemExit(f"{cand} 안에 {os.path.basename(ino)} 가 없어요 (아두이노는 폴더 이름 = 파일 이름)")
            return os.path.abspath(cand)
    have = ", ".join(sorted(d for d in os.listdir(SKETCHES) if os.path.isdir(os.path.join(SKETCHES, d))))
    raise SystemExit(f"스케치를 못 찾았어요: {name}  (있는 것: {have})")


def compile_upload(sketch, port, cli=None, run=subprocess.run):
    """arduino-cli compile --upload 한 번으로 빌드와 올리기를 같이 한다. 실패하면 FlashError"""
    cli = cli or flash_grbl.find_cli()
    if not cli:
        raise flash_grbl.FlashError("arduino-cli 가 없어요. 맥: brew install arduino-cli")
    flash_grbl.ensure_core(cli, run)
    r = run([cli, "compile", "--upload", "-p", port, "-b", FQBN, sketch], capture_output=True, text=True)
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        low = out.lower()
        hint = ""
        if any(w in low for w in ("can't open device", "open port", "resource busy", "no such file")):
            hint = "\n→ 포트를 못 열었어요. 아두이노 IDE 시리얼 모니터를 닫고, USB 를 다시 꽂았으면 --grbl 없이 다시 실행하세요"
        elif "not in sync" in low or "programmer is not responding" in low:
            hint = ("\n→ 보드가 대답하지 않아요. 쉴드를 떼고 아두이노만 꽂아 다시 해 보세요"
                    " (쉴드 쪽 무언가가 리셋을 잡고 있었던 적이 있음)")
        raise flash_grbl.FlashError(f"올리기 실패:\n{out.strip()[-800:]}{hint}")


def read_serial(port, seconds, until=None, fail=r"\bBAD\b", baud=115200, out=print, open_port=None):
    """시리얼을 열고(UNO 는 이때 리셋돼 setup 부터 다시 돈다) 줄마다 경과 시간을 붙여 찍는다.
    until 패턴 줄이 나오면 바로 끝낸다. 돌려주는 값: (읽은 줄 목록, fail 패턴이 나왔나)"""
    import serial
    s = (open_port or serial.serial_for_url)(port, baudrate=baud, timeout=0.2)
    lines, failed, t0 = [], False, time.time()
    try:
        while time.time() - t0 < seconds:
            raw = s.readline()
            if not raw:
                continue
            line = raw.decode(errors="replace").rstrip("\r\n")
            lines.append(line)
            out(f"{time.time() - t0:6.2f}s  {line}")
            if fail and re.search(fail, line):
                failed = True
            if until and re.search(until, line):
                break
    finally:
        s.close()
    return lines, failed


def main(argv=None):
    import drawbot as db
    ap = argparse.ArgumentParser(description="스케치 올리고 시리얼 읽기 (하드웨어 점검용)")
    ap.add_argument("sketch", nargs="?", help="sketches/ 안의 이름(pin_test, motor_test) 또는 스케치 폴더 경로")
    ap.add_argument("--grbl", default="auto", help="포트 (auto, /dev/cu.usbmodem…, COM3)")
    ap.add_argument("--no-upload", action="store_true", help="올리지 않고 읽기만")
    ap.add_argument("--read", type=float, help="읽을 초 (0 이면 안 읽음)")
    ap.add_argument("--until", help="이 정규식 줄이 나오면 바로 끝냄")
    ap.add_argument("--fail", default=r"\bBAD\b", help="이 정규식 줄이 나오면 끝 상태 2 (기본 BAD)")
    a = ap.parse_args(argv)
    if not a.sketch and not a.no_upload:
        ap.error("스케치 이름을 주거나 --no-upload 를 쓰세요")

    name = os.path.basename(os.path.normpath(a.sketch)) if a.sketch else None
    seconds, until = DEFAULTS.get(name, (6.0, None))
    seconds = a.read if a.read is not None else seconds
    until = a.until or until

    port = db.find_port(a.grbl)
    t0 = time.time()
    if not a.no_upload:
        sketch = resolve_sketch(a.sketch)
        print(f"{name} 를 {port} 에 올립니다...")
        try:
            compile_upload(sketch, port)
        except flash_grbl.FlashError as e:
            print(e)
            return 1
        print(f"올렸어요 ({time.time() - t0:.1f}초)")
    if seconds <= 0:
        return 0
    lines, failed = read_serial(port, seconds, until=until, fail=a.fail)
    print(f"끝 ({time.time() - t0:.1f}초, {len(lines)}줄)")
    if not lines:
        print("→ 아무 출력이 없어요. 업로드가 됐는지, 보드가 리셋에 묶여 있지 않은지(쉴드를 떼고 다시) 보세요")
        return 3
    return 2 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
