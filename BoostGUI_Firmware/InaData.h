#pragma once
#include <Arduino.h>
#include <math.h>

// Data hasil pembacaan INA219.
// Header terpisah untuk menghindari masalah auto-prototype Arduino IDE.
struct InaData {
  uint32_t stamp = 0;
  uint16_t config = 0;
  int16_t raw = 0;
  float busV = NAN;
  float amps = NAN;
  uint8_t error = 0;
};
