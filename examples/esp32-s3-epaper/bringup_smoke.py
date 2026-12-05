"""Auto-generated MicroPython Bring-Up Smoke Test for ESP32-S3 E-Paper Desk Widget (ESP32-S3-WROOM-1-N16R8)."""
import time
from machine import Pin, SoftI2C, PWM

BOARD_NAME = "ESP32-S3 E-Paper Desk Widget"
MCU_NAME = "ESP32-S3-WROOM-1-N16R8"
EXPECTED_RAILS = "5V=5.0V, 3V3=3.3V"

def run_bringup():
    print("=" * 56)
    print(f"BRING-UP SMOKE TEST: {BOARD_NAME} ({MCU_NAME})")
    print(f"Verify rails with DMM before test: {EXPECTED_RAILS}")
    print("=" * 56)
    # Scan I2C1 (SCL=GPIO9, SDA=GPIO8)
    i2c_0 = SoftI2C(scl=Pin(9), sda=Pin(8), freq=100000)
    found_0 = [hex(a) for a in i2c_0.scan()]
    print("[I2C1] Devices found:", found_0 if found_0 else "NONE (check pull-ups & power)")
    # Verify SPI1 CS idle HIGH (GPIO10)
    cs_spi1 = Pin(10, Pin.OUT, value=1)
    print("[SPI1] CS pin (GPIO10) driven HIGH (deselected)")
    # Buzzer PWM chime (GPIO_BUZZER_DRIVE on GPIO4)
    bz = PWM(Pin(4), freq=2000, duty_u16=32768)
    time.sleep_ms(120)
    bz.duty_u16(0)
    bz.deinit()
    print("[BUZZER] Played 2kHz chime on GPIO4")
    print("[OK] Bring-up checks complete. Entering 1s heartbeat loop...")
    tick = 0
    while True:
        print(f"[HEARTBEAT] tick={tick}")
        tick += 1
        time.sleep(1)

if __name__ == "__main__":
    run_bringup()
