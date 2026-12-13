"""그리다 멈춤(ok 사라짐) 원인 가르기 시험.

같은 보드·같은 전송 방식(한 줄 보내고 ok 기다리기, ? 5Hz)으로 세 가지 묶음을 번갈아 돌리고,
ok 가 2초 넘게 안 오는 일이 어느 묶음에서 생기는지 센다.

  servo  : M3 S750 / G4 P0.15 / M5 / G4 P0.15  — 서보가 한 주기에 두 번 움직인다
  still  : M5 / G4 P0.15 / M5 / G4 P0.15       — 같은 종류·같은 박자, 서보는 안 움직인다(대조군)
  motor  : 펜 든 채 2mm 선분으로 원점 근처 20mm 사각형 돌기 — 모터(12V)만 움직인다

ok 가 안 오면 $G 를 보내 [GC:...] 의 M3/M5 로 「ok 만 사라짐」과 「줄이 통째로 안 닿음」을 가른다.
GRBL 인사(Grbl 1.1...)가 다시 오면 보드가 리셋된 것(전압 강하)으로 따로 센다.
받은 줄은 전부 원본 그대로 out/serial_test/<시각>/raw.jsonl 에 남긴다.

    python serial_test.py [--port /dev/cu.usbmodem...] [--rounds 6] [--cycles 50]
"""
import argparse, glob, json, os, queue, threading, time

import serial

BAUD = 115200
TIMEOUT = 2.0


class Link:
    def __init__(self, port, logf):
        self.ser = serial.Serial(port, BAUD, timeout=0.05)
        self.logf = logf
        self.q = queue.Queue()
        self.state, self.pos = None, None
        self.resets, self.garbled, self.status_n = 0, [], 0
        self.alive = True
        self.wlock = threading.Lock()
        self.t0 = time.time()
        threading.Thread(target=self._reader, daemon=True).start()

    def log(self, kind, **kw):
        self.logf.write(json.dumps({"t": round(time.time() - self.t0, 3), "k": kind, **kw}, ensure_ascii=False) + "\n")

    def _reader(self):
        buf = b""
        while self.alive:
            try:
                data = self.ser.read(self.ser.in_waiting or 1)
            except Exception as e:
                self.log("read_fail", err=str(e))
                self.alive = False
                return
            if not data:
                continue
            buf += data
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                self._handle(raw)

    def _handle(self, raw):
        line = raw.decode(errors="replace").strip()
        if not line:
            return
        if line.startswith("<") and line.endswith(">"):
            self.status_n += 1
            parts = line[1:-1].split("|")
            self.state = parts[0]
            for p in parts[1:]:
                if p.startswith(("MPos:", "WPos:")):
                    self.pos = p
            return
        self.log("rx", raw=repr(raw))
        if line == "ok" or line.startswith("error") or line.startswith("[GC:"):
            self.q.put(line)
        elif line.startswith("Grbl "):
            self.resets += 1
            self.q.put("RESET")
        elif line.startswith("ALARM"):
            self.q.put(line)
        elif not line.startswith(("[MSG", "[")):
            self.garbled.append(repr(raw))          # ok 도 상태도 아닌 줄 = 깨진 글자일 수 있다

    def write(self, b):
        with self.wlock:
            self.ser.write(b)

    def poller(self):
        while self.alive:
            self.write(b"?")
            time.sleep(0.2)

    def get(self, timeout):
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None


def send(link, line, expect_spindle, stats, group):
    """한 줄 보내고 ok 대기. 2초 넘으면 $G 로 진단해 기록한다. 돌려주는 값: 걸린 초"""
    while link.get(0):                              # 남은 응답 비우기(늦게 온 ok 등)
        pass
    t = time.time()
    link.write((line + "\n").encode())
    link.log("tx", line=line, g=group)
    r = link.get(TIMEOUT)
    if r == "ok":
        return time.time() - t
    if r is not None:                               # error·ALARM·RESET
        stats["other"].append({"line": line, "got": r, "g": group})
        link.log("other", line=line, got=r, g=group)
        if r == "RESET":
            time.sleep(2.5)
            link.write(b"$X\n")
            link.get(1.0)
        return time.time() - t
    # ok 가 2초 넘게 안 옴 → $G 로 진단
    state_at = link.state
    link.write(b"$G\n")
    got, end = [], time.time() + 3.0
    while time.time() < end:
        x = link.get(0.2)
        if x is None:
            if got and got[-1] == "ok" and any(g.startswith("[GC:") for g in got):
                break
            continue
        got.append(x)
    gc = next((g for g in got if g.startswith("[GC:")), "")
    words = gc[4:-1].split() if gc else []
    spindle = next((w for w in words if w in ("M3", "M4", "M5")), None)
    if expect_spindle and spindle and spindle != expect_spindle:
        verdict = "line_lost"                       # 펜 명령이 실행 안 됐다 = 줄이 통째로 안 닿음
    elif expect_spindle and spindle == expect_spindle:
        verdict = "ok_lost"                         # 실행은 됐고 ok 만 사라짐
    else:
        verdict = "unknown"                         # G4·G1 은 $G 로 못 가른다
    if "ok" in got and got.index("ok") < next((i for i, g in enumerate(got) if g.startswith("[GC:")), 99):
        verdict += "+late_ok"                       # 원래 ok 가 2초 넘어서 늦게 왔다
    ev = {"line": line, "g": group, "state": state_at, "gc": gc, "after": got, "verdict": verdict,
          "pos": link.pos, "t": round(time.time() - link.t0, 2)}
    stats["stalls"].append(ev)
    link.log("stall", **ev)
    print(f"  ! 멈춤 [{group}] {line!r} → {verdict}  ({gc})", flush=True)
    if verdict.startswith("line_lost"):            # 실제 그리기처럼 다시 보내 상태를 맞춘다
        link.write((line + "\n").encode())
        link.get(TIMEOUT)
    return time.time() - t


