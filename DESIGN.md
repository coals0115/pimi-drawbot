---
name: Drawbot
description: 사진을 AI가 선화로 다시 그리고, 펜 플로터가 그 선을 종이에 옮기는 시연용 조작 화면
colors:
  red: "#d1261d"
  red-deep: "#ae1d16"
  red-tint: "#fbeceb"
  ink: "#15181d"
  ink-soft: "#2b3038"
  mute: "#5b626c"
  faint: "#6b727c"
  ground: "#eceff2"
  paper: "#ffffff"
  line: "#d7dbe1"
  line-soft: "#e6e9ed"
  todo: "#c9ced6"
  ok: "#1d7f48"
  warn: "#a86a0b"
  err: "#b42318"
  bar-text-soft: "#c9cfd7"
  bar-border: "#3b414b"
  chip-on-bg: "#123d27"
  chip-on-text: "#7fe0a6"
  chip-off-bg: "#4a1c19"
  chip-off-text: "#ffb4ad"
  chip-alarm-bg: "#4d3608"
  chip-alarm-text: "#ffd27a"
typography:
  status:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"Apple SD Gothic Neo\", \"Malgun Gothic\", system-ui, sans-serif"
    fontSize: "21px"
    fontWeight: 700
    letterSpacing: "-0.015em"
  brand:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"Apple SD Gothic Neo\", \"Malgun Gothic\", system-ui, sans-serif"
    fontSize: "19px"
    fontWeight: 700
    letterSpacing: "-0.01em"
  title:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"Apple SD Gothic Neo\", \"Malgun Gothic\", system-ui, sans-serif"
    fontSize: "18px"
    fontWeight: 700
    letterSpacing: "-0.015em"
  action:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"Apple SD Gothic Neo\", \"Malgun Gothic\", system-ui, sans-serif"
    fontSize: "16px"
    fontWeight: 700
  body:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"Apple SD Gothic Neo\", \"Malgun Gothic\", system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.45
    fontFeature: "\"tnum\""
  subtitle:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"Apple SD Gothic Neo\", \"Malgun Gothic\", system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 700
  label:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"Apple SD Gothic Neo\", \"Malgun Gothic\", system-ui, sans-serif"
    fontSize: "13px"
    fontWeight: 400
  caption:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"Apple SD Gothic Neo\", \"Malgun Gothic\", system-ui, sans-serif"
    fontSize: "12px"
    fontWeight: 400
rounded:
  xs: "4px"
  sm: "8px"
  md: "10px"
  pill: "99px"
spacing:
  2xs: "6px"
  xs: "8px"
  sm: "10px"
  md: "14px"
  lg: "18px"
components:
  top-bar:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
    padding: "10px 20px"
  top-bar-button:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.line-soft}"
    rounded: "{rounded.sm}"
    padding: "6px 10px"
    typography: "{typography.label}"
  top-bar-button-attention:
    backgroundColor: "{colors.red}"
    textColor: "{colors.paper}"
    rounded: "{rounded.sm}"
    padding: "6px 10px"
  chip-connected:
    backgroundColor: "{colors.chip-on-bg}"
    textColor: "{colors.chip-on-text}"
    rounded: "{rounded.pill}"
    padding: "4px 10px"
  chip-disconnected:
    backgroundColor: "{colors.chip-off-bg}"
    textColor: "{colors.chip-off-text}"
    rounded: "{rounded.pill}"
    padding: "4px 10px"
  chip-alarm:
    backgroundColor: "{colors.chip-alarm-bg}"
    textColor: "{colors.chip-alarm-text}"
    rounded: "{rounded.pill}"
    padding: "4px 10px"
  button-primary:
    backgroundColor: "{colors.red}"
    textColor: "{colors.paper}"
    rounded: "{rounded.md}"
    padding: "11px 22px"
    typography: "{typography.action}"
  button-primary-hover:
    backgroundColor: "{colors.red-deep}"
    textColor: "{colors.paper}"
  button-stop:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
    rounded: "{rounded.md}"
    padding: "11px 22px"
    typography: "{typography.action}"
  button-stop-hover:
    backgroundColor: "{colors.ink-soft}"
    textColor: "{colors.paper}"
  button-secondary:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "10px 16px"
    typography: "{typography.body}"
  button-armed:
    backgroundColor: "{colors.warn}"
    textColor: "{colors.paper}"
    rounded: "{rounded.md}"
  pill:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.pill}"
    padding: "5px 11px"
  pill-selected:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
    rounded: "{rounded.pill}"
    padding: "5px 11px"
  panel:
    backgroundColor: "{colors.paper}"
    rounded: "{rounded.md}"
    padding: "14px"
  frame:
    backgroundColor: "{colors.paper}"
    rounded: "{rounded.sm}"
  progress-track:
    backgroundColor: "{colors.line-soft}"
    rounded: "{rounded.xs}"
    height: "8px"
  progress-fill:
    backgroundColor: "{colors.red}"
    height: "8px"
