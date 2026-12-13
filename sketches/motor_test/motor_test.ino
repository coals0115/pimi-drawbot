// 피미 하드웨어 점검용 (GRBL 아님)
// X, Y, Z 칸 모터 3개를 같은 속도로 돌린다. ONE_WAY=true면 +방향으로만, false면 +8cm -> -8cm 반복.
// 리밋 스위치가 하나라도 눌리면 3개 모두 즉시 멈추고, 리셋 버튼을 누를 때까지 안 움직인다.
//
// CNC Shield V3 핀 (보드에 고정된 배선)
//   X: STEP D2, DIR D5   Y: STEP D3, DIR D6   Z: STEP D4, DIR D7   EN: D8 (LOW = 켜짐)
//   리밋: X+/X- 칸 = D9, Y+/Y- 칸 = D10, Z+/Z- 칸 = D11
// 리밋 스위치는 칸의 신호핀과 GND 사이 (NO 단자). 눌리면 LOW.

const int X_STEP = 2, X_DIR = 5;
const int Y_STEP = 3, Y_DIR = 6;
const int Z_STEP = 4, Z_DIR = 7;
const int EN_PIN = 8;

// 서보가 Z+(D11)에 꽂혀 있으므로 D11은 읽지 않는다.
const int LIMIT_PINS[] = {9, 10};
const int N_LIMITS = sizeof(LIMIT_PINS) / sizeof(LIMIT_PINS[0]);

// 속도: 모터 기준(풀스텝 200스텝 = 1바퀴). 200 = 초당 1바퀴 (GT2 20T면 40mm/s)
const unsigned long STEPS_PER_SEC = 200;  // 초당 1바퀴 (약 4cm/s)

// 칸마다 드라이버 밑 점퍼(M0·M1·M2) 수가 달라서, 같은 속도로 돌리려면 칸별로 신호를 몇 배 보낸다.
// 점퍼 없음 = 1, DRV8825 점퍼 3개 = 32. 한 칸만 느리거나 떨기만 하면 그 칸 배수를 32로 올려 본다.
const unsigned long X_MICRO = 1;
const unsigned long Y_MICRO = 1;
const unsigned long Z_MICRO = 1;
// 한 방향으로 가는 시간. 2000ms = 2바퀴 = 80mm.
const unsigned long MOVE_MS = 2000;

// true면 방향을 바꾸지 않고 + 방향으로만 계속 돈다 (전압 측정용).
// 벨트가 걸려 있으면 끝에 부딪히므로, 벨트를 빼거나 끝에 닿기 전에 리셋/전원을 끈다.
const bool ONE_WAY = false;

// 어떤 모터가 다른 모터와 반대로 돌아서 기계가 비틀리면 그 모터만 true로 바꾼다.
const bool X_REVERSE = false;
const bool Y_REVERSE = false;
const bool Z_REVERSE = true;

const unsigned long X_US = 1000000UL / (STEPS_PER_SEC * X_MICRO);
const unsigned long Y_US = 1000000UL / (STEPS_PER_SEC * Y_MICRO);
const unsigned long Z_US = 1000000UL / (STEPS_PER_SEC * Z_MICRO);

bool stopped = false;
bool dirPositive = true;
int pressCount = 0;
unsigned long phaseStart = 0;
unsigned long lastX = 0, lastY = 0, lastZ = 0;

void setDir(bool positive) {
  digitalWrite(X_DIR, (positive != X_REVERSE) ? HIGH : LOW);
  digitalWrite(Y_DIR, (positive != Y_REVERSE) ? HIGH : LOW);
  digitalWrite(Z_DIR, (positive != Z_REVERSE) ? HIGH : LOW);
}

int pressedLimit() {
  for (int i = 0; i < N_LIMITS; i++) {
    if (digitalRead(LIMIT_PINS[i]) == LOW) return LIMIT_PINS[i];
  }
  return -1;
}

void setup() {
  Serial.begin(115200);
  pinMode(X_STEP, OUTPUT); pinMode(X_DIR, OUTPUT);
  pinMode(Y_STEP, OUTPUT); pinMode(Y_DIR, OUTPUT);
  pinMode(Z_STEP, OUTPUT); pinMode(Z_DIR, OUTPUT);
  pinMode(EN_PIN, OUTPUT);
  for (int i = 0; i < N_LIMITS; i++) pinMode(LIMIT_PINS[i], INPUT_PULLUP);

  // 켜자마자 스위치가 눌려 있으면 시작하지 않는다.
  int p = pressedLimit();
  if (p >= 0) {
    digitalWrite(EN_PIN, HIGH);
    stopped = true;
    Serial.print("Limit already pressed on D"); Serial.println(p);
    return;
  }

  digitalWrite(EN_PIN, LOW);
  setDir(dirPositive);
  phaseStart = millis();
  lastX = lastY = lastZ = micros();
  Serial.println("Start: +");
}

void loop() {
  if (stopped) return;

  // 모터 잡음으로 한 번 튀는 건 무시하고, 연속 3번 눌림이면 멈춘다.
  int p = pressedLimit();
  if (p >= 0) {
    if (++pressCount >= 3) {
      digitalWrite(EN_PIN, HIGH);  // 드라이버 끔: 펄스도 멈추고 손으로 밀 수 있게
      stopped = true;
      Serial.print("STOP: limit D"); Serial.println(p);
      return;
    }
  } else {
    pressCount = 0;
  }

  if (!ONE_WAY && millis() - phaseStart >= MOVE_MS) {
    dirPositive = !dirPositive;
    setDir(dirPositive);
    phaseStart = millis();
    Serial.println(dirPositive ? "+" : "-");
  }

  unsigned long now = micros();
  bool x = now - lastX >= X_US, y = now - lastY >= Y_US, z = now - lastZ >= Z_US;
  if (x) { lastX += X_US; digitalWrite(X_STEP, HIGH); }
  if (y) { lastY += Y_US; digitalWrite(Y_STEP, HIGH); }
  if (z) { lastZ += Z_US; digitalWrite(Z_STEP, HIGH); }
  if (x || y || z) {
    delayMicroseconds(5);
    digitalWrite(X_STEP, LOW);
    digitalWrite(Y_STEP, LOW);
    digitalWrite(Z_STEP, LOW);
  }
}
