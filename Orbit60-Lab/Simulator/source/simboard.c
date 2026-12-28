/* ORBIT / 60 LAB Rev.C browser board. Build against the matching Firmware/src.
 * Every peripheral below is a deterministic in-memory substitute. No host I/O.
 * The same firmware code handles actions, clocks, UI, display, EEPROM and UART.
 */
#include "board.h"
#include "lab.h"
#include "outputs.h"
#ifdef __wasm__
# define API(name) __attribute__((export_name(#name)))
#else
# define API(name)
#endif
void *memset(void *ptr, int value, size_t n) {
    volatile uint8_t *d = ptr;
    while (n--) *d++ = (uint8_t)value;
    return ptr;
}
void *memcpy(void *ptr, const void *src, size_t n) {
    volatile uint8_t *d = ptr;
    const uint8_t *s = src;
    while (n--) *d++ = *s++;
    return ptr;
}

static Orbit o;
static Outputs out;
static Sensors sensors;
static Console uart;
static Journal journal;
static uint8_t eeprom[32768], screen[OLED_BYTES];
static char outbound[98304];
static unsigned nout;
static uint32_t adc_value, next_adc, next_xyz, sent_at, hit_at, buzz_at;
static uint32_t buzz_seq, saved_seq, hits, total_alarms;
static int16_t ax, ay, az;
static uint8_t held;
static bool busy, buzzing, lost_rtc, missing_lis;
static Rgb latched[LED_COUNT], pending[LED_COUNT];

static uint8_t env_bytes[9];
#include "capture.inc"
#include "labboard.inc"

/* One AT24C256C, 512 × 64 bytes. EEPROM survives emulated restarts until
 * the page is closed or the user explicitly starts a blank session. */
bool aux_transfer(uint8_t addr, const uint8_t *tx, size_t len, uint8_t *rx, size_t n) {
    if (probe.active) return probe_io(addr,tx,len,rx,n);
    if (addr==0x40) return meter_io(tx,len,rx,n);
    if (addr!=0x50 || len<2 || !tx || (n && !rx)) return false;
    unsigned offset = (unsigned)tx[0]*256u + tx[1];
    if (offset>=sizeof(eeprom) || n>sizeof(eeprom)-offset) return false;
    if (len>2 && (n || len-2>64-(offset&63))) return false;
    for (size_t i=2; i<len; ++i) eeprom[offset+i-2]=tx[i];
    for (size_t i=0; i<n; ++i) rx[i]=eeprom[offset+i];
    return true;
}
bool console_send(const char *s, size_t n) {
    if (n>sizeof(outbound)-nout) return false;
    memcpy(outbound+nout,s,n);
    nout+=(unsigned)n;
    return true;
}
uint32_t board_now(void) { return o.tick_at; }
bool board_led_clock_ok(void) { return true; }
void board_buzzer(bool on) {
    if (on && !buzzing) { ++buzz_seq; buzz_at=board_now(); }
    buzzing=on;
}
void board_led_abort(void) { busy=false; }
bool board_led_submit(const uint16_t *pulses) {
    if (busy) return false;
    /* Render the actual encoded GRB words, including firmware black-frame guards. */
    for (unsigned i=0; i<LED_COUNT; ++i) {
        uint8_t channels[3]={0};
        for (unsigned j=0; j<24; ++j)
            channels[j/8]=(uint8_t)(channels[j/8]*2u+(pulses[24*i+j]==ONE_TICKS));
        pending[i]=(Rgb){channels[1],channels[0],channels[2]};
    }
    busy=true;
    sent_at=board_now();
    return true;
}
LedStatus board_led_poll(void) {
    if (!busy) return LED_IDLE;
    if (elapsed(o.tick_at,sent_at)<3) return LED_PENDING;
    busy=false;
    memcpy(latched,pending,sizeof(latched));
    return LED_DONE;
}
static void saved(void) {
    if (o.save_now) {
        orbit_saved(&o,!lost_rtc);
        ++saved_seq;
    }
}
static void sample_pose(void) {
    next_xyz=o.tick_at+20u;
    if (missing_lis) { sensors_no_xyz(&sensors,&o); return; }
    int16_t z=az;
    if (hits && due(o.tick_at,hit_at)) {
        z=(int16_t)(z>=0?1900:-1900);
        --hits;
        hit_at=o.tick_at+280u;
    }
    sensors_xyz(&sensors,&o,ax,ay,z);
}
static void service(void) {
    saved();
    lab_inputs(&sense,&o);
    if (o.lab.scope!=WAVE_BUSY && due(o.tick_at,next_adc)) {
        orbit_ambient(&o,(uint16_t)adc_value);
        next_adc=o.tick_at+50u;
    }
    if (due(o.tick_at,next_xyz)) sample_pose();
    outputs_service(&out,&o);
    bool used=lab_meter(&sense,&o);
    if (!used && !archive_programming(&archive)) used=journal_service(&journal,&o);
    if (!journal_programming(&journal)) archive_service(&archive,&o);
    if (!used && nout+512u<=sizeof(outbound)) (void)console_service(&uart,&o,&journal);
}
API(reset) void sim_reset(unsigned blank, unsigned power_on) {
    if (blank) memset(eeprom,0xff,sizeof(eeprom));
    orbit_init(&o,0);
    bench_reset(!!blank);
    o.starting=!!power_on;
    o.oled_present=true;
    memset(&out,0,sizeof(out));
    memset(&journal,0,sizeof(journal));
    memset(&sensors,0,sizeof(sensors));
    memset(&uart,0,sizeof(uart));
    memset(latched,0,sizeof(latched));
    memset(screen,0,sizeof(screen));
    busy=buzzing=lost_rtc=missing_lis=false;
    nout=held=next_xyz=next_adc=hits=0;
    saved_seq=total_alarms=buzz_seq=buzz_at=0;
    outputs_init(&out,0);
}
API(rtc) void sim_rtc(unsigned year, unsigned month, unsigned day, unsigned sec, unsigned ms, unsigned status) {
    if (status>RTC_SOFT || sec>=86400 || ms>=1000) return;
    Date d={(uint16_t)year,(uint8_t)month,(uint8_t)day};
    o.have_rtc_sample=false;
    o.edge_count=0;
    o.ticks_per_s=1000;
    o.scale_remainder=0;
    lost_rtc=status==RTC_LOST || status==RTC_SOFT;
    o.rtc=RTC_VALID;
    o.date=valid_date(d)?d:(Date){0};
    if (status==RTC_LOST || status==RTC_UNSET) {
        o.time_known=false;
        o.date=(Date){0};
        orbit_sample_rtc(&o,(RtcState)status,0);
    } else {
        orbit_sample_rtc(&o,RTC_VALID,sec);
        if (status==RTC_SOFT) o.rtc=RTC_SOFT;
        o.sub_ms=(uint16_t)ms;
    }
}
/* Synthetic I2C payloads, not a bus emulator. Encode the sliders and then let the
   production decoders accept or reject the same bytes the user can inspect.
   SHT40 uses big-endian words with one CRC per word. BMP581 uses Q18.6 LE. */
