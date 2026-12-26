/* Host checks for the pure C99 examples. No STM32 HAL or board access. */
#include <assert.h>
#include "../examples/lanqiao/measurement.h"
#include "../examples/lanqiao/timing.h"

static void check_timing(void)
{
    uint32_t elapsed = 0;
    assert(lq_capture_ticks(9800, 200, 9999, &elapsed) && elapsed == 400);
    assert(lq_capture_ticks(UINT32_MAX - 99u, 300, UINT32_MAX, &elapsed) && elapsed == 400);
    assert(lq_capture_ticks(0, 65535, 65535, &elapsed) && elapsed == 65535);
    assert(!lq_capture_ticks(17, 17, 65535, &elapsed) && elapsed == 65535);
    assert(!lq_capture_ticks(10000, 5, 9999, &elapsed));

    LqPwm pwm = {0};
    assert(lq_pwm_plan(80000000, 10000, 50, 65535, &pwm));
    assert(pwm.arr == 7999 && pwm.ccr == 400 && pwm.mode == LQ_PWM1);
    assert(lq_pwm_plan(80000000, 4000, 475, 65535, &pwm) && pwm.ccr == 9500);
    assert(lq_pwm_plan(80000000, 8000, 475, 65535, &pwm) && pwm.ccr == 4750);
    assert(!lq_pwm_plan(80000000, 1000, 475, 65535, &pwm));
    assert(!lq_pwm_plan(10, 10, 500, 65535, &pwm));
    assert(!lq_pwm_plan(10, 0, 100, 65535, &pwm) && pwm.ccr == 4750);
    assert(lq_pwm_plan(65536, 1, 1000, 65535, &pwm) && pwm.mode == LQ_FORCE_HIGH);
    assert(lq_pwm_plan(65536, 1, 0, 65535, &pwm) && pwm.mode == LQ_FORCE_LOW);

    uint32_t base = 0;
    assert(lq_periods_due(&base, 107, 100) == 1 && base == 100);
    assert(lq_periods_due(&base, 211, 100) == 1 && base == 200);
    assert(lq_periods_due(&base, 408, 100) == 2 && base == 400);
    assert(lq_periods_due(&base, 500, 0) == 0 && base == 400);
    base = UINT32_MAX - 49u;
    assert(lq_periods_due(&base, 149, 100) == 1 && base == 50);

    LqKey key = {0};
    assert(lq_key_release(&key, 0, true, false, 1000, false) == LQ_NONE);
    assert(lq_key_release(&key, 1000, false, false, 1000, false) == LQ_SHORT);
    assert(lq_key_release(&key, 1100, true, false, 1000, true) == LQ_NONE);
    assert(lq_key_release(&key, 2100, false, false, 1000, true) == LQ_LONG);
    assert(lq_key_release(&key, 2110, false, false, 1000, true) == LQ_NONE);
    assert(lq_key_release(&key, 2210, true, false, 1000, false) == LQ_NONE);
    assert(lq_key_release(&key, 2550, true, true, 1000, false) == LQ_NONE);
    assert(lq_key_release(&key, 4210, false, false, 1000, false) == LQ_NONE);
    assert(lq_key_release(&key, UINT32_MAX - 999u, true, false, 1000, false) == LQ_NONE);
    assert(lq_key_release(&key, 1, false, false, 1000, false) == LQ_LONG);
}

