#!/usr/bin/env python3
"""Xiaomi cloud login by QR code (sid xiaomiio) - no password, no CAPTCHA.

  python3 miqr.py [--qr qr.png] [--session session.json]

Writes the official QR image to --qr; scan it with the Mi Home app (account that owns the lights).
After the scan the session (userId, ssecurity, serviceToken) is written to --session (mode 600).
Keep the session file private and delete it when done. Requires `requests`.
"""
import argparse, json, os, sys, time

import requests

ap = argparse.ArgumentParser()
ap.add_argument("--qr", default="qr.png")
ap.add_argument("--session", default="session.json")
a = ap.parse_args()


def parse(t):
    return json.loads(t.replace("&&&START&&&", ""))


s = requests.Session()
s.headers["User-Agent"] = "Android-7.1.1-1.0.0-ONEPLUS A3010-136-ABCDEF APP/xiaomi.smarthome APPV/62830"
p = {"_qrsize": "480", "qs": "%3Fsid%3Dxiaomiio%26_json%3Dtrue", "callback": "https://sts.api.io.mi.com/sts",
     "_hasLogo": "false", "sid": "xiaomiio", "serviceParam": "", "_locale": "en_GB",
     "_dc": str(int(time.time() * 1000))}
d = parse(s.get("https://account.xiaomi.com/longPolling/loginUrl", params=p, timeout=20).text)
open(a.qr, "wb").write(s.get(d["qr"], timeout=20).content)
print("QR written to", a.qr, "- scan it in Mi Home (scanner icon), waiting up to 10 min ...", flush=True)

r, deadline = None, time.time() + 600
while time.time() < deadline:
    try:
        r = s.get(d["lp"], timeout=60)
        break
    except requests.exceptions.Timeout:
        pass
if r is None:
    sys.exit("timed out, no scan")
j = parse(r.text)
if "ssecurity" not in j:
    sys.exit("login failed, code=%s" % j.get("code"))
s.get(j["location"], timeout=20)
os.umask(0o077)
json.dump({"userId": j["userId"], "ssecurity": j["ssecurity"], "serviceToken": s.cookies.get("serviceToken")},
          open(a.session, "w"))
os.remove(a.qr)
print("logged in, session written to", a.session)
