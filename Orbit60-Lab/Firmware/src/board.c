#include "board.h"
#include "lab.h"

/* STM32F103C8T6, ST RM0008 rev 21, DS5319, ES096. All configuration is
   local to this board. No vendor runtime, generated HAL, or external clock. */
#define REG(a)           (*(volatile uint32_t *)(uintptr_t)(a))
#define BIT(n)           (1u << (n))
#define RCC              0x40021000u
#define RCC_CR           REG(RCC + 0x00)
#define RCC_CFGR         REG(RCC + 0x04)
#define RCC_APB1RSTR     REG(RCC + 0x10)
#define RCC_AHBENR       REG(RCC + 0x14)
#define RCC_APB2ENR      REG(RCC + 0x18)
#define RCC_APB1ENR      REG(RCC + 0x1c)
#define FLASH_ACR        REG(0x40022000)
#define SYST_CSR         REG(0xe000e010)
#define SYST_RVR         REG(0xe000e014)
#define SYST_CVR         REG(0xe000e018)
#define IWDG_KR          REG(0x40003000)
#define IWDG_PR          REG(0x40003004)
#define IWDG_RLR         REG(0x40003008)
#define IWDG_SR          REG(0x4000300c)
#define PA               0x40010800u
#define PB               0x40010c00u
#define GPIO_IDR(p)      REG((p) + 0x08)
#define GPIO_BSRR(p)     REG((p) + 0x10)
#define TIM1             0x40012c00u
#define TIM_CR1          REG(TIM1 + 0x00)
#define TIM_CR2          REG(TIM1 + 0x04)
#define TIM_DIER         REG(TIM1 + 0x0c)
#define TIM_EGR          REG(TIM1 + 0x14)
#define TIM_CCMR1        REG(TIM1 + 0x18)
#define TIM_CCER         REG(TIM1 + 0x20)
#define TIM_PSC          REG(TIM1 + 0x28)
#define TIM_ARR          REG(TIM1 + 0x2c)
#define TIM_RCR          REG(TIM1 + 0x30)
#define TIM_CCR1         REG(TIM1 + 0x34)
#define TIM_BDTR         REG(TIM1 + 0x44)
#define DMA1             0x40020000u
#define DMA_ISR          REG(DMA1)
#define DMA_IFCR         REG(DMA1 + 4)
#define CHANNEL(x)       (DMA1 + 8u + 20u * ((x) - 1u))
#define DMA_CCR(x)       REG(CHANNEL(x))
#define DMA_COUNT(x)     REG(CHANNEL(x) + 4)
#define DMA_PERIPH(x)    REG(CHANNEL(x) + 8)
#define DMA_MEM(x)       REG(CHANNEL(x) + 12)
#define DMA_FLAGS(x)     ((DMA_ISR >> (4u * ((x) - 1u))) & 15u)
#define ADC1             0x40012400u
#define ADC_SR           REG(ADC1)
#define ADC_CR2          REG(ADC1 + 0x08)
#define ADC_SMPR2        REG(ADC1 + 0x10)
#define ADC_SQR1         REG(ADC1 + 0x2c)
#define ADC_SQR3         REG(ADC1 + 0x34)
#define ADC_DR           REG(ADC1 + 0x4c)
typedef struct {
    volatile uint32_t cr1, cr2, oar1, oar2, dr, sr1, sr2, ccr, trise;
} I2c;
typedef struct {
    I2c *reg;
    uint8_t rcc, scl, tx, rx;
} Bus;
enum { LED_CH = 2, AUX_TX = 4, AUX_RX = 5, RTC_TX = 6, RTC_RX = 7 };
/* RM0008 table 78. USART1 uses interrupts only. Do not enable TIM1_UP
   on DMA1 channel 5: it shares that request line with I2C2_RX. */