static void check_window(void)
{
    LqWindow w = {0};
    LqRange r = {0};
    uint32_t start = UINT32_MAX - 249u;
    assert(lq_range_3s(&w, start, 4000, 1000, &r) && !r.entered);
    assert(lq_range_3s(&w, start + 100u, 4500, 1000, &r) && !r.entered);
    assert(lq_range_3s(&w, start + 200u, 5000, 1000, &r) && !r.entered);
    assert(lq_range_3s(&w, start + 300u, 5001, 1000, &r) && r.entered);
    assert(r.span_hz == 1001 && w.active);
    assert(!lq_range_3s(&w, start + 300u, 9, 1000, &r) && w.size == 4);
    assert(!lq_range_3s(&w, start + 200u, 9, 1000, &r) && w.size == 4);
    for (unsigned i = 4; i < 30; ++i)
        assert(lq_range_3s(&w, start + i * 100u, 5001, 1000, &r) && !r.entered && w.active);
    assert(lq_range_3s(&w, start + 3000u, 5001, 1000, &r) && !w.active);
    assert(r.span_hz == 501 && w.size == 30);
    assert(lq_range_3s(&w, start + 3100u, 4000, 1000, &r) && r.entered);
    w = (LqWindow){0};
    for (unsigned i = 0; i < LQ_WINDOW_CAP; ++i)
        assert(lq_range_3s(&w, i, 1000, 1000, &r));
    assert(!lq_range_3s(&w, 50, 2500, 1000, &r) && w.size == LQ_WINDOW_CAP);
}

int main(void)
{
    check_timing();
    check_window();
    Lq16P2Reading r = lq16p2_convert(999, 1000, 1199);
    assert(!r.temperature_valid && r.humidity_valid && r.humidity_pct == 10 && r.battery_pct == 0);
    r = lq16p2_convert(1000, 999, 1200);
    assert(r.temperature_valid && r.temperature_c == -5 && !r.humidity_valid && r.battery_pct == 10);
    r = lq16p2_convert(1300, 2500, 2800);
    assert(r.temperature_c == -4 && r.humidity_pct == 12 && r.battery_pct == 90);
    assert(lq16p2_convert(0, 0, 1599).battery_pct == 20);
    assert(lq16p2_convert(0, 0, 1600).battery_pct == 30);
    assert(lq16p2_convert(0, 0, 2999).battery_pct == 90);
    assert(lq16p2_convert(0, 0, 3000).battery_pct == 100);

    Lq17Volume q = {0};
    assert(lq17_effective_hz(799) == 0 && lq17_effective_hz(800) == 800);
    assert(lq17_effective_hz(8000) == 8000 && lq17_effective_hz(8001) == 8000);
    for (unsigned i = 0; i < 14; i++)
        assert(lq17_integrate_100ms(&q, 8000));
    assert(q.litres == 0 && q.residue == 112000);
    assert(lq17_integrate_100ms(&q, 8001));
    assert(q.litres == 1 && q.residue == 0);
    q.litres = 999999998;
    q.residue = 119990;
    assert(lq17_integrate_100ms(&q, 800));
    assert(q.litres == 999999999 && q.residue == 790);
    q.litres = UINT32_MAX;
    q.residue = 119999;
    assert(!lq17_integrate_100ms(&q, 8000));
    assert(q.litres == UINT32_MAX && q.residue == 119999);

    uint8_t duty = 5;
    assert(lq17_auto_second(1650, 300, 10, &duty) && duty == 5);
    assert(lq17_auto_second(1649, 300, 10, &duty) && duty == 6);
    assert(lq17_auto_second(1950, 300, 10, &duty) && duty == 6);
    assert(lq17_auto_second(1951, 300, 10, &duty) && duty == 5);
    assert(lq17_auto_second(3300, 300, 10, &duty) && duty == 5);
    assert(!lq17_auto_second(3300, 3300, 10, &duty) && duty == 5);
    duty = 95;
    assert(lq17_auto_second(0, 300, 10, &duty) && duty == 95);

    Lq17Alarm a = {0}, b = {0};
    assert(!lq17_alarm(&a, 0, true));
    assert(!lq17_alarm(&a, 2000, true));
    assert(lq17_alarm(&a, 2001, true));
    assert(!lq17_alarm(&b, 2100, true));
    assert(!lq17_alarm(&a, 2100, false));
    assert(!lq17_alarm(&a, 2200, true));
    assert(lq17_alarm(&b, 4101, true));
    assert(!lq17_alarm(&a, 4200, true));
    assert(!lq17_alarm(&a, 4300, false));
    assert(!lq17_alarm(&a, UINT32_MAX - 999u, true));
    assert(!lq17_alarm(&a, 1000, true));
    assert(lq17_alarm(&a, 1001, true));
    return 0;
}
