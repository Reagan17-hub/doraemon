/* Native, deterministic, no live peripherals. Emulates a 16 MiB NOR with
   1->0 programming and destructive sector erases. Every protocol line comes
   from src/console.c, and every record from src/archive.c. */
#include "lab.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned long checks;
#define CHECK(x) do { ++checks; if (!(x)) { fprintf(stderr, \
    "LAB failure line %d: %s\n",__LINE__,#x); exit(2); } } while (0)

enum { VOLUME=1<<24, BYTES=4096, CELL=64 };
static uint8_t chips[VOLUME];
static Orbit o;
static Archive ar;
static LabSense m;
static Journal ee;
static Console term;
static char reply[30000];
static size_t length;
static FILE *trace;
static unsigned serial_rows, raw_rows, phase_events;
static struct {
    unsigned id, pp, erased, reads, cut, op_cut, busy, status, fault, sr2;
    bool enabled, stuck, protect, bad, absent, te, adc_off;
    uint32_t due;
    int16_t raw;
    uint16_t bus, maker, die, a, b;
    unsigned ina, write, hz, duty, captures;
} h;

bool board_flash(uint8_t op,uint32_t addr,const uint8_t *tx,uint8_t *rx,size_t n) {
    CHECK(addr+n<=VOLUME && n<=256);
    if (h.absent || h.fault==op) return false;
    if (op==5) {
        CHECK(n==1 && rx);
        *rx=(uint8_t)(h.status | (h.busy || h.stuck) | (h.enabled?2:0));
        if (h.busy) --h.busy;
        return true;
    }
    CHECK(!h.busy);
    switch (op) {
    case 0x9f:
        CHECK(n==3 && rx);
        rx[0]=(uint8_t)(h.id>>16); rx[1]=(uint8_t)(h.id>>8); rx[2]=(uint8_t)h.id;
        return true;
    case 0x35:
        CHECK(n==1 && rx); *rx=(uint8_t)h.sr2; return true;
    case 6:
        CHECK(!n && !rx && !tx && !h.enabled);
        h.enabled=!h.protect;
        return true;
    case 4:
        h.enabled=false; return true;
    case 3:
        CHECK(rx && !tx);
        memcpy(rx,chips+addr,n);
        ++h.reads;
        return true;
    case 2:
        CHECK(h.enabled && tx && n==64 && !(addr&63u));
        ++h.pp;
        for (unsigned i=0;i<n;++i) {
            CHECK(chips[addr+i]==0xff);
            if (h.op_cut!=2 || i<h.cut) chips[addr+i]&=tx[i];
        }
        if (h.bad) chips[addr+53]^=1;
        h.enabled=false;
        h.busy=2;
        return true;
    case 0x20:
        CHECK(h.enabled && !(addr&4095u) && !n && !rx && !tx);
        ++h.erased;
        memset(chips+addr,255,h.op_cut==0x20 ? h.cut : BYTES);
        h.enabled=false;
        h.busy=24;
        return true;
    default:
        CHECK(0); return false;
    }
}

