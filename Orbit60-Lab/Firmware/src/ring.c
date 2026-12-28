#include "pro.h"

_Static_assert(LED_COUNT % LED_BANKS == 0, "Even banks");
_Static_assert(RGB_BANK_LIMIT * LED_BANKS <= 600, "Ring budget exceeded");
_Static_assert(ACTIVE_LIMIT * RGB_CHANNEL_LIMIT <= 320, "Active budget exceeded");
_Static_assert(ZERO_TICKS < ONE_TICKS && BIT_TICKS > ONE_TICKS, "Invalid timing");

static uint8_t max8(uint8_t a, uint8_t b) { return a > b ? a : b; }
static uint8_t clamp(uint8_t x) { return x > RGB_CHANNEL_LIMIT ? RGB_CHANNEL_LIMIT : x; }

static void mark(Rgb *p, unsigned n, Rgb c) {
    Rgb *d = &p[n % LED_COUNT];
    d->r = max8(d->r, c.r);
    d->g = max8(d->g, c.g);
    d->b = max8(d->b, c.b);
}

static void clock_face(const Orbit *o, Rgb *p) {
    uint8_t h, m;
    orbit_clock_hm(o, &h, &m);
    unsigned s = o->wall % 60u;
    unsigned spacing = o->edit != NO_EDIT ? 15u : 30u;
    if (o->edit != NO_EDIT || o->rtc == RTC_VALID || o->sub_ms >= 500u)
        for (unsigned i = 0; i < 60; i += spacing) p[i] = (Rgb){0, 0, 3};
    if (o->edit == SET_HOUR) {
        /* AM marker just above nine o'clock, PM marker just below three. */
        mark(p, h >= 12 ? 16 : 46, (Rgb){24, 0, 3});
        mark(p, (h % 12u) * 5u, (Rgb){38, 14, 0});
        return;
    }
    if (o->edit == SET_MINUTE) {
        mark(p, m, (Rgb){0, 25, 36});
        return;
    }
    mark(p, (h % 12u) * 5u + m / 12u, (Rgb){38, 14, 0});
    mark(p, m, (Rgb){0, 25, 36});
    mark(p, s, (Rgb){34, 0, 0});
    mark(p, s + 59u, (Rgb){9, 0, 0});
    if (o->rtc != RTC_VALID && o->sub_ms < 500u) {
        mark(p, 28, (Rgb){26, 0, 0});
        mark(p, 32, (Rgb){26, 0, 0});
    }
    if (o->feedback && (!o->oled_present || o->oled_off)) {
        for (unsigned i = 0; i < LED_COUNT; ++i) p[i] = (Rgb){0, 0, 0};
        if (o->brightness == 0) {
            for (unsigned i = 0; i < 60; i += 15) p[i] = (Rgb){0, 19, 23};
        } else {
            for (unsigned i = 0; i < o->brightness; ++i) p[i] = (Rgb){25, 0, 0};
        }
    }
}

static void timer_face(const Orbit *o, Rgb *p) {
    if (o->edit == SET_FOCUS || o->edit == SET_BREAK) {
        bool rest = o->edit == SET_BREAK;
        unsigned minutes = rest ? o->draft_b : o->draft_a;
        /* Ring-only editing: tens from 9 o'clock, units from 12 o'clock. */
        p[0] = p[5] = p[45] = p[50] = (Rgb){0, 0, 3};
        p[45 + minutes / 10u] = (Rgb){24, 0, 0};
        p[minutes % 10u] = (Rgb){0, 14, 20};
        p[15] = rest ? (Rgb){20, 0, 0} : (Rgb){0, 16, 0};
        return;
    }
    uint32_t total = orbit_duration(o);
    unsigned n = (o->remaining_ms * 60u + total - 1u) / total;
    const Rgb base = o->on_break ? (Rgb){5, 0, 0} : (Rgb){0, 5, 0};
    for (unsigned i = 0; i < n && i < LED_COUNT; i += 15) p[i] = base;
    if (o->run == RUNNING) {
        mark(p, (total - o->remaining_ms) / 1000u, o->on_break ? (Rgb){16, 7, 0} : (Rgb){0, 12, 18});
    }
    if (n && n <= LED_COUNT) {
        p[n - 1] = o->run == PAUSED ? (Rgb){24, 0, 3} :
                   (o->on_break ? (Rgb){20, 9, 0} : (Rgb){0, 16, 20});
    }
}

