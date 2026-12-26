#ifndef LANQIAO_MEASUREMENT_H
#define LANQIAO_MEASUREMENT_H

/* Independent C99 study snippets. Call from one owner of each state object.
 * Inputs are already measured in Hz, mV and monotonic ms. No board I/O. */
#include <stdbool.h>
#include <stdint.h>

typedef struct {
    bool temperature_valid;
    bool humidity_valid;
    int32_t temperature_c;
    uint32_t humidity_pct;
    uint8_t battery_pct;
} Lq16P2Reading;

/* 16P2 p.2. A zero field is not a replacement for its validity flag. */
static inline Lq16P2Reading lq16p2_convert(uint32_t a_hz, uint32_t b_hz, uint16_t mv)
{
    Lq16P2Reading r = {0};
    r.temperature_valid = a_hz >= 1000u;
    r.humidity_valid = b_hz >= 1000u;
    if (r.temperature_valid)
        r.temperature_c = (int32_t)((a_hz - 1000u) / 200u) - 5;
    if (r.humidity_valid)
        r.humidity_pct = 10u + 2u * ((b_hz - 1000u) / 1000u);
    if (mv >= 3000u)
        r.battery_pct = 100u;
    else if (mv >= 1200u)
        r.battery_pct = (uint8_t)(10u + 10u * ((mv - 1200u) / 200u));
    return r;
}

typedef struct {
    uint32_t litres;
    uint32_t residue; /* 1/120000 L units, always less than 120000 */
} Lq17Volume;

/* 17P p.2. Test raw_hz > 8000 for LD1 before applying this limit. */
static inline uint32_t lq17_effective_hz(uint32_t raw_hz)
{
    return raw_hz < 800u ? 0u : (raw_hz > 8000u ? 8000u : raw_hz);
}

/* Exactly one completed 100 ms period. Return false on capacity error.
 * Start or clear with Lq17Volume volume = {0}; clear both fields together. */
static inline bool lq17_integrate_100ms(Lq17Volume *v, uint32_t raw_hz)
{
    if (v->residue >= 120000u)
        return false;
    uint32_t next = v->residue + lq17_effective_hz(raw_hz);
    if (next >= 120000u) {
        if (v->litres == UINT32_MAX)
            return false;
        v->litres++;
        next -= 120000u;
    }
    v->residue = next;
    return true;
}

/* 17P p.3. Call once per second in AUTO. The target unit is 0.5 Bar.
 * Cross-multiply before rounding. On invalid input leave *duty_pct unchanged. */
static inline bool lq17_auto_second(uint16_t mv, uint16_t zero_mv,
                                    uint8_t target_half_bar, uint8_t *duty_pct)
{
    if (mv > 3300u || zero_mv >= 3300u || target_half_bar < 2u || target_half_bar > 19u ||
        *duty_pct < 5u || *duty_pct > 95u)
        return false;
    uint32_t span = 3300u - zero_mv;
    uint32_t twice_p_scaled = mv > zero_mv ? 20u * (uint32_t)(mv - zero_mv) : 0u;
    if (twice_p_scaled < (target_half_bar - 1u) * span && *duty_pct < 95u)
        ++*duty_pct;
    else if (twice_p_scaled > (target_half_bar + 1u) * span && *duty_pct > 5u)
        --*duty_pct;
    return true;
}

typedef struct {
    uint32_t since_ms;
    bool tracking;
    bool lit;
} Lq17Alarm;

/* 17P p.6. Use a separate zero-initialized timer for each condition.
 * Call regularly, including on recovery. A timestamp of zero is valid. */
static inline bool lq17_alarm(Lq17Alarm *alarm, uint32_t now_ms, bool condition)
{
    if (!condition) {
        alarm->tracking = false;
        alarm->lit = false;
    } else if (!alarm->tracking) {
        alarm->tracking = true;
        alarm->since_ms = now_ms;
    } else if ((uint32_t)(now_ms - alarm->since_ms) > 2000u) {
        alarm->lit = true;
    }
    return alarm->lit;
}

#endif
