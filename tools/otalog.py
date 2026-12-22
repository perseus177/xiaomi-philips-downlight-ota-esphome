#!/usr/bin/env python3
"""Minimal HTTP/1.1 server that serves ONE file to the downlight's OTA downloader and logs every request.

  python3 otalog.py --port 8099 --file payload.bin [--log otalog.txt] [--pace]

Any GET whose path contains "payload" gets the file. Put a reverse proxy / port 80 in front of it so
that http://cdn.cnbj0.fds.api.mi-img.com/miio_fw/payload.bin (resolved to this host by otadns.py)
reaches it. Each successful download is logged as "FULL sent <n> B" - the device retries 3x when the
trailer check fails, which is exactly what the procedure expects.

Pass --pace on Linux if the lamp resets the connection mid-download (ConnectionResetError 104):
ACK-pacing via TIOCOUTQ keeps the kernel send queue drained so bursts do not collide with the
ESP8266's ~50 ms 4 KB flash sector erases and trigger multi-second TCP RTO backoffs.
"""
import argparse, array, http.server, socket, time

try:
    import fcntl, termios
except ImportError:
    fcntl = termios = None

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=8099)
ap.add_argument("--file", required=True)
ap.add_argument("--log", default="otalog.txt")
ap.add_argument("--pace", action="store_true",
                help="ACK-pace writes via TIOCOUTQ + short pause every 4 KB sector (helps on lossy/mt76 2.4 GHz APs)")
ap.add_argument("--chunk", type=int, default=1024, help="bytes per write when --pace is set")
ap.add_argument("--burst", type=int, default=2, help="chunks per ACK wait when --pace is set (2 avoids lwIP delayed-ACK)")
ap.add_argument("--sector-delay", type=float, default=0.05, help="pause (s) every 4096 B when --pace is set")
a = ap.parse_args()

if a.pace and (fcntl is None or not hasattr(termios, "TIOCOUTQ")):
    raise SystemExit("--pace requires POSIX fcntl + termios.TIOCOUTQ (Linux)")


def wait_drained(sock, timeout=15.0):
    buf = array.array("i", [0])
    deadline = time.time() + timeout
    while True:
        fcntl.ioctl(sock.fileno(), termios.TIOCOUTQ, buf)
        if buf[0] <= 0 or time.time() > deadline:
            return buf[0] <= 0
        time.sleep(0.005)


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
        if a.pace:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        sent, t0, drained = 0, time.time(), True
        try:
            if a.pace:
                self.wfile.flush()
                wait_drained(self.connection)
                step = a.chunk * a.burst
                for i in range(0, len(data), step):
                    part = data[i:i + step]
                    for j in range(0, len(part), a.chunk):
                        seg = part[j:j + a.chunk]
                        self.wfile.write(seg)
                        self.wfile.flush()
                        sent += len(seg)
                    drained = wait_drained(self.connection)
                    if sent % 4096 == 0 and a.sector_delay > 0 and sent < len(data):
                        time.sleep(a.sector_delay)
            else:
                for i in range(0, len(data), 4096):
                    self.wfile.write(data[i:i + 4096])
                    sent += len(data[i:i + 4096])
        except Exception as ex:
            self._log("ERROR after %d B: %r" % (sent, ex))
            return
        if a.pace and not drained:
            # The last bytes never left the kernel send queue: the lamp stopped
            # reading. Do NOT log it as a complete send -- the point of --pace is
            # that "FULL sent" means the lamp has genuinely ACKed every byte.
            self._log("INCOMPLETE after %d B: lamp stopped ACKing (send queue not drained)" % sent)
            return
        self._log("FULL sent %d B (%.1fs)" % (sent, time.time() - t0) if a.pace else "FULL sent %d B" % sent)

    do_HEAD = do_GET

    def log_message(self, *args):
        pass


http.server.ThreadingHTTPServer(("0.0.0.0", a.port), H).serve_forever()
