#include "lab.h"

/* W25Q128JV, 4096 sectors x 4 KiB. One immutable 64-byte sector header and
   63 aligned 64-byte records per sector. No in-place rewrite or chip erase.
   Numbers are little endian on the medium, addresses MSB first on the wire.
   Every successful command is followed by status polling in another pass.
   No erase can start until the target sector has been checked end-to-end. */
enum { CMD_ID=0x9f, SR1=5, SR2=0x35, WREN=6, WRDI=4, READ=3, PP=2, ERASE=0x20,
       ID_OK=0xef4018, SLOT=64, SECTOR=4096, PAGE=256, MASK=NOR_SECTORS-1,
       OWN=64, HOLD=128, COUNT=63 };
enum { START, PROBE, IDENTIFY, HEADER, TAIL, PREFIX, CLEAN, IDLE, NEXT,
       EXAMINE, OPEN, WRITE, WAIT_BUSY, ERASED, VERIFY_HEADER, VERIFY_DATA, STOP };
enum { TIME_OK=1, SHT_OK=2, BMP_OK=4, LIS_OK=8, ADC_OK=16, VOLT_OK=32, PAIR_OK=64, SATURATED=128 };
_Static_assert(NOR_SECTORS * SECTOR == 16u*1024*1024, "W25Q128 capacity");
_Static_assert((NOR_PER_SECTOR+1)*SLOT == SECTOR && PAGE % SLOT == 0, "record alignment");

