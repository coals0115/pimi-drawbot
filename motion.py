"""
G-code 읽기와 그리는 시간 계산 — 진짜 GRBL 처럼 가속·감속을 넣어 계산한다.

GRBL 은 선분마다 「출발 속도 → 최고 속도 → 도착 속도」 사다리꼴로 움직이고,
꺾이는 곳에서는 꺾인 각도만큼 속도를 줄인다(junction deviation, $11).
펜 오르내림(M3/M5)·G4 기다림 앞에서는 완전히 멈춘다.
이 파일의 계산은 GRBL planner.c 의 식을 따른다:
  꺾이는 곳 최고 속도² = 가속 × $11 × sin(θ/2) / (1 − sin(θ/2))
  뒤에서 앞으로, 앞에서 뒤로 두 번 훑어 각 선분의 출발·도착 속도를 정한다.

fakegrbl.py(가짜 GRBL)와 drawbot.py(예상 시간)가 같이 쓴다.
"""
import math
import re

_WORD = re.compile(r"([A-Z])\s*([-+]?\d*\.?\d+)")


class Block:
    """움직임 하나 또는 멈춤 하나

    kind: "move"  — 목표 좌표까지 직선 이동 (rapid=True 면 G0)
          "dwell" — 그 자리에서 seconds 동안 기다림 (G4, 펜 오르내림 포함)
          "spindle" — M3/M5/S (servo 펜). GRBL 은 이 앞에서 멈춘다
          "other" — 움직임 없음 (G21, G90 …)"""
    __slots__ = ("kind", "start", "end", "feed", "rapid", "seconds", "spindle", "line_no")

    def __init__(self, kind, line_no=-1, start=None, end=None, feed=0.0, rapid=False, seconds=0.0, spindle=None):
        self.kind, self.line_no = kind, line_no
        self.start, self.end, self.feed, self.rapid = start, end, feed, rapid
        self.seconds, self.spindle = seconds, spindle

    @property
    def length(self):
        if self.kind != "move":
            return 0.0
        return math.dist(self.start, self.end)


class Interpreter:
    """G-code 줄을 Block 으로. 상태(G90/G91, F, 위치, 스핀들)를 기억한다"""

    def __init__(self, pos=(0.0, 0.0, 0.0)):
        self.pos = list(pos)
        self.absolute = True
        self.feed = 0.0
        self.motion = 0          # 0 = G0, 1 = G1
        self.spindle_on = False
        self.s = 0.0
        self.wco = [0.0, 0.0, 0.0]   # 작업 좌표 원점 (G10 L20)

    def parse(self, line, line_no=-1):
        """한 줄 → Block 목록. 모르는 명령은 ValueError"""
        code = line.split(";")[0]
        code = re.sub(r"\(.*?\)", "", code).upper().strip()
        if not code:
            return [Block("other", line_no)]
        words = _WORD.findall(code.replace(" ", ""))
        if not words:
            raise ValueError(f"읽을 수 없는 줄: {line}")
        g = [float(v) for k, v in words if k == "G"]
        m = [int(float(v)) for k, v in words if k == "M"]
        val = {k: float(v) for k, v in words if k not in "GM"}
        out = []

        if 10 in g:                                     # G10 L20 P1 X.. Y.. : 지금 위치를 작업 좌표 X.. Y.. 로
            if val.get("L") == 20:
                for i, ax in enumerate("XYZ"):
                    if ax in val:
                        self.wco[i] = self.pos[i] - val[ax]
            return [Block("other", line_no)]
        if 21 in g:
            pass
        if 20 in g:
            raise ValueError("인치(G20)는 지원하지 않음")
        if 90 in g:
            self.absolute = True
        if 91 in g:
            self.absolute = False
        if "F" in val:
            self.feed = val["F"]
        if 4 in g:
            out.append(Block("dwell", line_no, seconds=val.get("P", 0.0)))
            return out
        if 0 in g:
            self.motion = 0
        if 1 in g:
            self.motion = 1

        if m or "S" in val:
            if "S" in val:
                self.s = val["S"]
            if 3 in m or 4 in m:
                self.spindle_on = True
            if 5 in m:
                self.spindle_on = False
            out.append(Block("spindle", line_no, spindle=(self.spindle_on, self.s)))

        if any(ax in val for ax in "XYZ"):
            target = list(self.pos)
            for i, ax in enumerate("XYZ"):
                if ax in val:
                    # 작업 좌표 → 기계 좌표 (기계 좌표 = 작업 좌표 + WCO)
                    target[i] = (val[ax] + self.wco[i]) if self.absolute else self.pos[i] + val[ax]
            if self.motion == 1 and self.feed <= 0:
                raise ValueError("G1 에 F(속도)가 없음")
            b = Block("move", line_no, start=tuple(self.pos), end=tuple(target),
                      feed=self.feed, rapid=self.motion == 0)
            self.pos = target
            out.append(b)
        if not out:
            out.append(Block("other", line_no))
        return out


