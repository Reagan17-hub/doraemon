#include "pro.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned long checks;
#define TEST(cond) do { ++checks; if (!(cond)) { \
    fprintf(stderr,"FAIL %s:%d: %s\n",__func__,__LINE__,#cond); exit(1); \
} } while (0)
#define PASS(msg) puts("PASS PRO " msg)

typedef struct { Orbit o; Journal j; Sensors s; Console c; } Unit;
enum { EE = 0x50, SHT = 0x44, LIS = 0x18, BMP = 0x46 };
static struct {
    uint8_t ee[32768];
    uint32_t now, write_at, sht_at, bmp_at;
    unsigned writes, ops, sht_reads, bmp_reads, lis_reads;
    bool devices[128], busy, wp, cut, bad_crc, no_data, no_tx, wrong_id;
    unsigned bytes_left, bmp_stage, bmp_fault, bmp_ops, bmp_nack, bmp_resets;
    uint32_t reset_at;
    char output[65536];
    size_t len;
} hw;
static const uint8_t raw_bmp[] = {0x40,0x4b,0x62}; /* 0x624b40 / 64 Pa */
static const uint8_t raw_sht[] = {0x66,0x66,0x93,0x80,0x00,0xa2};

static void hardware(void) {
    memset(&hw,0,sizeof hw);
    memset(hw.ee,0xff,sizeof hw.ee);
    hw.devices[EE] = hw.devices[SHT] = hw.devices[BMP] = hw.devices[LIS] = true;
}

static void reset(Unit *u, uint32_t tick) {
    memset(u,0,sizeof *u);
    orbit_init(&u->o,tick);
    hw.now = tick;
    hw.busy = false;
    hw.len = 0;
    hw.output[0] = 0;
}

static void advance(Unit *u, uint32_t dt) {
    orbit_tick(&u->o,u->o.tick_at+dt);
    hw.now = u->o.tick_at;
}

static void day(Unit *u) {
    u->o.starting = false;
    u->o.oled_present = true;
    orbit_sample_rtc(&u->o,RTC_VALID,10u*3600u+9u*60u+36u);
    u->o.date = (Date){2024,2,29};
    orbit_ambient(&u->o,3400);
}

bool console_send(const char *s, size_t n) {
    if (hw.no_tx) return false;
    TEST(n >= 2 && n <= 512 && s[n-1] == '\n' && s[n-2] == '\r');
    TEST(hw.len + n < sizeof hw.output);
    memcpy(hw.output+hw.len,s,n);
    hw.len += n;
    hw.output[hw.len] = 0;
    return true;
}

