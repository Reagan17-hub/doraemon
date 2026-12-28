#include "orbit.h"

/* DS3231 century bit clear. No calendar extrapolation into 2100. */
static unsigned days(unsigned year, unsigned month) {
    static const uint8_t table[] = {31,28,31,30,31,30,31,31,30,31,30,31};
    return table[month - 1u] + (unsigned)(month == 2u && !(year % 4u));
}

bool valid_date(Date d) {
    return d.year >= 2000 && d.year <= 2099 && d.month >= 1 &&
           d.month <= 12 && d.day >= 1 && d.day <= days(d.year, d.month);
}

unsigned iso_dow(Date d) {
    if (!valid_date(d)) return 0;
    unsigned years = d.year - 2000u;
    unsigned n = 365u * years + (years + 3u) / 4u + d.day - 1u;
    for (unsigned m = 1; m < d.month; ++m) n += days(d.year, m);
    return (n + 5u) % 7u + 1u; /* 2000-01-01 Saturday */
}

Date next_day(Date d) {
    if (!valid_date(d)) return (Date){0};
    if (++d.day <= days(d.year, d.month)) return d;
    d.day = 1;
    if (++d.month <= 12u) return d;
    d.month = 1;
    if (++d.year > 2099u) return (Date){0};
    return d;
}
