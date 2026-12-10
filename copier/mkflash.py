# Builds a simulated 2 MB flash of a downlight AFTER the payload was sent (sector 0x101000 erased by the
# failed trailer check). Used by build.sh / test_host.c.
#   python3 mkflash.py <2MB dump with a stock boot.bin at 0x0> <stock app image> payload.bin out_flash.bin out_orig0.bin
import sys
dump, gen, pay, outf, out0 = sys.argv[1:6]
d = open(dump, "rb").read(); g = open(gen, "rb").read(); p = open(pay, "rb").read()
fl = bytearray(b"\xff" * 0x200000)
fl[0:0x1000] = d[0:0x1000]                      # stock boot.bin (v1.6.1)
fl[0x1000:0x1000 + len(g)] = g                  # stock firmware in user1
fl[0x101000:0x101000 + len(p)] = p              # payload
fl[0x101000:0x102000] = b"\xff" * 0x1000        # trailer check failed -> FW erases the first sector of the OTA target
open(outf, "wb").write(fl); open(out0, "wb").write(d[0:0x1000])
print("flash ok")