static uint16_t rd16(const uint8_t *p) {
    return (uint16_t)(p[0]+256u*p[1]);
}
static uint32_t rd32(const uint8_t *p) {
    return rd16(p) | ((uint32_t)rd16(p+2)<<16);
}
static void put16(uint8_t *p,uint16_t a) {
    p[0]=(uint8_t)a;
    p[1]=(uint8_t)(a>>8);
}
static void put32(uint8_t *p,uint32_t a) {
    put16(p,(uint16_t)a);
    put16(p+2,(uint16_t)(a>>16));
}
static uint32_t checksum(const uint8_t *p) {
    /* Standard CRC-32/ISO-HDLC over octets [0,60). */
    uint32_t c=0xffffffffu;
    for (unsigned i=0;i<60;++i) {
        c^=p[i];
        for (unsigned j=0;j<8;++j)
            c=(c>>1)^((c&1) ? 0xedb88320u : 0u);
    }
    return ~c;
}
static bool empty(const uint8_t *p,unsigned bytes) {
    while (bytes--) if (*p++!=0xffu) return false;
    return true;
}
static bool equal(const uint8_t *p,const uint8_t *q,unsigned bytes) {
    while (bytes--) if (*p++!=*q++) return false;
    return true;
}
static bool readable_header(const uint8_t *p,unsigned sector) {
    static const uint8_t tag[8]={'O','6','L','A','B',1,64,63};
    if (!equal(p,tag,8) || (rd32(p+8)&MASK)!=sector || rd32(p+60)!=checksum(p)) return false;
    for (unsigned i=16;i<60;++i) if (p[i]) return false;
    return true;
}
static void make_header(uint8_t *p,uint32_t epoch,uint32_t base) {
    for (unsigned i=0;i<SLOT;++i) p[i]=0;
    p[0]='O'; p[1]='6'; p[2]='L'; p[3]='A'; p[4]='B'; p[5]=1;
    p[6]=SLOT; p[7]=COUNT;
    put32(p+8,epoch);
    put32(p+12,base);
    put32(p+60,checksum(p));
}
static void snapshot(uint8_t *p,const Orbit *o) {
    const Lab *v=&o->lab;
    for (unsigned i=0;i<SLOT;++i) p[i]=0;
    p[0]='L'; p[1]='C'; p[2]=1;
    p[3]=(uint8_t)((o->time_known ? TIME_OK : 0) | (o->sht_ok ? SHT_OK : 0) |
        (o->bmp_ok ? BMP_OK : 0) | (o->lis_ok ? LIS_OK : 0) |
        (o->adc_seen && !o->adc_fault ? ADC_OK : 0) | (v->meter==INA_OK ? VOLT_OK : 0) |
        (v->have_pair ? PAIR_OK : 0) | (v->capped ? SATURATED : 0));
    put32(p+4,v->last+1u);
    put32(p+8,o->runtime_ms);
    p[12]=(uint8_t)o->rtc;
    if (o->time_known) {
        if (valid_date(o->date)) {
            p[13]=(uint8_t)(o->date.year-2000u);
            p[14]=o->date.month;
            p[15]=o->date.day;
        }
        put32(p+16,o->wall);
    }
    if (o->sht_ok) {
        put16(p+20,(uint16_t)o->temp_centi);
        put16(p+22,o->humidity_centi);
    }
    if (o->bmp_ok) put32(p+24,o->pressure_pa);
    if (o->lis_ok) {
        put16(p+28,(uint16_t)o->x_mg);
        put16(p+30,(uint16_t)o->y_mg);
        put16(p+32,(uint16_t)o->z_mg);
    }
    if (p[3]&ADC_OK) put16(p+34,o->adc);
    if (v->meter==INA_OK) {
        put16(p+36,v->mv);
        put16(p+38,(uint16_t)v->shunt);
    }
    put32(p+40,(uint32_t)v->energy);
    if (v->have_pair) {
        put16(p+44,v->a_mv);
        put16(p+46,v->b_mv);
    }
    put16(p+48,v->hz);
    p[50]=v->duty;
    /* p[51] remains zero. The physical slot token catches stale reads. */
}
static void locate(uint8_t *p, uint32_t epoch, unsigned slot) {
    put32(p+52,epoch);
    put32(p+56,slot);
    put32(p+60,checksum(p));
}
static bool row_ok(const uint8_t *p,uint32_t epoch,unsigned slot,uint32_t seq) {
    if (p[0]!='L' || p[1]!='C' || p[2]!=1 || rd32(p+4)!=seq || rd32(p+52)!=epoch ||
        rd32(p+56)!=slot || rd32(p+60)!=checksum(p) || p[51]) return false;
    uint8_t f=p[3];
    if (p[12]>RTC_SOFT || p[13]>=100 || rd32(p+16)>=86400) return false;
    if (f&TIME_OK) {
        if (p[12]==RTC_UNSET) return false;
        if ((p[13]||p[14]||p[15]) && !valid_date((Date){(uint16_t)(2000+p[13]),p[14],p[15]}))
            return false;
    } else if (p[12]==RTC_SOFT || p[12]==RTC_VALID || p[13] || p[14] || p[15] || rd32(p+16))
        return false;
    int16_t temp=(int16_t)rd16(p+20), shunt=(int16_t)rd16(p+38);
    uint32_t pa=rd32(p+24);
    if (f&SHT_OK ? temp < -4000 || temp > 12500 || rd16(p+22)>10000 : rd32(p+20)!=0) return false;
    if (f&BMP_OK ? pa<30000 || pa>125000 : pa!=0) return false;
    for (unsigned k=28;k<=32;k+=2) {
        int16_t mg=(int16_t)rd16(p+k);
        if (f&LIS_OK ? mg < -2048 || mg > 2048 : mg!=0) return false;
    }
    if (f&ADC_OK ? rd16(p+34)>4095 : rd16(p+34)!=0) return false;
    if (f&VOLT_OK ? rd16(p+36)>36000 || shunt==INT16_MIN || shunt==INT16_MAX : rd32(p+36)!=0)
        return false;
    if (f&PAIR_OK ? rd16(p+44)>6600 || rd16(p+46)>6600 : rd32(p+44)!=0) return false;
    int32_t energy=(int32_t)rd32(p+40);
    if (energy==INT32_MIN || ((f&SATURATED) && energy!=INT32_MAX && energy!=-INT32_MAX)) return false;
    return rd16(p+48)<=20000 && p[50]<=100 && (rd16(p+48) || !p[50]);
}
static __attribute__((noinline)) void decode_environment(const uint8_t *p,Reading *env) {
    uint8_t f=p[3];
    *env=(Reading){
        .seq=rd32(p+4),.rtc=(RtcState)p[12],
        .date={p[14] ? (uint16_t)(2000+p[13]) : 0,p[14],p[15]},
        .wall=rd32(p+16),.temp_centi=(int16_t)rd16(p+20),.humidity_centi=rd16(p+22),
        .pressure_pa=rd32(p+24),.x_mg=(int16_t)rd16(p+28),.y_mg=(int16_t)rd16(p+30),
        .z_mg=(int16_t)rd16(p+32),.adc=rd16(p+34),.have_time=(f&TIME_OK)!=0,
        .have_pressure=(f&BMP_OK)!=0,.have_xyz=(f&LIS_OK)!=0,.have_adc=(f&ADC_OK)!=0
    };
}
static void decode(const uint8_t *p,LabRow *r) {
    uint8_t f=p[3];
    *r=(LabRow){
        .uptime=rd32(p+8),.mv=rd16(p+36),.shunt=(int16_t)rd16(p+38),
        .energy=(int32_t)rd32(p+40),.a_mv=rd16(p+44),.b_mv=rd16(p+46),
        .hz=rd16(p+48),.duty=p[50],.have_sht=(f&SHT_OK)!=0,
        .have_meter=(f&VOLT_OK)!=0,.have_pair=(f&PAIR_OK)!=0,.capped=(f&SATURATED)!=0
    };
    decode_environment(p,&r->env);
}

