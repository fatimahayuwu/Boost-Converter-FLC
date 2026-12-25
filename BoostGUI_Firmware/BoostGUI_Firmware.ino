/*
  BOOST CONVERTER GUI FIRMWARE V3
  ESP32 - Arduino-ESP32 Core 3.x
  Serial: 115200 baud

  COMMAND:
    r6.0       Set target 6-12 V
    kp0.004    Set Kp
    ki0.2      Set Ki
    kf0.02     Set fuzzy weight
    p          Start PI
    h          Start PI + Fuzzy
    f          Start Fuzzy
    s          STOP
    c          Clear fault
    d          Print status

  Load resistance is estimated automatically from Vout / |Iout|.
  No R_LOAD value needs to be configured manually.

  CSV:
    DATA,ms,mode,vref,vout,vin,duty,iout,ledc_count,pwm_hz,fault
*/

#include <Arduino.h>
#include <Wire.h>
#include <esp_arduino_version.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "InaData.h"

#if ESP_ARDUINO_VERSION_MAJOR != 3
#error "Firmware ini memerlukan Arduino-ESP32 Core 3.x"
#endif

// =====================================================
// PIN CONFIGURATION
// =====================================================

static const int PIN_PWM = 18;
static const int PIN_VIN = 35;
static const int PIN_VOUT = 34;
static const int PIN_OVP_N = 26;
static const int PIN_TRIP_N = 27;
static const int PIN_SDA = 21;
static const int PIN_SCL = 22;

// =====================================================
// HARDWARE AND SENSOR
// =====================================================

// Resistansi beban dihitung otomatis dari Vout / |Iout|.
// Tidak ada nilai resistor tetap yang didefinisikan.

static const float IOUT_MIN_DETECT = 0.0003f;
static const float LOAD_R_MIN = 100.0f;
static const float LOAD_R_MAX = 20000.0f;

static const float IOUT_LIMIT = 0.120f;
static const float VOUT_OVP = 13.0f;

static const float VIN_MIN = 4.80f;
static const float VIN_MAX = 12.00f;

static const float RDIV_OUT = 6.1f;
static const float RDIV_IN = 5.7f;

static const float TRIM_OUT = 1.0668f;
static const float TRIM_IN = 1.0f;

static const uint8_t INA_ADDR = 0x40;
static const float INA_RSHUNT = 0.1f;
static const float INA_BUS_OVP = 14.0f;

// =====================================================
// ADC FILTER AND VIN DIAGNOSTICS
// =====================================================

static const uint32_t VIN_FAULT_DEBOUNCE_MS = 100;
static const float VIN_FILTER_ALPHA = 0.20f;

float vinRaw = 0.0f;
float voutRaw = 0.0f;

float vinAdcVolts = 0.0f;
float voutAdcVolts = 0.0f;

float vinMinWindow = INFINITY;
float vinMaxWindow = -INFINITY;

uint32_t vinOutSince = 0;
bool vinFilterReady = false;

// =====================================================
// PWM AND CONTROL
// =====================================================

static const uint32_t PWM_FREQ = 100000;
static const uint8_t PWM_BITS = 9;

static const uint32_t CONTROL_PERIOD_US = 1000;
static const float TS = 0.001f;

static const float DMAX = 0.65f;

static const float VREF_SLEW = 5.0f;
static const float KAW = 50.0f;

static const float E_MAX = 3.0f;
static const float DE_MAX = 0.3f;
static const float GDU = 0.006f;

static const float NO_RISE_DUTY = 0.12f;
static const uint32_t NO_RISE_GRACE_MS = 700;

// =====================================================
// CONTROL VARIABLES
// =====================================================

float Kp = 0.004f;
float Ki = 0.2f;
float Kf = 0.02f;

float target = 6.0f;
float vref = 0.0f;

float vin = 0.0f;
float vout = 0.0f;
float iout = NAN;

// Estimasi resistansi beban aktual
float loadResistance = NAN;
uint32_t lastLoadEstimateStamp = 0;

float duty = 0.0f;
float integrator = 0.0f;

