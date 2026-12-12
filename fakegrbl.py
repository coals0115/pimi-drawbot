"""
가짜 GRBL — 기계 없이 GRBL 1.1 처럼 대답하고, 움직이는 시간까지 흉내 낸다.

아두이노 대신 TCP 포트로 붙는다. 프로그램 쪽은 포트 이름만 socket://127.0.0.1:2323 로 주면
진짜 시리얼 포트와 똑같은 코드(pyserial serial_for_url)로 말한다. 맥·윈도 공통.

흉내 내는 것 (GRBL v1.1 위키 기준)
  - 켜질 때·리셋 때 "Grbl 1.1h ['$' for help]"
  - 줄 하나마다 ok / error:N. 움직임은 계획 대기열(16칸)에 넣으면 ok, 대기열이 차면 ok 가 늦어진다
  - 실시간 문자: ? 상태, ! 멈춤, ~ 재개, Ctrl-X 리셋, 0x85 조그 취소, 0x9E 멈춤 중 스핀들(펜) 끄기
  - 상태: <Idle|MPos:x,y,z|FS:f,s|WCO:…>  Run, Hold:1(서는 중) / Hold:0(다 섬), Jog, Alarm
  - 움직이는 중 리셋하면 ALARM:3 (위치 못 믿음), 다 선 뒤 리셋하면 위치 유지
  - 가속·감속·꺾이는 곳 감속(motion.py), G4 기다림, M3/M5 앞에서 멈춤
  - $$ 설정 보기, $N=값 설정, $X 잠금 풀기, $J= 조그, G10 L20 작업 원점
  - 리밋 스위치: $22=1 이면 켤 때 잠김 → $H 로 원점 찾기 (limits.c 의 원점 위치 식),
    스위치를 손으로 누르면 상태에 Pn:X / Pn:Y, 선이 빠진 스위치는 ALARM:9
  - 서보 펜 계산은 vankesteren/grbl-servo 원본 식: 펄스 = floor(S×10/($30−$31)+7), M5 = 7
    → 기본 $30=1000 에서 M3 S90 은 펜이 안 내려간다 (실제 위험을 그대로 재현)

그린 선(펜이 내려간 동안 지나간 길)을 기록해 PNG 로 저장할 수 있다 → 실제로 무엇이 그려질지 확인용.

실행
  python fakegrbl.py                         # 127.0.0.1:2323, 실제 속도
  python fakegrbl.py --speed 10              # 10배 빠르게
  python fakegrbl.py --pen z                 # Z 축 펜 펌웨어 흉내
  python fakegrbl.py --trace out/fake.png    # 그릴 때마다 그린 선을 그림으로 저장
"""
import argparse
import collections
import math
import socket
import threading
import time

import motion

VERSION = "1.1h"

FACTORY = {   # GRBL 1.1 기본값 (위키 Configuration 표) + 서보 포크의 $30/$31
    0: 10, 1: 25, 2: 0, 3: 0, 4: 0, 5: 0, 6: 0, 10: 1, 11: 0.010, 12: 0.002, 13: 0,
    20: 0, 21: 0, 22: 0, 23: 0, 24: 25.0, 25: 500.0, 26: 250, 27: 1.0,
    30: 1000, 31: 0, 32: 0,
    100: 250.0, 101: 250.0, 102: 250.0, 110: 500.0, 111: 500.0, 112: 500.0,
    120: 10.0, 121: 10.0, 122: 10.0, 130: 200.0, 131: 200.0, 132: 200.0,
}

PLANNER_SIZE = 15          # GRBL 328p 기본 계획 대기열 (위키 「up to 16 line motions」)
DT = 0.004                 # 흉내 시간 간격 (초)


def servo_pulse(s, s_max, s_min):
    """vankesteren/grbl-servo spindle_control.c 의 펄스 계산 (원문 식)"""
    s = min(max(s, s_min), s_max)
    span = s_max - s_min
    return math.floor(s * 10 / span + 7) if span > 0 else 7


