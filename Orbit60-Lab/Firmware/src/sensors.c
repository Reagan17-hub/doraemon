#include "pro.h"

enum { SHT = 0x44, BMP = 0x46, LIS = 0x18 };

static uint8_t sht_crc(const uint8_t *data) {
    uint8_t r = 0xff;
    for (unsigned i = 0; i < 2; ++i) {
        r ^= data[i];
        for (unsigned bit = 0; bit < 8; ++bit)
            r = (uint8_t)((r << 1) ^ (r & 0x80 ? 0x31 : 0));
    }
    return r;
}

bool sensors_sht(Orbit *o, const uint8_t sample[6]) {
    o->sht_ok = false;
    if (sht_crc(sample) != sample[2] || sht_crc(sample+3) != sample[5]) return false;
    unsigned t = sample[0] * 256u + sample[1], rh = sample[3] * 256u + sample[4];
    int c = (int)((17500u * t + 32767u) / 65535u) - 4500;
    int h = (int)((12500u * rh + 32767u) / 65535u) - 600;
    if (c < -4000 || c > 12500) return false;
    o->temp_centi = (int16_t)c;
    o->humidity_centi = (uint16_t)(h < 0 ? 0 : (h > 10000 ? 10000 : h));
    o->sht_ok = true;
    return true;
}

static uint16_t le16(const uint8_t *p) { return (uint16_t)(p[0] + 256u*p[1]); }
static int16_t signed16(const uint8_t *p) { return (int16_t)le16(p); }

/* BMP581, BST-BMP581-DS004 rev 1.13, sections 4.5 and 7.14--16.
   The ASIC compensates pressure. Test the full Q18.6 value before rounding.
   All negative encodings, out-of-range and reset values fail this bound. */
bool sensors_bmp(Orbit *o, const uint8_t sample[3]) {
    uint32_t q6 = le16(sample) | ((uint32_t)sample[2] << 16);
    o->bmp_ok = q6 >= 30000u*64u && q6 <= 125000u*64u;
    if (o->bmp_ok) o->pressure_pa = (q6 + 32u) >> 6;
    return o->bmp_ok;
}

static unsigned magnitude(int v) { return (unsigned)(v < 0 ? -v : v); }
static uint32_t squared(int v) { return (uint32_t)(v * v); }

static unsigned root(unsigned n) {
    unsigned r = 0;
    for (unsigned b = 1u << 11; b; b >>= 1) {
        unsigned trial = r | b;
        if (trial*trial <= n) r = trial;
    }
    return r;
}

static void tap(Sensors *s, Orbit *o, unsigned step, uint32_t g2) {
    uint32_t now = o->tick_at;
    if (!o->tap_enabled || o->keys.raw || o->keys.stable || o->edit != NO_EDIT ||
        booting(o) || o->learning || o->chime) {
        s->first_hit = false;
        s->pressed = false;
        s->locked = true;
        s->lock_at = now;
        return;
    }
    if (s->locked && elapsed(now, s->lock_at) < 800) return;
    s->locked = false;
    uint32_t gap = elapsed(now, s->hit_at);
    if (s->first_hit && gap > 550) s->first_hit = false;
    if (step < 150) s->pressed = false;
    if (s->pressed || step < 450 || (g2 >= 800*800 && g2 <= 1200*1200)) return;
    s->pressed = true;
    if (s->first_hit) {
        if (gap < 160) return;
        s->first_hit = false;
        s->locked = true;
        s->lock_at = now;
        orbit_event(o, MODE_TAP);
    } else {
        s->first_hit = true;
        s->hit_at = now;
    }
}

void sensors_no_xyz(Sensors *s, Orbit *o) {
    o->lis_ok = o->level_ok = o->stable = false;
    s->have_xyz = s->steady = s->first_hit = s->pressed = false;
}

static int16_t filter(int prev, int next) {
    int v = 3*prev + next;
    return (int16_t)((v + (v >= 0 ? 2 : -2))/4);
}

