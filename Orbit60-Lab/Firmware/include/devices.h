#ifndef DEVICES_H
#define DEVICES_H

#include "orbit.h"

typedef struct {
    uint8_t address, contrast, block;
    uint32_t next_probe, heartbeat;
    bool initial, suspended;
    uint8_t shadow[OLED_BYTES];
} Panel;

bool rtc_decode(const uint8_t *regs, uint32_t *seconds);
RtcState rtc_read(uint32_t *seconds);
bool rtc_set(uint32_t seconds);
RtcState rtc_read_full(uint32_t *seconds, Date *date);
bool rtc_set_full(uint32_t seconds, Date date);
void panel_init(Panel *p, uint32_t now);
void panel_service(Panel *p, const uint8_t *frame, uint8_t level, uint32_t now);

#endif