float eFilt = 0.0f;
float ePrev = 0.0f;

float initialVout = 0.0f;
float initialVin = 0.0f;

uint32_t startMs = 0;
uint32_t noRiseSince = 0;

uint32_t ledcCount = 0;
uint32_t pwmHz = 0;

bool ledcOK = false;
bool inaStarted = false;
bool inaOK = false;

const char* fault = nullptr;

// =====================================================
// OPERATING MODE
// =====================================================

enum Mode : uint8_t {
  STOP_MODE,
  PI_MODE,
  HYBRID_MODE,
  FUZZY_MODE
};

Mode mode = STOP_MODE;

const char* modeName() {
  switch (mode) {
    case PI_MODE: return "PI";
    case HYBRID_MODE: return "PI_FUZZY";
    case FUZZY_MODE: return "FUZZY";
    default: return "STOP";
  }
}

// =====================================================
// TIMER
// =====================================================

hw_timer_t* controlTimer = nullptr;
volatile uint32_t tickCount = 0;

void ARDUINO_ISR_ATTR onTick() {
  ++tickCount;
}

// =====================================================
// INA219
// =====================================================

portMUX_TYPE inaMux = portMUX_INITIALIZER_UNLOCKED;

InaData sharedIna;

bool inaSeen = false;
bool inaTrip = false;

uint32_t inaErrors = 0;
uint8_t inaLastError = 0;
uint8_t inaLastReg = 0;

static const uint32_t INA_STALE_MS = 30;

// =====================================================
// INA219 REGISTER READ
// =====================================================

uint8_t readInaReg(uint8_t reg, uint16_t &value) {
  Wire.beginTransmission(INA_ADDR);

  if (Wire.write(reg) != 1)
    return 103;

  uint8_t e = Wire.endTransmission(true);

  if (e)
    return e;

  if (Wire.requestFrom((uint8_t)INA_ADDR, (uint8_t)2) != 2)
    return 100;

  int hi = Wire.read();
  int lo = Wire.read();

  if (hi < 0 || lo < 0)
    return 100;

  value = ((uint16_t)hi << 8) | (uint16_t)lo;
  return 0;
}

// =====================================================
// INA219 POLLING
// =====================================================

void pollINA() {
  InaData a;

  uint16_t sh = 0;
  uint16_t bus = 0;
  uint8_t reg = 0;

  a.error = readInaReg(0x00, a.config);

  if (!a.error && a.config != 0x399F)
    a.error = 101;

  if (!a.error) {
    reg = 0x01;
    a.error = readInaReg(reg, sh);
  }

  if (!a.error) {
    reg = 0x02;
    a.error = readInaReg(reg, bus);
  }

  if (!a.error && (bus & 1u))
    a.error = 102;

  if (!a.error) {
    a.raw = (int16_t)sh;
    a.amps = (float)a.raw * 1.0e-5f / INA_RSHUNT;
    a.busV = (float)(bus >> 3) * 0.004f;
  }

  a.stamp = millis();

  portENTER_CRITICAL(&inaMux);

  if (a.error) {
    ++inaErrors;
    inaLastError = a.error;
    inaLastReg = reg;
  }

  if (inaSeen &&
      (uint32_t)(a.stamp - sharedIna.stamp) > INA_STALE_MS) {
    inaTrip = true;
  }

  if (a.error ||
      (isfinite(a.amps) && fabsf(a.amps) > IOUT_LIMIT)) {
    inaTrip = true;
  }

  sharedIna = a;
  inaSeen = true;

  portEXIT_CRITICAL(&inaMux);
}

// =====================================================
// INA219 TASK
// =====================================================

void inaTask(void*) {
  TickType_t last = xTaskGetTickCount();

  for (;;) {
    pollINA();
    vTaskDelayUntil(&last, pdMS_TO_TICKS(5));
  }
}

// =====================================================
// INA219 DATA ACCESS
// =====================================================

InaData getINA() {
  InaData a;

  portENTER_CRITICAL(&inaMux);
  a = sharedIna;
  portEXIT_CRITICAL(&inaMux);

  return a;
}