bool aux_transfer(uint8_t address,const uint8_t *tx,size_t len,uint8_t *rx,size_t n) {
    CHECK(address==0x40 && tx);
    if (h.absent) return false;
    if (!n) {
        CHECK(len==3 && !tx[0] && tx[1]==0x43 && tx[2]==0x23);
        h.due=o.tick_at+9u;
        ++h.write;
        return true;
    }
    CHECK(rx && n==2 && len==1);
    uint16_t v=0;
    switch (*tx) {
    case 0xfe: v=h.maker; break;
    case 0xff: v=h.die; break;
    case 6: v=!h.stuck && due(o.tick_at,h.due) ? 8 : 0; break;
    case 1: v=(uint16_t)h.raw; break;
    case 2: v=h.bus; ++h.ina; break;
    default: CHECK(0);
    }
    rx[0]=(uint8_t)(v>>8);
    rx[1]=(uint8_t)v;
    return true;
}
bool board_pair(uint16_t *a,uint16_t *b) {
    CHECK(!m.running);
    *a=h.a;
    *b=h.b;
    return !h.adc_off;
}
void board_pwm(unsigned hz,unsigned duty) {
    CHECK(hz<=20000 && duty<=100);
    h.hz=hz;
    h.duty=duty;
}
bool board_scope_begin(uint16_t *p,unsigned rate) {
    CHECK(p==o.lab.wave && rate==o.lab.rate && lab_rate(rate));
    ++h.captures;
    h.due=o.tick_at+(128000u+rate-1)/rate;
    if (h.adc_off) return false;
    for (unsigned i=0;i<LAB_SAMPLES;++i) {
        p[2*i]=(uint16_t)(i%16u<8 ? 2048 : 0);
        p[2*i+1]=(uint16_t)(i*24u);
    }
    if (h.bad) p[100]=4096;
    return true;
}
unsigned board_scope_poll(void) {
    return h.te ? SCOPE_ERROR : due(o.tick_at,h.due)?SCOPE_DONE:SCOPE_WAIT;
}

