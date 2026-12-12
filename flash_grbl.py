"""
아두이노에 GRBL(서보 펜 버전)을 올린다 — 아두이노 IDE 없이 명령 한 줄로.

  python flash_grbl.py                 # 포트 자동. 이미 GRBL 서보 버전이면 아무것도 안 한다
  python flash_grbl.py --grbl COM3     # 포트 직접
  python flash_grbl.py --force         # 이미 GRBL 이어도 다시 올린다
  python flash_grbl.py --check         # 올리지 않고 지금 무엇이 올라가 있는지만 본다

올리는 펌웨어는 firmware/grbl-servo-uno.hex 하나다(출처·빌드 방법은 firmware/README.md).
아두이노에 다른 스케치(서보 각도 맞추기 등)를 올렸으면 GRBL 이 지워지므로, 그리기 전에 이걸 한 번 돌린다.

올리는 도구는 arduino-cli 를 쓴다. 없으면 설치 방법을 알려 주고 멈춘다.
  맥:   brew install arduino-cli
  윈도: winget install ArduinoSA.CLI
그다음 처음 한 번 `arduino-cli core install arduino:avr` (이 스크립트가 없으면 대신 깐다)
"""
import argparse
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HEX = os.path.join(HERE, "firmware", "grbl-servo-uno.hex")
FQBN = "arduino:avr:uno"


class FlashError(RuntimeError):
    pass


# ---------------- 지금 무엇이 올라가 있나 ----------------
def probe(port, timeout=4.0):
    """포트에 붙어 GRBL 인지, 서보 펜(가변 스핀들 V)을 쓸 수 있는 빌드인지 본다.
    돌려주는 값: {"grbl": bool, "version": str|None, "servo": bool, "info": [줄...]}
    GRBL 위키 Commands: $I 는 [VER:…] 와 [OPT:…] 를 준다. OPT 의 V 가 가변 스핀들(=서보 펜 PWM)이다"""
    import grbl
    g = grbl.Grbl(port, log=lambda *a: None)
    try:
        g.connect(timeout=timeout)
    except grbl.GrblError:
        return {"grbl": False, "version": None, "servo": False, "info": []}
    try:
        g.messages = []
        g.command("$I", timeout=3.0)
        time.sleep(0.1)
        info = [m for m in g.messages if m.startswith(("[VER:", "[OPT:"))]
    except grbl.GrblError:
        info = []
    finally:
        g.close()
    ver = next((m[5:-1] for m in info if m.startswith("[VER:")), None)
    opt = next((m[5:-1] for m in info if m.startswith("[OPT:")), "")
    servo = "V" in opt.split(",")[0] if opt else False
    return {"grbl": True, "version": ver, "servo": servo, "info": info}


# ---------------- 올리기 ----------------
def find_cli():
    cli = shutil.which("arduino-cli")
    if cli:
        return cli
    # 아두이노 IDE 2 는 arduino-cli 를 안에 품고 있다
    for c in ("/Applications/Arduino IDE.app/Contents/Resources/app/lib/backend/resources/arduino-cli",
              os.path.expandvars(r"%LOCALAPPDATA%\Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"),
              os.path.expandvars(r"%ProgramFiles%\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe")):
        if os.path.isfile(c):
            return c
    return None


def ensure_core(cli, run=subprocess.run):
    r = run([cli, "core", "list"], capture_output=True, text=True)
    if "arduino:avr" in (r.stdout or ""):
        return
    print("아두이노 UNO 용 도구(arduino:avr)를 처음 한 번 내려받습니다 (1-2분)...")
    run([cli, "core", "update-index"], check=False)
    r = run([cli, "core", "install", "arduino:avr"])
    if r.returncode != 0:
        raise FlashError("arduino:avr 설치 실패. 인터넷 연결을 확인하고 다시 실행하세요")