static const Bus primary = { (I2c *)0x40005400u, 21, 6,  RTC_TX, RTC_RX };
static const Bus aux     = { (I2c *)0x40005800u, 22, 10, AUX_TX, AUX_RX };
#define TIM2             0x40000000u
#define TIM3             0x40000400u
#define TIM4             0x40000800u
#define SPI1             0x40013000u
#define SPI_CR1          REG(SPI1)
#define SPI_SR           REG(SPI1+0x08)
#define SPI_DR           (*(volatile uint8_t *)(uintptr_t)(SPI1+0x0c))
#define ADC_CR1          REG(ADC1+0x04)
#define TICKS            ((uint16_t)REG(TIM2 + 0x24))
#define UART             0x40013800u
#define U_SR             REG(UART + 0x00)
#define U_DR             REG(UART + 0x04)
#define U_BRR            REG(UART + 0x08)
#define U_CR1            REG(UART + 0x0c)
#define EXTI             0x40010400u
#define EXTI_PR          REG(EXTI + 0x14)

static volatile uint32_t milliseconds;
static unsigned core_mhz, pclk1_mhz;
static bool adc_ready, led_busy, capture_busy;
static uint32_t capture_start, capture_timeout;
static uint32_t led_start;

void SysTick_Handler(void) { ++milliseconds; }
uint32_t board_now(void) { return milliseconds; }
void board_sleep(void) { __asm volatile ("wfi" ::: "memory"); }
void board_watchdog(void) { IWDG_KR = 0xaaaau; }

static void watchdog_init(void) {
    IWDG_KR = 0xcccc;
    IWDG_KR = 0x5555;
    IWDG_PR = 4;        /* LSI / 64, about 2 s at 40 kHz. */
    IWDG_RLR = 1249;
    uint32_t start = board_now();
    while (IWDG_SR && elapsed(board_now(), start) < 10u) {}
    board_watchdog();
}

/* Called only from reset. 48 MHz at nominal HSI, APB1 / 2, ADC / 4.
   Two Flash waits leave room for the positive HSI tolerance. */
static bool clocks(void) {
    core_mhz = pclk1_mhz = 8;
    RCC_CR |= BIT(0);
    FLASH_ACR = BIT(4) | 2u;
    RCC_CFGR = (10u << 18) | (4u << 8) | (1u << 14);
    RCC_CR |= BIT(24);
    for (unsigned i = 0; i < 100000u; ++i) {
        if (RCC_CR & BIT(25)) {
            RCC_CFGR |= 2u;
            for (unsigned j = 0; j < 100000u; ++j) {
                if ((RCC_CFGR & 12u) == 8u) {
                    core_mhz = 48;
                    pclk1_mhz = 24;
                    return true;
                }
            }
            break;
        }
    }
    RCC_CFGR = 0;
    RCC_CR &= ~BIT(24);
    return false;
}

static void pin(uint32_t port, unsigned num, unsigned cfg) {
    const uint32_t reg = port + (num / 8u) * 4u;
    unsigned shift = (num & 7u) * 4u;
    REG(reg) = (REG(reg) & ~(15u << shift)) | (cfg << shift);
}

static void pause_bus(void) {
    /* Conservative >= 5 us GPIO settle time, used only during bus recovery. */
    for (unsigned i = 0; i < core_mhz * 5u; ++i) __asm volatile ("nop");
}

void board_buzzer(bool enable) {
    GPIO_BSRR(PB) = enable ? BIT(0) : BIT(16);
}

uint8_t board_keys(void) {
    /* PB12 MODE, PB13 MINUS, PB14 PLUS. All switch to GND. */
    return (uint8_t)((~GPIO_IDR(PB) >> 12) & 7u);
}

static bool adc_calibrate(void) {
    ADC_CR2 = 0;
    ADC_CR1 = 0;
    /* PA0 239.5 cycles. Buffered PA2 and PA3 use 71.5 cycles each. */
    ADC_SMPR2 = 7u | (6u << 6) | (6u << 9);
    ADC_SQR1 = 0;
    ADC_SQR3 = 0;
    ADC_CR2 = BIT(0);
    pause_bus();
    for (unsigned bit = 3; bit >= 2; --bit) {
        ADC_CR2 |= BIT(bit);   /* RSTCAL, then CAL. */
        uint32_t at = board_now();
        while (ADC_CR2 & BIT(bit))
            if (elapsed(board_now(), at) >= 5u) return false;
    }
    ADC_CR2 = BIT(0) | (7u << 17) | BIT(20);
    return true;
}

