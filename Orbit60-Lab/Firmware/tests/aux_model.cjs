/* Execute actual F103 code against a register-level I2C2 and DMA1 model.
 * Model checks request routing, EV6_3, LAST, repeated-start ordering and
 * selected errors. The DMA is synchronous; electrical timing is not simulated. */
'use strict';
const assert = require('node:assert/strict');
const I = 0x40005800, PB = 0x40010c00, DMA = 0x40020000;
const SCL = 0x400, SDA = 0x800, PINS = SCL | SDA;
const INA=0x40, SHT = 0x44, BMP = 0x46, LIS = 0x18, EE = 0x50;

class Auxiliary {
    constructor(scenario) {
        this.mode = scenario;
        this.ina=0;
        this.connected = ['lab','cold','pro','pll','wrap','replay','only_bmp_lost','one_lost','retry','aux_berr',
            'aux_dma','aux_partial','aux_hang','aux_early','aux_byte'].includes(scenario);
        this.sclStuck = scenario === 'stuck' || scenario === 'aux_scl';
        this.sdaStuck = scenario === 'aux_stuck';
        this.lines = PINS;
        this.active = this.one = false;
        this.ee = Buffer.alloc(32768, 0xff);
        this.written = -1e5;
        this.gpioClocks = this.starts = this.stops = this.writes = this.reads = 0;
        this.resetCount = this.sr1 = this.sr2 = this.faults = this.nacks = 0;
        this.burst = this.single = this.repeat = this.overlap = this.tx = this.rx = 0;
        this.sht = this.bmp = this.lis = 0;
        this.shtSent = this.bmpSent = -1;
        this.ctrl1 = this.ctrl4 = false;
        this.por = false;
    }

    pins() {
        return this.lines & ~(this.sdaStuck ? SDA : 0) & ~(this.sclStuck ? SCL : 0);
    }

    gpio(bsrr) {
        const prev = this.lines;
        this.lines = (prev | (bsrr & PINS)) & ~(bsrr >>> 16);
        if (!(prev & SCL) && (this.lines & SCL)) ++this.gpioClocks;
    }

    readReg(m, addr) {
        switch (addr - I) {
        case 0:
            m.put(addr,m.get(addr) & ~0x300);
            break;
        case 0x10:
            assert.ok(this.one && this.sr1 === 64);
            assert.equal(m.get(PB+4)&0xff00,0xee00);
            m.put(addr,this.byte);
            this.sr1 = 0;
            this.one = false;
            break;
        case 0x14:
            if (this.stalled) m.pollTick();
            m.put(addr,this.sr1);
            break;
        case 0x18:
            if (this.sclStuck || this.sdaStuck) {
                m.pollTick();
                m.put(addr,2);
            } else {
                m.put(addr,this.sr2);
                if (this.sr1 === 2) this.serve(m);
            }
            break;
        }
    }

    writeReg(m, addr, value) {
        if (addr === I) {
            if (value & 0x8000) {
                this.sr1 = this.sr2 = 0;
                this.active = this.stalled = this.one = false;
                ++this.resetCount;
            } else if (value & 0x100) {
                assert.equal(m.get(PB+4)&0xff00,0xee00);
                if (this.active) {
                    assert.ok(!this.isRead && this.data.length && this.sr1 === 4);
                    assert.equal(m.get(I+4) & 0x1800, 0); // DMAEN/LAST off between legs
                    ++this.repeat;
                } else {
                    this.data = [];
                    this.addr = null;
                }
                ++this.starts;
                this.active = true;
                this.sr1 = 1;
                this.sr2 = 3;
                if (this.mode === 'aux_start') {
                    this.stalled = true;
                    this.sr1 = 0;
                    ++this.faults;
                }
                if (this.mode === 'aux_berr') { this.sr1 = 0x100; ++this.faults; }
            } else if (value & 0x200) {
                assert.ok(this.active);
                assert.equal(m.get(I+4)&0x1800,0);
                this.active = false;
                ++this.stops;
                this.sr2 = 0;
                if (this.one) {
                    assert.equal(m.get(PB+4)&0xff00,0xe600);
                    assert.equal(this.lines & SCL,0);
                    if (this.mode === 'one_lost') {
                        this.stalled = true;
                        ++this.faults;
                    } else this.sr1 = 64;
                } else {
                    if (!this.isRead && this.sr1 === 4) {
                        if (this.addr===EE) assert.ok(m.now>=m.lab.due,'EEPROM write during NOR WIP');
                        this.commit(m.now);
                    }
                    this.sr1 = 0;
                }
            }
        } else if (addr === I+0x10) {
            assert.equal(this.sr1,1);
            if (this.addr !== null) assert.equal(value,(this.addr<<1)|1);
            this.addr = value >>> 1;
            this.isRead = !!(value&1);
            assert.ok([EE,SHT,BMP,LIS,INA].includes(this.addr));
            if (this.connected && (this.addr!==INA || ['lab','cold'].includes(this.mode)) && !(this.addr === BMP && this.mode === 'only_bmp_lost')) {
                if (this.addr === EE) assert.ok(m.now-this.written>=5, 'EEPROM busy');
                this.sr1 = 2;
            } else {
                this.sr1 = 0x400;
                ++this.nacks;
            }
        } else if (addr === I+0x14 && !value) this.sr1 = 0;
    }

