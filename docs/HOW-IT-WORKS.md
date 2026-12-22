# How it works — reverse-engineering notes

Target: **Xiaomi Philips Zhirui downlight** `philips.light.downlight`, ESP-WROOM-02 (ESP8266 + Winbond W25Q32,
4 MB physical). Stock firmware `1.3.0_0021` on the Espressif **ESP8266 RTOS SDK**, bootloader `boot_v1.6.1`.

All RAM/flash addresses were read live over WiFi with the stock `get_mem` command (see below), and cross-checked
against the public firmware image and the ROM. Addresses are specific to this firmware build; `zhirui.py precheck`
refuses to continue if the unit does not match.

## 1. The `get_mem` diagnostic (how everything was read)

The stock miIO command table lives in DRAM at `0x3ffe8abc`, stored as `[handler, name]` pairs (not `[name, handler]`
— an easy off-by-one when reversing). Relevant entries:

- `get_rst_info` = `0x40229d54` — returns the ROM `rst_info` (reset reason) from RTC memory.
- `get_mem` = `0x4022a828` — reads memory. Parameters: `["open sesame", <addr>, <len>]` where **`<addr>` is an
  unquoted hex primitive** (jsmn primitive type), e.g. `["open sesame", 3ffefde8, 4]`. That is not valid JSON, so
  `zhirui.py` post-processes `json.dumps` to strip the quotes.
  - **`<len>` must be ≤ 4.** The handler allocates `len + 32` on the heap and a larger length overflows it.
  - Allowed regions: DRAM, IRAM, and a flash window `0x40201010 + 0xe0000` (the irom cache).

The device drops a miIO message id it has recently seen from the same client, so the tool keeps one persistent
connection and starts at a random id.

Stock scene table (`0x40209b18`), used when replacing `light_set_scene` with `light.turn_on` in Home Assistant:
1 = 100 % / 5700 K, 2 = 80 % / 4000 K, 3 = 50 % / 3000 K, 4 = 10 % / 3000 K.

## 2. Flash layout and why stock OTA can't switch slots

The header at flash `0x0` (written by `boot_v1.6.1`) encodes **flash map 3 = 2 MB, 512 KB + 512 KB**:

- user1 app at `0x1000`
- user2 app at **`0x81000`**
- system params at `0x1fb000` (RF cal), `0x1fc000` (`esp_init_data`), `0x1fd000`/`0x1fe000` (boot config),
  `0x1ff000` (boot-config selector)

But the stock OTA writer hardcodes the destination sector `S[20] = 0x101000` (it was built for a 1024+1024 layout).
So an OTA image lands at `0x101000`, the bootloader looks for user2 at `0x81000`, finds nothing valid, and boots the
old image. **Official OTA can physically never switch the slot on these units** — which is also why it is safe to
abuse: the device happily downloads and writes, then rejects the result.

The OTA verify is `~CRC32` over `[S40, len-4)` compared against the last 4 bytes of the file. On failure it erases the
first sector of the OTA target (`0x101000`), retries 3×, and does **not** reboot. There is **no upper bound** on how
much it writes — the file is streamed to flash sequentially starting at `0x101000`.

### Newer `1.3.9_0024` units (`1024+1024` flash map)

Later production units (observed on a `44:23:7C` unit with `fw_ver 1.3.9_0024`) still run the same ESP8266 /
`wifi_fw_ver 1.5.0-dev(7efd021)` SDK, `boot_v1.6.1`, Winbond W25Q32 (`ef4016`), and `sdk chip_size 0x200000` (so
system params still live at `0x1fb000`–`0x1ff000`). On `1.3.9_0024`, `get_mem` remains in the command table (returning
`-30000` rather than `-10000`) but rejects `"open sesame"`. However, these units have a working 2 MB `1024+1024` slot
map: pushing the official `1.3.0_0021` image once installs it to `user2` (`0x101000`) and boots it (re-enabling
`get_mem`), and pushing `1.3.0_0021` a second time installs it to `user1` (`0x1000`) and switches back to `user1` —
leaving the unit in the exact `READY` state expected by `ovf2.py`.

## 3. The boot config and "enhance boot"

