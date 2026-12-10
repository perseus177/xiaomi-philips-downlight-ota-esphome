#ifndef HOST_ROM_H
#define HOST_ROM_H
/* Emulation of the ESP8266 ROM flash functions + NOR flash semantics for testing the copier on a PC */
#include <stdio.h>
#include <string.h>
#include <setjmp.h>
#define FLASH_SIZE 0x200000u
extern unsigned char flash[FLASH_SIZE];
extern jmp_buf reset_jmp;
extern long ops_left;          /* <0 = no power loss; otherwise "power fails" after ops_left flash operations */
extern int fail_write_sector;  /* sector whose write fails fail_write_times times */
extern int fail_write_times;
static volatile unsigned int fake_regs[0x1000];
#define REG(a) (fake_regs[((a) >> 2) & 0xfff])

static void power_tick(void) { if (ops_left >= 0 && ops_left-- == 0) longjmp(reset_jmp, 2); }
static void __attribute__((noreturn)) host_reset(void) { longjmp(reset_jmp, 1); }

static int SPIRead(uint32_t a, uint32_t *d, uint32_t n)
{
    if (a + n > FLASH_SIZE || (n & 3) || ((uintptr_t)d & 3)) return 1;
    memcpy(d, flash + a, n); return 0;
}
static int SPIWrite(uint32_t a, const uint32_t *s, uint32_t n)
{
    if (a + n > FLASH_SIZE || (n & 3)) return 1;
    power_tick();
    const unsigned char *p = (const unsigned char *)s;
    if ((int)(a / 4096) == fail_write_sector && fail_write_times > 0) { fail_write_times--; n /= 2; }
    for (uint32_t i = 0; i < n; i++) flash[a + i] &= p[i];      /* NOR: a write can only clear bits */
    return 0;
}
static int SPIEraseSector(uint32_t sec)
{
    if (sec * 4096 >= FLASH_SIZE) return 1;
    power_tick();
    memset(flash + sec * 4096, 0xFF, 4096); return 0;
}
#define ets_printf printf
static void ets_wdt_disable(void) {}
static void ets_delay_us(uint32_t us) { (void)us; }
#endif
