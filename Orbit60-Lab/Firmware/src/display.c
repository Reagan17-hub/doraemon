#include "lab.h"

/* ORBIT's small capitals, written row by row, most significant pixel first.
   These glyphs and the larger clipped segments are original for this board. */
static const uint8_t face[44][7] = {
    {14,17,19,21,25,17,14}, {4,12,4,4,4,4,14}, {14,17,1,2,4,8,31},
    {30,1,1,14,1,1,30}, {2,6,10,18,31,2,2}, {31,16,16,30,1,1,30},
    {6,8,16,30,17,17,14}, {31,1,2,4,8,8,8}, {14,17,17,14,17,17,14},
    {14,17,17,15,1,2,12},
    {14,17,17,31,17,17,17}, {30,17,17,30,17,17,30}, {15,16,16,16,16,16,15},
    {30,17,17,17,17,17,30}, {31,16,16,30,16,16,31}, {31,16,16,30,16,16,16},
    {15,16,16,19,17,17,15}, {17,17,17,31,17,17,17}, {14,4,4,4,4,4,14},
    {7,2,2,2,2,18,12}, {17,18,20,24,20,18,17}, {16,16,16,16,16,16,31},
    {17,27,21,21,17,17,17}, {17,25,25,21,19,19,17}, {14,17,17,17,17,17,14},
    {30,17,17,30,16,16,16}, {14,17,17,17,21,18,13}, {30,17,17,30,20,18,17},
    {15,16,16,14,1,1,30}, {31,4,4,4,4,4,4}, {17,17,17,17,17,17,14},
    {17,17,17,17,17,10,4}, {17,17,17,21,21,27,17}, {17,17,10,4,10,17,17},
    {17,17,10,4,4,4,4}, {31,1,2,4,8,16,31},
    {0,4,4,0,4,4,0}, {1,1,2,4,8,16,16}, {0,4,4,31,4,4,0},
    {0,0,0,31,0,0,0}, {4,4,4,4,4,0,4}, {0,0,0,0,0,12,12},
    {0,0,0,0,0,0,0}, {17,2,2,4,8,8,17}
};

static unsigned glyph(char c) {
    if (c >= '0' && c <= '9') return (unsigned)(c - '0');
    if (c >= 'A' && c <= 'Z') return (unsigned)(c - 'A') + 10;
    switch (c) {
    case ':': return 36;
    case '/': return 37;
    case '+': return 38;
    case '-': return 39;
    case '!': return 40;
    case '.': return 41;
    case '%': return 43;
    default: return 42;
    }
}

static void dot(uint8_t *fb, unsigned x, unsigned y) {
    if (x < 128u && y < 64u) fb[(y / 8u) * 128u + x] |= (uint8_t)(1u << (y & 7u));
}

static void rect(uint8_t *fb, unsigned x, unsigned y, unsigned w, unsigned h) {
    for (unsigned j = 0; j < h; ++j)
        for (unsigned i = 0; i < w; ++i) dot(fb, x + i, y + j);
}

static void label(uint8_t *fb, unsigned x, unsigned y, const char *s) {
    for (; *s; ++s, x += 6) {
        const uint8_t *rows = face[glyph(*s)];
        for (unsigned j = 0; j < 7; ++j)
            for (unsigned i = 0; i < 5; ++i)
                if (rows[j] & (16u >> i)) dot(fb, x + i, y + j);
    }
}

static void right(uint8_t *fb, unsigned y, const char *s) {
    unsigned x = 127;
    for (const char *p = s; *p; ++p) x -= 6;
    label(fb, x, y, s);
}

static void horizontal(uint8_t *fb, unsigned x, unsigned y) {
    rect(fb, x + 3, y, 15, 4);
    rect(fb, x + 2, y + 1, 17, 2);
}

static void vertical(uint8_t *fb, unsigned x, unsigned y) {
    rect(fb, x, y + 1, 4, 9);
    rect(fb, x + 1, y, 2, 11);
}

