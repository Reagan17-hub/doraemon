#include "devices.h"
#include "board.h"

enum { RTC_ADDR = 0x68, PANEL_BYTES = 32, BLOCKS = OLED_BYTES / PANEL_BYTES };

static bool unbcd(uint8_t b, unsigned max, unsigned *value) {
    unsigned lo = b & 15u, hi = b >> 4;
    if (lo > 9 || hi > 9 || hi * 10u + lo > max) return false;
    *value = hi * 10u + lo;
    return true;
}

static uint8_t bcd(unsigned n) {
    return (uint8_t)(((n / 10u) << 4) | (n % 10u));
}

bool rtc_decode(const uint8_t *r, uint32_t *seconds) {
    unsigned s, m, h;
    if (!unbcd(r[0], 59, &s) || !unbcd(r[1], 59, &m) || (r[2] & 0x80u)) return false;
    if (r[2] & 0x40u) {
        if (!unbcd(r[2] & 0x1fu, 12, &h) || h == 0) return false;
        h = (h % 12u) + ((r[2] & 0x20u) ? 12u : 0u);
    } else if (!unbcd(r[2], 23, &h)) {
        return false;
    }
    *seconds = (h * 60u + m) * 60u + s;
    return true;
}

static bool valid_calendar(const uint8_t *r) {
    static const uint8_t last[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    unsigned day, month, year;
    if (r[3] < 1 || r[3] > 7 || !unbcd(r[4], 31, &day) || !day ||
        !unbcd(r[5] & 0x7fu, 12, &month) || !month || !unbcd(r[6], 99, &year)) return false;
    bool leap = (year % 4u == 0) && !(year == 0 && (r[5] & 0x80u));
    return day <= last[month - 1] + (unsigned)(month == 2 && leap);
}

static bool rtc_regs(uint8_t *r) {
    const uint8_t first = 0;
    /* Two separate single-master transfers; the DS3231 keeps its pointer
       across STOP. The following START snapshots all calendar registers. */
    return bus_write(RTC_ADDR, &first, 1) && bus_read(RTC_ADDR, r, 16);
}

RtcState rtc_read_full(uint32_t *seconds, Date *date) {
    uint8_t r[16];
    *date = (Date){0};
    *seconds = 0;
    if (!rtc_regs(r)) return RTC_LOST;
    if (((r[14] | r[15]) & 0x80u) || !valid_calendar(r) || !rtc_decode(r, seconds))
        return RTC_UNSET;
    /* A clock set without a date uses a deliberately non-ISO weekday. The
       mismatch persists across midnight, including while the MCU is off. */
    unsigned d = 0, m = 0, y = 0;
    if (unbcd(r[4], 31, &d) && unbcd(r[5], 12, &m) && unbcd(r[6], 99, &y)) {
        Date decoded = {(uint16_t)(y + 2000), (uint8_t)m, (uint8_t)d};
        if (iso_dow(decoded) == r[3]) *date = decoded;
    }
    return RTC_VALID;
}

RtcState rtc_read(uint32_t *seconds) {
    Date date;
    return rtc_read_full(seconds, &date);
}

bool rtc_set_full(uint32_t seconds, Date date) {
    uint8_t before[16], after[16];
    if (seconds >= 86400u || (date.year && !valid_date(date)) || !rtc_regs(before)) return false;

    if (before[14] & 0x80u) {
        const uint8_t ctrl[] = {0x0e, (uint8_t)(before[14] & 0x7fu)};
        if (!bus_write(RTC_ADDR, ctrl, sizeof ctrl)) return false;
    }
    /* Seconds reset the DS3231 countdown chain. Write registers 00..06 in
       a single transfer. Never reuse stale registers from an OSF event. */
    uint8_t data[8] = {0, bcd(seconds % 60u), bcd((seconds / 60u) % 60u),
                       bcd(seconds / 3600u), 7, 1, 1, 0};
    if (date.year) {
        data[4] = (uint8_t)iso_dow(date);
        data[5] = bcd(date.day);
        data[6] = bcd(date.month);
        data[7] = bcd(date.year - 2000u);
    }
    if (!bus_write(RTC_ADDR, data, sizeof data) || !rtc_regs(after)) return false;

    uint32_t check;
    if (!rtc_decode(after, &check) || check != seconds || (after[14] & 0x80u)) return false;
    if (!valid_calendar(after)) return false;
    for (unsigned i = 3; i <= 6; ++i) if (after[i] != data[i + 1]) return false;
    if (after[15] & 0x80u) {
        /* OSF is cleared only after a successful time readback. A1F/A2F
           are write-zero-to-clear, so write ones to preserve both. */
        const uint8_t status[] = {0x0f, (uint8_t)((after[15] & 0x08u) | 3u)};
        if (!bus_write(RTC_ADDR, status, sizeof status)) return false;
    }
    Date verified;
    return rtc_read_full(&check, &verified) == RTC_VALID && check == seconds &&
           verified.year == date.year && (!date.year ||
           (verified.month == date.month && verified.day == date.day));
}

bool rtc_set(uint32_t seconds) {
    return rtc_set_full(seconds, (Date){0});
}

void panel_init(Panel *p, uint32_t now) {
    *p = (Panel){.next_probe = now + 120u};
}

static bool panel_open(Panel *p, uint8_t addr, uint8_t contrast, uint32_t now) {
    /* SSD1306 128x64, internal charge pump, page addressing, no inversion.
       Keep output off until every RAM page has been populated. */
    const uint8_t init[] = {
        0x00, 0xae, 0xd5, 0x80, 0xa8, 0x3f, 0xd3, 0x00, 0x40,
        0x8d, 0x14, 0x20, 0x02, 0xa1, 0xc8, 0xda, 0x12, 0x81,
        contrast, 0xd9, 0xf1, 0xdb, 0x20, 0xa4, 0xa6, 0x2e
    };
    if (!bus_write(addr, init, sizeof init)) return false;
    p->address = addr;
    p->contrast = contrast;
    p->block = 0;
    p->initial = true;
    p->suspended = false;
    p->heartbeat = now;
    return true;
}

static bool write_block(Panel *p, const uint8_t *frame, unsigned index) {
    unsigned off = index * PANEL_BYTES;
    uint8_t cmd[] = {0x00, (uint8_t)(0xb0u | (off >> 7)),
                     (uint8_t)(off & 0x0fu), (uint8_t)(0x10u | ((off & 127u) >> 4))};
    uint8_t data[1 + PANEL_BYTES];
    data[0] = 0x40;
    for (unsigned i = 0; i < PANEL_BYTES; ++i) data[1 + i] = frame[off + i];
    if (!bus_write(p->address, cmd, sizeof cmd) || !bus_write(p->address, data, sizeof data))
        return false;
    for (unsigned i = 0; i < PANEL_BYTES; ++i) p->shadow[off + i] = frame[off + i];
    return true;
}

static bool dirty(const Panel *p, const uint8_t *frame, unsigned index) {
    unsigned off = index * PANEL_BYTES;
    for (unsigned i = 0; i < PANEL_BYTES; ++i)
        if (p->shadow[off + i] != frame[off + i]) return true;
    return false;
}

/* At most one 32-byte region per pass. A missing display never prevents
   clock updates, key scanning or a ring-only session. */
void panel_service(Panel *p, const uint8_t *frame, uint8_t level, uint32_t now) {
    static const uint8_t lut[6] = {8, 8, 20, 48, 82, 126};
    uint8_t contrast = lut[level <= 5 ? level : 1];
    if (!p->address) {
        if (!due(now, p->next_probe)) return;
        p->next_probe = now + 3000u;
        if (!panel_open(p, 0x3c, contrast, now)) (void)panel_open(p, 0x3d, contrast, now);
        return;
    }

    if (level == 0) {
        if (!p->suspended || elapsed(now, p->heartbeat) >= 1000u) {
            const uint8_t off[] = {0x00, 0xae};
            if (!bus_write(p->address, off, sizeof off)) goto lost;
            p->suspended = true;
            p->heartbeat = now;
        }
        return;
    }
    if (p->suspended) {
        if (!panel_open(p, p->address, contrast, now)) goto lost;
        return;
    }
    if (contrast != p->contrast || elapsed(now, p->heartbeat) >= 1000u) {
        const uint8_t cmd[] = {0x00, 0x81, contrast};
        if (!bus_write(p->address, cmd, sizeof cmd)) goto lost;
        p->contrast = contrast;
        p->heartbeat = now;
    }
    for (unsigned i = 0; i < BLOCKS; ++i) {
        unsigned index = p->block;
        p->block = (uint8_t)((index + 1u) % BLOCKS);
        if (!p->initial && !dirty(p, frame, index)) continue;
        if (!write_block(p, frame, index)) goto lost;
        if (p->initial && !p->block) {
            const uint8_t on[] = {0x00, 0xaf};
            if (!bus_write(p->address, on, sizeof on)) goto lost;
            p->initial = false;
        }
        break;
    }
    return;
lost:
    p->address = 0;
    p->next_probe = now + 3000u;
}