static bool single_adc(uint16_t *sample, unsigned channel) {
    if (capture_busy) return false;
    if (!adc_ready) {
        adc_ready = adc_calibrate();
        if (!adc_ready) return false;
    }
    ADC_SQR3 = channel;
    ADC_SR = 0;
    ADC_CR2 |= BIT(22);
    uint32_t at = board_now();
    while (!(ADC_SR & BIT(1))) {
        if (elapsed(board_now(), at) >= 3u) {
            adc_ready = false;
            return false;
        }
    }
    *sample = (uint16_t)(ADC_DR & 4095u);
    return true;
}

bool board_adc(uint16_t *sample) { return single_adc(sample, 0); }
bool board_pair(uint16_t *a, uint16_t *b) {
    return single_adc(a,2) && single_adc(b,3);
}

static void dma_end(unsigned ch) {
    DMA_CCR(ch) = 0;
    /* ES096 §2.4.1: never clear the global flag on an active channel. */
    DMA_IFCR = 15u << ((ch - 1u) * 4u);
}

static void dma_begin(unsigned ch, uintptr_t periph, uintptr_t memory, size_t n, uint32_t config) {
    dma_end(ch);
    DMA_COUNT(ch) = (uint32_t)n;
    DMA_PERIPH(ch) = (uint32_t)periph;
    DMA_MEM(ch) = (uint32_t)memory;
    __asm volatile ("dmb" ::: "memory");
    DMA_CCR(ch) = config | BIT(7) | BIT(0);  /* MINC, EN */
}

static void led_init(void) {
    TIM_CR1 = BIT(7);          /* ARPE */
    TIM_CR2 = BIT(3);          /* CCDS: send CC1 DMA requests on update. */
    TIM_DIER = 0;
    TIM_PSC = 0;
    TIM_ARR = BIT_TICKS - 1u;
    TIM_RCR = 0;
    TIM_CCMR1 = (6u << 4) | BIT(3);  /* PWM1, OC1PE */
    TIM_CCR1 = 0;
    TIM_EGR = 1;
    TIM_CCER = BIT(0);
    TIM_BDTR = BIT(15);        /* Advanced timer main output enable. */
    pin(PA, 8, 0xbu);          /* AF push-pull, 50 MHz. */
    TIM_CR1 |= BIT(0);
}

bool board_led_clock_ok(void) {
    return (RCC_CR & BIT(25)) && (RCC_CFGR & 12u) == 8u;
}

void board_led_abort(void) {
    TIM_DIER = 0;
    dma_end(LED_CH);
    led_busy = false;
    TIM_CCR1 = 0;
    TIM_EGR = 1;
}

LedStatus board_led_poll(void) {
    unsigned flags = DMA_FLAGS(LED_CH);
    if (!led_busy) return (flags & 10u) ? LED_FAILED : LED_IDLE;
    if (!(flags & 10u) && elapsed(board_now(), led_start) < 8u) return LED_PENDING;
    /* Normal (non-circular) DMA: TC alone is insufficient if TE is also
       set, or a partial frame remains. Never treat idle as completion. */
    if ((flags & 10u) != 2u || DMA_COUNT(LED_CH) != 0u) {
        board_led_abort();
        return LED_FAILED;
    }
    TIM_DIER = 0;
    dma_end(LED_CH);
    led_busy = false;
    return LED_DONE;
}

bool board_led_submit(const uint16_t *pulses) {
    if (led_busy || !board_led_clock_ok()) return false;
    /* TIM1_CH1 -> DMA1 channel 2. CCR preload means the first new compare
       takes effect on the next period, never midway through a pulse. */
    dma_begin(LED_CH, (uintptr_t)&TIM_CCR1, (uintptr_t)pulses, DMA_WORDS,
              (3u << 12) | BIT(10) | BIT(8) | BIT(4));
    led_busy = true;
    led_start = board_now();
    TIM_DIER = BIT(9); /* CC1DE, not UDE. */
    return true;
}

