/* Host test of the copier: loads a 2 MB "flash" image (built by mkflash.py), simulates the decision of the
 * stock boot.bin and power losses / write failures.
 * Usage: test_host flash.bin esphome.bin orig_sector0.bin genuine_user1.bin scenario [param]
 * scenario: normal | crcbad | powerloss <op#> | writefail <sector>
 */
#include <stdint.h>
#include <stdlib.h>
#include "host_rom.h"
unsigned char flash[FLASH_SIZE];
jmp_buf reset_jmp;
long ops_left = -1;
int fail_write_sector = -1, fail_write_times = 0;

#include "copier.c"

static unsigned char *load(const char *p, long *n)
{
    FILE *f = fopen(p, "rb"); if (!f) { perror(p); exit(2); }
    fseek(f, 0, SEEK_END); *n = ftell(f); fseek(f, 0, SEEK_SET);
    unsigned char *b = malloc(*n); if (fread(b, 1, *n, f) != (size_t)*n) exit(2); fclose(f); return b;
}

/* what boot_v1.6.1 does at power-on: 0 = runs the copier (enhance 0x102000), 1 = normal user1 (stock), 2 = ESPHome eboot */
static int boot_decision(const unsigned char *orig0)
{
    if (memcmp(flash, orig0, 4096) != 0) return (flash[0] == 0xE9) ? 2 : 3;   /* sector 0 is no longer the stock boot.bin */
    unsigned sel = flash[0x1ff000];
    const unsigned char *c = flash + (sel ? 0x1fe000 : 0x1fd000);
    if ((c[1] & 0x1f) != 6 || (c[0] & 3) == 3) return 1;                     /* default-rewrite -> user1 */
    if ((c[1] & 0x60) == 0x20) return 9;                                     /* test mode */
    if (!(c[1] & 0x80)) {
        unsigned a = (c[0] & 4) ? (c[5] | c[6] << 8 | c[7] << 16) : (c[2] | c[3] << 8 | c[4] << 16);
        return a == 0x102000 ? 0 : 8;
    }
    if ((c[0] & 7) == 1 || (c[0] & 7) == 4) return 1;                       /* user1 */
    return flash[0x81000] == 0xE9 ? 7 : 1;                                  /* user2 @0x81000 empty -> bootloader falls back to stock user1 */
}

static int cfg_checksum_ok(void)
{
    unsigned sel = flash[0x1ff000];
    const unsigned char *c = flash + (sel ? 0x1fe000 : 0x1fd000);
    unsigned char ck = 0xEF; for (int i = 0; i < 0x48c; i++) ck ^= c[i];
    return flash[0x1ff000 + (sel ? 24 : 20)] == ck;
}

int main(int argc, char **argv)
{
    long nf, ne, no, ng;
    unsigned char *f0 = load(argv[1], &nf), *esp = load(argv[2], &ne), *orig0 = load(argv[3], &no), *gen = load(argv[4], &ng);
    const char *sc = argv[5];
    long param = argc > 6 ? atol(argv[6]) : 0;
    memcpy(flash, f0, FLASH_SIZE);
    if (!strcmp(sc, "crcbad")) flash[0x110000 + 0x2345] ^= 0x01;
    if (!strcmp(sc, "powerloss")) ops_left = param;
    if (!strcmp(sc, "writefail")) { fail_write_sector = (int)param; fail_write_times = 3; }

    int boots = 0, rc;
    for (;;) {
        int d = boot_decision(orig0);
        if (d != 0) { printf("BOOT #%d -> decision %d\n", boots, d); rc = d; break; }
        if (++boots > 20) { printf("TOO MANY BOOTS\n"); return 3; }
        int r = setjmp(reset_jmp);
        if (r == 0) copier_main();
        printf("  boot #%d: copier ended with %s\n", boots, r == 1 ? "a reset" : "a POWER LOSS");
        ops_left = -1;    /* the next run after a power loss runs without one */
    }
    if (rc == 2) {
        int ok = memcmp(flash, esp, ne) == 0;
        int erased = 1; for (unsigned a = 0x1fd000; a < 0x200000; a++) if (flash[a] != 0xFF) erased = 0;
        printf("RESULT: ESPHome %s, cfg 0x1fd-0x1ff erased: %s, copier at 0x102000 %s\n", ok ? "MATCHES" : "DIFFERS",
               erased ? "yes" : "no", flash[0x102000] == 0xE9 ? "still there" : "gone");
        return ok && erased ? 0 : 1;
    }
    if (rc == 1) {
        int gok = memcmp(flash + 0x1000, gen, ng) == 0;
        printf("RESULT: normal boot user1, stock image %s, cfg checksum %s\n", gok ? "UNTOUCHED" : "DAMAGED",
               cfg_checksum_ok() ? "OK" : "BAD");
        return gok && cfg_checksum_ok() ? 10 : 11;
    }
    return 4;
}
