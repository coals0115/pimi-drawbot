"""
GRBL 처음 설정 도우미 — 조립한 날 이것 하나로 기계를 맞춘다.

  python setup_grbl.py                 # 아두이노 포트 자동으로 찾기
  python setup_grbl.py --grbl COM3     # 포트 직접
  python setup_grbl.py --grbl fake     # 가짜 GRBL 로 연습

메뉴 순서대로 하면 된다.
  1. 상태·설정 보기        $$ 로 지금 설정을 읽는다
  2. 권장 설정 넣기        스텝/mm·최대 속도·가속·레이저 모드 끔 ($100 $101 $110 $111 $120 $121 $32 $30)
  3. 펜 맞추기             올림·내림 값을 바꿔 가며 시험하고 machine.json 에 저장
  4. 축 방향 확인          +X·+Y 로 조금 움직여 보고, 반대로 가면 $3(방향 뒤집기)를 고친다
  5. 거리 보정             100mm 움직여 자로 잰 값으로 $100·$101 을 고친다
  6. 리밋 스위치·원점 찾기 스위치가 눌리는지 확인하고 $H(원점 찾기)를 켠다. 켜면 전원을 켤 때마다 같은 자리에서 시작
  7. 종이 원점 맞추기      키로 펜을 종이 왼쪽 아래 모서리에 옮기고 그 자리를 원점(0,0)으로 저장
  8. 시험 그리기           종이 여백에 네모와 대각선을 그려 크기·방향을 확인하고, 걸린 시간을 잰다
  9. 종이 범위 맞추기      키로 펜을 종이 네 모서리(왼쪽 위부터 시계 방향)에 대면, 왼쪽 아래를 원점으로 저장하고
                           기계가 보고한 거리와 A4(210×297) 차이로 $100·$101 을 고친다 (5번을 자 없이)

설정 값의 뜻은 GRBL v1.1 위키(Configuration)를 따른다.
"""
import argparse
import time

import numpy as np

import drawbot as db
import machine


def ask(prompt, default=None):
    s = input(f"{prompt}{f' [{default}]' if default is not None else ''}: ").strip()
    return s if s else ("" if default is None else str(default))


def yes(prompt, default="y"):
    return ask(prompt + " (y/n)", default).lower().startswith("y")


