/* Host checks for the pure C99 examples. No STM32 HAL or board access. */
#include <assert.h>
#include "../examples/lanqiao/measurement.h"

int main(void)
{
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
