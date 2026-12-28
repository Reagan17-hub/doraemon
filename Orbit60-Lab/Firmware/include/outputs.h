#ifndef OUTPUTS_H
#define OUTPUTS_H

#include "orbit.h"

enum { CHIME_LIMIT = 6, LATCH_GUARD_MS = 3 };
typedef enum {
    NORMAL_LIGHT, RETIRE_DMA, RETIRE_SETTLE, QUIET_DMA, QUIET_SETTLE, CHIME_LOCKED, MUTING
} OutputPhase;

typedef struct {
    Rgb live[LED_COUNT], target[LED_COUNT];
    uint16_t pulses[DMA_WORDS];
    uint32_t led_at, refresh_at, settled_at;
    unsigned bank;
    OutputPhase phase;
    bool scrub;
} Outputs;

void outputs_init(Outputs *out, uint32_t now);
void outputs_service(Outputs *out, Orbit *app);

#endif
