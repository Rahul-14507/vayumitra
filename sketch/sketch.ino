#include "Arduino_RouterBridge.h"

const unsigned long HEARTBEAT_INTERVAL_MS = 3000;
unsigned long lastHeartbeat = 0;
uint32_t heartbeatCounter = 0;

// Returning the received value lets Python verify the round trip.
int32_t bridgePing(int32_t sequence) {
  return sequence;
}

void setup() {
  Bridge.begin();
  Bridge.provide("bridge_ping", bridgePing);
}

void loop() {
  const unsigned long now = millis();

  if (now - lastHeartbeat >= HEARTBEAT_INTERVAL_MS) {
    lastHeartbeat = now;
    heartbeatCounter++;

    // Send a heartbeat without waiting for a Python response.
    Bridge.notify("bridge_heartbeat", heartbeatCounter, now);
  }
}