bool console_send(const char *line,size_t n) {
    CHECK(n>=2 && n<=512 && line[n-2]=='\r' && line[n-1]=='\n');
    CHECK(length+n<sizeof reply);
    memcpy(reply+length,line,n);
    length+=n;
    reply[length]=0;
    if (trace) CHECK(fwrite(line,1,n,trace)==n);
    return true;
}
static void command(const char *s,const char *expect) {
    length=0; reply[0]=0;
    if (trace) fprintf(trace,"> %s\r\n",s);
    while (*s) console_byte(&term,&o,&ee,(uint8_t)*s++);
    console_byte(&term,&o,&ee,'\n');
    if (strncmp(reply,expect,strlen(expect))) fprintf(stderr,"Actual %sExpected %s\n",reply,expect);
    CHECK(!strncmp(reply,expect,strlen(expect)));
}
static void stream(unsigned n) {
    for (unsigned i=0;i<=n;++i) CHECK(console_service(&term,&o,&ee));
    CHECK(!o.lab.streaming && !term.stream);
    char end[30];
    snprintf(end,sizeof end,"END %u\r\n",n);
    CHECK(length>=strlen(end) && !strcmp(reply+length-strlen(end),end));
}
static void advance(uint32_t dt) { orbit_tick(&o,o.tick_at+dt); }
static void restart(void) {
    memset(&ar,0,sizeof ar);
    memset(&m,0,sizeof m);
    memset(&term,0,sizeof term);
    memset(&ee,0,sizeof ee);
    memset(&h,0,sizeof h);
    h.id=0xef4018;
    h.a=1024; h.b=1545;
    h.maker=0x5449; h.die=0x2260;
    h.raw=4860; h.bus=3984;
    orbit_init(&o,UINT32_MAX-150u);
    o.starting=false;
    o.oled_present=true;
    console_attach(&ar);
}
static void tick(void) {
    advance(1);
    archive_service(&ar,&o);
}
static void ready(MediaState state) {
    unsigned limit=50000;
    while (o.lab.media==NOR_SCAN && --limit) tick();
    CHECK(limit && o.lab.media==state);
    if (state==NOR_READY) CHECK(archive_idle(&ar));
}
static void blank_boot(void) {
    memset(chips,0xff,VOLUME);
    restart();
    ready(NOR_READY);
}
static void auto_enabled(void) {
    o.lab.interval=1; o.lab.recording=true;
    archive_service(&ar,&o);
}
static void insert(void) {
    CHECK(archive_idle(&ar));
    uint32_t before=o.lab.count;
    advance(1000);
    archive_service(&ar,&o);
    CHECK(!archive_idle(&ar));
    unsigned limit=400;
    while (!archive_idle(&ar) && o.lab.media==NOR_READY && --limit) archive_service(&ar,&o);
    CHECK(limit && archive_idle(&ar) && (o.lab.count==before+1u || before>0));
}
static void full_sample(void) {
    o.sht_ok=o.bmp_ok=o.lis_ok=o.adc_seen=true;
    o.temp_centi=2500;
    o.humidity_centi=5650;
    o.pressure_pa=100653;
    o.x_mg=-10; o.y_mg=966; o.z_mg=259;
    o.adc=3400;
    o.date=(Date){2028,2,29};
    o.time_known=true; o.rtc=RTC_VALID;
    o.wall=36636u;
    o.lab.have_pair=true;
    o.lab.meter=INA_OK;
    o.lab.mv=4980;
    o.lab.shunt=4860;
    o.lab.mw=605;
    o.lab.energy=4382;
    o.lab.a_mv=input_mv(1024);
    o.lab.b_mv=input_mv(1545);
}
static void sample_protocol(const char *file) {
    blank_boot(); full_sample();
    trace=fopen(file,"wb"); CHECK(trace);
    command("STATUS","OK PRO PAGE=CLOCK");
    command("LAB","OK LAB INA=OK MV=4980 UA=121500 MW=605 UWH=4382 OVF=0");
    command("PAGE POWER","OK\r\n");
    command("PAGE SCOPE","OK\r\n");
    command("PAGE STORE","OK\r\n");
    command("WAVE","ERR SCOPE");
    command("PWM 125 50","OK\r\n");
    command("CAPTURE 2000","OK PENDING");
    lab_inputs(&m,&o);
    command("LAB","OK LAB");
    CHECK(strstr(reply,"PWM=125,50 SCOPE=BUSY RATE=2000 N=0"));
    advance(100);
    lab_inputs(&m,&o);
    command("LAB","OK LAB");
    CHECK(strstr(reply,"SCOPE=READY RATE=2000 N=128"));
    command("WAVE","sample,t_us,a_raw,b_raw,a_mv,b_mv\r\n");
    stream(128);
    CHECK(strstr(reply,"127,63500,0,3048,0,4913"));
    command("STORE ON 1","OK");
    auto_enabled();
    insert();
    insert();
    h.raw=-400;
    o.lab.shunt=-400; o.lab.mw=lab_power(o.lab.mv,-400);
    o.lab.energy=4368;
    o.sht_ok=false;
    insert();
    command("LAB","OK LAB");
    CHECK(strstr(reply,"COUNT=3 CAP=258048 LAST=3 DROP=0"));
    command("HISTORY 3","seq,date,time,rtc,uptime_ms");
    stream(3);
    CHECK(strstr(reply,"4980,-10000,-50,4368,1650,2490,125,50"));
    command("STORE OFF","OK");
    command("PWM OFF","OK");
    command("ENERGY RESET","OK");
    command("LAB","OK LAB");
    CHECK(!fclose(trace)); trace=NULL;
    puts("PASS LAB serial: LAB and STATUS / three pages / 128 wave pairs / signed archive rows");
}

