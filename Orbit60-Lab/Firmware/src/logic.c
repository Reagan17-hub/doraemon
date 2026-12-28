#include "orbit.h"

uint32_t orbit_duration(const Orbit *o) {
    return (uint32_t)(o->on_break ? o->rest : o->focus) * 60000u;
}

uint32_t orbit_remaining_seconds(const Orbit *o) {
    return (o->remaining_ms + 999u) / 1000u;
}

void orbit_init(Orbit *o, uint32_t now) {
    *o = (Orbit){
        .boot_at = now, .tick_at = now, .wall = 12u * 3600u,
        .ticks_per_s = 1000, .focus = 25, .rest = 5, .auto_level = 1,
        .starting = true, .rtc = RTC_LOST, .page = CLOCK_PAGE, .run = READY,
        .log_minutes = 15, .log_enabled = true, .log_capacity = LOG_CAPACITY,
        .lab = { .rate=2000, .interval=60 }
    };
    o->remaining_ms = orbit_duration(o);
}

void orbit_clock_hm(const Orbit *o, uint8_t *hour, uint8_t *minute) {
    if (o->edit == SET_HOUR || o->edit == SET_MINUTE) {
        *hour = o->draft_a;
        *minute = o->draft_b;
    } else {
        *hour = (uint8_t)(o->wall / 3600u);
        *minute = (uint8_t)((o->wall / 60u) % 60u);
    }
}

bool orbit_night(const Orbit *o) {
    return o->time_known && (o->wall >= 22u * 3600u || o->wall < 7u * 3600u);
}

uint8_t orbit_level(const Orbit *o) {
    if (!o->time_known || orbit_night(o) || o->adc_fault) return 1;
    return o->brightness ? o->brightness : o->auto_level;
}

bool orbit_buzz(const Orbit *o) {
    if (!o->chime || !o->time_known || orbit_night(o)) return false;
    uint32_t t = elapsed(o->tick_at, o->chime_at);
    return t < 80u || (t >= 180u && t < 260u);
}

void orbit_tick(Orbit *o, uint32_t now) {
    uint32_t raw = elapsed(now, o->tick_at);
    o->tick_at = now;
    if (o->starting && elapsed(now, o->boot_at) >= BOOT_ANIMATION_MS) o->starting = false;
    if (o->edit != NO_EDIT && elapsed(now, o->edit_at) >= 30000u) o->edit = NO_EDIT;
    if (o->chime && elapsed(now, o->chime_at) >= 260u) o->chime = false;
    if (o->feedback && elapsed(now, o->feedback_at) >= 1400u) o->feedback = false;
    if (o->learning && elapsed(now, o->learn_at) >= 10000u) o->learning = 0;

    /* A 90-minute gap can overflow raw * 1000. Split before multiplication.
       Correct elapsed time from measured HSI ticks per RTC second. Never derive
       timer time from wall-clock differences, even during a manual time set. */
    uint32_t whole = raw / o->ticks_per_s;
    uint32_t part = (raw % o->ticks_per_s) * 1000u + o->scale_remainder;
    uint32_t ms = part / o->ticks_per_s;
    o->scale_remainder = (uint16_t)(part % o->ticks_per_s);
    o->runtime_ms += whole * 1000u + ms;
    uint32_t frac = o->sub_ms + ms;
    uint32_t next = o->wall + whole + frac / 1000u;
    while (next >= 86400u) {
        next -= 86400u;
        o->date = next_day(o->date);
    }
    o->wall = next;
    o->sub_ms = (uint16_t)(frac % 1000u);

    if (o->run != RUNNING) return;
    if (whole <= o->remaining_ms / 1000u && whole * 1000u + ms < o->remaining_ms) {
        o->remaining_ms -= whole * 1000u + ms;
        return;
    }
    o->on_break = !o->on_break;
    o->run = READY;
    o->remaining_ms = orbit_duration(o);
    if (o->edit == NO_EDIT) o->page = TIMER_PAGE;
    o->chime_at = now;
    o->chime = o->time_known && !orbit_night(o);
}

