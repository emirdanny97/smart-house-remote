#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <DHT.h>
#include <ArduinoJson.h>

// ===================== PIN DEFINITIONS =====================
// Sensors
#define PIN_DHT        4
#define PIN_IR         26
#define PIN_LDR        32
#define PIN_VOLT       34
#define PIN_CURR       35
#define PIN_DOOR1_STAT 13   // S1000F NO (via divider; safe LOW while disconnected)

// Physical Inputs (Active LOW with INPUT_PULLUP)
#define PIN_WALL_SW    33   // Physical Downlight Wall Switch
#define PIN_EXIT_BTN2  27   // Door 2 Exit Button

// AC SSR Outputs (Low-Level Trigger: LOW = ON, HIGH = OFF)
#define PIN_SSR_DOWN   18   // CH1: Downlight
#define PIN_SSR_LAMP   19   // CH2: LED Long Lamp
#define PIN_SSR_BULB   23   // CH3: Electric Bulb

// 12V DC Mechanical Relay Outputs
#define PIN_RLY_FAN    25   // Mech Relay 1 (NO): 12V DC Fan
#define PIN_RLY_MAG2   14   // Mech Relay 2 (NC): Mag Lock 2
#define MECH_ACTIVE_LOW true // Change to false if your 2-ch relay is High-Level Trigger

// Raspberry Pi UART2 Link
#define PIN_PI_RX      16   // Connects to Pi Pin 8 (TXD)
#define PIN_PI_TX      17   // Connects to Pi Pin 10 (RXD)

// ===================== SENSOR CALIBRATION =====================
#define DHTTYPE DHT22
#define VOLT_DIVIDER_RATIO 5.0    // Standard VCC<25V module (30k/7.5k = 5:1)
#define ACS712_SENSITIVITY 0.185  // 0.185 for 5A, 0.100 for 20A, 0.066 for 30A
#define ACS712_ZERO_V      2.50   // Midpoint voltage at 0A (calibrate if needed)

// ===================== OBJECTS & STATE =====================
DHT dht(PIN_DHT, DHTTYPE);
LiquidCrystal_I2C lcd(0x27, 16, 2); // Change 0x27 to 0x3F if LCD stays blank

bool stateDownlight = false;
bool stateLamp      = false;
bool stateBulb      = false;
bool stateFan       = false;
bool door2Unlocked  = false;

unsigned long door2UnlockTime = 0;
const unsigned long DOOR2_UNLOCK_MS = 5000; // 5-second unlock timer

int lastWallSwState = HIGH;
unsigned long lastWallSwDebounce = 0;

unsigned long lastTelemetryMs = 0;
unsigned long lastLcdMs = 0;
int lcdPage = 0;

// Helper to drive Low-Level Trigger AC SSRs
void setSSR(int pin, bool on) {
  digitalWrite(pin, on ? LOW : HIGH);
}

// Helper to drive Mechanical Relays
void setMechRelay(int pin, bool active) {
  if (MECH_ACTIVE_LOW) {
    digitalWrite(pin, active ? LOW : HIGH);
  } else {
    digitalWrite(pin, active ? HIGH : LOW);
  }
}

void applyOutputs() {
  setSSR(PIN_SSR_DOWN, stateDownlight);
  setSSR(PIN_SSR_LAMP, stateLamp);
  setSSR(PIN_SSR_BULB, stateBulb);
  setMechRelay(PIN_RLY_FAN, stateFan);
  setMechRelay(PIN_RLY_MAG2, door2Unlocked); // Active = opens NC = Unlocks Door 2
}

// ===================== SETUP =====================
void setup() {
  // Set all relay pins to SAFE OFF state immediately before pinMode
  digitalWrite(PIN_SSR_DOWN, HIGH);
  digitalWrite(PIN_SSR_LAMP, HIGH);
  digitalWrite(PIN_SSR_BULB, HIGH);
  digitalWrite(PIN_RLY_FAN,  MECH_ACTIVE_LOW ? HIGH : LOW);
  digitalWrite(PIN_RLY_MAG2, MECH_ACTIVE_LOW ? HIGH : LOW);

  pinMode(PIN_SSR_DOWN, OUTPUT);
  pinMode(PIN_SSR_LAMP, OUTPUT);
  pinMode(PIN_SSR_BULB, OUTPUT);
  pinMode(PIN_RLY_FAN,  OUTPUT);
  pinMode(PIN_RLY_MAG2, OUTPUT);
  applyOutputs(); // Required on ESP32 Core 3.x: pinMode(OUTPUT) resets pins LOW

  pinMode(PIN_IR, INPUT);
  pinMode(PIN_DOOR1_STAT, INPUT_PULLDOWN); // Prevents floating while resistors are missing
  pinMode(PIN_WALL_SW, INPUT_PULLUP);
  pinMode(PIN_EXIT_BTN2, INPUT_PULLUP);

  lastWallSwState = digitalRead(PIN_WALL_SW);

  Serial.begin(115200);
  Serial2.begin(115200, SERIAL_8N1, PIN_PI_RX, PIN_PI_TX);

  dht.begin();
  Wire.begin(21, 22);
  lcd.init();
  lcd.backlight();
  lcd.setCursor(0, 0);
  lcd.print("Smart House OS");
  lcd.setCursor(0, 1);
  lcd.print("System Ready...");
  delay(1200);
  lcd.clear();
}

