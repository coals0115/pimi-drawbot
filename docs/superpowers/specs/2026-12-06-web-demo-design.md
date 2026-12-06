# 웹 체험판과 테스트 그림 프리셋 — 설계

## 왜

팀원(윈도 노트북)이 아무것도 설치하지 않고 링크 하나로 「사진 올리기 → 선 뽑기 → 가짜 기계가 그리기(멈춤·재개·취소)」를 해 보게 한다. 발표·제출 자료에도 링크를 넣는다. 시연 날에는 맥 시연판에서 버튼 하나로 검증된 그림을 고를 수 있게 프리셋을 둔다.

## 목표 / 하지 않는 것

- 목표
  - 공개 링크 하나: 프리셋 6개는 바로 뜨고, 사진을 올리면 서버에서 선을 만들어 브라우저에서 그리기를 재생한다
  - 재생에서 멈춤(바로)·이 선 끝나고 멈춤·재개·취소(펜 들고 원점), 진행률·남은 시간, 재생 속도(1배·4배·10배)
  - 맥 시연판(`app.py`)에도 같은 프리셋 6개 버튼
  - 여러 명이 동시에 써도 섞이지 않는다 (서버에 상태 없음)
  - 돈 0원 (Vercel Hobby)
- 하지 않는 것
  - 인터넷 너머에서 실제 기계 움직이기
  - 체험판에서 GRBL 프로토콜 흉내(가짜 GRBL은 로컬 시험용으로 그대로 둔다)
  - 로그인·저장·갤러리
- 실패로 보는 것
  - 체험판과 시연판의 선이 다르게 나오는 것 (같은 파이썬 코드를 써야 한다)
  - 저작권 있는 그림이 공개 레포·배포판에 들어가는 것
  - 맥 시연판·실제 기계 경로가 이번 변경으로 깨지는 것

## 제약 (공식 문서, 2026-12-06)

- Vercel Hobby: 함수 메모리 2GB / 1 vCPU 고정, 요청 최대 300초, 파이썬 묶음 500MB(압축 전), 요청 본문 4.5MB, 응답 4.5MB, 월 Active CPU 4시간
- 파이썬 함수: `api/*.py` 에 `handler`(BaseHTTPRequestHandler) 클래스, 의존성은 `requirements.txt`, 기본 Python 3.12. 정적 파일은 `public/`
- 대상 분리 모델: 처음엔 BiRefNet_lite ONNX(MIT)를 골랐으나, 1024×1024 입력이라 최대 메모리 약 7GB로 Vercel 2GB에서 죽었다(배포 실측). **U²-Net ONNX(Apache-2.0, 320×320, 176MB)로 바꿨다**: 최대 약 0.6GB·장당 1초 안쪽, 시험 그림 20장 비교에서 Apple Vision과 거의 같음
- 리눅스 패키지 실측: onnxruntime + opencv-headless + numpy + vpype + matplotlib = 519MB → vpype·matplotlib 을 서버에서 빼야 한다

## 접근 (고른 것: A)

| 안 | 내용 | 득실 |
|---|---|---|
| **A. Vercel 함수 + 브라우저 재생** | 서버는 사진 → 선·G-code·시간표 계산 한 번. 그리기 재생은 브라우저 | 0원, 같은 파이썬 코드, 동시 사용 OK. 사진 처리 실측 8-15초(처음 켜짐 포함), 대상 분리는 U²-Net(맥 Vision보다 약간 못함) |
| B. 컨테이너(Fly.io) | 지금 앱을 세션 분리해 그대로 | 코드 변경 적음. 2GB 상시면 유료 |
| C. 전부 브라우저(Pyodide) | 서버 없음 | 작업 가장 큼, 사용자 다운로드 큼 |
| D. 맥 + Cloudflare 터널 | 코드 거의 그대로 | 맥이 켜져 있어야, 주소가 매번 바뀜 |

사용자가 Vercel을 말했고 「알아서」 위임했다. A로 간다.

## 설계

### 1. 서버를 가볍게 (로컬도 같이 가벼워짐)

