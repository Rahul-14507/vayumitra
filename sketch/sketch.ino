#include "Arduino_RouterBridge.h"
#include <Arduino_LED_Matrix.h>
#include "hardware_diagnostics.h"

const unsigned long HEARTBEAT_INTERVAL_MS = 3000;
const unsigned long PING_FRAME_INTERVAL_MS = 120;
const uint8_t MATRIX_BRIGHTNESS = 2; // Of 7 grayscale levels.
const uint8_t MATRIX_ROWS = 8;
const uint8_t MATRIX_COLS = 13;
const uint8_t PING_FRAME_COUNT = 5;

const char SMALL_HEART[MATRIX_ROWS][MATRIX_COLS + 1] = {
  "0000000000000",
  "0000110110000",
  "0001111111000",
  "0001111111000",
  "0000111110000",
  "0000011100000",
  "0000001000000",
  "0000000000000"
};

const char LARGE_HEART[MATRIX_ROWS][MATRIX_COLS + 1] = {
  "0001100011000",
  "0011110111100",
  "0011111111100",
  "0011111111100",
  "0001111111000",
  "0000111110000",
  "0000011100000",
  "0000001000000"
};

Arduino_LED_Matrix matrix;
uint8_t matrixPixels[MATRIX_ROWS * MATRIX_COLS] = {};
unsigned long pingStarted = 0;
int lastPingFrame = -1;
bool pingAnimationActive = false;

unsigned long lastHeartbeat = 0;
uint32_t heartbeatCounter = 0;

// Returning the received value lets Python verify the round trip.
int32_t bridgePing(int32_t sequence) {
  pingStarted = millis();
  lastPingFrame = -1;
  pingAnimationActive = true;
  return sequence;
}

int32_t bridgeSetPump(int32_t state) {
  HardwareDiagnostics::setPumpAuto(state != 0, millis());
  return HardwareDiagnostics::pumpOn ? 1 : 0;
}

void updatePingAnimation(unsigned long now) {
  if (!pingAnimationActive) {
    return;
  }

  const unsigned long frame = (now - pingStarted) / PING_FRAME_INTERVAL_MS;
  if (frame >= PING_FRAME_COUNT) {
    memset(matrixPixels, 0, sizeof(matrixPixels));
    matrix.draw(matrixPixels);
    pingAnimationActive = false;
    return;
  }
  if (static_cast<int>(frame) == lastPingFrame) {
    return;
  }

  // Alternate small and large hearts for two beats per received ping.
  const auto &heart = frame % 2 == 0 ? SMALL_HEART : LARGE_HEART;
  for (int row = 0; row < MATRIX_ROWS; row++) {
    for (int col = 0; col < MATRIX_COLS; col++) {
      matrixPixels[row * MATRIX_COLS + col] =
          heart[row][col] == '1' ? MATRIX_BRIGHTNESS : 0;
    }
  }
  matrix.draw(matrixPixels);
  lastPingFrame = static_cast<int>(frame);
}

void setup() {
  matrix.begin();
  matrix.setGrayscaleBits(3);
  matrix.draw(matrixPixels);

  Bridge.begin();
  HardwareDiagnostics::begin();
  // Run the callback in the main loop context, alongside the animation.
  Bridge.provide_safe("bridge_ping", bridgePing);
  Bridge.provide_safe("set_pump", bridgeSetPump);
}

void loop() {
  const unsigned long now = millis();
  updatePingAnimation(now);
  HardwareDiagnostics::update(now);

  if (now - lastHeartbeat >= HEARTBEAT_INTERVAL_MS) {
    lastHeartbeat = now;
    heartbeatCounter++;

    // Send a heartbeat without waiting for a Python response.
    Bridge.notify("bridge_heartbeat", heartbeatCounter, now);
  }
}