static void sht_encode(uint8_t *dst, unsigned n, unsigned span) {
    unsigned sample=(n*65535u+span/2u)/span;
    dst[0]=(uint8_t)(sample>>8);
    dst[1]=(uint8_t)sample;
    unsigned crc=0xff;
    for (int k=15;k>=0;--k) {
        unsigned feedback=((crc>>7)^(sample>>k))&1u;
        crc=((crc<<1)&0xffu)^(feedback?0x31u:0u);
    }
    dst[2]=(uint8_t)crc;
}
API(payload) uint8_t *sim_payload(void) { return env_bytes; }
API(decode) void sim_decode(unsigned flags) {
    o.sht_ok=false;
    o.bmp_ok=false;
    if (flags&1u) (void)sensors_sht(&o,env_bytes);
    if (flags&2u) (void)sensors_bmp(&o,env_bytes+6);
}
API(air) void sim_air(int temp_centi, unsigned rh_centi, unsigned press_pa, unsigned flags) {
    memset(env_bytes,0xff,sizeof(env_bytes));
    if ((flags&1u) && temp_centi>=-4000 && temp_centi<=12500 && rh_centi<=10000u) {
        sht_encode(env_bytes,(unsigned)(temp_centi+4500),17500u);
        sht_encode(env_bytes+3,rh_centi+600u,12500u);
        if (flags&4u) env_bytes[2]^=1u; /* Deliberate SHT CRC error. */
    }
    if ((flags&2u) && press_pa<262144u && !(flags&8u)) {
        uint32_t raw=press_pa*64u;
        for (unsigned k=0;k<3;k++) env_bytes[6+k]=(uint8_t)(raw>>(k*8));
    }
    sim_decode(flags);
}
API(light) void sim_light(unsigned sample) {
    adc_value=sample>4095?4095:sample;
    if (!o.adc_seen) { orbit_ambient(&o,(uint16_t)adc_value); next_adc=o.tick_at+50u; }
}
API(pose) void sim_pose(int x, int y, int z, unsigned available) {
    ax=(int16_t)x; ay=(int16_t)y; az=(int16_t)z;
    missing_lis=!available;
    sample_pose();
}
API(knock) void sim_knock(void) {
    if (!missing_lis && !hits) { hits=2; hit_at=o.tick_at+20u; }
}
API(elapse) void sim_elapse(unsigned delta, unsigned speed) {
    if (speed!=60 && speed!=300) speed=1;
    /* Replay real button and LED timing at 1 ms. Coalesce only the middle of
       long time jumps. The wall clock never adopts the countdown speed. */
    while (delta) {
        uint32_t dt=1;
        if (delta>1600u && !held && !hits && !o.chime && !o.starting &&
              o.memory!=MEM_SCAN && !journal_busy(&journal,&o) && !journal.exporting &&
              o.lab.scope!=WAVE_BUSY && !o.lab.streaming && o.lab.media!=NOR_SCAN &&
              !archive_programming(&archive)) {
            dt=50u;
            if (due(o.tick_at,sense.due)) dt=1;
            else if (sense.due-o.tick_at<dt) dt=sense.due-o.tick_at;
            if (o.lab.recording && archive.scheduled) {
                unsigned age=elapsed(o.runtime_ms,archive.sent_at),period=o.lab.interval*1000u;
                if (age>=period) dt=1;
                else if (period-age<dt) dt=period-age;
            }
            /* Do not round each sample deadline to the next coalesced step.
               Such a shift would accumulate over a long in-page log advance. */
            if (o.memory==MEM_READY && o.log_enabled && o.sht_ok) {
                uint32_t period=60000u*o.log_minutes;
                uint32_t age=elapsed(o.runtime_ms,journal.logged_at);
                if (age>=period) dt=1u;
                else if (dt>period-age) dt=period-age;
            }
            if (o.run==RUNNING && o.remaining_ms<=dt*speed) dt=1u;
        }
        if (o.run==RUNNING && speed>1) {
            uint32_t extra=(speed-1u)*dt;
            o.remaining_ms=extra>=o.remaining_ms?1u:o.remaining_ms-extra;
        }
        bool counting=o.run==RUNNING;
        orbit_tick(&o,o.tick_at+dt);
        if (counting && o.run==READY) ++total_alarms;
        orbit_keys(&o,held);
        service();
        delta-=dt;
    }
}
API(keys) void sim_keys(unsigned keys, unsigned cancel) {
    /* Browser pointer/key events arrive as stable edges: skip contact bounce.
       Hold / repeat / multi-key handling is the original orbit_keys(). */
    uint8_t raw=(uint8_t)keys&7u;
    if (held==raw) return;
    held=raw;
    if (cancel) o.keys.blocked=true;
    orbit_keys(&o,held);
    o.keys.sample_at=o.tick_at-25u;
    orbit_keys(&o,held);
    service();
}
API(act) void sim_act(unsigned e) {
    if (e>=MODE_TAP && e<=PLUS && !held) orbit_event(&o,(Event)e);
    service();
}
API(visit) void sim_visit(unsigned page) {
    if (page>=PAGE_COUNT || o.edit || held) return;
    for (int i=0; i<PAGE_COUNT && o.page!=page; ++i) orbit_event(&o,MODE_TAP);
    service();
}
API(ir) void sim_ir(uint32_t code) {
    /* Ideal NEC leading mark, space, then four least-significant-bit-first bytes.
       Both the firmware edge decoder and its stale/repeat guard are exercised. */
    Infrared remote={0};
    (void)ir_edge(&remote,true,9000);
    (void)ir_edge(&remote,false,4500);
    for (unsigned byte=0; byte<4; ++byte) {
        for (unsigned bit=0;bit<8;++bit) {
            unsigned shift=24u-byte*8u+bit;
            (void)ir_edge(&remote,true,560);
            (void)ir_edge(&remote,false,(code & (UINT32_C(1)<<shift))?1690:560);
        }
    }
    uint32_t decoded=ir_edge(&remote,true,560);
    if (decoded) ir_receive(&o,decoded);
    service();
}
API(writeByte) void sim_write(unsigned b) {
    if (nout+512u<=sizeof(outbound)) console_byte(&uart,&o,&journal,(uint8_t)b);
    saved();
}
API(service) void sim_service(void) { service(); }
API(readPtr) const char *sim_read_ptr(void) { return outbound; }
API(readSize) unsigned sim_read_size(void) { unsigned n=nout; nout=0; return n; }
API(leds) const Rgb *sim_leds(void) { return latched; }
API(oled) const uint8_t *sim_oled(void) {
    orbit_draw(&o,screen);
    return screen;
}
API(record) const int32_t *sim_record(unsigned slot) {
    static int32_t v[16];
    Reading r;
    if (slot>=LOG_CAPACITY || !journal_read(&journal,(uint16_t)slot,&r)) return 0;
    v[0]=(int32_t)r.seq;
    v[1]=r.have_time?(int32_t)r.wall:-1;
    v[2]=r.date.year; v[3]=r.date.month; v[4]=r.date.day;
    v[5]=r.temp_centi; v[6]=r.humidity_centi;
    v[7]=r.have_pressure?(int32_t)r.pressure_pa:-1;
    v[8]=r.have_xyz; v[9]=r.x_mg; v[10]=r.y_mg; v[11]=r.z_mg;
    v[12]=r.have_adc?r.adc:-1; v[13]=r.rtc;
    return v;
}
#define VIEW(X) \
    X(stamp,o.tick_at) X(wall,o.wall) X(sub,o.sub_ms) X(year,o.date.year) X(month,o.date.month) X(day,o.date.day) \
    X(rtcId,o.rtc) X(known,o.time_known) X(night,orbit_night(&o)) X(boot,o.starting) \
    X(page,o.page) X(editId,o.edit) X(runId,o.run) X(a,o.draft_a) X(b,o.draft_b) \
    X(focus,o.focus) X(rest,o.rest) X(onBreak,o.on_break) X(remaining,o.remaining_ms) X(total,orbit_duration(&o)) \
    X(brightness,o.brightness) X(autoLevel,o.auto_level) X(level,orbit_level(&o)) X(adc,o.adc) \
    X(temp,o.temp_centi) X(hum,o.humidity_centi) X(press,o.pressure_pa) X(sht,o.sht_ok) X(bmp,o.bmp_ok) X(lis,o.lis_ok) \
    X(airView,o.air_view) X(fahrenheit,o.fahrenheit) X(x,o.x_mg) X(y,o.y_mg) X(z,o.z_mg) \
    X(roll,orbit_roll(&o)) X(pitch,orbit_pitch(&o)) X(zeroRoll,o.zero_roll) X(zeroPitch,o.zero_pitch) \
    X(zeroSet,o.zero_set) X(stable,o.stable) X(levelOk,o.level_ok) X(tapping,o.tap_enabled) \
    X(memory,o.memory) X(count,o.log_count) X(logEnabled,o.log_enabled) X(interval,o.log_minutes) \
    X(head,journal.log_head) X(logSeq,journal.log_seq) X(loggedAt,journal.logged_at) X(configSeq,journal.config_seq) \
    X(writing,journal_busy(&journal,&o)) X(exporting,journal.exporting||o.lab.streaming) X(dirty,o.dirty) \
    X(ring,orbit_show_ring(&o)) X(oled,orbit_show_oled(&o)) X(learning,o.learning) X(learnAt,o.learn_at) \
    X(ir0,o.ir_map[0]) X(ir1,o.ir_map[1]) X(ir2,o.ir_map[2]) X(ir3,o.ir_map[3]) X(irLast,o.ir_last) X(irAt,o.ir_at) \
    X(chime,o.chime) X(buzz,buzzing) X(buzzAt,buzz_at) X(buzzSeq,buzz_seq) X(saved,saved_seq) X(alarms,total_alarms) \
    X(keys,held) X(hit,hits) X(phase,out.phase) X(lock,sensors.locked) X(lastLock,sensors.lock_at) \
    X(runtime,o.runtime_ms) X(skipPages,o.quarantined) X(capacity,o.log_capacity) X(feedback,o.feedback) \
    X(ina,o.lab.meter) X(busMv,o.lab.mv) X(microamps,(int32_t)o.lab.shunt*25) X(mw,o.lab.mw) \
    X(net,o.lab.energy) X(limited,o.lab.capped) X(readyPair,o.lab.have_pair) X(mvA,o.lab.a_mv) X(mvB,o.lab.b_mv) \
    X(pwmHz,o.lab.hz) X(duty,o.lab.duty) X(scope,o.lab.scope) X(groupRate,o.lab.rate) X(burst,bench.count) \
    X(nor,o.lab.media) X(store,o.lab.recording) X(every,o.lab.interval) X(totalRows,o.lab.count) \
    X(latest,o.lab.last) X(dropped,o.lab.dropped) X(bad,o.lab.bad) X(scanning,archive.scan) \
    X(nvBusy,archive_programming(&archive)) X(nvAt,archive.sent_at) X(sent,uart.delivered) X(loop,bench.loop)
#define KEY(name,expr) #name " "
API(fields) const char *sim_fields(void) { return VIEW(KEY); }
#undef KEY
#define GET(name,expr) *p++=(int32_t)(expr);
API(values) const int32_t *sim_values(void) {
    static int32_t state[128];
    int32_t *p=state;
    VIEW(GET)
    return state;
}
#undef GET
