#include "pro.h"

/* One record per physical page. The first 16 pages share configuration wear.
   The remaining 496 are an independent append-only circular sample journal.
   All multibyte record fields are little endian. I2C addresses are big endian. */
enum { EE = 0x50, PAGE = 64, PAGES = 512, VERSION = 1,
       BODY = RECORD_BYTES - 2, PAYLOAD = 8, CRC_OFFSET = BODY - 2,
       CONFIG = 'C', SAMPLE = 'L' };
enum { SCAN, IDLE, PREFLIGHT, INVALIDATE, CHECK_INVALID, WRITE_BODY, CHECK_BODY,
       COMMIT, VERIFY, RETRY };
enum { FAHRENHEIT = 1, TAP = 2, LOGGING = 4, RING_OFF = 8, OLED_OFF = 16, ZEROED = 32 };
enum { HAVE_TIME = 1, HAVE_PRESSURE = 2, HAVE_XYZ = 4, HAVE_ADC = 8 };
_Static_assert((CONFIG_PAGES + LOG_CAPACITY) * PAGE == 32768, "AT24C256C capacity");
_Static_assert(RECORD_BYTES <= (int)PAGE && LOG_CAPACITY % 8 == 0, "journal layout");

static uint16_t get16(const uint8_t *p) { return (uint16_t)(p[0] + 256u*p[1]); }
static uint32_t get32(const uint8_t *p) { return get16(p) + ((uint32_t)get16(p+2) << 16); }
static void put16(uint8_t *p, uint16_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
static void put32(uint8_t *p, uint32_t v) { put16(p,(uint16_t)v); put16(p+2,(uint16_t)(v >> 16)); }

static bool same(const uint8_t *a, const uint8_t *b, unsigned n) {
    while (n--) if (*a++ != *b++) return false;
    return true;
}

static uint16_t crc16(const uint8_t *p) {
    uint16_t r = 0xffff;
    for (unsigned i = 0; i < CRC_OFFSET; ++i) {
        r ^= (uint16_t)(p[i] << 8);
        for (unsigned b = 0; b < 8; ++b)
            r = (uint16_t)((r << 1) ^ (r & 0x8000 ? 0x1021 : 0));
    }
    return r;
}

static bool read_page(unsigned page, uint8_t *p) {
    if (page >= PAGES) return false;
    unsigned a = page * PAGE;
    uint8_t addr[] = {(uint8_t)(a >> 8), (uint8_t)a};
    return aux_transfer(EE, addr, 2, p, RECORD_BYTES);
}

static bool write_page(Journal *j, unsigned offset, const uint8_t *p, unsigned n) {
    if (j->target >= PAGES || offset + n > RECORD_BYTES) return false;
    unsigned a = j->target * PAGE + offset;
    uint8_t bytes[RECORD_BYTES + 2];
    bytes[0] = (uint8_t)(a >> 8);
    bytes[1] = (uint8_t)a;
    for (unsigned i = 0; i < n; ++i) bytes[2+i] = p[i];
    if (!aux_transfer(EE, bytes, 2+n, NULL, 0)) return false;
    /* The next scheduler pass starts the tWR delay AFTER this STOP, so an
       earlier, long transaction cannot consume the EEPROM's write time. */
    j->after_write = true;
    return true;
}

static bool acceptable(const uint8_t *p, int type) {
    return p[0] == 'O' && p[1] == 'P' && p[2] == type &&
           ((p[3] == VERSION && !p[34] && !p[35]) || (type == CONFIG && p[3] == 2)) &&
           p[BODY] == 0xa5 && p[BODY+1] == 0x5a &&
           get16(p + CRC_OFFSET) == crc16(p);
}

static void header(uint8_t *p, uint8_t type, uint32_t seq) {
    for (unsigned i = 0; i < RECORD_BYTES; ++i) p[i] = 0;
    p[0] = 'O'; p[1] = 'P'; p[2] = type; p[3] = VERSION;
    put32(p+4, seq);
}

static void footer(uint8_t *p) {
    put16(p+CRC_OFFSET, crc16(p));
    p[BODY] = 0xa5;
    p[BODY+1] = 0x5a;
}

static void config_record(uint8_t *p, const Orbit *o, uint32_t seq) {
    header(p, CONFIG, seq);
    /* V1 is still emitted for unmodified LAB preferences. V2 uses the
       previous reserved pair; the EEPROM sample format is unchanged. */
    if (o->lab.recording || o->lab.interval!=60) {
        p[3]=2;
        put16(p+34,(uint16_t)(o->lab.interval | (o->lab.recording ? 0x8000u : 0)));
    }
    p[8] = o->brightness; p[9] = o->focus; p[10] = o->rest; p[11] = o->log_minutes;
    p[12] = (uint8_t)(o->fahrenheit * FAHRENHEIT + o->tap_enabled * TAP +
                      o->log_enabled * LOGGING + o->ring_off * RING_OFF +
                      o->oled_off * OLED_OFF + o->zero_set * ZEROED);
    put16(p + 14, (uint16_t)o->zero_roll); put16(p + 16, (uint16_t)o->zero_pitch);
    for (unsigned i = 0; i < 4; ++i) put32(p + 18 + 4*i, o->ir_map[i]);
    footer(p);
}

static bool config_valid(const uint8_t *p) {
    if (!acceptable(p, CONFIG) || p[8] > 5 || !p[9] || p[9] > 90 ||
        !p[10] || p[10] > 30 || !orbit_interval(p[11]) || p[13]) return false;
    if (p[3]==2 && (!(get16(p+34)&0x7fffu) || (get16(p+34)&0x7fffu)>3600)) return false;
    if ((p[12] & 0xc0) || (p[12] & (OLED_OFF|RING_OFF)) == (OLED_OFF|RING_OFF)) return false;
    int roll = (int16_t)get16(p+14), pitch = (int16_t)get16(p+16);
    if (roll < -1800 || roll > 1800 || pitch < -900 || pitch > 900) return false;
    if (!(p[12] & ZEROED) && (roll || pitch)) return false;
    for (unsigned i = 0; i < 4; ++i) {
        uint32_t code = get32(p + 18 + 4*i);
        if (!code) continue;
        if (!ir_valid(code)) return false;
        for (unsigned k = 0; k < i; ++k) if (code == get32(p + 18 + 4*k)) return false;
    }
    return true;
}

static void apply_config(const uint8_t *p, Orbit *o) {
    /* Respect user changes made while boot scanning or while EE was absent. */
    unsigned mask = o->dirty;
    if (!(mask & SET_LIGHT)) o->brightness = p[8];
    if (!(mask & SET_PERIOD) && o->run == READY && o->edit != SET_FOCUS && o->edit != SET_BREAK) {
        o->focus = p[9]; o->rest = p[10];
        o->remaining_ms = orbit_duration(o);
    }
    if (!(mask & SET_INTERVAL)) o->log_minutes = p[11];
    if (!(mask & SET_UNIT)) o->fahrenheit = (p[12] & FAHRENHEIT) != 0;
    if (!(mask & SET_TAP)) o->tap_enabled = (p[12] & TAP) != 0;
    if (!(mask & SET_STORE)) {
        o->lab.recording=p[3]==2 && (p[35]&0x80u);
        o->lab.interval=p[3]==2 ? get16(p+34)&0x7fffu : 60u;
    }
    if (!(mask & SET_LOG)) o->log_enabled = (p[12] & LOGGING) != 0;
    if (!(mask & SET_OUTPUTS)) {
        o->ring_off = (p[12] & RING_OFF) != 0;
        o->oled_off = (p[12] & OLED_OFF) != 0;
    }
    if (!(mask & SET_ZERO)) {
        o->zero_set = (p[12] & ZEROED) != 0;
        o->zero_roll = (int16_t)get16(p+14); o->zero_pitch = (int16_t)get16(p+16);
    }
    if (!(mask & SET_IR))
        for (unsigned i = 0; i < 4; ++i) o->ir_map[i] = get32(p + 18 + 4*i);
}

static void sample_record(uint8_t *p, const Orbit *o, uint32_t seq) {
    header(p, SAMPLE, seq);
    bool adc = o->adc_seen && !o->adc_fault;
    p[8] = (uint8_t)(o->time_known * HAVE_TIME + o->bmp_ok * HAVE_PRESSURE +
                     o->lis_ok * HAVE_XYZ + adc * HAVE_ADC);
    p[9] = (uint8_t)o->rtc;
    if (o->time_known) {
        if (valid_date(o->date)) {
            put16(p+10, o->date.year);
            p[12] = o->date.month; p[13] = o->date.day;
        }
        put32(p+14, o->wall);
    }
    put16(p+18, (uint16_t)o->temp_centi);
    put16(p+20, o->humidity_centi);
    if (o->bmp_ok) put32(p+22, o->pressure_pa);
    if (o->lis_ok) {
        put16(p+26, (uint16_t)o->x_mg);
        put16(p+28, (uint16_t)o->y_mg);
        put16(p+30, (uint16_t)o->z_mg);
    }
    if (adc) put16(p+32, o->adc);
    footer(p);
}

static bool mg_ok(int v) { return v >= -2048 && v <= 2048; }

static bool decode(const uint8_t *p, Reading *r) {
    if (!acceptable(p, SAMPLE) || (p[8] & 0xf0) || p[9] > RTC_SOFT) return false;
    *r = (Reading){
        .seq = get32(p+4), .rtc = (RtcState)p[9],
        .date = {get16(p+10), p[12], p[13]}, .wall = get32(p+14),
        .temp_centi = (int16_t)get16(p+18), .humidity_centi = get16(p+20),
        .pressure_pa = get32(p+22), .x_mg = (int16_t)get16(p+26),
        .y_mg = (int16_t)get16(p+28), .z_mg = (int16_t)get16(p+30),
        .adc = get16(p+32), .have_time = (p[8] & HAVE_TIME) != 0,
        .have_pressure = (p[8] & HAVE_PRESSURE) != 0, .have_xyz = (p[8] & HAVE_XYZ) != 0,
        .have_adc = (p[8] & HAVE_ADC) != 0
    };
    if (r->wall >= 86400 || (!r->have_time && (r->date.year || r->wall)) ||
        (r->date.year ? !valid_date(r->date) : (r->date.month || r->date.day))) return false;
    if (r->have_time ? r->rtc == RTC_UNSET : (r->rtc == RTC_VALID || r->rtc == RTC_SOFT)) return false;
    if (r->temp_centi < -4000 || r->temp_centi > 12500 || r->humidity_centi > 10000) return false;
    if (r->have_pressure ? (r->pressure_pa < 30000 || r->pressure_pa > 125000) : r->pressure_pa)
        return false;
    if (r->have_xyz ? !(mg_ok(r->x_mg) && mg_ok(r->y_mg) && mg_ok(r->z_mg)) :
                      (r->x_mg || r->y_mg || r->z_mg)) return false;
    return r->have_adc ? r->adc <= 4095u : !r->adc;
}

static bool newer(uint32_t a, uint32_t b) {
    return a != b && (uint32_t)(a-b) < UINT32_C(0x80000000);
}

/* Only factory-erased records and recognizable incomplete writes may be
   reclaimed. Never recycle a committed record that failed CRC, range, flag
   or version checks. Preserve unknown formats for independent recovery. */
static bool blank(const uint8_t *p, unsigned n) {
    while (n--) if (*p++ != 0xff) return false;
    return true;
}

static bool reusable(const uint8_t *p, unsigned page) {
    if (blank(p,RECORD_BYTES)) return true;
    if (!((p[BODY] == 0 && (p[BODY+1] == 0 || p[BODY+1] == 0xff || p[BODY+1] == 0x5a)) ||
          (p[BODY] == 0xa5 && p[BODY+1] == 0))) return false;
    const uint8_t prefix[] = {'O','P',page < CONFIG_PAGES ? CONFIG : SAMPLE,
                              page < CONFIG_PAGES && p[3]==2 ? 2 : VERSION};
    for (unsigned i = 0; i < sizeof prefix; ++i)
        if (p[i] != prefix[i]) return blank(p+i,BODY-i);
    return true;
}

static bool reserved(const Journal *j, unsigned page) {
    return (j->reserved[page / 8u] & (1u << (page % 8u))) != 0;
}

static void quarantine(Journal *j, Orbit *o) {
    j->reserved[j->index / 8u] |= (uint8_t)(1u << (j->index % 8u));
    ++o->quarantined;
    if (j->index >= CONFIG_PAGES) --o->log_capacity;
}

static void remember_config(Journal *j, unsigned page, const uint8_t *p) {
    j->config_valid |= (uint16_t)(1u << page);
    j->config_head = (uint8_t)page;
    j->config_seq = get32(p+4);
    j->have_config = true;
    for (unsigned i = 0; i < RECORD_BYTES; ++i) j->config[i] = p[i];
}

static void remember_sample(Journal *j, Orbit *o, unsigned slot, uint32_t seq) {
    if (o->log_count == 0 || newer(seq, j->log_seq)) {
        j->log_seq = seq;
        j->log_head = (uint16_t)slot;
    }
    uint8_t mask = (uint8_t)(1u << (slot % 8u));
    if (!(j->valid[slot/8u] & mask)) {
        ++o->log_count;
        j->valid[slot/8u] |= mask;
    }
}

static void schedule(Journal *j, const Orbit *o) {
    j->last_interval = o->log_minutes;
    j->interval_enabled = o->log_enabled;
    j->logged_at = o->runtime_ms;
}

static void start_scan(Journal *j, Orbit *o) {
    j->phase = SCAN;
    j->index = 0;
    j->have_config = false;
    j->config_head = CONFIG_PAGES-1;
    j->log_head = LOG_CAPACITY-1;
    j->config_seq = j->log_seq = 0;
    j->config_valid = 0;
    for (unsigned i = 0; i < sizeof j->valid; ++i) j->valid[i] = 0;
    for (unsigned i = 0; i < sizeof j->reserved; ++i) j->reserved[i] = 0;
    o->memory = MEM_SCAN;
    o->log_count = 0;
    o->quarantined = 0;
    o->log_capacity = LOG_CAPACITY;
}

static void fault(Journal *j, Orbit *o, MemoryState state) {
    o->memory = state;
    j->phase = RETRY;
    j->after_write = j->exporting = false;
    j->ready_at = o->tick_at + 5000u;
    j->waiting = true;
}

void journal_fault(Journal *j, Orbit *o) {
    fault(j, o, MEM_ERROR);
}

static bool scan_page(Journal *j, Orbit *o) {
    uint8_t *p = j->record;
    if (!read_page(j->index,p)) {
        fault(j, o, MEM_LOST);
        return true;
    }
    if (j->index < CONFIG_PAGES) {
        if (config_valid(p)) {
            j->config_valid |= (uint16_t)(1u << j->index);
            if (!j->have_config || newer(get32(p+4), j->config_seq))
                remember_config(j,j->index,p);
        } else if (!reusable(p,j->index)) quarantine(j,o);
    } else {
        Reading r;
        if (decode(p, &r)) remember_sample(j,o,j->index - CONFIG_PAGES,r.seq);
        else if (!reusable(p,j->index)) quarantine(j,o);
    }
    if (++j->index == CONFIG_PAGES && !j->applied) {
        if (j->have_config) apply_config(j->config, o);
        j->applied = true;
        schedule(j,o);
    }
    if (j->index == PAGES) {
        j->phase = IDLE;
        unsigned config_bad = o->quarantined - (LOG_CAPACITY - o->log_capacity);
        o->memory = config_bad > CONFIG_PAGES-2u || o->log_capacity < 2 ? MEM_HOLD : MEM_READY;
        j->checked_at = o->tick_at;
    }
    return true;
}

bool journal_read(Journal *j, uint16_t slot, Reading *r) {
    if (j->phase != IDLE || slot >= LOG_CAPACITY ||
        !(j->valid[slot/8u] & (1u << (slot % 8u)))) return false;
    return read_page(CONFIG_PAGES + slot, j->record) && decode(j->record, r);
}

bool journal_programming(const Journal *j) {
    return j->phase >= PREFLIGHT && j->phase <= VERIFY;
}

bool journal_busy(const Journal *j, const Orbit *o) {
    return (o->memory != MEM_READY && o->memory != MEM_HOLD) || j->phase != IDLE || j->exporting;
}

static void select_page(Journal *j, Orbit *o, unsigned base, unsigned count, unsigned head) {
    /* Always leave the newest valid record untouched. */
    for (unsigned step = 1; step < count; ++step) {
        unsigned page = base + (head+step) % count;
        if (reserved(j,page)) continue;
        j->target = (uint16_t)page;
        j->phase = PREFLIGHT;
        return;
    }
    o->memory = MEM_HOLD;
}

static void start_if_due(Journal *j, Orbit *o) {
    if (o->memory != MEM_READY) return;
    uint32_t now = o->tick_at;
    if (j->last_interval != o->log_minutes || j->interval_enabled != o->log_enabled) schedule(j,o);
    if (o->dirty && elapsed(now, o->changed_at) >= 2500u &&
        (!j->config_written || elapsed(now, j->config_at) >= 30000u)) {
        config_record(j->record, o, j->config_seq + 1u);
        if (j->have_config && same(j->record + PAYLOAD, j->config + PAYLOAD, CRC_OFFSET - PAYLOAD)) {
            o->dirty = 0;
        } else {
            j->writing_config = true;
            j->revision = o->revision;
            j->config_written = true; /* bound retries as well as successful writes */
            j->config_at = now;
            select_page(j,o,0,CONFIG_PAGES,j->config_head);
            return;
        }
    }
    if (o->log_enabled && o->sht_ok && !o->save_now &&
        elapsed(o->runtime_ms,j->logged_at) >= o->log_minutes * 60000u) {
        j->writing_config = false;
        sample_record(j->record, o, j->log_seq + 1u);
        j->logged_at = o->runtime_ms;
        select_page(j,o,CONFIG_PAGES,LOG_CAPACITY,j->log_head);
    }
}

static bool matches_scan(const Journal *j, const uint8_t *p) {
    if (reserved(j,j->target)) return false;
    if (j->writing_config) {
        if (!(j->config_valid & (1u << j->target))) return reusable(p,j->target);
        return config_valid(p) && newer(j->config_seq,get32(p+4));
    }
    unsigned slot = j->target - CONFIG_PAGES;
    if (!(j->valid[slot/8u] & (1u << (slot%8u)))) return reusable(p,j->target);
    Reading r;
    return decode(p,&r) && newer(j->log_seq,r.seq);
}

static bool write_step(Journal *j, Orbit *o) {
    uint8_t buf[RECORD_BYTES];
    const uint8_t invalid[] = {0,0};
    switch (j->phase) {
    case PREFLIGHT:
        if (!read_page(j->target,buf) || !matches_scan(j,buf)) return false;
        j->phase = INVALIDATE;
        break;
    case INVALIDATE:
        if (!write_page(j,BODY,invalid,2)) return false;
        j->phase = CHECK_INVALID;
        break;
    case CHECK_INVALID:
        if (!read_page(j->target,buf) || !same(buf+BODY,invalid,2)) return false;
        j->phase = WRITE_BODY;
        break;
    case WRITE_BODY:
        if (!write_page(j,0,j->record,BODY)) return false;
        j->phase = CHECK_BODY;
        break;
    case CHECK_BODY:
        if (!read_page(j->target,buf) || !same(buf,j->record,BODY) ||
            !same(buf+BODY,invalid,2)) return false;
        j->phase = COMMIT;
        break;
    case COMMIT:
        if (!write_page(j,BODY,j->record+BODY,2)) return false;
        j->phase = VERIFY;
        break;
    case VERIFY:
        if (!read_page(j->target,buf) || !same(buf,j->record,RECORD_BYTES)) return false;
        if (j->writing_config) {
            if (!config_valid(buf)) return false;
            remember_config(j,j->target,buf);
            if (o->revision == j->revision) o->dirty = 0;
        } else {
            Reading r;
            if (!decode(buf,&r)) return false;
            remember_sample(j,o,j->target-CONFIG_PAGES,r.seq);
        }
        j->phase = IDLE;
        break;
    default:
        return false;
    }
    return true;
}

bool journal_service(Journal *j, Orbit *o) {
    uint32_t now = o->tick_at;
    if (!j->initialized) {
        j->initialized = true;
        j->ready_at = now + 10u;
        j->waiting = true;
        start_scan(j,o);
    }
    if (j->exporting) return false;
    if (j->after_write) {
        j->ready_at = now + 7u; /* 5 ms maximum tWR, plus tick and clock margin */
        j->after_write = false;
        j->waiting = true;
    }
    if (j->waiting) {
        if (!due(now, j->ready_at)) return false;
        j->waiting = false;
    }
    if (j->phase == RETRY) start_scan(j,o);
    if (j->phase == SCAN) return scan_page(j,o);
    if (j->phase == IDLE) {
        start_if_due(j,o);
        if (j->phase == IDLE) {
            if (elapsed(now, j->checked_at) < 10000u) return false;
            j->checked_at = now;
            if (!read_page(0, j->record)) fault(j,o,MEM_LOST);
            return true;
        }
    }
    if (!write_step(j,o)) journal_fault(j,o);
    return true;
}
