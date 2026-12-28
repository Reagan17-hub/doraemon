#include "pro.h"

const char *ir_name(unsigned i) {
    static const char *const names[] = {"OFF", "MODE", "MINUS", "PLUS", "HOLD"};
    return i <= 4u ? names[i] : "OFF";
}

/* Classic NEC only: address/inverse, command/inverse, in received byte order. */
bool ir_valid(uint32_t code) {
    return ((code ^ (code >> 8)) & 0x00ff00ffu) == 0x00ff00ffu;
}

/* TSOP38238 active-low output. Events describe the edge that ENDS the
   measured interval. The leading mark also resynchronizes a damaged frame.
   Short NEC repeat frames never contain a command and are discarded. */
uint32_t ir_edge(Infrared *ir, bool high_after, uint16_t us) {
    if (high_after && us >= 7800u && us <= 10200u) {
        *ir = (Infrared){.phase = 1};
    } else if (ir->phase == 1 && !high_after && us >= 3600u && us <= 5400u) {
        ir->phase = 2;
    } else if (ir->phase == 2 && high_after && us >= 320u && us <= 850u) {
        if (ir->count == 32u) {
            ir->phase = 0;
            return ir_valid(ir->bits) ? ir->bits : 0;
        }
        ir->phase = 3;
    } else if (ir->phase == 3 && !high_after &&
               ((us >= 320u && us <= 850u) || (us >= 1300u && us <= 2050u))) {
        unsigned shift = (24u - (ir->count & 24u)) + (ir->count & 7u);
        if (us > 1000u) ir->bits |= UINT32_C(1) << shift;
        ++ir->count;
        ir->phase = 2;
    } else {
        ir->phase = 0;
    }
    return 0;
}

void ir_receive(Orbit *o, uint32_t code) {
    static const Event keys[] = {MODE_TAP, MINUS, PLUS, MODE_HOLD};
    if (!ir_valid(code)) return;
    bool repeat = code == o->ir_last && elapsed(o->tick_at, o->ir_at) < 210u;
    o->ir_last = code;
    o->ir_at = o->tick_at;
    if (repeat) return;
    if (o->learning && o->learning <= 4u) {
        for (unsigned i = 0; i < 4; ++i) if (o->ir_map[i] == code) o->ir_map[i] = 0;
        o->ir_map[o->learning - 1u] = code;
        o->learning = 0;
        orbit_changed(o, SET_IR);
        return;
    }
    if (o->keys.stable || o->keys.raw) return;
    for (unsigned i = 0; i < 4; ++i) {
        if (o->ir_map[i] == code) {
            orbit_event(o, keys[i]);
            return;
        }
    }
}