---

# Design System: Drawbot

## Overview

**Creative North Star: "제도판 위의 잉크"**

밝은 강의실에서 여러 사람이 한 화면을 같이 보는 조작 도구다. 바탕은 옅은 회색 제도판이고, 그 위에 흰 종이 패널이 놓이고, 글자와 선은 거의 검은 잉크로 쓴다. 색은 거의 없다. 빨강 하나가 「지금 누를 것」과 「펜이 지금 있는 곳」을 가리키고, 나머지는 잉크의 진하기 차이로 위계를 만든다.

화면의 주인공은 오른쪽 무대의 변환 줄(사진 → AI 선화 → 펜이 그릴 선)이다. 관객은 이 세 칸을 보고 무슨 일이 일어나는지 이해하고, 조작하는 사람은 왼쪽 열에서 사진·방식·종이 배치를 고른다. 맨 위 검은 막대는 기계 상태를 늘 보여 줘서, 화면 어디를 보고 있든 플로터가 연결됐는지·경보인지 알 수 있다.

밀도는 조작 도구답게 촘촘하지만, 관객이 읽어야 하는 것(상태 문장, 진행 숫자, 변환 줄)만 크게 쓴다. 그리는 동안에는 화면이 스스로 집중 모드로 바뀌어 종이 미리보기가 무대 대부분을 차지한다.

**Key Characteristics:**
- 옅은 회색 바탕 + 흰 종이 패널 + 거의 검은 잉크. 그림자 없이 1px 선으로 나눈다
- 빨강은 행동 신호: 주 버튼, 펜 위치 점, 진행 막대, 포커스 링
- 늘 보이는 검은 위 막대에 기계 상태 칩
- 상태마다 주 버튼은 하나
- 되돌릴 수 없거나 돈이 드는 버튼은 4초 안에 두 번 누르기
- 1280×720 프로젝터에서 A4 미리보기가 잘리지 않게 캔버스가 화면 높이에 맞춰진다

## Colors

잉크와 종이, 그리고 빨강 하나. 회색 단계는 모두 약간 푸른 기운(hue 약 257)이 있는 차가운 회색이다.

### Primary
- **제도용 빨강** (red): 「그리기 시작」 주 버튼, 캔버스 위 펜 위치 점(펜 내림은 채운 점, 펜 올림은 테두리만), 진행 막대 채움, 키보드 포커스 링, 글자 선택, 라디오·체크박스 강조색, 위 막대의 「경보 풀기」「다시 연결」. 모두 「지금 여기를 보거나 누르라」는 뜻이다.
- **짙은 빨강** (red-deep): 주 버튼 hover, 사진을 끌어다 놓을 때 드롭 영역 글자.
- **옅은 빨강** (red-tint): 사진을 끌어다 놓을 때 드롭 영역 바탕. 이것 말고 쓰는 곳이 없다.

