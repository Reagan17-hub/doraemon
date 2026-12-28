/* Peripheral model for executing the linked Cortex-M3 image, not a substitute
 * for analog or bus timing measurements. Verifies the SPI byte stream, ADC1
 * sequencing and DMA setup at the MMIO boundary, independently from host fakes. */
'use strict';
const assert = require('node:assert/strict');
const SPI=0x40013000, PA=0x40010800, PB=0x40010c00, DMA=0x40020000, ADC=0x40012400;
const T3=0x40000400, T4=0x40000800;
const supported=[100,500,2000,10000];

class LabModel {
    constructor(mode) {
        this.enabled=['lab','cold'].includes(mode);
        this.mode=mode;
        this.mhz=mode==='pll'?8:48;
        this.on=false;
        this.pending=false;
        this.due=0;
        this.incoming=255;
        this.wel=false;
        this.transfers=this.programs=this.reads=this.starts=this.ldr=this.done=this.during=0;
        this.fail=''; this.active=null;
        if (this.enabled) this.nor=Buffer.alloc(1<<24,255);
    }
    spi(m,v) {
        if (v&0x100000) {
            assert.ok(!this.on);
            assert.equal(m.get(SPI),0x34c);
            this.on=true;
            this.msg=[];
            this.address=0;
            this.transfers++;
        }
        if ((v&16) && this.on) {
            assert.ok(!this.pending);
            this.on=false;
            if (!this.enabled) return;
            const op=this.msg[0];
            if (op===6 || op===4) {
                assert.equal(this.msg.length,1);
                this.wel=op===6;
            } else if (op===2) {
                assert.ok(m.now-m.aux.written>=5,'NOR program during EEPROM tWR');
                assert.ok(this.wel && this.msg.length===68 && this.address%64===0);
                for(let i=0;i<64;i++) {
                    assert.equal(this.nor[this.address+i],255);
                    this.nor[this.address+i]=this.msg[4+i];
                }
                this.programs++; this.due=m.now+2; this.wel=false;
            } else if (op===3) {
                assert.ok([68,260].includes(this.msg.length));
                this.reads++;
            } else if (op===0x9f) assert.equal(this.msg.length,4);
            else assert.ok((op===5 || op===0x35) && this.msg.length===2);
        }
    }
    transfer(m,v) {
        assert.ok(this.on && !this.pending);
        this.pending=true;
        this.incoming=255;
        if (!this.enabled) return;
        this.msg.push(v);
        const k=this.msg.length-1, op=this.msg[0];
        if (!k) return;
        if (op===5) this.incoming=(m.now<this.due?1:0) | (this.wel?2:0);
        else if (op===0x35) this.incoming=2;       // QE on, WP and HOLD pulled high
        else if (op===0x9f) this.incoming=[0,239,64,24][k];
        else if (k<4) this.address=this.address*256+v;
        else if (op===3) this.incoming=this.nor[this.address+k-4];
    }
    read(m,addr) {
        if (addr===SPI+8) {
            m.put(addr,2+Number(this.pending));
            return true;
        }
        if (addr===SPI+12) {
            assert.ok(this.pending);
            m.put(addr,this.incoming);
            this.pending=false;
            return true;
        }
        if (addr===ADC+0x4c) {
            assert.ok(!this.active);
            assert.equal(m.get(ADC+4),0);
            assert.equal(m.get(ADC+0x2c),0);
            const ch=m.get(ADC+0x34);
            assert.ok([0,2,3].includes(ch));
            if (!ch) this.ldr++;
            m.put(addr,ch===0?3400:ch===2?1024:1545);
            return true;
        }
        return false;
    }
    write(m,addr,v) {
        if (addr===PA+16) this.spi(m,v);
        if (addr===SPI+12) this.transfer(m,v);
        if (addr===T4 && !v) this.active=null;
        if (addr===T4 && v) {
            const get=x=>m.get(x);
            assert.equal(get(T4+0x28),this.mhz-1);
            assert.equal(get(T4+0x40),1);
            assert.equal(get(T4+0x0c),0);
            assert.equal(get(T4+0x20),0);
            assert.equal(get(ADC+4),0x100);
            assert.equal(get(ADC+8),0x1a0101);
            assert.equal(get(ADC+0x10),7+(6<<6)+(6<<9));
            assert.equal(get(ADC+0x2c),1<<20);
            assert.equal(get(ADC+0x34),2+(3<<5));
            assert.equal(get(DMA+8),0x2581);
            assert.equal(get(DMA+12),256);
            assert.equal(get(DMA+16),ADC+0x4c);
            const pointer=get(DMA+20), rate=1e6/(get(T4+0x2c)+1);
            assert.ok(pointer>=0x20000000 && pointer<=0x20005000-512);
            assert.ok(supported.includes(rate));
            this.active={pointer,rate,at:m.now+Math.ceil(128000/rate)};
            this.starts++;
        }
    }
    complete(m) {
        if (!this.active) return;
        if (m.pending) this.during++;
        if (m.now<this.active.at || this.fail==='stall' || this.active.complete) return;
        this.active.complete=true;
        const values=Buffer.alloc(512);
        for(let i=0;i<128;i++) {
            values.writeUInt16LE(i*23,4*i);
            values.writeUInt16LE(4095-i*31,4*i+2);
        }
        m.u.mem_write(this.active.pointer,values);
        m.put(DMA+12,this.fail==='partial'?1:0);
        m.flags|=this.fail==='te'?10:2;
        this.done++;
    }
    check(m) {
        assert.equal(m.get(PA)>>>0,0xb4b20080);
        assert.equal(m.get(PB)&0xff,0x22);
        assert.equal(m.get(SPI),0x34c);
        assert.equal(m.get(T3),0);
        assert.equal(m.get(T4),0);
        if (!this.enabled) {
            assert.ok(this.transfers);
            return;
        }
        const cold=m.scenario==='cold';
        assert.ok(this.reads>=4096 && m.aux.ina>=35);
        let line=m.command('LAB');
        assert.match(line,/INA=OK MV=4980 UA=121500 MW=605 UWH=\d+ OVF=0 A_MV=1650 B_MV=2490/);
        assert.match(line,/PWM=OFF SCOPE=EMPTY RATE=2000 N=0 NOR=READY ID=EF4018/);
        if (cold) {
            assert.match(line,/STORE=ON,1 COUNT=3 CAP=258048 LAST=3/);
            let log=m.command('HISTORY ALL');
            for(let i=0;i<32 && !log.includes('END ');i++) { m.step(0); log+=m.drain(); }
            assert.match(log,/\r\n1,.*\r\n2,.*\r\n3,.*\r\nEND 3\r\n$/);
            assert.equal(this.programs,0);
            assert.equal(m.aux.writes,0);
            console.log('TRACE cold recovered=3 W25Q128_rewrites=0 EEPROM_rewrites=0');
            return;
        }
        for (const hz of [1,125,999,4096,20000]) {
            assert.equal(m.command('PWM '+hz+' 33'),'OK\r\n');
            assert.equal(m.get(T3),129);
            assert.equal(m.get(T3+0x1c),0x6800);
            assert.equal(m.get(T3+0x20),4096);
            const top=m.get(T3+0x2c)+1, f=48e6/((m.get(T3+0x28)+1)*top);
            assert.ok(top<=65535 && Math.abs(f/hz-1)<0.0003);
            assert.equal(m.get(T3+0x40),Math.round(top*0.33));
            assert.equal(m.get(PB)&0xf0,0xa0);
        }
        assert.equal(m.command('PWM OFF'),'OK\r\n');
        assert.equal(m.get(T3),0);
        assert.equal(m.get(PB)&0xf0,0x20);
        assert.equal(m.command('PAGE SCOPE'),'OK\r\n');
        for (const [fault,rate] of [['te',10000],['partial',10000],['stall',10000],
                                     ['',100],['',500],['',10000],['',2000]]) {
            this.fail=fault;
            let before=this.ldr;
            assert.equal(m.command('CAPTURE '+rate),'OK PENDING\r\n');
            for(let i=0;i<1400 && this.active;i++) m.step(0);
            assert.ok(!this.active);
            assert.equal(m.get(T4),0);
            assert.equal(m.get(DMA+8),0);
            assert.match(m.command('LAB'),fault?/SCOPE=FAIL .*N=0/:/SCOPE=READY .*N=128/);
            m.jump(60,10);
            assert.ok(this.ldr>before);
            assert.match(m.command('STATUS'),/ADC=3400 .*DMA=OK/);
        }
        assert.ok(this.during>0);
        let wave=m.command('WAVE');
        for(let i=0;i<255 && !wave.includes('END ');i++) {
            m.step(0);
            if (i%16===0) wave+=m.drain();
        }
        const rows=wave.trimEnd().split('\r\n');
        assert.equal(rows.length,130);
        assert.equal(rows[0],'sample,t_us,a_raw,b_raw,a_mv,b_mv');
        for(let i=0;i<128;i++) {
            const a=i*23,b=4095-i*31;
            assert.deepEqual(rows[i+1].split(',').map(Number),[i,i*500,a,b,
                Math.round(a*6600/4095),Math.round(b*6600/4095)]);
        }
        assert.equal(rows.at(-1),'END 128');
        assert.equal(m.command('PAGE POWER'),'OK\r\n');
        assert.equal(m.command('STORE ON 1'),'OK\r\n');
        for(let i=0;i<3;i++) m.jump(1000,100);
        line=m.command('LAB');
        assert.match(line,/STORE=ON,1 COUNT=3 CAP=258048 LAST=3/);
        assert.equal(this.programs,4);
        assert.equal(m.aux.writes,3);
        assert.equal(m.aux.ee[3],2);
        assert.equal(m.aux.ee.readUInt16LE(34),0x8001);
        let history=m.command('HISTORY 1');
        for(let i=0;i<20 && !history.includes('END ');i++) {m.step(0);history+=m.drain();}
        assert.match(history,/\r\n3,.*\r\nEND 1\r\n$/);
        console.log('TRACE lab INA_reads='+m.aux.ina+' SPI_reads='+this.reads+' PP='+this.programs+
                    ' NV_WIP_overlap=0 ADC_bursts='+this.starts+' waveform=128 TE=1 partial=1 stalled=1 overlaps='+this.during);
    }
}
module.exports=LabModel;
