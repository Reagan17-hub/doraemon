#include "lab.h"

/* INA226 A1=A0=0. Single shot averages four 1.1 ms shunt/bus pairs.
   The triggered mode holds both result registers between transactions.
   Read shunt + bus directly, independent of the calibration register. */
enum { INA_ADDR=0x40, READ_MAKER, READ_DIE, TRIGGER, CHECK_READY, SHUNT, BUS };

const char *scope_name(ScopeState s) {
    static const char *const names[]={"EMPTY","BUSY","READY","FAIL"};
    return (unsigned)s < 4 ? names[s] : "FAIL";
}
const char *media_name(MediaState s) {
    static const char *const names[]={"SCAN","READY","FOREIGN","LOST","ERROR"};
    return (unsigned)s < 5 ? names[s] : "ERROR";
}
const char *meter_name(MeterState s) {
    return s == INA_OK ? "OK" : s == INA_SAT ? "SAT" : "LOST";
}

static bool reg16(uint8_t reg, uint16_t *v) {
    uint8_t rx[2];
    if (!aux_transfer(INA_ADDR,&reg,1,rx,2)) return false;
    *v = (uint16_t)(rx[0]*256u + rx[1]);
    return true;
}

int32_t lab_power(uint16_t mv, int16_t shunt) {
    /* Shunt LSB = 2.5 uV / 0.100 ohm = 25 uA. Intermediate magnitude
       <= 40959*32768, including both signs of the shunt register. */
    int32_t v = (int32_t)mv * shunt;
    return (v + (v < 0 ? -20000 : 20000))/40000;
}

static void integrate(LabSense *s, Orbit *o) {
    Lab *v = &o->lab;
    uint32_t dt = elapsed(o->runtime_ms, s->last_at);
    if (s->have_energy && dt <= 500 && !v->capped) {
        /* Trapezoidal integration. 2 * 3600 mW ms / uWh. Keep the signed
           sub-uWh remainder so small loads integrate faithfully over time. */
        int32_t area = (s->last_mw + v->mw) * (int32_t)dt + s->fraction;
        int32_t change = area / 7200;
        s->fraction = area % 7200;
        if (change > 0 && v->energy > INT32_MAX - change) {
            v->energy = INT32_MAX;
            v->capped = true;
        } else if (change < 0 && v->energy < -INT32_MAX - change) {
            v->energy = -INT32_MAX;
            v->capped = true;
        } else v->energy += change;
    }
    s->last_at = o->runtime_ms;
    s->last_mw = v->mw;
    s->have_energy = true;
}

bool lab_meter(LabSense *s, Orbit *o) {
    Lab *v = &o->lab;
    uint32_t now = o->tick_at;
    if (v->reset) {
        v->energy=0;
        v->reset=v->capped=s->have_energy=false;
        s->fraction=0;
    }
    if (!s->initialized) {
        s->initialized=true;
        s->phase=READ_MAKER;
        s->due=now;
    }
    if (v->meter == INA_OK && elapsed(o->runtime_ms,s->last_at)>500) {
        v->meter=INA_LOST;
        s->have_energy=false;
    }
    if (!due(now,s->due)) return false;
    uint16_t r;
    switch (s->phase) {
    case READ_MAKER:
        if (reg16(0xfe,&r) && r==0x5449u) { s->phase=READ_DIE; return true; }
        break;
    case READ_DIE:
        if (reg16(0xff,&r) && (r==0x2260u || r==0x2261u)) {
            s->phase=TRIGGER;
            return true;
        }
        break;
    case TRIGGER: {
        static const uint8_t start[] = {0,0x43,0x23};
        if (!aux_transfer(INA_ADDR,start,3,NULL,0)) break;
        s->phase=CHECK_READY;
        s->trigger_at=now;
        s->due=now+12u;
        return true;
    }
    case CHECK_READY:
        if (elapsed(now,s->trigger_at)>60 || !reg16(6,&r)) break;
        if (r & 8u) s->phase=SHUNT;
        else s->due=now+3u;
        return true;
    case SHUNT:
        if (!reg16(1,&r)) break;
        s->raw=(int16_t)r;
        s->phase=BUS;
        return true;
    case BUS:
        if (!reg16(2,&r) || elapsed(now,s->trigger_at)>100) break;
        if (r>28800u || s->raw==INT16_MIN || s->raw==INT16_MAX) {
            v->meter=INA_SAT;
            s->have_energy=false;
        } else {
            v->meter=INA_OK;
            v->mv=(uint16_t)((5u*r+2u)/4u);
            v->shunt=s->raw;
            v->mw=lab_power(v->mv,v->shunt);
            integrate(s,o);
        }
        s->due=s->trigger_at+100u;
        s->phase=TRIGGER;
        return true;
    }
    s->phase=READ_MAKER;
    s->due=now+1000u;
    s->have_energy=false;
    v->meter=INA_LOST;
    return true;
}

uint16_t input_mv(uint16_t raw) {
    return (uint16_t)(((uint32_t)raw*6600u+2047u)/4095u);
}

bool lab_rate(unsigned rate) {
    return rate==100 || rate==500 || rate==2000 || rate==10000;
}

void lab_inputs(LabSense *s, Orbit *o) {
    Lab *v = &o->lab;
    if (v->stop_pwm) {
        board_pwm(0,0);
        v->duty=0;
        v->hz=0;
        v->stop_pwm=false;
    }
    if (v->capture) {
        v->capture=false;
        s->running=lab_rate(v->rate) && board_scope_begin(v->wave,v->rate);
        v->scope=s->running ? WAVE_BUSY : WAVE_FAIL;
    }
    if (s->running) {
        unsigned state=board_scope_poll();
        if (state==SCOPE_WAIT) return;
        s->running=false;
        v->scope=state==SCOPE_DONE ? WAVE_READY : WAVE_FAIL;
        if (v->scope==WAVE_READY) {
            for (unsigned i=0;i<2*LAB_SAMPLES;++i)
                if (v->wave[i]>4095) v->scope=WAVE_FAIL;
        }
    }
    if (!v->have_pair || elapsed(o->tick_at,s->pair_at)>=200) {
        if (!v->have_pair && s->at && elapsed(o->tick_at,s->pair_at)<200) return;
        uint16_t a,b;
        v->have_pair=board_pair(&a,&b);
        if (v->have_pair) {
            v->a_mv=input_mv(a);
            v->b_mv=input_mv(b);
        }
        s->pair_at=o->tick_at;
        s->at=1;
    }
}
