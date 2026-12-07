// Auto-generated Arduino/C++ Bring-Up Smoke Test for STM32F103 Hardware Board (STM32F103C8T6)
#include <Arduino.h>
#include <Wire.h>

#define PIN_OSC_IN               0  // PD0 (XTAL)
#define PIN_OSC_OUT              1  // PD1 (XTAL)
#define PIN_NRST                 "NRST"  // NRST (SYS)
#define PIN_USB_DM               11  // PA11 (USB)
#define PIN_USB_DP               12  // PA12 (USB)
#define PIN_SWDIO                13  // PA13 (SWD)
#define PIN_SWCLK                14  // PA14 (SWD)
#define PIN_GPIO_BUZZER_DRIVE    0  // PA0 (GPIO)

void scanI2C(TwoWire &wire, const char *busName) {
  Serial.printf("[%s] Scanning I2C 0x08..0x77...\n", busName);
  int found = 0;
  for (uint8_t addr = 0x08; addr <= 0x77; addr++) {
    wire.beginTransmission(addr);
    if (wire.endTransmission() == 0) {
      Serial.printf("  -> Found device at 0x%02X\n", addr);
      found++;
    }
  }
  if (found == 0) Serial.println("  -> NONE (verify pull-ups & rail power)");
}

void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println("=== BRING-UP SMOKE TEST: STM32F103 Hardware Board (STM32F103C8T6) ===");
  Serial.println("Expected rails: 5V=5.0V, 3V3=3.3V");
  // Buzzer quick chime (GPIO_BUZZER_DRIVE on PA0)
  tone(0, 2000, 120);
  Serial.println("[OK] Bring-up setup complete.");
}

void loop() {
  static uint32_t tick = 0;
  Serial.printf("[HEARTBEAT] tick=%lu\n", (unsigned long)(tick++));
  delay(1000);
}