### Neutral
- **잉크** (ink): 본문 글자, 위 막대 바탕, 「멈춤」「재개」 버튼, 선택된 알약·세그먼트·히스토리 칸, 캔버스에 이미 그린 선.
- **옅은 잉크** (ink-soft): 버튼·칸 hover 테두리, 아이콘, 「멈춤」 hover.
- **흐린 글자** (mute): 보조 설명, 작은 제목, 숫자 줄의 단위 글자.
- **더 흐린 글자** (faint): 빈 자리 안내 문구, 변환 줄의 화살표, 「멈춤 상태」 점.
- **제도판** (ground): 페이지 바탕.
- **종이** (paper): 패널·버튼·프레임·캔버스 바탕.
- **선** (line) / **옅은 선** (line-soft): 패널·버튼 테두리 / 접는 영역 구분선, 진행 막대 바탕.
- **그릴 선** (todo): 캔버스에서 아직 안 그린 선, 대기 상태 점.

### Status
- **완료 초록** (ok): 준비됨·완료 상태 점, 「뽑아 둔 것 있음 · 무료」 표시.
- **작업 주황** (warn): 작업 중 상태 점(깜박임)과 두 번 누르기 대기(armed) 버튼 바탕. 주 버튼 빨강과 구별되게 주황으로 둔다.
- **오류 빨강** (err): 오류 상태 점과 상태 문장, 「취소」 글자.
- **위 막대 칩 색** (chip-on / chip-off / chip-alarm): 검은 막대 위에서만 쓰는 어두운 바탕 + 밝은 글자 짝. 연결됨 초록, 끊김 빨강, 경보 주황.

### Named Rules
**The 빨강은 행동 Rule.** 빨강은 누를 것, 펜이 있는 곳, 얼마나 왔는지(진행 막대), 키보드가 있는 곳(포커스)에만 쓴다. 제목·장식·구분선에는 쓰지 않는다. 한 상태에서 채운 빨강 버튼은 하나뿐이다.

**The 잉크 위계 Rule.** 강조는 색이 아니라 잉크 진하기(ink → ink-soft → mute → faint)와 굵기로 만든다. 선택 상태도 잉크로 채워서 표시한다(알약·세그먼트·히스토리 칸).

**The 캔버스는 실제 잉크 Rule.** 미리보기 캔버스는 이미 그린 선을 ink, 아직 안 그린 선을 todo로, 실제 펜 굵기 그대로 그린다. 종이 위 모습이 화면과 같아야 관객이 비교할 수 있다.

## Typography

**Body Font:** 시스템 글꼴 (-apple-system, Apple SD Gothic Neo, 그 밖에 Malgun Gothic, system-ui)

**Character:** 한 가족 글꼴로 크기와 굵기만 바꾼다. 숫자는 모두 고정폭 숫자(tabular-nums)라서 진행률·시간·남은 시간이 바뀌어도 글자가 흔들리지 않는다.

### Hierarchy
- **Status** (status): 무대 맨 위 상태 문장. 관객이 읽는 가장 큰 글자다. 오류면 err 색.
- **Brand** (brand): 위 막대의 「Drawbot」. 옆에 13px 설명이 붙는다.
- **Title** (title): 왼쪽 패널 제목(「1. 사진 올리기」 등).
- **Action** (action): 주 버튼(「그리기 시작」)과 「멈춤」「재개」. 진행 숫자 줄의 숫자도 18px 굵게.
- **Body** (body): 기본 본문, 보조 버튼, 숫자 줄의 단위 글자.
- **Subtitle** (subtitle): 변환 줄 세 칸의 제목(「사진」「AI가 그린 선화」「펜이 그릴 선」).
- **Label** (label): 위 막대 글자, 라디오·체크박스 줄(13.5px), 세그먼트 글자.
- **Caption** (caption): 패널 제목 옆 보조 글, 작은 소제목, 힌트, 범례(12-12.5px). 히스토리 칸과 세그먼트 보조 글은 11-11.5px까지 내려간다.

### Named Rules
**The 관객 글자 Rule.** 관객이 프로젝터로 읽어야 하는 것은 상태 문장(21px), 진행 숫자(18px), 변환 줄 제목(14px)뿐이다. 조작하는 사람만 보는 설명은 작게 둬도 되지만, 관객이 읽을 내용을 작은 글자에 넣지 않는다.

## Layout