static void meter(unsigned n) {
    while (n--) {
        advance(1);
        (void)lab_meter(&m,&o);
    }
}
static void meters(void) {
    restart();
    meter(18);
    CHECK(h.ina==1 && o.lab.mv==4980 && o.lab.shunt==4860 && o.lab.mw==605);
    meter(3600);
    CHECK(o.lab.energy==605 && h.ina==37);
    h.raw=-4860;
    meter(3700);
    CHECK(o.lab.energy==0 && o.lab.mw==-605);
    o.lab.energy=-INT32_MAX+5;
    meter(100);
    CHECK(o.lab.capped && o.lab.energy==-INT32_MAX);
    command("ENERGY RESET","OK");
    meter(1); CHECK(o.lab.energy==0 && !o.lab.capped);
    h.raw=INT16_MIN; meter(110); CHECK(o.lab.meter==INA_SAT);
    h.raw=INT16_MAX; meter(100); CHECK(o.lab.meter==INA_SAT);
    h.raw=1; h.bus=28801; meter(100); CHECK(o.lab.meter==INA_SAT);
    h.raw=4860; h.bus=3984; meter(100); CHECK(o.lab.meter==INA_OK);
    h.absent=true; meter(105); CHECK(o.lab.meter==INA_LOST);
    unsigned before=h.write;
    h.absent=false; h.maker=0x1234; meter(1001); CHECK(h.write==before);
    h.maker=0x5449; h.die=0x2250; meter(1001); CHECK(h.write==before);
    h.die=0x2261; meter(1020);
    CHECK(h.write>before && o.lab.meter==INA_OK && !o.lab.energy);
    h.stuck=true; meter(170); CHECK(o.lab.meter==INA_LOST);
    h.stuck=false; meter(1200); CHECK(o.lab.meter==INA_OK);
    o.lab.energy=INT32_MAX-1;
    meter(200); CHECK(o.lab.capped && o.lab.energy==INT32_MAX);
    for (int i=INT16_MIN;i<=INT16_MAX;++i) {
        int32_t mw=lab_power(36000,(int16_t)i);
        CHECK(mw==((int64_t)36000*i+(i<0?-20000:20000))/40000);
    }
    puts("PASS LAB INA226: paired triggers, ID gate, both signs, gaps, saturation, overflow, 65536 codes");
}

static void captures(void) {
    restart();
    CHECK(!o.lab.hz && !o.lab.duty && !o.lab.recording && !o.lab.have_pair);
    for (unsigned i=0;i<=4095;++i) CHECK(input_mv(i)==(6600*i+2047)/4095);
    command("PWM 0 0","ERR RANGE"); command("PWM 1 101","ERR RANGE");
    command("PWM 20001 55","ERR RANGE"); command("PWM 20","ERR ARGS");
    command("PWM 1 0","OK"); CHECK(h.hz==1 && h.duty==0);
    command("PWM 20000 100","OK"); CHECK(h.hz==20000 && h.duty==100);
    command("PWM OFF","OK"); CHECK(!h.hz && !h.duty);
    command("CAPTURE 10","ERR RANGE"); command("CAPTURE","ERR ARGS");
    const unsigned rates[]={100,500,2000,10000};
    for (unsigned i=0;i<4;++i) {
        char cmd[40]; snprintf(cmd,sizeof cmd,"CAPTURE %u",rates[i]);
        command(cmd,"OK PENDING");
        command(cmd,"ERR BUSY"); command("WAVE","ERR BUSY");
        lab_inputs(&m,&o);
        CHECK(m.running && o.lab.scope==WAVE_BUSY);
        advance((128000u+rates[i]-1)/rates[i]);
        lab_inputs(&m,&o);
        CHECK(o.lab.scope==WAVE_READY);
        command("WAVE","sample,");
        stream(128);
        raw_rows+=128;
    }
    CHECK(h.captures==4);
    command("PWM 250 80","OK");
    command("WAVE","sample,"); command("PWM OFF","OK");
    CHECK(!h.hz && !o.lab.streaming && !term.stream);
    command("WAVE","sample,"); command("LAB","ERR EXPORT"); command("CANCEL","OK CANCEL");
    CHECK(!o.lab.streaming);
    o.page=SCOPE_PAGE;
    orbit_event(&o,MINUS);
    CHECK(o.lab.scope==WAVE_EMPTY && o.lab.rate==100);
    h.te=true;
    orbit_event(&o,PLUS);
    lab_inputs(&m,&o);
    CHECK(o.lab.scope==WAVE_FAIL);
    h.te=false; h.bad=true;
    command("CAPTURE 10000","OK"); lab_inputs(&m,&o); advance(20); lab_inputs(&m,&o);
    CHECK(o.lab.scope==WAVE_FAIL);
    h.bad=false; h.adc_off=true;
    command("CAPTURE 500","OK"); lab_inputs(&m,&o);
    CHECK(o.lab.scope==WAVE_FAIL);
    h.adc_off=false;
    command("PWM 4000 25","OK");
    orbit_event(&o,MODE_HOLD); lab_inputs(&m,&o);
    CHECK(!h.hz && !o.lab.hz && !o.lab.duty);
    printf("PASS LAB scope: %u pairs / four group rates / bad DMA / PWM boundaries and local stop\n",raw_rows);
}

