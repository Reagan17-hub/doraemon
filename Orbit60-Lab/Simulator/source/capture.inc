/*
 * Replay the real sensors_service() function in a separate reset instance.
 * One software tick per ms. Device responses model the same register subset
 * as the board tests. No SDA/SCL waveforms, electrical timing, DMA or IRQs.
 *
 * The first row contains record count, final valid flags (SHT/BMP/LIS), and
 * a truncation flag. The other rows are [ms, addr, nw, nr, ok, valid,
 * tx0..1, rx0..6, pad]. The limits are checked before touching a row.
 */
static struct {
    uint8_t rows[64][16];
    unsigned ms, mask, fault, sht_at, reset_at, standby_at, forced_at, lis_at;
    bool active, por, trig, osr, ctrl, ready;
} probe;
static unsigned probe_valid(const Orbit *v) {
    return (v->sht_ok?1u:0u)|(v->bmp_ok?2u:0u)|(v->lis_ok?4u:0u);
}
static bool probe_response(uint8_t addr, const uint8_t *tx, size_t nw, uint8_t *rx, size_t nr) {
    unsigned reg=nw?tx[0]:0xffu;
    unsigned ms=probe.ms;
    if (addr==0x44 && (probe.mask&1u)) {
        if (nw==1 && !nr && reg==0xfd) {probe.sht_at=ms;return true;}
        if (!nw && nr==6 && probe.sht_at && ms-probe.sht_at>=10) {
            memcpy(rx,env_bytes,6);return true;
        }
    } else if (addr==0x46 && (probe.mask&2u)) {
        if (nw==1 && nr) {
            if (reg==0x01 && nr==1) {rx[0]=probe.fault==3?0x51:0x50;return true;}
            if (reg==0x28 && nr==1) {rx[0]=3;return true;}
            if (reg==0x27 && nr==2) {
                if (ms-probe.reset_at<3) return false;
                rx[1]=3;
                if (probe.por) {
                    rx[0]=0x10;
                    probe.por=false;
                } else {
                    probe.ready=probe.forced_at && probe.trig && probe.fault!=2 &&
                        ms-probe.forced_at>=(probe.fault==1?23u:12u);
                    rx[0]=probe.ready?1:0;
                }
                return true;
            }
            if (reg==0x14 && nr==2) {
                rx[0]=probe.fault==4?0x3d:0x35;
                rx[1]=probe.trig?1:0;return true;
            }
            if (reg==0x20 && nr==3 && probe.ready) {
                memcpy(rx,env_bytes+6,3);probe.ready=false;return true;
            }
        } else if (nw==2 && !nr) {
            if (reg==0x7e && tx[1]==0xb6) {
                probe.reset_at=ms;probe.por=true;probe.trig=false;
                probe.osr=probe.ready=false;
                probe.standby_at=probe.forced_at=0;return true;
            }
            if (reg==0x37 && tx[1]==0xf0 && !probe.por) {
                probe.standby_at=ms;return true;
            }
            if (reg==0x15 && tx[1]==1 && probe.standby_at && ms-probe.standby_at>=3) {
                probe.trig=true;return true;
            }
            if (reg==0x36 && tx[1]==0x58) { probe.osr=true;return true; }
            if (reg==0x37 && tx[1]==0xf2 && probe.osr) { probe.forced_at=ms;return true; }
        }
    } else if (addr==0x18 && (probe.mask&4u)) {
        if (nw==1 && nr==1 && reg==0x0f) {rx[0]=0x33;return true;}
        if (nw==2 && !nr && reg==0x23 && tx[1]==0x88) { probe.ctrl=true;return true; }
        if (nw==2 && !nr && reg==0x20 && tx[1]==0x57) { probe.lis_at=ms;return true; }
        if (nw==1 && nr==7 && reg==0xa7 && probe.ctrl && probe.lis_at) {
            rx[0]=(ms-probe.lis_at>=80)?8:0;
            const int16_t mg[3]={ax,ay,az};
            for (unsigned i=0;i<3;i++) {
                uint16_t v=(uint16_t)((int32_t)mg[i]*16);
                rx[1+2*i]=(uint8_t)v;rx[2+2*i]=(uint8_t)(v>>8);
            }
            return true;
        }
    }
    return false;
}
static bool probe_io(uint8_t addr, const uint8_t *tx, size_t nw, uint8_t *rx, size_t nr) {
    uint8_t *header=probe.rows[0];
    if (header[0]>=63 || nw>2 || nr>7 || (nw&&!tx) || (nr&&!rx)) {
        header[2]=1;return false;
    }
    uint8_t *e=probe.rows[++header[0]];
    e[0]=(uint8_t)probe.ms;e[1]=addr;e[2]=(uint8_t)nw;e[3]=(uint8_t)nr;
    if(nw)memcpy(e+6,tx,nw);
    bool ok=probe_response(addr,tx,nw,rx,nr);
    e[4]=ok?1:0;
    if(ok&&nr)memcpy(e+8,rx,nr);
    return ok;
}
API(capture) const uint8_t *sim_capture(unsigned mask,unsigned fault) {
    Orbit v;
    Sensors s={0};
    memset(&probe,0,sizeof(probe));
    probe.active=true;probe.mask=mask;probe.fault=fault;
    orbit_init(&v,0);
    for (unsigned i=0;i<=128;i++) {
        probe.ms=i;
        orbit_tick(&v,i);
        uint8_t count=probe.rows[0][0];
        (void)sensors_service(&s,&v);
        if(probe.rows[0][0]!=count) probe.rows[count+1][5]=(uint8_t)probe_valid(&v);
    }
    probe.rows[0][1]=(uint8_t)probe_valid(&v);
    probe.active=false;
    return probe.rows[0];
}
