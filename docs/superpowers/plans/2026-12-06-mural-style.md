# Mural 방식 선 품질 개선 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** SVG 올리기, 그림 선 매끈하게, 명암 지그재그 방식을 시연판·체험판에 넣는다.

**Architecture:** `drawbot.py` 에 세 함수(`svg_paths`, `smooth_mm`, `zigzag_paths`)를 더하고 `build` 가 kind·mode 로 고른다. 업로드 경로(`app.py`, `web/api/process.py`, `web/public/index.html`)는 SVG 를 알아보게 한다.

**Tech Stack:** Python 3.12, numpy, opencv, svgelements(MIT), 바닐라 JS

**Spec:** `docs/superpowers/specs/2026-12-06-mural-style-design.md`

## Global Constraints
- Mural·Potrace 코드 복사 금지
- 서버 requirements 에 `svgelements` 추가만 허용(순수 파이썬)
- 매끈하게: 0.4mm 다시 찍기, σ 0.5mm, kind ∈ {character, lineart, illustration, vector} 만
- 지그재그: 줄 간격 2.5mm, 진폭 최대 1.1mm, 마루 간격 0.8mm, 거의 흰 구간은 펜 듦
- 커밋마다 바로 push. 시험: `<venv>/bin/python -m pytest tests -q -p no:cacheprovider`

## Review Focus
1. 깨진 SVG·빈 SVG → 400 「그릴 선이 없어요」 또는 「읽지 못했어요」 (Task 1 시험)
2. SVG 가 `<?xml ...?>` 머리나 BOM 으로 시작 → SVG 로 알아봄 (Task 1 시험)
3. 매끈하게가 작은 눈(지름 3mm) 동그라미를 망가뜨리지 않음 (Task 2 시험: 반지름 변화 < 0.15mm)
4. 지그재그에서 마스크 밖(배경)은 그리지 않음 (Task 3 시험)
5. 체험판에서 SVG 를 올리면 JPEG 로 줄이지 않고 그대로 보냄 (Task 4 브라우저 확인)

---

### Task 1: SVG 읽기
**Files:** Modify `drawbot.py`(`is_svg`, `svg_paths`, `build_svg`), `requirements.txt`, `web/requirements.txt`; Test `tests/test_svg.py`
**Interfaces:** Produces `is_svg(data: bytes) -> bool`, `svg_paths(data: bytes) -> list[(np.ndarray Nx2 px, closed: bool)]`, `result_json_svg(data: bytes, cfg=None) -> dict`(result_json 과 같은 키, kind `vector`, detected = SVG 를 흰 바탕에 그린 미리보기)
- [ ] 시험: 원 하나·사각형 하나·변환(`transform="translate(10,0)"`) 있는 SVG → 경로 3개 이상, 원 경로 점이 반지름 ±1% 안. `<?xml` 머리·BOM 있는 SVG 도 `is_svg` True. `b"<svg></svg>"` → `result_json_svg` 가 RuntimeError("그릴 선")
- [ ] 실패 확인 → 구현(svgelements `SVG.parse`, 각 `Shape` 를 `Path(shape)` 로, 길이/0.5 단위 개수로 `point()` 샘플, 서브패스마다 나눔, 보이지 않는(stroke·fill 둘 다 none) 요소 제외) → 통과 → 커밋·push

### Task 2: 그림 선 매끈하게
**Files:** Modify `drawbot.py`(`smooth_mm`, `build`); Test `tests/test_drawbot.py`
**Interfaces:** Produces `smooth_mm(path: np.ndarray, closed: bool, step=0.4, sigma=0.5) -> np.ndarray`
- [ ] 시험: 계단 모양 원(반지름 1.5mm, 0.2mm 격자로 반올림) → 매끈하게 뒤 반지름 표준편차가 줄고 평균 반지름 변화 < 0.15mm, 열린 선 양 끝점 유지
- [ ] 구현 → build 에서 kind 가 그림 갈래면 to_mm 뒤 적용(닫힌 선은 처음·끝 점이 같으면 닫힌 것으로) → 치이카와 결과를 눈으로 비교 → 커밋·push

### Task 3: 명암 지그재그
**Files:** Modify `drawbot.py`(`zigzag_paths`, `extract_paths`/`build` 에 mode `zigzag`); Test `tests/test_drawbot.py`
**Interfaces:** Produces `zigzag_paths(img, mask, cfg=None) -> list[np.ndarray mm]`; `build(img, obj, "zigzag")`
- [ ] 시험: 왼쪽 반 검정·오른쪽 반 흰색 그림, 마스크 전체 → 선이 왼쪽 반에만 있고 진폭 > 0.8mm. 마스크 밖은 선 없음
- [ ] 구현: 대상 상자를 종이에 맞추는 to_mm 과 같은 배율로, 2.5mm 간격 가로줄마다 0.4mm 간격으로 밝기 표본 → 어둠 d∈[0,1](감마 1) → 진폭 1.1·d mm, 0.8mm 마다 위·아래 번갈아. d<0.06 구간은 펜 듦(선 끊기). 줄마다 방향 번갈아(뱀 모양) → 우주비행사·커피잔 눈으로 확인 → 커밋·push

### Task 4: 화면·서버·프리셋
**Files:** Modify `app.py`, `web/api/process.py`, `web/public/index.html`, `tools/make_presets.py`, `web/vercel.json` 그대로; Test `tests/test_web_api.py`, `tests/test_app.py`
- [ ] 시험: `process_bytes(svg 바이트, "detail")` → 200, kind `vector`. `process_bytes(png, "zigzag")` → 200. app 에서 SVG 업로드(handle_upload) → state detected/ready
- [ ] 구현: 두 업로드 경로에서 `is_svg` 면 SVG 처리. 라디오에 「명암 지그재그 (사진에 어울림)」. 체험판 `shrink` 는 SVG 면 건너뜀(`image/svg+xml`). `make_presets` MODES 에 zigzag. 시험 SVG `presets/heart-star.svg`(직접 만든 것)를 프리셋 하나 대신? → 아니, 프리셋 6개 유지, SVG 는 업로드로만
- [ ] 프리셋 다시 계산 → 전체 시험 → 커밋·push → 빌드·배포 → 배포본에 SVG·지그재그 요청 확인 → 브라우저 확인

### Task 5: 최종 검토와 기록
- [ ] 새 리뷰어(opus)로 전체 변경 검토 → Critical/Important 고침
- [ ] README·허브 노트·핸드오프 「현재 상태」 고침, vault 커밋
