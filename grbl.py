"""
GRBL 연결 — 그리기, 멈춤·재개·취소, 실제 펜 위치로 진행률과 남은 시간.

GRBL v1.1 위키(Interface, Commands)를 따른다.
  - 보내기: 한 줄 보내고 ok 를 기다린다 (「Simple Send-Response [Recommended]」).
    ok 는 「읽고 대기열에 넣었다」는 뜻이라, 실제로 어디까지 그렸는지는 ? 상태 조회로 본다(5Hz 이하 권장)
  - 실시간 문자(?, !, ~, Ctrl-X)는 줄바꿈 없이 아무 때나 보낸다. GRBL 이 받자마자 가로챈다
  - 취소: 움직이는 중 리셋(Ctrl-X)은 「위치 보장 못 함」 경보(ALARM:3)가 난다.
    그래서 ! 로 세운 뒤 Hold:0(다 섬)을 확인하고 리셋한다 → 위치가 남는다. 그다음 펜을 들고 원점으로
  - 멈춤 동안 펜 들기: 서보 펜이면 Hold:0 에서 0x9E(스핀들 정지)를 보낸다. 재개하면 GRBL 이 펜을 되돌리고
    잠시(기본 4초) 기다린 뒤 이어서 움직인다

포트 이름: COM3, /dev/cu.usbmodem…, 또는 가짜 GRBL 이면 socket://127.0.0.1:2323
"""
import math
import os
import queue
import re
import threading
import time

import motion

STATUS_HZ = 5                     # 위키 권장 상한
BAUD = 115200


class GrblError(RuntimeError):
    pass


def _dwell_seconds(line):
    """G4 P초 줄이면 그 초. 기다리는 동안 GRBL 은 Idle 로 보일 수 있어 멈춤 감지에서 빼 준다"""
    m = re.match(r"\s*G0?4\b.*?P\s*([0-9.]+)", line, re.I)
    return float(m.group(1)) if m else 0.0