void orbit_sample_rtc(Orbit *o, RtcState status, uint32_t sec) {
    /* A failed save leaves the user's soft time authoritative for this boot.
       Do not silently overwrite the clock (or a reconnected RTC). */
    if (o->rtc == RTC_SOFT || o->save_now) return;
    if (status != RTC_VALID || sec >= 86400u) {
        o->rtc = status == RTC_LOST ? RTC_LOST : RTC_UNSET;
        o->have_rtc_sample = false;
        o->edge_count = 0;
        if (o->rtc == RTC_UNSET) {
            o->time_known = false;
            o->date = (Date){0};
        }
        return;
    }
    if (o->have_rtc_sample && sec == o->last_rtc_s) {
        if (elapsed(o->tick_at, o->last_edge) > 1800u) {
            o->rtc = RTC_UNSET;
            o->time_known = false;
            o->date = (Date){0};
            o->edge_count = 0;
        }
        return;
    }
    uint32_t span = elapsed(o->tick_at, o->last_edge);
    bool sequential = o->have_rtc_sample && sec == (o->last_rtc_s + 1u) % 86400u
                      && span >= 600u && span <= 1400u;
    if (!sequential || o->edge_count == 0) {
        o->edge_base = o->tick_at;
        o->edge_count = sequential ? 1 : 0;
    } else if (++o->edge_count == 33u) {
        uint32_t rate = (elapsed(o->tick_at, o->edge_base) + 16u) / 32u;
        if (rate >= 960u && rate <= 1040u) {
            o->ticks_per_s = (uint16_t)rate;
            o->scale_remainder = 0;
        }
        o->edge_base = o->tick_at;
        o->edge_count = 1;
    }
    o->rtc = RTC_VALID;
    o->time_known = true;
    o->have_rtc_sample = true;
    o->last_edge = o->tick_at;
    o->last_rtc_s = sec;
    o->wall = sec;
    o->sub_ms = 0;
}

void orbit_saved(Orbit *o, bool ok) {
    o->save_now = false;
    o->have_rtc_sample = false;
    o->edge_count = 0;
    o->rtc = ok ? RTC_VALID : RTC_SOFT;
}

void orbit_ambient(Orbit *o, uint16_t sample) {
    static const uint16_t edge[4] = { 400, 1150, 2050, 3100 };
    if (sample > 4095u) sample = 4095;
    if (!o->adc_seen) {
        o->adc = sample;
        o->adc_seen = true;
        o->auto_level = 1;
        while (o->auto_level < 5 && sample >= edge[o->auto_level - 1]) o->auto_level++;
        return;
    }
    o->adc = (uint16_t)((o->adc * 7u + sample + 4u) / 8u);
    while (o->auto_level < 5 && o->adc >= edge[o->auto_level - 1] + 64u) o->auto_level++;
    while (o->auto_level > 1 && o->adc < edge[o->auto_level - 2] - 64u) o->auto_level--;
}

static uint8_t cycle(uint8_t value, uint8_t low, uint8_t high, bool up) {
    if (up) return value >= high ? low : (uint8_t)(value + 1);
    return value <= low ? high : (uint8_t)(value - 1);
}

static void edit_event(Orbit *o, Event event) {
    o->edit_at = o->tick_at;
    if (event == MODE_HOLD) {
        o->edit = NO_EDIT;
        return;
    }
    if (event == MODE_TAP) {
        switch (o->edit) {
        case SET_HOUR:
            o->edit = SET_MINUTE;
            return;
        case SET_FOCUS:
            o->edit = SET_BREAK;
            return;
        case SET_MINUTE:
            o->wall = o->draft_a * 3600u + o->draft_b * 60u;
            o->sub_ms = 0;
            o->time_known = true;
            o->save_now = true;
            break;
        case SET_BREAK:
            o->focus = o->draft_a;
            o->rest = o->draft_b;
            o->remaining_ms = orbit_duration(o);
            orbit_changed(o, SET_PERIOD);
            break;
        default:
            break;
        }
        o->edit = NO_EDIT;
        return;
    }
    bool up = event == PLUS;
    switch (o->edit) {
    case SET_HOUR:   o->draft_a = cycle(o->draft_a, 0, 23, up); break;
    case SET_MINUTE: o->draft_b = cycle(o->draft_b, 0, 59, up); break;
    case SET_FOCUS:  o->draft_a = cycle(o->draft_a, 1, 90, up); break;
    case SET_BREAK:  o->draft_b = cycle(o->draft_b, 1, 30, up); break;
    default: break;
    }
}