bool getInaTrip() {
  portENTER_CRITICAL(&inaMux);
  bool b = inaTrip;
  portEXIT_CRITICAL(&inaMux);

  return b;
}

bool clearInaTrip() {
  InaData a = getINA();

  bool good =
    inaSeen &&
    !a.error &&
    isfinite(a.amps) &&
    fabsf(a.amps) <= IOUT_LIMIT &&
    a.busV < INA_BUS_OVP &&
    (uint32_t)(millis() - a.stamp) <= INA_STALE_MS;

  if (good) {
    portENTER_CRITICAL(&inaMux);
    inaTrip = false;
    portEXIT_CRITICAL(&inaMux);
  }

  return good;
}

// =====================================================
// ADC READ
// =====================================================

float readPinVolts(int pin) {
  uint32_t sum = 0;
  uint32_t mn = UINT32_MAX;
  uint32_t mx = 0;

  for (int i = 0; i < 8; i++) {
    uint32_t x = analogReadMilliVolts(pin);

    sum += x;

    if (x < mn) mn = x;
    if (x > mx) mx = x;
  }

  sum -= mn;
  sum -= mx;

  return (sum / 6.0f) / 1000.0f;
}

// =====================================================
// SENSOR READING AND FILTER
// =====================================================

void readSensors() {
  vinAdcVolts = readPinVolts(PIN_VIN);
  voutAdcVolts = readPinVolts(PIN_VOUT);

  vinRaw = vinAdcVolts * RDIV_IN * TRIM_IN;
  voutRaw = voutAdcVolts * RDIV_OUT * TRIM_OUT;

  if (!vinFilterReady) {
    vin = vinRaw;
    vout = voutRaw;
    vinFilterReady = true;
  } else {
    vin += VIN_FILTER_ALPHA * (vinRaw - vin);
    vout += VIN_FILTER_ALPHA * (voutRaw - vout);
  }

  if (vin < vinMinWindow) vinMinWindow = vin;
  if (vin > vinMaxWindow) vinMaxWindow = vin;

  InaData a = getINA();

  inaOK =
    inaStarted &&
    inaSeen &&
    !a.error &&
    (uint32_t)(millis() - a.stamp) <= INA_STALE_MS;

  iout = inaOK ? a.amps : NAN;

  // Estimasi resistansi dari Vout / |Iout|
  // Hanya diperbarui ketika ada sampel INA219 baru.
  if (inaOK && a.stamp != lastLoadEstimateStamp) {
    lastLoadEstimateStamp = a.stamp;

    const float currentAbs = fabsf(iout);

    if (isfinite(currentAbs) &&
        currentAbs >= IOUT_MIN_DETECT &&
        isfinite(vout) && vout > 0.0f) {

      const float measuredR = vout / currentAbs;

      if (isfinite(measuredR) &&
          measuredR >= LOAD_R_MIN &&
          measuredR <= LOAD_R_MAX) {

        if (!isfinite(loadResistance)) {
          loadResistance = measuredR;
        } else {
          // Filter estimasi resistansi agar tidak terlalu berisik.
          loadResistance +=
            0.20f * (measuredR - loadResistance);
        }
      }
    }
  }
}

// =====================================================
// RESET VIN DIAGNOSTICS
// =====================================================

void resetVinDiagnostics() {
  vinMinWindow = vin;
  vinMaxWindow = vin;
}

// =====================================================
// PROTECTION CHECK
// =====================================================

