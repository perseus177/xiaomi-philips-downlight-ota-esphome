#!/usr/bin/env python3
"""Helper for Xiaomi Philips Zhirui downlights (model `philips.light.downlight`, stock FW 1.3.0_0021).

Everything except `push` is READ-ONLY.

  info        uptime (`life`), firmware version, last reset reason (`get_rst_info`), light state
  mem ADDR..  read memory 4 bytes at a time with the stock `get_mem` diagnostic command
              (password "open sesame"; lengths > 4 overflow a heap buffer in the device - don't)
  precheck    read the SDK boot-control struct, flash chip ID, flash size and the cache window and
              tell whether the unit matches the layout this procedure was verified on
  dumpstruct  read the full 0x48c-byte system-param struct from RAM into a file
              (it CONTAINS YOUR WIFI SSID AND PASSWORD - keep it private, chmod 600)
  push        trigger miIO.ota through the Xiaomi cloud relay (needs a cloud session from miqr.py)

Requires `python-miio` (and `micloud` for `push`). The device token is taken from --token, or from a
Home Assistant `core.config_entries` file (xiaomi_miio entry with the same host) via --ha-config.
"""
import argparse, json, os, random, re, sys, time

import miio
import miio.protocol as mp

# The stock firmware's JSON parser (jsmn) wants the address as an UNQUOTED hex primitive
# (e.g. ["open sesame", 3ffefde8, 4]) - not valid JSON, so patch python-miio's serializer.
_orig_dumps = json.dumps
mp.json.dumps = lambda o, *a, **k: re.sub(r'"@@([0-9a-fA-F]+)@@"', r"\1", _orig_dumps(o, *a, **k))


def get_token(args):
    if args.token:
        return args.token
    if args.ha_config and os.path.exists(args.ha_config):
        for e in json.load(open(args.ha_config))["data"]["entries"]:
            if e["domain"] == "xiaomi_miio" and e["data"].get("host") == args.host:
                return e["data"]["token"]
    sys.exit("no token: pass --token or --ha-config <path to HA .storage/core.config_entries>")


class Dev:
    def __init__(self, host, token):
        self.host, self.tok, self.d = host, token, None

    def send(self, method, params=None, timeout=3):
        if self.d is None:
            # ONE persistent connection: the device silently drops a message id it has recently seen
            # from the same client, so every run also starts at a random id.
            self.d = miio.Device(self.host, self.tok, timeout=timeout)
            self.d._protocol._MiIOProtocol__id = random.randint(1000, 60000)
        try:
            return self.d.send(method, params or [], retry_count=0)
        except Exception:
            self.d = None
            raise

    def mem4(self, addr):
        r = self.send("get_mem", ["open sesame", "@@%x@@" % addr, 4])
        return bytes(int(x, 16) for x in r)


def cmd_info(a, d):
    i = d.send("miIO.info")
    print(a.host, "life", i.get("life"), "fw", i.get("fw_ver"), "rst_info", d.send("get_rst_info"),
          "light", d.send("get_prop", ["power", "bright", "cct"]))


def cmd_mem(a, d):
    for x in a.addr:
        print(x, d.mem4(int(x, 16)).hex(" "))
        time.sleep(0.2)


def cmd_precheck(a, d):
    cfg = d.mem4(0x3ffefde8) + d.mem4(0x3ffefdec)          # SDK boot-control struct (first 8 bytes)
    chip = d.mem4(0x3ffe8010)                                # flashchip: JEDEC id
    size = int.from_bytes(d.mem4(0x3ffe8014), "little")    # flashchip: chip_size as configured
    win = d.mem4(0x4025db78)[:2]                             # "21" of "1.3.0_0021" via the irom cache window
    f81 = d.mem4(0x40281000)                                 # flash 0x81000 through the cache window
    b0, b1 = cfg[0], cfg[1]
    user2 = ((b0 & 3) == 1 and b0 & 4) or ((b0 & 3) != 1 and not b0 & 4)
    print("boot config (RAM):", cfg.hex(" "), "| boot version", b1 & 0x1f, "| enhance", not (b1 & 0x80),
          "| running", "user2" if user2 else "user1")
    print("flash id:", chip[:3].hex(), "| sdk chip_size", hex(size), "| window:", win, "| flash@0x81000:", f81.hex())
    ok = (b1 & 0x1f) == 6 and size == 0x200000 and not user2 and win == b"21"
    print("READY for the overflow procedure" if ok else "!!! SOMETHING DIFFERS - DO NOT CONTINUE, compare with docs/HOW-IT-WORKS.md")


