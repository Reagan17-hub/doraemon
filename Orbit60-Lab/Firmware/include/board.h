#ifndef BOARD_H
#define BOARD_H

#include "orbit.h"

/* The host tests replace I2C and physical outputs with traceable fakes. */
bool board_init(void);
uint32_t board_now(void);
void board_watchdog(void);
void board_sleep(void);
uint8_t board_keys(void);
bool board_adc(uint16_t *sample);
uint32_t board_ir_code(void);
bool board_console_get(uint8_t *byte);
size_t board_console_room(void);
void board_buzzer(bool enable);
typedef enum { LED_IDLE, LED_PENDING, LED_DONE, LED_FAILED } LedStatus;
bool board_led_clock_ok(void);
LedStatus board_led_poll(void);
bool board_led_submit(const uint16_t *pulses);
void board_led_abort(void);

bool bus_write(uint8_t addr, const uint8_t *bytes, size_t n);
/* F1 receiver uses the >= 3 byte sequence only. */
bool bus_read(uint8_t addr, uint8_t *bytes, size_t n);

#endif
