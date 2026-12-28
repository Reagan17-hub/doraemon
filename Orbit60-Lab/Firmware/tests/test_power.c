#include "board.h"
#include "outputs.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define ENSURE(x) do { if (!(x)) { fprintf(stderr, "FAIL power line %d: %s\n", \
    __LINE__, #x); exit(1); } } while (0)

/* Decode the real DMA waveform, so a test cannot pass solely on software
   state. 'last' represents the latest transfer acknowledged by the fake. */
static struct {
    uint32_t now, sent_at, tc_at, last_off, highs[2], lows[2];
    uint8_t last[180], pending[180];
    unsigned submitted, confirmed, start_seq, current_union, up, down;
    bool clock_ok, busy, tone, tone_seen, expect_chime, reject_next, stalled;
    bool inject_error, forget_done;
} hw;
static Orbit a;
static Outputs out;
static unsigned max_quiet, max_tone, max_transition, scenarios;
static unsigned tone_delay;

static unsigned count(const uint8_t *bytes) {
    unsigned n = 0;
    for (unsigned i = 0; i < 180; ++i) n += bytes[i] != 0;
    return n;
}

static void budget(unsigned n, bool high) {
    unsigned ma = 116u + 36u + 60u + 20u * n + (high ? 40u : 0u);
    ENSURE(ma <= 372 && n <= (high ? 6u : 8u));
    if (high && ma > max_tone) max_tone = ma;
    if (!high && ma > max_quiet) max_quiet = ma;
}

uint32_t board_now(void) { return hw.now; }
bool board_led_clock_ok(void) { return hw.clock_ok; }

void board_buzzer(bool enable) {
    if (enable) {
        ENSURE(hw.clock_ok && hw.expect_chime && !hw.busy && !hw.inject_error);
        ENSURE(hw.confirmed >= hw.start_seq + 2 && hw.current_union <= 6);
        ENSURE(elapsed(hw.now, hw.tc_at) >= 3);
        ENSURE(out.phase == CHIME_LOCKED && !a.dma_fault && !a.pll_fault);
        if (!hw.tone) {
            ENSURE(hw.up < 2);
            hw.highs[hw.up++] = hw.now;
            hw.tone_seen = true;
        }
    } else if (hw.tone) {
        ENSURE(hw.down < 2);
        hw.last_off = hw.now;
        hw.lows[hw.down++] = hw.now;
    }
    hw.tone = enable;
    budget(count(hw.last), enable);
}

bool board_led_submit(const uint16_t *pulses) {
    ENSURE(!hw.busy && !hw.tone && hw.clock_ok);
    ENSURE(out.phase != CHIME_LOCKED);
    if (hw.tone_seen) ENSURE(elapsed(hw.now, hw.last_off) >= 3);
    if (hw.reject_next) {
        hw.reject_next = false;
        return false;
    }
    unsigned both = 0;
    for (unsigned i = 0; i < 180; ++i) {
        unsigned code = 0;
        for (unsigned b = 0; b < 8; ++b) {
            unsigned value = pulses[8 * i + b];
            ENSURE(value == ZERO_TICKS || value == ONE_TICKS);
            code = code * 2u + (value == ONE_TICKS);
        }
        ENSURE(code <= 40);
        hw.pending[i] = (uint8_t)code;
        both += !!(hw.last[i] || hw.pending[i]);
    }
    for (unsigned i = 1440; i < DMA_WORDS; ++i) ENSURE(!pulses[i]);
    if (out.phase == RETIRE_DMA) {
        ENSURE(count(hw.pending) <= 6);
        for (unsigned i = 0; i < 180; ++i) ENSURE(!hw.pending[i] || hw.last[i]);
    }
    if (out.phase == QUIET_DMA) {
        ENSURE(both <= 6 && elapsed(hw.now, hw.tc_at) >= 3);
    }
    if (both > max_transition) max_transition = both;
    budget(both, false);
    hw.current_union = both;
    hw.busy = true;
    hw.sent_at = hw.now;
    hw.submitted++;
    return true;
}

void board_led_abort(void) {
    ENSURE(!hw.tone);
    hw.busy = false;
    hw.inject_error = false;
    hw.stalled = false;
}

LedStatus board_led_poll(void) {
    if (hw.inject_error) return LED_FAILED;
    if (!hw.busy) return LED_IDLE;
    if (hw.forget_done) {
        hw.forget_done = false;
        hw.busy = false;
        return LED_IDLE;
    }
    if (hw.stalled) return elapsed(hw.now, hw.sent_at) < 8 ? LED_PENDING : LED_FAILED;
    if (elapsed(hw.now, hw.sent_at) < 3) return LED_PENDING;
    memcpy(hw.last, hw.pending, sizeof hw.last);
    hw.confirmed++;
    hw.busy = false;
    hw.tc_at = hw.now;
    return LED_DONE;
}

static void step(void) {
    orbit_tick(&a, ++hw.now);
    outputs_service(&out, &a);
    budget(count(hw.last), hw.tone);
}

static void steps(unsigned n) {
    while (n--) step();
}

static void reach(OutputPhase desired) {
    unsigned limit = 80;
    while (out.phase != desired && limit--) step();
    ENSURE(out.phase == desired);
}

