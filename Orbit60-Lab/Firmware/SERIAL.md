# ORBIT / 60 LAB · 本地串口、红外学习与 CSV

[面板与首次烧录](README.md) · [仪器与现场记录扩展](PROTO-LAB.md) · [EEPROM 格式](STORAGE.md)

希望用图形界面操作时，直接打开 [串口工作台](../Console/index.html)。它可同步校时、调整设置、查询状态、学习红外按键和导出曲线数据。若浏览器不支持串口，可按下面的方法导出 CSV 再导入工作台。

## 连接和快速试用

J1 提供主板 5 V。J4 用支持 USB 数据的线连接电脑，HOST5 给 CH340N 一侧供电，TXU0202 在主板和串口桥之间转换逻辑电平。两端共地，没有电气隔离。两根线均需接好。不要把 RS-232 电平直接接到 MCU。

串口设置为 **115200 bit/s，8 位数据，无校验，1 位停止，无流控**。设备不回显输入，不会主动输出启动文字。每个命令使用一行 ASCII，可用 CR、LF 或 CRLF 结束。允许大小写混用和空格或水平制表符分隔，最多 79 个输入字节。每条响应以 CRLF 结束。收到完整响应后再发下一条，避免多个程序同时打开同一端口。

下面这组命令可由普通串口终端逐行发送。第二行需替换为实际日期时间。

```text
STATUS
TIME 2028-02-29 10:09:36
STATUS
TIMER 25 5
LIGHT AUTO
INTERVAL 15
LOG ON
PAGE AIR
```

一般成功返回 `OK`。`TIME` 先返回 `OK PENDING`，主循环随即写入并回读 RTC。检查后续 `STATUS` 的 `RTC=OK`、日期和时间。`RTC=SOFT` 表示只在本次开机生效。配置保存走独立的 EEPROM 流程，收到 `OK` 后仍需等 `MEM=READY DIRTY=0` 两个条件同时满足。两个字段在响应中间隔着日志信息。

### 使用随附的 Python 工具

