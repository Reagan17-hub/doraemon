#include "orbit.h"
#include "board.h"
#include "devices.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned long checks;
static unsigned max_active, max_union, max_sum, screen_count;
#define CHECK(x) do { ++checks; if (!(x)) { \
    fprintf(stderr, "FAIL %s line %d: %s\n", __func__, __LINE__, #x); exit(1); \
} } while (0)
#define PASS(s) puts("PASS " s)

static Orbit day(uint32_t now) {
    Orbit o;
    orbit_init(&o, now);
    orbit_sample_rtc(&o, RTC_VALID, 12u * 3600u);
    orbit_ambient(&o, 4095);
    o.starting = false;
    return o;
}

static void advance(Orbit *o, uint32_t dt) { orbit_tick(o, o->tick_at + dt); }

static void timer_to_clock(Orbit *o) {
    CHECK(o->page == TIMER_PAGE);
    for (unsigned i = 1; i < PAGE_COUNT; ++i) orbit_event(o, MODE_TAP);
    CHECK(o->page == CLOCK_PAGE);
}

static void key(Orbit *o, uint32_t dt, uint8_t pressed) {
    advance(o, dt);
    orbit_keys(o, pressed);
}

static void test_keys(void) {
    Orbit o = day(UINT32_MAX - 20u);
    key(&o, 0, KEY_MODE); key(&o, 10, 0); key(&o, 11, KEY_MODE); key(&o, 12, 0);
    key(&o, 40, 0);
    CHECK(o.page == CLOCK_PAGE);
    key(&o, 0, KEY_MODE); key(&o, 25, KEY_MODE); key(&o, 799, KEY_MODE);
    CHECK(o.edit == NO_EDIT);
    key(&o, 1, KEY_MODE);
    CHECK(o.edit == SET_HOUR && o.draft_a == 12);
    key(&o, 45, 0); key(&o, 25, 0);
    CHECK(o.edit == SET_HOUR);
    key(&o, 0, KEY_PLUS); key(&o, 24, KEY_PLUS); CHECK(o.draft_a == 12);
    key(&o, 1, KEY_PLUS); CHECK(o.draft_a == 13);
    key(&o, 499, KEY_PLUS); CHECK(o.draft_a == 13);
    key(&o, 1, KEY_PLUS); CHECK(o.draft_a == 14);
    key(&o, 99, KEY_PLUS); CHECK(o.draft_a == 14);
    key(&o, 1, KEY_PLUS); CHECK(o.draft_a == 15);
    key(&o, 0, 0); key(&o, 25, 0);
    key(&o, 0, KEY_MODE); key(&o, 25, KEY_MODE); key(&o, 1, 0); key(&o, 25, 0);
    CHECK(o.edit == SET_MINUTE);
    key(&o, 0, KEY_PLUS | KEY_MINUS); key(&o, 25, KEY_PLUS | KEY_MINUS);
    key(&o, 500, KEY_MINUS); key(&o, 25, KEY_MINUS); key(&o, 800, KEY_MINUS);
    CHECK(o.draft_b == 0);
    key(&o, 0, 0); key(&o, 25, 0);
    orbit_event(&o, MINUS);
    CHECK(o.draft_b == 59);
    orbit_event(&o, MODE_TAP);
    CHECK(o.wall == (15u * 60u + 59u) * 60u && o.save_now && !o.sub_ms);
    orbit_saved(&o, false);
    orbit_sample_rtc(&o, RTC_VALID, 3600);
    CHECK(o.rtc == RTC_SOFT && o.wall == 57540u);
    orbit_event(&o, MODE_HOLD); orbit_event(&o, PLUS); orbit_event(&o, MODE_HOLD);
    CHECK(o.edit == NO_EDIT && o.wall == 57540u);
    orbit_event(&o, MODE_HOLD); advance(&o, 29999u); CHECK(o.edit == SET_HOUR);
    advance(&o, 1); CHECK(o.edit == NO_EDIT && !o.save_now);
    key(&o, 0, KEY_PLUS); key(&o, 25, KEY_PLUS); key(&o, 1800, KEY_PLUS);
    CHECK(o.brightness == 1);
    key(&o, 0, 0); key(&o, 25, 0);
    for (unsigned i = 0; i < 5; ++i) orbit_event(&o, PLUS);
    CHECK(o.brightness == 0);
    orbit_event(&o, MINUS); CHECK(o.brightness == 5);
    orbit_event(&o, MODE_TAP); orbit_event(&o, PLUS);
    key(&o, 0, KEY_MODE); key(&o, 25, KEY_MODE); key(&o, 800, KEY_MODE);
    key(&o, 0, 0); key(&o, 25, 0);
    CHECK(o.page == TIMER_PAGE && o.run == RUNNING && o.edit == NO_EDIT);
    PASS("keys: debounce / repeat / chord guard / hold / cancel / wrap");
}