class FakeGrbl:
    def __init__(self, settings=None, speed=1.0, pen="servo", spindle_restore_delay=4.0, trace_png=None,
                 spindle_stop_override=True):
        self.settings = dict(FACTORY)
        self.settings.update(settings or {})
        self.speed = speed
        self.pen_kind = pen
        self.restore_delay = spindle_restore_delay
        self.trace_png = trace_png
        self.spindle_stop_override = spindle_stop_override   # False = 0x9E 를 모르는 펌웨어 흉내
        self.lock = threading.RLock()
        self.mpos = [0.0, 0.0, 0.0]
        self.wco = [0.0, 0.0, 0.0]
        self.interp = motion.Interpreter()
        self.state = "Idle"
        self.planner = collections.deque()
        self.cur = None            # 지금 실행 중인 이동 [block, 남은 거리]
        self.v = 0.0               # 지금 속도 mm/s
        self.hold = False
        self.resuming = False
        self.jog_cancel = False
        self.spindle = (False, 0.0)
        self.spindle_stopped = False   # 0x9E 로 멈춤 중 끈 상태
        self.alarm = None
        self.alarm_history = []
        self.pins = set()          # 지금 눌린 리밋 스위치 ("X", "Y") — 시험에서 손으로 누르는 흉내
        self.wired = {"X", "Y"}    # 선이 꽂힌 스위치. 빠진 축은 $H 에서 ALARM:9
        self.strokes = []          # 그린 선 (작업 좌표 mm) 목록
        self._pen_was_down = False
        self.lines_received = []   # 시험용: 받은 줄 전부
        self.realtime_received = []
        self.max_planner = 0
        self.client = None
        self.out_q = collections.deque()
        self.line_q = collections.deque()
        self.reset_gen = 0         # 리셋할 때마다 1 씩 (처리 중이던 줄을 버리려고)
        self.stop = threading.Event()
        self.sim_time = 0.0
        self.server = None

    # ---------------- 바깥에서 보는 값 ----------------
    def pen_down(self):
        if self.spindle_stopped:
            return False
        if self.pen_kind == "z":
            return self.mpos[2] - self.wco[2] < 1.0
        on, s = self.spindle
        return on and servo_pulse(s, self.settings[30], self.settings[31]) > 7

    def wpos(self):
        return [m - w for m, w in zip(self.mpos, self.wco)]

    def status_line(self):
        with self.lock:
            on = self.spindle[0] and not self.spindle_stopped
            fs = f"{self.v * 60:.0f},{self.spindle[1] if on else 0:.0f}"
            mask = int(self.settings[10])
            if mask & 1:
                pos = "MPos:" + ",".join(f"{v:.3f}" for v in self.mpos)
            else:
                pos = "WPos:" + ",".join(f"{v:.3f}" for v in self.wpos())
            parts = [self.state, pos]
            if mask & 2:
                parts.append(f"Bf:{PLANNER_SIZE - len(self.planner)},128")
            parts.append(f"FS:{fs}")
            if self.pins:
                parts.append("Pn:" + "".join(sorted(self.pins)))
            parts.append("WCO:" + ",".join(f"{v:.3f}" for v in self.wco))   # 진짜는 10-30번에 한 번. 여기선 늘
            return "<" + "|".join(parts) + ">"

    # ---------------- 보내기 ----------------
    def send(self, text):
        c = self.client
        if c is None:
            return
        try:
            c.sendall((text + "\r\n").encode())
        except OSError:
            pass

    def welcome(self):
        self.send("")
        self.send(f"Grbl {VERSION} ['$' for help]")
        if self.alarm is not None:
            self.send("[MSG:'$H'|'$X' to unlock]")

    # ---------------- 실시간 문자 ----------------
    def realtime(self, ch):
        self.realtime_received.append(ch)
        with self.lock:
            if ch == 0x3F:                                   # ?
                self.send(self.status_line())
            elif ch == 0x21:                                 # !
                if self.state in ("Run", "Jog"):
                    self.hold = True
                    self.state = "Hold:1" if self.v > 0 else "Hold:0"
                elif self.state == "Idle":                   # 진짜 GRBL 도 Idle 에서 ! 를 받으면 Hold:0
                    self.hold = True
                    self.state = "Hold:0"
            elif ch == 0x7E:                                 # ~
                if self.state.startswith("Hold") and not self.resuming:
                    if self.spindle_stopped:
                        # 펜(스핀들)을 되돌리고 restore_delay 만큼 기다린 뒤 움직임 재개 (위키: 기본 4초)
                        self.send("[MSG:Restoring spindle]")
                        self.spindle_stopped = False
                        self._record(force_new=True)
                        self.resuming = True
                        threading.Thread(target=self._resume_later, daemon=True).start()
                    else:
                        self._resume()
            elif ch == 0x18:                                 # Ctrl-X
                self.soft_reset()
            elif ch == 0x85:                                 # 조그 취소
                if self.state == "Jog":
                    self.planner.clear()
                    self.hold = True
                    self.jog_cancel = True
            elif ch == 0x9E:                                 # 멈춤 중 스핀들(서보 펜) 끄기·켜기
                if self.state == "Hold:0" and self.spindle_stop_override:
                    self.spindle_stopped = not self.spindle_stopped

    def _resume(self):
        self.hold = False
        self.resuming = False
        self.state = "Run" if (self.cur or self.planner) else "Idle"

    def _resume_later(self):
        self._sleep_sim(self.restore_delay)
        with self.lock:
            if self.resuming and self.state.startswith("Hold"):
                self._resume()

    def soft_reset(self):
        # 위키: 움직이는 중(Run, Jog, Hold:1) 리셋은 ALARM. 다 선 뒤(Hold:0)·Idle 리셋은 위치 유지
        moving = self.state in ("Run", "Jog", "Hold:1") and (self.v > 1e-6 or self.cur is not None or bool(self.planner))
        self.resuming = False
        self.jog_cancel = False
        self.planner.clear()
        self.cur = None
        self.v = 0.0
        self.hold = False
        self.spindle = (False, 0.0)          # 리셋하면 스핀들(서보 펜) 꺼짐 → 펜 올라감
        self.spindle_stopped = False
        self.line_q.clear()
        self.reset_gen += 1
        self.interp = motion.Interpreter(pos=self.mpos)
        self.interp.wco = list(self.wco)
        if moving:
            self.alarm = 3
            self.alarm_history.append(3)       # 시험용: $X 로 풀어도 경보가 났던 기록은 남긴다
            self.state = "Alarm"
            self.send("ALARM:3")
        elif self.alarm is not None:
            self.state = "Alarm"
        else:
            self.state = "Idle"
        self.welcome()

    def _sleep_sim(self, seconds):
        if seconds > 0:
            time.sleep(seconds / self.speed)

    # ---------------- 한 줄 처리 (프로토콜) ----------------
    def handle_line(self, raw, gen):
        line = raw.strip()
        self.lines_received.append(line)
        up = line.upper().replace(" ", "")
        if not up:
            return "ok"
        if up.startswith("$"):
            return self.dollar(up, gen)
        if self.state in ("Alarm", "Jog"):
            return "error:9"                     # 위키: 경보·조그 중에는 G-code 가 잠긴다
        if any(ch.isalpha() and ch not in "GMXYZFSPLN" for ch in up.split(";")[0]):
            return "error:20"                    # 모르는 단어 (진짜 GRBL 도 지원 안 하는 명령은 거절)
        try:
            with self.lock:
                blocks = self.interp.parse(line)
                self.wco = list(self.interp.wco)
        except ValueError:
            return "error:20"
        for b in blocks:
            if b.kind == "move":
                if b.length < 1e-9:
                    continue
                if not self.wait_room(gen):
                    return None
                with self.lock:
                    self.planner.append(b)
                    self.max_planner = max(self.max_planner, len(self.planner))
                    if not self.hold:
                        self.state = "Run"
            elif b.kind in ("dwell", "spindle"):
                if not self.wait_empty(gen):          # GRBL 은 G4·M3/M5 앞에서 움직임을 다 끝낸다
                    return None
                if b.kind == "dwell":
                    # 진짜 GRBL 은 G4 기다림 동안 움직임이 없어서 Idle 로 보고한다 (펜 기다림 중 Idle 이 자주 보임)
                    self._sleep_sim(b.seconds)
                else:
                    with self.lock:
                        self.spindle = b.spindle
                        self._pen_changed()
        return "ok"

    def wait_room(self, gen):
        while len(self.planner) >= PLANNER_SIZE:
            if gen != self.reset_gen or self.stop.is_set():
                return False
            time.sleep(0.002)
        return gen == self.reset_gen

    def wait_empty(self, gen):
        while self.planner or self.cur is not None or self.state.startswith("Hold"):
            if gen != self.reset_gen or self.stop.is_set():
                return False
            time.sleep(0.002)
        return gen == self.reset_gen

    def dollar(self, up, gen):
        if up == "$$":
            if self.state not in ("Idle", "Alarm"):
                return "error:8"
            for k in sorted(self.settings):
                v = self.settings[k]
                self.send(f"${k}={v:.3f}" if isinstance(v, float) else f"${k}={v}")
            return "ok"
        if up == "$X":
            if self.alarm is not None:
                self.alarm = None
                self.state = "Idle"
                self.send("[MSG:Caution: Unlocked]")
            return "ok"
        if up == "$H":
            return self.home(gen)
        if up in ("$G",):
            on, s = self.spindle
            self.send(f"[GC:G0 G54 G17 G21 G90 G94 M{3 if on else 5} M9 T0 F0 S{s:g}]")
            return "ok"
        if up in ("$I",):
            self.send(f"[VER:{VERSION}.20190830:fake]")
            self.send("[OPT:V,15,128]")
            return "ok"
        if up == "$#":
            self.send("[G54:" + ",".join(f"{v:.3f}" for v in self.wco) + "]")
            return "ok"
        if up.startswith("$J="):
            if self.state not in ("Idle", "Jog"):
                return "error:8"
            body = up[3:]
            if "F" not in body:
                return "error:22"
            with self.lock:                      # 이어지는 조그는 앞 조그가 끝날 자리에서 출발
                start = self.planner[-1].end if self.planner else (self.cur[0].end if self.cur else self.mpos)
            jog = motion.Interpreter(pos=list(start))
            jog.wco = list(self.wco)
            try:
                blocks = jog.parse(body if body.startswith("G") else "G1" + body)
            except ValueError:
                return "error:20"
            for b in blocks:
                if b.kind == "move" and b.length > 1e-9:
                    b.rapid = False
                    with self.lock:
                        self.planner.append(b)
                        self.state = "Jog"
            with self.lock:
                self.interp = motion.Interpreter(pos=list(self.planner[-1].end) if self.planner else self.mpos)
                self.interp.wco = list(self.wco)
            return "ok"
        if "=" in up:
            try:
                k, v = up[1:].split("=", 1)
                k, v = int(k), float(v)
            except ValueError:
                return "error:3"
            if self.state != "Idle":
                return "error:8"
            if k not in self.settings:
                return "error:3"
            self.settings[k] = v
            return "ok"
        return "error:3"

    def home(self, gen):
        if not self.settings[22]:
            return "error:5"                                     # 위키: 원점 찾기가 꺼져 있음
        if self.state not in ("Idle", "Alarm"):
            return "error:8"
        with self.lock:
            self.state = "Home"
        self._sleep_sim(2.0)                                     # 스위치까지 갔다가 천천히 다시 대는 시간
        if gen != self.reset_gen:
            return None
        missing = {"X", "Y"} - self.wired
        with self.lock:
            if missing:
                self.alarm = 9
                self.alarm_history.append(9)
                self.state = "Alarm"
                self.send("ALARM:9")                             # 스위치를 못 찾음
                return "ok"
            mask, pull = int(self.settings[23]), self.settings[27]
            for i, bit in ((0, 1), (1, 2)):
                # grbl limits.c (HOMING_FORCE_SET_ORIGIN 꺼짐): − 쪽에서 찾으면 -max_travel+pulloff, + 쪽이면 -pulloff
                self.mpos[i] = (-self.settings[130 + i] + pull) if mask & bit else -pull
            self.interp = motion.Interpreter(pos=self.mpos)
            self.interp.wco = list(self.wco)
            self.alarm = None
            self.state = "Idle"
        return "ok"

    # ---------------- 움직임 흉내 (스테퍼) ----------------
    def _exit_speed(self):
        """지금 선분 끝에서 낼 수 있는 속도: 남은 대기열을 GRBL 처럼 미리 계획해 본다"""
        b = self.cur[0]
        moves = [b] + list(self.planner)
        accel = self.settings[120]
        planned = motion.plan(moves, accel, self.settings[11], self.settings[110], entry_v=self.v)
        return planned[0][3]

    def _junction_to(self, a, b):
        j2 = motion.junction_speed2(motion.unit(a), motion.unit(b), self.settings[120], self.settings[11])
        return math.sqrt(j2) if j2 != float("inf") else float("inf")

    def step(self):
        """DT 초만큼 흉내 낸다"""
        with self.lock:
            if self.cur is None:
                if self.jog_cancel and self.v == 0:
                    self.planner.clear()
                    self.jog_cancel = self.hold = False
                    self.state = "Idle"
                    return
                if self.planner and not (self.hold and self.v == 0):
                    b = self.planner.popleft()
                    self.cur = [b, b.length]
                else:
                    if self.hold and self.v == 0 and self.state == "Hold:1":
                        self.state = "Hold:0"
                    elif self.state in ("Run", "Jog") and not self.planner and self.v == 0:
                        self.state = "Idle"
                    return
            b, remain = self.cur
            accel = self.settings[120]
            nominal = min(b.feed if not b.rapid else self.settings[110], self.settings[110]) / 60.0
            if self.hold:
                v_new = max(self.v - accel * DT, 0.0)
            else:
                vf = self._exit_speed()
                allowed = min(nominal, math.sqrt(vf * vf + 2 * accel * remain))
                v_new = min(self.v + accel * DT, allowed)
                if v_new <= 0 and remain > 0:
                    v_new = min(accel * DT, nominal)
            ds = (self.v + v_new) / 2 * DT
            self.v = v_new
            u = motion.unit(b)
            if ds >= remain:
                ds = remain
                self.mpos = list(b.end)
                self.cur = None
                if not self.planner:            # 다음 선분이 없으면 끝에서 선다 (시간 간격 때문에 남은 속도 버림)
                    self.v = 0.0
                elif not self.hold:
                    self.v = min(self.v, self._junction_to(b, self.planner[0]))
            else:
                self.cur[1] = remain - ds
                self.mpos = [e - u[i] * self.cur[1] for i, e in enumerate(b.end)]
            self._record()
            if self.hold and self.v == 0:
                if self.jog_cancel:                          # 조그 취소: 서면 남은 조그를 버리고 Idle
                    self.cur = None
                    self.planner.clear()
                    self.jog_cancel = self.hold = False
                    self.state = "Idle"
                else:
                    self.state = "Hold:0"

    def _pen_changed(self):
        self._record(force_new=True)

    def _record(self, force_new=False):
        down = self.pen_down()
        p = tuple(self.wpos()[:2])
        if down and (not self._pen_was_down or force_new or not self.strokes):
            self.strokes.append([p])
        elif down:
            if math.dist(self.strokes[-1][-1], p) > 0.05:
                self.strokes[-1].append(p)
        self._pen_was_down = down

    def run_stepper(self):
        wall0 = time.perf_counter()
        sim0 = self.sim_time
        while not self.stop.is_set():
            target = sim0 + (time.perf_counter() - wall0) * self.speed
            n = 0
            while self.sim_time < target and n < 5000:
                self.step()
                self.sim_time += DT
                n += 1
            if self.cur is None and not self.planner:
                # 할 일 없으면 시계를 지금에 맞춰 둠 (쌓인 시간을 한꺼번에 몰아 쓰지 않게)
                wall0, sim0 = time.perf_counter(), self.sim_time
            time.sleep(0.001)

    # ---------------- 그린 선 저장 ----------------
    def save_trace(self, path=None, paper=(210, 297)):
        import cv2
        import numpy as np
        path = path or self.trace_png
        if not path:
            return
        s = 3
        img = np.full((int(paper[1] * s) + 20, int(paper[0] * s) + 20), 255, np.uint8)
        cv2.rectangle(img, (10, 10), (10 + int(paper[0] * s), 10 + int(paper[1] * s)), 200, 1)
        for st in self.strokes:
            pts = np.array([[10 + x * s, 10 + (paper[1] - y) * s] for x, y in st], np.int32)
            if len(pts) == 1:
                cv2.circle(img, tuple(pts[0]), 1, 0, -1)
            else:
                cv2.polylines(img, [pts], False, 0, 1, cv2.LINE_AA)
        cv2.imwrite(path, img)

    # ---------------- TCP 서버 ----------------
    def start(self, host="127.0.0.1", port=2323):
        """백그라운드에서 서버를 띄운다. 실제로 연 포트 번호를 돌려준다 (port=0 이면 빈 포트)"""
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind((host, port))
        self.server.listen(1)
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self.run_stepper, daemon=True).start()
        threading.Thread(target=self._accept_loop, daemon=True).start()
        threading.Thread(target=self._protocol_loop, daemon=True).start()
        return self.port

    def url(self):
        return f"socket://127.0.0.1:{self.port}"

    def close(self):
        self.stop.set()
        try:
            self.server.close()
        except OSError:
            pass
        if self.client:
            try:
                self.client.close()
            except OSError:
                pass

    def _accept_loop(self):
        while not self.stop.is_set():
            try:
                c, _ = self.server.accept()
            except OSError:
                return
            c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.client = c
            # 진짜 아두이노는 포트를 열면 리셋된다(DTR). 그때 위치는 0 으로, 대기열은 비운다
            with self.lock:
                self.planner.clear()
                self.cur, self.v, self.hold = None, 0.0, False
                self.spindle = (False, 0.0)
                self.line_q.clear()
                self.reset_gen += 1
                if self.settings[22]:          # 위키: 원점 찾기를 켜면 켤 때마다 $H 전까지 잠긴다
                    self.alarm = self.alarm if self.alarm is not None else "home"
                self.state = "Alarm" if self.alarm is not None else "Idle"
                self.interp = motion.Interpreter(pos=self.mpos)
                self.interp.wco = list(self.wco)
            self.welcome()
            self._read_loop(c)
            if self.trace_png:
                self.save_trace()
            self.client = None

    def _read_loop(self, c):
        buf = b""
        while not self.stop.is_set():
            try:
                data = c.recv(4096)
            except OSError:
                return
            if not data:
                return
            for ch in data:
                if ch in (0x3F, 0x21, 0x7E, 0x18) or ch >= 0x80:
                    self.realtime(ch)
                    if ch == 0x18:
                        buf = b""
                elif ch == 0x0A:
                    self.line_q.append((buf.decode(errors="ignore"), self.reset_gen))
                    buf = b""
                elif ch != 0x0D:
                    buf += bytes([ch])

    def _protocol_loop(self):
        while not self.stop.is_set():
            if not self.line_q:
                time.sleep(0.001)
                continue
            try:
                line, gen = self.line_q.popleft()
            except IndexError:
                continue
            if gen != self.reset_gen:
                continue
            resp = self.handle_line(line, gen)
            if resp is not None and gen == self.reset_gen:
                self.send(resp)
                if self.trace_png and self.state == "Idle" and not self.line_q:
                    pass


def main():
    ap = argparse.ArgumentParser(description="가짜 GRBL (기계 없이 시험)")
    ap.add_argument("--port", type=int, default=2323)
    ap.add_argument("--speed", type=float, default=1.0, help="흉내 속도 배수 (10 이면 10배 빠르게)")
    ap.add_argument("--pen", choices=["servo", "z"], default="servo", help="흉내 낼 펜 펌웨어")
    ap.add_argument("--factory", action="store_true", help="GRBL 공장 기본값으로 시작 (설정 도우미 시험용)")
    ap.add_argument("--trace", help="연결이 끊길 때 그린 선을 저장할 PNG")
    a = ap.parse_args()
    settings = {}
    if not a.factory:
        import machine
        g = machine.load()["grbl"]
        settings = {int(k[1:]): float(v) for k, v in g.items()}
    fake = FakeGrbl(settings, speed=a.speed, pen=a.pen, trace_png=a.trace)
    port = fake.start(port=a.port)
    print(f"가짜 GRBL 대기 중 → socket://127.0.0.1:{port}  (펜 {a.pen}, {a.speed:g}배속)")
    print("끄려면 Ctrl+C")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        fake.close()


if __name__ == "__main__":
    main()
