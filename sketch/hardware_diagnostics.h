#pragma once

#include <Arduino.h>
#include <Wire.h>
#include "Arduino_RouterBridge.h"
#include "oled_display.h"

// Diagnostic-only pin map. All analogue inputs must be conditioned to 0–3.3 V.
namespace HardwareDiagnostics {
constexpr int SHALLOW_PIN = A0;
constexpr int DEEP_PIN = A1;
constexpr int SOLAR_PIN = A2;
constexpr int RAIN_ANALOG_PIN = A3;
constexpr int RAIN_DIGITAL_PIN = 4;
constexpr int FLOW_PIN = 2;
constexpr int ULTRASONIC_TRIGGER_PIN = 5;
constexpr int ULTRASONIC_ECHO_PIN = 6;
constexpr int PUMP_RELAY_PIN = 7;
constexpr int GAUGE_RELAY_PIN = 8;
constexpr int BUZZER_PIN = 9;
constexpr int DHT11_PIN = 3;  // Temporary fallback when BME280 is unavailable.
constexpr unsigned long SAMPLE_MS = 1000;
constexpr unsigned long MODEM_POLL_MS = 5000;
constexpr unsigned long MODEM_TIMEOUT_MS = 12000;
constexpr unsigned long MODEM_BAUD = 9600;
constexpr const char *SIM_APN = "airtelgprs.com";  // Vi (Vodafone Idea) 2G GPRS APN.
constexpr const char *SMS_ALLOWED_NUMBER = "+919553565355";  // Authorized sender phone number for SMS commands.
constexpr unsigned long BUZZER_MS = 500;
constexpr unsigned long PUMP_COOLDOWN_MS = 60000;  // 1-minute cooldown after manual PUMP OFF
constexpr bool PUMP_RELAY_ACTIVE_LOW = true;       // Active-LOW relay: LOW = ON, HIGH = OFF
constexpr uint8_t FRAME_VERSION = 1;

volatile uint32_t flowPulses = 0;
uint32_t previousFlowPulses = 0;
uint32_t sequence = 0;
unsigned long lastSample = 0;
unsigned long lastModemPoll = 0;
unsigned long lastModemReply = 0;
bool modemReplied = false;
bool modemApnConfigured = false;
bool pumpOn = false;
int8_t manualPumpOverride = -1;  // -1 = auto (soil moisture), 1 = forced ON
unsigned long pumpCooldownUntil = 0;
int32_t lastDhtTemperature = -1;
int32_t lastDhtHumidity = -1;
unsigned long buzzerUntil = 0;
char modemLine[160] = {};
size_t modemLineLength = 0;
bool expectingSmsBody = false;
char smsSender[24] = {};
uint8_t bmeAddress = 0;

void countFlowPulse() {
  ++flowPulses;
}

bool i2cAck(uint8_t address) {
  Wire.beginTransmission(address);
  return Wire.endTransmission() == 0;
}

bool readRegisters(uint8_t address, uint8_t reg, uint8_t *data, uint8_t length) {
  Wire.beginTransmission(address);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) {
    return false;
  }
  if (Wire.requestFrom(address, length) != length) {
    while (Wire.available()) {
      Wire.read();
    }
    return false;
  }
  for (uint8_t i = 0; i < length; ++i) {
    data[i] = Wire.read();
  }
  return true;
}

