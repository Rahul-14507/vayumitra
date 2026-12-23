#pragma once

#include <Arduino.h>
#include <Wire.h>
#include "Arduino_RouterBridge.h"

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
constexpr unsigned long SAMPLE_MS = 2000;
constexpr unsigned long MODEM_POLL_MS = 5000;
constexpr unsigned long MODEM_TIMEOUT_MS = 12000;
constexpr unsigned long MODEM_BAUD = 9600;
constexpr const char *SIM_APN = "www";  // Vi (Vodafone Idea) 2G GPRS APN.
constexpr uint8_t FRAME_VERSION = 1;

volatile uint32_t flowPulses = 0;
uint32_t previousFlowPulses = 0;
uint32_t sequence = 0;
unsigned long lastSample = 0;
unsigned long lastModemPoll = 0;
unsigned long lastModemReply = 0;
bool modemReplied = false;
bool modemApnConfigured = false;
char modemLine[32] = {};
size_t modemLineLength = 0;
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

void updateModem(unsigned long now) {
  // Limit bytes per loop and accept only a complete OK response.
  for (int i = 0; i < 64 && Serial1.available(); ++i) {
    char ch = Serial1.read();
    if (ch == '\r' || ch == '\n') {
      modemLine[modemLineLength] = '\0';
      if (strcmp(modemLine, "OK") == 0) {
        modemReplied = true;
        lastModemReply = now;
        if (!modemApnConfigured) {
          modemApnConfigured = true;
          Serial1.print("AT+CGDCONT=1,\"IP\",\"");
          Serial1.print(SIM_APN);
          Serial1.print("\"\r");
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
  // These pins never drive a load during diagnostics.
  pinMode(PUMP_RELAY_PIN, INPUT);
  pinMode(GAUGE_RELAY_PIN, INPUT);
  pinMode(BUZZER_PIN, INPUT);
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

void update(unsigned long now) {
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
  uint8_t oledAddress = i2cAck(0x3C) ? 0x3C : (i2cAck(0x3D) ? 0x3D : 0);
  uint32_t total = flowPulses; // A single aligned 32-bit read on STM32.
  uint32_t delta = total - previousFlowPulses;
  previousFlowPulses = total;

  // One coherent raw frame. Negative BME/DHT values and zero echo signal unavailable data.
  Bridge.notify("hardware_raw", FRAME_VERSION, ++sequence, uint32_t(now), uint32_t(interval),
                analogRead(SHALLOW_PIN), analogRead(DEEP_PIN), analogRead(SOLAR_PIN),
                analogRead(RAIN_ANALOG_PIN), digitalRead(RAIN_DIGITAL_PIN) == HIGH ? 1 : 0, delta, total,
                uint32_t(echoUs), bmeAddress, bmeTemperature, bmePressure, bmeHumidity,
                oledAddress, modemReplied && now - lastModemReply <= MODEM_TIMEOUT_MS ? 1 : 0,
                dhtTemperature, dhtHumidity);
}
} // namespace HardwareDiagnostics