- **vpype 의존성 제거**: `linemerge`(끝점 잇기)와 `linesort --two-opt`를 `drawbot.py` 안에 numpy로 직접 구현한다(vpype MIT 코드 방식을 따르고 출처를 주석에 남김). 로컬·서버 결과가 같아진다
- **matplotlib 은 미리보기 PNG에만** 쓰므로 함수 안에서만 import 한다(이미 그렇다). 서버는 미리보기를 브라우저 캔버스로 그린다
- **대상 분리에 ONNX 백엔드 추가**(`segment.py`): 맥은 Apple Vision 그대로, 그 밖은 U²-Net ONNX(onnxruntime, 메모리 절약 설정). torch 백엔드는 남기되 선택 사항으로. `requirements.txt` 에서 torch 묶음을 빼 `requirements-torch.txt` 로 옮긴다 → 윈도 팀원 설치도 가벼워진다
- 모델 파일은 `models/` 에 두고 없으면 내려받는다(이미 선화 모델이 이 방식). 서버 배포 때는 빌드 폴더에 미리 넣는다

### 2. 처리 결과 형식 (서버·로컬 공통, `drawbot.result_json`)

```
{ "info": {lines, length_m, seconds, kind},
  "paper": [w, h],
  "paths": [[[x,y],...], ...],            # 미리보기용 (mm)
  "timeline": [[t, x, y, pen], ...],      # 줄마다 끝나는 시각(초)과 그 시각의 위치·펜(0/1)
  "detected": "data:image/jpeg;base64,..." }  # 찾은 대상 테두리 그림 (작게)
```
- `timeline` 은 `motion.estimate`(GRBL planner 식) 결과로 만든다. 브라우저는 이 표를 선형 보간해 재생하므로 JS로 planner를 다시 짤 필요가 없다
- 응답 4.5MB 한도: 선 수백 개 기준 수백 KB. 넘을 것 같으면 좌표를 0.1mm로 반올림한다

### 3. Vercel 체험판 (`web/`)

- `web/api/process.py`: POST 사진 바이트(브라우저가 1024px JPEG로 줄여 보냄, 4.5MB 아래) + `?mode=` → `result_json`. 모델 세션은 모듈 전역에 캐시(따뜻한 인스턴스 재사용)
- `web/public/index.html` + `player.js`: 프리셋 6개 카드(작은 그림·예상 시간), 파일 올리기, 캔버스 재생, 버튼(그리기 시작·멈춤·이 선 끝나고 멈춤·재개·취소), 재생 속도, 진행률·지난 시간·남은 시간. 투명 PNG는 흰 바탕에 얹어 보낸다
- `web/public/presets/*.json`: 맥(Apple Vision)으로 미리 계산한 결과 + 썸네일
- `tools/build_web.py`: `web/` + 필요한 파이썬 모듈(drawbot, motion, machine, lineart, segment) + 모델 2개를 `.web-build/` 로 모은다(git 무시). 배포는 그 폴더에서 `vercel deploy --prod`
- `vercel.json`: `maxDuration` 120, 시험·도구 파일 제외

### 4. 프리셋 6개 (`presets/`, 라이선스 표기)

| id | 그림 | 갈래 | 출처·라이선스 |
|---|---|---|---|
| bear | 검은 테두리 곰 캐릭터 | 테두리 캐릭터 | 직접 그림(코드로 생성) |
| cat-line | 고양이 선화 | 선 그림 | 직접 그림 |
| emoji | 3D 곰 이모지 | 테두리 없는 그림 | Microsoft Fluent Emoji, MIT |
| astronaut | 우주비행사 사진 | 실사 사람 | NASA, 공개 도메인 (scikit-image) |
| coffee | 커피잔 사진 | 실사 사물 | Rachel Michetti, CC0 (scikit-image) |
| friends | 캐릭터 셋 단체 | 긴 그림 | 직접 그림 |

`presets/LICENSES.md` 에 출처를 적는다. 치이카와·카카오프렌즈 등은 넣지 않는다.

### 5. 맥 시연판

- 프리셋 6개 버튼을 「1. 그림 올리기」 카드에 넣는다. 누르면 그 그림을 올린 것과 같게 처리한다

## 빌더가 정할 것

- 직접 그리는 캐릭터의 모양(귀엽고 테두리 판정이 맞게 나오면 된다)
- 재생 화면 세부 배치(맥 시연판 화면과 같은 모양을 따른다)
- 배포 프로젝트 이름(`pimi-drawbot-demo` 제안)

## 위험과 대비

- 묶음이 500MB를 넘으면: 모델을 빌드 폴더 대신 첫 요청 때 `/tmp`로 내려받기 → 그래도 넘으면 Large Functions(5GB 베타)
- 처리 시간이 길면: 화면에 「처리 중 (보통 20-40초)」 표시, `maxDuration` 을 300까지 올림
