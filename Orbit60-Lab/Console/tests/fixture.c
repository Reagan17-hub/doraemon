/* Exercise the shipped parser, scheduler, EEPROM commits and CSV exporter.
 * Sensor values are synthetic. The firmware files are read-only. */
#include "test_pro.c"
#include <math.h>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

static void generate(Unit *u) {
    hardware();
    boot(u,0);
    u->o.date = (Date){2026,12,22};
    u->o.wall = 6*3600+9*60+36;
    u->o.sub_ms = 0;
    u->o.lis_ok = u->o.level_ok = u->o.stable = true;
    u->o.sht_ok = u->o.bmp_ok = true;
    u->j.logged_at = u->o.runtime_ms;
    for (unsigned i = 1; i <= LOG_CAPACITY; ++i) {
        Orbit *o = &u->o;
        double t = i / 4.0;
        double phase = (t-1.8) * 6.283185307179586/24;
        double ripple = sin(t*2.7) + .55*sin(t*4.3) + .4*sin(t*6.3);
        double day = sin(phase);
        double warm = exp(-.30*(t-105)*(t-105)) + .6*exp(-.22*(t-85)*(t-85));
        double window = exp(-.62*(t-99)*(t-99)) + .7*exp(-.42*(t-80)*(t-80));
        double air = 22.8 + 2.05*day + .49*cos(t*.65)+ .17*ripple + .22*sin(.12*t) + warm - .8*window;
        double rh = 52.1 - 6.8*sin(phase+.48) + 1.05*cos(t*.79) - .43*ripple + 4.2*window - 2*warm;
        double p = 1010.7 + 3.2*sin(.092*t-.5) + 1.58*cos(t*.231) + .4*sin(t*1.1) + .09*ripple;
        double w = t < 120 ? 0 : .5-.5*cos((t-120)*3.141592653589793/4);
        o->temp_centi = (int16_t)lround((air*(1-w)+23.64*w)*100);
        o->humidity_centi = (uint16_t)lround((rh*(1-w)+48.6*w)*100);
        o->pressure_pa = (uint32_t)lround((p*(1-w)+1013.2*w)*100);
        o->x_mg = (int16_t)(23+(int)(2*ripple)); o->y_mg = 966; o->z_mg = 258;
        o->roll10 = (int16_t)orbit_angle10(o->x_mg,o->y_mg);
        o->pitch10 = (int16_t)orbit_angle10(o->z_mg,o->y_mg);
        o->adc = (uint16_t)(2090+1470*day + 55*ripple);
        advance(u,u->j.logged_at + 900000u - o->runtime_ms - 1u);
        service(u,45,false);
        TEST(o->log_count == i && !journal_busy(&u->j,o));
    }
}

static void exchange(Unit *u,const char *s) {
    empty_output();
    send(u,s);
    send(u,"\r\n");
    if (u->o.save_now) orbit_saved(&u->o,true);
    for (unsigned i = 0; u->j.exporting && i <= LOG_CAPACITY+2; ++i) service(u,1,false);
    TEST(!u->j.exporting);
}

static void save(Unit *u,const char *request,const char *path) {
    exchange(u,request);
    FILE *f = fopen(path,"wb");
    TEST(f && fwrite(hw.output,1,hw.len,f)==hw.len && fclose(f)==0);
}

int main(int argc,char **argv) {
    Unit u;
    generate(&u);
    if (argc==1) {
        FILE *f = fopen("memory.bin","wb");
        TEST(f && fwrite(hw.ee,1,sizeof hw.ee,f)==sizeof hw.ee && fclose(f)==0);
        save(&u,"STATUS","status.txt");
        save(&u,"CSV 192","demo.txt");
        save(&u,"CSV","full.txt");
        return 0;
    }
    (void)argv;
#ifdef _WIN32
    _setmode(_fileno(stdout),_O_BINARY);
#endif
    char input[256];
    while (fgets(input,sizeof input,stdin)) {
        input[strcspn(input,"\r\n")] = 0;
        exchange(&u,input);
        (void)fwrite(hw.output,1,hw.len,stdout);
        putchar(30);
        fflush(stdout);
    }
    return 0;
}