    serve(m) {
        const cr1=m.get(I), cr2=m.get(I+4);
        assert.ok(this.active);
        this.sr1 = 0;
        if (!(cr2 & 0x0800)) {
            assert.ok(this.isRead && !(cr2 & 0x1000) && !(cr1 & 0x400));
            assert.equal(m.get(PB+4)&0xff00,0xe600);
            assert.equal(this.lines & SCL,0);
            const data=this.response(m.now);
            assert.equal(data.length,1);
            this.byte=data[0];
            this.one=true;
            ++this.single;
            return;
        }
        const ch=this.isRead ? 5 : 4, shift = (ch-1)*4;
        const {mode,count,ptr}=m.dma(ch,I+0x10);
        assert.equal(mode&0x3f00,0x1000);
        assert.ok(count>0 && count<=42);
        assert.equal(!!(cr2&0x1000),this.isRead);
        assert.equal(!!(cr1&0x0400),this.isRead);
        assert.equal(m.get(PB+4)&0xff00,0xee00);
        if (m.pending) {
            assert.equal(m.get(DMA+0x24),0x40012c34); // channel 2 -> TIM1_CCR1
            ++this.overlap;
        }
        if (this.mode === 'aux_dma' || (this.mode === 'retry' && this.isRead && !this.faults)) {
            m.flags |= 8 << shift;
            ++this.faults;
            return;
        }
        if (this.mode === 'aux_partial') {
            m.put(DMA+12+(ch-1)*20,1);
            ++this.faults;
            return;
        }
        if (this.mode === 'aux_hang') {
            m.flags &= ~(2 << shift);
            this.stalled=true;
            ++this.faults;
            return;
        }
        if (this.mode === 'aux_byte') {
            this.sr1 = 0x400;
            ++this.faults;
            return;
        }
        if (this.mode === 'aux_early') {
            /* A DMA completion is insufficient without final BTF on TX. */
            this.stalled = true;
            ++this.faults;
            return;
        }
        if (this.isRead) {
            ++this.rx;
            const bytes = this.response(m.now);
            assert.ok(count>=2);
            assert.equal(count,bytes.length);
            m.u.mem_write(ptr,Buffer.from(bytes));
            ++this.burst;
        } else {
            ++this.tx;
            this.data = [...m.u.mem_read(ptr,count)];
            this.sr1 = 4;
        }
    }

    response(now) {
        if (this.addr === EE) {
            assert.equal(this.data.length,2);
            const pos = this.data[0]*256 + this.data[1];
            assert.ok(pos%64===0 && pos<32768);
            ++this.reads;
            return this.ee.subarray(pos,pos+40);
        }
        if (this.addr === SHT) {
            assert.ok(this.shtSent >= 0 && now - this.shtSent >= 10);
            assert.equal(this.data.length,0);
            ++this.sht;
            return Buffer.from('6666938000a2','hex');
        }
        assert.equal(this.data.length,1);
        const reg = this.data[0];
        if (this.addr === INA) {
            if (reg===0xfe) return [0x54,0x49];
            if (reg===0xff) return [0x22,0x61];
            assert.ok(now-this.inaSent>=12);
            if (reg===6) return [0,8];
            if (reg===1) return [0x12,0xfc];
            assert.equal(reg,2);
            ++this.ina;
            return [0x0f,0x90];
        }
        if (this.addr === BMP) {
            if (reg === 0x01) return [0x50];
            if (reg === 0x28) return [3];
            if (reg === 0x14) return [0x35,this.drdy];
            if (reg === 0x27) {
                if (this.por) {
                    assert.ok(now-this.bmpReset>=3);
                    this.por=false;
                    return [0x10,3];
                }
                assert.ok(this.bmpSent >= 0 && now-this.bmpSent >= 12 && this.drdy===1);
                this.ready=true;
                return [1,3];
            }
            assert.ok(reg===0x20 && this.ready);
            ++this.bmp;
            this.ready=false;
            return Buffer.from('404b62','hex');
        }
        if (reg === 0x0f) return [0x33];
        assert.ok(reg===0xa7 && this.ctrl1 && this.ctrl4);
        ++this.lis;
        return Buffer.from('0860ff603c3010','hex');
    }

    commit(now) {
        if (this.addr === EE) {
            const [hi,lo,...payload] = this.data;
            const pos = hi*256 + lo;
            assert.ok([2,38].includes(payload.length));
            assert.ok(pos+payload.length <= 32768 && pos%64 + payload.length <= 64);
            this.ee.set(payload,pos);
            this.written = now;
            ++this.writes;
        } else if (this.addr === SHT) {
            assert.deepEqual(this.data,[0xfd]);
            this.shtSent = now;
        } else if (this.addr === INA) {
            assert.deepEqual(this.data,[0,0x43,0x23]);
            this.inaSent=now;
        } else if (this.addr === BMP) {
            assert.equal(this.data.length,2);
            const [reg,val]=this.data;
            switch (reg) {
            case 0x7e:
                assert.equal(val,0xb6);
                this.por=true; this.drdy=0; this.bmpReset=now;
                break;
            case 0x37:
                if (val === 0xf0) this.standby=now;
                else {
                    assert.ok(val===0xf2 && this.osr===0x58);
                    this.bmpSent=now;
                }
                break;
            case 0x15:
                assert.ok(now-this.standby>=3);
                assert.equal(val,1);
                this.drdy=val;
                break;
            case 0x36: this.osr=val; break;
            default: assert.fail('unsupported BMP581 write or attempted IRQ output');
            }
        } else {
            assert.equal(this.addr,LIS);
            if (this.data[0]===0x23) {
                assert.deepEqual(this.data,[0x23,0x88]);
                this.ctrl4 = true;
            } else {
                assert.deepEqual(this.data,[0x20,0x57]);
                this.ctrl1 = true;
            }
        }
    }
}

module.exports = Auxiliary;
