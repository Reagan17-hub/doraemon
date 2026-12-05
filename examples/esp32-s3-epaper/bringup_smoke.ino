// Auto-generated Arduino/C++ Bring-Up Smoke Test for ESP32-S3 E-Paper Desk Widget (ESP32-S3-WROOM-1-N16R8)
#include <Arduino.h>
#include <Wire.h>

#define PIN_NRST                 "EN"  // EN (SYS)
#define PIN_USB_DM               19  // GPIO19 (USB)
#define PIN_USB_DP               20  // GPIO20 (USB)
#define PIN_UART_TX              0  // TXD0 (DBG)
#define PIN_UART_RX              0  // RXD0 (DBG)
#define PIN_I2C1_SDA             8  // GPIO8 (I2C1)
#define PIN_I2C1_SCL             9  // GPIO9 (I2C1)
#define PIN_SPI1_CS              10  // GPIO10 (SPI1)
#define PIN_SPI1_SCK             12  // GPIO12 (SPI1)
#define PIN_SPI1_MOSI            11  // GPIO11 (SPI1)
#define PIN_SPI1_MISO            13  // GPIO13 (SPI1)
#define PIN_GPIO_BUZZER_DRIVE    4  // GPIO4 (GPIO)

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
  Serial.println("=== BRING-UP SMOKE TEST: ESP32-S3 E-Paper Desk Widget (ESP32-S3-WROOM-1-N16R8) ===");
  Serial.println("Expected rails: 5V=5.0V, 3V3=3.3V");
  Wire.begin(8, 9);
  scanI2C(Wire, "I2C1");
  pinMode(10, OUTPUT);
  digitalWrite(10, HIGH); // SPI1 CS idle high
  // Buzzer quick chime (GPIO_BUZZER_DRIVE on GPIO4)
  tone(4, 2000, 120);
  Serial.println("[OK] Bring-up setup complete.");
}

void loop() {
  static uint32_t tick = 0;
  Serial.printf("[HEARTBEAT] tick=%lu\n", (unsigned long)(tick++));
  delay(1000);
}