bool aux_transfer(uint8_t addr, const uint8_t *tx, size_t len, uint8_t *rx, size_t n) {
    ++hw.ops;
    TEST(addr < 128 && (n || len) && (!!n == !!rx) && (!!len == !!tx));
    if (!hw.devices[addr]) return false;
    if (addr == EE) {
        TEST(len >= 2 && (!hw.busy || elapsed(hw.now,hw.write_at) >= 5));
        unsigned pos = 256u*tx[0]+tx[1];
        TEST(pos+n < sizeof hw.ee && pos+len-2 <= sizeof hw.ee);
        if (n) {
            TEST(len == 2 && n == RECORD_BYTES && pos % 64 == 0);
            memcpy(rx,hw.ee+pos,n);
        } else {
            unsigned bytes = (unsigned)len - 2;
            TEST(bytes > 0 && pos % 64 + bytes <= 64 && (bytes == 2 || bytes == 38));
            ++hw.writes;
            hw.busy = true;
            hw.write_at = hw.now;
            if (hw.wp) return true; /* acknowledge a protected write, but no modification */
            if (hw.cut && hw.bytes_left <= bytes) {
                memcpy(hw.ee+pos,tx+2,hw.bytes_left);
                hw.devices[EE] = false;
                hw.bytes_left = 0;
                return false;
            }
            if (hw.cut) hw.bytes_left -= bytes;
            memcpy(hw.ee+pos,tx+2,bytes);
        }
    } else if (addr == SHT) {
        if (len) {
            TEST(len == 1 && tx[0] == 0xfd && !n);
            hw.sht_at = hw.now;
        } else {
            TEST(n == 6 && elapsed(hw.now,hw.sht_at) >= 10);
            memcpy(rx,raw_sht,n);
            if (hw.bad_crc) rx[5] ^= 1;
            ++hw.sht_reads;
        }
    } else if (addr == BMP) {
        TEST(len == (n ? 1u : 2u));
        if (++hw.bmp_ops == hw.bmp_nack) return false;
        switch (tx[0]) {
        case 0x01:
            TEST(n == 1);
            rx[0] = hw.wrong_id ? 0x51 : 0x50;
            hw.bmp_stage = 1;
            break;
        case 0x28:
            TEST(n == 1 && hw.bmp_stage == 1);
            rx[0] = hw.bmp_fault == 1 ? 1 : 3;
            ++hw.bmp_stage;
            break;
        case 0x7e:
            TEST(!n && tx[1] == 0xb6 && hw.bmp_stage == 2);
            hw.reset_at = hw.now;
            ++hw.bmp_stage; ++hw.bmp_resets;
            break;
        case 0x27:
            TEST(n == 2);
            if (hw.bmp_stage == 3) {
                TEST(elapsed(hw.now,hw.reset_at) >= 3u);
                rx[0] = hw.bmp_fault == 2 ? 0 : 0x10;
                rx[1] = hw.bmp_fault == 3 ? 7 : 3;
                ++hw.bmp_stage;
            } else {
                TEST(hw.bmp_stage == 9 && elapsed(hw.now,hw.bmp_at) >= 12u);
                rx[0] = hw.bmp_fault == 5 ? 0 : hw.bmp_fault == 6 ? 0x11 : 1;
                rx[1] = hw.bmp_fault == 7 ? 0x0b : 3;
                if (hw.bmp_fault == 9 && elapsed(hw.now,hw.bmp_at)<23u) rx[0] = 0;
                if (rx[0] & 1u) ++hw.bmp_stage;
            }
            break;
        case 0x37:
            TEST(!n);
            if (hw.bmp_stage == 4) {
                TEST(tx[1] == 0xf0);
                hw.bmp_at = hw.now;
            } else {
                TEST(tx[1] == 0xf2 && hw.bmp_stage == 8);
                hw.bmp_at = hw.now;
            }
            ++hw.bmp_stage;
            break;
        case 0x15:
            TEST(!n && tx[1] == 1 && hw.bmp_stage == 5 && elapsed(hw.now,hw.bmp_at)>=3u);
            ++hw.bmp_stage;
            break;
        case 0x14:
            TEST(n == 2 && hw.bmp_stage == 6); /* INT_CONFIG must never be written */
            rx[0] = hw.bmp_fault == 4 ? 0x3d : 0x35;
            rx[1] = 1;
            ++hw.bmp_stage;
            break;
        case 0x36:
            TEST(!n && tx[1] == 0x58 && hw.bmp_stage == 7);
            ++hw.bmp_stage;
            break;
        case 0x20:
            TEST(n == 3 && hw.bmp_stage == 10);
            memcpy(rx,raw_bmp,3); ++hw.bmp_reads;
            if (hw.bmp_fault == 8) memset(rx,0xff,3);
            hw.bmp_stage = 8;
            break;
        default: TEST(false);
        }
    } else {
        TEST(addr == LIS && len >= 1);
        switch (tx[0]) {
        case 0x0f: TEST(n == 1); rx[0] = hw.wrong_id ? 0 : 0x33; break;
        case 0x23: TEST(len == 2 && tx[1] == 0x88 && !n); break;
        case 0x20: TEST(len == 2 && tx[1] == 0x57 && !n); break;
        case 0xa7:
            TEST(n == 7);
            memcpy(rx,(uint8_t[]){8,0x60,0xff,0x60,0x3c,0x30,0x10},7);
            if (hw.no_data) rx[0] = 0;
            ++hw.lis_reads;
            break;
        default: TEST(false);
        }
    }
    return true;
}

static void service(Unit *u, unsigned steps, bool sensors) {
    for (unsigned i = 0; i < steps; ++i) {
        advance(u,1);
        unsigned prev = hw.ops;
        if ((!sensors || !sensors_service(&u->s,&u->o)) && !journal_service(&u->j,&u->o))
            (void)console_service(&u->c,&u->o,&u->j);
        TEST(hw.ops - prev <= 1);
    }
}

static void empty_output(void) { hw.len = 0; hw.output[0] = 0; }

static void send(Unit *u, const char *s) {
    while (*s) console_byte(&u->c,&u->o,&u->j,(uint8_t)*s++);
}

static void cmd(Unit *u, const char *s, const char *prefix) {
    empty_output();
    send(u,s); send(u,"\r\n");
    if (strncmp(hw.output,prefix,strlen(prefix))) {
        fprintf(stderr,"input <%s>, got <%s>, expected <%s>\n",s,hw.output,prefix);
        TEST(false);
    }
    TEST(hw.len <= 512);
}

static void test_calendar(void) {
    Date d = {2000,1,1};
    for (unsigned i = 0; i < 36525; ++i) {
        TEST(valid_date(d) && iso_dow(d) == ((i+5u)%7u)+1u);
        d = next_day(d);
    }
    TEST(!valid_date(d) && !iso_dow(d));
    TEST(valid_date(((Date){2000,2,29})) && !valid_date(((Date){2100,2,29})));
    Unit u;
    reset(&u, UINT32_MAX-1500); day(&u);
    u.o.wall = 86399;
    advance(&u,1000);
    TEST(u.o.wall == 0 && u.o.date.month == 3 && u.o.date.day == 1);
    advance(&u,86400u*3000u);
    TEST(u.o.date.day == 4);
    orbit_sample_rtc(&u.o,RTC_UNSET,0);
    TEST(!u.o.time_known && !u.o.date.year);
    PASS("calendar: 36525 dates / ISO weekday / leap years / invalidation");
}