class Setup:
    def __init__(self, g, cfg):
        self.g, self.cfg = g, cfg

    # ---------------- 1 ----------------
    def show(self):
        g = self.g
        st = g.status
        print(f"\n상태 {st['state']}, 위치(작업 좌표) {st.get('wpos')}")
        if g.alarm or st["state"] == "Alarm":
            if self.cfg["homing"]["enabled"]:
                print(f"잠겨 있습니다 ({g.alarm or '켤 때 원점 찾기 대기'}). 원점을 찾으면 풀려요 (펜 들고 $H).")
                if yes("지금 원점을 찾을까요? 펜 아래를 비워 두세요"):
                    db.home_machine(g, self.cfg)
            else:
                print(f"경보 상태입니다 ({g.alarm}). 원점 찾기를 안 쓰니 $X 로 풀어도 됩니다.")
                if yes("지금 풀까요?"):
                    g.unlock()
        s = g.read_settings()
        names = {100: "X 스텝/mm", 101: "Y 스텝/mm", 110: "X 최대 속도 mm/min", 111: "Y 최대 속도 mm/min",
                 120: "X 가속 mm/s²", 121: "Y 가속 mm/s²", 30: "최대 S (서보 펜)", 31: "최소 S",
                 32: "레이저 모드 (서보 펜은 0)", 3: "방향 뒤집기 (1=X, 2=Y, 3=둘 다)", 10: "상태 보고 방식",
                 5: "리밋 핀 뒤집기", 22: "원점 찾기 (1=켬)", 23: "원점 찾는 방향 뒤집기 (1=X, 2=Y)"}
        for k in sorted(names):
            if k in s:
                print(f"  ${k:<4}= {s[k]:<10g} {names[k]}")
        return s

    # ---------------- 2 ----------------
    def recommended(self):
        s = self.g.read_settings()
        want = {int(k[1:]): float(v) for k, v in self.cfg["grbl"].items()}
        diff = {k: v for k, v in want.items() if k in s and abs(s[k] - v) > 1e-6}
        if not diff:
            print("이미 권장 설정과 같아요.")
            return
        print("바꿀 설정 (지금 → 권장):")
        for k, v in sorted(diff.items()):
            print(f"  ${k}: {s[k]:g} → {v:g}")
        if 30 in diff:
            print("  ※ $30 을 바꾸면 펜 내림 S 값의 뜻도 바뀝니다. 바꾼 뒤 3번(펜 맞추기)을 꼭 다시 하세요.")
        if yes("넣을까요?"):
            for k, v in sorted(diff.items()):
                self.g.command(f"${k}={v:g}")
                time.sleep(0.05)                  # 위키: EEPROM 쓰는 동안 잠깐 멈춘다
            print("넣었어요. 스텝/mm($100·$101)는 리셋 뒤 적용될 수 있어요.")

    # ---------------- 3 ----------------
    def pen(self):
        p = self.cfg["pen"]
        print(f"\n지금 펜 방식: {p['mode']}  (servo = M3 S값으로 내림 / z = Z 좌표로 내림)")
        mode = ask("펜 방식 (servo/z)", p["mode"])
        if mode not in ("servo", "z"):
            print("servo 나 z 로 적어 주세요.")
            return
        p["mode"] = mode
        g = self.g
        if mode == "servo":
            s = g.read_settings()
            s30, s31 = s.get(30, 1000), s.get(31, 0)
            print(f"$30(최대 S) = {s30:g}, $31(최소 S) = {s31:g}")
            print("  grbl-servo 계열은 S 를 펄스로 바꿀 때 $30-$31 범위를 10칸으로 나눕니다."
                  f" S 가 {(s30 - s31) / 10:g} 보다 작으면 M5(펜 올림)와 같아 안 내려갈 수 있어요.")
            while True:
                g.command("M5")
                print("펜 올림(M5) 상태입니다.")
                v = ask("내림 S 값을 넣어 시험 (엔터 = 지금 값, q = 끝)", p["down_s"])
                if v == "q":
                    break
                try:
                    val = float(v)
                except ValueError:
                    continue
                g.command(f"M3 S{val:g}")
                if yes(f"M3 S{val:g}: 펜 끝이 종이에 살짝 닿았나요?"):
                    p["down_s"] = val
                    break
            g.command("M5")
            if not yes("M5 로 펜이 충분히 올라갔나요?"):
                v = ask("올림 S 값 (M5 대신 M3 S<값>으로 올림)", p["up_s"] or 0)
                try:
                    p["up_s"] = float(v)
                except ValueError:
                    pass
        else:
            while True:
                up = float(ask("올림 Z (mm)", p["z_up"]))
                down = float(ask("내림 Z (mm)", p["z_down"]))
                g.command(f"G0 Z{up:g}")
                ok_up = yes("펜이 종이에서 떨어졌나요?")
                g.command(f"G1 Z{down:g} F{p['z_speed']:g}")
                g.finish_motion()
                ok_down = yes("펜 끝이 종이에 살짝 닿았나요?")
                g.command(f"G0 Z{up:g}")
                if ok_up and ok_down:
                    p["z_up"], p["z_down"] = up, down
                    break
        d = ask("펜이 내려가는 데 기다릴 시간 (초)", p["down_delay"])
        p["down_delay"] = p["up_delay"] = float(d)
        machine.save(self.cfg)
        print(f"machine.json 에 저장했어요: {p}")

    # ---------------- 4 ----------------
    def direction(self):
        g = self.g
        for ln in machine.pen_up_lines(self.cfg):
            g.command(ln)
        s = g.read_settings()
        mask = int(s.get(3, 0))
        for bit, ax in ((1, "X"), (2, "Y")):
            g.command(f"G91 G0 {ax}10")
            g.command("G90")
            g.finish_motion()
            q = "오른쪽" if ax == "X" else "위쪽(종이 위쪽, 몸에서 먼 쪽)"
            if not yes(f"{ax} 를 +10mm 움직였어요. 펜이 {q}으로 갔나요?"):
                mask ^= bit
                g.command(f"G91 G0 {ax}-10")
                g.command("G90")
                g.finish_motion()                 # 설정($)은 Idle 에서만 된다
                g.command(f"$3={mask}")
                print(f"$3={mask} 로 {ax} 방향을 뒤집었어요.")
            else:
                g.command(f"G91 G0 {ax}-10")
                g.command("G90")
            g.finish_motion()

    # ---------------- 5 ----------------
    def distance(self):
        g = self.g
        for ln in machine.pen_up_lines(self.cfg):
            g.command(ln)
        s = g.read_settings()
        for k, ax in ((100, "X"), (101, "Y")):
            if not yes(f"{ax} 를 100mm 움직여 잴까요? 펜 아래 공간이 100mm 이상 비어 있어야 해요"):
                continue
            g.command(f"G91 G0 {ax}100")
            g.command("G90")
            g.finish_motion()
            got = ask(f"실제로 움직인 거리 (mm, 자로 잰 값)", 100)
            g.command(f"G91 G0 {ax}-100")
            g.command("G90")
            g.finish_motion()
            try:
                got = float(got)
            except ValueError:
                continue
            if got > 0 and abs(got - 100) > 0.2:
                new = s[k] * 100 / got
                if yes(f"${k}: {s[k]:g} → {new:.3f} 로 고칠까요?"):
                    g.command(f"${k}={new:.3f}")
                    self.cfg["grbl"][f"${k}"] = round(new, 3)
                    machine.save(self.cfg)
            else:
                print("거의 정확해요. 그대로 둡니다.")

    # ---------------- 6 ----------------
    def limits(self):
        """리밋 스위치: 눌림 확인 → 단 쪽 → $22·$23 설정 → $H.
        위키 Connecting Grbl: 스위치는 리밋 핀과 GND 사이 (평소 열림 NO). X 는 D9(보드 X+/X- 줄), Y 는 D10(Y+/Y- 줄)"""
        g, h = self.g, self.cfg["homing"]
        print("\n스위치 선 두 가닥을 확장 보드 오른쪽 긴 핀 줄에 꽂습니다: X 스위치 → X- 줄, Y 스위치 → Y- 줄."
              "\n  (+ 줄도 같은 핀이라 어느 쪽이든 됩니다. 스위치 다리는 C(공통)와 NO(평소 열림))")
        bad = []
        for ax in ("X", "Y"):
            ask(f"{ax} 스위치를 손으로 누른 채 엔터")
            g.wait_status(1.0); g.wait_status(1.0)
            on = ax in g.status.get("pins", "")
            ask(f"{ax} 스위치에서 손을 떼고 엔터")
            g.wait_status(1.0); g.wait_status(1.0)
            off = ax in g.status.get("pins", "")
            if on and not off:
                print(f"  {ax}: 눌림이 잘 보여요.")
            elif off and not on:
                print(f"  {ax}: 거꾸로 보여요. 스위치 다리를 NC 에 꽂았으면 NO 로 옮기세요 (또는 $5=1).")
                bad.append(ax)
            elif on and off:
                print(f"  {ax}: 늘 눌린 것으로 보여요. 다리를 NC 에 꽂았거나 선이 GND 와 붙었어요.")
                bad.append(ax)
            else:
                print(f"  {ax}: 눌러도 안 보여요. 선이 {ax}- 줄에 꽂혔는지, 다리가 C·NO 인지 보세요.")
                bad.append(ax)
        if bad and not yes(f"{', '.join(bad)} 스위치가 이상해요. 그래도 원점 찾기를 켤까요?", "n"):
            return
        x = ask("X 스위치를 단 쪽 (left = 종이 왼쪽 / right)", h["x_side"]).lower()
        y = ask("Y 스위치를 단 쪽 (front = 몸 쪽, 종이 아래 / back)", h["y_side"]).lower()
        if x not in ("left", "right") or y not in ("front", "back"):
            print("left/right, front/back 으로 적어 주세요.")
            return
        h["x_side"], h["y_side"] = x, y
        want = machine.homing_settings(self.cfg)
        if g.alarm or g.status["state"] == "Alarm":
            g.unlock()
        for k, v in want.items():
            g.command(f"{k}={v:g}")
            time.sleep(0.05)                      # 위키: EEPROM 쓰는 동안 잠깐 멈춘다
            self.cfg["grbl"][k] = v
        h["enabled"] = True
        machine.save(self.cfg)
        print(f"원점 찾기를 켰어요 ($22=1, $23={want['$23']}). 이제 GRBL 은 켤 때마다 원점을 찾기 전까지 잠깁니다.")
        if yes("지금 원점을 찾아 볼까요? 펜 아래를 비우고, 이상하면 아두이노 리셋 버튼"):
            db.home_machine(g, self.cfg)
            print("찾았어요. 다음은 7번(종이 원점)입니다. 한 번 저장하면 스위치 기준이라 다음부터 그대로 맞아요.")

    # ---------------- 7 ----------------
    def origin(self):
        g = self.g
        for ln in machine.pen_up_lines(self.cfg):
            g.command(ln)
        step = 10.0
        print("\n펜을 종이 왼쪽 아래 모서리로 옮기세요.")
        print("  a/d = 왼쪽/오른쪽, w/s = 위/아래, 1 = 1mm 걸음, 0 = 10mm 걸음, 5 = 50mm 걸음,")
        print("  p = 펜 내려 보기, u = 펜 올리기, 엔터만 = 여기를 원점으로, q = 그만두기")
        while True:
            pos = g.status.get("wpos")
            k = ask(f"[걸음 {step:g}mm, 위치 {pos[:2] if pos else '?'}]").lower()
            moves = {"a": ("X", -1), "d": ("X", 1), "w": ("Y", 1), "s": ("Y", -1)}
            if k == "":
                g.command("G10 L20 P1 X0 Y0")     # 지금 자리를 작업 좌표 (0,0) 으로 (위키: G54 는 EEPROM 에 남는다)
                print("여기를 원점(0,0)으로 저장했어요. 전원을 꺼도 남아요.")
                return
            if k == "q":
                return
            if k in ("1", "0", "5"):
                step = {"1": 1.0, "0": 10.0, "5": 50.0}[k]
            elif k == "p":
                for ln in machine.pen_down_lines(self.cfg):
                    g.command(ln)
            elif k == "u":
                for ln in machine.pen_up_lines(self.cfg):
                    g.command(ln)
            else:
                for ch in k:                     # "aaa" 처럼 여러 번
                    if ch in moves:
                        ax, sgn = moves[ch]
                        g.command(f"$J=G91 {ax}{sgn * step:g} F3000")
                g.finish_jog()
                g.wait_status(1.0)

    # ---------------- 9 ----------------
    def _jog_until_enter(self, what):
        """키로 펜을 옮기다 엔터면 그 자리 작업 좌표 (x, y), q 면 None. 7번과 같은 키"""
        g, step = self.g, 10.0
        print(f"\n펜을 {what}로 옮기세요. 펜 끝이 모서리에 딱 닿게 1mm 걸음으로 마무리하세요.")
        print("  a/d = 왼쪽/오른쪽, w/s = 위/아래 (여러 번은 www), 1 = 1mm 걸음, 0 = 10mm 걸음, 5 = 50mm 걸음,")
        print("  p = 펜 내려 보기, u = 펜 올리기, 엔터만 = 여기로 정하기, q = 그만두기")
        moves = {"a": ("X", -1), "d": ("X", 1), "w": ("Y", 1), "s": ("Y", -1)}
        while True:
            pos = g.status.get("wpos")
            k = ask(f"[걸음 {step:g}mm, 위치 {[round(v, 1) for v in pos[:2]] if pos else '?'}]").lower()
            if k == "":
                for ln in machine.pen_up_lines(self.cfg):
                    g.command(ln)
                g.finish_motion()
                g.wait_status(1.0); g.wait_status(1.0)
                p = g.status.get("wpos")
                return (p[0], p[1]) if p else None
            if k == "q":
                return None
            if k in ("1", "0", "5"):
                step = {"1": 1.0, "0": 10.0, "5": 50.0}[k]
            elif k == "p":
                for ln in machine.pen_down_lines(self.cfg):
                    g.command(ln)
            elif k == "u":
                for ln in machine.pen_up_lines(self.cfg):
                    g.command(ln)
            else:
                for ch in k:
                    if ch in moves:
                        ax, sgn = moves[ch]
                        g.command(f"$J=G91 {ax}{sgn * step:g} F3000")
                g.finish_jog()
                g.wait_status(1.0)

    def _corner_screen(self, i, names, pts):
        """한 화면짜리 모서리 찍기. 방향키를 누르면 엔터 없이 바로 움직인다. 엔터 = 여기로 정하기(x, y), q = None.
        터미널이 아니면(시험) 예전 입력 방식으로"""
        import sys
        if not sys.stdin.isatty():
            return self._jog_until_enter(f"종이 {names[i]} 모서리")
        import termios, tty
        g = self.g
        quiet, g.log = g.log, (lambda m: None)    # 잡음으로 깨진 줄 기록이 화면을 어지럽히지 않게 (파일에는 남는다)
        steps = {"1": 1.0, "2": 10.0, "3": 50.0}
        step, pen_down, msg = 10.0, False, ""
        # 종이 그림에서 찍을 모서리 자리 (가로 21칸 × 세로 7줄)
        spot = {"왼쪽 위": (0, 0), "오른쪽 위": (0, 20), "오른쪽 아래": (6, 20), "왼쪽 아래": (6, 0)}

        def draw():
            pos = g.status.get("wpos") or [0, 0]
            rows = [[" "] * 21 for _ in range(7)]
            for n in names[:i]:
                r, c = spot[n]
                rows[r][c] = "✓"
            r, c = spot[names[i]]
            rows[r][c] = "●"
            paper = ["┌" + "─" * 21 + "┐"] + ["│" + "".join(x) + "│" for x in rows] + ["└" + "─" * 21 + "┘"]
            side = ["", f"  ● 지금 찍을 곳: 종이 [{names[i]}] 모서리", "  ✓ 이미 찍은 곳", "",
                    f"  펜 위치   X {pos[0]:7.1f}   Y {pos[1]:7.1f}  mm",
                    f"  한 번에   {step:g} mm",
                    f"  펜        {'내림 (종이에 닿음)' if pen_down else '올림'}", "", ""]
            out = ["\033[2J\033[H",
                   f"  종이 범위 맞추기   [{i + 1}/4]  펜 끝을 종이 {names[i]} 모서리에 딱 맞추고 엔터", ""]
            out += [f"   {paper[k]}{side[k] if k < len(side) else ''}" for k in range(len(paper))]
            out += ["",
                    "  ─────────────────────────────────────────────",
                    "   ← → ↑ ↓      펜 움직이기 (누르면 바로)",
                    "   1  2  3      한 번에 1mm / 10mm / 50mm",
                    "   스페이스     펜 내려 보기 ↔ 올리기",
                    "   엔터         여기로 정하기",
                    "   q            그만두기 (저장 안 함)",
                    "  ─────────────────────────────────────────────",
                    f"  {msg}"]
            sys.stdout.write("\r\n".join(out) + "\r\n")
            sys.stdout.flush()

        def pen(down):
            for ln in (machine.pen_down_lines if down else machine.pen_up_lines)(self.cfg):
                g.command(ln)

        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            while True:
                draw()
                ch = sys.stdin.read(1)
                msg = ""
                if ch == "\x1b":                     # 방향키: ESC [ A/B/C/D
                    seq = sys.stdin.read(2)
                    key = {"[A": "up", "[B": "down", "[C": "right", "[D": "left"}.get(seq)
                else:
                    key = {"w": "up", "s": "down", "d": "right", "a": "left",
                           "ㅈ": "up", "ㄴ": "down", "ㅇ": "right", "ㅁ": "left"}.get(ch.lower())
                if key:
                    ax, sgn = {"up": ("Y", 1), "down": ("Y", -1), "right": ("X", 1), "left": ("X", -1)}[key]
                    g.command(f"$J=G91 {ax}{sgn * step:g} F3000")
                    g.finish_jog()
                    g.wait_status(1.0)
                    termios.tcflush(fd, termios.TCIFLUSH)   # 꾹 누르는 동안 쌓인 키는 버린다 (손 떼면 바로 선다)
                elif ch in steps:
                    step = steps[ch]
                elif ch == " ":
                    pen_down = not pen_down
                    pen(pen_down)
                    msg = "펜을 내렸어요. 모서리에 닿는지 보고 스페이스로 올리세요" if pen_down else "펜을 올렸어요"
                elif ch in ("\n", "\r"):
                    pen(False)
                    g.finish_motion()
                    g.wait_status(1.0); g.wait_status(1.0)
                    p = g.status.get("wpos")
                    return (p[0], p[1]) if p else None
                elif ch in ("q", "Q", "ㅂ"):
                    pen(False)
                    return None
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
            g.log = quiet
            sys.stdout.write("\033[2J\033[H")
            sys.stdout.flush()

    def paper_area(self):
        """종이 네 모서리를 왼쪽 위부터 시계 방향(왼쪽 위 → 오른쪽 위 → 오른쪽 아래 → 왼쪽 아래)으로 찍는다.
        종이가 정말 A4(210×297)라는 것을 자 대신 써서, 기계가 보고한 가로·세로 길이로 $100·$101 을 고치고,
        마지막 왼쪽 아래 모서리(펜이 거기 있다)를 원점(0,0)으로 저장한다. 왼쪽 변이 기울었으면 알려 준다"""
        import math
        g, cfg = self.g, self.cfg
        pw, ph = 210.0, 297.0
        for ln in machine.pen_up_lines(cfg):
            g.command(ln)
        names = ["왼쪽 위", "오른쪽 위", "오른쪽 아래", "왼쪽 아래"]
        pts = {}
        for i, n in enumerate(names):
            p = self._corner_screen(i, names, pts)
            if p is None:
                print("그만뒀어요. 아무것도 저장하지 않았어요.")
                return
            pts[n] = p
        print("찍은 네 모서리:")
        for n in names:
            print(f"  {n:<6}  X {pts[n][0]:7.1f}   Y {pts[n][1]:7.1f}")
        tl, tr, br, bl = (pts[n] for n in names)
        w_rep = (math.dist(tl, tr) + math.dist(bl, br)) / 2
        h_rep = (math.dist(bl, tl) + math.dist(br, tr)) / 2
        tilt = math.degrees(math.atan2(tl[0] - bl[0], tl[1] - bl[1]))
        print(f"\n기계가 잰 종이: 가로 {w_rep:.1f}mm, 세로 {h_rep:.1f}mm (A4 는 210 × 297), 왼쪽 변 기울기 {tilt:+.1f}도")
        if abs(tilt) > 1.0:
            print(f"  종이가 {abs(tilt):.1f}도 기울어 있어요. 그림도 그만큼 비스듬히 놓입니다. 똑바로 하려면 종이를 돌려 고정한 뒤 다시 하세요.")
        s = g.read_settings()
        new = {}
        for k, rep, real in ((100, w_rep, pw), (101, h_rep, ph)):
            ratio = rep / real
            if not 0.5 < ratio < 2.0:
                print(f"${k}: 잰 길이 {rep:.1f}mm 대 실제 {real:.0f}mm — 차이가 너무 커서 그만둡니다. 모서리를 다시 찍어 주세요.")
                return
            if abs(ratio - 1) > 0.005:
                new[k] = round(s[k] * ratio, 3)
        if new:
            if not yes("거리 설정을 고칠까요? " + ", ".join(f"${k} {s[k]:g} → {v:g}" for k, v in new.items())):
                new = {}
            for k, v in new.items():
                g.command(f"${k}={v:g}")
                time.sleep(0.3)                   # 위키: EEPROM 쓰는 동안 직렬 수신이 멈춘다
                cfg["grbl"][f"${k}"] = v
            g.wait_status(1.0); g.wait_status(1.0)
        else:
            print("거리 설정은 맞아요 (0.5% 안).")
        # 펜은 지금 왼쪽 아래 모서리에 있다. 스텝/mm 를 바꾼 뒤에 원점을 잡아야 mm 로 저장된 원점이 어긋나지 않는다
        g.command("G10 L20 P1 X0 Y0")
        g.wait_status(1.0); g.wait_status(1.0)
        cfg["paper"]["width"], cfg["paper"]["height"] = pw, ph
        machine.save(cfg)
        print(f"저장했어요: 원점 = 종이 왼쪽 아래 모서리, 종이 {pw:g}×{ph:g}mm, 여백 {cfg['paper']['margin']}mm, "
              f"아래 추가 여백 {cfg['paper'].get('bottom_extra', 0)}mm")
        if yes("맞는지 볼까요? 펜을 든 채 오른쪽 위 모서리로 갔다가 돌아옵니다"):
            g.command(f"G0 X{pw:g} Y{ph:g}")
            g.finish_motion()
            ask("펜이 종이 오른쪽 위 모서리에 있으면 엔터 (원점으로 돌아갑니다)")
            g.command("G0 X0 Y0")
            g.finish_motion()

    # ---------------- 8 ----------------
    def test_draw(self):
        pw, ph, m = self.cfg["paper"]["width"], self.cfg["paper"]["height"], self.cfg["paper"]["margin"]
        box = np.array([[m, m], [pw - m, m], [pw - m, ph - m], [m, ph - m], [m, m]], float)
        diag = np.array([[m, m], [pw - m, ph - m]], float)
        paths = [box, diag]
        gcode = db.make_gcode(paths, self.cfg)
        est = db.estimate_seconds(gcode, self.cfg)
        print(f"종이 여백({m}mm)에 네모와 대각선을 그립니다. 예상 {db.fmt_time(est)}. Ctrl+C 로 취소")
        if not yes("종이를 올려 두었나요? 그릴까요?"):
            return
        t0 = time.time()
        state = db.draw(gcode, self.g, self.cfg)
        took = time.time() - t0
        print(f"{state}: 실제 {db.fmt_time(took)} / 예상 {db.fmt_time(est)}")
        print(f"자로 재 보세요: 네모 가로 {pw - 2 * m}mm, 세로 {ph - 2 * m}mm 이어야 해요. 다르면 5번(거리 보정).")


