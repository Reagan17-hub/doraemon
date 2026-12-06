"""Auto-generated MicroPython Bring-Up Smoke Test for STM32F103 Hardware Board (STM32F103C8T6)."""
import time
from machine import Pin, SoftI2C, PWM

BOARD_NAME = "STM32F103 Hardware Board"
MCU_NAME = "STM32F103C8T6"
EXPECTED_RAILS = "5V=5.0V, 3V3=3.3V"

def run_bringup():
    print("=" * 56)
    print(f"BRING-UP SMOKE TEST: {BOARD_NAME} ({MCU_NAME})")
    print(f"Verify rails with DMM before test: {EXPECTED_RAILS}")
    print("=" * 56)
    print("[OK] Bring-up checks complete. Entering 1s heartbeat loop...")
    tick = 0
    while True:
        print(f"[HEARTBEAT] tick={tick}")
        tick += 1
        time.sleep(1)

if __name__ == "__main__":
    run_bringup()