static void test_sensors(void) {
    hardware();
    Unit u;
    reset(&u,UINT32_MAX-240); day(&u);
    TEST(sensors_sht(&u.o,raw_sht) && u.o.temp_centi == 2500 && u.o.humidity_centi == 5650);
    uint8_t b[6];
    memcpy(b,raw_sht,6);
    b[2] ^= 1;
    TEST(!sensors_sht(&u.o,b) && !u.o.sht_ok);
    b[2] ^= 1; b[5] ^= 1;
    TEST(!sensors_sht(&u.o,b));
    TEST(sensors_sht(&u.o,(uint8_t[]){0x66,0x66,0x93,0xff,0xff,0xac}) && u.o.humidity_centi == 10000);
    TEST(sensors_sht(&u.o,(uint8_t[]){0x66,0x66,0x93,0,0,0x81}) && u.o.humidity_centi == 0);
    TEST(sensors_bmp(&u.o,raw_bmp) && u.o.pressure_pa == 100653);
    for (uint32_t raw = 0; raw < 16777216; ++raw) {
        uint8_t bytes[] = {(uint8_t)raw,(uint8_t)(raw >> 8),(uint8_t)(raw >> 16)};
        bool valid = sensors_bmp(&u.o,bytes);
        double pa = (double)raw / 64.0;
        TEST(valid == (pa >= 30000.0 && pa <= 125000.0) && valid == u.o.bmp_ok);
        if (valid) TEST(u.o.pressure_pa == (uint32_t)(pa+0.5));
    }
    service(&u,2500,true);
    TEST(u.o.memory == MEM_READY && hw.sht_reads == 2 && hw.bmp_reads == 2 && hw.lis_reads > 200);
    TEST(u.o.sht_ok && u.o.bmp_ok && u.o.lis_ok && u.o.stable);
    TEST(u.o.x_mg == -10 && u.o.y_mg == 966 && u.o.z_mg == 259 && u.o.pitch10 == 150);
    hw.no_data = hw.bad_crc = true; hw.devices[BMP] = false;
    service(&u,2200,true);
    TEST(!u.o.lis_ok && !u.o.sht_ok && !u.o.bmp_ok && !u.o.stable);
    hw.wrong_id = true; hw.devices[BMP] = true;
    service(&u,2200,true);
    TEST(!u.o.lis_ok && !u.o.bmp_ok);
    hw.wrong_id = hw.no_data = hw.bad_crc = false;
    service(&u,2600,true);
    TEST(u.o.lis_ok && u.o.sht_ok && u.o.bmp_ok && u.o.stable);
    PASS("SHT40: CRC x2 / 25.00 C / 56.50%; BMP581: 100653 Pa / all 16777216 codes; LIS3DH: recovery");
}

static void test_pressure_failures(void) {
    Unit u;
    for (unsigned fail = 1; fail <= 19; ++fail) {
        hardware();
        reset(&u,UINT32_MAX-40); day(&u);
        if (fail <= 8) hw.bmp_fault = fail;
        else hw.bmp_nack = fail-8; /* each step may fail */
        service(&u,900,true);
        TEST(!u.o.bmp_ok && u.o.lis_ok && u.o.sht_ok && u.o.memory == MEM_READY);
        cmd(&u,"STATUS","OK PRO"); TEST(strstr(hw.output," PA=- "));
        if (fail==1) TEST(!hw.bmp_resets);
        hw.bmp_fault = 9; /* delayed data-ready following a reconnect */
        service(&u,1450,true);
        TEST(u.o.bmp_ok && u.o.pressure_pa == 100653);
        hw.bmp_fault = 5; /* no stale pressure after a second lost conversion */
        service(&u,2050,true);
        TEST(!u.o.bmp_ok);
    }
    PASS("BMP581: 8 status faults / 11 NACK sites / delayed ready / recovery / no stale data");
}

static void pose(Unit *u,unsigned ms,int x,int y,int z) {
    for (unsigned i = 0; i < ms; i += 10) {
        advance(u,10);
        sensors_xyz(&u->s,&u->o,(int16_t)x,(int16_t)y,(int16_t)z);
    }
}