static uint32_t lock(void);
static void unlock(uint32_t mask);

static void bus_reset(const Bus *b) {
    /* Single-master only. Release both wires and clock out a stranded byte.
       Send GPIO START/STOP before the SWRST in ES096 section 2.8.7. Do
       not drive a stuck line high; a persistent fault will time out again. */
    I2c *i = b->reg;
    const unsigned scl = BIT(b->scl), sda = scl << 1, pins = scl | sda;
    RCC_APB1RSTR |= BIT(b->rcc);
    RCC_APB1RSTR &= ~BIT(b->rcc);
    i->cr1 = 0;
    GPIO_BSRR(PB) = pins;
    pin(PB,b->scl,0x6u);
    pin(PB,b->scl+1u,0x6u);
    pause_bus();
    for (unsigned k = 0; k < 9 && (GPIO_IDR(PB) & pins) == scl; ++k) {
        GPIO_BSRR(PB) = scl << 16;
        pause_bus();
        GPIO_BSRR(PB) = scl;
        pause_bus();
    }
    if ((GPIO_IDR(PB) & pins) == pins) {
        GPIO_BSRR(PB) = sda << 16;
        pause_bus();
        if ((GPIO_IDR(PB) & pins) == scl) {
            GPIO_BSRR(PB) = scl << 16;
            pause_bus();
            if (!(GPIO_IDR(PB) & pins)) {
                GPIO_BSRR(PB) = scl;
                pause_bus();
                if ((GPIO_IDR(PB) & pins) == scl) {
                    GPIO_BSRR(PB) = sda;
                    pause_bus();
                    (void)GPIO_IDR(PB);
                }
            }
        }
    }
    GPIO_BSRR(PB) = pins;
    pin(PB,b->scl,0xeu);
    pin(PB,b->scl+1u,0xeu);
    i->cr1 = BIT(15);
    i->cr1 = 0;
    i->cr2 = pclk1_mhz;
    i->oar1 = BIT(14);
    if (b == &aux) {
        /* Fast-mode, duty 2:1. Nominal 166.67 kHz on either clock path.
           24 MHz -> F/S, CCR=48, TRISE=8. 8 MHz -> F/S, CCR=16, TRISE=3. */
        i->ccr = BIT(15) | (pclk1_mhz * 2u);
        i->trise = pclk1_mhz * 3u / 10u + 1u;
    } else {
        /* Standard mode. Allow for a fast HSI. RTC uses a STOP between
           pointer write and data read to avoid ES096 section 2.8.5. */
        i->ccr = pclk1_mhz * 5u + (pclk1_mhz == 24 ? 4u : 2u);
        i->trise = pclk1_mhz + 1u;
    }
    i->cr1 = BIT(0);
}

static bool bus_idle(const I2c *i, uint32_t start) {
    while ((i->cr1 & (BIT(8) | BIT(9))) || (i->sr2 & BIT(1)))
        if (elapsed(board_now(), start) >= 9u) return false;
    return true;
}

static bool bus_event(const I2c *i, uint32_t mask, uint32_t start) {
    for (;;) {
        unsigned sr = i->sr1;
        if ((sr & 0x0f00u) || elapsed(board_now(), start) >= 9u) return false;
        if (sr & mask) return true;
    }
}

static bool addressed(I2c *i, uint8_t addr, bool read, bool ack, uint32_t start) {
    i->cr1 = BIT(0) | BIT(8) | (ack ? BIT(10) : 0u);
    if (!bus_event(i, BIT(0), start)) return false;
    i->dr = ((uint32_t)addr << 1) | (read ? 1u : 0u);
    return bus_event(i, BIT(1), start);
}