두 열 격자다. 왼쪽 조작 열은 340px 고정, 오른쪽 무대는 남은 폭을 다 쓴다(열 사이 18px, 페이지 여백 18px 20px, 최대 폭 1480px 가운데 정렬). 왼쪽 열 패널 사이는 14px, 패널 안 여백 14px, 요소 사이 간격은 6·8·10px을 주로 쓴다.

무대는 위에서부터 상태 줄 → 진행 막대 → 숫자 줄 → 동작 버튼 줄 → 「그리기 전에」 단계 안내 → 변환 줄 순서다. 변환 줄은 세 칸과 그 사이 28px 화살표 칸으로, 비율은 1 : 1 : 1.35(펜이 그릴 선이 가장 넓다). 사진·선화 프레임은 3:4 비율이다.

**집중 모드.** 그리는 중·멈춤·취소 중·완료 상태에서는 변환 줄 비율이 0.55 : 0.55 : 2로 바뀌어 종이 미리보기가 무대를 차지하고, 앞의 두 칸은 작은 참고 그림이 된다. 이때 「그리기 전에」 안내는 자리는 남기고 보이지만 않게 해서(visibility) 무대가 위아래로 튀지 않는다.

**프로젝터 맞춤.** 캔버스는 칸 폭뿐 아니라 창 높이에서 위 막대와 그 위 요소를 뺀 높이에도 맞춰 크기를 정한다(폭 180-560px, A4 비율 유지). 1280×720 프로젝터에서도 A4 전체와 원점의 펜 점이 스크롤 없이 보인다.

**좁은 화면.** 1180px 아래에서는 변환 줄이 두 칸 격자가 되고 화살표가 빠지며 종이 칸이 아래 한 줄을 다 쓴다. 980px 아래에서는 두 열이 한 열로 쌓인다. 위 막대는 늘 화면 위에 붙어 있다(sticky).

## Elevation & Depth

평평하다. 패널·버튼·프레임은 그림자 없이 1px 테두리와 바탕 차이(제도판 위의 흰 종이)로만 나눈다. 그림자를 받는 것은 미리보기 캔버스 하나다. 실제 A4 종이가 제도판 위에 놓인 것처럼 보이게 하려고, 아주 옅은 두 겹 그림자를 준다.

### Shadow Vocabulary
- **종이 들림** (`box-shadow: 0 1px 2px rgba(20,24,29,.06), 0 6px 18px rgba(20,24,29,.08)`): 펜이 그릴 선 캔버스에만.
- **선택 테두리** (`box-shadow: 0 0 0 1px var(--ink)`): 선택된 히스토리 칸의 테두리를 2px처럼 두껍게 하는 용도. 깊이가 아니라 선택 표시다.

### Named Rules
**The 종이만 뜬다 Rule.** 그림자는 종이 미리보기에만 준다. 패널·버튼·카드에 그림자를 더하면 종이가 더 이상 화면에서 유일한 「물건」이 아니게 된다.

## Shapes

부드럽게 둥근 모서리. 큰 덩어리(패널, 주·보조 버튼, 드롭 영역, 세그먼트, 「다시 뽑기」)는 md, 작은 덩어리(위 막대 버튼, 예시 그림 칸, 히스토리 칸, 사진·선화 프레임, 입력칸, 카메라 미리보기)는 sm, 종이 캔버스·진행 막대·키 모양(kbd)은 xs, 상태 칩·알약 버튼은 pill. 썸네일 이미지 자체는 5px로 칸보다 한 단계 작게 깎는다.

드롭 영역만 1.5px 점선 테두리를 쓴다. 「방식」 카드와 히스토리 칸은 1.5px 실선, 나머지는 1px 실선이다. 아이콘은 18px 선 아이콘(선 굵기 1.8, 둥근 끝)으로 직접 그린 인라인 SVG다.

## Components