static void test_time(void) {
    Orbit o;
    orbit_init(&o, UINT32_MAX - 300u);
    CHECK(booting(&o) && !o.time_known && orbit_level(&o) == 1);
    advance(&o, 1199); CHECK(booting(&o)); advance(&o, 1); CHECK(!booting(&o));
    orbit_sample_rtc(&o, RTC_VALID, 86399);
    advance(&o, 1001);
    CHECK(o.wall == 0 && o.sub_ms == 1 && orbit_night(&o));
    orbit_sample_rtc(&o, RTC_LOST, 0);
    advance(&o, 1225); CHECK(o.wall == 1 && o.rtc == RTC_LOST && o.time_known);
    orbit_sample_rtc(&o, RTC_UNSET, 0);
    CHECK(o.rtc == RTC_UNSET && !o.time_known && !orbit_buzz(&o));
    orbit_sample_rtc(&o, RTC_VALID, 25200);
    CHECK(o.time_known && o.wall == 25200 && !orbit_night(&o));
    advance(&o, 1801); orbit_sample_rtc(&o, RTC_VALID, 25200);
    CHECK(o.rtc == RTC_UNSET && !o.time_known);
    advance(&o, 200); orbit_sample_rtc(&o, RTC_VALID, 25201);
    CHECK(o.rtc == RTC_VALID && o.time_known);

    o = day(UINT32_MAX - 3000u);
    for (unsigned i = 1; i <= 33; ++i) {
        advance(&o, 1015);
        orbit_sample_rtc(&o, RTC_VALID, 43200 + i);
    }
    CHECK(o.ticks_per_s == 1015);
    orbit_event(&o, MODE_TAP); orbit_event(&o, PLUS);
    uint32_t before = o.remaining_ms;
    advance(&o, 101500);
    CHECK(before - o.remaining_ms == 100000);
    before = o.remaining_ms;
    orbit_sample_rtc(&o, RTC_VALID, 53);
    CHECK(o.wall == 53 && o.remaining_ms == before);
    timer_to_clock(&o); orbit_event(&o, MODE_HOLD); orbit_event(&o, MINUS);
    CHECK(o.draft_a == 23);
    orbit_event(&o, MODE_TAP); orbit_event(&o, MODE_TAP); orbit_saved(&o, true);
    CHECK(o.wall == 82800 && o.remaining_ms == before);
    PASS("wall clock: rollover / loss / OSF / frozen RTC / 32-s HSI discipline");
}