static bool bus_dma(const Bus *b, uintptr_t memory, size_t n, bool read, uint32_t start) {
    /* ADDR stretches SCL until SR2 is read. Arm DMA first. For n >= 2,
       LAST generates the final NACK in hardware. No IRQ protocol races. */
    I2c *i = b->reg;
    unsigned ch = read ? b->rx : b->tx;
    dma_begin(ch, (uintptr_t)&i->dr, memory, n, BIT(12) | (read ? 0u : BIT(4)));
    i->cr2 = pclk1_mhz | BIT(11) | (read ? BIT(12) : 0u);
    (void)i->sr1;
    (void)i->sr2;
    bool ok;
    for (;;) {
        unsigned flags = DMA_FLAGS(ch);
        if ((flags & BIT(3)) || (i->sr1 & 0x0f00u) || elapsed(board_now(), start) >= 9u) {
            ok = false;
            break;
        }
        if (flags & BIT(1)) {
            ok = DMA_COUNT(ch) == 0;
            break;
        }
    }
    i->cr2 = pclk1_mhz;
    dma_end(ch);
    __asm volatile ("dmb" ::: "memory");
    return ok && (read || bus_event(i, BIT(2), start)); /* last TX byte ACKed */
}

static bool bus_one(const Bus *b, uint8_t *out, uint32_t start) {
    /* ES096 2.8.1, EV6_3. ACK is already zero. Keep SCL low while ADDR
       is cleared and STOP is programmed. No loops in this critical window. */
    I2c *i = b->reg;
    uint32_t mask = lock();
    GPIO_BSRR(PB) = BIT(b->scl + 16u);
    pin(PB,b->scl,0x6u);
    (void)i->sr1;
    (void)i->sr2;
    i->cr1 = BIT(0) | BIT(9);
    pin(PB,b->scl,0xeu);
    GPIO_BSRR(PB) = BIT(b->scl);
    unlock(mask);
    if (!bus_event(i, BIT(6), start)) return false;
    *out = (uint8_t)i->dr;
    return true;
}

static bool transfer(const Bus *b, uint8_t addr, const uint8_t *tx, size_t len,
                     uint8_t *rx, size_t n) {
    uint32_t start = board_now();
    I2c *i = b->reg;
    if (addr > 0x7f || (!len && !n) || len > 42 || n > 40 ||
        (!tx && len) || (!rx && n)) return false;
    if (!bus_idle(i,start)) goto recover;
    if (len) {
        if (!addressed(i,addr,false,false,start) ||
            !bus_dma(b,(uintptr_t)tx,len,false,start)) goto recover;
    }
    if (n) {
        /* A combined transaction issues a repeated START after TX BTF. */
        if (!addressed(i,addr,true,n>1,start)) goto recover;
        if (n == 1) {
            if (!bus_one(b,rx,start)) goto recover;
        } else if (!bus_dma(b,(uintptr_t)rx,n,true,start)) goto recover;
    }
    if (n != 1) i->cr1 = BIT(0) | BIT(9);
    if (!bus_idle(i,start) || (i->sr1 & 0x0f00u)) goto recover;
    pause_bus();
    return true;

recover:
    i->cr2 = pclk1_mhz;
    if ((i->sr1 & 0x0f00u) == BIT(10) && !(i->cr1 & (BIT(8) | BIT(9)))) {
        /* A normal NACK releases the bus without resetting this controller. */
        i->cr1 = BIT(0) | BIT(9);
        i->sr1 = 0;
        if (bus_idle(i,start)) {
            pause_bus();
            return false;
        }
    }
    bus_reset(b);
    return false;
}

bool bus_write(uint8_t addr, const uint8_t *bytes, size_t n) {
    return n && n <= 40u && transfer(&primary,addr,bytes,n,NULL,0);
}

bool bus_read(uint8_t addr, uint8_t *bytes, size_t n) {
    return n >= 3 && transfer(&primary,addr,NULL,0,bytes,n);
}

bool aux_transfer(uint8_t addr, const uint8_t *tx, size_t len, uint8_t *rx, size_t n) {
    return transfer(&aux,addr,tx,len,rx,n);
}

static void pro_init(void);