const char* protectionCheck() {
  if (!ledcOK) return "LEDC_INIT";
  if (!controlTimer) return "TIMER_INIT";
  if (!inaStarted) return "INA_TASK";
  if (!inaOK) return "INA_INVALID_OR_STALE";

  if (digitalRead(PIN_TRIP_N) == LOW)
    return "HARDWARE_OCP";

  if (digitalRead(PIN_OVP_N) == LOW)
    return "HARDWARE_OVP";

  InaData a = getINA();

  if (vout >= VOUT_OVP)
    return "OUTPUT_OVERVOLTAGE";

  if (a.busV >= INA_BUS_OVP)
    return "INA_BUS_OVERVOLTAGE";

  if (fabsf(iout) > IOUT_LIMIT)
    return "OUTPUT_OVERCURRENT";

  bool vinOut = (vin < VIN_MIN || vin > VIN_MAX);

  if (vinOut) {
    if (vinOutSince == 0)
      vinOutSince = millis();

    if ((uint32_t)(millis() - vinOutSince) >=
        VIN_FAULT_DEBOUNCE_MS) {
      return "VIN_OUT_OF_RANGE";
    }
  } else {
    vinOutSince = 0;
  }

  return nullptr;
}

// =====================================================
// STOP PWM
// =====================================================

void stopPWM() {
  if (ledcOK)
    ledcWrite(PIN_PWM, 0);

  duty = 0.0f;
  ledcCount = 0;
  pwmHz = 0;

  mode = STOP_MODE;

  integrator = 0.0f;
  eFilt = 0.0f;
  ePrev = 0.0f;

  noRiseSince = 0;
}

// =====================================================
// TRIP
// =====================================================

void trip(const char* why) {
  if (!fault) {
    InaData a = getINA();

    Serial.printf(
      "# TRIP %s duty_before_stop=%.5f Vout=%.3f Vin=%.3f INA_bus=%.3f Iout=%.4f INA_error=%u\n",
      why, duty, vout, vin, a.busV, a.amps, a.error
    );

    fault = why;
  }

  stopPWM();
}

// =====================================================
// START CHECKS
// =====================================================

bool startChecks() {
  readSensors();

  if (const char* p = protectionCheck()) {
    Serial.printf("# DENIED %s\n", p);
    return false;
  }

  if (fault) {
    Serial.printf("# DENIED LATCHED_FAULT %s\n", fault);
    return false;
  }

  InaData a = getINA();

  if (vin >= target) {
    Serial.println("# DENIED VIN_MUST_BE_BELOW_TARGET");
    return false;
  }

  if (vout < 3.8f ||
      fabsf(vout - a.busV) > 1.1f) {
    Serial.println("# DENIED OUTPUT_SENSOR_MISMATCH");
    return false;
  }

  // Deteksi beban berdasarkan hasil pengukuran aktual.
  if (!inaOK ||
      !isfinite(iout) ||
      fabsf(iout) < IOUT_MIN_DETECT ||
      !isfinite(loadResistance) ||
      loadResistance < LOAD_R_MIN ||
      loadResistance > LOAD_R_MAX) {

    Serial.printf(
      "# DENIED LOAD_CHECK Vout=%.3f Iout=%.4f Rload_est=%.1f Ohm\n",
      vout, iout, loadResistance
    );

    return false;
  }

  Serial.printf(
    "# LOAD_DETECTED Rload_est=%.1f Ohm\n",
    loadResistance
  );

  return true;
}

// =====================================================
// FUZZY LOGIC
// =====================================================

float clampf(float x, float lo, float hi) {
  return x < lo ? lo : (x > hi ? hi : x);
}

float membership(float x, int k) {
  float center = (k - 2) * 0.5f;
  float y = 1.0f - fabsf(x - center) / 0.5f;

  return y > 0 ? y : 0;
}

float fuzzyStep(float e, float de) {
  float en = clampf(e / E_MAX, -1, 1);
  float dn = clampf(de / DE_MAX, -1, 1);

  float num = 0;
  float den = 0;

  for (int i = 0; i < 5; i++) {
    float mi = membership(en, i);

    for (int j = 0; j < 5; j++) {
      float w = mi * membership(dn, j);

      if (w > 0) {
        num += w * ((i - 2) + (j - 2)) / 4.0f;
        den += w;
      }
    }
  }

  return den > 0 ? num / den : 0;
}

// =====================================================
// PI AND FUZZY CONTROL
// =====================================================

