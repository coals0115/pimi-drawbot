# pimi-drawbot

사진이나 캐릭터 그림을 올리면 그릴 대상을 떼어 내 선을 뽑고, G-code로 바꿔 A4 펜 플로터(아두이노 UNO + CNC Shield + GRBL)로 그린다.

```
사진·그림 → 대상 떼어 내기 → 선 뽑기 → 종이 좌표·그리는 순서 → G-code → 아두이노(GRBL) → 펜 플로터
```

## 실행

```bash
# 맥·윈도 공통 (Python 3.11-3.13 권장)
python -m venv .venv
# 맥:    source .venv/bin/activate
# 윈도:  .venv\Scripts\activate
pip install -r requirements.txt
# 맥이면 추가 (Apple Vision으로 대상 분리, 장당 약 0.1초)
pip install -r requirements-mac.txt

python app.py                 # 웹페이지만 (G-code 파일까지 만들고 끝)
python app.py --grbl auto     # 플로터 연결. 아두이노 포트를 자동으로 찾는다
python app.py --grbl COM3     # 포트 직접 지정 (맥은 /dev/cu.usbmodem…)
python app.py --phone         # 같은 와이파이 휴대폰에서도 접속
```

브라우저에서 http://localhost:8000

명령줄로만 돌릴 때:

```bash
python drawbot.py photo.png --pick 1            # G-code와 미리보기만 만들기 (out/)
python drawbot.py photo.png --grbl auto         # 바로 그리기
python drawbot.py photo.png --outline-only      # 바깥 테두리만
python drawbot.py photo.png --color             # 색 영역 경계로
```

## 구성

| 파일 | 하는 일 |
|---|---|
| `segment.py` | 그릴 대상 떼어 내기. 맥은 Apple Vision, 그 밖은 BiRefNet_lite |
| `drawbot.py` | 선 뽑기, 종이 좌표 변환, 그리는 순서, G-code, GRBL 전송, 명령줄 실행 |
| `app.py` | 웹 화면 (사진 올리기, 그릴 방식 고르기, 미리보기, 진행률) |

## 맥과 윈도에서 다른 것 (코드는 하나)

| | 맥 | 윈도 |
|---|---|---|
| 대상 분리 | Apple Vision (OS 내장, 약 0.1초) | BiRefNet_lite (MIT). GPU(cuda)가 있으면 빠르고, 없으면 CPU라 느릴 수 있다 |
| 아두이노 포트 | `/dev/cu.usbmodem…` | `COM3` 등 |

- 대상 분리 방법은 프로그램이 켜질 때 `segment.py`가 고르고 출력한다. 강제로 고르기: 환경변수 `DRAWBOT_SEG=apple-vision | birefnet | none`
- `--grbl auto`는 이름·설명에 arduino, usbmodem, CH340 등이 들어간 포트가 하나일 때 그걸 쓴다. 못 찾거나 여러 개면 목록을 보여 주고 멈춘다

## 대상 찾기

| 설정 `DRAWBOT_DETECT` | 하는 일 |
|---|---|
| `foreground` (기본) | 종류를 안 따지고 눈에 띄는 대상을 통째로 1개. 배경이 한 색이고 속이 빈 선 그림이면 선을 그대로 따라 그린다 |
| `yolo` | YOLOv8n-seg 80종 이름으로 여러 개 (사진 속 물체를 종류로 골라야 할 때). `pip install ultralytics` 필요, AGPL-3.0 |

기본값을 전경 분리로 둔 이유: 시험 그림 14장에서 YOLO는 곰 캐릭터를 「donut」, 치이카와를 「kite」·「remote」, 커피잔 사진을 「dining table」로 잡았고 캐릭터 여러 장은 아예 못 찾았다. 전경 분리(Apple Vision)는 14장 중 13장을 깔끔하게 잡았다.

## 캐릭터 선 뽑기

검은 테두리가 있는 캐릭터는 그 테두리 선 가운데를 한 줄로 따라 그린다(`outline_ink`). 색 경계(Canny)로 뽑으면 굵은 테두리의 안쪽·바깥쪽 가장자리가 따로 잡혀 선이 두 줄로 나온다.

- 켜지는 조건: 대상 둘레의 60% 이상이 진한 선으로 둘러싸여 있고, 아주 어두운 픽셀의 37% 이상이 가는 선일 때. 실사의 그림자·검은 배경은 뭉친 덩어리라 걸러진다 (시험 14장: 캐릭터 0.45-0.89, 실사 0.26-0.28)
- 진한 선만 따라가므로 회색 무늬처럼 옅은 선은 빠진다
- 투명 배경 PNG는 흰 바탕에 얹어 읽는다

## 할 일

- 실사 사진의 선 뽑기: 지금은 색 경계(Canny)라 털·옷감 잔선이 많다 → 학습된 선화 모델로 교체
- 펜 명령(`M3 S90`)을 실제 서보 펌웨어·`$30` 설정에 맞추기
- 그리는 중 멈춤·재개 버튼, 진행률을 실제 펜 위치 기준으로
