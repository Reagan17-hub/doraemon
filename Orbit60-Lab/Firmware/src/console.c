#include "lab.h"

/* Strict ASCII lines. No stdio, malloc, blocking UART writes or raw bus
   commands. A command, a reply, or a CSV row fits in one TX reservation. */
typedef struct { char data[512]; unsigned n; } Line;

static void add(Line *l, char ch) {
    if (l->n < sizeof l->data) l->data[l->n++] = ch;
}

static void text(Line *l, const char *s) {
    while (*s) add(l, *s++);
}

static bool finish(Line *l) {
    if (l->n > sizeof l->data - 2) {
        static const char error[] = "ERR RESPONSE\r\n";
        return console_send(error, sizeof error - 1u);
    }
    text(l, "\r\n");
    return console_send(l->data, l->n);
}

static void number(Line *l, uint32_t value, unsigned width) {
    char reverse[10];
    unsigned n = 0;
    do { reverse[n++] = (char)('0' + value%10); value /= 10; } while (value);
    while (n < width) { add(l,'0'); --width; }
    while (n) add(l, reverse[--n]);
}

static void signed_number(Line *l, int v, bool cents) {
    if (v < 0) { add(l,'-'); v = -v; }
    if (cents) {
        number(l,(unsigned)v/100,1);
        add(l,'.');
        number(l,(unsigned)v%100,2);
    } else number(l,(unsigned)v,1);
}

static void hexadecimal(Line *l, uint32_t value) {
    static const char digits[] = "0123456789ABCDEF";
    for (unsigned i = 0; i < 8; ++i) {
        add(l, digits[value >> 28]);
        value <<= 4;
    }
}

static void clock_text(Line *l, uint32_t seconds) {
    number(l,seconds/3600u,2); add(l,':');
    number(l,seconds/60u%60u,2); add(l,':');
    number(l,seconds%60u,2);
}

static void date_text(Line *l, Date d) {
    number(l,d.year,4); add(l,'-'); number(l,d.month,2); add(l,'-'); number(l,d.day,2);
}

static const char *rtc_name(RtcState r) {
    static const char *const names[] = {"LOST","UNSET","OK","SOFT"};
    return (unsigned)r < 4 ? names[r] : "LOST";
}

static const char *on(bool enabled) { return enabled ? "ON" : "OFF"; }

static void status(Line *l, const Orbit *o) {
    text(l,"OK PRO PAGE="); text(l,page_name(o->page));
    text(l," RTC="); text(l,rtc_name(o->rtc));
    text(l," DATE="); if (o->time_known && valid_date(o->date)) date_text(l,o->date); else add(l,'-');
    text(l," TIME="); if (o->time_known) clock_text(l,o->wall); else add(l,'-');
    text(l," TIMER="); text(l,o->on_break ? "BREAK" : "FOCUS");
    add(l,','); text(l,o->run == RUNNING ? "RUN" : (o->run == PAUSED ? "PAUSED" : "READY"));
    add(l,','); number(l,orbit_remaining_seconds(o),1);
    add(l,','); number(l,o->focus,1); add(l,','); number(l,o->rest,1);
    text(l," LIGHT="); if (o->brightness) number(l,o->brightness,1); else text(l,"AUTO");
    text(l," LEVEL="); number(l,orbit_level(o),1);
    text(l," ADC="); if (o->adc_seen && !o->adc_fault) number(l,o->adc,1); else add(l,'-');
    text(l," RING="); text(l,on(!o->ring_off)); text(l," OLED="); text(l,on(!o->oled_off));
    text(l," PANEL="); text(l,o->oled_present ? "OK" : "LOST");
    text(l," PLL="); text(l,o->pll_fault ? "FAIL" : "OK");
    text(l," DMA="); text(l,o->dma_fault ? "FAIL" : "OK");
    text(l," TEMP_C="); if (o->sht_ok) signed_number(l,o->temp_centi,true); else add(l,'-');
    text(l," RH_PCT="); if (o->sht_ok) signed_number(l,o->humidity_centi,true); else add(l,'-');
    text(l," PA="); if (o->bmp_ok) number(l,o->pressure_pa,1); else add(l,'-');
    text(l," MG=");
    if (o->lis_ok) {
        signed_number(l,o->x_mg,false); add(l,','); signed_number(l,o->y_mg,false);
        add(l,','); signed_number(l,o->z_mg,false);
    } else add(l,'-');
    text(l," DEG10=");
    if (o->level_ok) {
        signed_number(l,orbit_roll(o),false); add(l,','); signed_number(l,orbit_pitch(o),false);
    } else add(l,'-');
    text(l," STABLE="); number(l,o->stable,1);
    text(l," ZERO="); text(l,on(o->zero_set)); text(l," TAP="); text(l,on(o->tap_enabled));
    text(l," UNIT="); add(l,o->fahrenheit ? 'F' : 'C');
    text(l," MEM="); text(l,memory_name(o->memory));
    text(l," LOG="); text(l,on(o->log_enabled)); add(l,','); number(l,o->log_minutes,1);
    add(l,','); number(l,o->log_count,1);
    text(l," DIRTY="); number(l,!!o->dirty,1);
    text(l," LEARN="); text(l,ir_name(o->learning));
    text(l," SKIP="); number(l,o->quarantined,1);
    text(l," CAP="); number(l,o->log_capacity,1);
}

