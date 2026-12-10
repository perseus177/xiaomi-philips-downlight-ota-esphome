#!/usr/bin/env python3
"""Minimal HTTP/1.1 server that serves ONE file to the downlight's OTA downloader and logs every request.

  python3 otalog.py --port 8099 --file payload.bin [--log otalog.txt]

Any GET whose path contains "payload" gets the file. Put a reverse proxy / port 80 in front of it so
that http://cdn.cnbj0.fds.api.mi-img.com/miio_fw/payload.bin (resolved to this host by otadns.py)
reaches it. Each successful download is logged as "FULL sent <n> B" - the device retries 3x when the
trailer check fails, which is exactly what the procedure expects.
"""
import argparse, http.server, time

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=8099)
ap.add_argument("--file", required=True)
ap.add_argument("--log", default="otalog.txt")
a = ap.parse_args()


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _log(self, extra=""):
        with open(a.log, "a") as f:
            f.write("%s %s %s %s %s\n" % (time.strftime("%H:%M:%S"), self.headers.get("X-Real-IP", self.client_address[0]),
                                          self.command, self.path, extra))

    def do_GET(self):
        if "payload" not in self.path:
            self._log("404")
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        data = open(a.file, "rb").read()
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        sent = 0
        try:
            for i in range(0, len(data), 4096):
                self.wfile.write(data[i:i + 4096])
                sent += len(data[i:i + 4096])
        except Exception as ex:
            self._log("ERROR after %d B: %r" % (sent, ex))
            return
        self._log("FULL sent %d B" % sent)

    do_HEAD = do_GET

    def log_message(self, *args):
        pass


http.server.ThreadingHTTPServer(("0.0.0.0", a.port), H).serve_forever()