static void pro_face(const Orbit *o, Rgb *p) {
    /* Three scale ticks over a 264 degree sweep, or four cardinal markers.
       Even with off-scale readings every face stays within eight channels. */
    if (o->page == AIR_PAGE) {
        int value, full;
        Rgb ink;
        if (o->air_view == 0) {
            value = o->temp_centi + 1000; full = 6000; ink = (Rgb){32, 12, 0};
        } else if (o->air_view == 1) {
            value = o->humidity_centi; full = 10000; ink = (Rgb){0, 22, 35};
        } else {
            value = (int)o->pressure_pa - 95000; full = 10000; ink = (Rgb){22, 0, 35};
        }
        for (unsigned i = 0; i <= 2; ++i) mark(p, 38u + i * 22u, (Rgb){0, 0, 4});
        if (o->air_view == 2 ? o->bmp_ok : o->sht_ok) {
            if (value < 0) value = 0;
            if (value > full) value = full;
            unsigned pos = 38u + (unsigned)((value * 44 + full/2) / full);
            mark(p, pos, ink);
            mark(p, pos + 59, (Rgb){0, 7, 0});
            mark(p, pos + 1, (Rgb){0, 7, 0});
        } else p[30] = (Rgb){26,0,0};
    } else if (o->page == LEVEL_PAGE) {
        int x = orbit_roll(o), y = orbit_pitch(o);
        for (unsigned i = 0; i < 60; i += 15) p[i] = (Rgb){0,0,4};
        if (!o->level_ok) p[30] = (Rgb){26,0,0};
        else if (x*x + y*y <= 25) {
            for (unsigned i = 0; i < 60; i += 15) p[i] = (Rgb){0,25,4};
        } else {
            unsigned pos = (unsigned)(orbit_angle10(x, y) + 3630) / 60u;
            mark(p, pos, (Rgb){36, 15, 0});
            mark(p, pos + 59, (Rgb){10, 0, 0});
            mark(p, pos + 30, (Rgb){0, 0, 14});
        }
    } else if (o->page == LOG_PAGE) {
        unsigned cap = o->log_capacity;
        unsigned n = cap ? (o->log_count * 59u + cap/2u) / cap : 0;
        for (unsigned i = 0; i <= n; i += 10) p[i] = (Rgb){0, 7, 0};
        mark(p, n, o->memory != MEM_READY ? (Rgb){30,0,0} :
             (o->log_enabled ? (Rgb){0,20,28} : (Rgb){26,12,0}));
    } else if (o->page == POWER_PAGE || o->page == SCOPE_PAGE || o->page == STORE_PAGE) {
        const Lab *v=&o->lab;
        for (unsigned i=0;i<4;++i) p[i*15u]=(Rgb){0,0,3};
        if (o->page == POWER_PAGE && v->meter==INA_OK) {
            int ticks = v->shunt / 400;  /* 10 mA per LED */
            if (ticks < -56) ticks=-56;
            if (ticks > 56) ticks=56;
            mark(p,(unsigned)(60 + ticks),ticks<0 ? (Rgb){0,15,27} : (Rgb){29,13,0});
        } else if (o->page == SCOPE_PAGE && v->have_pair) {
            mark(p,(v->a_mv*30u+3300u)/6600u,(Rgb){32,8,0});
            mark(p,60u-(v->b_mv*30u+3300u)/6600u,(Rgb){0,17,31});
        } else if (o->page == STORE_PAGE && v->media==NOR_READY) {
            mark(p,v->count*59u/NOR_CAPACITY,v->recording ? (Rgb){0,25,17} : (Rgb){24,10,0});
        } else p[30]=(Rgb){30,0,0};
    } else {
        for (unsigned i = 0; i < 5; ++i) {
            if (i < orbit_level(o)) p[2*i + 41] = (Rgb){0, 20, 0};
            else p[2*i + 41] = (Rgb){0,0,3};
        }
    }
}

static Rgb dim(Rgb c, unsigned percent) {
    Rgb d = {
        (uint8_t)((c.r * percent + 50) / 100),
        (uint8_t)((c.g * percent + 50) / 100),
        (uint8_t)((c.b * percent + 50) / 100)
    };
    if ((c.r || c.g || c.b) && !d.r && !d.g && !d.b) {
        if (c.r >= c.g && c.r >= c.b) d.r = 1;
        else if (c.g >= c.b) d.g = 1;
        else d.b = 1;
    }
    return d;
}