def cmd_dumpstruct(a, d):
    out, t = bytearray(), time.time()
    for off in range(0, 0x48C, 4):
        for _ in range(3):
            try:
                out += d.mem4(0x3FFEFDE8 + off)
                break
            except Exception as ex:
                print("retry", hex(off), str(ex)[:50])
                time.sleep(2)
        else:
            sys.exit("failed at offset %x" % off)
        time.sleep(0.2)
    os.umask(0o077)
    open(a.out, "wb").write(bytes(out[:0x48C]))
    print("saved", a.out, "%d bytes in %.0f s, first 8: %s" % (0x48C, time.time() - t, out[:8].hex()))


def cmd_push(a, d):
    from micloud import MiCloud
    s = json.load(open(a.session))
    c = MiCloud("x", "x")
    c.user_id, c.service_token, c.ssecurity = s["userId"], s["serviceToken"], s["ssecurity"]
    c.default_server = a.region
    api = "https://%sapi.io.mi.com/app/home/rpc/%s" % ("" if a.region == "cn" else a.region + ".", a.did)
    T0 = time.time()
    ts = lambda: "%6.1f" % (time.time() - T0)
    i = d.send("miIO.info")
    print(ts(), "before: life", i["life"], "fw", i["fw_ver"], flush=True)
    params = {"mode": "normal", "install": "1", "app_url": a.url, "file_md5": a.md5, "proc": "dnld install"}
    print(ts(), "push", c.request(api, {"data": json.dumps({"method": "miIO.ota", "params": params})}), flush=True)
    last, lastlife, saw_dl, end = None, None, False, time.time() + 420
    while time.time() < end:
        try:
            st = d.send("miIO.get_ota_state")
            st = st[0] if isinstance(st, list) else st
            if st != last:
                print(ts(), "state", st, flush=True)
                last = st
            if st in ("downloading", "installing"):
                saw_dl = True
            if st in ("failed", "idle") and time.time() - T0 > 30:
                life = d.send("miIO.info")["life"]
                if lastlife is not None and life < lastlife:
                    print(ts(), "!!! REBOOTED, life", life, flush=True)
                lastlife = life
                if st == "failed" or saw_dl:
                    break
        except Exception:
            pass
        time.sleep(2)
    i = d.send("miIO.info")
    print(ts(), "after: life", i["life"], "fw", i["fw_ver"], "(expected: no reboot, still the stock version)")


p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("cmd", choices=["info", "mem", "precheck", "dumpstruct", "push"])
p.add_argument("addr", nargs="*", help="hex addresses for `mem`")
p.add_argument("--host", required=True)
p.add_argument("--token")
p.add_argument("--ha-config", default="/config/.storage/core.config_entries")
p.add_argument("--out", default="struct.bin", help="output file for dumpstruct")
p.add_argument("--session", default="session.json", help="cloud session from miqr.py")
p.add_argument("--region", default="cn", help="Mi cloud region of the account (cn, de, sg, ...)")
p.add_argument("--did", help="device id in the Mi cloud (for push)")
p.add_argument("--url", default="http://cdn.cnbj0.fds.api.mi-img.com/miio_fw/payload.bin",
               help="must be on the Xiaomi CDN host - the cloud refuses other hosts; redirect it with DNS")
p.add_argument("--md5", default="", help="ignored by the device, any value works")
a = p.parse_args()
{"info": cmd_info, "mem": cmd_mem, "precheck": cmd_precheck, "dumpstruct": cmd_dumpstruct,
 "push": cmd_push}[a.cmd](a, Dev(a.host, get_token(a)))