static void test_orientation(void) {
    Unit u;
    reset(&u,UINT32_MAX-210); day(&u);
    TEST(orbit_angle10(10,10) == 450 && orbit_angle10(-10,10) == -450);
    TEST(orbit_angle10(10,-10) == 1350 && orbit_angle10(-10,-10) == -1350);
    TEST(orbit_angle10(1,0) == 900 && orbit_angle10(0,-1) == 1800);
    TEST(orbit_angle10(0,1) == 0 && orbit_angle10(0,0) == 0);
    pose(&u,300,0,966,259);
    TEST(u.o.level_ok && !u.o.stable && !orbit_zero(&u.o,true));
    pose(&u,10,0,966,259);
    TEST(u.o.stable && u.o.pitch10 == 150 && orbit_zero(&u.o,true));
    TEST(orbit_roll(&u.o) == 0 && orbit_pitch(&u.o) == 0);
    pose(&u,10,0,820,259);
    TEST(!u.o.stable && !orbit_zero(&u.o,true));
    pose(&u,400,0,0,1000);
    TEST(!u.o.level_ok && !u.o.stable && !orbit_zero(&u.o,true));
    pose(&u,400,0,1000,0);
    TEST(orbit_zero(&u.o,false) && !u.o.zero_set && !u.o.zero_roll);
    u.o.roll10 = -1790; u.o.zero_roll = 1790;
    TEST(orbit_roll(&u.o) == 20);
    u.o.roll10 = 1790; u.o.zero_roll = -1790;
    TEST(orbit_roll(&u.o) == -20);
    sensors_xyz(&u.s,&u.o,3000,0,0);
    TEST(!u.o.lis_ok);
    for (unsigned gap = 150; gap <= 560; gap += 10) {
        reset(&u,UINT32_MAX-200); day(&u);
        u.o.tap_enabled = true;
        pose(&u,50,0,1000,0); pose(&u,10,0,1670,0);
        pose(&u,gap-10,0,1000,0); pose(&u,10,0,1670,0);
        TEST(u.o.page == (gap >= 160 && gap <= 550 ? TIMER_PAGE : CLOCK_PAGE));
    }
    for (unsigned bad = 0; bad < 5; ++bad) {
        reset(&u,30); day(&u);
        u.o.tap_enabled = bad != 0;
        if (bad == 1) u.o.edit = SET_HOUR;
        if (bad == 2) u.o.keys.raw = KEY_MODE;
        if (bad == 3) u.o.learning = 1;
        pose(&u,50,0,1000,0);
        for (unsigned i = 0; i < 2; ++i) {
            pose(&u,10,0,bad == 4 ? 1350 : 1670,0);
            pose(&u,250,0,1000,0);
        }
        TEST(u.o.page == CLOCK_PAGE);
    }
    PASS("level: axes / relative zero / stillness / angular wrap; taps: 160..550 ms / lockout");
}

static uint32_t nec(Infrared *ir,uint32_t code) {
    TEST(!ir_edge(ir,false,0) && !ir_edge(ir,true,9000) && !ir_edge(ir,false,4500));
    for (unsigned byte = 0; byte < 4; ++byte) {
        uint8_t v = (uint8_t)(code >> (24u-8u*byte));
        for (unsigned b = 0; b < 8; ++b) {
            TEST(!ir_edge(ir,true,560));
            TEST(!ir_edge(ir,false,(v & (1u<<b)) ? 1690 : 560));
        }
    }
    return ir_edge(ir,true,560);
}

static void test_ir(void) {
    Infrared ir = {0};
    for (unsigned i = 0; i < 256; ++i) {
        uint32_t code = UINT32_C(0x00ff0000) + 256u*i + (255u-i);
        TEST(nec(&ir,code) == code);
        TEST(nec(&ir,code^1u) == 0);
        TEST(nec(&ir,code^0x10000u) == 0);
    }
    TEST(!ir_edge(&ir,true,9000) && !ir_edge(&ir,false,2250) && !ir_edge(&ir,true,560));
    TEST(!ir_edge(&ir,true,8500) && !ir_edge(&ir,false,4500) && !ir_edge(&ir,true,3200));
    Unit u;
    reset(&u,UINT32_MAX-5000); day(&u);
    uint32_t code = 0x00ff45ba;
    cmd(&u,"LEARN MODE","OK");
    ir_receive(&u.o,code);
    TEST(!u.o.learning && u.o.ir_map[0] == code && u.o.page == CLOCK_PAGE);
    cmd(&u,"IR","OK IR LAST=00FF45BA");
    TEST(strstr(hw.output,"MODE=00FF45BA"));
    advance(&u,90); ir_receive(&u.o,code);
    TEST(u.o.page == CLOCK_PAGE);
    advance(&u,240); ir_receive(&u.o,code);
    TEST(u.o.page == TIMER_PAGE);
    cmd(&u,"LEARN PLUS","OK"); advance(&u,230); ir_receive(&u.o,code);
    TEST(u.o.ir_map[2] == code && !u.o.ir_map[0]);
    cmd(&u,"LEARN HOLD","OK"); advance(&u,10000);
    TEST(!u.o.learning && !u.o.ir_map[3]);
    advance(&u,230); ir_receive(&u.o,code);
    TEST(u.o.run == RUNNING);
    cmd(&u,"IR CLEAR","OK"); TEST(!u.o.ir_map[2]);
    PASS("NEC: 256 commands / inverse checks / repeats / remapping / timeout");
}