static void test_timer(void) {
    Orbit o = day(UINT32_MAX - 40000u);
    orbit_event(&o, MODE_TAP); orbit_event(&o, MODE_HOLD);
    CHECK(o.edit == SET_FOCUS && o.draft_a == 25 && o.draft_b == 5);
    for (unsigned i = 0; i < 25; ++i) orbit_event(&o, MINUS);
    CHECK(o.draft_a == 90);
    orbit_event(&o, MODE_TAP);
    for (unsigned i = 0; i < 5; ++i) orbit_event(&o, MINUS);
    CHECK(o.edit == SET_BREAK && o.draft_b == 30);
    orbit_event(&o, MODE_TAP);
    CHECK(o.focus == 90 && o.rest == 30 && o.remaining_ms == 5400000u);
    orbit_event(&o, MINUS); CHECK(o.on_break && o.remaining_ms == 1800000u);
    orbit_event(&o, MINUS); orbit_event(&o, PLUS);
    advance(&o, 5400000u - 1u);
    CHECK(o.run == RUNNING && o.remaining_ms == 1 && orbit_remaining_seconds(&o) == 1);
    orbit_event(&o, PLUS); advance(&o, 2000);
    CHECK(o.run == PAUSED && o.remaining_ms == 1);
    orbit_event(&o, PLUS); timer_to_clock(&o);
    CHECK(o.page == CLOCK_PAGE);
    advance(&o, 1u);
    CHECK(o.on_break && o.page == TIMER_PAGE && o.run == READY && o.remaining_ms == 1800000u);
    CHECK(orbit_buzz(&o));
    advance(&o, 79); CHECK(orbit_buzz(&o)); advance(&o, 1); CHECK(!orbit_buzz(&o));
    advance(&o, 99); CHECK(!orbit_buzz(&o)); advance(&o, 1); CHECK(orbit_buzz(&o));
    advance(&o, 79); CHECK(orbit_buzz(&o)); advance(&o, 1); CHECK(!orbit_buzz(&o));
    orbit_event(&o, PLUS); advance(&o, 10000u); orbit_event(&o, MINUS);
    CHECK(o.on_break && o.run == READY && o.remaining_ms == 1800000u);
    orbit_event(&o, PLUS); advance(&o, 1800000u);
    CHECK(!o.on_break && o.run == READY && orbit_buzz(&o));
    orbit_event(&o, PLUS); CHECK(!orbit_buzz(&o));
    o.wall = 79199; o.sub_ms = 0; o.remaining_ms = 1000; advance(&o, 1000);
    CHECK(orbit_night(&o) && !orbit_buzz(&o) && o.run == READY);
    orbit_event(&o, PLUS); timer_to_clock(&o); orbit_event(&o, MODE_HOLD);
    o.remaining_ms = 100; advance(&o, 101);
    CHECK(o.edit == SET_HOUR && o.page == CLOCK_PAGE && o.run == READY);
    PASS("focus / break: 90:00 / 30:00 / pause / restart / rollover / two pulses");
}

static void test_light(void) {
    Orbit o = day(10);
    CHECK(orbit_level(&o) == 5);
    for (unsigned i = 0; i < 100; ++i) orbit_ambient(&o, 3090);
    CHECK(orbit_level(&o) == 5);
    for (unsigned i = 0; i < 100; ++i) orbit_ambient(&o, 3000);
    CHECK(orbit_level(&o) == 4);
    for (unsigned i = 0; i < 100; ++i) orbit_ambient(&o, 3110);
    CHECK(orbit_level(&o) == 4);
    for (unsigned i = 0; i < 100; ++i) orbit_ambient(&o, 3200);
    CHECK(orbit_level(&o) == 5);
    for (unsigned i = 0; i < 100; ++i) orbit_ambient(&o, 0);
    CHECK(orbit_level(&o) == 1);
    orbit_event(&o, MINUS);
    CHECK(orbit_level(&o) == 5);
    o.wall = 79199; CHECK(orbit_level(&o) == 5);
    o.wall = 79200; CHECK(orbit_level(&o) == 1);
    o.wall = 25199; CHECK(orbit_level(&o) == 1);
    o.wall = 25200; CHECK(orbit_level(&o) == 5);
    o.adc_fault = true; CHECK(orbit_level(&o) == 1);
    o.adc_fault = false; o.time_known = false; CHECK(orbit_level(&o) == 1);
    PASS("ambient: ADC filter / hysteresis / 22:00 / 07:00 / sensor-safe mode");
}

static struct {
    uint8_t regs[16], screen[OLED_BYTES], addr, pointer, contrast;
    unsigned offset, transactions, status_writes, blocks, panels_on, panels_off;
    bool present, corrupt, no_write, failed_verification;
} io;

static void reset_io(void) {
    memset(&io, 0, sizeof io);
    io.present = true;
    io.regs[3] = 4; io.regs[4] = 0x29; io.regs[5] = 2; io.regs[6] = 0x24;
}