void regulate(float dt) {
  // Setpoint ramp
  vref = fminf(target, vref + VREF_SLEW * dt);

  // Error tegangan
  float e = vref - vout;

  eFilt += 0.3f * (e - eFilt);

  float de = eFilt - ePrev;
  ePrev = eFilt;

  float fz = fuzzyStep(eFilt, de);

  // Fuzzy-only mode
  if (mode == FUZZY_MODE) {
    duty = clampf(
      duty + GDU * (dt / TS) * fz,
      0.0f,
      DMAX
    );
    return;
  }

  // Feedforward
  float ff = clampf(
    1.0f - vin / vref,
    0.0f,
    DMAX
  );

  // Fuzzy correction for hybrid mode
  float fuzzyCorrection =
    (mode == HYBRID_MODE) ? Kf * fz : 0.0f;

  // PI output before saturation
  float u =
    ff + Kp * e + integrator + fuzzyCorrection;

  // Duty saturation
  float d = clampf(u, 0.0f, DMAX);

  // Conditional integration
  bool saturatingHigh = (u > DMAX && e > 0.0f);
  bool saturatingLow  = (u < 0.0f && e < 0.0f);

  float integralAction = 0.0f;

  if (!saturatingHigh && !saturatingLow) {
    integralAction = Ki * e;
  }

  // Back-calculation anti-windup
  integrator += (
    integralAction +
    KAW * (d - u)
  ) * dt;

  // Integral limiter
  integrator = clampf(
    integrator,
    -DMAX,
    DMAX
  );

  duty = d;
}

// =====================================================
// CONTROL STEP
// =====================================================

void controlStep(uint32_t elapsed) {
  readSensors();

  if (const char* p = protectionCheck()) {
    trip(p);
    return;
  }

  if (getInaTrip()) {
    trip("INA_HISTORY_TRIP");
    return;
  }

  if (fault || mode == STOP_MODE)
    return;

  if (elapsed > 3) {
    trip("CONTROL_OVERRUN");
    return;
  }

  if (vin >= target) {
    trip("VIN_REACHED_TARGET");
    return;
  }

  if (vout < 3.5f ||
      !inaOK ||
      !isfinite(iout) ||
      fabsf(iout) < IOUT_MIN_DETECT) {

    trip("LOAD_OR_SENSOR_LOST");
    return;
  }

  InaData a = getINA();

  if (fabsf(vout - a.busV) > 1.1f) {
    trip("ADC_INA_MISMATCH");
    return;
  }

  regulate(elapsed * TS);

  // Startup watchdog
  bool noRise =
    (duty >= NO_RISE_DUTY) &&
    ((vout - vin) <
     (initialVout - initialVin + 0.15f));

  if (noRise) {
    if (noRiseSince == 0)
      noRiseSince = millis();

    if ((uint32_t)(millis() - noRiseSince) >=
        NO_RISE_GRACE_MS) {
      trip("NO_RISE");
      return;
    }
  } else {
    noRiseSince = 0;
  }

  // Proteksi batas duty tetap aktif
  if (duty >= DMAX - 0.001f) {
    trip("DUTY_LIMIT");
    return;
  }

  uint32_t n =
    (uint32_t)(duty * (1u << PWM_BITS) + 0.5f);

  if (!ledcWrite(PIN_PWM, n)) {
    trip("LEDC_WRITE");
    return;
  }

  ledcCount = ledcRead(PIN_PWM);
  pwmHz = ledcCount ? ledcReadFreq(PIN_PWM) : 0;

  if (ledcCount &&
      (pwmHz < 98000 || pwmHz > 102000)) {
    trip("PWM_FREQ_ERROR");
    return;
  }
}

// =====================================================
// SERIAL STATUS
// =====================================================

