/* Execute the linked target in Unicorn.js, ARM / Thumb / M-class.
 * The model injects SysTick and completes LED DMA after three ticks.
 * I2C DMA is synchronous. Electrical timings are not emulated. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const factory = require('@alexaltea/unicorn-js/arm');
const Auxiliary = require('./aux_model.cjs');
const LabModel = require('./lab_model.cjs');
const UART = 0x40013800, CNT = 0x40000024, EXTI = 0x40010400;

const FLASH = 0x08000000, RAM = 0x20000000, STOP = FLASH + 0xfff0;
const RCC = 0x40021000, DMA = 0x40020000, TIM = 0x40012c00, I2C = 0x40005400;
const ADC = 0x40012400, PB = 0x40010c00, PA = 0x40010800, IWDG = 0x40003000;
const bcd = n => Math.floor(n / 10) * 16 + n % 10;
const val = n => (n >> 4) * 10 + (n & 15);
const tones = ['normal', 'chime_te', 'chime_short', 'chime_timeout', 'chime_pll', 'chime_late_te'];
const active = bytes => bytes.reduce((n, code) => n + Number(code > 0), 0);

function symbols(elf) {
    assert.equal(elf.readUInt32LE(0), 0x464c457f);
    assert.equal(elf[4], 1);
    const section = n => elf.readUInt32LE(32) + n * elf.readUInt16LE(46);
    const field = (n, off) => elf.readUInt32LE(section(n) + off);
    const out = {};
    for (let i = 0; i < elf.readUInt16LE(48); i++) {
        if (field(i, 4) !== 2) continue;
        const text = field(field(i, 24), 16);
        for (let j = 0; j < field(i, 20); j += field(i, 36)) {
            const p = field(i, 16) + j;
            const t = text + elf.readUInt32LE(p);
            const name = elf.toString('ascii', t, elf.indexOf(0, t));
            if (name) out[name] = elf.readUInt32LE(p + 4);
        }
    }
    for (const name of ['milliseconds', 'board_sleep', 'frame']) assert.ok(out[name], name);
    return out;
}

class Model {
    constructor(uc, data, syms, scenario, bits) {
        this.uc = uc;
        const u = this.u = new uc.Unicorn(uc.ARCH_ARM, uc.MODE_THUMB | uc.MODE_MCLASS);
        this.ctx = u.context_alloc();
        u.mem_map(FLASH, 65536, uc.PROT_ALL);
        for(let i=0;i<data.length;i+=4096) u.mem_write(FLASH+i, data.subarray(i,i+4096));
        u.mem_map(RAM, 20480, uc.PROT_ALL);
        u.mem_write(RAM, Buffer.alloc(20480, 0xa5));
        u.mem_map(0x40000000, 0x24000, uc.PROT_ALL);
        u.mem_map(0xe000e000, 0x1000, uc.PROT_ALL);
        for(let i=0;i<0x24000;i+=4096) u.mem_write(0x40000000+i, Buffer.alloc(4096));
        u.mem_write(0xe000e000, Buffer.alloc(0x1000));
        this.put(RCC, 0x83);
        for (const addr of [PA, PA + 4, PB, PB + 4]) this.put(addr, 0x44444444);
        const hook = (kind, fn) => u.hook_add(kind, (_, type, address, size, value) => {
            assert.equal(size,Number(address)===0x4001300c?1:4);
            fn.call(this, Number(address), Number(value) >>> 0);
        }, {}, 0x40000000, 0x40023fff);
        this.hooks = [hook(uc.HOOK_MEM_READ, this.read), hook(uc.HOOK_MEM_WRITE, this.write)];
        u.reg_write_i32(uc.ARM_REG_SP, data.readUInt32LE(0));
        this.next = data.readUInt32LE(4);
        this.isr = data.readUInt32LE(15 * 4);
        this.irISR = data.readUInt32LE(23 * 4);
        this.uartISR = data.readUInt32LE(53 * 4);
        assert.equal(this.irISR,syms.EXTI1_IRQHandler);
        assert.equal(this.uartISR,syms.USART1_IRQHandler);
        this.aux = new Auxiliary(scenario);
        this.lab = new LabModel(scenario);
        this.irHigh = true;
        this.irTick = null;
        this.tick2 = 0;
        this.syms = syms;
        this.sleep = syms.board_sleep & ~1;
        this.scenario = scenario;
        this.bits = bits;
        this.hasRtc = !['absent', 'stuck'].includes(scenario);
        this.display = ({normal: 0x3d, set: 0x3c, pll: 0x3c, pro: 0x3c, lab: 0x3c, cold: 0x3c})[scenario] || 0;
        this.now = this.key = this.reload = this.resets = 0;
        this.address = this.channel = this.sr1 = this.sr2 = this.flags = 0;
        this.buzzer = this.panelOn = false;
        this.panel = Buffer.alloc(1024);
        this.ptr = this.blocks = this.ops = this.frames = this.black = 0;
        this.rtc = Buffer.from([0x37, 8, 0x10, 4, 0x29, 2, 0x24, 0, 0, 0, 0, 0, 0, 0,
                                0x1c, scenario === 'set' ? 0x8b : 0x0b]);
        this.sod = 10 * 3600 + 8 * 60 + 37;
        this.rtcAt = 0;
        this.old = Buffer.alloc(180);
        this.union = this.nack = this.injected = this.errors = 0;
        this.pending = null;
        this.alert = null;
        this.clockLost = false;
        this.events = [];
        this.highs = [];
        this.lows = [];
        this.sent = this.ack = this.peak = this.lastUnion = 0;
        this.lastTc = this.restored = -1;
    }

    close() {
        for (const hook of this.hooks) this.u.hook_del(hook);
        this.u.context_free(this.ctx);
        this.u.close();
    }

    get(addr) { return Buffer.from(this.u.mem_read(addr, 4)).readUInt32LE(); }

    put(addr, value) {
        const bytes = Buffer.alloc(4);
        bytes.writeUInt32LE(value >>> 0);
        this.u.mem_write(addr, bytes);
    }

    pollTick() {
        this.put(this.syms.milliseconds, this.get(this.syms.milliseconds) + 1);
        this.injected++;
    }

    read(addr) {
        if (this.lab.read(this,addr)) return;
        if (addr >= 0x40005800 && addr <= 0x40005820) return this.aux.readReg(this,addr);
        switch (addr) {
        case RCC:
            {
                let cr = this.get(addr) | 2;
                if ((cr & (1 << 24)) && this.scenario !== 'pll' && !this.clockLost) cr |= (1 << 25);
                else cr &= ~(1 << 25);
                this.put(addr, cr);
            }
            break;
        case RCC + 4:
            this.put(addr, (this.get(addr) & ~12) | ((this.get(addr) & 3) << 2));
            break;
        case CNT:
            /* Advance free-running TIM2 synthetically. No physical time claim. */
            this.tick2 = (this.tick2 + 12) & 0xffff;
            this.put(addr, this.irTick ?? this.tick2);
            break;
        case PA + 8:
            this.put(addr, this.irHigh ? 2 : 0);
            break;
        case PB + 8:
            this.put(addr, (0x7000 ^ (this.key << 12)) | (this.scenario === 'stuck' ? 0 : 0xc0) |
                     this.aux.pins());
            break;
        case ADC + 8:
            this.put(addr, this.get(addr) & ~((1 << 22) | 12));
            break;
        case ADC:
            if (this.scenario === 'stuck') {
                this.pollTick();
                this.put(addr, 0);
            } else this.put(addr, 2);
            break;
        case ADC + 0x4c: this.put(addr, 3400); break;
        case I2C: this.put(addr, this.get(addr) & ~0x300); break;
        case I2C + 0x14: this.put(addr, this.sr1); break;
        case I2C + 0x18:
            if (this.scenario === 'stuck') {
                this.pollTick();
                this.put(addr, 2);
            } else {
                this.put(addr, this.sr2);
                if (this.sr1 & 2) this.deviceDma();
            }
            break;
        case DMA: this.put(addr, this.flags); break;
        }
    }

    write(addr, value) {
        this.lab.write(this,addr,value);
        if (addr >= 0x40005800 && addr <= 0x40005820) return this.aux.writeReg(this,addr,value);
        if (addr === IWDG && value === 0xaaaa) this.reload++;
        if (addr === PB + 0x10) {
            if (value & 0x0c000c00) this.aux.gpio(value, this.now);
            if (value & 1) {
                assert.ok(!this.pending && !this.clockLost && !(this.flags & (10 << 4)));
                assert.ok(this.alert !== null && this.ack === 2);
                assert.ok(this.now - this.lastTc >= 3 && this.lastUnion <= 6);
                assert.equal(this.get(DMA + 0x20), 0);
                assert.ok(active(this.old) <= 6);
                if (!this.buzzer) {
                    this.highs.push(this.now - this.alert);
                    this.events.push('PB0+@' + (this.now - this.alert));
                }
                this.buzzer = true;
            }
            if (value & 0x10000) {
                if (this.buzzer) {
                    this.lows.push(this.now - this.alert);
                    this.events.push('PB0-@' + (this.now - this.alert));
                }
                this.buzzer = false;
            }
            if (value & 0x10001) this.checkPower(active(this.old));
        }
        if (addr === DMA + 4) this.flags &= ~value;
        if (addr === TIM + 0x0c && value) {
            assert.equal(value,0x200); // CC1DE, UDE stays off
            assert.equal(this.get(TIM + 4),8); // update-triggered CC1 via CCDS
            this.ringDma();
        }
        if (addr === TIM + 0x0c && !value && this.pending) {
            assert.equal(this.pending.kind, 'stall');
            assert.ok(this.now - this.pending.start >= 8);
            this.pending = null;
            this.events.push('TIMEOUT@' + (this.now - this.alert));
        }
        if (addr === I2C) {
            if (value & 0x8000) {
                this.sr1 = this.sr2 = 0;
                this.resets++;
            } else if (value & 0x100) {
                this.sr1 = 1;
                this.sr2 = 3;
            } else if (value & 0x200) this.sr1 = this.sr2 = 0;
        }
        if (addr === I2C + 0x10) {
            this.address = value >> 1;
            this.channel = value & 1 ? 7 : 6;
            if ((this.address === 0x68 && this.hasRtc) || this.address === this.display)
                this.sr1 = 2;
            else {
                this.sr1 = 0x400;
                this.nack++;
            }
        }
        if (addr === I2C + 0x14 && !value) this.sr1 = 0;
    }

    dma(ch, reg) {
        const base = DMA + 8 + 20 * (ch - 1);
        const [mode, count, address, ptr] = [0, 4, 8, 12].map(i => this.get(base + i));
        assert.equal(mode & 0x81, 0x81);
        assert.equal(address, reg);
        assert.equal(Boolean(mode & 0x10), ![5,7].includes(ch));
        if (ch !== 2) {
            this.flags |= 2 << (4 * (ch - 1));
            this.put(base + 4, 0);
        }
        return {mode, count, ptr};
    }

    ringDma() {
        assert.ok(!this.pending && !this.buzzer);
        if (this.highs.length) {
            assert.equal(this.highs.length, this.lows.length);
            assert.ok(this.now - this.alert - this.lows.at(-1) >= 3);
            if (this.restored < 0) {
                this.restored = this.now - this.alert;
                this.events.push('RESUME@' + this.restored);
            }
        }
        const {mode, count, ptr} = this.dma(2, TIM + 0x34);
        assert.equal(count, 1740);
        assert.equal(mode & 0x3f00, 0x3500);
        assert.equal(this.get(TIM + 0x2c), this.bits - 1);
        assert.equal(this.get(TIM + 0x18), 0x68);
        assert.ok((this.get(TIM + 0x44) & 0x8000) && (this.get(TIM + 0x20) & 1) && (this.get(TIM) & 1));
        const buf = Buffer.from(this.u.mem_read(ptr, 3480));
        assert.ok(!buf.subarray(2880).some(Boolean));
        const next = Buffer.alloc(180);
        let sum = 0, overlap = 0;
        for (let i = 0; i < 180; ++i) {
            let code = 0;
            for (let j = 0; j < 8; ++j) {
                const word = buf.readUInt16LE(i * 16 + j * 2);
                assert.ok(word === 16 || word === 31);
                code = (code << 1) | Number(word === 31);
            }
            assert.ok(code <= 40);
            next[i] = code;
            sum += code;
            if (next[i] || this.old[i]) overlap++;
        }
        this.union = Math.max(this.union, overlap);
        assert.ok(this.union <= 8 && sum <= 320);
        this.checkPower(overlap);
        if (!this.frames) assert.equal(sum, 0);
        let kind = 'ok';
        if (this.scenario === 'dma_error' && this.frames === 2 && !this.errors) kind = 'te';
        if (this.alert !== null) {
            ++this.sent;
            if (this.sent === 1) {
                assert.ok(active(next) <= 6);
                assert.ok(next.every((v, i) => !v || this.old[i]));
            }
            if (this.sent === 2) {
                assert.ok(overlap <= 6 && this.now - this.lastTc >= 3);
                if (this.scenario === 'chime_te') kind = 'te';
                if (this.scenario === 'chime_short') kind = 'partial';
                if (this.scenario === 'chime_timeout') kind = 'stall';
            }
            if (this.sent <= 2) this.events.push('TX' + this.sent + '@' + (this.now - this.alert));
        }
        this.pending = {next, overlap, start: this.now, kind};
    }

    checkPower(colors) {
        const ma = 116 + 36 + 60 + colors * 20 + (this.buzzer ? 40 : 0);
        assert.ok(ma <= 372 && colors <= (this.buzzer ? 6 : 8));
        this.peak = Math.max(this.peak, ma);
    }

    completeLed() {
        const msg = this.pending;
        if (!msg || this.now - msg.start < 3 || msg.kind === 'stall') return;
        this.pending = null;
        if (msg.kind === 'te') {
            this.flags |= 8 << 4;
            this.errors++;
            if (this.alert !== null) this.events.push('TE@' + (this.now - this.alert));
            return;
        }
        this.flags |= 2 << 4;
        this.put(DMA + 0x20, msg.kind === 'partial' ? 1 : 0);
        if (msg.kind === 'partial') {
            this.events.push('TC_REMAIN1@' + (this.now - this.alert));
            return;
        }
        if (!active(msg.next)) this.black++;
        this.old = msg.next;
        this.lastTc = this.now;
        this.lastUnion = msg.overlap;
        if (this.alert !== null && this.sent <= 2) {
            ++this.ack;
            this.events.push('TC' + this.ack + '@' + (this.now - this.alert) + '/' + active(this.old) + 'ch');
        }
        this.frames++;
    }

    deviceDma() {
        const {mode, count, ptr} = this.dma(this.channel, I2C + 0x10);
        assert.equal(mode & 0x0f00, 0);
        assert.ok(this.get(I2C + 4) & 0x0800);
        assert.ok(count > 0 && count <= 40);
        const data = Buffer.from(this.u.mem_read(ptr, count));
        if (this.address === 0x68) {
            this.ops++;
            if (this.channel === 7) {
                assert.ok((this.get(I2C + 4) & 0x1000) && (this.get(I2C) & 0x400));
                assert.equal(count, 16);
                const s = (this.sod + Math.floor((this.now - this.rtcAt) / 1000)) % 86400;
                this.rtc[0] = bcd(s % 60);
                this.rtc[1] = bcd(Math.floor(s / 60) % 60);
                this.rtc[2] = bcd(Math.floor(s / 3600));
                this.u.mem_write(ptr, this.rtc);
            } else if (count === 1) assert.equal(data[0], 0);
            else if (data[0] === 0) {
                assert.equal(count, 8);
                data.copy(this.rtc, 0, 1);
                this.sod = val(data[1]) + 60 * val(data[2]) + 3600 * val(data[3]);
                this.rtcAt = this.now;
            } else if (data[0] === 15) {
                this.rtc[15] = (this.rtc[15] & data[1] & 0x83) | (data[1] & 8);
            } else if (data[0] === 14) this.rtc[14] = data[1];
            else assert.fail('unexpected RTC write');
        } else {
            assert.equal(this.address, this.display);
            assert.equal(this.channel, 6);
            if (data[0] === 0x40) {
                assert.equal(count, 33);
                assert.ok(this.ptr < 1024);
                data.copy(this.panel, this.ptr, 1);
                this.blocks++;
            } else if (data[1] === 0xae) this.panelOn = false;
            else if (data[1] === 0xaf) {
                assert.ok(this.blocks >= 32);
                this.panelOn = true;
            } else if (count === 4) this.ptr = (data[1] & 7) * 128 + data[2] + (data[3] & 15) * 16;
            else assert.equal(data[1], 0x81);
        }
        this.sr1 = 4;
    }

    interrupt(handler) {
        const {u,uc} = this;
        u.context_save(this.ctx);
        u.reg_write_i32(uc.ARM_REG_LR,STOP|1);
        u.emu_start(handler,STOP,0,25000);
        assert.equal(u.reg_read_i32(uc.ARM_REG_PC),STOP);
        u.context_restore(this.ctx);
    }

    inject(s, flags=0) {
        for (const byte of Buffer.from(s,'ascii')) {
            this.put(UART,32 | flags);
            this.put(UART+4,byte);
            this.interrupt(this.uartISR);
        }
        this.put(UART,0);
    }

    drain() {
        let out='';
        this.put(UART,128);
        while (this.get(UART+12) & 128) {
            this.interrupt(this.uartISR);
            out += String.fromCharCode(this.get(UART+4));
            assert.ok(out.length < 1024);
        }
        this.put(UART,0);
        return out;
    }

    command(cmd) {
        this.inject(cmd+'\r\n');
        this.step(0);
        return this.drain();
    }

    ir(code) {
        let tick=0xf840;
        const edge = (high,us) => {
            tick = (tick+2*us)&0xffff;
            this.irHigh = high;
            this.irTick = tick;
            this.interrupt(this.irISR);
            assert.equal(this.get(EXTI+0x14),2);
        };
        edge(false,0); edge(true,9000); edge(false,4500);
        for (const byte of code) {
            for (let m=1;m<=128;m<<=1) {
                edge(true,560); edge(false,(m&byte)?1690:560);
            }
        }
        edge(true,560);
        this.irTick = null;
        this.step(0);
    }

    jump(ms, steps=100) {
        this.now += ms;
        this.put(this.syms.milliseconds, this.now);
        for (let i=0;i<steps;++i) this.step(0);
    }

    archiveChecks() {
        const bus=this.aux;
        if (this.scenario==='wrap') {
            assert.equal(this.command('INTERVAL 1'),'OK\r\n');
            this.jump(3000);
            assert.equal(bus.writes,3);
            for (let n=1;n<=500;++n) {
                this.jump(60000,50); // skip idle time but service each tWR deadline
                assert.equal(bus.writes,3+3*n,'unexpected EEPROM write count at sample '+n);
            }
            assert.match(this.command('STATUS'),/MEM=READY LOG=ON,1,496 DIRTY=0/);
            assert.equal(bus.ee.readUInt32LE((16+3)*64+4),500);
            console.log('TRACE wrap writes='+bus.writes+' log_head_seq=500 config_pages=1');
        } else {
            assert.match(this.command('STATUS'),/MEM=READY LOG=ON,1,496 DIRTY=0/);
            assert.equal(bus.writes,0);
            let exportTxt=this.command('CSV');
            for (let k=1;k<=1500 && !exportTxt.includes('END ');++k) {
                this.step(0);
                if (k%17===0) exportTxt+=this.drain(); // leave TX full to provoke backpressure
            }
            const lines=exportTxt.trimEnd().split('\r\n');
            assert.equal(lines[0],'seq,date,time,rtc,temp_c,rh_pct,pressure_pa,x_mg,y_mg,z_mg,adc');
            assert.equal(lines.length,498);
            for (let k=1;k<=496;++k) {
                assert.equal(Number(lines[k].split(',')[0]),k+4);
                assert.match(lines[k],/,2024-02-29,\d\d:\d\d:\d\d,OK,25\.00,56\.50,100653,-10,966,259,3400$/);
            }
            assert.equal(lines.at(-1),'END 496');
            console.log('TRACE replay rows=496 first=5 last=500 UART_bytes='+exportTxt.length+
                ' cold_boot=1 writes='+bus.writes+' throttle=17');
        }
    }

    proChecks() {
        const bus=this.aux;
        assert.ok(bus.reads >= 512 && bus.lis >= 100 && bus.sht && bus.bmp);
        const first=this.command('STATUS');
        assert.match(first,/PAGE=CLOCK RTC=OK DATE=2024-02-29/);
        assert.match(first,/TEMP_C=25.00 RH_PCT=56.50 PA=100653 MG=-10,966,259/);
        assert.match(first,/STABLE=1 .*MEM=READY LOG=ON,15,0/);
        this.inject('LIGHT '); this.inject('4',8); // overrun invalidates the line
        assert.equal(this.command(''),'ERR LINE\r\n');
        this.inject('A'.repeat(300));
        this.step(0);
        assert.equal(this.command('LIGHT 2'),'ERR LINE\r\n');
        assert.match(this.command('STATUS'),/LIGHT=AUTO/);
        assert.equal(this.command('LEARN MODE'),'OK\r\n');
        this.ir([0,255,0x45,0xba]);
        assert.match(this.command('IR'),/LAST=00FF45BA LEARN=OFF MODE=00FF45BA/);
        this.jump(300);
        this.ir([0,255,0x45,0xba]);
        assert.match(this.command('STATUS'),/PAGE=TIMER/);
        assert.equal(this.command('TIME 2028-02-29 10:09:36'),'OK PENDING\r\n');
        assert.match(this.command('STATUS'),/DATE=2028-02-29 TIME=10:09:36/);
        assert.equal(this.command('LIGHT 3'),'OK\r\n');
        assert.equal(this.command('INTERVAL 1'),'OK\r\n');
        assert.equal(this.command('PAGE AIR'),'OK\r\n');
        this.jump(3000);
        assert.equal(bus.writes,3);
        assert.equal(bus.ee.subarray(0,4).toString('hex'),'4f504301');
        assert.equal(bus.ee[8],3);
        assert.equal(bus.ee[11],1);
        assert.equal(bus.ee.readUInt16BE(38),0xa55a);
        assert.match(this.command('STATUS'),/PAGE=AIR .*LOG=ON,1,0 DIRTY=0/);
        this.jump(60000);
        assert.equal(bus.writes,6);
        assert.equal(bus.ee.readUInt16BE(16*64+38),0xa55a);
        let csv=this.command('CSV 1');
        for (let i=0;i<8;++i) { this.step(0); csv+=this.drain(); }
        assert.match(csv,/^seq,date,time,rtc,temp_c,rh_pct,pressure_pa,x_mg,y_mg,z_mg,adc\r\n/);
        assert.match(csv,/1,2028-02-29,10:10:\d\d,OK,25\.00,56\.50,100653,-10,966,259,3400\r\nEND 1\r\n$/);
        assert.equal(this.command('OLED OFF'),'OK\r\n');
        for (let i=0;i<10;++i) this.step(0);
        assert.ok(!this.panelOn);
        assert.equal(this.command('OLED ON'),'OK\r\n');
        for (let i=0;i<100;++i) this.step(0);
        assert.ok(this.panelOn);
        assert.equal(bus.active,false);
        assert.ok(bus.single>=3 && bus.repeat>=512 && bus.overlap>1);
        assert.equal(bus.starts,bus.stops+bus.repeat);
        assert.equal(bus.pins(),0xc00);
        console.log('TRACE pro UART=115200_8N1 IRQ=USART1/EXTI1 NEC=00FF45BA I2C2_TX='+
            bus.tx+' I2C2_RX='+bus.rx+' one='+bus.single+' repeat='+bus.repeat+' overlap='+bus.overlap+' EEPROM_reads='+bus.reads+' EEPROM_writes='+bus.writes+' CSV='+csv.split('\r\n')[1]);
    }

    step(key) {
        this.completeLed();
        this.lab.complete(this);
        this.key = key;
        const {u, uc} = this;
        u.emu_start(this.next, this.sleep, 0, 2300000);
        const pc = u.reg_read_i32(uc.ARM_REG_PC);
        assert.equal(pc, this.sleep, 'main did not reach WFI at PC 0x' + pc.toString(16));
        this.next = u.reg_read_i32(uc.ARM_REG_LR);
        u.context_save(this.ctx);
        u.reg_write_i32(uc.ARM_REG_LR, STOP | 1);
        u.emu_start(this.isr, STOP, 0, 1000);
        assert.equal(u.reg_read_i32(uc.ARM_REG_PC), STOP);
        u.context_restore(this.ctx);
        this.now = this.get(this.syms.milliseconds);
    }

    run() {
        const testTone = tones.includes(this.scenario);
        const end = this.lab.enabled ? 4220 : testTone || ['set', 'absent'].includes(this.scenario) ? 1850 :
                    ['pro','only_bmp_lost','one_lost','retry','pll','wrap','replay'].includes(this.scenario) ? 1400 : 370;
        let loops = 0;
        while (this.now < end) {
            let key = 0;
            const t = this.now;
            if (testTone || this.scenario === 'absent') {
                if (t >= 1260 && t < 1320) key = 1;
                if (t >= 1400 && t < 1460) key = 4;
            } else if (this.scenario === 'set') {
                if ((t >= 120 && t < 1020) || (t >= 1150 && t < 1200) || (t >= 1350 && t < 1420)) key = 1;
                if ((t >= 1050 && t < 1100) || (t >= 1240 && t < 1300)) key = 4;
            }
            this.step(key);
            assert.ok(++loops <= end + 1);
        }
        assert.ok(this.reload >= 2 * loops && !this.buzzer);
        assert.equal(this.get(PB + 4) & 0x0fff0000, 0x08880000);
        assert.equal((this.get(PB) & 0xff00000f) >>> 0, 0xee000002);
        assert.equal(this.get(PA) & 15, 0);
        assert.equal(this.get(PA) & 0xf0, 0x80); // PA1 pull-up
        assert.equal(this.get(PA+4) & 0xff0, 0x8a0); // PA9 AF push-pull, PA10 pull-up
        assert.equal(this.get(PB+4) & 0xff00, 0xee00); // PB10/11 AF open drain
        assert.ok(this.get(RCC+0x1c) & (1<<22));
        assert.equal(this.get(0x40005804), this.scenario==='pll'?8:24);
        assert.equal(this.get(0x4000581c), 0x8000|(this.scenario==='pll'?16:48));
        assert.equal(this.get(0x40005820), this.scenario==='pll'?3:8);
        assert.equal(this.get(UART+8), this.scenario === 'pll' ? 69 : 417);
        assert.equal(this.get(UART+12), 0x202c);
        assert.equal(this.get(0x40000028), this.scenario === 'pll' ? 3 : 23);
        assert.ok(this.get(EXTI)&2 && this.get(EXTI+8)&2 && this.get(EXTI+12)&2);
        assert.ok(this.get(0xe000e100)&128 && this.get(0xe000e104)&32);
        assert.equal(this.get(PA + 4) & 0x0ff00000, 0x04400000); // SWD unchanged
        assert.equal(this.get(0xe000e014), this.scenario === 'pll' ? 7999 : 47999);
        if (this.scenario !== 'pll') {
            assert.ok(this.frames > 5 && this.black >= 1);
            assert.equal(this.get(PA + 4) & 15, 0xb);
            assert.equal(this.get(I2C + 0x1c), 124);
        } else {
            assert.equal(this.frames, 0);
            assert.equal(this.get(PA + 4) & 15, 2);
        }
        if (this.display) {
            assert.ok(this.panelOn && this.blocks >= 32 && this.panel.some(Boolean));
            assert.deepEqual(this.panel, Buffer.from(this.u.mem_read(this.syms.frame, 1024)));
        }
        this.lab.check(this);
        if (testTone) {
            assert.ok(this.nack && this.ops >= 24);
            // The two button presses started a focus timer. Inject the
            // remaining time and inspect the real PB0 writes.
            this.now += 1500000;
            this.put(this.syms.milliseconds, this.now);
            this.alert = this.now;
            assert.ok(!this.pending);
            assert.ok(active(this.old) > 6);
            // Cycle the remaining eight pages so the final frame is CLOCK.
            for (let t = 0; t < 970; ++t) {
                if (t === 24 && this.scenario === 'chime_pll') this.clockLost = true;
                if (t === 24 && this.scenario === 'chime_late_te') {
                    this.flags |= 8 << 4;
                    this.errors++;
                }
                this.step(t >= 280 && t < 920 && (t-280)%80 < 40 ? 1 : 0);
            }
            assert.ok(!this.buzzer);
            if (this.scenario === 'normal') {
                assert.deepEqual(this.highs, [12, 192]);
                assert.deepEqual(this.lows, [92, 272]);
                assert.ok(this.restored >= 275 && this.peak === 372 && active(this.old) > 6);
            } else if (['chime_late_te', 'chime_pll'].includes(this.scenario)) {
                assert.deepEqual(this.highs, [12]);
                assert.deepEqual(this.lows, [24]);
            } else {
                assert.deepEqual(this.highs, []);
                assert.equal(this.ack, 1);
                assert.ok(this.black >= 2);
            }
            console.log('TRACE ' + this.scenario + ' ms ' + this.events.join(' ') +
                        ' peak_model_mA=' + this.peak);
        }
        if (this.scenario === 'set') {
            assert.equal(this.sod, 13 * 3600 + 60);
            assert.equal(this.rtc[15], 0x0b);
        }
        if (this.scenario === 'absent') assert.ok(this.nack >= 4 && !this.ops && this.union >= 6);
        if (this.scenario === 'stuck') assert.ok(this.injected && this.resets >= 3 && !this.ops);
        if (this.scenario === 'dma_error') assert.ok(this.errors === 1 && this.black >= 2);
        if (this.scenario === 'aux_stuck') assert.ok(this.aux.gpioClocks >= 36 && this.ops >= 2);
        if (this.scenario.startsWith('aux_')) {
            const state = this.command('STATUS');
            assert.match(state,/RTC=OK .*TEMP_C=- RH_PCT=- PA=- MG=- .*MEM=LOST/);
            assert.ok(!this.aux.writes && this.ops >= 2 && this.frames > 5);
            assert.equal(this.command('CSV'),'ERR BUSY\r\n');
        }
        if (this.scenario==='one_lost') {
            assert.match(this.command('STATUS'),/TEMP_C=25.00 RH_PCT=56.50 PA=- MG=- .*MEM=READY/);
            assert.ok(this.aux.faults>=2 && this.aux.resetCount>=3);
        }
        if (this.scenario==='only_bmp_lost') {
            assert.match(this.command('STATUS'),/TEMP_C=25.00 RH_PCT=56.50 PA=- MG=-10,966,259 .*MEM=READY/);
            assert.ok(this.aux.nacks && this.aux.resetCount===1);
        }
        if (this.scenario==='retry') {
            assert.match(this.command('STATUS'),/PA=100653 .*MEM=LOST/);
            assert.ok(this.aux.faults===1 && this.aux.resetCount===2);
            this.jump(5000);
            for (let k=0;k<800;++k) this.step(0);
            assert.match(this.command('STATUS'),/PA=100653 .*MEM=READY/);
        }
        if (this.scenario==='pll') assert.match(this.command('STATUS'),/PLL=FAIL .*PA=100653 .*MEM=READY/);
        if (this.scenario === 'pro') this.proChecks();
        if (['wrap','replay'].includes(this.scenario)) this.archiveChecks();
        console.log('PASS ARM', this.scenario, 'loops=' + loops, 'LED=' + this.frames,
            'union=' + this.union, 'RTC_DMA=' + this.ops, 'OLED_blocks=' + this.blocks,
            'NACK=' + this.nack, 'bus_resets=' + this.resets, 'injected_DMA_TE=' + this.errors,
            'I2C2_resets='+this.aux.resetCount, 'I2C2_faults='+this.aux.faults);
    }
}

