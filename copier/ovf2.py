# Builds the OTA "overflow" payload: copier at flash 0x102000 + ESPHome image at 0x110000 + boot config
# (enhance boot -> 0x102000) written into the system-param sectors 0x1fd000-0x1ff000.
# The device writes the downloaded file sequentially from 0x101000 with no upper bound.
#   python3 ovf2.py struct.bin copier-0x00000.bin firmware.bin esp_init_data_default_v05.bin payload.bin
# struct.bin = the device's own 0x48c-byte RAM struct (zhirui.py dumpstruct) - keeps its WiFi settings.
import struct, sys, zlib, hashlib
st_p, cop_p, esp_p, init_p, out_p = sys.argv[1:6]
st = bytearray(open(st_p, "rb").read()); cop = open(cop_p, "rb").read()
esp = open(esp_p, "rb").read(); init = open(init_p, "rb").read()
assert len(st) == 0x48c and (st[1] & 0x1f) == 6, st[:8].hex()
assert len(init) == 128 and init[0] == 5
assert cop[0] == 0xE9 and esp[0] == 0xE9 and esp[0x1000] == 0xE9
BASE, COP, ESP = 0x101000, 0x102000, 0x110000
off = lambda a: a - BASE
assert COP + len(cop) <= ESP and ESP + len(esp) <= 0x1fb000 and len(esp) <= 0x101000
f = bytearray(b"\xff" * off(0x1ff000))
f[off(COP):off(COP) + len(cop)] = cop
f[off(ESP):off(ESP) + len(esp)] = esp
f[off(0x1fc000):off(0x1fc000) + 128] = init                 # 0x1fb000 RF cal stays FF (SDK recalibrates)
st[1] &= 0x7f                                               # enhance boot
st[2:5] = bytes([0x00, 0x20, 0x10])                         # 0x102000 (LE), used when byte0 bit2 = 0
st[5:8] = bytes([0x00, 0x20, 0x10])                         # 0x102000 (LE), used when byte0 bit2 = 1
ck = 0xEF
for x in st: ck ^= x
for sec in (0x1fd000, 0x1fe000):
    f[off(sec):off(sec) + len(st)] = st
sel = bytes([1, 0xff, 0xff, 0xff]) + struct.pack("<IIIIIII", 0x55aa55aa, 12, len(st), len(st), ck, ck, 0xaa55aa55)
f += sel + b"\xff" * (0x100 - len(sel) - 4)
w2 = (~zlib.crc32(bytes(f), 0xffffffff)) & 0xffffffff
f += struct.pack("<I", w2 ^ 0x5a5a5a5a)                     # DELIBERATELY wrong trailer: verify fails, no SDK slot switch (it would overwrite our config)
open(out_p, "wb").write(f)
print("payload", len(f), hex(len(f)), "md5", hashlib.md5(f).hexdigest(),
      "config", bytes(st[:8]).hex(), "esphome crc", hex(zlib.crc32(esp)))
