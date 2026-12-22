# Xiaomi Philips Zhirui downlight → ESPHome over the air (no disassembly)

Flash **ESPHome** onto a **Xiaomi Philips Zhirui downlight** (`philips.light.downlight`, ESP8266 / ESP-WROOM-02,
stock firmware `1.3.0_0021`) **over WiFi**, without opening the lamp and without UART.

> **Who wrote this:** the repository is published by [@perseus177](https://github.com/perseus177), who owns the
> lamps and verified every step on real hardware. The reverse engineering, the tools, this text and the measurements
> were made with **Claude Code (Anthropic's AI agent)** acting on the owner's behalf. See [NOTICE](NOTICE).

**Status:** done on 3 lamps here, and on 11 more by a contributor (December 2026). The result is byte-identical to
flashing over a serial cable. Until now the community considered these lamps UART-only (see Tasmota issue #3055 and the
Home Assistant thread below).

**Questions / discussion:** the Home Assistant Community thread
[*Flash Esphome on Phillips Downlight Zhirui*](https://community.home-assistant.io/t/flash-esphome-on-phillips-downlight-zhirui/547928)
is where these lamps are discussed (until now via teardown + UART).

## Why the stock OTA never worked on these lamps

Short version (details and addresses in [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md)):

- The stock firmware's OTA writes the new image **always to flash 0x101000** (it assumes a 1024+1024 layout).
- The bootloader (`boot_v1.6.1`) takes the flash map from the header at 0x0, which on these units is
  **2 MB / 512+512** → it looks for the second slot at **0x81000**. After an OTA switch it finds nothing there, falls
  back and boots the old image. Official OTA could never switch slots on these lamps.
- But the OTA writer has **no upper bound**: a longer file keeps being written sequentially past the slot. At
  0x1fd000–0x1ff000 live the bootloader's boot config sectors. The bootloader has an **"enhance boot"** mode that
  jumps to an address stored in that config.
- So one OTA download can write: a tiny **copier** at 0x102000, the **ESPHome image** at 0x110000 and a **boot config**
  that says "enhance boot → 0x102000". On the next power-on the copier copies ESPHome to 0x0 and reboots into it.
- A hidden diagnostic command `get_mem` (password `open sesame`) lets you read RAM over WiFi, which is how this was
  found and how each lamp is checked before flashing.

## ⚠️ Risks — read first

- **A power loss in a ~50 ms window** (between erasing and rewriting flash sector 0 at the very end of the copy) leaves
  the lamp unbootable → UART needed. A power loss at any other moment is harmless: the copier resumes on next boot.
  This was tested in an emulator after every single flash operation (see `copier/build.sh`).
- **One-way:** afterwards the lamp no longer runs the Xiaomi firmware (no Mi Home, no cloud).
- Only for **your own** devices. No warranty (MIT license). Verified only on `philips.light.downlight` with
  stock `1.3.0_0021`, boot `1.6.1`, Winbond W25Q32 — `zhirui.py precheck` refuses anything else.
- After the payload is sent, **reboot the lamp only by cutting power** (wall switch), never by software — the stock SDK
  would overwrite the boot config.

## What you need

- A Linux box with Python 3, [ESPHome](https://esphome.io), the `xtensa-lx106-elf` GCC toolchain (e.g. Espressif
  esp-2020r3), `esptool`, and `python-miio` + `micloud` + `requests` (pip).
- `esp_init_data_default_v05.bin` from the Espressif ESP8266_NONOS_SDK (`bin/`).
- For the host tests: a public 2 MB Zhirui flash dump (attachment `flash_contents2.bin.gz` in arendst/Tasmota#3055)
  and the stock app image (dgiese/dustcloud-documentation, `philips.light.downlight/firmware/1.3.0_0021`).
  These binaries are **not** included here (they are third-party proprietary firmware). The stock image is
  pinned to a permalink so it stays retrievable even if upstream moves files:
  [`fdbb4a0b…_upd_philips.light.downlight.bin`](https://github.com/dgiese/dustcloud-documentation/blob/4cac50162ba039b87178c58d7412250b1317aff4/philips.light.downlight/firmware/1.3.0_0021/fdbb4a0b68b2d340c9d7615984f0a09b_upd_philips.light.downlight.bin)
  — 388968 bytes, MD5 `fdbb4a0b68b2d340c9d7615984f0a09b` (the MD5 is the filename, so any mirror or Wayback copy
  is self-verifying).
- The lamp's **miIO token** (e.g. from Home Assistant's `xiaomi_miio` integration) and its **Mi cloud device id (did)**.
- The Mi Home account that owns the lamp (QR login, no password typed anywhere).
- Control over your DHCP server (to give the lamp a different DNS server for a while).
- A web server / reverse proxy on port 80 reachable from the lamp.

## Procedure (per lamp)

`<LAMP_IP>` = lamp IP, `<DID>` = cloud device id, `<SERVER_IP>` = the host running `otadns.py` / `otalog.py`.

1. **Precheck (read-only):** `python3 tools/zhirui.py precheck --host <LAMP_IP> --token <TOKEN>`
   → must print `READY`. (`info` shows uptime, version and the light state — note the light state.)
2. **Build ESPHome:** copy `esphome/philips-downlight.yaml`, set the name, create `secrets.yaml`
   (see `secrets.yaml.example`), `esphome compile your.yaml` → `firmware.bin`.
3. **Build + test the copier:** `XTENSA=… INIT_DATA=… TEST_DUMP=… TEST_APP=… copier/build.sh firmware.bin`
   → must end with `HOST TESTS OK`.
4. **Dump the lamp's config struct (read-only):** `zhirui.py dumpstruct --host <LAMP_IP> --token <TOKEN> --out struct.bin`
   (contains your WiFi credentials — keep it private, delete it afterwards).
5. **Build the payload:** `python3 copier/ovf2.py struct.bin copier/copier-0x00000.bin firmware.bin esp_init_data_default_v05.bin payload.bin`
   (it prints the new config bytes, e.g. `fc66002010002010` = enhance boot → 0x102000).
6. **Serve it as the Xiaomi CDN:** run `sudo python3 tools/otadns.py --ip <SERVER_IP>` and
   `python3 tools/otalog.py --port 8099 --file payload.bin`, proxy port 80 (host `cdn.cnbj0.fds.api.mi-img.com`) to 8099.
   Give **only this lamp** `<SERVER_IP>` as DNS in DHCP and reboot the lamp (`miIO.reboot` via the cloud is fine at
   this point; the lamp turns on at 100 % after a reboot — switch it back off). `otadns.txt` must show queries from the lamp.
7. **Cloud login:** `python3 tools/miqr.py` → scan the QR with Mi Home → `session.json`.
8. **Send it:** `zhirui.py push --host <LAMP_IP> --token <TOKEN> --did <DID> --session session.json`.
   Expected: the lamp downloads the full file **3 times** (`otalog.txt`: `FULL sent … B`), the trailer check fails
   on purpose, **no reboot**, the version is still the stock one.
9. **Cut the power once** (wall switch ~10 s off, then on) and **leave it on for at least a minute**.
   Several lamps on one switch: prepare all of them first (steps 4–8, one payload at a time), then cut the power once.
10. **Find the lamp:** ESPHome uses the chip's factory MAC (`5c:cf:7f:…`, Espressif) instead of Xiaomi's — the last
    three bytes were the same on every unit so far. Update the DHCP reservation, delete the old leases (or the reserved IP
    stays "taken" by the old MAC), restart the lamp (ESPHome *Restart* button).
11. **Home Assistant:** add the ESPHome device. To keep dashboards/groups working: remove the old `xiaomi_miio` entry,
    rename the new light entity to the old entity id. Replace `xiaomi_miio.light_set_scene` with plain `light.turn_on`
    (stock scenes from the firmware: 1 = 100 % / 5700 K, 2 = 80 % / 4000 K, 3 = 50 % / 3000 K, 4 = 10 % / 3000 K).
12. **Clean up:** restore the lamp's normal DNS, stop `otadns.py` / `otalog.py`, delete `struct.bin` and `session.json`.

## Units on stock `1.3.9_0024` (OTA downgrade to `1.3.0_0021`)

Newer batches (observed on a `44:23:7C` unit running `1.3.9_0024`, still ESP8266 / `wifi_fw_ver 1.5.0-dev(7efd021)`)
still register `get_mem` (returning `-30000` instead of `-10000`), but reject `"open sesame"` — so `precheck` fails.
Because these units ship with a working 2 MB `1024+1024` slot layout, they can be downgraded over the air to
`1.3.0_0021` first, without opening the lamp:

1. Serve the official stock `1.3.0_0021` binary ([`fdbb4a0b68b2d340c9d7615984f0a09b_upd_philips.light.downlight.bin`](https://github.com/dgiese/dustcloud-documentation/blob/4cac50162ba039b87178c58d7412250b1317aff4/philips.light.downlight/firmware/1.3.0_0021/fdbb4a0b68b2d340c9d7615984f0a09b_upd_philips.light.downlight.bin),
   388968 bytes, MD5 `fdbb4a0b68b2d340c9d7615984f0a09b`) via `otalog.py` and push it with
   `zhirui.py push --md5 fdbb4a0b68b2d340c9d7615984f0a09b …`. It installs into `user2` (`0x101000`) and reboots into
   `1.3.0_0021` in pairing mode (`philips-light-downlight_miap…`, as the WiFi config format differs between `1.3.9` and
   `1.3.0`).
2. Re-pair the lamp in Mi Home (or add manually under *Philips Zhirui Downlight*) and grab its new token. `precheck`
   now works and reports `boot version 6`, `sdk chip_size 0x200000`, `running user2`.
3. Push the same official `1.3.0_0021` binary a **second time** — `1.3.0_0021` writes it to `user1` (`0x1000`) and
   reboots into `user1` (keeping WiFi credentials and token). `precheck` now prints `READY`, and the standard overflow
   procedure works identically.

## Gotchas we hit

- Some routers (here: a WiFi 7 router with a merged 2.4/5 GHz network + MLO) do not forward ARP broadcasts to
  2.4 GHz clients: a freshly booted wired build machine or a 5 GHz client cannot reach the lamp for minutes.
  `tools/otarelay.py` on a host that *can* reach it works around this for `esphome upload`.
- **TCP stalls / `ConnectionResetError(104)` mid-download:** on some 2.4 GHz APs (observed on OpenWrt `mt76`), unpaced
  4 KB bursts collide with the ESP8266's ~50 ms 4 KB flash sector erases, pushing Linux TCP into multi-second RTO
  backoff (`rto > 10 s`) until the lamp's OTA socket times out and resets after ~90–160 KB. Running
  `otalog.py --pace` (Linux `TIOCOUTQ` ACK-pacing: `2×1024 B` per ACK wait + `50 ms` pause every 4 KB sector) fixes
  this (~25–40 s per pass, verified across 33/33 consecutive passes on 11 lamps) and guarantees `FULL sent` only logs
  after the lamp has genuinely ACKed every byte. Avoid putting an SSH tunnel or large-buffer proxy in front of
  `otalog.py`, as the buffer can mask mid-download resets and log `FULL sent` prematurely. Note this rules out the
  port-80 reverse proxy from step 6 of the procedure: with `--pace`, run `otalog.py` on port 80 directly (so the
  lamp talks to it with nothing buffering in between), then restore the proxy afterwards if you need it.
- **Router DNS alternative:** on routers running `dnsmasq` (e.g. OpenWrt), a temporary
  `address=/cdn.cnbj0.fds.api.mi-img.com/<SERVER_IP>` rule can be used instead of `otadns.py` + per-lamp DHCP DNS.
- **WPA2/WPA3 (`sae-mixed`):** the 2017 ESP8266 RTOS SDK fails the 4-way handshake on `sae-mixed` SSIDs; use pure WPA2
  (`psk2`) for the stock firmware.
- The device ignores a miIO message id it has recently seen from the same client → `zhirui.py` uses one persistent
  connection and a random starting id.
- `get_mem` with a length > 4 overflows a heap buffer in the stock firmware — the tool always reads 4 bytes.
- The stock command table is stored as `[handler, name]`, not `[name, handler]` — an easy off-by-one when reversing.

## Repository layout

| path | what |
|---|---|
| `tools/zhirui.py` | precheck / info / memory read / struct dump / OTA push |
| `tools/miqr.py` | Mi cloud QR login → session |
| `tools/otadns.py`, `tools/otalog.py` | fake CDN: DNS answer + file server with request log |
| `tools/otarelay.py` | temporary TCP relay for ESPHome OTA |
| `copier/` | IRAM-only copier (C), linker script, PC emulator + tests, payload builder, `build.sh` |
| `esphome/philips-downlight.yaml` | ESPHome config for the downlight (cwww, diagnostics, web server) |
| `docs/HOW-IT-WORKS.md` | the reverse-engineering notes: addresses, formats, why each step is needed |

## Credits

- [dgiese/dustcloud-documentation](https://github.com/dgiese/dustcloud-documentation) — stock firmware images, PCB photos.
- [arendst/Tasmota#3055](https://github.com/arendst/Tasmota/issues/3055) — the community thread and a public flash dump.
- [Home Assistant Community: *Flash Esphome on Phillips Downlight Zhirui*](https://community.home-assistant.io/t/flash-esphome-on-phillips-downlight-zhirui/547928) — the teardown/UART discussion that preceded this over-the-air method.
- [syssi/esphome-xiaomi-philips-light](https://github.com/syssi/esphome-xiaomi-philips-light) — NTC sensor wiring
  (its `xiaomi_light` component is for the bulb; the downlight needs `cwww`).
- Espressif ESP8266 SDK (boot loaders, init data).