def upload(port, cli=None, run=subprocess.run):
    if not os.path.isfile(HEX):
        raise FlashError(f"펌웨어 파일이 없어요: {HEX}")
    cli = cli or find_cli()
    if not cli:
        raise FlashError("arduino-cli 가 없어요. 맥: brew install arduino-cli / 윈도: winget install ArduinoSA.CLI"
                         " (아두이노 IDE 2 가 깔려 있으면 그 안의 것을 자동으로 씁니다)")
    ensure_core(cli, run)
    print(f"GRBL 서보 버전을 {port} 에 올립니다 (10-20초)...")
    r = run([cli, "upload", "-p", port, "-b", FQBN, "-i", HEX, "--verify"], capture_output=True, text=True)
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        hint = ""
        low = out.lower()
        if any(w in low for w in ("can't open device", "open port", "resource busy", "access is denied")):
            hint = ("\n→ 포트를 못 열었어요. 아두이노 IDE(시리얼 모니터)·app.py·setup_grbl.py 가 켜져 있으면 닫으세요."
                    " USB 를 다시 꽂으면 포트 이름이 바뀔 수 있으니 --grbl 없이(자동) 다시 실행하세요")
        elif "not in sync" in low or "programmer is not responding" in low:
            hint = "\n→ 보드가 대답하지 않아요. USB 를 다시 꽂고, 보드가 UNO 가 맞는지 확인하세요"
        raise FlashError(f"올리기 실패:\n{out.strip()[-800:]}{hint}")
    print("올렸어요.")


# ---------------- 한 번에 ----------------
def ensure_grbl(port, force=False, cli=None, run=subprocess.run, probe=probe, wait=2.0):
    """GRBL 서보 버전이 아니면 올리고, 올린 뒤 다시 붙어 확인한다. 확인한 probe 결과를 돌려준다"""
    before = probe(port)
    if before["grbl"] and before["servo"] and not force:
        print(f"이미 GRBL 서보 버전이에요 ({before['version']}). 올릴 필요 없어요.")
        return before
    if before["grbl"] and not before["servo"]:
        print(f"GRBL({before['version']}) 이 있지만 서보 펜(가변 스핀들) 빌드가 아니에요. 서보 버전으로 바꿉니다.")
    elif not before["grbl"]:
        print("GRBL 이 대답하지 않아요 (다른 스케치가 올라가 있거나 비어 있음). GRBL 서보 버전을 올립니다.")
    upload(port, cli=cli, run=run)
    time.sleep(wait)                         # 올린 뒤 보드가 다시 켜질 시간
    after = probe(port)
    if not after["grbl"]:
        raise FlashError("올렸는데 GRBL 이 대답하지 않아요. USB 를 다시 꽂고 `python flash_grbl.py --check` 로 보세요")
    if not after["servo"]:
        raise FlashError(f"올린 GRBL 이 서보 펜 빌드로 안 보여요: {after['info']}")
    print(f"확인: {after['version']} (서보 펜 지원). 이제 `python setup_grbl.py` 로 설정하세요.")
    print("  ※ 새로 올린 GRBL 은 설정($$)이 기본값으로 돌아가 있어요. setup_grbl.py 2번(권장 설정)부터 다시 넣습니다.")
    return after


def main(argv=None):
    import drawbot as db
    ap = argparse.ArgumentParser(description="아두이노에 GRBL 서보 버전 올리기")
    ap.add_argument("--grbl", default="auto", help="포트 (auto, COM3, /dev/cu.usbmodem…)")
    ap.add_argument("--force", action="store_true", help="이미 GRBL 이어도 다시 올린다")
    ap.add_argument("--check", action="store_true", help="올리지 않고 지금 상태만 본다")
    a = ap.parse_args(argv)
    port = db.find_port(a.grbl)
    try:
        if a.check:
            p = probe(port)
            if p["grbl"]:
                print(f"GRBL {p['version']} / 서보 펜 {'지원' if p['servo'] else '안 됨 → python flash_grbl.py'}")
            else:
                print("GRBL 이 아니에요 → python flash_grbl.py 로 올리세요")
            return 0 if p["grbl"] and p["servo"] else 1
        ensure_grbl(port, force=a.force)
        return 0
    except FlashError as e:
        print(e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