def junction_speed2(u_prev, u_next, accel, jd):
    """꺾이는 곳에서 낼 수 있는 최고 속도² (mm/s)². GRBL planner.c 와 같은 식"""
    cos_theta = -(u_prev[0] * u_next[0] + u_prev[1] * u_next[1] + u_prev[2] * u_next[2])
    if cos_theta > 0.999999:            # 거의 되돌아감 → 멈춰야 함
        return 0.0
    if cos_theta < -0.999999:           # 일직선 → 제한 없음
        return float("inf")
    sin_d2 = math.sqrt(0.5 * (1.0 - cos_theta))
    return accel * jd * sin_d2 / (1.0 - sin_d2)


def unit(b):
    L = b.length
    return tuple((e - s) / L for s, e in zip(b.start, b.end))


def plan(moves, accel, jd, max_rate, entry_v=0.0):
    """이어진 이동 선분들(사이에 멈춤 없음)의 출발 속도 목록을 정한다. 마지막은 0 으로 멈춘다고 본다.
    반환: [(선분, 출발 v, 최고 v, 도착 v)] 속도 단위 mm/s"""
    n = len(moves)
    if n == 0:
        return []
    nominal = [min(b.feed if not b.rapid else max_rate, max_rate) / 60.0 for b in moves]
    units = [unit(b) for b in moves]
    # 각 선분 출발 지점의 최대 속도 (꺾이는 곳 제한)
    vmax_entry2 = [entry_v ** 2]
    for i in range(1, n):
        j2 = junction_speed2(units[i - 1], units[i], accel, jd)
        vmax_entry2.append(min(j2, nominal[i - 1] ** 2, nominal[i] ** 2))
    entry2 = list(vmax_entry2)
    # 뒤에서 앞으로: 다음 출발 속도까지 감속할 수 있어야 함
    nxt = 0.0
    for i in range(n - 1, -1, -1):
        entry2[i] = min(entry2[i], nxt + 2 * accel * moves[i].length)
        nxt = entry2[i]
    # 앞에서 뒤로: 가속 한계
    for i in range(1, n):
        entry2[i] = min(entry2[i], entry2[i - 1] + 2 * accel * moves[i - 1].length)
    out = []
    for i in range(n):
        vi = math.sqrt(entry2[i])
        vf = math.sqrt(entry2[i + 1]) if i + 1 < n else 0.0
        out.append((moves[i], vi, nominal[i], vf))
    return out


def trapezoid_time(L, vi, v, vf, a):
    """길이 L 을 출발 vi, 최고 v, 도착 vf, 가속 a 로 갈 때 걸리는 시간 (초)"""
    if L <= 0:
        return 0.0
    d1 = max(0.0, (v * v - vi * vi) / (2 * a))
    d2 = max(0.0, (v * v - vf * vf) / (2 * a))
    if d1 + d2 <= L:
        return (v - vi) / a + (v - vf) / a + (L - d1 - d2) / v
    vp = math.sqrt(max((2 * a * L + vi * vi + vf * vf) / 2, 0.0))
    return max(0.0, (vp - vi) / a) + max(0.0, (vp - vf) / a)


def estimate(lines, accel=500.0, jd=0.01, max_rate=5000.0, spindle_delay=0.0):
    """G-code 줄 목록 → 줄마다 「그 줄이 끝나는 시각」(초) 목록.
    accel 은 mm/s², max_rate 는 mm/min (GRBL $120, $110).
    spindle_delay: M3/M5 마다 GRBL 이 더 기다리는 시간 (펌웨어 설정, 기본 0)"""
    interp = Interpreter()
    ends = [None] * len(lines)
    t = 0.0
    pending = []                       # 아직 시간 계산 안 한 이어진 이동들

    def flush():
        nonlocal t
        for b, vi, v, vf in plan(pending, accel, jd, max_rate):
            t += trapezoid_time(b.length, vi, v, vf, accel)
            ends[b.line_no] = t
        pending.clear()

    for i, line in enumerate(lines):
        for b in interp.parse(line, i):
            if b.kind == "move" and b.length > 1e-9:
                pending.append(b)
            elif b.kind in ("dwell", "spindle"):
                flush()                # GRBL 은 멈춤·스핀들 앞에서 움직임을 끝낸다
                t += b.seconds + (spindle_delay if b.kind == "spindle" else 0.0)
                ends[i] = t
    flush()
    # 시각이 안 정해진 줄(움직임 없는 줄)은 앞 줄 시각을 물려받음
    last = 0.0
    for i, v in enumerate(ends):
        last = v if v is not None and v > last else last
        ends[i] = last
    return ends
