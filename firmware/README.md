# firmware

`grbl-servo-uno.hex`: 아두이노 UNO 용 GRBL 1.1h 서보 펜 버전. `python flash_grbl.py` 가 이 파일을 올린다.

- 소스: [vankesteren/grbl-servo](https://github.com/vankesteren/grbl-servo) `servo` 브랜치, 커밋 `478583c245b2ce7780f3fe04e84abf4c8e778715` (GPLv3, 소스는 위 저장소) + `machine.patch`
- 이 펌웨어를 쓰는 이유
  - 펜 서보를 `M3 S<값>`(내림)·`M5`(올림)로 움직인다. 서보 신호는 확장 보드 Z+ 칸(D11)
  - 원점 찾기가 X·Y만 동시에 찾는다(`config.h` `HOMING_CYCLE_0 ((1<<X_AXIS)|(1<<Y_AXIS))`). 기본 GRBL 은 Z 스위치부터 찾아서 Z 스위치가 없는 이 기계에서는 `ALARM:9`가 난다
  - 리밋 스위치: X 는 D9(X- 칸), Y 는 D10(Y- 칸)

`machine.patch` 는 이 기계에 맞춘 두 가지를 담는다.

## 1. 펜 서보 범위 (`grbl/spindle_control.c`)

원본은 서보를 0.5ms-1.15ms(약 0-59도) 사이에서만 움직이고, 켜질 때와 `M5` 에 가장 짧은 쪽으로 보낸다. 이 기계는 날개가 서 있을 때(각도가 큰 쪽) 펜이 들리고 누울 때 내려가서, 원본 그대로면 켜자마자 펜이 종이에 찍히고 올림 자리(71도)에는 닿지 못한다. 그래서 세 줄을 바꿨다.

| 상수 | 원본 | 지금 | 뜻 |
|---|---|---|---|
| `RC_SERVO_LONG` | 17 | 19 | `M5`(펜 올림, 켤 때 자리) = 1.28ms = 서보 약 71도 |
| `RC_SERVO_SHORT` | 7 | 13 | `S1000` = 0.90ms = 서보 약 34도. 이보다 더 눕지 않는다 |
| `RC_SERVO_INVERT` | 꺼짐 | 켜짐 | S 가 커질수록 내려간다 |

- 펄스 길이 = (값 + 1) × 64µs (타이머 1/1024). 서보 각도 ≈ (펄스 − 544µs) ÷ 10.3µs (Arduino Servo 라이브러리 기준)
- S 값과 자리: `floor(19 − S × 0.006)`. S 1-166 → 18(65도), 167-333 → 17(59도), 334-500 → 16(53도), 501-666 → 15(46도), **667-833 → 14(40도, 펜 내림)**, 834-1000 → 13(34도)
- 2026-12-13 실물에서 잰 값: 펜 올림 71도, 펜 내림 39도. `machine.json` 의 `pen.down_s` 는 750
- 날개를 다시 끼우거나 펜을 바꿔 각도가 달라지면 이 세 줄을 고쳐 다시 빌드한다

## 2. Z 칸이 Y 를 따라 돈다 (`grbl/stepper.c`, `Z_SLOT_FOLLOWS_Y`)

이 기계는 Y 모터가 둘이고 둘째가 확장 보드 **Z 칸**에 꽂혀 있다. GRBL 은 Y 로 가라고 하면 Y 칸만 돌리므로, 원래는 둘째를 A 칸으로 옮기고 복제 점퍼를 끼워야 한다. 그 손작업 대신 펌웨어에서 Y 가 한 스텝 갈 때 Z 칸도 한 스텝 가게 했다.

- 두 Y 모터가 마주 보고 달려 있어서 Z 칸에는 Y 와 **반대 방향** 신호를 준다. 같은 방향으로 달린 기계면 `stepper.c` 의 방향 줄을 뒤집는다
- 원점 찾기 잠금 뒤에 넣어서 `$H` 로 원점을 찾을 때도 같이 간다
- Z 축 명령(`G1 Z…`)은 모터를 움직이지 않는다. 펜이 서보라 Z 축을 쓰지 않는다
- 둘째 Y 모터를 A 칸 + 복제 점퍼로 꽂은 기계에서는 `#define Z_SLOT_FOLLOWS_Y` 를 지운다
- 2026-12-13 실물에서 X·Y 를 같이 움직였을 때 모터 3개가 도는 것을 확인했다

## 다시 빌드하는 법 (설정을 바꿀 때만)

```bash
git clone -b servo https://github.com/vankesteren/grbl-servo
git -C grbl-servo apply ../firmware/machine.patch
arduino-cli compile --fqbn arduino:avr:uno --library grbl-servo/grbl \
  --output-dir build grbl-servo/grbl/examples/grblUpload
cp build/grblUpload.ino.hex firmware/grbl-servo-uno.hex
```

2026-12-13 arduino-cli 1.x + arduino:avr 1.8.8 로 빌드했다: 프로그램 29,696 바이트(92%), 메모리 1,633 바이트(79%).
