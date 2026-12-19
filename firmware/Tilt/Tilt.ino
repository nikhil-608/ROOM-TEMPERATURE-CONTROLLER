#define PUL_PIN 2  // Pulse pin
#define DIR_PIN 3  // Direction pin

int stepsPerCycle = 50;  // Number of steps for each swing
float swingTime = 0.5;   // seconds per swing
unsigned long stepDelay;  // microseconds between steps

void setup() {
  pinMode(PUL_PIN, OUTPUT);
  pinMode(DIR_PIN, OUTPUT);

  // Calculate delay per step to complete swingTime
  stepDelay = (unsigned long)((swingTime / stepsPerCycle) * 1000000 / 2);
  // Divide by 2 because each step has HIGH + LOW pulse
}

void loop() {
  // Rotate right
  digitalWrite(DIR_PIN, HIGH);
  for(int i = 0; i < stepsPerCycle; i++) {
    digitalWrite(PUL_PIN, HIGH);
    delayMicroseconds(stepDelay);
    digitalWrite(PUL_PIN, LOW);
    delayMicroseconds(stepDelay);
  }

  delay(50); // small pause

  // Rotate left
  digitalWrite(DIR_PIN, LOW);
  for(int i = 0; i < stepsPerCycle; i++) {
    digitalWrite(PUL_PIN, HIGH);
    delayMicroseconds(stepDelay);
    digitalWrite(PUL_PIN, LOW);
    delayMicroseconds(stepDelay);
  }

  delay(50); // small pause
}