static bool command(uint8_t op,uint8_t *value,size_t n) {
    return board_flash(op,0,NULL,value,n);
}
static bool fetch(uint32_t addr,uint8_t *p,size_t n) {
    return board_flash(READ,addr,NULL,p,n);
}
static uint32_t id_read(void) {
    uint8_t id[3];
    if (!command(CMD_ID,id,3)) return 0;
    return ((uint32_t)id[0]<<16) | ((uint32_t)id[1]<<8) | id[2];
}
static bool start_write(Archive *a,uint32_t now,uint32_t addr,const uint8_t *payload,unsigned after) {
    uint8_t s;
    if (id_read()!=ID_OK || !command(SR1,&s,1) || (s&0x1fu) ||
        !command(SR2,&s,1) || (s&0xc0u) || !command(WREN,NULL,0)) return false;
    if (!command(SR1,&s,1) || (s&3u)!=2u ||
        !board_flash(payload ? PP : ERASE,addr,payload,NULL,payload ? SLOT : 0u)) {
        (void)command(WRDI,NULL,0);
        return false;
    }
    a->deadline=now+(payload ? 25u : 750u);
    a->phase=WAIT_BUSY;
    a->after=(uint8_t)after;
    return true;
}

static void fault(Archive *a,Lab *v,MediaState why) {
    v->media=why;
    a->phase=STOP;
}
bool archive_idle(const Archive *a) { return a && a->phase==IDLE; }
bool archive_programming(const Archive *a) { return a->phase>=NEXT && a->phase<=VERIFY_DATA; }

static void remember(Archive *a, Lab *v) {
    unsigned sector=a->scan;
    a->map[sector]=(uint8_t)(OWN | (a->damaged ? HOLD : 0) | a->cells);
    if (a->damaged) ++v->bad;
    v->count+=a->cells;
    if (!a->owned || (a->index!=a->epoch && a->index-a->epoch < 0x80000000u)) {
        a->head=(uint16_t)sector;
        a->base=a->first;
        a->epoch=a->index;
        a->owned=true;
    }
    ++a->scan;
    a->phase=HEADER;
}

/* Recover the valid prefix of a partially written sector. A damaged suffix
   is quarantined; it is never reused by automatic erasure. */
static bool inspect(Archive *a, bool recovering) {
    for (unsigned k=0;k<PAGE;k+=SLOT) {
        unsigned i=(a->offset+k)/SLOT;
        if (!i) continue;
        uint8_t *q=a->page+k;
        if (empty(q,SLOT)) continue;
        if (i==a->cells+1u && row_ok(q,a->index,i,a->first+i)) ++a->cells;
        else if (!recovering) return false;
        else a->damaged=true;
    }
    return true;
}

