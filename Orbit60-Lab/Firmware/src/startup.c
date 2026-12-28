#include <stdint.h>
#include <stddef.h>

extern uint32_t _estack, _sdata, _edata, _sidata, _sbss, _ebss;
extern int main(void);
extern void SysTick_Handler(void);
extern void EXTI1_IRQHandler(void);
extern void USART1_IRQHandler(void);

__attribute__((noreturn)) static void unexpected(void) {
    *(volatile uint32_t *)0x40010c10u = 1u << 16;  /* mute PB0 if clocked */
    *(volatile uint32_t *)0xe000ed0cu = 0x05fa0004u;
    __asm volatile ("dsb");
    for (;;) __asm volatile ("wfi");
}

__attribute__((noreturn)) void Reset_Handler(void) {
    *(volatile uint32_t *)0xe000ed08u = 0x08000000u;
    uint32_t *from = &_sidata;
    for (uint32_t *p = &_sdata; p < &_edata;) *p++ = *from++;
    for (uint32_t *p = &_sbss; p < &_ebss;) *p++ = 0;
    (void)main();
    unexpected();
}

__attribute__((section(".isr_vector"), used, aligned(256)))
const uintptr_t vectors[64] = {
    [0] = (uintptr_t)&_estack,
    [1] = (uintptr_t)Reset_Handler,
    [2 ... 6] = (uintptr_t)unexpected,
    [11 ... 12] = (uintptr_t)unexpected,
    [14] = (uintptr_t)unexpected,
    [15] = (uintptr_t)SysTick_Handler,
    [16 ... 22] = (uintptr_t)unexpected,
    [23] = (uintptr_t)EXTI1_IRQHandler,
    [24 ... 52] = (uintptr_t)unexpected,
    [53] = (uintptr_t)USART1_IRQHandler,
    [54 ... 63] = (uintptr_t)unexpected
};

/* Freestanding compiler-generated structure copies and zeros. Volatile byte
   accesses keep these short fallback loops independent of the C library. */
void *memset(void *dst, int value, size_t n) {
    volatile uint8_t *d = dst;
    while (n--) *d++ = (uint8_t)value;
    return dst;
}

void *memcpy(void *dst, const void *src, size_t n) {
    volatile uint8_t *d = dst;
    const uint8_t *s = src;
    while (n--) *d++ = *s++;
    return dst;
}

void __aeabi_memclr(void *d, size_t n) { (void)memset(d, 0, n); }
void __aeabi_memclr4(void *d, size_t n) { (void)memset(d, 0, n); }
void __aeabi_memclr8(void *d, size_t n) { (void)memset(d, 0, n); }
void __aeabi_memcpy(void *d, const void *s, size_t n) { (void)memcpy(d, s, n); }
void __aeabi_memcpy4(void *d, const void *s, size_t n) { (void)memcpy(d, s, n); }
void __aeabi_memcpy8(void *d, const void *s, size_t n) { (void)memcpy(d, s, n); }
