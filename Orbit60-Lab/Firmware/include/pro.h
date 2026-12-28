#ifndef ORBIT_PRO_H
#define ORBIT_PRO_H
#include "orbit.h"

/* The three board-level transports have no libc dependencies. A write + read
   is a single I2C transaction with repeated START. console_send is all-or-none. */
bool aux_transfer(uint8_t addr, const uint8_t *tx, size_t len, uint8_t *rx, size_t n);
bool console_send(const char *text, size_t n);

typedef struct {
    uint32_t next_sht, next_bmp, next_lis, sampled_at, steady_at, hit_at, lock_at;
    int16_t px, py, pz;
    bool initialized, have_xyz, steady, first_hit, pressed, locked;
    uint8_t sht_phase, bmp_phase, lis_phase;
    uint32_t bmp_at;
} Sensors;
bool sensors_service(Sensors *s, Orbit *o);
void sensors_xyz(Sensors *s, Orbit *o, int16_t x, int16_t y, int16_t z); /* board axes, mg */
void sensors_no_xyz(Sensors *s, Orbit *o);
bool sensors_sht(Orbit *o, const uint8_t sample[6]);
bool sensors_bmp(Orbit *o, const uint8_t sample[3]);

enum { CONFIG_PAGES = 16, RECORD_BYTES = 40 };
typedef struct {
    uint32_t seq, wall, pressure_pa;
    Date date;
    int16_t temp_centi, x_mg, y_mg, z_mg;
    uint16_t humidity_centi, adc;
    RtcState rtc;
    bool have_time, have_pressure, have_xyz, have_adc;
} Reading;

typedef struct {
    uint8_t valid[LOG_CAPACITY / 8], config[RECORD_BYTES], record[RECORD_BYTES];
    uint32_t config_seq, log_seq, ready_at, config_at, logged_at, revision;
    uint32_t checked_at;
    uint16_t index, log_head, target;
    uint8_t config_head, phase, last_interval;
    bool initialized, applied, have_config, writing_config, config_written;
    bool exporting, interval_enabled, after_write, waiting;
    uint8_t reserved[(CONFIG_PAGES + LOG_CAPACITY)/8];
    uint16_t config_valid;
} Journal;
/* Initialize Sensors, Journal, Console and Infrared with {0}. One aux transfer
   per service call at most. No service call spins on a measurement or tWR. */
bool journal_service(Journal *j, Orbit *o);
bool journal_programming(const Journal *j);
bool journal_busy(const Journal *j, const Orbit *o);
bool journal_read(Journal *j, uint16_t slot, Reading *r);
void journal_fault(Journal *j, Orbit *o);

typedef struct {
    char input[80];
    uint16_t cursor, left, sent;
    uint8_t length;
    bool bad;
    uint8_t stream;
    uint32_t pending, delivered, slot;
} Console;
/* Caller must have at least 512 bytes free in the send queue before byte/service.
   Feed 0xFF to poison the current line after transport corruption. */
void console_byte(Console *c, Orbit *o, Journal *j, uint8_t byte);
bool console_service(Console *c, Orbit *o, Journal *j);

typedef struct { uint32_t bits; uint8_t phase, count; } Infrared;
uint32_t ir_edge(Infrared *ir, bool high_after, uint16_t delta_us);
bool ir_valid(uint32_t code);
void ir_receive(Orbit *o, uint32_t code);
const char *ir_name(unsigned index);

#endif