void sensors_xyz(Sensors *s, Orbit *o, int16_t x, int16_t y, int16_t z) {
    if (magnitude(x) > 2048u || magnitude(y) > 2048u || magnitude(z) > 2048u) {
        sensors_no_xyz(s, o);
        return;
    }
    if (elapsed(o->tick_at, s->sampled_at) > 150) sensors_no_xyz(s, o);
    s->sampled_at = o->tick_at;
    unsigned step = magnitude(x - s->px);
    if (magnitude(y - s->py) > step) step = magnitude(y - s->py);
    if (magnitude(z - s->pz) > step) step = magnitude(z - s->pz);
    s->px = x; s->py = y; s->pz = z;
    unsigned g2 = squared(x) + squared(y) + squared(z);
    if (s->have_xyz) {
        tap(s, o, step, g2);
        x = filter(o->x_mg,x);
        y = filter(o->y_mg,y);
        z = filter(o->z_mg,z);
    } else {
        step = 0;
        s->have_xyz = true;
    }
    o->x_mg = x; o->y_mg = y; o->z_mg = z;
    o->lis_ok = true;
    unsigned xy = root(squared(x) + squared(y));
    o->level_ok = xy >= 200 && g2 >= 900*900 && g2 <= 1100*1100;
    if (o->level_ok) {
        o->roll10 = (int16_t)orbit_angle10(x,y);
        o->pitch10 = (int16_t)orbit_angle10(z,(int)xy);
    }
    if (!o->level_ok || step > 35) s->steady = false;
    else if (!s->steady) { s->steady = true; s->steady_at = o->tick_at; }
    o->stable = s->steady && elapsed(o->tick_at, s->steady_at) >= 300;
}

static bool read_registers(uint8_t addr, uint8_t reg, uint8_t *data, size_t n) {
    return aux_transfer(addr, &reg, 1, data, n);
}

static bool write_register(uint8_t addr, uint8_t reg, uint8_t value) {
    const uint8_t bytes[] = {reg, value};
    return aux_transfer(addr, bytes, sizeof bytes, NULL, 0);
}

static void service_sht(Sensors *s, Orbit *o) {
    uint8_t sample[6];
    const uint8_t command = 0xfd;
    if (!s->sht_phase) {
        if (aux_transfer(SHT, &command, 1, NULL, 0)) {
            s->sht_phase = 1;
            s->next_sht = o->tick_at + 12u;
        } else {
            o->sht_ok = false;
            s->next_sht = o->tick_at + 2000u;
        }
    } else {
        s->sht_phase = 0;
        s->next_sht = o->tick_at + 1988u;
        if (!aux_transfer(SHT, NULL, 0, sample, sizeof sample)) o->sht_ok = false;
        else (void)sensors_sht(o, sample);
    }
}

/* A fresh POR after soft reset makes MCU-only resets deterministic too.
   The pin 7 INT output is tied to GND. INT_CONFIG.int_en must stay zero.
   Only the internal data-ready source is enabled, for register polling. */