void orbit_changed(Orbit *o, uint16_t mask) {
    o->dirty |= mask;
    ++o->revision;
    o->changed_at = o->tick_at;
}

bool orbit_zero(Orbit *o, bool enable) {
    if (enable && (!o->lis_ok || !o->stable || !o->level_ok)) return false;
    o->zero_set = enable;
    o->zero_roll = enable ? o->roll10 : 0;
    o->zero_pitch = enable ? o->pitch10 : 0;
    orbit_changed(o, SET_ZERO);
    return true;
}

void orbit_outputs(Orbit *o, bool ring, bool oled) {
    if (!ring && !oled) return;
    o->ring_off = !ring;
    o->oled_off = !oled;
    orbit_changed(o, SET_OUTPUTS);
}

bool orbit_show_oled(const Orbit *o) {
    return !o->oled_off || o->dma_fault || o->pll_fault;
}

bool orbit_show_ring(const Orbit *o) {
    return !o->ring_off || !o->oled_present;
}

static const uint8_t intervals[] = {1, 5, 15, 30, 60};

bool orbit_interval(uint8_t minutes) {
    for (unsigned i = 0; i < sizeof intervals; ++i) if (intervals[i] == minutes) return true;
    return false;
}

static void pro_event(Orbit *o, Event e) {
    bool up = e == PLUS;
    if (o->page == AIR_PAGE) {
        if (e == MODE_HOLD) {
            o->fahrenheit = !o->fahrenheit;
            orbit_changed(o, SET_UNIT);
        } else o->air_view = cycle(o->air_view, 0, 2, up);
    } else if (o->page == LEVEL_PAGE) {
        if (e == MODE_HOLD) {
            o->tap_enabled = !o->tap_enabled;
            orbit_changed(o, SET_TAP);
        } else (void)orbit_zero(o, up);
    } else if (o->page == LOG_PAGE) {
        if (e == MODE_HOLD) {
            o->log_enabled = !o->log_enabled;
            orbit_changed(o, SET_LOG);
        } else {
            unsigned i = 0;
            while (i < 4u && intervals[i] != o->log_minutes) ++i;
            o->log_minutes = intervals[cycle((uint8_t)i, 0, 4, up)];
            orbit_changed(o, SET_INTERVAL);
        }
    } else if (o->page == SCOPE_PAGE) {
        Lab *v = &o->lab;
        if (e == MODE_HOLD) v->stop_pwm = true;
        else if (v->scope != WAVE_BUSY && !v->streaming) {
            if (!up) {
                v->rate = v->rate == 100 ? 500 : v->rate == 500 ? 2000 :
                          v->rate == 2000 ? 10000 : 100;
                v->scope = WAVE_EMPTY;
            } else {
                v->capture = true;
                v->scope = WAVE_BUSY;
            }
        }
    } else if (o->page == POWER_PAGE) {
        if (e == MODE_HOLD) o->lab.reset = true;
    } else if (o->page == STORE_PAGE) {
        if (o->lab.media == NOR_READY && !o->lab.streaming) {
            if (e == MODE_HOLD) o->lab.recording = !o->lab.recording;
            else {
                static const uint16_t every[] = {1, 5, 15, 60, 300, 900, 1800, 3600};
                unsigned pos = 0;
                while (pos < 7 && every[pos] < o->lab.interval) ++pos;
                if (!up || every[pos] == o->lab.interval)
                    pos = cycle((uint8_t)pos,0,7,up);
                o->lab.interval = every[pos];
            }
            orbit_changed(o, SET_STORE);
        }
    } else if (o->page == DISPLAY_PAGE) {
        if (e == MODE_HOLD) orbit_outputs(o, true, true);
        else {
            bool ring = !o->ring_off, oled = !o->oled_off;
            if (up) oled = !oled;
            else ring = !ring;
            if (!ring && !oled) { ring = up; oled = !up; } /* keep one output */
            orbit_outputs(o,ring,oled);
        }
    }
}

