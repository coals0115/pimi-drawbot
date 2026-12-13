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
    if r.returncode != 0 and "verification mismatch" in out.lower():
        # 일부 호환 보드(USB 이름 「Generic CDC」)는 USB 로 보낼 때 페이지 몇 개가 깨진다(12/13 실측:
        # 매번 다른 페이지 1-2개, 페이지 안 같은 자리). 전체를 다시 올려도 또 다른 곳이 깨지므로 틀린 페이지만 다시 쓴다
        print("몇 군데가 잘못 써졌어요. 틀린 부분만 다시 씁니다...")
        repair(port, out, cli=cli, run=run)
        print("올렸어요.")
        return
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


# ---------------- 틀린 페이지만 다시 쓰기 ----------------
PAGE = 128                                   # ATmega328P 플래시 페이지 크기(바이트)


def read_hex(path=HEX):
    """인텔 HEX 를 {주소: 바이트} 로 읽는다"""
    mem, base = {}, 0
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line.startswith(":"):
                continue
            n, a, t = int(line[1:3], 16), int(line[3:7], 16), int(line[7:9], 16)
            if t == 0:
                for i in range(n):
                    mem[base + a + i] = int(line[9 + 2 * i:11 + 2 * i], 16)
            elif t == 2:
                base = int(line[9:13], 16) * 16
            elif t == 4:
                base = int(line[9:13], 16) << 16
    return mem


def page_hex(mem, pages):
    """주어진 페이지만 담은 인텔 HEX 글. 펌웨어에 없는 바이트는 0xFF(빈 플래시)"""
    out = []
    for page in pages:
        for off in range(0, PAGE, 16):
            a = page + off
            rec = [16, (a >> 8) & 255, a & 255, 0] + [mem.get(a + i, 0xFF) for i in range(16)]
            out.append(":" + "".join(f"{x:02X}" for x in rec) + f"{(-sum(rec)) & 255:02X}")
    out.append(":00000001FF")
    return "\n".join(out) + "\n"


def bad_pages(text):
    """avrdude 대조 실패 글에서 틀린 페이지 시작 주소들. avrdude 는 틀린 곳을 앞에서 몇 개만 보여 준다"""
    import re
    return sorted({int(a, 16) & ~(PAGE - 1) for a in re.findall(r"at addr (0x[0-9a-fA-F]+)", text)})


def find_avrdude(cli, run=subprocess.run):
    """arduino-cli 가 arduino:avr 와 함께 깐 avrdude 와 설정 파일"""
    import glob
    r = run([cli, "config", "get", "directories.data"], capture_output=True, text=True)
    roots = [(r.stdout or "").strip(), os.path.expanduser("~/Library/Arduino15"),
             os.path.expandvars(r"%LOCALAPPDATA%\Arduino15"), os.path.expanduser("~/.arduino15")]
    for root in roots:
        if not root:
            continue
        for d in sorted(glob.glob(os.path.join(root, "packages", "arduino", "tools", "avrdude", "*")), reverse=True):
            exe = os.path.join(d, "bin", "avrdude.exe" if os.name == "nt" else "avrdude")
            conf = os.path.join(d, "etc", "avrdude.conf")
            if os.path.isfile(exe) and os.path.isfile(conf):
                return exe, conf
    raise FlashError("avrdude 를 못 찾았어요. `arduino-cli core install arduino:avr` 를 한 번 실행하세요")


def repair(port, first_out, cli=None, run=subprocess.run, rounds=20):
    """대조에서 틀린 페이지만 지우지 않고(-D) 다시 쓰고, 전체를 다시 대조한다. 다 맞을 때까지 되풀이"""
    import tempfile
    exe, conf = find_avrdude(cli or find_cli(), run)
    mem = read_hex()
    base = [exe, f"-C{conf}", "-q", "-patmega328p", "-carduino", f"-P{port}", "-b115200", "-D"]
    out = first_out
    with tempfile.TemporaryDirectory() as d:
        tmp = os.path.join(d, "pages.hex")
        for _ in range(rounds):
            pages = bad_pages(out)
            if not pages:
                raise FlashError(f"올리기 실패(대조):\n{out.strip()[-800:]}")
            with open(tmp, "w") as f:
                f.write(page_hex(mem, pages))
            run(base + [f"-Uflash:w:{tmp}:i"], capture_output=True, text=True)
            r = run(base + [f"-Uflash:v:{HEX}:i"], capture_output=True, text=True)
            if r.returncode == 0:
                return
            out = (r.stdout or "") + (r.stderr or "")
    raise FlashError(f"{rounds}번 다시 써도 대조가 안 맞아요. USB 선을 바꾸거나 다른 USB 포트에 꽂고 다시 실행하세요")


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