static void large(uint8_t *fb, unsigned x, uint8_t digit) {
    /* A B C D E F G, within a 21 by 29 pixel cell. */
    static const uint8_t segments[] = {
        0x3f,0x06,0x5b,0x4f,0x66,0x6d,0x7d,0x07,0x7f,0x6f
    };
    uint8_t s = segments[digit % 10u];
    if (s & 1u)  horizontal(fb, x, 15);
    if (s & 2u)  vertical(fb, x + 17, 18);
    if (s & 4u)  vertical(fb, x + 17, 30);
    if (s & 8u)  horizontal(fb, x, 40);
    if (s & 16u) vertical(fb, x, 30);
    if (s & 32u) vertical(fb, x, 18);
    if (s & 64u) horizontal(fb, x, 28);
}

const char *orbit_rtc_title(RtcState rtc) {
    switch (rtc) {
    case RTC_VALID: return "RTC OK";
    case RTC_UNSET: return "SET TIME";
    case RTC_SOFT: return "SOFT";
    default: return "RTC LOST";
    }
}

static const char *heading(const Orbit *o) {
    switch (o->edit) {
    case SET_HOUR: return "SET HOUR";
    case SET_MINUTE: return "SET MIN";
    case SET_FOCUS: return "SET FOCUS";
    case SET_BREAK: return "SET BREAK";
    default:
        if (o->page == CLOCK_PAGE) return "ORBIT LAB";
        if (o->page == AIR_PAGE)
            return o->air_view == 0 ? "AIR / TEMP" : (o->air_view == 1 ? "AIR / RH" : "AIR / PRESS");
        if (o->page >= LEVEL_PAGE) return page_name(o->page);
        return o->on_break ? "BREAK" : "FOCUS";
    }
}

static const char *status(const Orbit *o) {
    if (o->pll_fault) return "PLL FAIL";
    if (o->dma_fault) return "LED FAIL";
    if (o->adc_fault) return "ADC FAIL";
    if (o->page == POWER_PAGE) return meter_name(o->lab.meter);
    if (o->page == STORE_PAGE) return media_name(o->lab.media);
    if (o->page == SCOPE_PAGE) return scope_name(o->lab.scope);
    if (o->page == LOG_PAGE) return memory_name(o->memory);
    if (o->page == LEVEL_PAGE) return !o->lis_ok ? "NO SENSOR" :
        (!o->level_ok ? "TILT" : (o->stable ? "STEADY" : "MOVING"));
    if (o->page == AIR_PAGE) return o->air_view == 2 ? (o->bmp_ok ? "BMP581" : "NO DATA") :
        (o->sht_ok ? "SHT40" : "NO DATA");
    if (!o->time_known) return "SAFE";
    if (orbit_night(o)) return "NIGHT";
    static const char *const levels[] = { "AUTO", "L1", "L2", "L3", "L4", "L5" };
    return levels[o->brightness % 6u];
}

static void start_screen(const Orbit *o, uint8_t *fb) {
    /* An inclined orbit, a crescent and a small square satellite. */
    for (int y = -12; y <= 12; ++y) {
        for (int x = -22; x <= 22; ++x) {
            int tilt = 4 * y + x;
            int orbit = 49 * x * x + 25 * tilt * tilt;
            int radius = x * x + y * y;
            bool rim = orbit >= 16800 && orbit <= 22500 && (radius > 81 || tilt > 0);
            bool planet = radius <= 64 && (radius >= 45 || (x-3)*(x-3) + (y+2)*(y+2) >= 43);
            if (rim || planet) dot(fb, (unsigned)(26 + x), (unsigned)(33 + y));
        }
    }
    rect(fb, 39, 23, 4, 4);
    label(fb, 60, 30, "SELF TEST");
    label(fb, 2, 55, orbit_rtc_title(o->rtc));
    right(fb, 55, o->adc_seen && !o->adc_fault ? "ADC OK" : "ADC ---");
}

static unsigned scaled(uint8_t *fb, unsigned x, unsigned y, const char *text, unsigned scale) {
    for (; *text; ++text, x += 6u * scale) {
        const uint8_t *rows = face[glyph(*text)];
        for (unsigned j = 0; j < 7; ++j)
            for (unsigned i = 0; i < 5; ++i)
                if (rows[j] & (16u >> i)) rect(fb, x+i*scale, y+j*scale, scale, scale);
    }
    return x;
}

