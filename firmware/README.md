# firmware

`grbl-servo-uno.hex`: 아두이노 UNO 용 GRBL 1.1h 서보 펜 버전. `python flash_grbl.py` 가 이 파일을 올린다.

- 소스: [vankesteren/grbl-servo](https://github.com/vankesteren/grbl-servo) `servo` 브랜치, 커밋 `478583c245b2ce7780f3fe04e84abf4c8e778715` (GPLv3, 소스는 위 저장소)
- 이 펌웨어를 쓰는 이유
  - 펜 서보를 `M3 S<값>`(내림)·`M5`(올림)로 움직인다. 서보 신호는 확장 보드 Z+ 칸(D11)
  - 원점 찾기가 X·Y만 동시에 찾는다(`config.h` `HOMING_CYCLE_0 ((1<<X_AXIS)|(1<<Y_AXIS))`). 기본 GRBL 은 Z 스위치부터 찾아서 Z 스위치가 없는 이 기계에서는 `ALARM:9`가 난다
  - 리밋 스위치: X 는 D9(X- 칸), Y 는 D10(Y- 칸)
- 다시 빌드하는 법 (설정을 바꿀 때만)

```bash
git clone -b servo https://github.com/vankesteren/grbl-servo
arduino-cli compile --fqbn arduino:avr:uno --library grbl-servo/grbl \
  --output-dir build grbl-servo/grbl/examples/grblUpload
cp build/grblUpload.ino.hex firmware/grbl-servo-uno.hex
```

2026-12-12 arduino-cli 1.x + arduino:avr 1.8.8 로 빌드했다: 프로그램 29,664 바이트(91%), 메모리 1,633 바이트(79%).