static void check_rows(uint32_t n,uint32_t first) {
    CHECK(archive_start(&ar,&o,&term,n));
    CHECK(term.pending==n);
    unsigned expected=first;
    while (term.pending) {
        LabRow row;
        CHECK(archive_row(&ar,&term,&row));
        CHECK(row.env.seq==expected++);
        --term.pending;
        ++serial_rows;
    }
    o.lab.streaming=false;
}

static void media(void) {
    blank_boot();
    CHECK(h.pp==0 && h.erased==0 && h.reads==4096);
    command("HISTORY ALL","seq,");
    stream(0);
    command("STORE ON","ERR ARGS");
    command("STORE ON 0","ERR RANGE");
    command("STORE ON 3601","ERR RANGE");
    command("STORE ON 3600","OK");
    CHECK(o.lab.interval==3600 && o.lab.recording && (o.dirty&SET_STORE));
    command("STORE OFF","OK");
    command("HISTORY 258049","ERR RANGE");
    command("HISTORY 0","ERR RANGE");
    auto_enabled();
    for (unsigned i=0;i<128;++i) insert();
    CHECK(h.pp==131 && h.erased==0 && o.lab.count==128 && o.lab.last==128);
    check_rows(100,29); check_rows(1,128);
    command("HISTORY","seq,");
    advance(5020);
    archive_service(&ar,&o);
    CHECK(o.lab.dropped==5 && o.lab.count==128);
    stream(120);
    command("HISTORY ALL","seq,"); command("CANCEL","OK CANCEL"); CHECK(!o.lab.streaming);
    restart(); ready(NOR_READY);
    CHECK(o.lab.count==128 && o.lab.last==128);
    check_rows(128,1);
    chips[65]^=1;
    command("HISTORY ALL","seq,");
    CHECK(console_service(&term,&o,&ee));
    CHECK(strstr(reply,"ERR NOR") && !o.lab.streaming);
    restart(); h.status=0x04; ready(NOR_READY);
    auto_enabled(); advance(1000);
    for (unsigned i=0;i<5;++i) tick();
    CHECK(o.lab.media==NOR_ERROR && !h.pp && !h.erased);
    blank_boot();
    chips[2400]=0xaa;  /* intact header area, unknown contents deeper in sector */
    auto_enabled(); advance(1000);
    for (unsigned i=0;i<22;++i) tick();
    CHECK(o.lab.media==NOR_FOREIGN && !h.pp && !h.erased && chips[2400]==0xaa);
    chips[0]='U';
    restart(); ready(NOR_FOREIGN);
    command("STORE ON 30","ERR FOREIGN");
    command("HISTORY","ERR FOREIGN");
    CHECK(!h.pp && !h.erased);
    restart(); h.id=0xef7018; ready(NOR_LOST); CHECK(!h.pp && !h.erased);
    restart(); h.absent=true; ready(NOR_LOST);
    restart(); h.stuck=true; ready(NOR_ERROR);
    for (unsigned cause=0;cause<5;++cause) {
        blank_boot(); auto_enabled(); advance(1000);
        if (cause==0) h.fault=3;
        if (cause==1) h.sr2=0x40;
        if (cause==2) h.protect=true;
        if (cause==3) h.fault=2;
        if (cause==4) h.bad=true;
        for (unsigned i=0;i<40;++i) tick();
        CHECK(o.lab.media==NOR_ERROR && !h.erased && !o.lab.last);
    }
    blank_boot(); auto_enabled(); advance(1000);
    while (!h.pp) tick();
    h.stuck=true;
    for (unsigned i=0;i<30;++i) tick();
    CHECK(o.lab.media==NOR_ERROR);
    puts("PASS LAB NOR: scan, write protection, wrong ID, CRC, timeouts, stalled host and foreign-data refusal");
}