static void ir_status(Line *l, const Orbit *o) {
    text(l,"OK IR LAST="); hexadecimal(l,o->ir_last);
    text(l," LEARN="); text(l,ir_name(o->learning));
    for (unsigned i = 0; i < 4; ++i) {
        add(l,' '); text(l,ir_name(i+1)); add(l,'='); hexadecimal(l,o->ir_map[i]);
    }
}

static void csv_row(Line *l, const Reading *r) {
    number(l,r->seq,1); add(l,',');
    if (r->date.year) date_text(l,r->date);
    add(l,',');
    if (r->have_time) clock_text(l,r->wall);
    add(l,','); text(l,rtc_name(r->rtc)); add(l,',');
    signed_number(l,r->temp_centi,true); add(l,',');
    signed_number(l,r->humidity_centi,true); add(l,',');
    if (r->have_pressure) number(l,r->pressure_pa,1);
    add(l,','); if (r->have_xyz) signed_number(l,r->x_mg,false);
    add(l,','); if (r->have_xyz) signed_number(l,r->y_mg,false);
    add(l,','); if (r->have_xyz) signed_number(l,r->z_mg,false);
    add(l,','); if (r->have_adc) number(l,r->adc,1);
}

static bool present(const Journal *j, unsigned slot) {
    return (j->valid[slot/8] & (1u << (slot%8))) != 0;
}

static bool begin_export(Console *c, Journal *j, const Orbit *o, unsigned n) {
    c->left = (uint16_t)(n < o->log_count ? n : o->log_count);
    c->sent = 0;
    unsigned remaining = c->left;
    unsigned slot = j->log_head;
    for (unsigned i = 0; remaining && i < LOG_CAPACITY; ++i) {
        if (present(j,slot) && --remaining == 0) break;
        slot = (slot + LOG_CAPACITY-1u) % LOG_CAPACITY;
    }
    if (remaining) return false;
    c->cursor = (uint16_t)slot;
    j->exporting = true;
    return true;
}

/* The MCU and the deterministic host share this command path. */
static Archive *medium;
enum { NO_STREAM, SCOPE_STREAM, MEDIA_STREAM };
void console_attach(Archive *a) { medium=a; }

static void optional(Line *l, bool valid, int32_t value) {
    if (valid) signed_number(l,value,false);
    else add(l,'-');
}

static void lab_status(Line *l, const Lab *v) {
    bool ok=v->meter==INA_OK;
    text(l,"OK LAB INA="); text(l,meter_name(v->meter));
    text(l," MV="); optional(l,ok,v->mv);
    text(l," UA="); optional(l,ok,v->shunt*25);
    text(l," MW="); optional(l,ok,v->mw);
    text(l," UWH="); signed_number(l,v->energy,false);
    text(l," OVF="); number(l,v->capped,1);
    text(l," A_MV="); optional(l,v->have_pair,v->a_mv);
    text(l," B_MV="); optional(l,v->have_pair,v->b_mv);
    text(l," PWM=");
    if (!v->hz) text(l,"OFF");
    else { number(l,v->hz,1); add(l,','); number(l,v->duty,1); }
    text(l," SCOPE="); text(l,scope_name(v->scope));
    text(l," RATE="); number(l,v->rate,1);
    text(l," N="); number(l,v->scope==WAVE_READY?LAB_SAMPLES:0,1);
    text(l," NOR="); text(l,media_name(v->media));
    text(l," ID=");
    for (int i=20;i>=0;i-=4) add(l,"0123456789ABCDEF"[(v->id>>i)&15u]);
    text(l," STORE="); text(l,on(v->recording)); add(l,','); number(l,v->interval,1);
    text(l," COUNT="); number(l,v->count,1);
    text(l," CAP="); number(l,NOR_CAPACITY,1);
    text(l," LAST="); number(l,v->last,1);
    text(l," DROP="); number(l,v->dropped,1);
    text(l," BAD="); number(l,v->bad,1);
}