bool bus_write(uint8_t addr, const uint8_t *buf, size_t n) {
    ++io.transactions;
    CHECK(n > 0 && n <= 40);
    if (addr == 0x68) {
        if (!io.present || (io.no_write && n > 1)) return false;
        io.pointer = buf[0];
        for (unsigned i = 1; i < n; ++i) {
            CHECK(io.pointer < sizeof io.regs);
            if (io.pointer == 15) {
                ++io.status_writes;
                io.regs[15] = (uint8_t)((buf[i] & 8u) | (io.regs[15] & buf[i] & 0x83u));
            } else {
                io.regs[io.pointer] = buf[i];
            }
            ++io.pointer;
        }
        if (n == 8 && io.corrupt) io.regs[0] ^= 1u;
        if (n == 8 && io.failed_verification) io.present = false;
        return true;
    }
    CHECK(addr == 0x3c || addr == 0x3d);
    if (addr != io.addr) return false;
    if (buf[0] == 0x40) {
        CHECK(n == 33 && io.offset + 32 <= OLED_BYTES);
        memcpy(io.screen + io.offset, buf + 1, 32);
        io.blocks++;
    } else {
        CHECK(buf[0] == 0);
        if (n == 4) {
            CHECK((buf[1] & 0xf8u) == 0xb0u);
            io.offset = (buf[1] & 7u) * 128u + (buf[3] & 15u) * 16u + (buf[2] & 15u);
        } else if (buf[1] == 0xae && n == 2) {
            ++io.panels_off;
        } else if (buf[1] == 0xae) {
            CHECK(n == 26 && buf[17] == 0x81);
            CHECK(buf[21] == 0xdb && buf[22] == 0x20);
            io.contrast = buf[18];
        } else if (buf[1] == 0x81) {
            io.contrast = buf[2];
        } else {
            CHECK(n == 2 && buf[1] == 0xaf && io.blocks >= 32);
            ++io.panels_on;
        }
    }
    return true;
}

bool bus_read(uint8_t addr, uint8_t *bytes, size_t n) {
    ++io.transactions;
    CHECK(addr == 0x68 && n == 16 && !io.pointer);
    if (!io.present) return false;
    memcpy(bytes, io.regs, n);
    return true;
}

static uint8_t encode_bcd(unsigned n) { return (uint8_t)(n / 10 * 16 + n % 10); }

static void test_rtc(void) {
    reset_io();
    uint32_t value;
    for (unsigned s = 0; s < 86400; ++s) {
        unsigned h = s / 3600;
        uint8_t r[3] = { encode_bcd(s % 60), encode_bcd((s / 60) % 60), encode_bcd(h) };
        CHECK(rtc_decode(r, &value) && value == s);
        r[2] = (uint8_t)(0x40 + (h >= 12 ? 0x20 : 0) + encode_bcd((h + 11) % 12 + 1));
        CHECK(rtc_decode(r, &value) && value == s);
    }
    const uint8_t bad[][3] = {{0,0,0x40},{0,0,0x24},{0,0,0x53},{0,0x60,0},
                              {0x5a,0,0},{0x80,0,0},{0,0,0x80},{0,0,0x1f}};
    for (unsigned i = 0; i < sizeof bad / sizeof bad[0]; ++i)
        CHECK(!rtc_decode(bad[i], &value));
    io.regs[15] = 0x8b; io.regs[14] = 0x9c;
    CHECK(rtc_read(&value) == RTC_UNSET && !io.status_writes);
    io.corrupt = true;
    CHECK(!rtc_set(43200) && (io.regs[15] & 0x80u) && !io.status_writes);
    io.corrupt = false;
    CHECK(rtc_set(86340));
    CHECK(io.status_writes == 1 && io.regs[15] == 0x0b && io.regs[14] == 0x1c);
    Date d;
    CHECK(io.regs[3] == 7 && io.regs[4] == 1 && io.regs[5] == 1 && !io.regs[6]);
    CHECK(rtc_read_full(&value,&d) == RTC_VALID && !d.year);
    CHECK(!rtc_set_full(86340,(Date){2023,2,29}));
    CHECK(rtc_set_full(86340,(Date){2024,2,29}));
    CHECK(io.regs[3] == 4 && io.regs[4] == 0x29 && io.regs[5] == 2 && io.regs[6] == 0x24);
    CHECK(rtc_read_full(&value,&d) == RTC_VALID && d.year == 2024 && d.month == 2 && d.day == 29);
    CHECK(rtc_read(&value) == RTC_VALID && value == 86340);
    io.regs[6] = 0x25;
    CHECK(rtc_read(&value) == RTC_UNSET);
    CHECK(rtc_set(0) && io.regs[3] == 7 && io.regs[4] == 1 && io.regs[5] == 1 && io.regs[6] == 0);
    io.regs[14] |= 0x80;
    CHECK(rtc_read(&value) == RTC_UNSET);
    CHECK(!rtc_set(86400));
    io.no_write = true;
    CHECK(!rtc_set(35));
    io.present = false;
    CHECK(rtc_read(&value) == RTC_LOST && !rtc_set(0));
    reset_io();
    io.regs[15] = 0x80;
    io.failed_verification = true;
    CHECK(!rtc_set(60) && !io.status_writes && io.regs[15] == 0x80);
    PASS("DS3231: 172800 BCD decodes / OSF readback / leap day / partial failure");
}

