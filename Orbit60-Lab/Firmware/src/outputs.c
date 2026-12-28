#include "outputs.h"
#include "board.h"

/* Design stress estimates (mA). They are not current measurements. */
enum { PERIPHERALS_MA = 116 + 36, TONE_MA = 40, LOGIC_MA = LED_COUNT, COLOR_MA = 20 };
_Static_assert(PERIPHERALS_MA + LOGIC_MA + ACTIVE_LIMIT * COLOR_MA <= 372,
               "normal display exceeds stress budget");
_Static_assert(PERIPHERALS_MA + LOGIC_MA + CHIME_LIMIT * COLOR_MA + TONE_MA <= 372,
               "chime exceeds stress budget");
_Static_assert(LATCH_GUARD_MS >= 3, "leave two complete SysTick periods after DMA");

static unsigned active(const Rgb *p) {
    unsigned n = 0;
    for (unsigned i = 0; i < LED_COUNT; ++i)
        n += !!p[i].r + !!p[i].g + !!p[i].b;
    return n;
}

/* The LAB adds flash, a shunt monitor and analog circuitry. Retain
   the brightest indications if a future face exceeds this smaller budget. */
static void quiet_limit(Rgb *p) {
    unsigned n = active(p);
    while (n > CHIME_LIMIT) {
        uint8_t *dim = NULL;
        for (unsigned i = 0; i < LED_COUNT; ++i) {
            uint8_t *v[] = {&p[i].r, &p[i].g, &p[i].b};
            for (unsigned c = 0; c < 3; ++c)
                if (*v[c] && (!dim || *v[c] < *dim)) dim = v[c];
        }
        if (!dim) break;
        *dim = 0;
        --n;
    }
}

static void mute(Outputs *out, Orbit *app) {
    board_buzzer(false);
    app->chime = false;
    out->phase = MUTING;
    out->settled_at = board_now();
}

static void failed(Outputs *out, Orbit *app) {
    mute(out, app);
    board_led_abort();
    out->scrub = true;
    app->dma_fault = true;
}

static void send(Outputs *out, Orbit *app) {
    if (out->phase != NORMAL_LIGHT && active(out->live) > CHIME_LIMIT) {
        failed(out, app);
        return;
    }
    orbit_encode(out->live, out->pulses);
    if (!board_led_submit(out->pulses)) failed(out, app);
}

void outputs_init(Outputs *out, uint32_t now) {
    out->bank = 0;
    out->scrub = true;
    out->phase = NORMAL_LIGHT;
    out->led_at = now + 2u;
    out->refresh_at = now;
    board_buzzer(false);
}

static void regular(Outputs *out, Orbit *app, uint32_t now) {
    if (!due(now, out->led_at)) return;
    out->led_at = now + 4u;
    if (out->scrub) {
        for (unsigned i = 0; i < LED_COUNT; ++i) out->live[i] = (Rgb){0, 0, 0};
        out->scrub = false;
        send(out, app);
        return;
    }
    orbit_ring(app, out->target);
    bool changed = orbit_stage(out->live, out->target, out->bank);
    out->bank = (out->bank + 1u) % LED_BANKS;
    if (changed || elapsed(now, out->refresh_at) >= 1000u) {
        send(out, app);
        out->refresh_at = now;
    }
}

void outputs_service(Outputs *out, Orbit *app) {
    if (app->pll_fault || !board_led_clock_ok()) {
        board_buzzer(false);
        app->chime = false;
        if (!app->pll_fault) board_led_abort();
        app->pll_fault = true;
        return;
    }

    LedStatus status = board_led_poll();
    uint32_t now = board_now(); /* Sample after the hardware completion check. */
    if (status == LED_FAILED) {
        failed(out, app);
        return;
    }
    bool request = app->chime && app->time_known && !orbit_night(app) && !app->dma_fault;
    if (!request) app->chime = false;
    if (!request && out->phase != NORMAL_LIGHT && out->phase != MUTING) {
        mute(out, app);
        return;
    }
    if (status == LED_PENDING) {
        if (out->phase == CHIME_LOCKED || out->phase == RETIRE_SETTLE || out->phase == QUIET_SETTLE)
            failed(out, app);
        return;
    }

    switch (out->phase) {
    case MUTING:
        /* Also wait out a just-completed transfer if the user cancelled
           mid-transition. No normal image is sent before PB0 goes low. */
        if (status == LED_DONE) out->settled_at = now;
        if (elapsed(now, out->settled_at) < LATCH_GUARD_MS) return;
        out->phase = NORMAL_LIGHT;
        out->led_at = now;
        return;

    case NORMAL_LIGHT:
        if (status == LED_DONE && !out->scrub) app->dma_fault = false;
        if (!request || out->scrub) {
            if (out->scrub) app->chime = false;
            regular(out, app, now);
            return;
        }
        board_buzzer(false);
        orbit_ring(app, out->target);
        quiet_limit(out->target);
        /* Frame one only retires channels. The old/new union is a subset
           of the existing ten-channel image, while the buzzer is off. */
        for (unsigned i = 0; i < LED_COUNT; ++i) {
            if (!out->target[i].r) out->live[i].r = 0;
            if (!out->target[i].g) out->live[i].g = 0;
            if (!out->target[i].b) out->live[i].b = 0;
        }
        out->phase = RETIRE_DMA;
        send(out, app);
        return;

    case RETIRE_DMA:
    case QUIET_DMA:
        if (status != LED_DONE) {
            failed(out, app);
            return;
        }
        out->settled_at = now;
        out->phase = out->phase == RETIRE_DMA ? RETIRE_SETTLE : QUIET_SETTLE;
        return;

    case RETIRE_SETTLE:
    case QUIET_SETTLE:
        if (status != LED_IDLE) {
            failed(out, app);
            return;
        }
        if (elapsed(now, out->settled_at) < LATCH_GUARD_MS) return;
        if (out->phase == RETIRE_SETTLE) {
            /* Every residual channel belongs to the new frame. The union
               of these two frames contains at most eight active channels. */
            for (unsigned i = 0; i < LED_COUNT; ++i) out->live[i] = out->target[i];
            out->phase = QUIET_DMA;
            send(out, app);
            return;
        }
        out->phase = CHIME_LOCKED;
        app->chime_at = app->tick_at;
        /* fall through */
    case CHIME_LOCKED:
        /* No LED writes between the two pulses. Require a clean, idle DMA
           channel and a still-locked clock each time PB0 is asserted. */
        if (status != LED_IDLE || active(out->live) > CHIME_LIMIT ||
            !board_led_clock_ok() || board_led_poll() != LED_IDLE) {
            failed(out, app);
            return;
        }
        board_buzzer(orbit_buzz(app));
        return;
    default:
        failed(out, app);
        return;
    }
}
