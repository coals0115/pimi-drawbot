피지컬미디어 기말프로젝트 - 사진을 펜으로 그려 주는 AI 드로잉 로봇 (pimi-drawbot)
==============================================================================

한 줄 소개
----------
사진(사람 얼굴, 캐릭터, 사물)을 올리거나 카메라로 찍으면, AI 가 사진을 깨끗한 선 그림(선화)으로
다시 그리고, 아두이노가 움직이는 A4 펜 플로터가 그 선을 실제 펜으로 종이에 그린다.

  사진 → (AI) 그릴 대상 떼어 내기 → (AI) 선화로 다시 그리기 → 선 정리·순서 → G-code
       → 아두이노 UNO(GRBL 펌웨어) → 스텝모터 3개 + 서보 펜 → 종이 위 그림

- AI 부분: 대상 분리(Apple Vision / U²-Net), 사진 → 선화(FLUX.2 klein 이미지 편집 모델, 대체로 Informative Drawings)
- IoT(아두이노) 부분: 아두이노 UNO + CNC Shield V3 + DRV8825 드라이버 + NEMA17 모터 3개 + SG90 서보(펜 올리고 내리기)
- 소프트웨어: 파이썬(웹 시연 화면, 선 처리, GRBL 통신, 설정 도우미), 시험 108개(pytest)