/* Signed magnitude, excluding INT32_MIN. The caller reserves space for suffixes. */
static char *number(char *out, int value, bool decimal) {
    char reverse[12];
    unsigned n = 0;
    if (value < 0) { *out++ = '-'; value = -value; }
    if (decimal) {
        reverse[n++] = (char)('0' + value % 10);
        reverse[n++] = '.';
        value /= 10;
    }
    do {
        reverse[n++] = (char)('0' + value % 10);
        value /= 10;
    } while (value);
    while (n) *out++ = reverse[--n];
    *out = 0;
    return out;
}

static const char *air_text(const Orbit *o, char *out, unsigned view) {
    const char *unit;
    int v;
    if (view == 0) {
        int t = o->temp_centi;
        if (o->fahrenheit) t = (t * 9 + (t < 0 ? -2 : 2)) / 5 + 3200;
        v = (t + (t < 0 ? -5 : 5)) / 10;
        unit = o->fahrenheit ? "F" : "C";
    } else if (view == 1) {
        v = (o->humidity_centi + 5) / 10;
        unit = "%";
    } else {
        v = (int)(o->pressure_pa + 5u) / 10;
        unit = "HPA";
    }
    if (view == 2 ? o->bmp_ok : o->sht_ok) number(out, v, true);
    else { out[0] = out[1] = '-'; out[2] = '.'; out[3] = '-'; out[4] = 0; }
    return unit;
}

static void air_screen(const Orbit *o, uint8_t *fb) {
    char s[16];
    const char *unit = air_text(o, s, o->air_view);
    unsigned x = scaled(fb, 2, 20, s, 3);
    label(fb, x, 20, unit);
    rect(fb, 2, 48, 124, 1);
    for (unsigned i = 1; i <= 2; ++i) {
        unit = air_text(o, s, (o->air_view + i) % 3u);
        unsigned j = 0;
        while (s[j]) ++j;
        s[j++] = ' ';
        while (*unit) s[j++] = *unit++;
        s[j] = 0;
        if (i == 1) label(fb, 2, 55, s);
        else right(fb, 55, s);
    }
}

static int offset(int degrees10) {
    if (degrees10 > 150) return 15;
    if (degrees10 < -150) return -15;
    return degrees10 / 10;
}

static void level_screen(const Orbit *o, uint8_t *fb) {
    char s[16];
    for (int y = -18; y <= 18; ++y)
        for (int x = -18; x <= 18; ++x) {
            int d = x*x + y*y;
            if ((d >= 300 && d <= 335) || (d >= 12 && d <= 20) ||
                ((!x || !y) && d > 120 && d < 300))
                dot(fb, (unsigned)(23+x), (unsigned)(34+y));
        }
    if (o->level_ok) {
        int dx = offset(orbit_roll(o)), dy = offset(orbit_pitch(o));
        while (dx*dx + dy*dy > 225) { dx = dx * 9 / 10; dy = dy * 9 / 10; }
        rect(fb, (unsigned)(22+dx), (unsigned)(33-dy), 3, 3);
    }
    label(fb, 48, 17, "ROLL");
    label(fb, 48, 31, "PITCH");
    for (unsigned i = 0; i < 2; ++i) {
        number(s, i ? orbit_pitch(o) : orbit_roll(o), true);
        right(fb, 17 + 14*i, o->level_ok ? s : "--.-");
    }
    label(fb, 48, 45, o->zero_set ? "REL / DEG" : "ABS / DEG");
    label(fb, 2, 56, o->tap_enabled ? "TAP ON" : "TAP OFF");
    right(fb, 56, o->stable ? "+ ZERO" : "- RESET");
}

