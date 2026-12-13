# pimi-drawbot

사진이나 캐릭터 그림을 올리면 그릴 대상을 떼어 내 선을 뽑고, G-code로 바꿔 A4 펜 플로터(아두이노 UNO + CNC Shield + GRBL)로 그린다. 그리는 동안 멈춤·재개·취소가 되고, 진행률과 남은 시간은 실제 펜 위치로 계산한다.

```
사진·그림 → 대상 떼어 내기 → 선 뽑기 → 종이 좌표·선 정리·순서 → G-code → 아두이노(GRBL) → 펜 플로터
```

## 체험판 (설치 없이)

**https://pimi-drawbot-demo.vercel.app** — 프리셋 6개를 고르거나 내 그림을 올리면, 화면 속 가짜 기계가 실제 기계와 같은 순서·시간 계산으로 그린다. 멈춤·이 선 끝나고 멈춤·재개·취소, 재생 속도를 바꿀 수 있다.

- 서버(Vercel 파이썬 함수)는 사진 한 장을 「선 + 시간표」로 바꾸는 일만 한다(`web/api/process.py`). 그리기 재생은 브라우저가 한다(`web/public/player.js`). 서버에 상태가 없어 여러 명이 동시에 써도 섞이지 않는다
- 사진 처리는 보통 10-20초(처음 켜질 때 포함). 대상 분리는 U²-Net(맥 시연판은 Apple Vision이라 조금 더 깔끔하다)
- 다시 배포: `python tools/make_presets.py`(맥에서, 프리셋 다시 계산할 때) → `python tools/build_web.py` → `vercel deploy --prod --cwd .web-build`
- 이 컴퓨터에서 띄워 보기: `python tools/serve_web.py` → http://localhost:8100

## 설치

```bash
# 맥·윈도 공통 (Python 3.11-3.13)
python -m venv .venv
# 맥:    source .venv/bin/activate
# 윈도:  .venv\Scripts\activate
pip install -r requirements.txt
# 맥이면 추가 (Apple Vision으로 대상 분리, 장당 약 0.1초)
pip install -r requirements-mac.txt
```

## 시연 (웹 화면)

```bash
python app.py --grbl auto          # 플로터 연결. 아두이노 포트를 자동으로 찾는다
python app.py --grbl COM3          # 포트 직접 지정 (맥은 /dev/cu.usbmodem…)
python app.py --grbl fake          # 기계 없이 가짜 GRBL로 연습
python app.py                      # 플로터 없이 G-code 파일까지만
```

브라우저에서 http://localhost:8000

1. 그림 파일을 올린다 → 그릴 대상을 찾고 미리보기와 예상 시간이 나온다
2. 그리는 방식을 고른다 (사진 그대로(기본: 명암을 선 밀도로, 펜 굵기는 `machine.json` 의 `pen.width_mm`) / 안쪽 선까지 / 바깥 테두리만 / 색 영역 경계)
3. 「그리기 시작」 → 종이 그림 위에 그린 선은 검게, 펜 위치는 빨간 점으로 실시간 표시
4. 멈추기는 두 가지
   - 「멈춤」: 바로 선다 (펜이 종이 밖으로 나갈 때). 서보 펜이면 펜을 든다. 펌웨어가 펜 들기를 지원하지 않으면 화면에 「펜이 종이에 닿아 있어요」가 뜬다
   - 「이 선 끝나고 멈춤」: 지금 선을 다 그리고 펜을 든 채 선다. 펌웨어와 상관없이 펜이 들린다
5. 「재개」 · 「취소」(펜을 들고 원점으로). 그리는 중 오류가 나도 같은 순서로 펜을 들고 원점으로 간다

진짜 기계로 다 그릴 때마다 「실제 걸린 시간 ÷ 계산한 시간」을 `machine.json`(`speed.time_factor`)에 저장해, 다음 그림부터 예상 시간이 실제에 맞아 간다.

## 기계 연결하기 (USB 하나)

맥(또는 윈도)과 아두이노를 USB 선으로 잇고, 아래 셋을 순서대로 실행한다. 아두이노 IDE 는 쓰지 않는다(열려 있으면 닫는다. 포트를 한 프로그램만 쓸 수 있다).