1. 폴더와 파일
--------------
  app.py            시연용 웹 화면 서버 (http://localhost:8000). 사진 올리기·카메라, AI 선화, 미리보기, 그리기·멈춤·재개·취소,
                    히스토리, 종이 위치 확인, 크기·서명
  ui.html           시연 웹 화면 (사진 → AI 선화 → 펜이 그릴 선 을 한 줄로 보여 줌)
  genline.py        AI 선화: 사진을 fal.ai 의 FLUX.2 klein 모델이 선화로 다시 그린다. 같은 사진은 히스토리에서 돈 없이 다시 씀
  lineart.py        AI 없이 쓰는 선화 모델(Informative Drawings ONNX)과 사진 앞단 손질(얼굴·어깨 자르기, 배경 흰색)
  segment.py        그릴 대상 떼어 내기. 맥은 Apple Vision, 그 밖은 U²-Net ONNX
  drawbot.py        선 뽑기(테두리·가운데 한 줄·AI 선화 전용 경로·사진 명암 지그재그), 종이 좌표, 선 잇기·순서, G-code,
                    예상 시간, 명령줄 실행
  motion.py         G-code 를 읽어 GRBL 과 같은 식(가속, 꺾이는 곳 감속)으로 그리는 시간을 계산
  grbl.py           아두이노(GRBL)와 USB 로 주고받기: 한 줄 보내고 ok 기다리기, 상태 조회, 멈춤·재개·취소, 진행률,
                    전기 잡음으로 응답이 깨졌을 때 되살리기
  machine.py        기계 설정 기본값(machine.json): 펜 각도, 속도·가속, 종이 크기·여백
  setup_grbl.py     조립한 날 쓰는 설정 도우미 (메뉴 1-9: 설정 넣기, 펜 맞추기, 축 방향, 거리 보정, 원점,
                    시험 그리기, 종이 네 모서리를 방향키로 찍어 그림 영역 맞추기)
  flash_grbl.py     아두이노에 GRBL 서보 펌웨어를 명령 한 줄로 올리기 (firmware/grbl-servo-uno.hex)
  firmware/         GRBL 서보 펌웨어와 우리 기계에 맞춘 패치(펜 각도·방향, 둘째 Y 모터를 Z 칸에서 Y 와 같이 돌리기)
  fakegrbl.py       가짜 GRBL. 기계 없이 그리기·멈춤·오류를 시험한다
  serial_test.py    그리다 멈춤 원인 진단 도구 (서보·모터·대조군을 번갈아 보내 응답이 깨지는 횟수를 센다)
  sketch_run.py     하드웨어 점검 스케치(sketches/: 핀 검사, 모터 시험)를 올리고 출력 읽기
  presets/          시연용 예시 그림과 출처(LICENSES.md), AI 모델 비교 예시(ai_samples/, 공개 우주인 사진)
  web/              설치 없이 쓰는 웹 체험판(https://pimi-drawbot-demo.vercel.app): 가짜 기계가 같은 계산으로 그린다
  tools/            체험판 빌드·배포, 프리셋 만들기
  tests/            시험 코드 (pytest)
  README.md         개발용 자세한 설명 (일부 내용은 이 Readme.txt 보다 이전 상태)
  PRODUCT.md, DESIGN.md   시연 화면의 목적과 디자인 기준

  ※ 용량 때문에 넣지 않은 것: AI 모델 파일(models/, 처음 실행할 때 자동으로 내려받음), 실행 결과(out/, 사람 사진 포함)


2. 설치 (맥 기준, Python 3.11-3.13)
-----------------------------------
  python3 -m venv .venv
  source .venv/bin/activate
  pip install -r requirements.txt
  pip install -r requirements-mac.txt        # 맥: Apple Vision 으로 대상 분리

  AI 선화(FLUX.2 klein)를 쓰려면 fal.ai API 키가 필요하다(장당 약 15원):
  export FAL_KEY=키값                         # 또는 맥 키체인 항목 fal-api-key
  키가 없으면 AI 없이 쓰는 선화 모델(Informative Drawings)과 다른 그리기 방식은 그대로 된다.


3. 실행
-------
  python app.py --grbl auto      # 플로터 연결(아두이노 포트 자동 찾기) 후 브라우저에서 http://localhost:8000
  python app.py --grbl fake      # 기계 없이 가짜 기계로 연습
  pytest tests                   # 시험 108개

  기계를 처음 연결할 때:
  python flash_grbl.py           # 1. 아두이노에 GRBL 서보 펌웨어 올리기 (이미 있으면 넘어감, arduino-cli 필요)
  python setup_grbl.py           # 2. 설정 도우미 (메뉴 2 권장 설정 → 3 펜 → 4 방향 → 9 종이 범위)
  python app.py --grbl auto      # 3. 시연 화면

  그리기 순서: 12V 전원을 먼저 꽂는다 → 펜을 종이 그림 영역 왼쪽 아래(원점)에 둔다 → 서버를 켠다
             → 사진 올리기 → 「종이 위치 확인」으로 테두리를 펜 든 채 한 바퀴 → 「그리기 시작」
  ※ 이 보드는 서버가 연결될 때마다 그 순간 펜 자리를 원점으로 잡는다(원점 스위치를 쓰지 않음).


4. 동작 원리 요약
-----------------
  (1) 대상 분리: 배경을 지우고 그릴 대상만 남긴다. 사람 사진이면 얼굴을 찾아 얼굴·어깨로 자른다
      (종이 위 얼굴이 작으면 펜 굵기 때문에 눈·코가 뭉개지기 때문).
  (2) 선화: 처음에는 선을 「찾는」 모델(Informative Drawings)과 규칙 기반 선 따기를 썼지만, 사진이 지저분하면
      선도 지저분했다. 그래서 이미지 생성 모델이 사진을 「깨끗한 선화로 다시 그리게」 바꿨다.
      모델 8개(FLUX.2 klein, Nano Banana 2/Pro, Seedream 4/4.5, Qwen, Kontext, GPT-Image-2)를
      펜으로 그려질 모습까지 같은 조건으로 비교해, 가장 싸고 빠르고 없는 것을 지어내지 않는 FLUX.2 klein 을 골랐다.
      프롬프트에는 「사람」「안경」 같은 대상 단어를 넣지 않는다(넣었더니 안경 없는 사진에 안경을 그렸다).
  (3) 선 처리: 선화를 1픽셀 뼈대로 만들어 선 가운데를 한 줄로 따라간다. 계단 모양을 펴고, 끝이 붙은 선은 잇고,
      펜 든 이동이 짧은 순서로 정렬한다(선 잇기·two-opt 직접 구현).
  (4) G-code 와 시간 계산: 펜 내림(M3 S750) → 선 그리기(G1) → 펜 올림(M5). GRBL 과 같은 식으로 시간을 계산하고,
      실제로 다 그릴 때마다 「실제 ÷ 계산」 비율을 저장해 다음 예상 시간을 맞춘다(실제와 4-7% 차이).
  (5) 보내기: GRBL 위키 권장대로 한 줄 보내고 ok 를 기다린다. 진행률은 0.2초마다 받는 실제 펜 위치로 계산한다.
      서보·모터가 움직일 때 생기는 전기 잡음으로 응답(ok)이 깨지는 것을 실험으로 확인해(서보 움직임 600줄 중 14번,
      서보 안 움직임 600줄 중 0번), 깨진 응답을 알아보고 0.6초 안에 이어 그리게 했다.


5. 직접 만든 것과 가져다 쓴 것
------------------------------
  직접 만든 것: 이 폴더의 파이썬·HTML·JS 코드 전부(웹 화면, 선 처리, 경로 최적화, GRBL 통신과 복구, 시간 계산,
                가짜 GRBL, 설정 도우미, 펌웨어 올리기 도구, 진단 도구, 시험), 펌웨어 패치(firmware/machine.patch)
  가져다 쓴 것:
  - GRBL 서보 펌웨어: vankesteren/grbl-servo (GPLv3) https://github.com/vankesteren/grbl-servo
  - Informative Drawings (CVPR 2022) ONNX 변환본: Kazuhito00/Informative-Drawings-ONNX-Sample (MIT)
  - U²-Net 가중치: rembg 배포본 (Apache-2.0)
  - FLUX.2 klein 4B edit: fal.ai API 로 호출 (모델 파일은 포함하지 않음)
  - Apple Vision(맥 OS 내장), OpenCV, NumPy, onnxruntime, pyserial, svgelements
  - 예시 그림 출처와 라이선스: presets/LICENSES.md