static void log_screen(const Orbit *o, uint8_t *fb) {
    char s[16];
    number(s, o->log_count, false);
    unsigned x = scaled(fb, 2, 17, s, 3);
    s[0] = '/';
    number(s+1, o->log_capacity, false);
    label(fb, x, 31, s);
    right(fb, 17, o->log_enabled ? "AUTO" : "PAUSE");
    char *end = number(s, o->log_minutes, false);
    end[0] = ' '; end[1] = 'M'; end[2] = 'I'; end[3] = 'N'; end[4] = 0;
    right(fb, 31, s);
    unsigned cap = o->log_capacity;
    unsigned fill = cap ? (o->log_count * 20u + cap - 1u) / cap : 0;
    for (unsigned i = 0; i < 20; ++i)
        rect(fb, 4 + i*6, i < fill ? 44 : 47, 5, i < fill ? 5 : 2);
    label(fb, 2, 55, o->sht_ok ? "SHT OK" : "NO SHT");
    right(fb, 55, !o->time_known ? "NO TIME" :
          (o->date.year ? orbit_rtc_title(o->rtc) : "NO DATE"));
}

static void output_screen(const Orbit *o, uint8_t *fb) {
    label(fb, 2, 18, "- RING");
    right(fb, 18, o->dma_fault || o->pll_fault ? "FAIL" :
          (o->ring_off ? (orbit_show_ring(o) ? "BACKUP" : "OFF") : "ON"));
    label(fb, 2, 33, "+ OLED");
    right(fb, 33, !o->oled_present ? "ABSENT" :
          (o->oled_off ? (orbit_show_oled(o) ? "BACKUP" : "OFF") : "ON"));
    rect(fb, 2, 48, 124, 1);
    label(fb, 2, 55, "HOLD MODE / BOTH ON");
}

static void suffix(char *s,const char *end) {
    while (*end) *s++=*end++;
    *s=0;
}

static void power_screen(const Lab *v,uint8_t *fb) {
    char s[16];
    if (v->meter==INA_OK) {
        number(s,v->mw,false);
        scaled(fb,2,16,s,2);
        suffix(number(s,v->mv,false)," MV");
        right(fb,16,s);
        suffix(number(s,v->shunt/4,true)," MA");  /* each shunt count is 25 uA */
        right(fb,26,s);
    } else {
        scaled(fb,2,16,"--",2);
        right(fb,18,"INA226");
    }
    label(fb,2,33,"MW");
    label(fb,2,44,"NET UWH");
    number(s,v->energy,false);
    right(fb,44,v->capped?"OVERFLOW":s);
    label(fb,2,55,"HOLD / ZERO ENERGY");
}

static void scope_screen(const Lab *v,uint8_t *fb) {
    char s[16];
    label(fb,1,14,"A");
    label(fb,67,14,"B");
    if (v->have_pair) {
        suffix(number(s,v->a_mv,false)," MV"); label(fb,10,14,s);
        suffix(number(s,v->b_mv,false)," MV"); right(fb,14,s);
    }
    if (v->scope==WAVE_READY) {
        for (unsigned i=0;i<128;i+=4) dot(fb,i,37);
        for (unsigned ch=0;ch<2;++ch) {
            unsigned prev=0;
            for (unsigned x=0;x<LAB_SAMPLES;++x) {
                unsigned y=35u+ch*16u-(v->wave[2*x+ch]*12u+2047u)/4095u;
                if (!x) prev=y;
                unsigned first=y<prev?y:prev, last=y>prev?y:prev;
                rect(fb,x,first,1,last-first+1u);
                prev=y;
            }
        }
    } else {
        label(fb,2,28,v->scope==WAVE_BUSY ? "SAMPLING A / B" : "- RATE    + CAPTURE");
        label(fb,2,41,v->hz ? "HOLD / PWM OFF" : "0-5 V   COMMON GND");
    }
    suffix(number(s,v->rate,false)," HZ");
    label(fb,2,56,s);
    if (v->hz) {
        suffix(number(s,v->duty,false),"% PWM");
        right(fb,56,s);
    } else right(fb,56,"PWM OFF");
}