static void test_controls(void) {
    hardware();
    Unit u;
    reset(&u,5); day(&u);
    Orbit *o = &u.o;
    for (unsigned page = 0; page < PAGE_COUNT; ++page) {
        TEST((unsigned)o->page == page);
        orbit_event(o,MODE_TAP);
    }
    TEST(o->page == CLOCK_PAGE);
    o->page = AIR_PAGE; orbit_event(o,MINUS); TEST(o->air_view == 2);
    orbit_event(o,PLUS); orbit_event(o,MODE_HOLD);
    TEST(!o->air_view && o->fahrenheit);
    orbit_event(o,MODE_TAP); orbit_event(o,MODE_HOLD);
    TEST(o->tap_enabled);
    pose(&u,350,0,966,259); orbit_event(o,PLUS);
    TEST(o->zero_set); orbit_event(o,MINUS); TEST(!o->zero_set);
    orbit_event(o,MODE_TAP); orbit_event(o,MODE_HOLD);
    TEST(!o->log_enabled);
    for (unsigned i = 0; i < 5; ++i) orbit_event(o,MINUS);
    TEST(o->log_minutes == 15);
    orbit_event(o,MODE_TAP); orbit_event(o,MINUS);
    TEST(o->ring_off && !o->oled_off && !orbit_show_ring(o));
    o->oled_present = false; TEST(orbit_show_ring(o)); o->oled_present = true;
    orbit_event(o,PLUS); TEST(!o->ring_off && o->oled_off && !orbit_show_oled(o));
    o->dma_fault = true; TEST(orbit_show_oled(o)); o->dma_fault = false;
    orbit_event(o,MODE_HOLD); TEST(!o->oled_off && !o->ring_off);
    cmd(&u,"help","OK HELP");
    cmd(&u,"  StaTus  ","OK PRO PAGE=DISPLAY RTC=OK DATE=2024-02-29");
    cmd(&u,"TIME 2023-02-29 12:20:10","ERR TIME");
    cmd(&u,"TIME 2100-01-01 12:20:10","ERR TIME");
    cmd(&u,"TIME 2024-02-29 24:00:00","ERR TIME");
    cmd(&u,"TIME 2024-02-29 23:59:60","ERR TIME");
    cmd(&u,"TIME 2032-02-29 22:00:00","OK PENDING");
    TEST(o->save_now && o->date.year == 2032 && orbit_night(o));
    orbit_saved(o,true);
    cmd(&u,"LIGHT 5","OK"); TEST(o->brightness == 5 && orbit_level(o)==1);
    cmd(&u,"TIME 09:10:11","OK PENDING"); orbit_saved(o,true);
    TEST(o->date.year == 2032 && o->wall == 33011);
    cmd(&u,"TIMER 0 10","ERR RANGE"); cmd(&u,"TIMER 90 31","ERR RANGE");
    cmd(&u,"TIMER 20 4","OK"); TEST(o->focus==20 && o->rest==4);
    cmd(&u,"START","OK"); advance(&u,12500);
    cmd(&u,"PAUSE","OK"); TEST(o->run == PAUSED && o->remaining_ms==1187500);
    cmd(&u,"TIMER 40 5","ERR STATE"); cmd(&u,"NEXT","ERR STATE");
    cmd(&u,"RESET","OK"); cmd(&u,"NEXT","OK"); TEST(o->on_break && o->remaining_ms==240000);
    cmd(&u,"PAGE AIR","OK"); cmd(&u,"VIEW PRESS","OK"); TEST(o->air_view==2);
    cmd(&u,"UNIT C","OK"); cmd(&u,"TAP OFF","OK"); cmd(&u,"UNZERO","OK");
    cmd(&u,"LOG ON","OK"); cmd(&u,"INTERVAL 10","ERR RANGE"); cmd(&u,"INTERVAL 30","OK");
    cmd(&u,"RING OFF","OK"); cmd(&u,"OLED OFF","ERR DISPLAY");
    cmd(&u,"RING ON","OK"); cmd(&u,"OLED OFF","OK"); cmd(&u,"RING OFF","ERR DISPLAY");
    cmd(&u,"OLED ON","OK"); cmd(&u,"LIGHT AUTO","OK");
    cmd(&u,"LIGHT 00000000000000000000000099","ERR RANGE");
    cmd(&u,"LIGHT 5 EXTRA WORD","ERR ARGS"); cmd(&u,"PAGE ALL","ERR PAGE");
    cmd(&u,"START PLEASE","ERR ARGS"); cmd(&u,"RAW 0x50","ERR ARGS");
    cmd(&u,"LOG ON\tEXTRA","ERR ARGS"); cmd(&u,"INTERVAL -1","ERR RANGE");
    TEST(o->log_minutes == 30 && !o->brightness && o->log_enabled);
    send(&u,"LIGHT "); console_byte(&u.c,&u.o,&u.j,0xff); cmd(&u,"4","ERR LINE");
    for (unsigned i = 0; i < 85; ++i) send(&u,"X");
    cmd(&u,"LIGHT 2","ERR LINE"); TEST(o->brightness==0);
    cmd(&u,"LiGhT\t4","OK"); TEST(o->brightness==4);
    o->edit = SET_HOUR; cmd(&u,"LIGHT 5","ERR BUSY"); TEST(o->brightness==4);
    PASS("nine pages / output fallback / UART grammar / corrupted lines / time / timer / night cap");
}

static void boot(Unit *u, uint32_t tick) {
    reset(u,tick);
    day(u);
    service(u,620,false);
    TEST(u->o.memory == MEM_READY && !journal_busy(&u->j,&u->o));
}

static void seal(uint8_t *p, uint32_t seq) {
    for (unsigned i = 0; i < 4; ++i) p[4+i] = (uint8_t)(seq >> (8*i));
    unsigned crc = 0xffff;
    for (unsigned i = 0; i < 36; ++i) {
        for (unsigned mask = 128; mask; mask >>= 1) {
            bool feedback = !!(crc & 32768) != !!(p[i] & mask);
            crc = ((crc << 1) & 65535u) ^ (feedback ? 0x1021u : 0);
        }
    }
    p[36] = (uint8_t)crc; p[37] = (uint8_t)(crc>>8);
}

static uint8_t snapshot[32768];