static void test_panel(void) {
    reset_io();
    uint32_t now = UINT32_MAX - 50u;
    Panel p;
    panel_init(&p, now);
    uint8_t frame[OLED_BYTES];
    for (unsigned i = 0; i < OLED_BYTES; ++i) frame[i] = (uint8_t)(i * 37u);
    panel_service(&p, frame, 3, now + 119u);
    CHECK(!io.transactions);
    now += 120u;
    panel_service(&p, frame, 3, now); CHECK(io.transactions == 2 && !p.address);
    io.addr = 0x3d;
    panel_service(&p, frame, 3, now + 2999u); CHECK(io.transactions == 2);
    now += 3000u;
    panel_service(&p, frame, 3, now);
    CHECK(p.address == 0x3d && io.contrast == 48 && !io.panels_on);
    for (unsigned i = 0; i < 32; ++i) {
        panel_service(&p, frame, 3, ++now);
        CHECK(io.blocks == i + 1);
    }
    CHECK(io.panels_on == 1 && !memcmp(frame, io.screen, sizeof frame));
    panel_service(&p, frame, 1, ++now);
    CHECK(io.blocks == 32 && io.contrast == 8);
    frame[1009] ^= 7;
    panel_service(&p, frame, 1, ++now);
    CHECK(io.blocks == 33 && !memcmp(frame, io.screen, sizeof frame));
    io.addr = 0;
    now += 1000;
    panel_service(&p, frame, 1, now);
    CHECK(!p.address);
    io.addr = 0x3c;
    now += 3000;
    panel_service(&p, frame, 4, now);
    CHECK(p.address == 0x3c && p.initial && io.contrast == 82);
    for (unsigned i = 0; i < 32; ++i) panel_service(&p, frame, 4, ++now);
    CHECK(io.panels_on == 2 && !memcmp(frame, io.screen, sizeof frame));
    panel_service(&p,frame,0,++now);
    CHECK(p.suspended && io.panels_off == 1);
    frame[765] ^= 42u;
    panel_service(&p,frame,3,++now);
    CHECK(p.initial && !p.suspended && io.panels_on == 2);
    for (unsigned i = 0; i < 32; ++i) panel_service(&p,frame,3,++now);
    CHECK(io.panels_on == 3 && !memcmp(frame,io.screen,sizeof frame));
    PASS("SSD1306: missing / 0x3D / dirty page / heartbeat / reconnect 0x3C");
}

static unsigned active(Rgb c) {
    return (unsigned)(!!c.r + !!c.g + !!c.b);
}

static void check_change(Rgb *live, const Rgb *target, unsigned bank) {
    Rgb old[LED_COUNT];
    memcpy(old, live, sizeof old);
    bool changed = orbit_stage(live, target, bank);
    CHECK(changed == (memcmp(old, live, sizeof old) != 0));
    unsigned sum = 0, bank_sum = 0, count = 0, both = 0;
    for (unsigned i = 0; i < LED_COUNT; ++i) {
        Rgb a = live[i], b = old[i];
        unsigned codes = a.r + a.g + a.b;
        sum += codes;
        if ((i % LED_BANKS) == bank) bank_sum += codes;
        else CHECK(!memcmp(&a, &b, sizeof a));
        CHECK(a.r <= 40 && a.g <= 40 && a.b <= 40);
        CHECK(!(a.r && a.r == a.g && a.g == a.b));
        count += active(a);
        both += (a.r || b.r) + (a.g || b.g) + (a.b || b.b);
    }
    if (sum > max_sum) max_sum = sum;
    if (count > max_active) max_active = count;
    if (both > max_union) max_union = both;
    CHECK(bank_sum <= 150 && sum <= 320 && count <= 8 && both <= 8);
}

static void target_image(const Orbit *o, Rgb *live) {
    Rgb target[LED_COUNT];
    orbit_ring(o, target);
    unsigned activated = 0;
    for (unsigned i = 0; i < LED_COUNT; ++i) activated += active(target[i]);
    CHECK(activated <= ACTIVE_LIMIT);
    for (unsigned turn = 0; turn < 2 * LED_BANKS; ++turn)
        check_change(live, target, turn % LED_BANKS);
    for (unsigned i = 0; i < LED_BANKS; ++i) CHECK(!orbit_stage(live, target, i));
}