```bash
python flash_grbl.py               # 1. 아두이노에 GRBL 서보 버전 올리기. 이미 있으면 그냥 넘어간다
python setup_grbl.py               # 2. 처음 한 번 설정 (아래 메뉴 1-8)
python app.py --grbl auto          # 3. 웹 화면 → 「원점 찾기」 → 그림 올리고 「그리기 시작」
```

- 1번은 다른 스케치(서보 각도 맞추기 등)를 올려 GRBL 이 지워졌을 때 필요하다. `python flash_grbl.py --check` 는 올리지 않고 지금 상태만 본다
- 1번에는 `arduino-cli` 가 필요하다(맥 `brew install arduino-cli`, 윈도 `winget install ArduinoSA.CLI`). 아두이노 IDE 2 가 깔려 있으면 그 안의 것을 쓴다
- 2번을 실행했는데 GRBL 이 대답하지 않으면, 2번이 1번을 할지 먼저 묻는다
- GRBL 을 새로 올리면 설정이 기본값으로 돌아간다. 2번의 메뉴 2(권장 설정)부터 다시 넣는다

## 하드웨어 점검 (모터가 안 돌 때)

GRBL 없이 아두이노에 점검용 스케치(`sketches/`)를 올리고 출력을 바로 읽는다. 컴파일·올리기·시리얼 읽기를 명령 하나로 한다.

```bash
python sketch_run.py pin_test      # STEP/DIR 핀 D2-D7 이 켜지는지 검사. BAD 가 있으면 끝 상태 2
python sketch_run.py motor_test    # X·Y·Z 칸 모터를 같이 돌린다 (설정은 .ino 맨 위)
python sketch_run.py --no-upload --read 10   # 지금 올라간 스케치 출력만 읽기
```

- `pin_test` 에서 BAD 가 나오면 그 핀이 GND 에 붙어 있다. 쉴드 → 드라이버 → 아두이노 순으로 빼며 다시 돌리면 어디서 붙었는지 나온다(2026-12-12 에 이렇게 아두이노 D6 고장을 찾았다)
- 이 스케치를 올리면 GRBL 이 지워진다. 그리기 전에 `python flash_grbl.py`

## 조립한 날: 처음 설정

```bash
python setup_grbl.py               # 메뉴 순서대로
```

| 메뉴 | 하는 일 |
|---|---|
| 1. 상태·설정 보기 | `$$`로 지금 설정을 읽는다. 경보 상태면 풀어 준다 |
| 2. 권장 설정 넣기 | `$100/$101=5` 스텝/mm(드라이버 점퍼 없음·풀스텝. 점퍼 3개면 160), `$110/$111=5000` 최대 속도, `$120/$121=500` 가속, `$32=0` 레이저 모드 끔, `$30=1000` |
| 3. 펜 맞추기 | 펜 방식(servo/z)을 고르고, 값을 바꿔 가며 올림·내림을 시험해 `machine.json`에 저장 |
| 4. 축 방향 확인 | +X·+Y로 10mm 움직여 보고, 반대로 가면 `$3`(방향 뒤집기)를 고친다 |
| 5. 거리 보정 | 100mm 움직여 자로 잰 값으로 `$100`·`$101`을 고친다 |
| 6. 리밋 스위치·원점 찾기 | 스위치를 손으로 눌러 상태(`Pn:X`·`Pn:Y`)에 보이는지 확인하고, 단 쪽(left/right, front/back)을 고르면 `$22=1`·`$23` 등을 넣고 `$H`로 원점을 찾는다 |
| 7. 종이 원점 맞추기 | 키(w/a/s/d)로 펜을 종이 왼쪽 아래 모서리로 옮겨 원점으로 저장 (`G10 L20`, 전원을 꺼도 남는다) |
| 8. 시험 그리기 | 종이 여백에 네모와 대각선을 그리고, 걸린 시간을 예상과 비교 |

기계에 맞는 숫자(펜 값, 속도, 종이 크기·여백)는 모두 `machine.json`에 있다. 코드를 고칠 필요가 없다.

### 리밋 스위치 (원점 찾기)

리밋 스위치 2개가 있으면 전원을 켤 때마다 펜이 같은 자리(원점)를 스스로 찾는다. 그래서 7번에서 한 번 저장한 종이 원점이 다음에도 그대로 맞는다.