### Buttons
조용한 흰 버튼 사이에 주 버튼 하나만 채운 색이다.
- **Shape:** md 모서리.
- **Primary** (button-primary): 빨강 채움, 흰 글자, 16px 굵게. 그리기 전 「그리기 시작」, 다 그린 뒤 「새 그림」. 다 그린 뒤에는 「그리기 시작」이 「같은 그림 다시 그리기」로 바뀌며 흰 보조 버튼 모양(primary ghost)으로 내려간다.
- **Stop** (button-stop): 잉크 채움, 흰 글자, 주 버튼과 같은 크기. 그리는 중 「멈춤」, 멈춘 뒤 「재개」. 그리는 동안 이것이 그 상태의 주 버튼이다.
- **Secondary** (button-secondary): 흰 바탕, 1px 선 테두리, 15px. hover에 테두리만 ink-soft로 진해진다. 「종이 위치 확인」「이 선 끝나고 멈춤」「G-code 받기」.
- **Danger:** 흰 보조 버튼에 err 글자와 옅은 빨강 테두리. 「취소」.
- **Armed** (button-armed): 두 번 누르기의 첫 번째 누름 뒤 상태. warn(주황) 채움에 흰 굵은 글자, 버튼 글자가 「한 번 더 누르면 …」으로 바뀐다. 4초 안에 다시 안 누르면 원래 모양과 글자로 돌아간다.
- **Disabled:** 불투명도 0.4, 커서 기본.
- **Focus:** 모든 요소에 빨강 2px 포커스 링, 2px 띄움.

### 두 번 누르기 (twoStep)
되돌릴 수 없거나 돈이 드는 동작은 브라우저 확인창 대신 같은 버튼을 4초 안에 한 번 더 누르게 한다. 확인창은 시연 화면을 가리기 때문이다. 쓰는 곳: 「취소」, 다 그린 뒤 「같은 그림 다시 그리기」, Nano Pro 모델로 처음 뽑기(약 210원), Nano Pro로 「다시 뽑기」. 같은 사진으로 이미 뽑아 둔 모델은 돈이 안 들어서 한 번에 실행되고, 버튼에 「뽑아 둔 것 있음 · 무료」를 ok 색으로 보여 준다.

### 상태마다 주 버튼 하나
동작 줄의 버튼은 상태에 따라 나타나고 사라진다. 준비됨: 「그리기 시작」(빨강) + 「종이 위치 확인」. 그리는 중: 「멈춤」(잉크) + 「이 선 끝나고 멈춤」 + 「취소」. 멈춤: 「재개」(잉크) + 「취소」. 완료·취소됨: 「새 그림」(빨강) + 「같은 그림 다시 그리기」(흰색). 그리는 중과 멈춤 상태에서는 버튼 옆에 키 안내(Space 멈춤·재개, Esc 바로 멈춤)가 kbd 모양으로 나온다. 키보드는 글자 입력칸에 있을 때는 동작하지 않는다.

### Chips
- **Style:** 검은 위 막대 위의 pill. 어두운 바탕 + 밝은 글자 + 8px 점. 13px 굵게.
- **State:** 연결됨(chip-connected), 연결 안 됨(chip-disconnected), 경보(chip-alarm). 칩 옆에 기계 상태를 한국어로 옮긴 글(「대기 · 펜 올림」)과 좌표가 붙는다.

### Pills / Segments (선택 버튼 묶음)
- **Pill:** 흰 바탕 1px 테두리 pill, 12.5px. 선택되면 잉크 채움 흰 글자. 그림 크기, 선 굵기, 여러 대상 고르기(이건 sm 모서리)에 쓴다.
- **Segment:** 두 칸이 붙은 md 상자. 각 칸에 40px 샘플 그림 + 모델 이름 + 가격·시간. 선택 칸은 잉크 채움.

### Cards / Containers
- **Corner Style:** md (panel).
- **Background:** 종이 흰색, 제도판 위에 놓인다.
- **Shadow Strategy:** 없음 (Elevation & Depth 참고).
- **Border:** 1px 선.
- **Internal Padding:** 14px. 무대 패널만 16px 18px 18px.
- 패널 머리는 18px 제목 + 오른쪽 끝 12px 흐린 보조 글이 같은 기준선에 놓인다.