static void cuts(void) {
    uint8_t initial[2*BYTES];
    blank_boot();
    auto_enabled();
    insert(); insert();
    memcpy(initial,chips,sizeof initial);
    for (unsigned n=0;n<=64;++n) {
        memcpy(chips,initial,sizeof initial);
        restart(); ready(NOR_READY); auto_enabled(); advance(1000);
        h.op_cut=2; h.cut=n;
        while (!h.pp) tick();
        restart(); ready(NOR_READY);
        unsigned intact=(n==64 ? 3u : 2u);
        CHECK(o.lab.count==intact);
        check_rows(intact,1);
        auto_enabled(); insert();
        restart(); ready(NOR_READY);
        CHECK(o.lab.count==intact+1);
        check_rows(intact+1u,1);
        ++phase_events;
    }
    blank_boot(); auto_enabled();
    for (unsigned i=0;i<63;++i) insert();
    memcpy(initial,chips,sizeof initial);
    for (unsigned n=0;n<=64;++n) {
        memcpy(chips,initial,sizeof initial);
        memset(chips+2*BYTES,0xff,BYTES);
        restart(); ready(NOR_READY); auto_enabled(); advance(1000);
        h.op_cut=2; h.cut=n;
        while (!h.pp) tick();
        restart(); ready(NOR_READY);
        CHECK(o.lab.count==63);
        auto_enabled(); insert();
        restart(); ready(NOR_READY); check_rows(64,1);
        ++phase_events;
    }
    printf("PASS LAB recovery: %u byte boundaries across record and rollover-header programs\n",phase_events);
}

/* Prepare persisted records near both unsigned wrap points, without using
   the implementation's private encoders. Known vector verifies the test CRC. */
static uint32_t crc32(const uint8_t *data,size_t size) {
    uint32_t r=0xffffffffu;
    while (size--) {
        unsigned value=*data++;
        for (unsigned j=0;j<8;++j) {
            unsigned low=(r^value)&1u;
            r>>=1;
            if (low) r^=0xedb88320u;
            value>>=1;
        }
    }
    return r^0xffffffffu;
}
static void replace_u32(uint8_t *p,unsigned offset,uint32_t word) {
    for (unsigned i=0;i<4;++i) p[offset+i]=(uint8_t)(word>>(8u*i));
    uint32_t r=crc32(p,60);
    for (unsigned i=0;i<4;++i) p[60+i]=(uint8_t)(r>>(8u*i));
}
static void chronology(void) {
    CHECK(crc32((const uint8_t *)"123456789",9)==0xcbf43926u);
    blank_boot(); auto_enabled();
    for (unsigned i=0;i<63;++i) insert();
    uint8_t *last=chips+VOLUME-BYTES;
    memcpy(last,chips,BYTES);
    memset(chips,0xff,BYTES);
    replace_u32(last,8,UINT32_MAX);
    replace_u32(last,12,UINT32_MAX-63u);
    for (unsigned i=1;i<64;++i) {
        replace_u32(last+i*CELL,4,UINT32_MAX-63u+i);
        replace_u32(last+i*CELL,52,UINT32_MAX);
    }
    restart(); ready(NOR_READY);
    CHECK(o.lab.last==UINT32_MAX && o.lab.count==63 && !o.lab.bad);
    auto_enabled(); insert();
    restart(); ready(NOR_READY);
    CHECK(!o.lab.last && o.lab.count==64 && !o.lab.bad);
    check_rows(64,UINT32_MAX-62u);
    blank_boot(); full_sample(); auto_enabled();
    for (unsigned i=0;i<130;++i) insert();
    uint8_t header[CELL];
    memcpy(header,chips+BYTES,CELL);
    chips[BYTES]^=1;
    restart(); ready(NOR_READY);
    CHECK(o.lab.last==130 && o.lab.count==4 && o.lab.bad==2);
    check_rows(4,127);
    memcpy(chips+BYTES,header,CELL);
    /* Correct CRC and tags, but an impossible RTC date. */
    uint8_t *tail=chips+2*BYTES+4*CELL;
    replace_u32(tail,12,0x1e021c02u);
    restart(); ready(NOR_READY);
    CHECK(o.lab.count==129 && o.lab.last==129 && o.lab.bad==1);
    check_rows(129,1);
    auto_enabled(); insert(); restart(); ready(NOR_READY);
    CHECK(o.lab.count==130 && o.lab.last==130 && o.lab.bad==1);
    check_rows(130,1);
    /* A brownout in the first header with no prior good format marker is
       deliberately ambiguous, so no program/erase is ever attempted. */
    blank_boot(); auto_enabled(); advance(1000);
    h.op_cut=2; h.cut=32;
    while (!h.pp) tick();
    restart(); ready(NOR_FOREIGN);
    CHECK(!h.pp && !h.erased && o.lab.bad==1);
    puts("PASS LAB integrity: epoch and sequence wrap / missing header / invalid calendar with valid CRC / ambiguous first header");
}