static void data_row(Line *l,const LabRow *r) {
    const Reading *s=&r->env;
    number(l,s->seq,1); add(l,',');
    if (s->date.year) date_text(l,s->date);
    add(l,',');
    if (s->have_time) clock_text(l,s->wall);
    add(l,','); text(l,rtc_name(s->rtc)); add(l,','); number(l,r->uptime,1);
    add(l,','); if (r->have_sht) signed_number(l,s->temp_centi,true);
    add(l,','); if (r->have_sht) signed_number(l,s->humidity_centi,true);
    add(l,','); if (s->have_pressure) number(l,s->pressure_pa,1);
    add(l,','); if (s->have_xyz) signed_number(l,s->x_mg,false);
    add(l,','); if (s->have_xyz) signed_number(l,s->y_mg,false);
    add(l,','); if (s->have_xyz) signed_number(l,s->z_mg,false);
    add(l,','); if (s->have_adc) number(l,s->adc,1);
    add(l,','); if (r->have_meter) number(l,r->mv,1);
    add(l,','); if (r->have_meter) signed_number(l,r->shunt*25,false);
    add(l,','); if (r->have_meter) signed_number(l,lab_power(r->mv,r->shunt),false);
    add(l,','); if (!r->capped) signed_number(l,r->energy,false);
    add(l,','); if (r->have_pair) number(l,r->a_mv,1);
    add(l,','); if (r->have_pair) number(l,r->b_mv,1);
    add(l,','); number(l,r->hz,1);
    add(l,','); number(l,r->duty,1);
}

static void close_stream(Console *c, Lab *v) {
    c->stream=NO_STREAM;
    v->streaming=false;
}

static bool stream_step(Console *c, Lab *v) {
    Line l;
    l.n=0;
    if (!c->pending) {
        text(&l,"END "); number(&l,c->delivered,1);
        if (finish(&l)) close_stream(c,v);
        return true;
    }
    if (c->stream==SCOPE_STREAM) {
        unsigned i=c->delivered;
        uint16_t a=v->wave[2*i],b=v->wave[2*i+1];
        number(&l,i,1); add(&l,',');
        number(&l,i*(1000000u/v->rate),1); add(&l,',');
        number(&l,a,1); add(&l,','); number(&l,b,1); add(&l,',');
        number(&l,input_mv(a),1); add(&l,','); number(&l,input_mv(b),1);
    } else {
        LabRow r;
        if (!archive_row(medium,c,&r)) {
            text(&l,"ERR NOR");
            (void)finish(&l);
            close_stream(c,v);
            return true;
        }
        data_row(&l,&r);
    }
    /* TX space is reserved by the caller before advancing an export. */
    if (finish(&l)) { --c->pending; ++c->delivered; }
    else close_stream(c,v);
    return true;
}

bool console_service(Console *c, Orbit *o, Journal *j) {
    if (c->stream) return stream_step(c,&o->lab);
    if (!j->exporting) return false;
    Line l;
    l.n = 0;
    if (!c->left) {
        text(&l,"END "); number(&l,c->sent,1);
        if (finish(&l)) j->exporting = false;
        return false;
    }
    Reading r;
    unsigned slot = c->cursor;
    for (unsigned i = 0; i < LOG_CAPACITY && !present(j,slot); ++i)
        slot = (slot + 1u) % LOG_CAPACITY;
    if (!journal_read(j,(uint16_t)slot,&r)) {
        text(&l,"ERR EEPROM");
        (void)finish(&l);
        journal_fault(j,o);
        return true;
    }
    csv_row(&l,&r);
    if (finish(&l)) {
        c->cursor = (uint16_t)((slot+1u) % LOG_CAPACITY);
        --c->left; ++c->sent;
    }
    return true;
}

static bool eq(const char *a, const char *b) {
    if (!a || !b) return false;
    while (*a && *a == *b) { ++a; ++b; }
    return *a == *b;
}