static void test_ring(void) {
    Orbit o = day(0);
    o.oled_present = true;
    Rgb live[LED_COUNT] = {0}, target[LED_COUNT] = {0};
    for (unsigned t = 0; t < 86400; ++t) {
        o.wall = t;
        target_image(&o, live);
    }
    o.wall = 36000u + 8u * 60u + 37u;
    orbit_ring(&o, target);
    CHECK(target[50].r == 38 && target[50].g == 14);
    CHECK(target[8].g == 25 && target[8].b == 36);
    CHECK(target[37].r == 34 && target[36].r == 9);
    CHECK(target[0].b == 3 && target[30].b == 3 && !target[15].b);
    o.rtc = RTC_LOST;
    orbit_ring(&o, target);
    CHECK(target[28].r == 26 && target[32].r == 26 && target[15].b == 0);
    o.oled_present = false;
    for (unsigned i = 0; i < 6; ++i) { orbit_event(&o, PLUS); target_image(&o, live); }
    orbit_event(&o, MODE_HOLD);
    for (unsigned i = 0; i < 24; ++i) { orbit_event(&o, PLUS); target_image(&o, live); }
    orbit_event(&o, MODE_TAP);
    for (unsigned i = 0; i < 60; ++i) { orbit_event(&o, PLUS); target_image(&o, live); }
    orbit_event(&o, MODE_HOLD); orbit_event(&o, MODE_TAP);
    orbit_event(&o, MODE_HOLD);
    for (unsigned i = 0; i < 90; ++i) { orbit_event(&o, PLUS); target_image(&o, live); }
    orbit_event(&o, MODE_TAP);
    for (unsigned i = 0; i < 30; ++i) { orbit_event(&o, PLUS); target_image(&o, live); }
    orbit_event(&o, MODE_HOLD);
    for (unsigned i = 0; i <= 2000; ++i) {
        o.page = AIR_PAGE;
        o.sht_ok = o.bmp_ok = i % 43 != 0;
        o.air_view = (uint8_t)(i%3u);
        o.humidity_centi = (uint16_t)(5u*i);
        o.temp_centi = (int16_t)(8*(int)i - 4000);
        o.pressure_pa = 30000 + i*40u;
        target_image(&o,live);
        o.page = LEVEL_PAGE;
        o.level_ok = i%80 != 0;
        o.roll10 = (int16_t)((int)(i*18u/10u)-1800);
        o.pitch10 = (int16_t)(900-(int)(i*9u/10u));
        target_image(&o,live);
        o.page = LOG_PAGE;
        o.log_capacity = i%41 ? LOG_CAPACITY : 0;
        o.log_count = o.log_capacity ? (uint16_t)(i % (LOG_CAPACITY+1u)) : 0;
        o.memory = i%4 ? MEM_READY : MEM_HOLD;
        target_image(&o,live);
        o.page = POWER_PAGE;
        o.lab.meter=i%2 ? INA_OK:INA_SAT;
        o.lab.shunt=(int16_t)(i*31);
        target_image(&o,live);
        o.page = SCOPE_PAGE;
        o.lab.have_pair=i%7u!=0;
        o.lab.a_mv=(uint16_t)(i*3u);
        o.lab.b_mv=(uint16_t)(6600-i*3u);
        target_image(&o,live);
        o.page = STORE_PAGE;
        o.lab.count=i*129u;
        o.lab.media=i%3u ? NOR_READY:NOR_FOREIGN;
        target_image(&o,live);
        o.page = DISPLAY_PAGE;
        o.brightness = (uint8_t)(i%6u);
        target_image(&o,live);
    }
    puts("PASS PRO ring: 14007 page targets / sensor limits / transition union");
    o.page = TIMER_PAGE; o.brightness = 0;
    o.focus = 90; o.rest = 30;
    for (unsigned mode = 0; mode < 2; ++mode) {
        o.on_break = mode > 0;
        o.run = RUNNING;
        for (o.remaining_ms = orbit_duration(&o); o.remaining_ms > 0; o.remaining_ms -= 1000)
            target_image(&o, live);
        o.remaining_ms = 1;
        o.run = PAUSED;
        target_image(&o, live);
    }
    orbit_init(&o, 0);
    for (unsigned i = 0; i < 1200; i += 20) { orbit_tick(&o, i); target_image(&o, live); }
    for (unsigned i = 0; i < LED_COUNT; ++i) target[i] = (Rgb){255,255,255};
    for (unsigned i = 0; i < 24; ++i) check_change(live, target, i % LED_BANKS);
    memset(target, 0, sizeof target);
    for (unsigned i = 0; i < LED_BANKS; ++i) check_change(live, target, i);
    for (unsigned i = 0; i < ACTIVE_LIMIT; ++i) target[i].r = 255;
    for (unsigned i = 0; i < LED_BANKS; ++i) check_change(live, target, i);
    CHECK(max_active == 8 && max_union == 8 && max_sum == 320);
    CHECK(!orbit_stage(live, target, LED_BANKS));
    unsigned seed = 0x60603u;
    for (unsigned j = 0; j < 2000; ++j) {
        for (unsigned i = 0; i < LED_COUNT; ++i) {
            seed = seed * 1664525u + 1013904223u;
            target[i] = (seed & 3u) ? (Rgb){0,0,0} :
                (Rgb){(uint8_t)(seed >> 8), (uint8_t)(seed >> 16), (uint8_t)(seed >> 24)};
        }
        check_change(live, target, j % LED_BANKS);
    }
    printf("PASS ring: 86400 clock + 7200 timer seconds / 2000 adversarial transitions\n");
    printf("LIMIT peak_active=%u old_new_union=%u max_code_sum=%u incl. injected overload\n",
           max_active, max_union, max_sum);
}

