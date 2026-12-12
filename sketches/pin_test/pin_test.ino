// 핀 점검 (GRBL 아님): CNC Shield 가 쓰는 STEP/DIR 핀(D2-D7)이 실제로 HIGH/LOW 가 되는지
// 써 놓고 바로 읽어 본다. HIGH 를 썼는데 0 이 읽히면 그 핀은 어딘가 GND 에 붙어 있다(BAD).
// 쉴드 -> 드라이버 -> 아두이노 순으로 하나씩 빼며 다시 돌리면 어디서 붙었는지 나온다.
// 검사 뒤에는 STEP 핀을 1초마다 켜고 끈다(멀티미터로 드라이버 STEP 핀 0V <-> 5V 확인용).
// 이 때 모터는 2초에 한 칸(1.8도)만 움직여서 눈으로는 멈춘 것처럼 보인다.
const int PINS[] = {2, 3, 4, 5, 6, 7};
const char *NAMES[] = {"X_STEP D2", "Y_STEP D3", "Z_STEP D4", "X_DIR D5", "Y_DIR D6", "Z_DIR D7"};
const int EN_PIN = 8;
bool ok[6];

void setup() {
  Serial.begin(115200);
  pinMode(EN_PIN, OUTPUT);
  digitalWrite(EN_PIN, LOW);
  for (int i = 0; i < 6; i++) pinMode(PINS[i], OUTPUT);
  delay(300);
  Serial.println("PIN SELF-TEST (write -> read back)");
  int bad = 0;
  for (int i = 0; i < 6; i++) {
    digitalWrite(PINS[i], HIGH);
    delayMicroseconds(50);
    int h = digitalRead(PINS[i]);
    digitalWrite(PINS[i], LOW);
    delayMicroseconds(50);
    int l = digitalRead(PINS[i]);
    ok[i] = (h == 1 && l == 0);
    if (!ok[i]) {
      bad++;
      pinMode(PINS[i], INPUT);  // 붙어 있는 핀은 계속 내보내면 더 상한다
    }
    Serial.print(NAMES[i]);
    Serial.print(": HIGH->"); Serial.print(h);
    Serial.print(" LOW->"); Serial.print(l);
    Serial.println(ok[i] ? "  OK" : "  BAD");
  }
  Serial.print("RESULT: ");
  Serial.println(bad == 0 ? "ALL OK" : "SOME BAD");
  if (ok[3]) digitalWrite(5, HIGH);
  if (ok[5]) digitalWrite(7, HIGH);
  Serial.println("Now toggling STEP pins D2 D3 D4 every 1s");
}

void loop() {
  for (int i = 0; i < 3; i++) if (ok[i]) digitalWrite(PINS[i], HIGH);
  Serial.println("STEP HIGH (5V)");
  delay(1000);
  for (int i = 0; i < 3; i++) if (ok[i]) digitalWrite(PINS[i], LOW);
  Serial.println("STEP LOW (0V)");
  delay(1000);
}