static bool uint_value(const char *s, unsigned max, unsigned *value) {
    if (!s || !*s) return false;
    unsigned n = 0;
    for (; *s; ++s) {
        if (*s < '0' || *s > '9') return false;
        n = 10u*n + (unsigned)(*s - '0');
        if (n > max) return false;
    }
    *value = n;
    return true;
}

static int digits(const char *s, unsigned n) {
    int v = 0;
    while (n--) {
        if (*s < '0' || *s > '9') return -1;
        v = 10*v + (*s++ - '0');
    }
    return v;
}

static unsigned length(const char *s) {
    unsigned n = 0;
    if (s) while (s[n]) ++n;
    return n;
}

static bool set_time(Orbit *o, const char *a, const char *b) {
    Date date = o->date;
    if (b) {
        if (length(a) != 10 || a[4] != '-' || a[7] != '-') return false;
        date = (Date){(uint16_t)digits(a,4),(uint8_t)digits(a+5,2),(uint8_t)digits(a+8,2)};
        if (!valid_date(date)) return false;
        a = b;
    }
    if (length(a) != 8 || a[2] != ':' || a[5] != ':') return false;
    int h = digits(a,2), m = digits(a+3,2), s = digits(a+6,2);
    if (h < 0 || h > 23 || m < 0 || m > 59 || s < 0 || s > 59) return false;
    o->date = date;
    o->wall = (uint32_t)(h*3600 + m*60 + s);
    o->sub_ms = 0;
    o->save_now = o->time_known = true;
    o->chime = false;
    return true;
}

static const char *control(Orbit *o, const char *cmd, const char *a, const char *b) {
    unsigned x, y;
    if (o->edit != NO_EDIT || o->keys.raw || o->keys.stable || o->save_now) return "ERR BUSY";
    if (eq(cmd,"TIME")) return set_time(o,a,b) ? "OK PENDING" : "ERR TIME";
    if (eq(cmd,"TIMER")) {
        if (!uint_value(a,90,&x) || !x || !uint_value(b,30,&y) || !y) return "ERR RANGE";
        if (o->run != READY) return "ERR STATE";
        o->focus = (uint8_t)x; o->rest = (uint8_t)y;
        o->on_break = false;
        o->remaining_ms = orbit_duration(o);
        o->page = TIMER_PAGE;
        orbit_changed(o, SET_PERIOD);
    } else if (b) return "ERR ARGS";
    else if (eq(cmd,"PAGE")) {
        for (x = 0; x < PAGE_COUNT; ++x) if (eq(a,page_name((Page)x))) break;
        if (x == PAGE_COUNT) return "ERR PAGE";
        o->page = (Page)x;
    } else if (eq(cmd,"VIEW")) {
        if (eq(a,"TEMP")) o->air_view = 0;
        else if (eq(a,"RH")) o->air_view = 1;
        else if (eq(a,"PRESS")) o->air_view = 2;
        else return "ERR VIEW";
        o->page = AIR_PAGE;
    } else if (eq(cmd,"LIGHT")) {
        if (eq(a,"AUTO")) x = 0;
        else if (!uint_value(a,5,&x) || !x) return "ERR RANGE";
        o->brightness = (uint8_t)x;
        orbit_changed(o, SET_LIGHT);
    } else if (eq(cmd,"INTERVAL")) {
        if (!uint_value(a,60,&x) || !orbit_interval((uint8_t)x)) return "ERR RANGE";
        o->log_minutes = (uint8_t)x;
        orbit_changed(o, SET_INTERVAL);
    } else if (eq(cmd,"LOG") || eq(cmd,"TAP") || eq(cmd,"RING") || eq(cmd,"OLED")) {
        bool enable = eq(a,"ON");
        if (!enable && !eq(a,"OFF")) return "ERR ARGS";
        if (eq(cmd,"LOG")) { o->log_enabled = enable; orbit_changed(o, SET_LOG); }
        else if (eq(cmd,"TAP")) { o->tap_enabled = enable; orbit_changed(o, SET_TAP); }
        else {
            bool ring = eq(cmd,"RING") ? enable : !o->ring_off;
            bool oled = eq(cmd,"OLED") ? enable : !o->oled_off;
            if (!ring && !oled) return "ERR DISPLAY";
            orbit_outputs(o,ring,oled);
        }
    } else if (eq(cmd,"UNIT")) {
        if (!eq(a,"C") && !eq(a,"F")) return "ERR ARGS";
        o->fahrenheit = eq(a,"F");
        orbit_changed(o, SET_UNIT);
    } else if (eq(cmd,"LEARN")) {
        for (x = 1; x <= 4; ++x) if (eq(a,ir_name(x))) break;
        if (x > 4) return "ERR KEY";
        o->learning = (uint8_t)x;
        o->learn_at = o->tick_at;
    } else if (eq(cmd,"IR") && eq(a,"CLEAR")) {
        for (unsigned i = 0; i < 4; ++i) o->ir_map[i] = 0;
        o->learning = 0;
        orbit_changed(o, SET_IR);
    } else if (a) return "ERR ARGS";
    else if (eq(cmd,"ZERO") || eq(cmd,"UNZERO")) {
        if (!orbit_zero(o,eq(cmd,"ZERO"))) return "ERR UNSTABLE";
    } else if (eq(cmd,"START")) {
        if (o->run == RUNNING) return "ERR STATE";
        o->run = RUNNING; o->page = TIMER_PAGE;
    } else if (eq(cmd,"PAUSE")) {
        if (o->run != RUNNING) return "ERR STATE";
        o->run = PAUSED;
    } else if (eq(cmd,"RESET") || eq(cmd,"NEXT")) {
        if (eq(cmd,"NEXT")) {
            if (o->run != READY) return "ERR STATE";
            o->on_break = !o->on_break;
        }
        o->run = READY;
        o->remaining_ms = orbit_duration(o);
    } else return "ERR COMMAND";
    o->starting = false;
    o->chime = o->feedback = false;
    return "OK";
}