void printStatus() {
  readSensors();

  InaData a = getINA();

  Serial.printf(
    "# STATUS mode=%s fault=%s "
    "Vin=%.3f Vout=%.3f Iout=%.4f "
    "INA_bus=%.3f INA=%s "
    "duty=%.2f%% PWM=%luHz "
    "target=%.2f Rload_est=%.1f Kp=%.5f Ki=%.3f Kf=%.4f "
    "OVP_N=%d OCP_N=%d "
    "VINraw=%.3f VINadc=%.3f "
    "VINmin=%.3f VINmax=%.3f VINout_ms=%lu\n",

    modeName(),
    fault ? fault : "0",
    vin,
    vout,
    iout,
    a.busV,
    inaOK ? "OK" : "BAD",
    duty * 100,
    (unsigned long)pwmHz,
    target,
    loadResistance,
    Kp,
    Ki,
    Kf,
    digitalRead(PIN_OVP_N),
    digitalRead(PIN_TRIP_N),
    vinRaw,
    vinAdcVolts,
    vinMinWindow,
    vinMaxWindow,
    (unsigned long)(
      vinOutSince ? millis() - vinOutSince : 0
    )
  );

  resetVinDiagnostics();
}

// =====================================================
// SERIAL DATA FOR GUI
// =====================================================

void printData() {
  Serial.printf(
    "DATA,%lu,%s,%.3f,%.3f,%.3f,%.5f,%.5f,%lu,%lu,%s\n",
    (unsigned long)millis(),
    modeName(),
    vref,
    vout,
    vin,
    duty,
    iout,
    (unsigned long)ledcCount,
    (unsigned long)pwmHz,
    fault ? fault : "0"
  );
}

void sendStopAck() {
  Serial.println("# STOPPED");
}

// =====================================================
// SERIAL COMMAND HANDLER
// =====================================================

void handleCommand(char* s) {
  if (!s || !*s)
    return;

  // STOP
  if (!strcmp(s, "s") || !strcmp(s, "STOP")) {
    stopPWM();
    sendStopAck();
    return;
  }

  // STATUS
  if (!strcmp(s, "d") || !strcmp(s, "?")) {
    printStatus();
    return;
  }

  // CLEAR FAULT
  if (!strcmp(s, "c")) {
    stopPWM();
    vinOutSince = 0;
    readSensors();

    if (!protectionCheck() && clearInaTrip()) {
      fault = nullptr;
      Serial.println("# FAULT_CLEARED");
    } else {
      Serial.println(
        "# CLEAR_DENIED: cek penyebab fault dan sensor"
      );
    }

    return;
  }

  char* end = nullptr;

  // TARGET
  if (s[0] == 'r') {
    float x = strtof(s + 1, &end);

    if (end == s + 1 || *end ||
        x < 6.0f || x > 12.0f) {
      Serial.println("# BAD_TARGET");
      return;
    }

    target = x;
    Serial.printf("# TARGET %.3f\n", target);
    return;
  }

  // KP
  if (s[0] == 'k' && s[1] == 'p') {
    float x = strtof(s + 2, &end);

    if (end == s + 2 || *end ||
        x < 0 || x > 0.1f) {
      Serial.println("# BAD_KP");
      return;
    }

    Kp = x;

    Serial.printf(
      "# GAINS Kp=%.5f Ki=%.3f Kf=%.4f\n",
      Kp, Ki, Kf
    );
    return;
  }

  // KI
  if (s[0] == 'k' && s[1] == 'i') {
    float x = strtof(s + 2, &end);

    if (end == s + 2 || *end ||
        x < 0 || x > 100) {
      Serial.println("# BAD_KI");
      return;
    }

    Ki = x;

    Serial.printf(
      "# GAINS Kp=%.5f Ki=%.3f Kf=%.4f\n",
      Kp, Ki, Kf
    );
    return;
  }

  // KF
  if (s[0] == 'k' && s[1] == 'f') {
    float x = strtof(s + 2, &end);

    if (end == s + 2 || *end ||
        x < 0 || x > 0.1f) {
      Serial.println("# BAD_KF");
      return;
    }

    Kf = x;

    Serial.printf(
      "# GAINS Kp=%.5f Ki=%.3f Kf=%.4f\n",
      Kp, Ki, Kf
    );
    return;
  }

  // START CONTROL
  if (!strcmp(s, "p") ||
      !strcmp(s, "h") ||
      !strcmp(s, "f")) {

    if (mode != STOP_MODE) {
      Serial.println(
        "# DENIED ALREADY_RUNNING: kirim s dahulu"
      );
      return;
    }

    if (!startChecks())
      return;

    if (fault) {
      Serial.printf("# DENIED FAULT %s\n", fault);
      return;
    }

    initialVout = vout;
    initialVin = vin;

    vref = vout;

    integrator = 0.0f;
    eFilt = 0.0f;
    ePrev = 0.0f;
    noRiseSince = 0;

    startMs = millis();

    mode =
      !strcmp(s, "p") ?
      PI_MODE :
      (!strcmp(s, "h") ? HYBRID_MODE : FUZZY_MODE);

    Serial.printf(
      "# STARTED mode=%s target=%.2f Kp=%.5f Ki=%.3f Kf=%.4f\n",
      modeName(), target, Kp, Ki, Kf
    );

    return;
  }

  Serial.printf("# UNKNOWN_COMMAND %s\n", s);
}

