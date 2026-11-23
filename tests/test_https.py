"""HTTPS client test against a local server with a self-signed certificate.

    python3 tests/test_https.py [path/to/dbus-warp3-smart.py]

Needs the openssl command line tool to create the throw-away certificate.
"""
import http.server
import importlib.util
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading

sys.dont_write_bytecode = True
DRIVER = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "dbus-warp3-smart.py")
spec = importlib.util.spec_from_file_location("warp", DRIVER)
warp = importlib.util.module_from_spec(spec)
sys.modules["warp"] = warp
spec.loader.exec_module(warp)

if not shutil.which("openssl"):
    print("SKIPPED: openssl not found")
    sys.exit(0)

tmp = tempfile.mkdtemp()
crt, key = os.path.join(tmp, "tls.crt"), os.path.join(tmp, "tls.key")
subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key,
                "-out", crt, "-days", "2", "-subj", "/CN=warp-test"],
               check=True, capture_output=True)

FAILS = []
PUTS = []


def check(name, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + name + (f"   [{detail}]" if detail else ""))
    if not cond:
        FAILS.append(name)


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = json.dumps({"charger_state": 3}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_PUT(self):
        PUTS.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.end_headers()


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain(crt, key)
server.socket = ctx.wrap_socket(server.socket, server_side=True)
threading.Thread(target=server.serve_forever, daemon=True).start()
host = f"127.0.0.1:{server.server_address[1]}"

client = warp.WarpClient(host, 3, protocol="https", verify_tls=False)
check("GET over https with self-signed certificate", client.get("evse/state") == {"charger_state": 3})
client.put("evse/global_current_update", {"current": 10000})
check("PUT over https", PUTS == [{"current": 10000}], PUTS)

try:
    warp.WarpClient(host, 3, protocol="https", verify_tls=True).get("evse/state")
    check("VerifyTLS = true rejects a self-signed certificate", False)
except warp.WarpError:
    check("VerifyTLS = true rejects a self-signed certificate", True)

try:
    warp.WarpClient(host, 3, protocol="http").get("evse/state")
    check("plain http against an https-only box is an error, not a crash", False)
except warp.WarpError:
    check("plain http against an https-only box is an error, not a crash", True)

with open(os.path.join(tmp, "config.ini"), "w") as fh:
    fh.write(f"[DEFAULT]\nIP = {host}\nProtocol = HTTPS\n")
cfg = warp.Config(os.path.join(tmp, "config.ini"))
check("config: Protocol is case-insensitive, VerifyTLS defaults to off",
      cfg.protocol == "https" and cfg.verify_tls is False)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