bool writeRegister(uint8_t address, uint8_t reg, uint8_t value) {
  Wire.beginTransmission(address);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

void readBme(int32_t &temperature, int32_t &pressure, int32_t &humidity) {
  temperature = pressure = humidity = -1;
  uint8_t id = 0;
  if (bmeAddress && (!readRegisters(bmeAddress, 0xD0, &id, 1) || id != 0x60)) {
    bmeAddress = 0;
  }
  if (!bmeAddress) {
    const uint8_t addresses[] = {0x76, 0x77};
    for (uint8_t address : addresses) {
      if (readRegisters(address, 0xD0, &id, 1) && id == 0x60 &&
          writeRegister(address, 0xF2, 0x01) && writeRegister(address, 0xF4, 0x27)) {
        bmeAddress = address;
        // First conversion will be ready before the next sample.
        return;
      }
    }
    return;
  }
  uint8_t data[8];
  if (!readRegisters(bmeAddress, 0xF7, data, sizeof(data))) {
    bmeAddress = 0;
    return;
  }
  pressure = (uint32_t(data[0]) << 12) | (uint32_t(data[1]) << 4) | (data[2] >> 4);
  temperature = (uint32_t(data[3]) << 12) | (uint32_t(data[4]) << 4) | (data[5] >> 4);
  humidity = (uint32_t(data[6]) << 8) | data[7];
  if (temperature == 0x80000 || pressure == 0x80000 || humidity == 0x8000) {
    temperature = pressure = humidity = -1;
    bmeAddress = 0;
  }
}

void setPumpState(bool on, unsigned long now);

bool isAuthorizedSender(const char *sender) {
  if (!SMS_ALLOWED_NUMBER || SMS_ALLOWED_NUMBER[0] == '\0' || strchr(SMS_ALLOWED_NUMBER, 'X') != nullptr) {
    return true;
  }
  const size_t allowedLen = strlen(SMS_ALLOWED_NUMBER);
  const char *allowedTail = allowedLen > 10 ? SMS_ALLOWED_NUMBER + (allowedLen - 10) : SMS_ALLOWED_NUMBER;
  return strstr(sender, allowedTail) != nullptr;
}

void sendSmsText(const char *recipient, const char *body) {
  if (!recipient || recipient[0] == '\0') {
    return;
  }
  Serial1.print("AT+CMGS=\"");
  Serial1.print(recipient);
  Serial1.print("\"\r");
  const unsigned long started = millis();
  while (millis() - started < 1000) {
    if (Serial1.available() && Serial1.read() == '>') {
      break;
    }
  }
  Serial1.print(body);
  Serial1.write(0x1A);
}

void sendStatusSms(const char *recipient) {
  char msg[160];
  snprintf(
      msg, sizeof(msg),
      "Vayumitra Pump:%s SoilA0:%d SoilA1:%d Solar:%d Rain:%d/%d Flow:%lu Temp:%ldC Hum:%ld%%",
      pumpOn ? "ON" : "OFF",
      analogRead(SHALLOW_PIN),
      analogRead(DEEP_PIN),
      analogRead(SOLAR_PIN),
      analogRead(RAIN_ANALOG_PIN),
      digitalRead(RAIN_DIGITAL_PIN) == HIGH ? 1 : 0,
      static_cast<unsigned long>(flowPulses),
      static_cast<long>(lastDhtTemperature),
      static_cast<long>(lastDhtHumidity));
  sendSmsText(recipient, msg);
}

void handleSmsCommand(const char *rawLine, unsigned long now) {
  char cmd[32] = {};
  size_t len = 0;
  for (size_t i = 0; rawLine[i] != '\0' && len < sizeof(cmd) - 1; ++i) {
    char c = rawLine[i];
    if (c >= 'a' && c <= 'z') {
      c = char(c - 'a' + 'A');
    }
    if (len == 0 && (c == ' ' || c == '\t')) {
      continue;
    }
    cmd[len++] = c;
  }
  while (len > 0 && (cmd[len - 1] == ' ' || cmd[len - 1] == '\t')) {
    cmd[--len] = '\0';
  }
  if (strcmp(cmd, "PUMP ON") == 0) {
    pumpCooldownUntil = 0;
    manualPumpOverride = 1;
    setPumpState(true, now);
  } else if (strcmp(cmd, "PUMP OFF") == 0) {
    manualPumpOverride = -1;
    pumpCooldownUntil = now + PUMP_COOLDOWN_MS;
    setPumpState(false, now);
  } else if (strcmp(cmd, "PUMP AUTO") == 0) {
    pumpCooldownUntil = 0;
    manualPumpOverride = -1;
  } else if (strcmp(cmd, "STATUS") == 0 || strcmp(cmd, "STSTUS") == 0) {
    sendStatusSms(smsSender);
  }
}

void updateModem(unsigned long now) {
  // Limit bytes per loop and accept only a complete OK response or incoming +CMT SMS.
  for (int i = 0; i < 64 && Serial1.available(); ++i) {
    char ch = Serial1.read();
    if (ch == '\r' || ch == '\n') {
      modemLine[modemLineLength] = '\0';
      if (modemLineLength > 0) {
        if (expectingSmsBody) {
          expectingSmsBody = false;
          if (isAuthorizedSender(smsSender)) {
            handleSmsCommand(modemLine, now);
          }
        } else if (strncmp(modemLine, "+CMT:", 5) == 0) {
          smsSender[0] = '\0';
          const char *q1 = strchr(modemLine, '"');
          const char *q2 = q1 ? strchr(q1 + 1, '"') : nullptr;
          if (q1 && q2 && size_t(q2 - q1 - 1) < sizeof(smsSender)) {
            memcpy(smsSender, q1 + 1, size_t(q2 - q1 - 1));
            smsSender[q2 - q1 - 1] = '\0';
          }
          expectingSmsBody = true;
        } else if (strcmp(modemLine, "OK") == 0) {
          modemReplied = true;
          lastModemReply = now;
          if (!modemApnConfigured) {
            modemApnConfigured = true;
            Serial1.print("AT+CMGF=1\r");
            Serial1.print("AT+CNMI=2,2,0,0,0\r");
            Serial1.print("AT+CGDCONT=1,\"IP\",\"");
            Serial1.print(SIM_APN);
            Serial1.print("\"\r");
          }
        }
      }
      modemLineLength = 0;
    } else if (modemLineLength < sizeof(modemLine) - 1) {
      modemLine[modemLineLength++] = ch;
    }
  }
  if (now - lastModemPoll >= MODEM_POLL_MS) {
    lastModemPoll = now;
    Serial1.print("AT\r");
  }
}

void begin() {
  analogReadResolution(12);
  pinMode(SHALLOW_PIN, INPUT);
  pinMode(DEEP_PIN, INPUT);
  pinMode(SOLAR_PIN, INPUT);
  pinMode(RAIN_ANALOG_PIN, INPUT);
  pinMode(RAIN_DIGITAL_PIN, INPUT_PULLUP);
  pinMode(FLOW_PIN, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(FLOW_PIN), countFlowPulse, FALLING);
  pinMode(ULTRASONIC_ECHO_PIN, INPUT_PULLDOWN);
  digitalWrite(ULTRASONIC_TRIGGER_PIN, LOW);
  pinMode(ULTRASONIC_TRIGGER_PIN, OUTPUT);
  // Gauge relay remains disabled during diagnostics; pump and buzzer are controlled.
  digitalWrite(PUMP_RELAY_PIN, PUMP_RELAY_ACTIVE_LOW ? HIGH : LOW);
  pinMode(PUMP_RELAY_PIN, OUTPUT);
  pinMode(GAUGE_RELAY_PIN, INPUT);
  digitalWrite(BUZZER_PIN, LOW);
  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(DHT11_PIN, INPUT_PULLUP);
  Wire.begin();  // UNO Q I2C2: dedicated SDA (D20) and SCL (D21) header pins.
  Serial1.begin(MODEM_BAUD);
}

uint32_t measureEcho() {
  // Bound this operation ourselves in microseconds; the installed core's
  // pulseIn timeout is observed to stall the main loop for seconds.
  constexpr uint32_t TIMEOUT_US = 25000;
  if (digitalRead(ULTRASONIC_ECHO_PIN) == HIGH) {
    return 0;  // Already high before triggering: no valid new rising edge.
  }
  digitalWrite(ULTRASONIC_TRIGGER_PIN, LOW);
  delayMicroseconds(2);
  digitalWrite(ULTRASONIC_TRIGGER_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(ULTRASONIC_TRIGGER_PIN, LOW);
  const uint32_t started = micros();
  while (digitalRead(ULTRASONIC_ECHO_PIN) != HIGH) {
    if (uint32_t(micros() - started) >= TIMEOUT_US) {
      return 0;
    }
  }
  const uint32_t rising = micros();
  while (digitalRead(ULTRASONIC_ECHO_PIN) == HIGH) {
    if (uint32_t(micros() - started) >= TIMEOUT_US) {
      return 0;
    }
  }
  return uint32_t(micros() - rising);
}

bool waitForLevel(int pin, int level, uint32_t timeoutUs) {
  const uint32_t started = micros();
  while (digitalRead(pin) != level) {
    if (uint32_t(micros() - started) >= timeoutUs) {
      return false;
    }
  }
  return true;
}

void readDht11(int32_t &temperature, int32_t &humidity) {
  temperature = -1;
  humidity = -1;
  uint8_t data[5] = {0, 0, 0, 0, 0};

  pinMode(DHT11_PIN, OUTPUT);
  digitalWrite(DHT11_PIN, LOW);
  delay(20);
  noInterrupts();
  digitalWrite(DHT11_PIN, HIGH);
  delayMicroseconds(30);
  pinMode(DHT11_PIN, INPUT_PULLUP);

  bool ok = waitForLevel(DHT11_PIN, LOW, 100) &&
            waitForLevel(DHT11_PIN, HIGH, 100) &&
            waitForLevel(DHT11_PIN, LOW, 100);

  for (int i = 0; ok && i < 40; ++i) {
    if (!waitForLevel(DHT11_PIN, HIGH, 100)) {
      ok = false;
      break;
    }
    const uint32_t highStart = micros();
    if (!waitForLevel(DHT11_PIN, LOW, 100)) {
      ok = false;
      break;
    }
    const uint32_t highUs = uint32_t(micros() - highStart);
    data[i / 8] <<= 1;
    if (highUs > 40) {
      data[i / 8] |= 1;
    }
  }
  interrupts();

  if (!ok) {
    return;
  }

  const uint8_t checksum = uint8_t(data[0] + data[1] + data[2] + data[3]);
  if (data[4] != checksum) {
    return;
  }
  humidity = data[0];
  temperature = data[2];
}

void setPumpState(bool on, unsigned long now) {
  if (on == pumpOn) {
    return;
  }
  pumpOn = on;
  digitalWrite(PUMP_RELAY_PIN, (pumpOn != PUMP_RELAY_ACTIVE_LOW) ? HIGH : LOW);
  digitalWrite(BUZZER_PIN, HIGH);
  buzzerUntil = now + BUZZER_MS;
}

void setPumpAuto(bool on, unsigned long now) {
  if (manualPumpOverride == 1) {
    return;
  }
  if (pumpCooldownUntil != 0) {
    if (long(now - pumpCooldownUntil) < 0) {
      return;
    }
    pumpCooldownUntil = 0;
  }
  setPumpState(on, now);
}

void updateBuzzer(unsigned long now) {
  if (buzzerUntil != 0 && long(now - buzzerUntil) >= 0) {
    digitalWrite(BUZZER_PIN, LOW);
    buzzerUntil = 0;
  }
}

void update(unsigned long now) {
  updateBuzzer(now);
  updateModem(now);
  if (now - lastSample < SAMPLE_MS) {
    return;
  }
  unsigned long interval = now - lastSample;
  lastSample = now;
  uint32_t echoUs = measureEcho();
  int32_t bmeTemperature, bmePressure, bmeHumidity;
  readBme(bmeTemperature, bmePressure, bmeHumidity);
  int32_t dhtTemperature = -1;
  int32_t dhtHumidity = -1;
  if (bmeAddress == 0) {
    readDht11(dhtTemperature, dhtHumidity);
  }
  lastDhtTemperature = dhtTemperature;
  lastDhtHumidity = dhtHumidity;
  uint8_t oledAddress = i2cAck(0x3C) ? 0x3C : (i2cAck(0x3D) ? 0x3D : 0);
  const int shallowAdc = analogRead(SHALLOW_PIN);
  const int deepAdc = analogRead(DEEP_PIN);
  const int solarAdc = analogRead(SOLAR_PIN);
  const int rainAdc = analogRead(RAIN_ANALOG_PIN);
  const bool rainWet = digitalRead(RAIN_DIGITAL_PIN) == LOW;
  const bool modemOk = modemReplied && now - lastModemReply <= MODEM_TIMEOUT_MS;
  uint32_t total = flowPulses; // A single aligned 32-bit read on STM32.
  uint32_t delta = total - previousFlowPulses;
  previousFlowPulses = total;

  if (pumpCooldownUntil != 0 && long(now - pumpCooldownUntil) >= 0) {
    pumpCooldownUntil = 0;
  }
  char modeLabel[20] = "AUTO";
  if (manualPumpOverride == 1) {
    snprintf(modeLabel, sizeof(modeLabel), "MANUAL ON");
  } else if (pumpCooldownUntil != 0) {
    unsigned long rem = (pumpCooldownUntil - now + 999) / 1000;
    snprintf(modeLabel, sizeof(modeLabel), "COOLDOWN %lus", rem);
  }
  OledDisplay::renderDashboard(oledAddress, pumpOn, shallowAdc, deepAdc, solarAdc,
                               rainWet, total, dhtTemperature, dhtHumidity, modemOk, modeLabel);

  // One coherent raw frame. Negative BME/DHT values and zero echo signal unavailable data.
  Bridge.notify("hardware_raw", FRAME_VERSION, ++sequence, uint32_t(now), uint32_t(interval),
                shallowAdc, deepAdc, solarAdc,
                rainAdc, digitalRead(RAIN_DIGITAL_PIN) == HIGH ? 1 : 0, delta, total,
                uint32_t(echoUs), bmeAddress, bmeTemperature, bmePressure, bmeHumidity,
                oledAddress, modemOk ? 1 : 0,
                dhtTemperature, dhtHumidity, pumpOn ? 1 : 0);
}
} // namespace HardwareDiagnostics
