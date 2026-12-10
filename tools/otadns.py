#!/usr/bin/env python3
"""Tiny DNS server: answers the Xiaomi firmware CDN host with YOUR server's IP, forwards everything else.

  sudo python3 otadns.py --ip <ip of the host running otalog.py> [--upstream 8.8.8.8] [--log otadns.txt]

Hand this server out as DNS (DHCP option 6) ONLY to the downlight being flashed, then reboot the lamp
(e.g. `miIO.reboot` via the cloud) so it picks up the new DNS. Every query is logged, so you can see
when the lamp starts using it.
"""
import argparse, socket, struct, threading, time

ap = argparse.ArgumentParser()
ap.add_argument("--ip", required=True)
ap.add_argument("--name", default="cdn.cnbj0.fds.api.mi-img.com")
ap.add_argument("--upstream", default="8.8.8.8")
ap.add_argument("--log", default="otadns.txt")
a = ap.parse_args()
NAME, UP = a.name.encode(), (a.upstream, 53)


def log(m):
    with open(a.log, "a") as f:
        f.write(time.strftime("%H:%M:%S ") + m + "\n")


def qname(d):
    i, parts = 12, []
    while d[i]:
        n = d[i]
        parts.append(d[i + 1:i + 1 + n])
        i += n + 1
    return b".".join(parts), i + 1


s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.bind(("0.0.0.0", 53))


def handle(d, addr):
    try:
        n, end = qname(d)
        qtype = struct.unpack(">H", d[end:end + 2])[0]
        if n.lower() == NAME:
            log("%s LOCAL %s type %d" % (addr[0], n.decode(), qtype))
            hdr = d[:2] + b"\x81\x80" + d[4:6] + (b"\x00\x01" if qtype == 1 else b"\x00\x00") + b"\x00\x00\x00\x00"
            r = hdr + d[12:end + 4]
            if qtype == 1:
                r += b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04" + socket.inet_aton(a.ip)
            s.sendto(r, addr)
            return
        log("%s fwd %s" % (addr[0], n.decode(errors="replace")))
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        u.settimeout(4)
        u.sendto(d, UP)
        r, _ = u.recvfrom(4096)
        u.close()
        s.sendto(r, addr)
    except Exception as ex:
        log("ERR %r" % ex)


while True:
    d, addr = s.recvfrom(4096)
    threading.Thread(target=handle, args=(d, addr), daemon=True).start()