static __attribute__((noinline)) void lab_init(void) {
    board_pwm(0,0);
    pin(PA,2,0);
    pin(PA,3,0);
    GPIO_BSRR(PA) = BIT(4);   /* drive CS# high before configuring SPI */
    pin(PA,4,0x2u);
    pin(PA,5,0xbu);
    pin(PA,6,0x4u);
    pin(PA,7,0xbu);
    /* Mode 0, 8-bit, software NSS, master HCLK/4 (12 or 2 MHz). */
    SPI_CR1 = BIT(9)|BIT(8)|BIT(6)|BIT(3)|BIT(2);
}

bool board_init(void) {
    bool pll = clocks();
    RCC_AHBENR |= BIT(0);
    RCC_APB2ENR |= BIT(0) | BIT(2) | BIT(3) | BIT(9) | BIT(11) | BIT(12) | BIT(14);
    RCC_APB1ENR |= BIT(22) | BIT(21) | BIT(0) | BIT(1) | BIT(2);
    (void)RCC_APB1ENR;
    board_buzzer(false);
    pin(PB, 0, 0x2u);
    lab_init();
    GPIO_BSRR(PA) = BIT(24);
    pin(PA, 8, 0x2u);
    pin(PA, 0, 0);
    GPIO_BSRR(PB) = BIT(12) | BIT(13) | BIT(14);
    for (unsigned i = 12; i <= 14; ++i) pin(PB, i, 0x8u);
    /* PA13/14 remain at their SWD reset setting. */
    SYST_RVR = core_mhz * 1000u - 1u;
    SYST_CVR = 0;
    SYST_CSR = 7;
    watchdog_init();
    pro_init();
    if (pll) led_init();
    bus_reset(&primary);
    bus_reset(&aux);
    adc_ready = adc_calibrate();
    return pll;
}

/* USART1 RX and TX queues are single-producer/single-consumer. The ISR
   never waits for a response. A lost byte invalidates the entire input line. */
enum { TX_CAP = 1024, RX_CAP = 256 };
static uint8_t tx_queue[TX_CAP], rx_queue[RX_CAP];
static volatile uint16_t tx_head, tx_tail;
static volatile uint8_t rx_head, rx_tail;
static volatile bool input_lost;
static volatile uint32_t pending_code;

static uint32_t lock(void) {
    uint32_t mask;
    __asm volatile("mrs %0, primask\ncpsid i" : "=r"(mask) :: "memory");
    return mask;
}

static void unlock(uint32_t mask) {
    __asm volatile("msr primask, %0" :: "r"(mask) : "memory");
}

void USART1_IRQHandler(void) {
    uint32_t sr = U_SR;
    if (sr & (BIT(5) | 15u)) {
        uint8_t byte = (uint8_t)U_DR; /* SR then DR clears RXNE and ORE/FE/NE */
        uint8_t next = (uint8_t)(rx_head + 1u);
        if (next == rx_tail) input_lost = true;
        if (!input_lost) {
            rx_queue[rx_head] = sr & 15u ? 0xff : byte;
            __asm volatile ("dmb" ::: "memory");
            rx_head = next;
        }
    }
    if ((sr & BIT(7)) && (U_CR1 & BIT(7))) {
        if (tx_tail != tx_head) {
            U_DR = tx_queue[tx_tail];
            tx_tail = (tx_tail + 1u) % TX_CAP;
        }
        if (tx_tail == tx_head) U_CR1 &= ~BIT(7);
    }
}

bool board_console_get(uint8_t *byte) {
    if (input_lost) {
        uint32_t mask = lock();
        rx_tail = rx_head;
        input_lost = false;
        unlock(mask);
        *byte = 0xff;
        return true;
    }
    if (rx_tail == rx_head) return false;
    __asm volatile ("dmb" ::: "memory");
    *byte = rx_queue[rx_tail];
    rx_tail = (uint8_t)(rx_tail+1u);
    return true;
}

size_t board_console_room(void) {
    return (tx_tail + TX_CAP - 1u - tx_head) % TX_CAP;
}

