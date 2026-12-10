/*
 * Copier for the Xiaomi Philips Zhirui downlight (ESP8266, boot_v1.6 "enhance boot").
 * Runs ONLY from IRAM, no SDK, only ROM functions. Started by the stock bootloader from flash 0x102000.
 *
 * 1. disables interrupts and the watchdog
 * 2. verifies the CRC32 of the source (ESPHome image at SRC_ADDR, SRC_LEN bytes) + magic E9 at 0 and 0x1000
 *    -> mismatch: puts the boot config back to normal mode (byte1 bit7) and reboots => stock FW boots again
 * 3. copies sectors FROM THE END, sector 0 (bootloader) LAST; every sector is verified by read-back
 *    (power loss before sector 0 => the stock boot.bin starts the copier again => it resumes)
 * 4. erases the old SDK params 0x1fd000-0x1ff000 and reboots through the HW watchdog (like boot.bin does)
 */
#include <stdint.h>

#ifndef SRC_ADDR
#error SRC_ADDR
#endif
#define DST_ADDR   0x000000u
#define SECTOR     4096u
#define CFG_SEL    0x1ff000u
#define CFG_LEN    0x48cu

#ifdef HOST_TEST
#include "host_rom.h"
#else
#define SPIRead        ((int (*)(uint32_t, uint32_t *, uint32_t))0x40004b1c)
#define SPIWrite       ((int (*)(uint32_t, const uint32_t *, uint32_t))0x40004a4c)
#define SPIEraseSector ((int (*)(uint32_t))0x40004a00)
#define ets_printf     ((int (*)(const char *, ...))0x400024cc)
#define ets_wdt_disable ((void (*)(void))0x400030f0)
#define ets_delay_us   ((void (*)(uint32_t))0x40002ecc)

#define REG(a) (*(volatile uint32_t *)(a))
#endif

static uint32_t buf[SECTOR / 4];
static uint32_t chk[SECTOR / 4];

static uint32_t crc_update(uint32_t crc, const uint8_t *p, uint32_t n)
{
    while (n--) {
        crc ^= *p++;
        for (int k = 0; k < 8; k++)
            crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
    }
    return crc;
}

static void __attribute__((noreturn)) wdt_reset(void)
{
#ifdef HOST_TEST
    host_reset();
#endif
    REG(0x60000904) = 0;
    REG(0x60000900) |= 0x38;
    REG(0x60000900) = (REG(0x60000900) & ~6u) | 4u;
    REG(0x60000900) |= 1;
    for (;;)
        ets_delay_us(20000);
}

static int read_sector_src(uint32_t idx)   /* source sector, the last one padded with 0xFF */
{
    uint32_t off = idx * SECTOR;
    uint32_t n = SRC_LEN - off;
    if (n > SECTOR) n = SECTOR;
    for (uint32_t i = 0; i < SECTOR / 4; i++) buf[i] = 0xFFFFFFFFu;
    return SPIRead(SRC_ADDR + off, buf, (n + 3u) & ~3u);
}

static int same(void)
{
    for (uint32_t i = 0; i < SECTOR / 4; i++)
        if (buf[i] != chk[i]) return 0;
    return 1;
}

/* put the boot config back to normal mode (byte1 bit7 = 1) in the active copy and fix the checksum in the selector */
static void __attribute__((noreturn)) abort_to_genuine(const char *why)
{
    ets_printf("COPIER ABORT: %s -> normal boot\n", why);
    SPIRead(CFG_SEL, chk, SECTOR);
    uint8_t *sel = (uint8_t *)chk;
    uint32_t cfg = (sel[0] != 0) ? 0x1fe000u : 0x1fd000u;
    SPIRead(cfg, buf, SECTOR);
    uint8_t *c = (uint8_t *)buf;
    c[1] |= 0x80;
    uint8_t ck = 0xEF;
    for (uint32_t i = 0; i < CFG_LEN; i++) ck ^= c[i];
    SPIEraseSector(cfg / SECTOR);
    SPIWrite(cfg, buf, SECTOR);
    chk[(sel[0] != 0) ? 6 : 5] = ck;          /* selector: [5]=ck0 @20, [6]=ck1 @24 */
    SPIEraseSector(CFG_SEL / SECTOR);
    SPIWrite(CFG_SEL, chk, SECTOR);
    wdt_reset();
}

void __attribute__((noreturn)) copier_main(void)
{
#ifndef HOST_TEST
    uint32_t ps;
    __asm__ volatile("rsil %0, 15" : "=a"(ps));
    (void)ps;
#endif
    ets_wdt_disable();
    ets_printf("\nCOPIER v1 src=%x len=%x\n", SRC_ADDR, SRC_LEN);

    const uint32_t nsec = (SRC_LEN + SECTOR - 1) / SECTOR;

    /* 1) CRC32 of the source */
    uint32_t crc = 0xFFFFFFFFu;
    for (uint32_t s = 0; s < nsec; s++) {
        if (read_sector_src(s) != 0) abort_to_genuine("read");
        uint32_t off = s * SECTOR, n = SRC_LEN - off;
        if (n > SECTOR) n = SECTOR;
        crc = crc_update(crc, (const uint8_t *)buf, n);
    }
    crc = ~crc;
    ets_printf("CRC %x (expected %x)\n", crc, SRC_CRC);
    if (crc != SRC_CRC) abort_to_genuine("crc");

    read_sector_src(0);
    if ((buf[0] & 0xFF) != 0xE9) abort_to_genuine("magic0");
    read_sector_src(1);
    if ((buf[0] & 0xFF) != 0xE9) abort_to_genuine("magic1");

    /* 2) copy from the end, sector 0 last */
    for (int32_t s = (int32_t)nsec - 1; s >= 0; s--) {
        uint32_t dst = DST_ADDR + (uint32_t)s * SECTOR;
        read_sector_src((uint32_t)s);
        SPIRead(dst, chk, SECTOR);
        if (same()) continue;                       /* already copied (resume after power loss) */
        int ok = 0;
        for (int tries = 0; tries < 8 && !ok; tries++) {
            SPIEraseSector(dst / SECTOR);
            SPIWrite(dst, buf, SECTOR);
            SPIRead(dst, chk, SECTOR);
            ok = same();
        }
        if (!ok) {
            /* user1 may already be partly overwritten -> do NOT go back to stock; reboot => the stock
               boot.bin (sector 0 still untouched if s>0) starts the copier again and it resumes */
            ets_printf("COPIER: writing sector %x failed, rebooting to retry\n", dst);
            wdt_reset();
        }
    }
    ets_printf("COPIER: copy done\n");

    /* 3) erase the old SDK params (RTOS 1.5 struct) so the new SDK does not interpret them */
    SPIEraseSector(0x1fd);
    SPIEraseSector(0x1fe);
    SPIEraseSector(0x1ff);
    ets_printf("COPIER: rebooting into ESPHome\n");
    wdt_reset();
}