static void test_config(void) {
    hardware();
    Unit u;
    boot(&u,UINT32_MAX-10);
    TEST(!hw.writes && !u.j.have_config);
    cmd(&u,"LIGHT 3","OK"); service(&u,2499,false);
    TEST(!hw.writes);
    service(&u,50,false);
    TEST(hw.writes == 3 && !u.o.dirty && u.j.config_seq == 1);
    cmd(&u,"LIGHT 2","OK"); service(&u,4000,false);
    TEST(hw.writes == 3 && u.o.dirty);
    cmd(&u,"LIGHT 3","OK"); advance(&u,30000); service(&u,100,false);
    TEST(!u.o.dirty && hw.writes == 3); /* returned to stored values */
    cmd(&u,"UNIT F","OK"); cmd(&u,"TIMER 45 9","OK"); cmd(&u,"TAP ON","OK");
    cmd(&u,"LEARN MODE","OK"); ir_receive(&u.o,0x00ff45ba);
    pose(&u,400,0,966,259); cmd(&u,"ZERO","OK");
    cmd(&u,"RING OFF","OK"); cmd(&u,"INTERVAL 30","OK");
    for (unsigned i = 1; i < CONFIG_PAGES; ++i) {
        u.o.brightness = (uint8_t)((i%5)+1);
        orbit_changed(&u.o,SET_LIGHT);
        advance(&u,31000); service(&u,60,false);
        TEST(!u.o.dirty && u.j.config_seq == i+1 && u.j.config_head == i);
    }
    TEST(hw.writes == 3*CONFIG_PAGES);
    memcpy(snapshot,hw.ee,sizeof snapshot);
    boot(&u,0);
    TEST(u.o.brightness == 1 && u.o.fahrenheit && u.o.focus == 45 && u.o.rest == 9);
    TEST(u.o.log_minutes == 30 && u.o.zero_set && u.o.zero_pitch == 150 && u.o.ring_off);
    TEST(u.o.tap_enabled && u.o.ir_map[0] == 0x00ff45ba && u.o.remaining_ms == 45u*60000u);
    reset(&u,0); day(&u); cmd(&u,"LIGHT 4","OK"); service(&u,620,false);
    TEST(u.o.brightness == 4 && u.o.log_minutes == 30 && u.o.dirty == SET_LIGHT);
    for (unsigned cut = 0; cut <= 42; ++cut) {
        memcpy(hw.ee,snapshot,sizeof snapshot);
        boot(&u,UINT32_MAX-3200);
        cmd(&u,"LIGHT 5","OK"); advance(&u,2500);
        hw.cut = true; hw.bytes_left = cut;
        service(&u,50,false);
        TEST(!hw.devices[EE] && u.o.memory == MEM_ERROR);
        hw.cut = false; hw.devices[EE] = true;
        boot(&u,0);
        TEST(u.o.brightness == (cut == 42 ? 5 : 1));
        TEST(u.o.log_minutes == 30 && u.o.zero_pitch == 150 && u.o.ir_map[0] == 0x00ff45ba);
        TEST(u.j.config_seq == (cut == 42 ? 17u : 16u));
    }
    memcpy(hw.ee,snapshot,sizeof snapshot);
    hw.ee[15*64+12] |= 24; /* valid CRC but forbidden old flags: both displays off */
    seal(hw.ee+15*64,16);
    boot(&u,0);
    TEST(u.j.config_seq == 15 && u.o.brightness == 5);
    hw.ee[14*64+3] = 2; seal(hw.ee+14*64,15);
    boot(&u,0);
    TEST(u.j.config_seq == 14);
    hw.wp = true; cmd(&u,"LIGHT 5","OK"); advance(&u,2600); service(&u,60,false);
    TEST(u.o.memory == MEM_ERROR && u.o.dirty && hw.devices[EE]);
    hw.wp = false; advance(&u,32000); service(&u,800,false);
    TEST(!u.o.dirty && u.o.memory == MEM_READY);
    hw.devices[EE] = false;
    advance(&u,11000); service(&u,2,false);
    TEST(u.o.memory == MEM_LOST);
    cmd(&u,"CSV","ERR BUSY");
    hw.devices[EE] = true;
    advance(&u,5100); service(&u,620,false);
    TEST(u.o.memory == MEM_READY);
    PASS("EEPROM config: 16 pages / 43 byte cuts / 2.5 s debounce / 30 s wear guard / WP / hot reconnect");
}

static void sample(Unit *u) {
    unsigned before = hw.writes;
    advance(u,60000);
    service(u,48,false);
    /* A pending settings update can share the same scheduler window as
       a due sample. The two independent 3-write transactions serialize. */
    if (journal_busy(&u->j,&u->o)) {
        TEST(u->j.phase != 0 && u->o.memory == MEM_READY && !u->j.writing_config);
        service(u,24,false);
        TEST(hw.writes == before+6);
    }
    TEST(!journal_busy(&u->j,&u->o));
}