bool console_send(const char *s, size_t n) {
    if (n > board_console_room()) return false;
    uint16_t cursor = tx_head;
    while (n--) {
        tx_queue[cursor] = (uint8_t)*s++;
        cursor = (cursor + 1u) % TX_CAP;
    }
    __asm volatile ("dmb" ::: "memory");
    tx_head = cursor;
    U_CR1 |= BIT(7);
    return true;
}

void EXTI1_IRQHandler(void) {
    static Infrared decoder;
    static uint16_t previous;
    static uint32_t stamp;
    uint16_t tick = TICKS;
    bool high = (GPIO_IDR(PA) & BIT(1)) != 0;
    EXTI_PR = BIT(1);
    uint32_t now = board_now();
    uint16_t us = (uint16_t)(tick - previous) / 2u;
    previous = tick;
    if (elapsed(now,stamp) > 20u) us = 0; /* reject stale timer wraps */
    stamp = now;
    uint32_t code = ir_edge(&decoder, high, us);
    if (code) pending_code = code;
}

uint32_t board_ir_code(void) {
    if (!pending_code) return 0;
    uint32_t mask = lock();
    uint32_t code = pending_code;
    pending_code = 0;
    unlock(mask);
    return code;
}

static void pro_init(void) {
    /* APB1 timer clock equals HCLK at both the normal and fallback rates. */
    REG(TIM2 + 0x28) = core_mhz / 2u - 1u;
    REG(TIM2 + 0x2c) = 0xffffu;
    REG(TIM2 + 0x14) = 1;
    REG(TIM2) = 1;
    GPIO_BSRR(PA) = BIT(1) | BIT(9) | BIT(10);
    pin(PA,1,0x8u);
    pin(PA,9,0xau); /* USART1_TX AF push-pull */
    pin(PA,10,0x8u);
    U_CR1 = 0;
    U_BRR = (core_mhz*1000000u + 57600u) / 115200u;
    (void)U_SR;
    (void)U_DR;
    U_CR1 = BIT(13) | BIT(5) | BIT(3) | BIT(2); /* UE, RXNEIE, TE, RE; 8N1 */
    REG(0x40010008u) &= ~(15u << 4); /* EXTI1 = PA1 */
    REG(EXTI + 0x08) |= BIT(1);
    REG(EXTI + 0x0c) |= BIT(1);
    EXTI_PR = BIT(1);
    REG(EXTI) |= BIT(1);
    REG(0xe000e100u) = BIT(7);  /* EXTI1 */
    REG(0xe000e104u) = BIT(5);  /* USART1, IRQ 37 */
}

/* TIM4 CC4 generates an internal event only. No GPIO other than PA2/PA3
   and no timer DMA request is involved. ADC1 owns DMA1 CH1 during the burst. */
bool board_scope_begin(uint16_t *memory, unsigned rate) {
    if (capture_busy || !lab_rate(rate)) return false;
    if (!adc_ready) adc_ready=adc_calibrate();
    if (!adc_ready) return false;
    REG(TIM4)=0;
    REG(TIM4+0x0c)=0;
    REG(TIM4+0x28)=core_mhz-1u;
    REG(TIM4+0x2c)=1000000u/rate-1u;
    REG(TIM4+0x40)=1;
    REG(TIM4+0x1c)=0;                  /* CH4 output compare, frozen */
    REG(TIM4+0x20)=0;                  /* no alternate function output */
    REG(TIM4+0x14)=1;
    REG(TIM4+0x10)=0;
    ADC_CR2 = BIT(0);                  /* stop the software trigger */
    ADC_CR1 = BIT(8);                  /* SCAN */
    ADC_SQR1 = 1u<<20;                 /* 2 conversions */
    ADC_SQR3 = 2u | (3u<<5);
    ADC_SR = 0;
    dma_begin(1,(uintptr_t)&ADC_DR,(uintptr_t)memory,2*LAB_SAMPLES,
              (2u<<12) | BIT(10) | BIT(8));
    ADC_CR2=BIT(0)|BIT(8)|(5u<<17)|BIT(20);
    capture_busy=true;
    capture_start=board_now();
    capture_timeout=(LAB_SAMPLES*1000u+rate-1)/rate+25u;
    REG(TIM4)=1;
    return true;
}