void archive_service(Archive *a, Orbit *o) {
    Lab *v=&o->lab;
    uint32_t now=o->tick_at;
    uint8_t *q=a->page, sr;
    uint32_t address;
    switch (a->phase) {
    case START:
        a->started=now;
        a->phase=PROBE;
        return;
    case PROBE:
        /* The NOR may still be finishing an erase when only the MCU reset. */
        if (elapsed(now,a->started)<20) return;
        if (!command(SR1,&sr,1) || sr==0xff) { fault(a,v,NOR_LOST); return; }
        if (sr&1u) {
            if (elapsed(now,a->started)>1000) fault(a,v,NOR_ERROR);
            return;
        }
        a->phase=IDENTIFY;
        return;
    case IDENTIFY:
        v->id=id_read();
        if (v->id!=ID_OK) { fault(a,v,NOR_LOST); return; }
        if (!command(SR1,&sr,1) || ((sr&2u) && !command(WRDI,NULL,0))) break;
        a->phase=HEADER;
        return;
    case HEADER:
        if (a->scan==NOR_SECTORS) {
            if (!a->owned && v->bad) { fault(a,v,NOR_FOREIGN); return; }
            a->scan=0;
            v->last=a->owned ? a->base+(a->map[a->head]&COUNT) : 0;
            a->expected=v->last;
            a->damaged=false;
            a->phase=CLEAN;
            return;
        }
        if (!fetch(a->scan*SECTOR,q,SLOT)) break;
        if (empty(q,SLOT)) { ++a->scan; return; }
        if (!readable_header(q,a->scan)) {
            a->map[a->scan++]=HOLD;
            ++v->bad;
            return;
        }
        a->index=rd32(q+8);
        a->first=rd32(q+12);
        a->damaged=false;
        a->phase=TAIL;
        return;
    case TAIL:
        if (!fetch(a->scan*SECTOR+COUNT*SLOT,q,SLOT)) break;
        if (row_ok(q,a->index,COUNT,a->first+COUNT)) {
            /* Completed sectors are checked again row by row on export and
               before rolling over. No boot-time claim about interior bytes. */
            a->cells=COUNT;
            remember(a,v);
        } else {
            a->offset=0;
            a->cells=0;
            a->phase=PREFIX;
        }
        return;
    case PREFIX:
        if (!fetch(a->scan*SECTOR+a->offset,q,PAGE)) break;
        (void)inspect(a,true);
        a->offset+=PAGE;
        if (a->offset==SECTOR) remember(a,v);
        return;
    case CLEAN:
        /* Walk back from the newest header. A torn older sector must
           never block export of the newer, contiguous suffix. Preserve
           unlinked sectors in place and keep them out of future erases. */
        while (a->scan<NOR_SECTORS) {
            unsigned distance=a->scan++;
            unsigned i=(a->head-distance)&MASK;
            uint8_t flags=a->map[i];
            if (!(flags&OWN)) continue;
            if (!a->damaged) {
                if (!fetch(i*SECTOR,q,SLOT) || !readable_header(q,i)) {
                    fault(a,v,NOR_ERROR);
                    return;
                }
                if (rd32(q+8)==a->epoch-distance && rd32(q+12)+(flags&COUNT)==a->expected) {
                    a->expected=rd32(q+12);
                    return;
                }
                a->damaged=true;
            }
            v->count-=flags&COUNT;
            if (!(flags&HOLD)) ++v->bad;
            a->map[i]=HOLD;
        }
        v->media=NOR_READY;
        a->phase=IDLE;
        return;
    case IDLE: {
        if (!v->recording) { a->scheduled=false; return; }
        if (!a->scheduled || a->interval!=v->interval) {
            a->interval=v->interval;
            a->sent_at=o->runtime_ms;
            a->scheduled=true;
        }
        uint32_t period=a->interval*1000u;
        uint32_t dt=elapsed(o->runtime_ms,a->sent_at);
        if (!period || dt<period) return;
        unsigned slots=dt/period;
        a->sent_at+=slots*period;
        v->dropped+=slots-1u;
        if (v->streaming) { ++v->dropped; return; }
        snapshot(a->record,o);
        if (a->owned && !(a->map[a->head]&HOLD) && (a->map[a->head]&COUNT)<COUNT)
            a->phase=WRITE;
        else {
            a->tried=0;
            a->phase=NEXT;
        }
        return;
    }
    case NEXT: {
        if (a->tried>=NOR_SECTORS-(unsigned)a->owned) break;
        a->index=a->owned ? a->epoch+1u+a->tried : a->tried;
        ++a->tried;
        a->next=(uint16_t)(a->index&MASK);
        uint8_t prior=a->map[a->next];
        if (prior&HOLD) {
            v->count-=prior&COUNT;
            a->map[a->next]=HOLD;
            return;
        }
        a->offset=0;
        a->cells=0;
        a->phase=EXAMINE;
        return;
    }
    case EXAMINE: {
        /* Every byte in a virgin sector must be erased. For a recycled
           sector require the previous generation, intact prefix, valid CRCs
           and erased spare space. Refuse unrecognised content. */
        address=a->next*SECTOR;
        if (!fetch(address+a->offset,q,PAGE)) break;
        if (!(a->map[a->next]&OWN)) {
            if (!empty(q,PAGE)) {
                if (!a->owned) { fault(a,v,NOR_FOREIGN); return; }
                a->map[a->next]=HOLD;
                ++v->bad;
                a->phase=NEXT;
                return;
            }
            a->offset+=PAGE;
            if (a->offset==SECTOR) a->phase=OPEN;
            return;
        }
        if (!a->offset) {
            if (!readable_header(q,a->next) || rd32(q+8)!=a->index-NOR_SECTORS) break;
            a->first=rd32(q+12);
        }
        a->index-=NOR_SECTORS;
        bool consistent=inspect(a,false);
        a->index+=NOR_SECTORS;
        if (!consistent) break;
        a->offset+=PAGE;
        if (a->offset<SECTOR) return;
        if (a->cells!=(a->map[a->next]&COUNT)) break;
        if (!start_write(a,now,address,NULL,ERASED)) break;
        v->count-=a->cells;
        a->map[a->next]=0;
        a->offset=0;
        return;
    }
    case ERASED:
        if (!fetch(a->next*SECTOR+a->offset,q,PAGE) || !empty(q,PAGE)) break;
        a->offset+=PAGE;
        if (a->offset==SECTOR) a->phase=OPEN;
        return;
    case OPEN:
        make_header(q,a->index,v->last);
        if (!start_write(a,now,a->next*SECTOR,q,VERIFY_HEADER)) break;
        return;
    case VERIFY_HEADER:
        if (!fetch(a->next*SECTOR,q,SLOT) || !readable_header(q,a->next) ||
            rd32(q+8)!=a->index || rd32(q+12)!=v->last) break;
        a->owned=true;
        a->epoch=a->index;
        a->base=v->last;
        a->head=a->next;
        a->map[a->head]=OWN;
        a->phase=WRITE;
        return;
    case WRITE: {
        unsigned slot=(a->map[a->head]&COUNT)+1u;
        if (slot>COUNT || (a->map[a->head]&~COUNT)!=OWN || v->last+1u!=a->base+slot) break;
        a->cursor=a->head*SECTOR+slot*SLOT;
        locate(a->record,a->epoch,slot);
        if (!fetch(a->cursor,q,SLOT) || !empty(q,SLOT)) break;
        if (!start_write(a,now,a->cursor,a->record,VERIFY_DATA)) break;
        return;
    }
    case WAIT_BUSY:
        if (!command(SR1,&sr,1)) break;
        if (sr&1u) {
            if (due(now,a->deadline)) break;
        } else if (sr&2u) break;
        else a->phase=a->after;
        return;
    case VERIFY_DATA:
        if (!fetch(a->cursor,q,SLOT) || !equal(q,a->record,SLOT) ||
            !row_ok(q,a->epoch,(a->map[a->head]&COUNT)+1u,v->last+1u)) break;
        ++a->map[a->head];
        ++v->last;
        ++v->count;
        a->phase=IDLE;
        return;
    case STOP:
        return;
    }
    fault(a,v,NOR_ERROR);
}

