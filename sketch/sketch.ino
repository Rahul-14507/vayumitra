#include "Arduino_RouterBridge.h"
#include <Arduino_LED_Matrix.h>

const unsigned long HEARTBEAT_INTERVAL_MS = 3000;
const unsigned long PING_FRAME_INTERVAL_MS = 120;
const uint8_t MATRIX_BRIGHTNESS = 2; // Of 7 grayscale levels.
const uint8_t MATRIX_ROWS = 8;
const uint8_t MATRIX_COLS = 13;
const uint8_t PING_FRAME_COUNT = 4;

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

  // A dim diamond expands from the center with each successive frame.
  for (int row = 0; row < MATRIX_ROWS; row++) {
    for (int col = 0; col < MATRIX_COLS; col++) {
      const int distance = abs(row - 3) + abs(col - 6);
      matrixPixels[row * MATRIX_COLS + col] =
          distance == static_cast<int>(frame) ? MATRIX_BRIGHTNESS : 0;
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
  // Run the callback in the main loop context, alongside the animation.
  Bridge.provide_safe("bridge_ping", bridgePing);
}

void loop() {
  const unsigned long now = millis();
  updatePingAnimation(now);

  if (now - lastHeartbeat >= HEARTBEAT_INTERVAL_MS) {
    lastHeartbeat = now;
    heartbeatCounter++;

    // Send a heartbeat without waiting for a Python response.
    Bridge.notify("bridge_heartbeat", heartbeatCounter, now);
  }
}