The SDK keeps a boot-control struct in RAM at `0x3ffefde8` (0x48c bytes), mirrored to flash sectors `0x1fd000`
and `0x1fe000`; the selector at `0x1ff000` is
`{flag, 0x55aa55aa, count, len0, len1, ck0, ck1, 0xaa55aa55}`. The config checksum is an XOR of the 0x48c bytes
seeded with `0xEF`.

Byte 0 and byte 1 of the struct drive the bootloader:

- **byte0 & 7**: slot select — `1`/`4` → user1, `0`/`5` → user2.
- **byte1 low 5 bits**: boot version (must be `6` here).
- **byte1 bit7 = 0 → enhance boot**: instead of a normal slot, the bootloader jumps to a 24-bit little-endian
  address taken from bytes **2–4** (when byte0 bit2 = 0) or bytes **5–7** (when byte0 bit2 = 1).

So a boot config with bit7 cleared and the address bytes set to `00 20 10` makes the next boot jump straight to
flash `0x102000`. The payload builder (`ovf2.py`) writes the address into **both** byte pairs so the jump happens
regardless of bit2 (a host test caught that one pair is not enough).

## 4. The overflow payload

One OTA download, laid out from `0x101000` upward (`ovf2.py`):

| flash | contents |
|---|---|
| `0x102000` | the copier (IRAM image, `copier-0x00000.bin`) |
| `0x110000` | the ESPHome image |
| `0x1fb000` | left `0xFF` (RF cal — the SDK recalibrates) |
| `0x1fc000` | `esp_init_data_default_v05.bin` |
| `0x1fd000`/`0x1fe000` | the dumped struct, modified: enhance boot → `0x102000`, checksum fixed |
| `0x1ff000` | selector |
| end | a **deliberately wrong** 4-byte trailer |

The wrong trailer makes OTA verify fail, so the stock SDK never performs its own slot switch (which would overwrite
our boot config). Verify also erases sector `0x101000`, which is only padding here. The struct is the lamp's **own**
struct, read first with `dumpstruct`, so its WiFi credentials and calibration survive.

After the download, the lamp must be **power-cycled with the wall switch** — a software reboot would let the SDK
rewrite the boot config.

## 5. The copier

`copier.c` is freestanding, position-dependent at `0x102000` (see `copier.ld`), uses only ROM functions and runs
from IRAM. On the first boot after the power cut, `boot_v1.6.1` enhance-boots into it. It:

1. disables interrupts and the watchdog (`ets_wdt_disable` `0x400030f0`);
2. CRC32-checks the ESPHome image at `0x110000` and the `E9` magics at offset 0 and 0x1000. On mismatch it restores
   byte1 bit7 (normal boot), fixes the checksum and reboots → the stock firmware comes back, lamp unharmed;
3. copies the ESPHome image to `0x0` **from the end backwards, sector 0 last**, each sector verified by read-back.
   `SPIRead 0x40004b1c`, `SPIWrite 0x40004a4c`, `SPIEraseSector 0x40004a00`. A power loss before sector 0 is written
   is safe: the stock `boot.bin` at sector 0 is still intact and re-runs the copier, which resumes;
4. erases `0x1fd000`–`0x1ff000` (old RTOS boot config) so the new SDK ignores it, then reboots via the HW watchdog
   (`0x60000904 = 0`; `0x60000900 |= 0x38`; `(&~6)|4`; `|= 1`).

The only unrecoverable window is the erase→write of **sector 0** at the very end (~50 ms). `copier/build.sh` proves,
in a PC emulator (`host_rom.h` + `test_host.c`), that a power loss after every other flash operation recovers, and
that a bad CRC falls back to stock.

## 6. ESPHome: cold/warm white driver

The LED board is two white channels: **GPIO12 = cold white, GPIO15 = warm white** → ESPHome `cwww` platform with
`constant_brightness` and `gamma_correct: 0`. Measured side by side against a stock lamp it matches at 100 % / 4700 K.

> The syssi `xiaomi_light` external component (GPIO15 = brightness, GPIO12 = CCT ratio) is correct for the Philips
> **bulb**, but on this **downlight** it keeps the warm LEDs fully on, so the lamp reads much warmer than stock at
> the same colour temperature. Use `cwww` for the downlight.

ESPHome takes the chip's factory MAC from eFuse (`5c:cf:7f:…`, an Espressif OUI), not the MAC Xiaomi used — so the
lamp appears under a new MAC after flashing (the last three bytes matched the Xiaomi MAC on every unit here).