只在使用电脑端脚本时需要 [pyserial 3.5](https://pypi.org/project/pyserial/3.5/)。可在自己的 Python 环境中安装，固件编译和离线测试无需串口库。进入本目录运行。

```sh
python -m pip install pyserial==3.5
python -m serial.tools.list_ports
python -B tools/orbit.py -p COM7
python -B tools/orbit.py -p COM7 SYNC
python -B tools/orbit.py -p COM7 LIGHT 3
python -B tools/orbit.py -p COM7 CSV 24 -o last24.csv
python -B tools/orbit.py -p COM7 CSV -o history.csv
python -B tools/orbit.py -p COM7 LAB
python -B tools/orbit.py -p COM7 HISTORY 120 -o lab-history.csv
python -B tools/orbit.py -p COM7 WAVE -o lab-wave.csv
```

把 `COM7` 换成实际端口，例如 Linux 常见的 `/dev/ttyUSB0`。省略命令默认读取 `STATUS`。`SYNC` 由电脑端转成含当地日期和时间的 `TIME` 命令，再自动请求 `STATUS` 确认 RTC 状态。没有时区、夏令时或联网自动对时。电脑时间应先校准。

导出时，脚本核对表头、列数、时间格式、数值范围、序号顺序和 `END` 行数，收到完整响应后才新建文件。已有同名文件会拒绝写入。`HISTORY` 和 `WAVE` 使用相同的 `-o` 选项。脚本用临时文件逐行暂存数据，日志须通过序号连续性与 INA226 换算校验，波形须通过组率、时间、原码和电压校验。中途失败会尝试发送 `CANCEL`。未指定 `-o` 时边收边输出到标准输出，可能留下不完整的屏幕内容。默认每行超时 20 秒，慢速链路可加 `--timeout 40`。中途断开后若设备仍在导出，可用 `CANCEL` 终止，等之前的发送队列排空后重试。

## 命令表

下表的斜线代表可选其一，方括号内为可选参数。输入时不写斜线或方括号。

| 输入 | 作用 |
| --- | --- |
| `HELP` | 输出可用命令 |
| `STATUS` | 一行返回当前状态和最新有效采样 |
| `TIME [YYYY-MM-DD] HH:MM:SS` | 24 小时制，年份限 2000–2099，月份、日期及时间各两位。只设时分秒时沿用可信日期 |
| `TIMER 25 5` | 仅就绪时设置专注、休息分钟数并进入专注就绪页。范围分别为 1–90 和 1–30 |
| `START` | 开始或继续计时，并显示计时页 |
| `PAUSE` | 暂停运行中的计时 |
| `RESET` | 当前阶段恢复满时长，回到就绪。此命令只控制倒计时 |
| `NEXT` | 仅就绪时切换到另一阶段 |
| `LIGHT AUTO` 或 `LIGHT 1` 至 `LIGHT 5` | 选择自动或手动档。夜间、时间不可信或 ADC 故障时仍限亮 |
| `PAGE CLOCK/TIMER/AIR/LEVEL/LOG/DISPLAY/POWER/SCOPE/STORE` | 进入指定页面，不影响后台计时 |
| `VIEW TEMP/RH/PRESS` | 进入环境页，选择突出显示温度、相对湿度或气压 |
| `UNIT C/F` | 控制屏幕温标。串口和日志固定摄氏度 |
| `ZERO` / `UNZERO` | 静止时记下当前位置为相对零点，或恢复绝对角度 |
| `TAP ON/OFF` | 打开或关闭轻敲两次翻页 |
| `LOG ON/OFF` | 启用或暂停自动记录，保留历史 |
| `INTERVAL 1/5/15/30/60` | 修改记录间隔，单位为分钟。修改后重新等待一个间隔 |
| `RING ON/OFF` / `OLED ON/OFF` | 开关灯环或屏幕。先开启另一个再关闭当前唯一输出 |
| `CSV` / `CSV 24` | 导出全部或最近 N 条，N 为 1–496。数量不足时仅返回已有数据 |
| `LAB` / `ENERGY RESET` | 查询实验页状态和测量读数，或清零本次净能耗 |
| `PWM 125 50` / `PWM OFF` | 打开或关闭测试输出，接线及典型用途见[实验步骤](LAB.md) |
| `CAPTURE 2000` / `WAVE` | 请求短采样，或读取上次完成的采样。详见[协议](PROTO-LAB.md) |
| `STORE ON 60` / `STORE OFF` | 按秒设置并启用现场记录，或关闭记录 |
| `HISTORY` / `HISTORY 120` / `HISTORY ALL` | 导出 U14。数值范围 1–258048，省略默认取最近 120 条 |
| `LEARN MODE/MINUS/PLUS/HOLD` | 开启 10 秒学习窗口，学习下一个有效的经典 NEC 命令 |
| `IR` | 查询最近收到的有效码、学习状态和四个映射 |
| `IR CLEAR` | 清除所有红外映射 |
| `CANCEL` | 结束导出和红外学习，响应 `OK CANCEL` |

### 读懂 STATUS

下例使用演示传感器数值。输出实际为一行，工具和终端可能自动折行。

```text
OK PRO PAGE=AIR RTC=OK DATE=2028-02-29 TIME=10:09:36 TIMER=FOCUS,READY,1500,25,5 LIGHT=AUTO LEVEL=5 ADC=3400 RING=ON OLED=ON PANEL=OK PLL=OK DMA=OK TEMP_C=25.00 RH_PCT=56.50 PA=100653 MG=-10,966,259 DEG10=-6,150 STABLE=1 ZERO=OFF TAP=OFF UNIT=C MEM=READY LOG=ON,15,128 DIRTY=0 LEARN=OFF SKIP=0 CAP=496
```

| 字段 | 单位和顺序 |
| --- | --- |
| `RTC DATE TIME` | RTC 状态、当地日历、时分秒。未知值用 `-`。状态为 `LOST` 时，若曾有可信时间，可继续显示软计时 |
| `TIMER` | 当前阶段、运行状态、剩余整秒向上取整、专注分钟数、休息分钟数 |
| `LIGHT LEVEL ADC` | 用户亮度偏好、实际输出档、PA0 滤波值 0–4095 |
| `RING OLED PANEL PLL DMA` | 两个输出偏好、屏幕应答、时钟锁定及灯环 DMA 状态。偏好可能因失效保护暂时被覆盖 |
| `TEMP_C RH_PCT PA` | 摄氏度、相对湿度百分比、BMP581 测得的站点气压，30,000–125,000 Pa。显示的小数位数不代表测量精度 |
| `MG DEG10 STABLE ZERO` | 滤波后的 X/Y/Z 加速度 mg、滚转与俯仰的十分之一度、判稳标记、相对零点开关 |
| `TAP UNIT` | 双击翻页开关、屏幕温标 |
| `MEM LOG DIRTY` | 存储状态，记录开关/间隔分钟/有效条数，是否有尚未确认落盘的配置 |
| `LEARN SKIP CAP` | 红外学习目标、隔离页总数、当前有效日志容量上限。正常空片分别为 `OFF 0 496` |

## CSV

`CSV 1` 的实际 ARM 数字仿真回包如下。时间、传感器和 ADC 均由测试台注入。终端手工保存时，从表头开始，截止最后一条记录，去掉 `END 1`。

```text
seq,date,time,rtc,temp_c,rh_pct,pressure_pa,x_mg,y_mg,z_mg,adc
1,2028-02-29,10:10:39,OK,25.00,56.50,100653,-10,966,259,3400
END 1
```

- 按写入先后返回，最近 N 条里最早的排在前面。序号为无符号 32 位数，溢出后回到 0。日历或时分秒无效时对应列为空，压力、加速度和 ADC 缺失时也留空。RTC 状态始终保留。温湿度没有有效读数时不新增记录。
- 在扫描、写入或失联期间，导出会返回 `ERR BUSY`。进入导出后冻结新写入，每个空闲总线轮次最多读一条。每条再次进行格式和 CRC 校验，失败时中止并返回 `ERR EEPROM`。未收到正确 `END N` 的数据视为不完整。
- 导出期间可发送 `CANCEL`。紧急停止 `PWM OFF` 也会中止导出并拉低 PB1。其他命令返回 `ERR EXPORT`，多余回复会使原始 CSV 数据流失去连续性。停止后重新请求。

## 经典 NEC 遥控

使用 38 kHz 的经典 NEC 遥控器。先发 `LEARN MODE`，10 秒内按一次想用的按键，再发 `IR`。如已学习，可见类似 `MODE=00FF45BA` 的字段。按同样方式学习 `MINUS`、`PLUS` 和 `HOLD`，其中 `HOLD` 直接触发中键长按动作。

固件按物理接收的地址、地址反码、命令、命令反码四个字节依次显示八位十六进制。一个码只对应一个动作，重复学习到另一键会移动原映射。默认没有绑定。短重复帧被忽略，相同完整帧须间隔至少约 210 ms。扩展地址 NEC、RC5、其他私有格式及长按自动连发不在本版支持范围内。光照、距离和接收头遮挡均会影响接收。

## 常见错误

| 回包 | 建议 |
| --- | --- |
| `ERR LINE` | 检查串口速率、编码、控制字节、溢出和 79 字节上限，重新发送完整一行 |
| `ERR COMMAND`、`ERR ARGS`、`ERR RANGE` | 查看 `HELP`，核对参数个数和数值范围 |
| `ERR TIME`、`ERR PAGE`、`ERR VIEW`、`ERR KEY` | 检查日期时间或枚举拼写 |
| `ERR STATE` | 检查计时状态。修改时长、切换阶段前先 `RESET` |
| `ERR BUSY` | 松开实体按键，退出编辑，或等待存储扫描及写入结束 |
| `ERR DISPLAY` | 至少保持一种显示输出开启 |
| `ERR UNSTABLE` | 将设备放稳，确认 `MG` 有读数且 `STABLE=1` 后再试 |
| `ERR EEPROM`、`ERR EXPORT` | 检查存储状态，必要时用 `CANCEL` 后重新导出 |
| `ERR NOR`、`ERR FOREIGN` | 现场记录存储不可用或格式无法识别。勿强行清除，先备份再排查 |
| `ERR SCOPE` | 先请求采样，等 `LAB` 返回 `SCOPE=READY` 后再读 `WAVE` |
| `ERR RESPONSE` | 响应超出内部长度限制，保留输入与版本信息，停止批量操作 |