unsigned board_scope_poll(void) {
    if (!capture_busy) return SCOPE_ERROR;
    unsigned flags=DMA_FLAGS(1);
    if (!(flags&10u) && elapsed(board_now(),capture_start)<capture_timeout)
        return SCOPE_WAIT;
    bool ok=(flags&10u)==2u && !DMA_COUNT(1);
    REG(TIM4)=0;
    ADC_CR2=0;   /* stop a new trigger in flight before returning PA0 */
    dma_end(1);
    __asm volatile ("dmb" ::: "memory");
    ADC_CR1=0;
    ADC_SR=0;
    adc_ready=false;                   /* recalibrate before software conversion */
    capture_busy=false;
    return ok ? SCOPE_DONE : SCOPE_ERROR;
}

void board_pwm(unsigned hz, unsigned duty) {
    /* Low output also on OFF, invalid commands, power-up and timer reconfiguration. */
    GPIO_BSRR(PB)=BIT(17);
    pin(PB,1,0x2u);
    REG(TIM3)=0;
    REG(TIM3+0x20)=0;
    if (!hz || hz>20000 || duty>100 || !duty) return;
    uint32_t clock=core_mhz*1000000u;
    uint32_t div=(clock+65535u*hz-1u)/(65535u*hz);
    uint32_t period=(clock+div*hz/2u)/(div*hz);
    REG(TIM3+0x28)=div-1u;
    REG(TIM3+0x2c)=period-1u;
    REG(TIM3+0x1c)=(6u<<12)|BIT(11);  /* PWM1, OC4PE */
    REG(TIM3+0x40)=(period*duty+50u)/100u;
    REG(TIM3+0x14)=1;
    REG(TIM3+0x20)=BIT(12);
    pin(PB,1,0xau);                   /* 2 MHz AF push-pull */
    REG(TIM3)=BIT(7)|BIT(0);
}

static bool spi_byte(uint8_t byte, uint8_t *value, uint32_t start) {
    while (!(SPI_SR&BIT(1))) if (elapsed(board_now(),start)>=8) return false;
    SPI_DR=byte;
    while (!(SPI_SR&BIT(0))) if (elapsed(board_now(),start)>=8) return false;
    *value=SPI_DR;
    return !(SPI_SR&(BIT(5)|BIT(6)));
}

bool board_flash(uint8_t op, uint32_t addr, const uint8_t *out, uint8_t *in, size_t n) {
    bool addressed_op = op==0x03 || op==0x02 || op==0x20;
    if (n>256 || (n && !out && !in) || addr>=0x1000000 || addr+n>0x1000000) return false;
    if (op==0x02 && (!out || !n || (addr&255u)+n>256)) return false;
    if (op==0x20 && ((addr&4095u) || n)) return false;
    if (!addressed_op && op!=0x06 && op!=0x04 && op!=0x05 && op!=0x35 && op!=0x9f)
        return false;
    if (!(SPI_CR1&BIT(6))) return false;
    uint8_t discard;
    uint32_t start=board_now();
    GPIO_BSRR(PA)=BIT(20);
    bool good=spi_byte(op,&discard,start);
    if (addressed_op) {
        for (int shift=16; good && shift>=0; shift-=8)
            good=spi_byte((uint8_t)(addr>>shift),&discard,start);
    }
    for (size_t i=0; good && i<n; ++i)
        good=spi_byte(out ? out[i] : 0xffu, in ? &in[i] : &discard,start);
    while (good && (SPI_SR&BIT(7))) if (elapsed(board_now(),start)>=8) good=false;
    GPIO_BSRR(PA)=BIT(4);
    if (!good) {
        SPI_CR1=0;
        (void)SPI_DR;
        (void)SPI_SR;
        SPI_CR1=BIT(9)|BIT(8)|BIT(6)|BIT(3)|BIT(2);
    }
    return good;
}
