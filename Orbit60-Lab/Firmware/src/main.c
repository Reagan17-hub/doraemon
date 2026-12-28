#include "board.h"
#include "devices.h"
#include "outputs.h"
#include "lab.h"

static Orbit app;
static Panel panel;
static uint8_t frame[OLED_BYTES];
static Outputs outputs;
static Sensors sensors;
static Journal journal;
static Console console;
static LabSense sense;
static Archive archive;

int main(void) {
    bool pll_ok = board_init();
    uint32_t now = board_now();
    orbit_init(&app, now);
    console_attach(&archive);
    app.pll_fault = !pll_ok;
    panel_init(&panel, now);
    uint32_t read_at = now, adc_at = now, draw_at = now, panel_at = now;
    outputs_init(&outputs, now);
    for (;;) {
        board_watchdog();
        now = board_now();
        orbit_tick(&app, now);
        orbit_keys(&app, board_keys());
        uint32_t code = board_ir_code();
        if (code) ir_receive(&app, code);
        for (unsigned i = 0; i < 48 && board_console_room() >= 512; ++i) {
            uint8_t byte;
            if (!board_console_get(&byte)) break;
            console_byte(&console,&app,&journal,byte);
            if (app.save_now) break;
        }
        if (app.save_now) {
            orbit_saved(&app, rtc_set_full(app.wall,app.date));
            read_at = now + 125u;
        } else if (due(now, read_at) && app.rtc != RTC_SOFT) {
            uint32_t seconds = 0;
            Date date;
            RtcState status = rtc_read_full(&seconds,&date);
            orbit_sample_rtc(&app, status, seconds);
            if (app.rtc == RTC_VALID && app.wall == seconds) app.date = date;
            read_at = now + (status == RTC_VALID ? 125u : 1000u);
        }
        lab_inputs(&sense,&app);
        if (app.lab.scope!=WAVE_BUSY && due(now, adc_at)) {
            uint16_t sample;
            app.adc_fault = !board_adc(&sample);
            if (!app.adc_fault) orbit_ambient(&app, sample);
            adc_at = now + 50u;
        }
        now = board_now();
        orbit_tick(&app,now);
        outputs_service(&outputs, &app);
        bool used = sensors_service(&sensors,&app);
        if (!used) used = lab_meter(&sense,&app);
        /* Serialize both nonvolatile write sequences, including WIP/tWR.
           Keep ADC, LED, sensors and serial servicing independent. */
        if (!used && !archive_programming(&archive)) used = journal_service(&journal,&app);
        if (!journal_programming(&journal)) archive_service(&archive,&app);
        if (!used && board_console_room() >= 512) used = console_service(&console,&app,&journal);
        if (due(now, draw_at)) {
            orbit_draw(&app, frame);
            draw_at = now + 50u;
        }
        /* A 40-byte EEPROM transfer and an OLED block need not monopolize
           the same pass. Limit initial OLED deferral during the boot scan. */
        if (!used || elapsed(board_now(), now) < 4u || due(now,panel_at)) {
            panel_service(&panel, frame, orbit_show_oled(&app) ? orbit_level(&app) : 0, board_now());
            app.oled_present = panel.address != 0 && (!panel.initial || panel.suspended);
            panel_at = now + 14u;
        }
        board_watchdog();
        board_sleep();
    }
}