static void capacity(void) {
    blank_boot(); full_sample(); auto_enabled();
    for (unsigned i=0;i<NOR_CAPACITY;++i) insert();
    CHECK(o.lab.count==NOR_CAPACITY && o.lab.last==NOR_CAPACITY);
    CHECK(!h.erased && h.pp==NOR_SECTORS*64u);
    restart(); ready(NOR_READY);
    CHECK(o.lab.count==NOR_CAPACITY && o.lab.last==NOR_CAPACITY);
    check_rows(NOR_CAPACITY,1);
    uint8_t prior[BYTES*2];
    memcpy(prior,chips,sizeof prior);
    /* A valid format tag alone is insufficient to authorize an erase. */
    chips[1111]^=1;
    auto_enabled(); advance(1000);
    for (unsigned i=0;i<40;++i) tick();
    CHECK(o.lab.media==NOR_ERROR && !h.erased && !h.pp);
    const unsigned positions[]={1,31,63,64,65,255,256,4000,4095,4096};
    for (unsigned i=0;i<sizeof positions/sizeof positions[0];++i) {
        memcpy(chips,prior,sizeof prior);
        restart(); ready(NOR_READY); auto_enabled(); advance(1000);
        h.op_cut=0x20; h.cut=positions[i];
        unsigned bound=50;
        while (!h.erased && --bound) tick();
        CHECK(h.erased==1);
        restart(); ready(NOR_READY);
        CHECK(o.lab.count==NOR_CAPACITY-63u && o.lab.last==NOR_CAPACITY);
        check_rows(5,NOR_CAPACITY-4u);
        auto_enabled(); insert();
        restart(); ready(NOR_READY);
        CHECK(o.lab.last==NOR_CAPACITY+1u);
        check_rows(5,NOR_CAPACITY-3u);
    }
    memcpy(chips,prior,sizeof prior);
    restart(); ready(NOR_READY); auto_enabled();
    for (unsigned i=0;i<64;++i) insert();
    CHECK(h.erased==2 && o.lab.last==NOR_CAPACITY+64u);
    restart(); ready(NOR_READY);
    CHECK(o.lab.count==NOR_CAPACITY-62u);
    check_rows(o.lab.count,127u);
    check_rows(4,NOR_CAPACITY+61u);
    printf("PASS LAB rollover: %u slots / %u appended / %u read back / 10 interrupted sector erases\n",
           NOR_CAPACITY,NOR_CAPACITY+64u,serial_rows);
}

int main(int argc,char **argv) {
    if (argc!=2) return 2;
    sample_protocol(argv[1]);
    meters();
    captures();
    media();
    cuts();
    chronology();
    capacity();
    printf("PASS LAB checks=%lu\n",checks);
    return 0;
}
