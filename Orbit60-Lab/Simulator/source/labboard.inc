/* Browser-only substitutes for U13/U14, ADC1 and PB1. The firmware itself
   still addresses the registers, validates every record, schedules the burst
   and encodes all three serial exports. No hardware or persistent storage.
   Internal storage is exactly 4096 sectors, with a full 24-bit address bus. */
static Archive archive;
static LabSense sense;
static uint8_t volume[1u<<24];
static struct {
    uint32_t sampled, started, count, due, deadline;
    uint16_t bus, bus_at_trigger, a, b, hz, high, duty;
    int16_t shunt, raw_at_trigger;
    unsigned cycle, ina_mode, adc_mode;
    bool loop, enable, acquiring, flash_wait;
} bench;

API(supply) void sim_supply(int mv, int ua, unsigned mode) {
    /* The test controls provide ideal input values in mV and uA.
       Register quantisation then occurs before the production decoder. */
    if (mv<0 || mv>36000 || ua < -819200 || ua>819175 || mode>2) return;
    bench.bus=(uint16_t)((4*mv+2)/5);
    bench.shunt=(int16_t)((ua+(ua<0?-12:12))/25);
    bench.ina_mode=mode; /* 1 = missing ACK, 2 = positive saturation */
}
API(inputPair) void sim_pair(unsigned loop, unsigned a, unsigned b, unsigned fault) {
    if (a>5000 || b>5000 || fault>2) return;
    bench.loop=!!loop;
    bench.a=(uint16_t)a;
    bench.b=(uint16_t)b;
    bench.adc_mode=fault; /* injected transfer error or deadline */
}
static bool meter_io(const uint8_t *tx, size_t len, uint8_t *rx, size_t n) {
    if (!tx || bench.ina_mode==1) return false;
    if (!n) {
        if (len!=3 || tx[0] || tx[1]!=0x43 || tx[2]!=0x23) return false;
        bench.sampled=o.tick_at;
        bench.raw_at_trigger=bench.ina_mode==2 ? INT16_MAX : bench.shunt;
        bench.bus_at_trigger=bench.bus;
        return true;
    }
    if (len!=1 || n!=2 || !rx) return false;
    uint16_t value;
    switch (tx[0]) {
    case 0xfe: value=0x5449; break;
    case 0xff: value=0x2261; break;
    case 6: value=elapsed(o.tick_at,bench.sampled)>=9 ? 8 : 0; break;
    case 1: value=(uint16_t)bench.raw_at_trigger; break;
    case 2: value=bench.bus_at_trigger; break;
    default: return false;
    }
    rx[0]=(uint8_t)(value>>8);
    rx[1]=(uint8_t)value;
    return true;
}
bool board_flash(uint8_t op,uint32_t addr,const uint8_t *tx,uint8_t *rx,size_t n) {
    if (addr>=sizeof volume || n>256 || addr+n>sizeof volume) return false;
    /* An idle device can be left untouched for over 2^31 ms. Only
       compare the modulo clock against a live write or erase deadline. */
    if (bench.flash_wait && due(o.tick_at,bench.due)) bench.flash_wait=false;
    bool busy_now=bench.flash_wait;
    if (op==5 && rx && n==1) {
        *rx=(uint8_t)(busy_now+(bench.enable?2:0));
        return true;
    }
    if (busy_now) return false;
    switch (op) {
    case 0x9f:
        if (n!=3 || !rx) return false;
        rx[0]=0xef; rx[1]=0x40; rx[2]=0x18;
        return true;
    case 0x35:
        if (n!=1 || !rx) return false;
        *rx=2;
        return true;
    case 6: bench.enable=true; return true;
    case 4: bench.enable=false; return true;
    case 3:
        if (!rx) return false;
        memcpy(rx,volume+addr,n);
        return true;
    case 2:
        if (!bench.enable || !tx || !n || n>(256u-(addr&255u))) return false;
        for (size_t i=0;i<n;++i) volume[addr+i]&=tx[i];
        bench.due=o.tick_at+2;
        break;
    case 0x20:
        if (!bench.enable || (addr&4095u) || n) return false;
        memset(volume+addr,255,4096);
        bench.due=o.tick_at+45;
        break;
    default: return false;
    }
    bench.enable=false;
    bench.flash_wait=true;
    return true;
}
static void bench_reset(bool blank) {
    if (blank) memset(volume,255,sizeof(volume));
    memset(&archive,0,sizeof(archive));
    memset(&sense,0,sizeof(sense));
    memset(&bench,0,sizeof(bench));
    console_attach(&archive);
    sim_supply(4980,121500,0);
    sim_pair(1,1200,3400,0);
}
void board_pwm(unsigned hz, unsigned duty) {
    bench.hz=(uint16_t)hz;
    bench.duty=(uint16_t)duty;
    bench.started=o.tick_at;
    if (!hz || !duty) { bench.cycle=bench.high=0; return; }
    /* Match timer quantisation on the 48 MHz nominal clock. */
    unsigned div=(48000000u+65535u*hz-1u)/(65535u*hz);
    unsigned top=(48000000u+div*hz/2u)/(div*hz);
    bench.cycle=div*top;
    bench.high=(uint16_t)((top*duty+50u)/100u);
}
/* exp(-x), x>=0, by scaling and repeated squaring. Staying freestanding
   avoids a libm import. Below 2.4e-16 the term is negligible for 12 bits. */