void orbit_ring(const Orbit *o, Rgb *target) {
    static const uint8_t percent[] = { 0, 10, 22, 40, 65, 100 };
    for (unsigned i = 0; i < LED_COUNT; ++i) target[i] = (Rgb){0, 0, 0};
    if (!orbit_show_ring(o)) return;
    if (booting(o)) {
        unsigned pos = elapsed(o->tick_at, o->boot_at) / 20u;
        mark(target, pos, (Rgb){14, 0, 0});
        mark(target, pos + 20u, (Rgb){0, 14, 0});
        mark(target, pos + 40u, (Rgb){0, 0, 14});
    } else if (o->page == CLOCK_PAGE) {
        clock_face(o, target);
    } else if (o->page == TIMER_PAGE) {
        timer_face(o, target);
    } else {
        pro_face(o, target);
    }
    unsigned k = percent[orbit_level(o)];
    for (unsigned i = 0; i < LED_COUNT; ++i) target[i] = dim(target[i], k);
}

static uint8_t reserve(uint8_t current, uint8_t wanted, unsigned *occupied) {
    if (current || !wanted) return wanted;
    if (*occupied >= ACTIVE_LIMIT) return 0;
    ++*occupied;
    return wanted;
}

/* Budget the union of old and new active channels. A slot being turned off
   is not reusable until a subsequent latch, even within the same LED.
   This also covers the reset wave travelling down the physical chain. */
bool orbit_stage(Rgb *live, const Rgb *target, unsigned bank) {
    if (bank >= LED_BANKS) return false;
    unsigned occupied = 0;
    for (unsigned i = 0; i < LED_COUNT; ++i)
        occupied += !!live[i].r + !!live[i].g + !!live[i].b;
    unsigned sum = 0;
    for (unsigned i = bank; i < LED_COUNT; i += LED_BANKS)
        sum += clamp(target[i].r) + clamp(target[i].g) + clamp(target[i].b);
    bool changed = false;
    for (unsigned i = bank; i < LED_COUNT; i += LED_BANKS) {
        Rgb c = {clamp(target[i].r), clamp(target[i].g), clamp(target[i].b)};
        if (sum > RGB_BANK_LIMIT) {
            c.r = (uint8_t)(c.r * RGB_BANK_LIMIT / sum);
            c.g = (uint8_t)(c.g * RGB_BANK_LIMIT / sum);
            c.b = (uint8_t)(c.b * RGB_BANK_LIMIT / sum);
        }
        /* Never generate a neutral-white fill, including during diagnostics. */
        if (c.r == c.g && c.g == c.b) c.b = 0;
        c.r = reserve(live[i].r, c.r, &occupied);
        c.g = reserve(live[i].g, c.g, &occupied);
        c.b = reserve(live[i].b, c.b, &occupied);
        if (live[i].r != c.r || live[i].g != c.g || live[i].b != c.b) changed = true;
        live[i] = c;
    }
    return changed;
}

void orbit_encode(const Rgb *pixels, uint16_t *words) {
    /* Independent last-line guard. If a caller skips staging, send a valid
       black frame rather than leaving the previous colours latched. */
    unsigned channels = 0;
    bool safe = true;
    for (unsigned i = 0; i < LED_COUNT; ++i) {
        Rgb c = pixels[i];
        channels += !!c.r + !!c.g + !!c.b;
        if (max8(max8(c.r, c.g), c.b) > RGB_CHANNEL_LIMIT ||
            (c.r && c.r == c.g && c.g == c.b)) safe = false;
    }
    safe = safe && channels <= ACTIVE_LIMIT;
    unsigned j = 0;
    for (unsigned i = 0; i < LED_COUNT; ++i) {
        uint32_t grb = ((uint32_t)pixels[i].g << 16) | ((uint32_t)pixels[i].r << 8) | pixels[i].b;
        if (!safe) grb = 0;
        for (uint32_t bit = 1u << 23; bit; bit >>= 1) {
            words[j++] = (grb & bit) ? ONE_TICKS : ZERO_TICKS;
        }
    }
    while (j < DMA_WORDS) words[j++] = 0;
}