// =====================================================
// SETUP
// =====================================================

void setup() {
  pinMode(PIN_PWM, OUTPUT);
  digitalWrite(PIN_PWM, LOW);

  pinMode(PIN_OVP_N, INPUT);
  pinMode(PIN_TRIP_N, INPUT);

  Serial.begin(115200);

  // PWM
  ledcOK = ledcAttach(
    PIN_PWM,
    PWM_FREQ,
    PWM_BITS
  );

  // ADC
  analogReadResolution(12);

  analogSetPinAttenuation(PIN_VIN, ADC_11db);
  analogSetPinAttenuation(PIN_VOUT, ADC_11db);

  // I2C
  bool wireOK = Wire.begin(
    PIN_SDA,
    PIN_SCL,
    50000U
  );

  if (!wireOK) {
    Wire.end();
    delay(50);

    wireOK = Wire.begin(
      PIN_SDA,
      PIN_SCL,
      100000U
    );
  }

  // INA219
  if (wireOK) {
    Wire.setTimeOut(10);
    delay(100);

    pollINA();

    inaStarted = (
      xTaskCreatePinnedToCore(
        inaTask,
        "INA219",
        4096,
        nullptr,
        2,
        nullptr,
        0
      ) == pdPASS
    );
  }

  // Control timer
  controlTimer = timerBegin(1000000);

  if (controlTimer) {
    timerAttachInterrupt(controlTimer, &onTick);

    timerAlarm(
      controlTimer,
      CONTROL_PERIOD_US,
      true,
      0
    );
  }

  stopPWM();

  readSensors();
  resetVinDiagnostics();

  Serial.println("# BOOST_GUI_READY baud=115200");

  Serial.println(
    "# CSV DATA,ms,mode,vref,vout,vin,duty,iout,ledc_count,pwm_hz,fault"
  );
}

// =====================================================
// MAIN LOOP
// =====================================================

void loop() {
  static uint32_t prevTick = 0;
  static uint32_t lastPrint = 0;

  static char line[48];
  static uint8_t pos = 0;
  static bool discard = false;

  uint32_t now = tickCount;

  // Control loop
  if (now != prevTick) {
    uint32_t elapsed = now - prevTick;
    prevTick = now;

    controlStep(elapsed);
  }

  // Serial command reception
  while (Serial.available()) {
    int ch = Serial.read();

    if (ch == '\n' || ch == '\r') {
      if (!discard) {
        line[pos] = '\0';
        handleCommand(line);
      }

      pos = 0;
      discard = false;
    }
    else if (ch >= 32 &&
             ch <= 126 &&
             pos < sizeof(line) - 1) {
      if (!discard)
        line[pos++] = (char)ch;
    }
    else {
      discard = true;
      pos = 0;
    }
  }

  uint32_t ms = millis();

  // 20 samples per second for GUI
  if (ms - lastPrint >= 50) {
    lastPrint = ms;

    if (mode != STOP_MODE) {
      printData();
    }
    else if (ms % 1000 < 50) {
      printStatus();
    }
  }
}