def block(link, group, cycles, stats):
    lat = []
    if group == "servo":
        seq = [("M3 S750", "M3"), ("G4 P0.15", None), ("M5", "M5"), ("G4 P0.15", None)]
        lines = seq * cycles
    elif group == "still":
        seq = [("M5", "M5"), ("G4 P0.15", None), ("M5", "M5"), ("G4 P0.15", None)]
        lines = seq * cycles
    else:                                           # 펜 든 채 2mm 선분으로 20mm 사각형 (motor=F2400, motorslow=F1200)
        f = 1200 if group == "motorslow" else 2400
        sq = []
        for i in range(1, 11): sq.append((f"G1 X{2*i} Y0 F{f}", None))
        for i in range(1, 11): sq.append((f"G1 X20 Y{2*i} F{f}", None))
        for i in range(9, -1, -1): sq.append((f"G1 X{2*i} Y20 F{f}", None))
        for i in range(9, -1, -1): sq.append((f"G1 X0 Y{2*i} F{f}", None))
        lines = sq * max(1, cycles // 10)
    for line, sp in lines:
        if not link.alive:
            break
        lat.append(send(link, line, sp, stats, group))
        stats["sent"][group] = stats["sent"].get(group, 0) + 1
        if line.startswith("M3"):
            stats["servo_moves"] += 1
        elif line == "M5" and group == "servo":
            stats["servo_moves"] += 1
    if group == "motor":                            # 다 그릴 때까지 기다려 다음 묶음과 섞이지 않게
        send(link, "G4 P0.01", None, stats, group)
    return lat


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--rounds", type=int, default=6)
    ap.add_argument("--cycles", type=int, default=50)
    ap.add_argument("--groups", default="servo,still,motor")
    a = ap.parse_args()
    port = a.port or sorted(glob.glob("/dev/cu.usbmodem*") + glob.glob("/dev/cu.usbserial*"))[0]
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", "serial_test", time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(d, exist_ok=True)
    logf = open(os.path.join(d, "raw.jsonl"), "w", buffering=1)
    link = Link(port, logf)
    print(f"포트 {port}, 기록 {d}", flush=True)
    r = link.get(5.0)                               # 포트를 열면 우노가 리셋돼 인사가 온다
    print(f"인사: {r}", flush=True)
    link.resets = 0
    threading.Thread(target=link.poller, daemon=True).start()
    time.sleep(1.0)
    for ln in ["$X", "G90", "G21", "M5", "G4 P0.3"]:
        link.write((ln + "\n").encode()); link.get(2.0)
    print(f"시작 상태 {link.state} {link.pos}", flush=True)

    groups = a.groups.split(",")
    stats = {"sent": {}, "stalls": [], "other": [], "servo_moves": 0}
    lat = {g: [] for g in groups}
    t_all = time.time()
    for rnd in range(a.rounds):
        for g in groups:
            t = time.time()
            lat[g] += block(link, g, a.cycles, stats)
            n_st = sum(1 for s in stats["stalls"] if s["g"] == g)
            print(f"[{rnd+1}/{a.rounds}] {g:<6} {time.time()-t:5.1f}s  누적 줄 {stats['sent'].get(g,0):5d}  멈춤 {n_st}  "
                  f"리셋 {link.resets}  깨진 줄 {len(link.garbled)}", flush=True)
            if not link.alive:
                break
    link.write(b"M5\n"); link.get(1.0)
    link.write(b"G0 X0 Y0\n"); link.get(2.0)

    def pct(v, p):
        v = sorted(v); return round(v[min(len(v) - 1, int(len(v) * p))] * 1000, 1) if v else None
    summary = {
        "port": port, "seconds": round(time.time() - t_all, 1), "sent": stats["sent"],
        "servo_moves": stats["servo_moves"],
        "stalls_by_group": {g: sum(1 for s in stats["stalls"] if s["g"] == g) for g in groups},
        "stalls": stats["stalls"], "other": stats["other"], "resets": link.resets,
        "garbled": link.garbled[:50], "status_reports": link.status_n,
        "latency_ms": {g: {"p50": pct(lat[g], .5), "p95": pct(lat[g], .95), "max": pct(lat[g], 1.0)} for g in groups},
    }
    json.dump(summary, open(os.path.join(d, "summary.json"), "w"), ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in summary.items() if k not in ("stalls", "garbled")}, ensure_ascii=False, indent=1))
    print(f"끝. 총 {summary['seconds']}초. 기록 {d}", flush=True)
    link.alive = False


if __name__ == "__main__":
    main()
