# ORBIT / 60 LAB Rev.C · 串口扩展

沿用 [基础命令与接线](SERIAL.md) 的 115200、8N1、逐行 ASCII 和 CRLF 终止方式。旧版 `STATUS` 保留 `OK PRO` 前缀和原字段，`CSV` 仍只访问 EEPROM。Rev.C 的 `PAGE` 另接受 `POWER`、`SCOPE`、`STORE`。量测和记录由以下命令控制，均不需要切到对应页面。操作失败以 `ERR` 开头。所有示例数字均为演示。

## LAB

单行查询，空格分隔，缺测数值用 `-`。客户端按键名解析并忽略未知键。

```text
OK LAB INA=OK MV=4980 UA=121500 MW=605 UWH=4382 OVF=0 A_MV=1650 B_MV=2490 PWM=250,50 SCOPE=READY RATE=2000 N=128 NOR=READY ID=EF4018 STORE=ON,60 COUNT=12 CAP=258048 LAST=12 DROP=0 BAD=0
```

- `INA=OK/LOST/SAT`。MV、UA、MW 为 V5P 分流后负载侧总线毫伏、带符号微安、带符号毫瓦。UWH 为本次启动以来的有符号净微瓦时，未测区间不积分，积分采用相邻合格样本，间隔超过 500 ms 跳过。饱和到 ±2147483647 µWh 时 OVF=1。发送 `ENERGY RESET` 清本次累计，返回 `OK`，不删除历史。
- `A_MV B_MV` 为 J5 两路输入毫伏，按名义 3.3 V、二分之一分压换算。允许测量范围 0–5 V，共地。输出数值可能超出该区间，不能据此扩大电气范围。
- `PWM OFF` 或 `PWM 250 50` 返回 `OK`。频率 1–20000 Hz，占空比为 0–100 的整数百分数。状态 `PWM=OFF` 或 `PWM=频率,占空比`，表示请求值。输出为 PB1，启动默认关闭。开启后应主动发送 `PWM OFF` 结束，断开串口不等同于关断。
- `CAPTURE 2000` 请求 128 组 A、B 短采样，合法组率为 100、500、2000、10000 Hz。成功返回 `OK PENDING`。轮询 `LAB` 的 `SCOPE=EMPTY/BUSY/READY/FAIL`，`RATE` 为名义组率，`N` 仅就绪时为 128。完成后数据保留到下一次采样、面板更换组率或复位。
- `NOR=SCAN/READY/FOREIGN/LOST/ERROR`，`ID` 是 6 位十六进制 JEDEC ID。仅 EF4018 识别为装配目标；ID 本身不能识别完整订货型号。`STORE=OFF,60` 或 `STORE=ON,60` 为现场记录开关与间隔秒数。`COUNT CAP LAST DROP` 依次为可导出记录数、理论容量、最新序号、当前启动漏记计数。`BAD` 是被隔离的扇区数，范围 0–4096，覆盖未知格式、写入中断或序号断开的情况，不能用来判断芯片出厂质量。扫描后以 READY 状态为准。
- `STORE ON 60` 设间隔 1–3600 整数秒并启用现场日志，`STORE OFF` 关闭。均返回 `OK`。开关配置与 `LOG` 独立，历史不会因 OFF 删除。异格式介质禁止自动擦除。没有串口清空整片的命令。

## WAVE

就绪后发送 `WAVE`，输出表头、128 行和独立的 `END 128`。首列为 0–127，t_us 是每次 A 通道触发相对于首个触发的名义微秒数，两次触发之间顺序采 A 和 B，不保证同步。ADC 原码 0–4095，换算毫伏取最近整数。

```text
sample,t_us,a_raw,b_raw,a_mv,b_mv
0,0,1024,1545,1650,2490
1,500,1025,1546,1652,2492
```

## HISTORY

`HISTORY` 默认最近 120 条。`HISTORY 2000` 指定条数，范围 1–258048。`HISTORY ALL` 导出全部现存现场日志。均按写入先后返回，记录不足时返回实际条数，序号为无符号 32 位数。日历和时分秒无效时对应列留空，`uptime_ms` 为本次开机后的运行毫秒，约 49.7 天回绕。掉电或能量复位可使 `energy_uwh` 重新从 0 起算。未测字段留空，PWM 关闭时末两列为 0、0。温湿度两位小数，其他量为整数。

```text
seq,date,time,rtc,uptime_ms,temp_c,rh_pct,pressure_pa,x_mg,y_mg,z_mg,adc,bus_mv,current_ua,power_mw,energy_uwh,a_mv,b_mv,pwm_hz,duty_pct
12,2028-02-29,10:10:39,OK,720000,25.00,56.50,100653,-10,966,259,3400,4980,121500,605,4382,1650,2491,250,50
END 1
```

导出期间可发送 `CANCEL`，应答 `OK CANCEL`。如需立即关闭 PWM，直接发送 `PWM OFF` 也会中止导出并回 `OK`。其他控制命令会返回 `ERR EXPORT`，中断时丢弃无正确结束标志的结果。较大的导出要流式接收，按单行接收时间处理超时。全量导出可能持续数十分钟或更长。`WAVE` 与 `HISTORY` 期间 U14 停止启动新写入，错过的记录计入 `DROP`。现场记录序号在正常导出时逐条递增，`4294967295` 后回到 `0`。发现无效记录会以 `ERR NOR` 中止，不能用空行填补。累计能耗饱和时对应列为空。忙时返回 `ERR BUSY`，未采样或采集故障时 `ERR SCOPE`，外部存储不可用时 `ERR NOR`，遇未知内容时 `ERR FOREIGN`，参数个数和范围错误分别返回 `ERR ARGS`、`ERR RANGE`。