static void service_bmp(Sensors *s, Orbit *o) {
    enum { IDENTIFY, NVM, RESET, CHECK_BOOT, STANDBY, DRDY_SOURCE,
           CHECK_IRQ, OVERSAMPLE, FORCE, CHECK_READY, PRESSURE };
    uint8_t buf[3];
    uint32_t now = o->tick_at;
    switch (s->bmp_phase) {
    case IDENTIFY:
        if (!read_registers(BMP, 0x01, buf, 1) || buf[0] != 0x50) break;
        s->bmp_phase = NVM;
        return;
    case NVM:
        if (!read_registers(BMP, 0x28, buf, 1) || (buf[0] & 0x0e) != 2) break;
        s->bmp_phase = RESET;
        return;
    case RESET:
        if (!write_register(BMP, 0x7e, 0xb6)) break;
        s->next_bmp = now + 5u;
        s->bmp_phase = CHECK_BOOT;
        return;
    case CHECK_BOOT:
        if (!read_registers(BMP, 0x27, buf, 2) || buf[0] != 0x10 ||
            (buf[1] & 0x0e) != 2) break; /* POR; NVM ready and no NVM errors */
        s->bmp_phase = STANDBY;
        return;
    case STANDBY:
        if (!write_register(BMP, 0x37, 0xf0)) break; /* deep_dis, 1 Hz ODR field */
        s->next_bmp = now + 5u;
        s->bmp_phase = DRDY_SOURCE;
        return;
    case DRDY_SOURCE:
        if (!write_register(BMP, 0x15, 1)) break;
        s->bmp_phase = CHECK_IRQ;
        return;
    case CHECK_IRQ:
        if (!read_registers(BMP, 0x14, buf, 2) || (buf[0] & 8u) || buf[1] != 1) break;
        s->bmp_phase = OVERSAMPLE;
        return;
    case OVERSAMPLE:
        if (!write_register(BMP, 0x36, 0x58)) break; /* P enabled, P x8, T x1 */
        s->bmp_phase = FORCE;
        return;
    case FORCE:
        if (!write_register(BMP, 0x37, 0xf2)) break;
        s->bmp_at = now;
        s->next_bmp = now + 16u;
        s->bmp_phase = CHECK_READY;
        return;
    case CHECK_READY:
        if (!read_registers(BMP, 0x27, buf, 2) || (buf[0] & 0x10) ||
            (buf[1] & 0x0c)) break; /* POR or NVM error since last conversion */
        if (!(buf[0] & 1u)) {
            if (elapsed(now,s->bmp_at) >= 35u) break;
            s->next_bmp = now + 3u;
            return;
        }
        s->bmp_phase = PRESSURE;
        return;
    case PRESSURE:
        if (!read_registers(BMP, 0x20, buf, 3) || !sensors_bmp(o, buf)) break;
        s->bmp_phase = FORCE;
        s->next_bmp = s->bmp_at + 2000u;
        return;
    }
    s->bmp_phase = IDENTIFY;
    s->next_bmp = now + 2000u;
    o->bmp_ok = false;
}

static void service_lis(Sensors *s, Orbit *o) {
    uint8_t buf[7];
    switch (s->lis_phase) {
    case 0:
        if (!read_registers(LIS, 0x0f, buf, 1) || buf[0] != 0x33) break;
        s->lis_phase = 1;
        return;
    case 1:
        if (!write_register(LIS, 0x23, 0x88)) break; /* BDU, +/-2g, high resolution */
        s->lis_phase = 2;
        return;
    case 2:
        if (!write_register(LIS, 0x20, 0x57)) break; /* 100 Hz XYZ */
        s->lis_phase = 3;
        s->next_lis = o->tick_at + 80u;
        s->sampled_at = o->tick_at;
        return;
    default:
        if (!read_registers(LIS, 0x80 | 0x27, buf, sizeof buf)) break;
        if (!(buf[0] & 8u)) {
            if (elapsed(o->tick_at, s->sampled_at) > 150u) break;
            s->next_lis = o->tick_at + 3u;
            return;
        }
        /* ORBIT PRO mounting: sensor +X right, +Y to twelve, +Z out front. */
        sensors_xyz(s, o, signed16(buf+1)/16, signed16(buf+3)/16, signed16(buf+5)/16);
        s->next_lis = o->tick_at + 10u;
        return;
    }
    s->lis_phase = 0;
    s->next_lis = o->tick_at + 2000u;
    sensors_no_xyz(s, o);
}

bool sensors_service(Sensors *s, Orbit *o) {
    uint32_t now = o->tick_at;
    if (!s->initialized) {
        s->initialized = true;
        s->next_sht = s->next_bmp = s->next_lis = now + 20u;
    }
    if (due(now, s->next_sht)) service_sht(s, o);
    else if (due(now, s->next_bmp)) service_bmp(s, o);
    else if (due(now, s->next_lis)) service_lis(s, o);
    else return false;
    return true;
}