static double decay(double x) {
    if (x>=36.0) return 0;
    double y=1.0+x/1048576.0;
    for (unsigned i=0;i<20;++i) y*=y;
    return 1.0/y;
}
/* Periodic steady state of the unit step response of an RC network. */
static double filtered(double phase,double period,double high,double tau) {
    if (high<=0) return 0.0;
    if (high>=period) return 1.0;
    double peak=(1.0-decay(high/tau))/(1.0-decay(period/tau));
    if (phase>=high) return peak*decay((phase-high)/tau);
    double low=peak*decay((period-high)/tau);
    return 1.0-(1.0-low)*decay(phase/tau);
}
static uint16_t adc_code(unsigned channel,unsigned us) {
    double mv=channel ? bench.b : bench.a;
    if (bench.loop) {
        if (!bench.cycle || !bench.hz || !bench.duty) return 0;
        unsigned div=(48000000u+65535u*bench.hz-1u)/(65535u*bench.hz);
        uint64_t ticks=(uint64_t)elapsed(o.tick_at,bench.started)*48000u+(uint64_t)us*48u;
        double phase=(double)(ticks%bench.cycle)/48.0;
        double high=(double)(div*bench.high)/48.0;
        double period=(double)bench.cycle/48.0;
        double fast=filtered(phase,period,high,10.0);
        if (!channel) mv=fast*(3300.0*200.0/201.0);
        else {
            /* J5-6 with 10k in series and the two 100k divider resistors,
               then the buffer followed by the same 10 us pole as input A. */
            double tau=1000.0*200.0/210.0;
            double slow=filtered(phase,period,high,tau);
            mv=(tau*slow-10.0*fast)/(tau-10.0)*(3300.0*200.0/210.0);
        }
    }
    return mv<=0.0 ? 0 : (uint16_t)(mv*4095.0/6600.0+0.5);
}
bool board_pair(uint16_t *a, uint16_t *b) {
    if (bench.acquiring) return false;
    *a=adc_code(0,0);
    *b=adc_code(1,7);
    return true;
}
bool board_scope_begin(uint16_t *p,unsigned rate) {
    if (bench.acquiring || !lab_rate(rate)) return false;
    bench.acquiring=true;
    ++bench.count;
    unsigned period=1000000u/rate;
    bench.deadline=o.tick_at+(128000u+rate-1u)/rate+(bench.adc_mode==2 ? 25 : 0);
    /* One frozen ideal input condition per burst. The simulated hardware
       makes the buffer visible to the firmware only after the window ends. */
    for (unsigned i=0;i<LAB_SAMPLES;++i) {
        p[2*i]=adc_code(0,1+i*period);
        p[2*i+1]=adc_code(1,8+i*period);
    }
    return true;
}
unsigned board_scope_poll(void) {
    if (!bench.acquiring) return SCOPE_ERROR;
    if (!due(o.tick_at,bench.deadline)) return SCOPE_WAIT;
    bench.acquiring=false;
    return bench.adc_mode ? SCOPE_ERROR : SCOPE_DONE;
}
API(wave) const uint16_t *sim_wave(void) { return o.lab.scope==WAVE_READY?o.lab.wave:NULL; }

/* Non-destructive chart preview via the same checked archive reader.
   Never borrow a cursor while a real serial export is active. */
API(recent) const int32_t *sim_recent(void) {
    static int32_t view[1+24*4];
    Console tmp={0};
    view[0]=0;
    if (!archive_start(&archive,&o,&tmp,24)) return NULL;
    while (tmp.pending) {
        LabRow row;
        if (!archive_row(&archive,&tmp,&row)) { o.lab.streaming=false; return NULL; }
        int32_t *at=view+1+4*view[0];
        at[0]=(int32_t)row.env.seq;
        at[1]=row.have_meter ? lab_power(row.mv,row.shunt) : INT32_MIN;
        at[2]=row.capped ? INT32_MIN : row.energy;
        at[3]=row.have_pair ? row.a_mv : -1;
        ++view[0];
        --tmp.pending;
    }
    o.lab.streaming=false;
    return view;
}