bool archive_start(Archive *a, Orbit *o, Console *c, uint32_t n) {
    Lab *v=&o->lab;
    if (!archive_idle(a) || v->media!=NOR_READY || v->streaming || n>NOR_CAPACITY) return false;
    if (n>v->count) n=v->count;
    c->pending=n;
    c->delivered=0;
    a->expected=v->last-n+1u;
    unsigned sector=a->head;
    for (unsigned i=0;i<NOR_SECTORS && n;++i) {
        unsigned cells=a->map[sector]&COUNT;
        if (cells>=n) {
            c->slot=sector*64u + cells+1u-n;
            n=0;
        } else n-=cells;
        sector=(sector-1u)&MASK;
    }
    if (n) return false;
    v->streaming=true;
    return true;
}

bool archive_row(Archive *a, Console *c, LabRow *r) {
    if (!archive_idle(a) || !c->pending || c->slot>=NOR_SECTORS*64u) return false;
    unsigned sector=c->slot>>6, slot=c->slot&COUNT;
    if (!slot || slot>(a->map[sector]&COUNT)) return false;
    uint32_t epoch=a->epoch-((a->head-sector)&MASK);
    if (!fetch(c->slot*SLOT,a->page,SLOT) ||
        !row_ok(a->page,epoch,slot,a->expected)) return false;
    decode(a->page,r);
    ++a->expected;
    if (slot<(a->map[sector]&COUNT)) ++c->slot;
    else if (c->pending>1) {
        unsigned i=0;
        do { sector=(sector+1u)&MASK; }
        while (++i<NOR_SECTORS && !(a->map[sector]&COUNT));
        if (i==NOR_SECTORS) return false;
        c->slot=sector*64u+1u;
    }
    return true;
}
