#!/usr/bin/env python3
"""Temporary TCP relay for ESPHome OTA (port 8266) - for when the build machine cannot reach the lamp
directly (some routers do not deliver ARP broadcasts to 2.4 GHz clients until they talk first).

  python3 otarelay.py <lamp_ip> --allow <build_machine_ip>     (then: esphome upload x.yaml --device <relay_host_ip>)

Listens on 0.0.0.0:8266, accepts only --allow, forwards to <lamp_ip>:8266, exits after 10 minutes.
"""
import argparse, socket, threading, time

ap = argparse.ArgumentParser()
ap.add_argument("target")
ap.add_argument("--allow", required=True)
ap.add_argument("--minutes", type=int, default=10)
a = ap.parse_args()

srv = socket.socket()
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("0.0.0.0", 8266))
srv.listen(4)
srv.settimeout(1.0)


def pipe(x, y):
    try:
        while True:
            b = x.recv(4096)
            if not b:
                break
            y.sendall(b)
    except Exception:
        pass
    finally:
        for z in (x, y):
            try:
                z.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass


end = time.time() + 60 * a.minutes
while time.time() < end:
    try:
        c, addr = srv.accept()
    except socket.timeout:
        continue
    if addr[0] != a.allow:
        c.close()
        continue
    t = socket.create_connection((a.target, 8266), timeout=10)
    threading.Thread(target=pipe, args=(c, t), daemon=True).start()
    threading.Thread(target=pipe, args=(t, c), daemon=True).start()