MENU = [
    ("1", "상태·설정 보기", "show"),
    ("2", "권장 설정 넣기", "recommended"),
    ("3", "펜 맞추기", "pen"),
    ("4", "축 방향 확인", "direction"),
    ("5", "거리 보정 (100mm 재기)", "distance"),
    ("6", "리밋 스위치·원점 찾기", "limits"),
    ("7", "종이 원점 맞추기", "origin"),
    ("8", "시험 그리기", "test_draw"),
    ("9", "종이 범위 맞추기 (네 모서리)", "paper_area"),
]


def run(g, cfg):
    s = Setup(g, cfg)
    s.show()
    while True:
        print("\n" + "  ".join(f"{k}. {name}" for k, name, _ in MENU) + "  q. 끝")
        c = ask("번호").lower()
        if c == "q":
            return
        for k, _, fn in MENU:
            if c == k:
                try:
                    getattr(s, fn)()
                except KeyboardInterrupt:
                    print("\n그만뒀어요.")
                except Exception as e:
                    print(f"오류: {e}")


def open_or_flash(port_arg, fake_speed=5.0, flash=None):
    """GRBL 에 붙는다. GRBL 이 대답하지 않으면(서보 각도 맞추기 스케치 등을 올려 지워졌으면) 올릴지 묻고 올린 뒤 다시 붙는다"""
    import grbl
    if port_arg == "fake":
        return db.open_grbl(port_arg, fake_speed)
    port = db.find_port(port_arg)
    try:
        return db.open_grbl(port, fake_speed)
    except grbl.GrblError as e:
        print(e)
        if not yes("아두이노에 GRBL 서보 버전을 지금 올릴까요?"):
            raise SystemExit(1)
    import flash_grbl
    try:
        (flash or flash_grbl.ensure_grbl)(port)
    except flash_grbl.FlashError as e:
        raise SystemExit(str(e))
    return db.open_grbl(port, fake_speed)


def main():
    ap = argparse.ArgumentParser(description="GRBL 처음 설정 도우미")
    ap.add_argument("--grbl", default="auto", help="포트 (auto, COM3, /dev/cu.usbmodem…, fake)")
    ap.add_argument("--fake-speed", type=float, default=5.0)
    a = ap.parse_args()
    cfg = machine.load()
    g = open_or_flash(a.grbl, a.fake_speed)
    try:
        run(g, cfg)
    finally:
        g.close()


if __name__ == "__main__":
    main()
