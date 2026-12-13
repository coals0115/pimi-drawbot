"""
기계 설정 — 펜 명령, 속도, 종이 크기를 한 파일(machine.json)에 모은다.

조립한 날 바뀌는 숫자(펜 높이, 속도, 종이 위치)는 코드가 아니라 machine.json 만 고치면 된다.
setup_grbl.py(처음 설정 도우미)가 시험해 본 값을 여기에 써 준다.

펜 방식 두 가지 (서보 펜 GRBL 펌웨어가 크게 두 갈래라서)
  "servo" : M3 S<값> 으로 내리고 M5 로 올린다 (vankesteren/grbl-servo 계열).
            S 값과 펄스 폭의 관계가 $30(최대 S)에 달려 있어서, $30 을 바꾸면 pen.down_s 도 같이 본다.
  "z"     : Z 좌표로 올리고 내린다 (bdring/Grbl_Pen_Servo 계열). Z>0 이 올림. M3/M5 는 아무 일도 안 한다.
"""
import copy
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.environ.get("DRAWBOT_MACHINE", os.path.join(HERE, "machine.json"))

DEFAULTS = {
    "pen": {
        "mode": "servo",          # "servo" 또는 "z"
        "down_s": 1000,           # servo: 펜 내림 S 값 ($30=1000 일 때 가장 크게 내림)
        "up_s": None,             # servo: None 이면 M5 로 올림. 값이 있으면 M3 S<up_s>
        "z_up": 5.0,              # z: 펜 올림 높이 mm
        "z_down": 0.0,            # z: 펜 내림 높이 mm
        "z_speed": 2000,          # z: 펜 오르내림 속도 mm/min
        "down_delay": 0.15,       # 펜이 종이에 닿을 때까지 기다리는 시간 (초)
        "up_delay": 0.15,         # 펜이 다 올라갈 때까지 기다리는 시간 (초)
"fill_lines": True,       # 굵은 선을 원본 굵기만큼 채워 그리기. False 면 모든 선을 가운데 한 줄로만 (빠름)
                "pause_lifts_pen": True,  # 멈춤 동안 펜을 들어 잉크 번짐을 막기 (servo 만, GRBL 0x9E)
        "width_mm": 0.3,          # 펜 선 굵기 mm. 「사진 그대로」 방식이 줄 간격·명암을 이 값으로 맞춘다.
                                  # 가늘수록 사진이 정교해지고 오래 걸린다 (0.2mm 펜·A4 사진 약 1시간 반)
    },
    "speed": {
        "draw": 3000,             # 그릴 때 mm/min (F 값). GRBL $110/$111 보다 크면 GRBL 이 깎는다
        "travel": 5000,           # 펜 든 이동 mm/min. G0 은 GRBL 최대 속도($110)로 가므로 시간 계산용
        "accel": 500,             # 가속 mm/s² (GRBL $120/$121 과 같게). 시간 계산용
        "junction_deviation": 0.01,   # GRBL $11. 꺾이는 곳 속도 계산용
        "time_factor": 1.0,       # 실제 걸린 시간 ÷ 계산한 시간. 진짜 기계로 다 그릴 때마다 저절로 갱신된다
    },
    "paper": {
        "width": 210,             # 종이 크기 mm (A4 세로)
        "height": 297,
        "margin": 15,             # 여백 mm
        "bottom_extra": 0,        # 아래쪽에만 더 비울 mm. 종이 아래를 클립·못으로 고정해 펜이 부딪힐 때 (12-13: 20)
    },
    "homing": {                   # 리밋 스위치로 원점 찾기 ($H). setup_grbl.py 6번이 켠다
        "enabled": False,         # True 면 켤 때마다 $H 로 같은 자리를 찾는다 (GRBL 은 $H 전까지 잠김)
        "x_side": "left",         # X 스위치가 달린 쪽: left(종이 왼쪽) / right
        "y_side": "front",        # Y 스위치가 달린 쪽: front(몸 쪽, 종이 아래) / back
    },
    "grbl": {                     # setup_grbl.py 가 「권장 설정 넣기」에서 쓰는 값 (기계 설계 README 기준)
        "$100": 5, "$101": 5,     # 스텝/mm: 200스텝 ÷ (GT2 20T × 2mm) = 5. DRV8825 점퍼 없음(풀스텝, 12/12 결정).
                                  # 점퍼 3개(1/32)를 X·Y·A 칸에 꽂으면 160. 정확한 값은 setup_grbl.py 5번 거리 보정으로
        "$110": 5000, "$111": 5000,
        "$120": 500, "$121": 500,
        "$32": 0,                 # 레이저 모드 끔 (서보 포크는 0 이어야 M3 S 가 먹는다)
        "$30": 1000,              # 최대 S. servo 방식 pen.down_s 계산의 기준
    },
}


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load(path=None):
    """machine.json 을 읽어 기본값 위에 덮는다. 파일이 없으면 기본값"""
    path = path or PATH
    data = {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    return _merge(DEFAULTS, data)


def save(cfg, path=None):
    path = path or PATH
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
        f.write("\n")


def homing_settings(cfg):
    """원점 찾기에 쓰는 GRBL 설정 (위키 Configuration $22-$27, $130-$131).
    GRBL 은 기본으로 + 방향(오른쪽·몸에서 먼 쪽)에서 스위치를 찾는다. 반대쪽에 달았으면 $23 에서 그 축을 뒤집는다"""
    h = cfg["homing"]
    mask = (1 if h["x_side"] == "left" else 0) | (2 if h["y_side"] == "front" else 0)
    return {
        "$22": 1,                 # 원점 찾기 켬
        "$23": mask,              # 찾는 방향 뒤집기 (1=X, 2=Y)
        "$24": 100,               # 스위치를 찾은 뒤 천천히 다시 댈 때 mm/min
        "$25": 1000,              # 스위치를 찾아 갈 때 mm/min
        "$26": 25,                # 스위치 떨림 무시 ms (위키: 5-25ms 면 충분)
        "$27": 2,                 # 찾은 뒤 스위치에서 떨어지는 거리 mm (스위치가 확실히 풀리게)
        "$130": 400, "$131": 450, # 찾아 가는 최대 거리 = 1.5 × 이 값 (X·Y 로드 길이)
    }


def pen_down_lines(cfg):
    p = cfg["pen"]
    if p["mode"] == "z":
        cmd = [f"G1 Z{p['z_down']:.2f} F{p['z_speed']:.0f}"]
    else:
        cmd = [f"M3 S{p['down_s']:g}"]
    return cmd + ([f"G4 P{p['down_delay']:.2f}"] if p["down_delay"] > 0 else [])


def pen_up_lines(cfg):
    p = cfg["pen"]
    if p["mode"] == "z":
        cmd = [f"G0 Z{p['z_up']:.2f}"]
    elif p["up_s"] is None:
        cmd = ["M5"]
    else:
        cmd = [f"M3 S{p['up_s']:g}"]
    return cmd + ([f"G4 P{p['up_delay']:.2f}"] if p["up_delay"] > 0 else [])