static void test_logging(void) {
    Unit u;
    hardware();
    boot(&u,200);
    u.o.ticks_per_s = 1015;
    u.o.runtime_ms = UINT32_MAX-200;
    u.o.sht_ok = true;
    u.o.log_minutes = 1;
    service(&u,1,false);
    cmd(&u,"TIME 13:10:11","OK PENDING"); orbit_saved(&u.o,true);
    advance(&u,60800); service(&u,40,false);
    TEST(!u.o.log_count);
    service(&u,120,false); TEST(u.o.log_count==1);
    hardware();
    boot(&u,0);
    cmd(&u,"CSV","seq,date,time,rtc,"); service(&u,2,false);
    TEST(strstr(hw.output,"\r\nEND 0\r\n"));
    cmd(&u,"INTERVAL 1","OK"); service(&u,2600,false);
    sample(&u); TEST(!u.o.log_count && u.j.config_seq==1); /* no SHT */
    orbit_sample_rtc(&u.o,RTC_UNSET,0); u.o.adc_seen=false;
    u.o.temp_centi = -234; u.o.humidity_centi = 5123; u.o.sht_ok = true;
    service(&u,50,false);
    TEST(u.o.log_count == 1);
    cmd(&u,"CSV 1","seq,date,time,rtc,"); service(&u,4,false);
    TEST(strstr(hw.output,"\r\n1,,,UNSET,-2.34,51.23,,,,,\r\nEND 1\r\n"));
    day(&u); u.o.temp_centi=2500; u.o.humidity_centi=5650; u.o.pressure_pa=100653;
    u.o.bmp_ok = u.o.lis_ok = true;
    u.o.x_mg=-10; u.o.y_mg=966; u.o.z_mg=259;
    sample(&u); TEST(u.o.log_count == 2);
    cmd(&u,"CSV 1","seq,date,time,rtc,"); service(&u,4,false);
    TEST(strstr(hw.output,"2,2024-02-29,10:10:36,OK,25.00,56.50,100653,-10,966,259,3400\r\nEND 1"));
    cmd(&u,"LOG OFF","OK"); sample(&u); TEST(u.o.log_count == 2);
    cmd(&u,"LOG ON","OK"); service(&u,3200,false);
    TEST(u.o.log_count == 2);
    for (unsigned i = 3; i <= 500; ++i) {
        u.o.pressure_pa = i & 1 ? 125000 : 30000;
        sample(&u);
        TEST(u.j.log_seq == i && u.o.log_count == (i > LOG_CAPACITY ? LOG_CAPACITY : i));
    }
    TEST(u.j.log_head == 3);
    memcpy(snapshot,hw.ee,sizeof snapshot);
    boot(&u,UINT32_MAX-1000);
    TEST(u.o.log_count == LOG_CAPACITY && u.j.log_head == 3 && u.j.log_seq == 500);
    Reading sample_read;
    TEST(journal_read(&u.j,3,&sample_read) && sample_read.pressure_pa==30000);
    TEST(journal_read(&u.j,2,&sample_read) && sample_read.pressure_pa==125000);
    cmd(&u,"CSV 0","ERR RANGE"); cmd(&u,"CSV 497","ERR RANGE");
    cmd(&u,"CSV 2","seq,date,time,rtc,"); hw.no_tx=true; service(&u,2,false);
    TEST(u.j.exporting && u.c.left==2 && !u.c.sent);
    hw.no_tx=false; service(&u,4,false);
    TEST(strstr(hw.output,"\r\n499,") && strstr(hw.output,"\r\n500,") && strstr(hw.output,"\r\nEND 2\r\n"));
    cmd(&u,"CSV","seq,date,time,rtc,"); service(&u,10,false); cmd(&u,"LOG OFF","ERR EXPORT");
    cmd(&u,"CANCEL","OK CANCEL"); TEST(!u.j.exporting && u.o.log_enabled);
    cmd(&u,"CSV","seq,date,time,rtc,"); service(&u,600,false);
    TEST(!u.j.exporting && u.c.sent == LOG_CAPACITY && strstr(hw.output,"\r\nEND 496\r\n"));
    char *line = strchr(hw.output,'\n')+1;
    for (unsigned i = 5; i <= 500; ++i) {
        TEST(strtoul(line,NULL,10) == i);
        unsigned commas = 0;
        while (*line && *line!='\n') if (*line++==',') ++commas;
        TEST(*line == '\n' && commas == 10);
        ++line;
    }
    TEST(!strcmp(line,"END 496\r\n"));
    for (unsigned cut = 0; cut <= 42; ++cut) {
        memcpy(hw.ee,snapshot,sizeof snapshot);
        boot(&u,UINT32_MAX-5000);
        u.o.temp_centi=2310; u.o.humidity_centi=4100; u.o.sht_ok=true;
        hw.cut = true; hw.bytes_left = cut;
        advance(&u,60000); service(&u,50,false);
        TEST(!hw.devices[EE] && u.o.memory==MEM_ERROR);
        hw.cut = false; hw.devices[EE] = true;
        boot(&u,0);
        TEST(u.j.log_seq == (cut==42 ? 501u : 500u));
        TEST(u.o.log_count == (cut==0 || cut==42 ? 496 : 495));
        TEST(u.o.log_minutes == 1 && u.o.log_enabled);
    }
    cmd(&u,"CSV 1","seq,date,time,rtc,");
    hw.ee[64*(CONFIG_PAGES+4)+18] ^= 1;
    service(&u,4,false);
    TEST(strstr(hw.output,"ERR EEPROM") && !u.j.exporting && u.o.memory == MEM_ERROR);
    boot(&u,0);
    TEST(u.j.log_seq==500 && u.o.log_count==495);
    uint8_t *logs = hw.ee + 64*CONFIG_PAGES;
    memset(logs,0xff,64*LOG_CAPACITY);
    for (unsigned i=0; i<4; ++i) {
        uint8_t *r = logs+64*i;
        memcpy(r,snapshot+64*CONFIG_PAGES,RECORD_BYTES);
        if (i==3) r[8] |= 0x80;
        seal(r,UINT32_MAX - 1u + i);
    }
    boot(&u,0);
    TEST(u.o.log_count == 3 && u.j.log_head == 2 && u.j.log_seq == 0);
    cmd(&u,"CSV","seq,date,time,rtc,"); service(&u,5,false);
    TEST(strstr(hw.output,"\r\n4294967294,") && strstr(hw.output,"\r\n4294967295,") &&
         strstr(hw.output,"\r\n0,") && strstr(hw.output,"\r\nEND 3\r\n"));
    PASS("journal: 500 samples / 496 rows / 43 byte cuts on full ring / CRC / sequence wrap / CSV order");
}

