#!/bin/bash
# Builds the copier for ONE specific ESPHome image (its length and CRC32 are compiled in) and runs the host
# tests: normal copy, bad CRC, write failures and a power loss after EVERY single flash operation.
#
#   XTENSA=/path/to/xtensa-lx106-elf/bin ESPTOOL=esptool \
#   INIT_DATA=/path/to/ESP8266_NONOS_SDK/bin/esp_init_data_default_v05.bin \
#   TEST_DUMP=flash_dump_2MB.bin TEST_APP=stock_app.bin \
#   ./build.sh /path/to/esphome/firmware.bin
#
# TEST_DUMP: any 2 MB flash dump of a Zhirui lamp with the stock boot.bin 1.6.x at 0x0 (a public one is attached
#            to arendst/Tasmota issue #3055, "flash_contents2.bin.gz"); only sector 0 and 0x1fe000 are used.
# TEST_APP:  the stock application image (e.g. 1.3.0_0021 from dgiese/dustcloud-documentation), only used to
#            check that an aborted run leaves it untouched.
# Output: copier-0x00000.bin -> goes into the payload at 0x102000 (see ovf2.py).
set -euo pipefail
ESP=$(readlink -f "$1"); cd "$(dirname "$0")"
: "${XTENSA:?set XTENSA to the xtensa-lx106-elf/bin directory}" "${ESPTOOL:=esptool}"
: "${INIT_DATA:?set INIT_DATA}" "${TEST_DUMP:?set TEST_DUMP}" "${TEST_APP:?set TEST_APP}"
export PATH=$XTENSA:$PATH
LEN=$(stat -c %s "$ESP"); CRC=$(python3 -c "import zlib,sys;print(hex(zlib.crc32(open(sys.argv[1],'rb').read())))" "$ESP")
echo "ESPHome image $ESP len=$LEN crc=$CRC"
[ "$(head -c1 "$ESP" | xxd -p)" = "e9" ] || { echo "ESPHome image does not start with E9"; exit 1; }
[ "$LEN" -le $((0xEB000)) ] || { echo "ESPHome image too large for the 0x110000-0x1fb000 window"; exit 1; }
DEF="-DSRC_ADDR=0x110000u -DSRC_LEN=${LEN}u -DSRC_CRC=${CRC}u"
xtensa-lx106-elf-gcc -Os -std=gnu11 -Wall -Wextra -mlongcalls -mtext-section-literals -ffreestanding -fno-builtin \
  -nostdlib $DEF -T copier.ld -Wl,--gc-sections -o copier.elf copier.c
$ESPTOOL --chip esp8266 elf2image --version 1 -o copier- copier.elf >/dev/null
$ESPTOOL image-info copier-0x00000.bin | grep -E "Entry|Checksum"
gcc -O1 -std=gnu11 -DHOST_TEST $DEF -o test_host test_host.c
# test structs: the boot config of the dump (byte0 bit2 = 1) and a variant with bit2 = 0 (state after a fallback)
python3 -c "import sys; d=open(sys.argv[1],'rb').read(); s=d[0x1fe000:0x1fe000+0x48c]; open('st_a.bin','wb').write(s); b=bytearray(s); b[0]&=~4; open('st_b.bin','wb').write(b)" "$TEST_DUMP"
fail=0
for V in a b; do
  python3 ovf2.py st_$V.bin copier-0x00000.bin "$ESP" "$INIT_DATA" pay_$V.bin >/dev/null
  python3 mkflash.py "$TEST_DUMP" "$TEST_APP" pay_$V.bin fl_$V.bin orig0.bin >/dev/null
  for SC in normal "writefail 50" "writefail 0"; do
    ./test_host fl_$V.bin "$ESP" orig0.bin "$TEST_APP" $SC >/dev/null || { echo "TEST $V '$SC' FAILED"; fail=1; }
  done
  rc=0; ./test_host fl_$V.bin "$ESP" orig0.bin "$TEST_APP" crcbad >/dev/null || rc=$?
  [ $rc -eq 10 ] || { echo "TEST $V crcbad FAILED (rc=$rc, expected 10 = back to stock)"; fail=1; }
  ok=0; bad=""
  for K in $(seq 0 300); do
    if ./test_host fl_$V.bin "$ESP" orig0.bin "$TEST_APP" powerloss $K >/dev/null; then ok=$((ok+1)); else bad="$bad $K"; fi
  done
  echo "variant $V: power loss after op# 0..300 OK $ok/301, failures:$bad"
  echo "   (expected failures: the erase->write window of sector 0, and the final erase of 0x1fd-0x1ff where ESPHome still boots)"
done
[ $fail -eq 0 ] && echo "HOST TESTS OK -> copier-0x00000.bin ready" || { echo "!!! TESTS FAILED"; exit 1; }