static const char *media_error(const Lab *v) {
    return v->media==NOR_SCAN ? "ERR BUSY" : v->media==NOR_FOREIGN ? "ERR FOREIGN" : "ERR NOR";
}

static bool extra(Console *c, Orbit *o, Line *l, const char *cmd, const char *a, const char *b) {
    Lab *v=&o->lab;
    unsigned x,y;
    if (eq(cmd,"LAB")) {
        if (a) text(l,"ERR ARGS");
        else lab_status(l,v);
    } else if (eq(cmd,"ENERGY")) {
        if (!eq(a,"RESET") || b) text(l,"ERR ARGS");
        else { v->reset=true; v->energy=0; v->capped=false; text(l,"OK"); }
    } else if (eq(cmd,"PWM")) {
        bool off=eq(a,"OFF");
        if (off && !b) { x=0; y=0; }
        else if (off || !a || !b) { text(l,"ERR ARGS"); return true; }
        else if (!uint_value(a,20000,&x) || !x || !uint_value(b,100,&y)) {
            text(l,"ERR RANGE"); return true;
        }
        board_pwm(x,y);
        v->hz=(uint16_t)x;
        v->duty=(uint8_t)y;
        v->stop_pwm=false;
        text(l,"OK");
    } else if (eq(cmd,"CAPTURE")) {
        if (!a || b) text(l,"ERR ARGS");
        else if (!uint_value(a,10000,&x) || !lab_rate(x)) text(l,"ERR RANGE");
        else if (v->scope==WAVE_BUSY) text(l,"ERR BUSY");
        else {
            v->rate=(uint16_t)x;
            v->capture=true;
            v->scope=WAVE_BUSY;
            text(l,"OK PENDING");
        }
    } else if (eq(cmd,"WAVE")) {
        if (a) text(l,"ERR ARGS");
        else if (v->scope==WAVE_BUSY) text(l,"ERR BUSY");
        else if (v->scope!=WAVE_READY) text(l,"ERR SCOPE");
        else {
            c->stream=SCOPE_STREAM;
            c->pending=LAB_SAMPLES;
            c->delivered=0;
            v->streaming=true;
            text(l,"sample,t_us,a_raw,b_raw,a_mv,b_mv");
        }
    } else if (eq(cmd,"STORE")) {
        bool enable=eq(a,"ON");
        if ((!enable && !eq(a,"OFF")) || (enable != !!b)) text(l,"ERR ARGS");
        else if (enable && (!uint_value(b,3600,&x) || !x)) text(l,"ERR RANGE");
        else if (enable && v->media!=NOR_READY) text(l,media_error(v));
        else {
            if (enable) v->interval=(uint16_t)x;
            v->recording=enable;
            orbit_changed(o,SET_STORE);
            text(l,"OK");
        }
    } else if (eq(cmd,"HISTORY")) {
        x=eq(a,"ALL") ? NOR_CAPACITY : 120;
        if (b) text(l,"ERR ARGS");
        else if (a && !eq(a,"ALL") && (!uint_value(a,NOR_CAPACITY,&x) || !x)) text(l,"ERR RANGE");
        else if (v->media!=NOR_READY) text(l,media_error(v));
        else if (!archive_idle(medium)) text(l,"ERR BUSY");
        else if (!archive_start(medium,o,c,x)) text(l,"ERR NOR");
        else {
            c->stream=MEDIA_STREAM;
            text(l,"seq,date,time,rtc,uptime_ms,temp_c,rh_pct,pressure_pa,x_mg,y_mg,z_mg,adc,"
                   "bus_mv,current_ua,power_mw,energy_uwh,a_mv,b_mv,pwm_hz,duty_pct");
        }
    } else return false;
    return true;
}