static void test_protocol(void) {
    uint16_t words[DMA_WORDS + 2];
    words[0] = words[DMA_WORDS + 1] = 0xbeef;
    Rgb pixels[LED_COUNT] = {0};
    pixels[0] = (Rgb){1, 2, 4};
    pixels[59] = (Rgb){8, 16, 32};
    orbit_encode(pixels, words + 1);
    CHECK(words[0] == 0xbeef && words[DMA_WORDS + 1] == 0xbeef);
    for (unsigned i = 0; i < LED_COUNT; ++i) {
        uint32_t decoded = 0;
        for (unsigned k = 0; k < 24; ++k) {
            unsigned w = words[1 + i * 24 + k];
            CHECK(w == ZERO_TICKS || w == ONE_TICKS);
            decoded = decoded * 2u + (w == ONE_TICKS);
        }
        CHECK(decoded == (i == 0 ? 0x020104u : (i == 59 ? 0x100820u : 0u)));
    }
    for (unsigned i = LED_COUNT * 24; i < DMA_WORDS; ++i) CHECK(words[1 + i] == 0);
    for (unsigned abuse = 0; abuse < 3; ++abuse) {
        memset(pixels, 0, sizeof pixels);
        if (abuse == 0) pixels[0] = (Rgb){255,0,0};
        if (abuse == 1) pixels[1] = (Rgb){1,1,1};
        if (abuse == 2) for (unsigned i = 0; i < 11; ++i) pixels[i].g = 1;
        orbit_encode(pixels, words + 1);
        for (unsigned i = 0; i < LED_COUNT * 24; ++i) CHECK(words[1 + i] == ZERO_TICKS);
        for (unsigned i = LED_COUNT * 24; i < DMA_WORDS; ++i) CHECK(words[1 + i] == 0);
    }
    unsigned low = 47040u, high = 49200u; /* kHz, -2% / +2.5% */
#ifdef ORBIT_CALIBRATED_800
    low = high = 48000u;
#endif
    CHECK(BIT_TICKS * 1000000u >= 1250u * high);
    CHECK(ZERO_TICKS * 1000000u >= 220u * high && ZERO_TICKS * 1000000u <= 380u * low);
    unsigned pulses[] = {BIT_TICKS - ZERO_TICKS, ONE_TICKS, BIT_TICKS - ONE_TICKS};
    for (unsigned i = 0; i < 3; ++i)
        CHECK(pulses[i] * 1000000u >= 580u * high && pulses[i] * 1000000u <= 1000u * low);
    CHECK((RESET_SLOTS - 2u) * BIT_TICKS * 1000u > 280u * high);
    printf("PASS TIM1: GRB MSB / 1440 data / %u reset slots / %u ticks per bit\n",
           RESET_SLOTS, BIT_TICKS);
}