// ===================== COMMAND HANDLER (Pi or USB) =====================
void handleCommand(String line) {
  line.trim();
  if (line.length() == 0) return;

  JsonDocument doc;
  DeserializationError err = deserializeJson(doc, line);
  if (err) return;

  const char* cmd = doc["cmd"];
  if (!cmd) return;

  if (strcmp(cmd, "set") == 0) {
    if (doc["downlight"].is<int>()) stateDownlight = doc["downlight"].as<int>() == 1;
    if (doc["lamp"].is<int>())      stateLamp      = doc["lamp"].as<int>() == 1;
    if (doc["bulb"].is<int>())      stateBulb      = doc["bulb"].as<int>() == 1;
    if (doc["fan"].is<int>())       stateFan       = doc["fan"].as<int>() == 1;
    applyOutputs();
  } 
  else if (strcmp(cmd, "unlock_door2") == 0) {
    door2Unlocked = true;
    door2UnlockTime = millis();
    applyOutputs();
  }
}

// ===================== MAIN LOOP =====================
void loop() {
  unsigned long now = millis();

  // 1. Check incoming commands from Raspberry Pi (Serial2) or PC USB (Serial)
  if (Serial2.available()) {
    handleCommand(Serial2.readStringUntil('\n'));
  }
  if (Serial.available()) {
    handleCommand(Serial.readStringUntil('\n'));
  }

  // 2. Physical Downlight Wall Switch (toggle on state change)
  int wallReading = digitalRead(PIN_WALL_SW);
  if (wallReading != lastWallSwState && (now - lastWallSwDebounce > 200)) {
    lastWallSwDebounce = now;
    lastWallSwState = wallReading;
    stateDownlight = !stateDownlight;
    applyOutputs();
  }

  // 3. Exit Button 2 -> 5-second unlock for Mag Lock 2
  if (digitalRead(PIN_EXIT_BTN2) == LOW && !door2Unlocked) {
    door2Unlocked = true;
    door2UnlockTime = now;
    applyOutputs();
  }
  if (door2Unlocked && (millis() - door2UnlockTime >= DOOR2_UNLOCK_MS)) {
    door2Unlocked = false;
    applyOutputs();
  }

  // 4. Read Sensors & Send JSON Telemetry every 1 second
  if (now - lastTelemetryMs >= 1000) {
    lastTelemetryMs = now;

    float temp = dht.readTemperature();
    float hum  = dht.readHumidity();
    if (isnan(temp)) temp = 0.0;
    if (isnan(hum))  hum  = 0.0;

    int ldrRaw = analogRead(PIN_LDR);
    int irState = digitalRead(PIN_IR);
    bool door1Unlocked = (digitalRead(PIN_DOOR1_STAT) == HIGH);

    // DC Voltage (factory-calibrated mV, average 20 samples)
    long vSum = 0;
    for (int i = 0; i < 20; i++) vSum += analogReadMilliVolts(PIN_VOLT);
    float vPin = (vSum / 20.0) / 1000.0;
    float dcVoltage = vPin * VOLT_DIVIDER_RATIO;

    // ACS712-05B Current (factory-calibrated mV, average 20 samples)
    long cSum = 0;
    for (int i = 0; i < 20; i++) cSum += analogReadMilliVolts(PIN_CURR);
    float cPin = (cSum / 20.0) / 1000.0;
    float dcCurrent = abs((cPin - ACS712_ZERO_V) / ACS712_SENSITIVITY);
    if (dcCurrent < 0.08) dcCurrent = 0.0; // Filter tiny noise

    JsonDocument out;
    out["temp"]      = round(temp * 10) / 10.0;
    out["hum"]       = round(hum * 10) / 10.0;
    out["ldr"]       = ldrRaw;
    out["ir"]        = irState;
    out["dc_v"]      = round(dcVoltage * 100) / 100.0;
    out["dc_a"]      = round(dcCurrent * 100) / 100.0;
    out["downlight"] = stateDownlight ? 1 : 0;
    out["lamp"]      = stateLamp ? 1 : 0;
    out["bulb"]      = stateBulb ? 1 : 0;
    out["fan"]       = stateFan ? 1 : 0;
    out["door1"]     = door1Unlocked ? 1 : 0;
    out["door2"]     = door2Unlocked ? 1 : 0;

    String jsonStr;
    serializeJson(out, jsonStr);
    Serial.println(jsonStr);   // For PC Serial Monitor debugging
    Serial2.println(jsonStr);  // For Raspberry Pi Dashboard

    // 5. Update 16x2 LCD every 2 seconds
    if (now - lastLcdMs >= 2000) {
      lastLcdMs = now;
      lcd.clear();
      if (lcdPage == 0) {
        lcd.setCursor(0, 0);
        lcd.printf("T:%.1fC H:%.0f%%", temp, hum);
        lcd.setCursor(0, 1);
        lcd.printf("DC:%.1fV %.2fA", dcVoltage, dcCurrent);
        lcdPage = 1;
      } else {
        lcd.setCursor(0, 0);
        lcd.printf("L1:%d L2:%d L3:%d", stateDownlight, stateLamp, stateBulb);
        lcd.setCursor(0, 1);
        lcd.printf("Fan:%d D2:%s", stateFan, door2Unlocked ? "OPEN" : "LOCK");
        lcdPage = 0;
      }
    }
  }
}