class Grbl:
    def __init__(self, port, log=print):
        self.port = port
        self.log = log
        self.ser = None
        self.wlock = threading.Lock()
        self.acks = queue.Queue()            # ok / error:N
        self.banner = threading.Event()
        self.settings = {}
        self.status = {"state": "Unknown", "mpos": None, "wpos": None, "wco": [0.0, 0.0, 0.0], "feed": 0}
        self.last_status = 0.0
        self.alarm = None
        self.messages = []
        self.alive = False
        self.status_event = threading.Event()
        self.resets = 0                      # 「Grbl 1.1」 인사를 받은 횟수 (리셋·전원 깜빡임 감지)
        self.gc_seq = 0                      # [GC:...] 받은 횟수 (멈춤 진단에서 $G 답을 가른다)
        self.gc_line = ""
        self.garbled = 0                     # 알아볼 수 없는 줄 수 (전기 잡음으로 깨진 글자)

    # ---------------- 연결 ----------------
    def connect(self, timeout=4.0):
        import serial
        self.ser = serial.serial_for_url(self.port, baudrate=BAUD, timeout=0.05)
        self.alive = True
        threading.Thread(target=self._reader, daemon=True).start()
        # 진짜 아두이노는 포트를 열면 리셋되고 2초쯤 뒤 「Grbl 1.1」 인사를 보낸다
        if not self.banner.wait(timeout):
            self.log("GRBL 인사가 없어 리셋을 보냄")
            self.realtime(b"\x18")
            if not self.banner.wait(3.0):
                self.close()
                raise GrblError("GRBL 이 대답하지 않아요. 아두이노에 GRBL 이 없으면(다른 스케치를 올렸으면)"
                                " `python flash_grbl.py` 로 올리세요. 그래도 안 되면 포트·USB 선을 확인하세요")
        threading.Thread(target=self._poller, daemon=True).start()
        self.wait_status(2.0)
        return self

    def close(self):
        self.alive = False
        try:
            if self.ser:
                self.ser.close()
        except Exception:
            pass

    @property
    def connected(self):
        return self.alive and time.time() - self.last_status < 3.0

    # ---------------- 받기 ----------------
    def _reader(self):
        buf = b""
        while self.alive:
            try:
                # read(256) 은 256바이트가 찰 때까지 timeout 만큼 기다려 ok 가 늦게 닿는다. 와 있는 만큼만 읽는다
                data = self.ser.read(self.ser.in_waiting or 1)
            except Exception as e:
                if self.alive:                       # 우리가 닫은 게 아니면 알림 (USB 빠짐 등)
                    self.log(f"시리얼 읽기 실패: {e}")
                self.alive = False
                try:                                 # 윈도 COM 포트는 한 곳만 열 수 있어서, 다시 열 수 있게 닫는다
                    self.ser.close()
                except Exception:
                    pass
                break
            if not data:
                continue
            buf += data
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                self._handle(raw.decode(errors="ignore").strip())

    def _handle(self, line):
        if not line:
            return
        if line.startswith("<") and line.endswith(">"):
            self._parse_status(line[1:-1])
        elif line == "ok" or line.startswith("error"):
            self.acks.put(line)
        elif line.startswith("o"):
            # 깨진 ok. 12-13 실측(serial_test.py): 서보·모터가 움직일 때 보드 → PC 글자가 깨지는데,
            # ok 의 「o」는 살고 뒤(k·줄바꿈)가 깨져 「oS5」「o\xab」「okM<Idle|…>」처럼 온다.
            # GRBL 이 보내는 줄 가운데 o 로 시작하는 것은 ok 뿐이라 ok 로 받는다. 뒤에 붙은 상태 줄도 살린다
            self.acks.put("ok")
            self.garbled += 1
            self._stall_log(f"깨진 ok 살림: {line!r}")
            if "<" in line and line.endswith(">"):
                self._parse_status(line[line.index("<") + 1:-1])
        elif line.startswith("[GC:"):
            self.gc_line = line
            self.gc_seq += 1
        elif line.startswith("ALARM"):
            self.alarm = line
            self.log(f"GRBL 경보: {line}")
        elif line.startswith("Grbl "):
            self.resets += 1
            self.banner.set()
        elif line.startswith("$") and "=" in line:
            k, v = line[1:].split("=", 1)
            try:
                self.settings[int(k)] = float(v)
            except ValueError:
                pass
        elif line.startswith("["):
            self.messages.append(line)
            self.messages = self.messages[-50:]
        else:
            self.garbled += 1                    # 깨진 상태 줄 등. 원인 추적용으로 남긴다
            self._stall_log(f"알아볼 수 없는 줄: {line[:80]!r}")

    def _parse_status(self, body):
        parts = body.split("|")
        st = dict(self.status)
        st["state"] = parts[0]
        st["pins"] = ""                          # 위키: Pn 은 눌린 핀이 있을 때만 온다 (X·Y = 리밋 스위치)
        for p in parts[1:]:
            if p.startswith("Pn:"):
                st["pins"] = p[3:]
                continue
            if ":" not in p:
                continue
            k, v = p.split(":", 1)
            nums = [float(x) for x in v.split(",") if re.match(r"^-?\d+(\.\d+)?$", x)]
            if k == "MPos":
                st["mpos"], st["wpos"] = nums, None
            elif k == "WPos":
                st["wpos"], st["mpos"] = nums, None
            elif k == "WCO":
                st["wco"] = nums
            elif k == "FS" and nums:
                st["feed"] = nums[0]
                st["spindle"] = nums[1] if len(nums) > 1 else 0.0
        # 위키: WPos = MPos − WCO
        if st["mpos"] is not None:
            st["wpos"] = [m - w for m, w in zip(st["mpos"], st["wco"])]
        elif st["wpos"] is not None:
            st["mpos"] = [w + o for w, o in zip(st["wpos"], st["wco"])]
        self.status = st
        self.last_status = time.time()
        self.status_event.set()

    def _poller(self):
        while self.alive:
            self.realtime(b"?")
            time.sleep(1.0 / STATUS_HZ)

    def wait_status(self, timeout=1.0):
        self.status_event.clear()
        return self.status_event.wait(timeout)

    def wait_state(self, pred, timeout=10.0, since=None):
        """상태가 pred 를 만족할 때까지. since(시각)를 주면 그 뒤에 받은 상태만 믿는다
        (! 를 보낸 직후 들고 있는 상태는 최대 0.2초 묵은 값이라)"""
        end = time.time() + timeout
        while time.time() < end:
            fresh = since is None or self.last_status > since
            if fresh and pred(self.status["state"]):
                return True
            self.wait_status(0.5)
        return False

    # ---------------- 보내기 ----------------
    def realtime(self, b):
        with self.wlock:
            self.ser.write(b)

    def _drain_acks(self):
        while not self.acks.empty():
            self.acks.get_nowait()

    def send_line(self, line, cancel=None, timeout=None, strict=False):
        """한 줄 보내고 ok 를 기다린다. error 면 GrblError. 취소되면 None.
        strict=True(그리기 중): 기다리는 동안 경보가 나거나 GRBL 이 리셋되면(ok 가 영영 안 온다) GrblError"""
        resets = self.resets
        with self.wlock:
            self.ser.write((line.strip() + "\n").encode())
        start = sent = time.time()
        nudged, tries, gc0, late_ok = False, 0, 0, False
        while True:
            try:
                r = self.acks.get(timeout=0.05)
                if nudged:                          # 멈춤 확인($G)을 보낸 뒤 받은 답
                    if r == "ok" and self.gc_seq == gc0 and not late_ok:
                        # [GC:] 보다 먼저 온 ok = 원래 줄의 ok 가 늦게 온 것. $G 의 ok 는 아직 남았으니 더 받는다
                        late_ok = True
                        continue
                    nudged = False
                    if r == "ok":
                        if late_ok:
                            self._stall_log(f"ok 늦게 옴 → 이어감: {line}")
                            return r
                        # 기계엔 남은 줄이 없었다. 펜 명령이면 [GC:] 의 M3/M5 로 실제로 실행됐는지 본다
                        want = line.split()[0].upper() if line.split() else ""
                        if want in ("M3", "M5") and want not in self.gc_line.split():
                            self._stall_log(f"줄이 통째로 안 닿음({self.gc_line}) → 다시 보냄: {line}")
                            with self.wlock:
                                self.ser.write((line.strip() + "\n").encode())
                            sent = time.time()
                            continue
                        self._stall_log(f"ok 사라짐 → 이어감: {line}")
                        return r
                    # 반쯤 받은 줄 뒤에 $G 가 붙어 오류로 통째로 버려졌다 → 원래 줄을 다시 보낸다
                    self._stall_log(f"줄 일부 빠짐({r}) → 다시 보냄: {line}")
                    with self.wlock:
                        self.ser.write((line.strip() + "\n").encode())
                    sent = time.time()
                    continue
                if r == "ok":
                    return r
                raise GrblError(f"'{line}' → {r}{explain_error(r)}")
            except queue.Empty:
                pass
            if nudged and time.time() - nudge_t > 1.0:
                if self.gc_seq != gc0:              # [GC:] 는 왔는데 $G 의 ok 마저 깨졌다 → ok 를 받은 셈 치고 위에서 가른다
                    self.acks.put("ok")
                    continue
                nudged = False                      # $G 자체가 안 닿았다 → 다시 묻는다
            # 멈춤 감지(그리기 중): 기계는 대기(Idle)인데 답이 없다.
            # 12-13 실측(serial_test.py): 서보·모터가 움직일 때 생기는 전기 잡음으로 보드 → PC 글자가 깨져 ok 가 사라진다
            # (서보 안 움직이면 1,200줄 0번, 움직이면 36번, 모터 F2400 3.5%·F1200 1.5%). PC → 보드 쪽 오류는 3,600줄 0번.
            # 기다릴수록 펜이 종이에 멈춰 잉크가 고이니, 보낸 지 0.6초 넘었고 그 뒤 받은 상태가 Idle 이면 바로 묻는다.
            # 「\n」만 보내면 반쯤 받은 줄이 엉뚱한 좌표로 실행될 수 있어서, 줄 중간에 붙으면 반드시 오류가 나는 $G 를 보낸다
            if (strict and not nudged and time.time() - sent > 0.6 + _dwell_seconds(line)
                    and self.status.get("state") == "Idle"
                    and self.last_status > sent + 0.3 and tries < 5):
                tries += 1
                nudged, gc0, late_ok, nudge_t = True, self.gc_seq, False, time.time()
                with self.wlock:
                    self.ser.write(b"$G\n")
            if cancel is not None and cancel.is_set():
                return None
            if strict and self.alarm:
                raise GrblError(f"그리는 중 경보: {self.alarm}")
            if strict and self.resets != resets:
                raise GrblError("그리는 중 GRBL 이 리셋됐어요 (전원·USB 를 확인하세요)")
            if not self.alive:
                raise GrblError("연결이 끊겼어요")
            if time.time() - self.last_status > 3.0:
                raise GrblError("GRBL 응답이 3초 넘게 없어요 (연결 끊김?)")
            if timeout and time.time() - start > timeout:
                raise GrblError(f"'{line}' 응답 시간 초과")

    def _stall_log(self, msg):
        """멈춤에서 되살린 기록. 보드 문제인지 가르는 근거로 남긴다 (out/grbl_stall.log)"""
        self.log(f"[grbl] 멈춤 감지: {msg}")
        try:
            d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "grbl_stall.log"), "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
        except Exception:
            pass

    def command(self, line, timeout=10.0):
        """설정·조그 같은 짧은 명령"""
        self._drain_acks()
        return self.send_line(line, timeout=timeout)

    def read_settings(self):
        self.settings = {}
        self.command("$$")
        return dict(self.settings)

    def unlock(self):
        self.alarm = None
        return self.command("$X")

    def home(self, timeout=120.0):
        """$H: 리밋 스위치로 원점을 찾는다. ok 는 다 찾은 뒤에 온다 (위키)"""
        self.alarm = None
        self._drain_acks()
        try:                                    # strict: 실패 경보가 오면 ok 를 기다리지 않고 바로 알린다
            r = self.send_line("$H", timeout=timeout, strict=True)
        except GrblError as e:
            raise GrblError(f"원점 찾기 실패: {e}{explain_alarm(self.alarm)}") from None
        if self.alarm:
            raise GrblError(f"원점 찾기 실패: {self.alarm}{explain_alarm(self.alarm)}")
        return r

    def wait_idle(self, timeout=120.0):
        return self.wait_state(lambda s: s == "Idle", timeout)

    def finish_jog(self, timeout=60.0):
        """조그가 끝날 때까지 기다린다. 조그 중에는 G-code(G4 포함)가 잠겨서(error:9) finish_motion 을 못 쓴다"""
        end = time.time() + 1.0
        while time.time() < end and self.status["state"] != "Jog":     # 조그가 시작된 상태를 한 번 본다
            self.wait_status(0.3)
        return self.wait_state(lambda s: s == "Idle", timeout)

    def finish_motion(self, timeout=120.0):
        """보낸 움직임이 실제로 다 끝날 때까지 기다린다.
        위키: G4 P0.01(0보다 큰 기다림)을 넣으면 그 ok 는 앞의 움직임이 다 끝난 뒤에 온다"""
        self._drain_acks()
        return self.send_line("G4 P0.01", timeout=timeout)


