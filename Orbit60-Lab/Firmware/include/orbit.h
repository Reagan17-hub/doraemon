#ifndef ORBIT_H
#define ORBIT_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum {
    LED_COUNT = 60, LED_BANKS = 4, RGB_BANK_LIMIT = 150, RGB_CHANNEL_LIMIT = 40,
    ACTIVE_LIMIT = 8, LOG_CAPACITY = 496,
    OLED_BYTES = 128 * 8, KEY_MODE = 1, KEY_MINUS = 2, KEY_PLUS = 4,
    BOOT_ANIMATION_MS = 1200,
    /* WS2812B-Mini-V6, 48 MHz TIM1. Only use 60 when calibrated on the bench. */
#ifdef ORBIT_CALIBRATED_800
    BIT_TICKS = 60,
#else
    BIT_TICKS = 62,
#endif
    ZERO_TICKS = 16, ONE_TICKS = 31, RESET_SLOTS = 300,
    DMA_WORDS = LED_COUNT * 24 + RESET_SLOTS
};

typedef struct { uint8_t r, g, b; } Rgb;
typedef enum { CLOCK_PAGE, TIMER_PAGE, AIR_PAGE, LEVEL_PAGE, LOG_PAGE, DISPLAY_PAGE,
               POWER_PAGE, SCOPE_PAGE, STORE_PAGE, PAGE_COUNT } Page;
typedef enum { MEM_SCAN, MEM_READY, MEM_LOST, MEM_ERROR, MEM_HOLD } MemoryState;
typedef struct { uint16_t year; uint8_t month, day; } Date;
enum {
    SET_LIGHT = 1, SET_PERIOD = 2, SET_UNIT = 4, SET_ZERO = 8,
    SET_TAP = 16, SET_LOG = 32, SET_INTERVAL = 64, SET_OUTPUTS = 128, SET_IR = 256, SET_STORE = 512
};
typedef enum { NO_EDIT, SET_HOUR, SET_MINUTE, SET_FOCUS, SET_BREAK } Edit;
typedef enum { READY, RUNNING, PAUSED } Run;
typedef enum { RTC_LOST, RTC_UNSET, RTC_VALID, RTC_SOFT } RtcState;
typedef enum { NO_EVENT, MODE_TAP, MODE_HOLD, MINUS, PLUS } Event;

typedef struct {
    uint32_t sample_at, down_at, repeat_at;
    uint8_t raw, stable;
    bool held, blocked;
} Keys;

enum { LAB_SAMPLES=128, NOR_SECTORS=4096, NOR_PER_SECTOR=63,
       NOR_CAPACITY=NOR_SECTORS*NOR_PER_SECTOR };
typedef enum { INA_LOST, INA_OK, INA_SAT } MeterState;
typedef enum { WAVE_EMPTY, WAVE_BUSY, WAVE_READY, WAVE_FAIL } ScopeState;
typedef enum { NOR_SCAN, NOR_READY, NOR_FOREIGN, NOR_LOST, NOR_ERROR } MediaState;
typedef struct {
    uint16_t wave[2*LAB_SAMPLES];  /* IN2, IN3. Only read when WAVE_READY. */
    uint16_t hz, rate, mv, a_mv, b_mv, interval;
    int16_t shunt;
    int32_t mw, energy;
    uint32_t count, last, dropped, id;
    uint16_t bad;
    uint8_t duty;
    MeterState meter;
    ScopeState scope;
    MediaState media;
    bool have_pair, capped, recording, streaming, capture, reset, stop_pwm;
} Lab;
typedef struct {
    uint32_t boot_at, tick_at, wall, remaining_ms, edit_at, chime_at;
    uint32_t last_rtc_s, edge_base, last_edge, feedback_at;
    uint16_t sub_ms, scale_remainder, ticks_per_s, adc;
    uint8_t edge_count;
    bool have_rtc_sample, adc_seen, time_known, save_now, chime, starting;
    bool oled_present, pll_fault, adc_fault, dma_fault, feedback;
    Page page;
    Edit edit;
    Run run;
    RtcState rtc;
    uint8_t focus, rest, draft_a, draft_b, brightness, auto_level;
    bool on_break;
    Keys keys;
    Date date;                     /* year == 0 if calendar not confirmed */
    int16_t temp_centi, x_mg, y_mg, z_mg, roll10, pitch10, zero_roll, zero_pitch;
    uint16_t humidity_centi, log_count;
    uint32_t pressure_pa;
    bool sht_ok, bmp_ok, lis_ok, level_ok, stable;
    bool fahrenheit, zero_set, tap_enabled, log_enabled, oled_off, ring_off;
    uint8_t air_view, log_minutes;
    MemoryState memory;
    uint32_t revision, changed_at;
    uint16_t dirty;
    uint32_t ir_map[4], ir_last, ir_at, learn_at;
    uint8_t learning;               /* 0 idle, 1..4 MODE, MINUS, PLUS, HOLD */
    uint32_t runtime_ms;            /* RTC-disciplined, unaffected by TIME */
    uint16_t quarantined, log_capacity;
    Lab lab;
} Orbit;

/* Unsigned subtraction is deliberate, including over the SysTick wrap. */
static inline uint32_t elapsed(uint32_t now, uint32_t was) { return now - was; }
static inline bool due(uint32_t now, uint32_t target) {
    return (now - target) < UINT32_C(0x80000000);
}
static inline bool booting(const Orbit *o) {
    return o->starting;
}

void orbit_init(Orbit *o, uint32_t now);
void orbit_tick(Orbit *o, uint32_t now);
void orbit_sample_rtc(Orbit *o, RtcState status, uint32_t sec);
void orbit_saved(Orbit *o, bool ok);
void orbit_ambient(Orbit *o, uint16_t sample);
void orbit_event(Orbit *o, Event event);
void orbit_keys(Orbit *o, uint8_t pressed);
void orbit_changed(Orbit *o, uint16_t mask);
bool orbit_zero(Orbit *o, bool enable);
void orbit_outputs(Orbit *o, bool ring, bool oled);
bool orbit_show_oled(const Orbit *o);
bool orbit_show_ring(const Orbit *o);
bool orbit_interval(uint8_t minutes);
bool valid_date(Date d);
unsigned iso_dow(Date d);
Date next_day(Date d);
int orbit_angle10(int x, int y);
int orbit_roll(const Orbit *o);
int orbit_pitch(const Orbit *o);
const char *page_name(Page page);
const char *memory_name(MemoryState state);
uint32_t orbit_duration(const Orbit *o);
uint32_t orbit_remaining_seconds(const Orbit *o);
bool orbit_night(const Orbit *o);
bool orbit_buzz(const Orbit *o);
uint8_t orbit_level(const Orbit *o);
void orbit_clock_hm(const Orbit *o, uint8_t *hour, uint8_t *minute);
void orbit_ring(const Orbit *o, Rgb *target);
bool orbit_stage(Rgb *live, const Rgb *target, unsigned bank);
void orbit_encode(const Rgb *pixels, uint16_t *words);
const char *orbit_rtc_title(RtcState rtc);
void orbit_draw(const Orbit *o, uint8_t *fb);

#endif