static void store_screen(const Lab *v,uint8_t *fb) {
    char s[16];
    number(s,(int)v->count,false);
    scaled(fb,2,16,s,2);
    right(fb,16,v->recording ? "ON" : "OFF");
    suffix(number(s,v->interval,false)," S");
    right(fb,26,s);
    unsigned fill=(v->count*122u+NOR_CAPACITY-1u)/NOR_CAPACITY;
    rect(fb,2,36,124,1);
    rect(fb,2,41,124,1);
    rect(fb,2,37,1,4);
    rect(fb,125,37,1,4);
    rect(fb,3,37,fill,4);
    if (v->bad) {
        label(fb,2,45,"HELD SECTORS");
        number(s,v->bad,false);
        right(fb,45,s);
    } else label(fb,2,45,v->streaming ? "STREAMING" : "W25Q128 / 16 MIB");
    label(fb,2,56,v->media==NOR_READY ? "-/+ SEC   HOLD AUTO" : "CHECK U14");
}

void orbit_draw(const Orbit *o, uint8_t *fb) {
    for (unsigned i = 0; i < OLED_BYTES; ++i) fb[i] = 0;
    if (!orbit_show_oled(o)) return;
    if (o->learning) {
        label(fb, 2, 1, "IR / LEARN");
        rect(fb, 2, 11, 124, 1);
        scaled(fb, 2, 20, ir_name(o->learning), 3);
        label(fb, 2, 55, "PRESS REMOTE / 10 S");
        return;
    }
    label(fb, 2, 1, heading(o));
    right(fb, 1, status(o));
    rect(fb, 2, 11, 124, 1);
    if (booting(o)) {
        start_screen(o, fb);
        return;
    }
    if (o->page == AIR_PAGE) { air_screen(o, fb); return; }
    if (o->page == LEVEL_PAGE) { level_screen(o, fb); return; }
    if (o->page == LOG_PAGE) { log_screen(o, fb); return; }
    if (o->page == DISPLAY_PAGE) { output_screen(o, fb); return; }
    if (o->page == POWER_PAGE) { power_screen(&o->lab,fb); return; }
    if (o->page == STORE_PAGE) { store_screen(&o->lab,fb); return; }
    if (o->page == SCOPE_PAGE) { scope_screen(&o->lab,fb); return; }

    uint8_t a, b;
    if (o->page == CLOCK_PAGE) {
        orbit_clock_hm(o, &a, &b);
    } else if (o->edit == SET_FOCUS || o->edit == SET_BREAK) {
        a = o->edit == SET_FOCUS ? o->draft_a : o->draft_b;
        b = 0;
    } else {
        uint32_t t = orbit_remaining_seconds(o);
        a = (uint8_t)(t / 60u);
        b = (uint8_t)(t % 60u);
    }

    large(fb, 12, (uint8_t)(a / 10u));
    large(fb, 37, a);
    large(fb, 70, (uint8_t)(b / 10u));
    large(fb, 95, b);
    rect(fb, 62, 22, 4, 4);
    rect(fb, 62, 33, 4, 4);
    if (o->edit != NO_EDIT) {
        rect(fb, o->edit == SET_MINUTE ? 70 : 12, 46, 46, 2);
        label(fb, 2, 55, "-/+ ADJUST");
        right(fb, 55, (o->edit == SET_HOUR || o->edit == SET_FOCUS) ? "NEXT" : "SAVE");
    } else if (o->page == CLOCK_PAGE) {
        unsigned s = o->wall % 60u;
        char seconds[] = { 'S', 'S', ' ', (char)('0' + s / 10u), (char)('0' + s % 10u), 0 };
        label(fb, 2, 55, orbit_rtc_title(o->rtc));
        right(fb, 55, seconds);
        for (unsigned i = 0; i < 60; ++i) {
            unsigned h = i == s ? 4u : (i % 5u == 0 ? 2u : 1u);
            rect(fb, 4 + i * 2u, 52 - h, 1, h);
        }
    } else {
        const char *text = o->run == RUNNING ? "RUN" : (o->run == PAUSED ? "PAUSED" : "READY");
        label(fb, 2, 55, text);
        unsigned fill = (o->remaining_ms * 72u + orbit_duration(o) - 1u) / orbit_duration(o);
        rect(fb, 49, 55, 77, 1);
        rect(fb, 49, 61, 77, 1);
        rect(fb, 49, 56, 1, 5);
        rect(fb, 125, 56, 1, 5);
        rect(fb, 51, 57, fill, 3);
    }
}