static void setup(uint32_t start) {
    memset(&hw, 0, sizeof hw);
    memset(&out, 0, sizeof out);
    hw.now = start;
    hw.clock_ok = true;
    orbit_init(&a, start);
    orbit_sample_rtc(&a, RTC_VALID, 10u * 3600u + 8u * 60u + 37u);
    orbit_ambient(&a, 4095);
    a.starting = false;
    outputs_init(&out, start);
    steps(70);
    ENSURE(!hw.busy && count(hw.last) == 8 && !hw.tone);
    Rgb ordinary[LED_COUNT];
    orbit_ring(&a, ordinary);
    ENSURE(!memcmp(ordinary, out.live, sizeof ordinary));
    hw.start_seq = hw.confirmed;
    hw.expect_chime = true;
    ++scenarios;
}

static void expire(void) {
    a.run = RUNNING;
    a.remaining_ms = 1;
    step();
}

static void normal_alert(void) {
    setup(UINT32_MAX - 75u);
    uint32_t start = hw.now + 1;
    expire();
    ENSURE(a.chime && out.phase == RETIRE_DMA && !hw.tone);
    reach(CHIME_LOCKED);
    tone_delay = elapsed(hw.now, start);
    ENSURE(tone_delay == 12 && hw.tone && count(hw.last) == 6);
    unsigned submitted = hw.submitted;
    steps(79); ENSURE(hw.tone);
    step(); ENSURE(!hw.tone);
    steps(99); ENSURE(!hw.tone && out.phase == CHIME_LOCKED);
    step(); ENSURE(hw.tone && hw.submitted == submitted);
    steps(79); ENSURE(hw.tone);
    step(); ENSURE(!hw.tone && out.phase == MUTING && hw.submitted == submitted);
    ENSURE(hw.up == 2 && hw.down == 2);
    ENSURE(elapsed(hw.lows[0], hw.highs[0]) == 80);
    ENSURE(elapsed(hw.highs[1], hw.lows[0]) == 100);
    ENSURE(elapsed(hw.lows[1], hw.highs[1]) == 80);
    for (unsigned i = 1; i < PAGE_COUNT; ++i) orbit_event(&a, MODE_TAP);
    steps(60);
    ENSURE(out.phase == NORMAL_LIGHT && count(hw.last) == 8 && !a.chime);
    ENSURE(hw.submitted > submitted);
}

static void abort_cases(void) {
    const OutputPhase phases[] = {RETIRE_DMA, RETIRE_SETTLE, QUIET_DMA, QUIET_SETTLE, CHIME_LOCKED};
    for (unsigned i = 0; i < sizeof phases / sizeof phases[0]; ++i) {
        setup(0);
        expire();
        reach(phases[i]);
        unsigned up = hw.up;
        hw.inject_error = true;
        step();
        ENSURE(!hw.tone && a.dma_fault && !a.chime && out.phase == MUTING);
        steps(310);
        ENSURE(hw.up == up && !hw.busy && !a.dma_fault && !hw.tone);
        setup(0);
        expire();
        reach(phases[i]);
        up = hw.up;
        orbit_event(&a, MODE_TAP);
        step();
        ENSURE(!hw.tone && !a.chime);
        steps(310);
        ENSURE(hw.up == up && out.phase == NORMAL_LIGHT && !hw.tone);
    }
    for (unsigned second = 0; second < 2; ++second) {
        for (unsigned fault = 0; fault < 3; ++fault) {
            setup(0);
            if (!second && !fault) hw.reject_next = true;
            expire();
            if (second) reach(RETIRE_SETTLE);
            if (fault == 0 && second) hw.reject_next = true;
            if (fault) {
                reach(second ? QUIET_DMA : RETIRE_DMA);
                if (fault == 1) hw.stalled = true;
                else hw.forget_done = true;
            }
            steps(310);
            ENSURE(!hw.tone && !hw.up && !a.chime && !a.dma_fault);
        }
    }
    setup(0);
    expire(); reach(CHIME_LOCKED);
    hw.clock_ok = false;
    step();
    ENSURE(!hw.tone && !a.chime && a.pll_fault);
    steps(300); ENSURE(hw.up == 1);
    setup(0);
    a.wall = 23u * 3600u;
    expire(); steps(300); ENSURE(!hw.up);
    setup(0);
    expire(); reach(CHIME_LOCKED);
    a.wall = 22u * 3600u;
    step(); ENSURE(!hw.tone && !a.chime);
    steps(300); ENSURE(hw.up == 1);
    setup(0);
    /* A clock face requested for a diagnostic event has ten channels.
       Exercise actual trimming, beyond the naturally eight-channel READY face. */
    a.chime = true;
    a.chime_at = hw.now;
    step(); reach(CHIME_LOCKED);
    ENSURE(count(hw.last) == 6 && hw.tone);
    steps(300);
    ENSURE(hw.up == 2 && !hw.tone && count(hw.last) == 8);
}

void test_power(void) {
    normal_alert();
    abort_cases();
    ENSURE(max_quiet == 372 && max_tone == 372 && max_transition == 8);
    printf("PASS interlock: %u scenarios / DMA TC + 3 tick guards / first tone +%u ms in fake\n",
           scenarios, tone_delay);
    printf("LIMIT old_new_union=%u chime_union=6 off_peak=%u mA on_peak=%u mA (stress model)\n",
           max_transition, max_quiet, max_tone);
}