static void test_media(void) {
    Unit u;
    hardware();
    memcpy(hw.ee,snapshot,sizeof snapshot);
    /* One committed page suffers a CRC fault, another is from a future
       format. A third was interrupted during a body write. */
    uint8_t *logs = hw.ee + 64*CONFIG_PAGES;
    logs[64*4+20] ^= 1;
    logs[64*5+3] = 2;
    seal(logs+64*5,6);
    logs[64*6+38] = logs[64*6+39] = 0;
    uint8_t preserve[128];
    memcpy(preserve,logs+64*4,sizeof preserve);
    boot(&u,0);
    TEST(u.o.quarantined == 2 && u.o.log_capacity == 494 && u.o.log_count == 493);
    u.o.sht_ok = true; sample(&u);
    TEST(u.j.log_head == 6 && u.o.log_count == 494);
    TEST(!memcmp(preserve,logs+64*4,sizeof preserve));

    /* A read error after boot must stop the write BEFORE invalidation. */
    logs[64*7+2] ^= 1;
    unsigned n = hw.writes;
    advance(&u,60000); service(&u,2,false);
    TEST(u.o.memory==MEM_ERROR && hw.writes == n);
    advance(&u,5001); service(&u,620,false);
    TEST(u.o.memory == MEM_READY && u.o.quarantined==3);
    TEST(hw.writes == n);

    /* Keep a valid sample readable on an otherwise foreign device. */
    memset(hw.ee,0,sizeof hw.ee);
    memcpy(logs,snapshot+64*CONFIG_PAGES,RECORD_BYTES);
    reset(&u,10); day(&u); service(&u,620,false);
    TEST(u.o.memory == MEM_HOLD && u.o.quarantined==511 && u.o.log_capacity==1);
    cmd(&u,"CSV","seq,date"); service(&u,4,false);
    TEST(strstr(hw.output,"\r\nEND 1\r\n"));
    cmd(&u,"LIGHT 5","OK"); u.o.sht_ok=true;
    advance(&u,3600000u); service(&u,100,false);
    TEST(hw.writes==n && u.o.memory==MEM_HOLD);

    /* Abort a partial startup scan with dirty settings. No automatic writes
       until every page has been read on an uninterrupted retry. */
    memcpy(hw.ee,snapshot,sizeof snapshot);
    reset(&u,UINT32_MAX-5); day(&u);
    service(&u,200,false); cmd(&u,"LIGHT 2","OK");
    hw.devices[EE]=false;
    advance(&u,31000); service(&u,100,false);
    TEST(hw.writes == n && u.o.memory==MEM_LOST);
    hw.devices[EE]=true;
    advance(&u,5100); service(&u,511,false);
    TEST(hw.writes == n && u.o.memory==MEM_SCAN);
    service(&u,100,false);
    TEST(hw.writes == n+3 && u.o.memory==MEM_READY && u.o.log_count==496);
    PASS("media: bad CRC / old flags / future schema / preflight / read-only CSV / interrupted scan");
}

void test_pro(void) {
    test_calendar(); test_sensors(); test_pressure_failures(); test_orientation(); test_ir(); test_controls();
    test_config(); test_logging(); test_media();
    printf("PASS PRO checks=%lu\n",checks);
}

/* Legacy peripheral regression runs without optional LAB hardware.
   tests/test_lab.c separately exercises the populated Rev.C board. */
bool board_scope_begin(uint16_t *p, unsigned rate) { (void)p; (void)rate; return false; }
unsigned board_scope_poll(void) { return 2; }
void board_pwm(unsigned hz,unsigned duty) { (void)hz; (void)duty; }
bool board_pair(uint16_t *a,uint16_t *b) { (void)a; (void)b; return false; }
bool board_flash(uint8_t op, uint32_t addr, const uint8_t *s, uint8_t *p, size_t n) {
    (void)op; (void)addr; (void)s; (void)p; (void)n;
    return false;
}
