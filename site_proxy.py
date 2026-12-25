"""HTTPS stand-in for the site on the runner: relays every request to the real server, and while FLAG exists serves the page and /assets from DIST (or from its folder named in FLAG).

Usage: site_proxy.py HOST IP DIST FLAG CERT KEY. Page rule as the hosted server: GET outside api/, health/, auth/ gets index.html with the hosted meta.
"""
import http.client
import http.server
import os
import pathlib
import socket
import socketserver
import ssl
import sys
import time

HOST, IP, DIST, FLAG, CERT, KEY = sys.argv[1:7]
dist = pathlib.Path(DIST)
TYPES = {".js": "text/javascript", ".css": "text/css", ".ttf": "font/ttf", ".png": "image/png", ".svg": "image/svg+xml", ".woff2": "font/woff2"}
HOP = {"connection", "keep-alive", "proxy-connection", "transfer-encoding", "upgrade", "te", "trailer", "content-length", "alt-svc"}
upstream_tls = ssl.create_default_context()


class Upstream(http.client.HTTPSConnection):
    def connect(self) -> None:
        self.sock = upstream_tls.wrap_socket(socket.create_connection((IP, 443), self.timeout), server_hostname=HOST)


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:
        sys.stderr.write(f"{time.strftime('%H:%M:%S')} {self.command} {self.path.split('?')[0]} {args[1] if len(args) > 1 else ''} {'swap' if getattr(self, 'swapped', False) else ''}\n")

    def local(self) -> tuple[bytes, str] | None:
        path = self.path.split("?")[0]
        if self.command != "GET" or not os.path.exists(FLAG) or path.startswith(("/api/", "/health/", "/auth/")):
            return None
        build = dist / pathlib.Path(FLAG).read_text().strip()
        if path.startswith("/assets/"):
            file = build / path.lstrip("/")
            return (file.read_bytes(), TYPES.get(file.suffix, "application/octet-stream")) if file.is_file() else None
        if "." in path.rsplit("/", 1)[-1]:
            return None
        index = (build / "index.html").read_text().replace("</head>", '<meta name="deh-runtime" content="hosted"></head>', 1)
        return index.encode(), "text/html; charset=utf-8"

    def handle_one(self) -> None:
        path, start = self.path.split("?")[0], time.time()
        sys.stderr.write(f"{time.strftime('%H:%M:%S')} > {self.command} {path} from {self.client_address[1]}\n")
        try:
            self.relay()
        finally:
            sys.stderr.write(f"{time.strftime('%H:%M:%S')} < {self.command} {path} from {self.client_address[1]} {time.time() - start:.1f} s\n")

    def relay(self) -> None:
        own = self.local()
        if own:
            self.swapped = True
            body, kind = own
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        conn = Upstream(HOST, timeout=900)
        conn.request(self.command, self.path, body=body,
                     headers={k: v for k, v in self.headers.items() if k.lower() not in HOP - {"content-length"}})
        reply = conn.getresponse()
        self.send_response(reply.status, reply.reason)
        for key, value in reply.getheaders():
            if key.lower() not in HOP:
                self.send_header(key, value)
        if self.command == "HEAD" or reply.status in (204, 304):
            self.send_header("Content-Length", "0")
            self.end_headers()
            conn.close()
            return
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        while chunk := reply.read1(65536):
            self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
            self.wfile.flush()
        self.wfile.write(b"0\r\n\r\n")
        conn.close()

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = do_PATCH = do_OPTIONS = handle_one


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(60)
        return context.wrap_socket(sock, server_side=True, do_handshake_on_connect=False), address


context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(CERT, KEY)
Server(("127.0.0.1", 443), Handler).serve_forever()