static void command(Console *c, Orbit *o, Journal *j, Line *l) {
    char *words[3] = {NULL,NULL,NULL};
    unsigned count = 0;
    char *p = c->input;
    for (;;) {
        while (*p == ' ') ++p;
        if (!*p) break;
        if (count == 3) { text(l,"ERR ARGS"); return; }
        words[count++] = p;
        while (*p && *p != ' ') ++p;
        if (*p) *p++ = 0;
    }
    if (!count) return;
    const char *cmd = words[0], *a = words[1], *b = words[2];
    if (eq(cmd,"CANCEL") && !a) {
        j->exporting = false;
        close_stream(c,&o->lab);
        o->learning = 0;
        text(l,"OK CANCEL");
    } else if (eq(cmd,"PWM") && eq(a,"OFF") && !b) {
        /* A local stop always wins, even during a long HISTORY transfer.
           The incomplete export has no END marker and must be discarded. */
        j->exporting=false;
        close_stream(c,&o->lab);
        (void)extra(c,o,l,cmd,a,b);
    } else if (j->exporting || c->stream) text(l,"ERR EXPORT");
    else if (extra(c,o,l,cmd,a,b)) return;
    else if (eq(cmd,"HELP") && !a) {
        text(l,"OK HELP | STATUS | TIME [YYYY-MM-DD] HH:MM:SS | TIMER 1..90 1..30 | START | PAUSE | "
               "RESET | NEXT | LIGHT AUTO/1..5 | PAGE CLOCK/TIMER/AIR/LEVEL/LOG/DISPLAY/POWER/SCOPE/STORE | "
               "VIEW TEMP/RH/PRESS | UNIT C/F | ZERO | UNZERO | TAP ON/OFF | LOG ON/OFF | "
               "INTERVAL 1/5/15/30/60 | RING ON/OFF | OLED ON/OFF | CSV [1..496] | CANCEL | "
               "LEARN MODE/MINUS/PLUS/HOLD | IR [CLEAR] | LAB | ENERGY RESET | PWM | CAPTURE | WAVE | STORE | HISTORY");
    } else if (eq(cmd,"STATUS") && !a) status(l,o);
    else if (eq(cmd,"IR") && !a) ir_status(l,o);
    else if (eq(cmd,"CSV") && !b) {
        unsigned n = LOG_CAPACITY;
        if (a && (!uint_value(a,LOG_CAPACITY,&n) || !n)) text(l,"ERR RANGE");
        else if (journal_busy(j,o)) text(l,"ERR BUSY");
        else if (!begin_export(c,j,o,n)) text(l,"ERR EEPROM");
        else text(l,"seq,date,time,rtc,temp_c,rh_pct,pressure_pa,x_mg,y_mg,z_mg,adc");
    } else text(l,control(o,cmd,a,b));
}

void console_byte(Console *c, Orbit *o, Journal *j, uint8_t byte) {
    if (byte == '\n' || byte == '\r') {
        if (c->length || c->bad) {
            Line reply;
            reply.n = 0;
            c->input[c->length] = 0;
            if (c->bad) text(&reply,"ERR LINE");
            else command(c,o,j,&reply);
            if (reply.n) (void)finish(&reply);
            c->bad = false;
            c->length = 0;
        }
        return;
    }
    if (byte == '\t') byte = ' ';
    if (byte < 32 || byte > 126 || c->length >= sizeof c->input - 1u) {
        c->bad = true;
        return;
    }
    if (byte >= 'a' && byte <= 'z') byte = (uint8_t)(byte - 32);
    if (!c->bad) c->input[c->length++] = (char)byte;
}