### Inputs / Fields
- **Style:** 흰 바탕, 1px 선 테두리, sm 모서리, 14px. 서명 입력칸 하나.
- **Focus:** 기본 외곽선 대신 테두리를 ink-soft로 진하게.
- **Disabled:** 옅은 회색 바탕(#f6f7f8), faint 글자.
- 라디오·체크박스는 브라우저 기본 모양에 강조색만 빨강.

### Navigation (위 막대)
- 잉크 바탕, 화면 위에 붙어 있음. 왼쪽 「Drawbot」+ 한 줄 설명, 오른쪽 상태 칩과 기계 버튼(펜 올리기·펜 내리기·원점으로). 기계 버튼은 투명 바탕 + 어두운 테두리, hover에 살짝 밝은 바탕. 연결이 끊기거나 경보가 나면 해당 복구 버튼(「다시 연결」「경보 풀기」「원점 찾기」)이 빨강 채움으로 나타난다.
- 그리지 않을 때 기계에 문제가 있으면, 무대 상태 문장도 그 문제를 먼저 말한다(err 색, 빨강 점).

### 변환 줄 (Signature Component)
사진 → AI 선화 → 펜이 그릴 선의 세 칸. 칸마다 14px 굵은 제목 + 옆에 작은 흐린 정보(모델 이름, 「A4 · 펜 0.5mm 그대로」). 앞 두 칸은 3:4 흰 프레임에 그림을 contain으로 담고, 비어 있으면 가운데에 흐린 안내 문구. AI가 그리는 동안 선화 프레임에 흰색-옅은 회색 빛이 지나가는 반짝임(shimmer, 1.2초 반복)과 「AI가 그리는 중...」. 마지막 칸은 실제 펜 굵기로 그린 A4 캔버스와 범례(그린 선·그릴 선·펜). 칸 사이는 흐린 화살표.

### 상태 줄과 진행 막대
11px 상태 점(대기 todo, 작업 중 warn 깜박임, 준비·완료 ok, 멈춤 faint, 오류 err) + 21px 상태 문장. 아래 8px 진행 막대(옅은 선 바탕, 빨강 채움, 폭 바뀜 0.3초 ease-out). 그 아래 숫자 줄: 그리기 전에는 예상 시간·선 개수·길이, 그리는 중에는 진행률·지난 시간·남은 시간.

### 움직임
움직임은 상태를 알리는 데만 쓴다: 작업 중 점 깜박임(1초), AI 생성 중 반짝임(1.2초), 진행 막대 늘어남(0.3초), 접는 영역 화살표 회전과 드롭 영역 색 바뀜(0.15초). 움직임 줄이기 설정이면 깜박임과 반짝임을 끈다.

## Do's and Don'ts

### Do:
- **Do** 상태마다 채운 주 버튼을 하나만 둔다. 시작·새 그림은 빨강, 멈춤·재개는 잉크.
- **Do** 되돌릴 수 없거나 돈이 드는 동작은 두 번 누르기(4초)로 막고, 첫 누름 뒤 버튼 글자에 결과와 비용을 쓴다(「한 번 더 누르면 약 210원으로 뽑아요」).
- **Do** 기계 상태는 늘 위 막대에 두고, 기계 문제는 무대 상태 문장에서도 먼저 말한다.
- **Do** 그리는 동안에는 종이 미리보기를 무대 중심으로 키우고, 자리를 바꾸는 요소는 visibility로 숨겨 레이아웃이 튀지 않게 한다.
- **Do** 미리보기 크기를 창 높이에도 맞춰, 1280×720 프로젝터에서 A4 전체가 스크롤 없이 보이게 한다.
- **Do** 숫자는 고정폭 숫자로, 기계 원어(Idle, Alarm)는 한국어로 옮겨 보여 준다.

### Don't:
- **Don't** 빨강을 제목·장식·구분선에 쓰지 않는다. 행동·펜 위치·진행·포커스 전용이다.
- **Don't** 브라우저 확인창(confirm, alert)을 쓰지 않는다. 시연 화면을 가린다.
- **Don't** 종이 캔버스 말고 다른 곳에 그림자를 넣지 않는다.
- **Don't** 관객이 읽어야 할 내용을 12px 이하 보조 글에 넣지 않는다.
- **Don't** 그리는 중·완료 상태에서 주 버튼 두 개를 동시에 채운 색으로 두지 않는다.