def explain_error(r):
    hints = {
        "error:9": " (경보 상태라 잠겨 있어요. $X 로 풀거나 리셋하세요)",
        "error:8": " (Idle 상태에서만 되는 명령이에요)",
        "error:20": " (펌웨어가 모르는 명령이에요. 펜 명령 방식(servo/z)을 확인하세요)",
        "error:22": " (속도 F 가 없어요)",
        "error:5": " (원점 찾기가 꺼져 있어요. 설정 도우미 6번에서 켜세요)",
    }
    return hints.get(r, "")


def explain_alarm(a):
    """위키 Interface 의 경보 번호 뜻 중 원점 찾기에 관한 것"""
    hints = {
        "ALARM:6": " (원점 찾는 중 리셋됨)",
        "ALARM:8": " (스위치에서 못 떨어졌어요. 떨어지는 거리 $27 을 늘리세요)",
        "ALARM:9": " (스위치를 못 찾았어요. 스위치 선이 꽂혔는지, 스위치를 단 쪽($23)이 맞는지 보세요)",
    }
    return hints.get(a or "", "")


class Job:
    """G-code 한 벌을 그리는 작업. 진행률은 실제 펜 위치로 계산한다

    progress: 0-100, 줄마다 예상 끝 시각(motion.estimate)을 기준으로 「지금 펜이 있는 선분」까지의 비율
    remaining: 남은 예상 초. 앞부분을 그린 실제 속도로 보정한다"""

    def __init__(self, grbl, lines, cfg, on_update=None):
        self.g = grbl
        self.lines = [ln for ln in (l.strip() for l in lines) if ln]
        self.cfg = cfg
        self.on_update = on_update or (lambda job: None)
        sp = cfg["speed"]
        self.ends = motion.estimate(self.lines, accel=sp["accel"], jd=sp["junction_deviation"],
                                    max_rate=sp["travel"])
        self.total = self.ends[-1] if self.ends else 0.0
        self.segments = self._segments()
        self.state = "ready"          # ready / running / paused / cancelling / cancelled / done / error
        self.error = None
        self.acked = -1               # ok 받은 마지막 줄 번호
        self.cursor = 0               # 지금 펜이 있다고 본 줄 번호
        self.progress = 0.0
        self.remaining = self.total
        self.started = None
        self.paused_total = 0.0
        self._paused_at = None
        self.cancel_ev = threading.Event()
        self.thread = None
        # 멈춤 방식: "hold" = 바로 멈춤(! 피드 홀드), "stroke" = 지금 선을 다 그리고 펜을 든 채 멈춤
        self.measured_factor = None   # 다 그린 뒤: 실제 걸린 시간 ÷ 계산한 시간
        self.pause_kind = None
        self.pen_lifted = None        # 멈춘 동안 펜이 들렸나 (None = 아직 모름)
        self.pause_gen = 0            # 멈춤마다 1 씩. 예전 멈춤의 펜 들기 스레드가 늦게 0x9E 를 보내지 않게
        self.soft_go = threading.Event()
        self.soft_go.set()
        # 선 하나가 시작되는 줄(펜 든 이동 G0 X..). 「선 끝에서 멈춤」은 이 줄을 보내기 전에 기다린다
        self.stroke_starts = {i for i, ln in enumerate(self.lines) if ln.upper().startswith("G0 X")}
        # 실제/예상 시간 비율. machine.json 에 저장된 지난 실측값으로 시작하고, 그리는 동안 다시 잰다
        self.time_factor = float(cfg["speed"].get("time_factor", 1.0) or 1.0)

    def _segments(self):
        """줄 번호 → (시작 좌표, 끝 좌표) — 이동 줄만. 작업 좌표 기준"""
        interp = motion.Interpreter()
        seg = {}
        for i, line in enumerate(self.lines):
            try:
                for b in interp.parse(line, i):
                    if b.kind == "move" and b.length > 1e-9:
                        seg[i] = (b.start, b.end)
            except ValueError:
                pass
        return seg

    # ---------------- 조작 ----------------
    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        return self

    def pause(self, at_stroke_end=False):
        """at_stroke_end=False: 바로 멈춘다(펜이 종이 밖으로 나갈 때). 서보 펜이면 0x9E 로 펜을 든다.
        at_stroke_end=True : 지금 그리는 선을 끝내고 펜을 든 채 멈춘다. 펌웨어와 상관없이 펜이 들린다"""
        if self.state != "running":
            return False
        self._paused_at = time.time()
        self.pen_lifted = None
        self.pause_gen += 1
        if at_stroke_end:
            self.pause_kind = "stroke"
            self.soft_go.clear()
            self.state = "paused"
            threading.Thread(target=self._wait_soft_stop, daemon=True).start()
        else:
            self.pause_kind = "hold"
            self.g.realtime(b"!")
            self.state = "paused"
            pen = self.cfg["pen"]
            # 0x9E 는 펜을 M5 자리로 보낸다. up_s 를 쓰는 기계(M5 로는 덜 올라감)나 Z 펜에는 소용없다
            if pen["mode"] == "servo" and pen.get("pause_lifts_pen") and pen.get("up_s") is None:
                threading.Thread(target=self._lift_when_stopped, args=(self.pause_gen,), daemon=True).start()
            else:
                self.pen_lifted = False
        self.on_update(self)
        return True

    def _wait_soft_stop(self):
        # 보낸 줄(지금 선 + 펜 올림)을 다 그리고 Idle 이 되면 펜이 들린 채 선 것.
        # 다음 선 시작 앞까지 ok 를 받은 「뒤에」 온 상태만 믿는다 (그 전 Idle 은 펜 기다림 중일 수 있다)
        gen = self.pause_gen
        since = None
        while self.state == "paused" and self.pause_kind == "stroke" and gen == self.pause_gen:
            if since is None and self._sent_until_stroke_start():
                since = time.time()
            if since and self.g.last_status > since and self.g.status["state"] == "Idle":
                self.pen_lifted = True
                self.on_update(self)
                return
            self.g.wait_status(0.5)

    def _sent_until_stroke_start(self):
        return (self.acked + 1) in self.stroke_starts or self.acked + 1 >= len(self.lines)

    def _lift_when_stopped(self, gen):
        # 0x9E 는 Hold:0(다 선 뒤)에서만 먹는다 (위키). 펌웨어가 지원하지 않을 수 있어서, 보낸 뒤 상태의
        # 스핀들 값(FS 두 번째)이 0 이 됐는지 확인한다. 0x9E 는 켜고 끄기를 번갈아 하므로 이 멈춤에 한 번만
        t = time.time()
        if not (self.g.wait_state(lambda s: s == "Hold:0", 5.0, since=t) and self.state == "paused"
                and gen == self.pause_gen):
            return
        self.g.realtime(b"\x9e")
        sent = time.time()
        end = sent + 1.5
        while time.time() < end and self.state == "paused" and gen == self.pause_gen:
            self.g.wait_status(0.5)
            if self.g.last_status > sent and (self.g.status.get("spindle") or 0) == 0:
                self.pen_lifted = True
                self.on_update(self)
                return
        if self.state == "paused" and gen == self.pause_gen:
            self.pen_lifted = False
            self.g.log("멈춤 중 펜 들기(0x9E)가 안 먹었어요. 펜이 종이에 닿아 있을 수 있어요")
            self.on_update(self)

    def resume(self):
        if self.state != "paused":
            return False
        if self.pause_kind == "stroke":
            self.soft_go.set()
        else:
            self.g.realtime(b"~")
        if self._paused_at:
            self.paused_total += time.time() - self._paused_at
            self._paused_at = None
        self.pause_kind = None
        self.pen_lifted = None
        self.state = "running"
        self.on_update(self)
        return True

    def cancel(self):
        if self.state not in ("running", "paused"):
            return False
        self.state = "cancelling"
        self.cancel_ev.set()
        self.on_update(self)
        threading.Thread(target=self._do_cancel, daemon=True).start()
        return True

    def _do_cancel(self):
        try:
            self._stop_and_home()
            self.state = "cancelled"
        except Exception as e:
            self.error = str(e)
            self.state = "error"
        self.on_update(self)

    def _stop_and_home(self):
        """멈춤 → 다 선 것 확인 → 리셋 → (경보면 풀기) → 펜 올림 → 원점"""
        g = self.g
        t = time.time()
        g.realtime(b"!")
        # 다 설 때까지 기다린 뒤 리셋해야 위치가 남는다 (Hold:1 에서 리셋하면 ALARM:3).
        # ! 를 보낸 「뒤에」 받은 상태만 믿는다: 그 전 Idle 은 펜 기다림(G4) 중일 수 있다.
        # 진짜 GRBL 은 Idle 에서 ! 를 받아도 Hold:0 이 되므로 Idle 이 그대로 보이면 움직임이 없는 것
        stopped = g.wait_state(lambda s: s in ("Hold:0", "Idle", "Alarm"), 10.0, since=t + 0.05)
        g.banner.clear()
        g.realtime(b"\x18")
        g.banner.wait(5.0)
        time.sleep(0.2)
        g.wait_status(1.0)
        g._drain_acks()
        if g.alarm or g.status["state"] == "Alarm":
            g.log("리셋 뒤 경보 → 잠금 풀기 ($X)" + ("" if stopped else " (다 서기 전에 리셋돼 위치가 어긋났을 수 있음)"))
            g.unlock()
        import machine as M
        for ln in M.pen_up_lines(self.cfg):       # 리셋하면 서보 펜은 저절로 올라가지만 Z 펜은 아니라서
            g.command(ln)
        g.command("G90")
        g.command("G0 X0 Y0")
        g.finish_motion()
        g.wait_status(1.0)                       # 화면에 보일 위치를 새 상태로
        g.wait_status(1.0)

    # ---------------- 진행 ----------------
    def _run(self):
        g = self.g
        self.state = "running"
        self.started = time.time()
        g._drain_acks()
        if g.alarm or g.status["state"] == "Alarm":
            self.state, self.error = "error", "GRBL 이 경보 상태예요. 설정 도우미에서 잠금을 풀거나 기계를 확인하세요"
            self.on_update(self)
            return
        watcher = threading.Thread(target=self._watch, daemon=True)
        watcher.start()
        try:
            for i, line in enumerate(self.lines):
                if i in self.stroke_starts:           # 「선 끝에서 멈춤」: 다음 선으로 가기 전에 기다린다
                    while not self.soft_go.wait(0.2):
                        if self.cancel_ev.is_set():
                            return
                if self.cancel_ev.is_set():
                    return
                r = g.send_line(line, cancel=self.cancel_ev, strict=True)
                if r is None:
                    return
                self.acked = i
            # 다 보냈으면 실제로 다 그릴 때까지 기다림 (ok 는 대기열에 넣었다는 뜻일 뿐)
            while not self.cancel_ev.is_set():
                if g.status["state"] == "Idle" and self._near_end():
                    break
                if g.alarm:
                    raise GrblError(f"그리는 중 경보: {g.alarm}")
                if not g.alive or time.time() - g.last_status > 3.0:
                    raise GrblError("그리는 중 연결이 끊겼어요")
                g.wait_status(0.5)
            if not self.cancel_ev.is_set():
                self.cursor = len(self.lines) - 1
                self.progress, self.remaining = 100.0, 0.0
                if self._paused_at:                   # 다 보낸 뒤 「선 끝에서 멈춤」을 눌렀던 경우
                    self.paused_total += time.time() - self._paused_at
                    self._paused_at = None
                    self.pause_kind = None
                if self.total > 0:
                    self.measured_factor = self.elapsed() / self.total
                self.state = "done"
        except GrblError as e:
            if self.cancel_ev.is_set():
                return
            self.error = str(e)
            g.log(f"그리기 중단: {e}")
            self.state = "recovering"              # 화면은 이 동안 바쁨으로 본다 (다른 명령과 ok 가 섞이지 않게)
            self.cancel_ev.set()                   # 더 보내지 않는다
            self.on_update(self)
            try:                                   # 세우고, 펜을 들고, 원점으로 (취소와 같은 순서)
                if g.alive:
                    self._stop_and_home()
            except Exception as e2:
                g.log(f"멈추고 펜 들기 실패: {e2}")
                self.error += f" / 멈추고 펜 들기도 실패: {e2}"
            self.state = "error"
        finally:
            self.on_update(self)

    def _near_end(self):
        last = max(self.segments) if self.segments else -1
        if last < 0:
            return True
        pos = self.g.status["wpos"]
        return pos is not None and math.dist(pos[:2], self.segments[last][1][:2]) < 0.5

    def _watch(self):
        """상태 조회가 올 때마다 펜 위치 → 진행률"""
        while self.state in ("running", "paused", "cancelling", "recovering"):
            self.g.wait_status(0.5)
            self._update_progress()
            self.on_update(self)

    def _update_progress(self):
        pos = self.g.status["wpos"]
        if pos is None:
            return
        # 지금 펜이 있는 선분: cursor 부터 (ok 받은 줄 + 대기열 여유) 사이에서 가장 앞에 있는 것
        hi = min(len(self.lines) - 1, self.acked + 1)
        best = None
        for i in range(self.cursor, hi + 1):
            s = self.segments.get(i)
            if s is None:
                continue
            d, f = _point_seg(pos, s[0], s[1])
            if d < 0.3:
                best = (i, f)
                break
        if best is None:
            return
        i, f = best
        self.cursor = i
        t0 = self.ends[i - 1] if i > 0 else 0.0
        t_now = t0 + (self.ends[i] - t0) * f
        self.progress = 100.0 * t_now / self.total if self.total else 0.0
        # 남은 시간: 예상 남은 시간 × (실제 걸린 시간 ÷ 예상 걸린 시간). 앞부분이 너무 짧으면 보정 안 함
        elapsed = self.elapsed()
        ratio = elapsed / t_now if t_now > 20 else self.time_factor
        self.remaining = max(0.0, (self.total - t_now) * min(max(ratio, 0.2), 5.0))

    def elapsed(self):
        if not self.started:
            return 0.0
        paused = self.paused_total + (time.time() - self._paused_at if self._paused_at else 0.0)
        return time.time() - self.started - paused

    def wait(self, timeout=None):
        if self.thread:
            self.thread.join(timeout)
        end = time.time() + (timeout or 60)
        while self.state in ("cancelling", "recovering") and time.time() < end:
            time.sleep(0.05)
        return self.state


def _point_seg(p, a, b):
    """점 p 와 선분 ab 의 거리, 그리고 선분 위 위치 비율(0-1). 3차원(Z 포함)"""
    ax, ay, az = a
    bx, by, bz = b
    px, py, pz = (p + [0.0, 0.0, 0.0])[:3]
    dx, dy, dz = bx - ax, by - ay, bz - az
    L2 = dx * dx + dy * dy + dz * dz
    f = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy + (pz - az) * dz) / L2))
    cx, cy, cz = ax + f * dx, ay + f * dy, az + f * dz
    return math.dist((px, py, pz), (cx, cy, cz)), f