static void screen(FILE *stream, const Orbit *o) {
    uint8_t fb[OLED_BYTES + 2];
    fb[0] = fb[OLED_BYTES + 1] = 0x55;
    orbit_draw(o, fb + 1);
    CHECK(fb[0] == 0x55 && fb[OLED_BYTES + 1] == 0x55);
    unsigned lit = 0;
    for (unsigned i = 1; i <= OLED_BYTES; ++i)
        for (unsigned j = 0; j < 8; ++j) lit += (fb[i] >> j) & 1u;
    CHECK(lit > 100 && lit < 4000);
    CHECK(fwrite(fb + 1, 1, OLED_BYTES, stream) == OLED_BYTES);
    ++screen_count;
}

static void test_display(const char *filename) {
    FILE *f = fopen(filename, "wb");
    CHECK(f != NULL);
    Orbit o = day(0);
    o.wall = 10u * 3600u + 9u * 60u + 36u; screen(f, &o);
    o.wall = 22u * 3600u + 14u * 60u + 6u; screen(f, &o);
    o.wall = 9u * 3600u + 30u * 60u; orbit_event(&o, MODE_HOLD); screen(f, &o);
    orbit_event(&o, MODE_HOLD); orbit_event(&o, MODE_TAP); orbit_event(&o, PLUS);
    o.remaining_ms = 1122000; screen(f, &o);
    o.on_break = true; o.run = PAUSED; o.remaining_ms = 275000; screen(f, &o);
    orbit_init(&o, 0); orbit_tick(&o, 1200); screen(f, &o);
    orbit_sample_rtc(&o, RTC_UNSET, 0); screen(f, &o);
    o = day(0); o.starting = true; screen(f, &o);
    o = day(0); o.page = AIR_PAGE; o.oled_present = true;
    o.sht_ok = true; o.bmp_ok = true; o.temp_centi = 2364;
    o.humidity_centi = 4860; o.pressure_pa = 101320; screen(f,&o);
    o.air_view = 1; screen(f,&o);
    o.air_view = 2; screen(f,&o);
    o.bmp_ok = false; screen(f,&o);
    o.page = LEVEL_PAGE; o.lis_ok = o.level_ok = o.stable = true;
    o.roll10 = 14; o.pitch10 = 149; screen(f,&o);
    o.page = LOG_PAGE; o.log_count = 128; o.memory = MEM_READY;
    o.date = (Date){2026,12,27}; screen(f,&o);
    o.page = DISPLAY_PAGE; screen(f,&o);
    o.learning = 1; screen(f,&o);
    o.learning=0; o.page=POWER_PAGE;
    o.lab.meter=INA_OK; o.lab.mv=4980; o.lab.shunt=4860;
    o.lab.mw=605; o.lab.energy=4382;
    screen(f,&o);
    o.page=SCOPE_PAGE; o.lab.scope=WAVE_READY;
    o.lab.have_pair=true; o.lab.a_mv=3300; o.lab.b_mv=1836;
    o.lab.hz=125; o.lab.duty=50;
    unsigned filt=0;
    for (unsigned i=0; i<128; ++i) {
        unsigned raw=(i%16)<8 ? 2047 : 0;
        filt=(filt*2+raw)/3u;
        o.lab.wave[2*i]=(uint16_t)raw;
        o.lab.wave[2*i+1]=(uint16_t)filt;
    }
    screen(f,&o);
    o.page=STORE_PAGE; o.lab.count=158843; o.lab.recording=true; o.lab.media=NOR_READY;
    screen(f,&o);
    o.lab.media=NOR_FOREIGN; o.lab.recording=false; o.lab.bad=2; o.lab.count=0;
    screen(f,&o);
    CHECK(fclose(f) == 0 && screen_count == 20);
    PASS("OLED: twenty 128x64 framebuffer captures with guard bytes");
}

extern void test_power(void);
extern void test_pro(void);

int main(int argc, char **argv) {
    if (argc != 2) { fputs("supply output framebuffer file\n", stderr); return 2; }
    test_keys();
    test_time();
    test_timer();
    test_light();
    test_rtc();
    test_panel();
    test_ring();
    test_protocol();
    test_power();
    test_pro();
    test_display(argv[1]);
    printf("PASS checks=%lu\n", checks);
    return 0;
}