- 배선: 스위치 다리 C·NO 두 가닥을 확장 보드 오른쪽 긴 핀 줄에 꽂는다. X 스위치는 `X-` 칸(D9), Y 스위치는 `Y-` 칸(D10)이다. 흰 핀이 신호, 검은 핀이 GND이고, 스위치는 방향이 없다 ([GRBL 위키 Connecting Grbl](https://github.com/gnea/grbl/wiki/Connecting-Grbl))
- 펌웨어: vankesteren/grbl-servo 는 X·Y만 동시에 찾는다(`HOMING_CYCLE_0`). 기본 GRBL 은 Z 부터 찾아서 Z 스위치가 없으면 `ALARM:9`가 난다
- 원점 찾기를 켜면(`$22=1`) GRBL 은 켤 때마다 잠긴다. 웹 화면의 「원점 찾기」 버튼이 펜을 들고 `$H`를 보낸다
- `machine.json`의 `homing`: `enabled`, `x_side`(left·right), `y_side`(front·back). GRBL 은 기본으로 + 쪽(오른쪽·몸에서 먼 쪽)에서 스위치를 찾고, 반대쪽에 달았으면 `$23`로 그 축을 뒤집는다

### 펜 방식 두 가지

서보 펜 GRBL 펌웨어는 크게 두 갈래라 둘 다 지원한다.

| `pen.mode` | 펌웨어 예 | 펜 내림 | 펜 올림 |
|---|---|---|---|
| `servo` | vankesteren/grbl-servo 계열 | `M3 S<down_s>` | `M5` |
| `z` | bdring/Grbl_Pen_Servo 계열 | `G1 Z<z_down>` | `G0 Z<z_up>` |

`servo` 방식에서 S 값은 `$30`(최대 S)에 대한 비율로 펄스가 정해진다. 기본 `$30=1000`이면 `M3 S90`은 `M5`와 같은 펄스라 펜이 내려가지 않는다. 설정 도우미 3번으로 실제로 닿는 값을 찾는다.

## 기계 없이 시험

```bash
python fakegrbl.py --speed 10              # 가짜 GRBL 서버 (socket://127.0.0.1:2323)
python app.py --grbl socket://127.0.0.1:2323
python drawbot.py photo.png --grbl fake --fake-speed 20   # 명령줄로 그려 보고, 그린 선을 out/*_fake_trace.png 로
pytest tests                               # 연결·멈춤·재개·취소·진행률·설정 도우미 시험
```

가짜 GRBL은 GRBL 1.1처럼 대답한다: `ok`/`error`, 상태 조회, 계획 대기열(15칸), 가속·감속, 멈춤·재개, 움직이는 중 리셋하면 경보(`ALARM:3`), 서보 펜 펄스 계산, 조그.

## 명령줄로만

```bash
python drawbot.py photo.png --pick 1            # G-code와 미리보기만 (out/)
python drawbot.py photo.png --grbl auto         # 바로 그리기 (Ctrl+C = 취소)
python drawbot.py photo.png --outline-only      # 바깥 테두리만
python drawbot.py photo.png --color             # 색 영역 경계로
```

## 구성

| 파일 | 하는 일 |
|---|---|
| `segment.py` | 그릴 대상 떼어 내기. 맥은 Apple Vision, 그 밖은 U²-Net ONNX (torch 판 BiRefNet 은 선택) |
| `lineart.py` | 실사 사진 → 선 그림 (Informative Drawings ONNX, 처음 쓸 때 `models/`에 내려받음) |
| `drawbot.py` | 선 뽑기, 종이 좌표, 선 정리·순서, G-code, 예상 시간, 명령줄 실행 |
| `machine.py` | 기계 설정(`machine.json`): 펜 명령, 속도, 종이 |
| `motion.py` | G-code 읽기와 GRBL식 시간 계산(가속, 꺾이는 곳 감속) |
| `grbl.py` | GRBL 연결: 보내기, 상태 조회, 멈춤·재개·취소, 진행률·남은 시간 |
| `fakegrbl.py` | 가짜 GRBL (기계 없이 시험) |
| `setup_grbl.py` | 조립한 날 처음 설정 도우미 |
| `flash_grbl.py` | 아두이노에 GRBL 서보 버전 올리기 (`firmware/grbl-servo-uno.hex`) |
| `app.py` | 시연용 웹 화면 (프리셋 6개 버튼 포함) |
| `presets/` | 시험 그림 6장과 출처(`LICENSES.md`) |
| `web/` | 체험판 (서버 함수, 화면, 재생기, 미리 처리한 프리셋) |
| `tools/` | 프리셋 만들기, 체험판 빌드·로컬 실행 |

## 어떻게 동작하나

### 선 뽑기

| 그림 종류 (자동 판단) | 선 뽑는 방법 |
|---|---|
| 검은 테두리가 있는 캐릭터 | 테두리 선 가운데를 한 줄로 따라간다. 색 경계로 뽑으면 굵은 테두리의 안쪽·바깥쪽이 따로 잡혀 두 줄이 된다 |
| 속이 빈 선 그림 | 선을 그대로 따라간다 |
| 실사 사진 | 선화 모델(Informative Drawings, MIT). 진한 선에 이어진 옅은 선까지 남겨 얼굴처럼 옅게 그린 곳도 살린다 |
| 테두리 없는 그림 | 색 경계 |

대상 찾기는 종류를 안 따지는 전경 분리가 기본이다(`DRAWBOT_DETECT=yolo`로 YOLO 80종도 쓸 수 있다). 시험 그림 14장에서 YOLO는 곰 캐릭터를 「donut」, 치이카와를 「kite」로 잡았고, 전경 분리(Apple Vision)는 13장을 깔끔하게 잡았다.

### 그리는 시간 줄이기 (그림 모양은 그대로)

- 픽셀을 따라 걸은 선의 계단을 1.5픽셀 범위에서 편다. GRBL은 꺾일 때마다 속도를 줄이므로 시간만 늘고 선이 삐뚤빼뚤해진다
- 끝점이 0.3mm 안으로 붙은 선은 이어서 한 번에 그린다 (vpype `linemerge`)
- 원점에서 가까운 선부터 greedy로 순서를 정하고 two-opt로 다듬는다 (vpype `linesort --two-opt`). 펜 든 이동이 가장 짧은 쪽을 쓴다
- 시험 그림 14장 예상 합계: 24분 10초 → 20분 11초

### GRBL과 주고받기 (GRBL v1.1 위키 기준)

- 한 줄 보내고 `ok`를 기다린다 (위키 권장 「Simple Send-Response」). `ok`는 「대기열에 넣었다」는 뜻이라 실제로 어디까지 그렸는지는 `?` 상태 조회(초당 5번)로 받은 펜 위치로 계산한다
- 취소는 `!`(멈춤) → 다 선 것(`Hold:0`) 확인 → 리셋(Ctrl-X) 순서다. 움직이는 중에 리셋하면 위치를 못 믿는다는 경보(`ALARM:3`)가 나기 때문이다. 그다음 펜을 들고 원점으로 간다
- 멈춤 동안 서보 펜은 `0x9E`(멈춤 중 스핀들 끄기)로 펜을 들어 잉크 번짐을 막는다. 재개하면 GRBL이 펜을 되돌리고 잠시 기다린 뒤 이어서 그린다
- 예상 시간은 GRBL planner의 식(가속, 꺾이는 곳 감속, `M3`/`M5`·`G4` 앞에서 정지)으로 계산하고, 그리는 중에는 앞부분의 실제 속도로 남은 시간을 보정한다

## 맥과 윈도에서 다른 것 (코드는 하나)

| | 맥 | 윈도 |
|---|---|---|
| 대상 분리 | Apple Vision (OS 내장, 약 0.1초) | U²-Net ONNX (Apache-2.0, 장당 1초 안쪽, 처음 쓸 때 약 176MB 내려받음). `requirements-torch.txt` 를 깔면 BiRefNet torch 판도 쓸 수 있다 |
| 아두이노 포트 | `/dev/cu.usbmodem…` | `COM3` 등 |

- 강제로 고르기: `DRAWBOT_SEG=apple-vision | onnx | birefnet | none`
- `--grbl auto`는 이름·설명에 arduino, usbmodem, CH340 등이 들어간 포트가 하나일 때 그걸 쓴다. 못 찾거나 여러 개면 목록을 보여 주고 멈춘다. 호환 보드(CH340)는 맥에서 드라이버가 필요할 수 있다
