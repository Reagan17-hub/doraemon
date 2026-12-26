#ifndef LANQIAO_TIMING_H
#define LANQIAO_TIMING_H

/* Pure C99 teaching examples. Use one owner per state object, zero initialize
 * it before first use, and pass valid pointers. No HAL, ISR or board I/O. */
#include <stdbool.h>
#include <stdint.h>

/* 05: Free-running up-counter. The caller must verify no lost edge and
 * 0 < elapsed < ARR + 1. Two counter values cannot reveal a missed lap. */
static inline bool lq_capture_ticks(uint32_t first, uint32_t last, uint32_t arr,
                                    uint32_t *elapsed)
{
    if (first > arr || last > arr || last == first)
        return false;
    *elapsed = last > first ? last - first : (arr - first) + 1u + last;
    return true;
}

typedef enum { LQ_FORCE_LOW, LQ_PWM1, LQ_FORCE_HIGH } LqOutput;
typedef struct {
    uint32_t arr;
    uint32_t ccr; /* Valid only in LQ_PWM1. Never cast ARR+1 into a full register. */
    LqOutput mode;
} LqPwm;

/* 07: Edge aligned, active high. tick_hz is AFTER the prescaler.
 * Round period and pulse width to nearest count. Check actual error separately.
 * A false result leaves the last complete plan untouched. */
static inline bool lq_pwm_plan(uint32_t tick_hz, uint32_t hz, uint16_t permille,
                               uint32_t arr_limit, LqPwm *out)
{
    if (hz == 0u || hz > tick_hz || permille > 1000u)
        return false;
    uint32_t ticks = (uint32_t)(((uint64_t)tick_hz + hz / 2u) / hz);
    if (ticks - 1u > arr_limit)
        return false;
    LqPwm next = {ticks - 1u, 0u, LQ_PWM1};
    if (permille == 0u)
        next.mode = LQ_FORCE_LOW;
    else if (permille == 1000u)
        next.mode = LQ_FORCE_HIGH;
    else {
        next.ccr = (uint32_t)(((uint64_t)ticks * permille + 500u) / 1000u);
        if (next.ccr == 0u || next.ccr >= ticks)
            return false;
    }
    *out = next;
    return true;
}

/* 13: Use monotonic uint32_t ms, with less than one full wrap between
 * base and now. A return > 1 indicates missed deadlines, not fresh data. */
static inline uint32_t lq_periods_due(uint32_t *base, uint32_t now, uint32_t period)
{
    if (!period)
        return 0u;
    uint32_t count = (uint32_t)(now - *base) / period;
    *base += count * period;
    return count;
}

typedef struct {
    uint32_t since;
    bool held;
    bool consumed;
} LqKey;

typedef enum { LQ_NONE, LQ_SHORT, LQ_LONG } LqRelease;

/* 14: Debounced levels, release-triggered actions only. Pass cancel=true
 * during page change or chord takeover, including on the release sample.
 * A cancelled press stays consumed until release. */
static inline LqRelease lq_key_release(LqKey *k, uint32_t now, bool down,
                                        bool cancel, uint32_t limit, bool inclusive)
{
    if (down && !k->held) {
        k->held = true;
        k->since = now;
        k->consumed = false;
    }
    if (!k->held)
        return LQ_NONE;
    k->consumed = k->consumed || cancel;
    if (down)
        return LQ_NONE;
    k->held = false;
    if (k->consumed)
        return LQ_NONE;
    uint32_t duration = now - k->since;
    return (duration > limit || (inclusive && duration == limit)) ? LQ_LONG : LQ_SHORT;
}

/* 12: One channel at 10 Hz. Keep valid calibrated samples in (now-3s,now].
 * Start with the available samples. One event on entering an above-threshold
 * range is an explicit convention, not a claim about an official judge.
 * Reset the whole object after a data gap or calibration/threshold change. */
enum { LQ_WINDOW_CAP = 32 };
typedef struct {
    uint32_t stamp[LQ_WINDOW_CAP];
    uint32_t value[LQ_WINDOW_CAP];
    unsigned head;
    unsigned size;
    bool active;
} LqWindow;

typedef struct {
    uint32_t span_hz;
    bool entered;
} LqRange;

static inline bool lq_range_3s(LqWindow *w, uint32_t now, uint32_t hz,
                               uint32_t limit_hz, LqRange *out)
{
    /* Feed strictly increasing timestamps less than half a wrap apart. */
    if (w->size) {
        unsigned last = (w->head + w->size - 1u) % LQ_WINDOW_CAP;
        uint32_t dt = now - w->stamp[last];
        if (dt == 0u || dt > UINT32_MAX / 2u)
            return false;
    }
    while (w->size && (uint32_t)(now - w->stamp[w->head]) >= 3000u) {
        w->head = (w->head + 1u) % LQ_WINDOW_CAP;
        --w->size;
    }
    if (w->size == LQ_WINDOW_CAP)
        return false;
    unsigned next = (w->head + w->size) % LQ_WINDOW_CAP;
    w->stamp[next] = now;
    w->value[next] = hz;
    ++w->size;
    uint32_t low = hz, high = hz;
    for (unsigned i = 0u; i < w->size; ++i) {
        uint32_t x = w->value[(w->head + i) % LQ_WINDOW_CAP];
        if (x < low)
            low = x;
        if (x > high)
            high = x;
    }
    out->span_hz = high - low;
    out->entered = !w->active && out->span_hz > limit_hz;
    w->active = out->span_hz > limit_hz;
    return true;
}
#endif