void orbit_event(Orbit *o, Event event) {
    if (event == NO_EVENT) return;
    o->starting = false;
    o->chime = false;
    o->feedback = false;
    if (o->edit != NO_EDIT) {
        edit_event(o, event);
        return;
    }
    if (event == MODE_TAP) {
        o->page = (Page)((o->page + 1u) % PAGE_COUNT);
    } else if (o->page >= AIR_PAGE) {
        pro_event(o, event);
    } else if (event == MODE_HOLD) {
        o->edit_at = o->tick_at;
        if (o->page == CLOCK_PAGE) {
            orbit_clock_hm(o, &o->draft_a, &o->draft_b);
            o->edit = SET_HOUR;
        } else if (o->run == READY) {
            o->draft_a = o->focus;
            o->draft_b = o->rest;
            o->edit = SET_FOCUS;
        }
    } else if (o->page == CLOCK_PAGE) {
        o->brightness = cycle(o->brightness, 0, 5, event == PLUS);
        orbit_changed(o, SET_LIGHT);
        o->feedback = true;
        o->feedback_at = o->tick_at;
    } else if (event == PLUS) {
        o->run = o->run == RUNNING ? PAUSED : RUNNING;
    } else {
        if (o->run == READY) o->on_break = !o->on_break;
        o->run = READY;
        o->remaining_ms = orbit_duration(o);
    }
}

void orbit_keys(Orbit *o, uint8_t pressed) {
    Keys *k = &o->keys;
    uint32_t now = o->tick_at;
    pressed &= KEY_MODE | KEY_MINUS | KEY_PLUS;
    if (pressed != k->raw) {
        k->raw = pressed;
        k->sample_at = now;
    }
    if (pressed != k->stable && elapsed(now, k->sample_at) >= 25u) {
        uint8_t before = k->stable;
        k->stable = pressed;
        if (!pressed) {
            if (!k->blocked && !k->held && before == KEY_MODE) orbit_event(o, MODE_TAP);
            k->blocked = false;
            k->held = false;
        } else if (before || (pressed & (pressed - 1u))) {
            k->blocked = true;
        } else {
            k->down_at = now;
            k->repeat_at = now + 500u;
            k->held = false;
            if (pressed != KEY_MODE) orbit_event(o, pressed == KEY_PLUS ? PLUS : MINUS);
        }
    }
    if (k->blocked || !k->stable || pressed != k->stable) return;
    if (pressed == KEY_MODE) {
        if (!k->held && elapsed(now, k->down_at) >= 800u) {
            k->held = true;
            orbit_event(o, MODE_HOLD);
        }
    } else if (o->edit != NO_EDIT && due(now, k->repeat_at)) {
        k->repeat_at = now + 100u;
        orbit_event(o, pressed == KEY_PLUS ? PLUS : MINUS);
    }
}

const char *page_name(Page p) {
    static const char *const names[] = {"CLOCK", "TIMER", "AIR", "LEVEL", "LOG", "DISPLAY", "POWER", "SCOPE", "STORE"};
    return (unsigned)p < PAGE_COUNT ? names[p] : "---";
}

const char *memory_name(MemoryState m) {
    static const char *const names[] = {"SCAN", "READY", "LOST", "ERROR", "HOLD"};
    return (unsigned)m < 5u ? names[m] : "---";
}

/* atan2(x,y) in tenths of a degree for int16 inputs. Linear interpolation
   across 20 equal steps of the 0..1 ratio. Zero points to +Y. */
int orbit_angle10(int x, int y) {
    static const uint16_t table[] = {
        0,29,57,85,113,140,167,193,218,242,266,288,310,330,350,369,387,404,420,435,450
    };
    unsigned a = (unsigned)(x < 0 ? -x : x), b = (unsigned)(y < 0 ? -y : y);
    unsigned d = a > b ? a : b, n = 20u * (a < b ? a : b);
    if (!d) return 0;
    unsigned i = n / d;
    int v = table[i];
    if (i < 20) v += (int)(((n % d) * (unsigned)(table[i+1] - table[i]) + d/2u) / d);
    if (a > b) v = 900 - v;
    if (y < 0) v = 1800 - v;
    return x < 0 ? -v : v;
}

int orbit_roll(const Orbit *o) {
    int v = o->roll10 - o->zero_roll;
    if (v > 1800) v -= 3600;
    if (v < -1800) v += 3600;
    return v;
}

int orbit_pitch(const Orbit *o) {
    return o->pitch10 - o->zero_pitch;
}
