#ifndef ORBIT_LAB_H
#define ORBIT_LAB_H
#include "pro.h"

enum { SCOPE_WAIT, SCOPE_DONE, SCOPE_ERROR };
/* The board and host models implement these transports. A capture is always
   exactly 2*LAB_SAMPLES halfwords. Only CS is shared across an SPI transfer. */
bool board_scope_begin(uint16_t *memory, unsigned rate);
unsigned board_scope_poll(void);
bool board_pair(uint16_t *a, uint16_t *b);
void board_pwm(unsigned hz, unsigned duty);
bool board_flash(uint8_t op, uint32_t address, const uint8_t *out, uint8_t *in, size_t n);

typedef struct {
    uint32_t at, due, last_at, pair_at, trigger_at;
    int32_t last_mw, fraction;
    int16_t raw;
    uint8_t phase;
    bool initialized, have_energy, running;
} LabSense;
typedef struct {
    uint32_t started, epoch, base, cursor, deadline, sent_at, index, first, expected;
    uint8_t map[NOR_SECTORS]; /* bits 5:0 = readable prefix, 6 = valid format, 7 = hold */
    uint8_t page[256], record[64];
    uint16_t scan, head, offset, next, interval, tried;
    uint8_t phase, after, cells;
    bool owned, scheduled, damaged;
} Archive;

uint16_t input_mv(uint16_t raw);
int32_t lab_power(uint16_t mv, int16_t shunt);
bool lab_meter(LabSense *s, Orbit *o);
void lab_inputs(LabSense *s, Orbit *o);
bool lab_rate(unsigned rate);
const char *scope_name(ScopeState state);
const char *media_name(MediaState state);
const char *meter_name(MeterState state);

typedef struct {
    Reading env;
    uint32_t uptime;
    uint16_t mv, a_mv, b_mv, hz;
    int16_t shunt;
    int32_t energy;
    uint8_t duty;
    bool have_sht, have_meter, have_pair, capped;
} LabRow;

void archive_service(Archive *a, Orbit *o);
bool archive_start(Archive *a, Orbit *o, Console *c, uint32_t n);
bool archive_row(Archive *a, Console *c, LabRow *row);
bool archive_idle(const Archive *a);
bool archive_programming(const Archive *a);
void console_attach(Archive *a);
#endif