async function main() {
    const [elf, bin, ticks, only] = process.argv.slice(2);
    const uc = await factory();
    const syms = symbols(fs.readFileSync(elf));
    const data = fs.readFileSync(bin);
    const scenarios = [...tones, 'set', 'absent', 'stuck', 'pll', 'dma_error',
        'aux_stuck', 'aux_scl', 'aux_start', 'aux_berr', 'aux_dma', 'aux_partial', 'aux_hang',
        'aux_byte', 'aux_early', 'only_bmp_lost', 'one_lost', 'retry', 'wrap', 'replay', 'pro', 'lab', 'cold'];
    if (only) assert.ok(scenarios.includes(only));
    let retained,coldNor,coldEE;
    for (const scenario of scenarios) {
        if (only && only !== scenario && !(only==='replay' && scenario==='wrap') && !(only==='cold' && scenario==='lab')) continue;
        const model = new Model(uc, data, syms, scenario, Number(ticks || 62));
        try {
            if (scenario==='replay') model.aux.ee=retained;
            if (scenario==='cold') { model.lab.nor=coldNor; model.aux.ee=coldEE; }
            model.run();
            if (scenario==='lab') { coldNor=model.lab.nor; coldEE=model.aux.ee; }
            if (scenario==='wrap') retained=Buffer.from(model.aux.ee);
        }
        catch (err) {
            console.error(scenario, 't=' + model.now, 'PC=0x' + model.u.reg_read_i32(uc.ARM_REG_PC).toString(16));
            throw err;
        } finally { model.close(); }
    }
}

main().catch(err => {
    console.error(err);
    process.exitCode = 1;
});
